import unittest
from datetime import UTC, date, datetime, timedelta
from importlib import import_module

from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy import insert, select, text, update

from app.auth import hash_token
from app.models import AuthSession, RouteAttempt, TrainingSession, User
from app.public_models import Feedback
from app.web_auth import SESSION_COOKIE
from tests import test_auth_postgres as fixtures


class AdminFeedbackTest(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        await fixtures.AuthPostgresTest.asyncSetUp(self)
        await self.conn.execute(text("""
            DO $$ BEGIN
                IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'climbing_control_login') THEN
                    CREATE ROLE climbing_control_login NOLOGIN NOBYPASSRLS;
                END IF;
            END $$
        """))
        migration = import_module("migrations.versions.20261114_0028_admin_totals")

        def upgrade(conn):
            with Operations.context(MigrationContext.configure(conn)):
                migration.upgrade()

        await self.conn.run_sync(upgrade)

    asyncTearDown = fixtures.AuthPostgresTest.asyncTearDown
    login = fixtures.AuthPostgresTest.login

    async def make_admin(self, telegram_id="900"):
        headers = await self.login(telegram_id)
        uid = (await self.client.get("/api/v1/me", headers=headers)).json()["id"]
        await self.conn.execute(update(User).where(User.id == uid).values(role="admin"))
        return headers, uid

    async def test_admin_creates_and_views_users_and_stats(self):
        headers, admin_id = await self.make_admin()
        created = await self.client.post("/api/v1/admin/users", headers=headers, json={
            "name": "Новый скалолаз", "timezone": "Asia/Tbilisi", "role": "user",
            "status": "active", "telegram_id": "777001"})
        self.assertEqual(created.status_code, 201, created.text)
        item = created.json()
        self.assertEqual(item["name"], "Новый скалолаз")
        self.assertEqual(item["telegram_id"], "777001")
        self.assertEqual(item["trainings_count"], 0)
        await self.conn.execute(insert(TrainingSession).values(
            id="admin-test-training", user_id=item["id"], local_date=date.today(),
            status="active", timezone="Europe/Moscow",
        ))
        for sequence, (reached, test) in enumerate([(True, False), (True, True), (False, False)], 1):
            await self.conn.execute(insert(RouteAttempt).values(
                id=f"admin-test-attempt-{sequence}", training_id="admin-test-training",
                sequence=sequence, reached_top=reached, is_test=test, belay="lead",
                style="unknown" if reached else "not_reached", clean_ascent=False,
            ))

        duplicate = await self.client.post("/api/v1/admin/users", headers=headers, json={
            "name": "Другой", "telegram_id": "777001"})
        self.assertEqual(duplicate.status_code, 409, duplicate.text)

        listing = await self.client.get("/api/v1/admin/users?q=Новый", headers=headers)
        self.assertEqual(listing.status_code, 200, listing.text)
        self.assertEqual(listing.json()["total"], 1)
        self.assertEqual(listing.json()["items"][0]["id"], item["id"])
        self.assertEqual(listing.json()["items"][0]["trainings_count"], 1)
        self.assertEqual(listing.json()["items"][0]["ascents_count"], 1)

        stats = await self.client.get("/api/v1/admin/stats", headers=headers)
        self.assertEqual(stats.status_code, 200, stats.text)
        body = stats.json()
        self.assertEqual(body["users"]["total"], 2)
        self.assertEqual(body["users"]["admins"], 1)
        self.assertEqual(body["feedback"]["total"], 0)
        self.assertEqual(body["trainings"]["total"], 1)
        self.assertEqual(body["ascents"]["total"], 1)

        schema = (await self.conn.execute(text("SELECT current_schema()"))).scalar_one()
        await self.conn.execute(text(f'GRANT USAGE ON SCHEMA "{schema}" TO climbing_control_login'))
        for table in ("training_sessions", "route_attempts"):
            await self.conn.execute(text(f"GRANT SELECT ON {table} TO climbing_control_login"))
            await self.conn.execute(text(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY"))
            await self.conn.execute(text(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY"))
        await self.conn.execute(text("SET LOCAL ROLE climbing_control_login"))
        self.assertEqual(await self.conn.scalar(text("SELECT count(*) FROM training_sessions")), 0)
        self.assertEqual(await self.conn.scalar(text("SELECT count(*) FROM route_attempts")), 0)
        self.assertEqual((await self.conn.execute(text("SELECT trainings, ascents FROM admin_journal_totals(now())"))).one(), (1, 1))
        self.assertEqual((await self.conn.execute(text(
            "SELECT trainings, ascents FROM admin_user_journal_totals(CAST(:ids AS varchar[]))"
        ), {"ids": [item["id"]]})).one(), (1, 1))
        await self.conn.execute(text("RESET ROLE"))

        other = await self.login("900002")
        denied = await self.client.get("/api/v1/admin/users", headers=other)
        self.assertEqual(denied.status_code, 403, denied.text)
        self.assertNotEqual(admin_id, item["id"])

    async def test_feedback_inbox_and_status_triage(self):
        headers, _ = await self.make_admin("910")
        submitted = await self.client.post("/api/v1/feedback", json={
            "kind": "bug", "message": "Не открывается профиль на телефоне",
            "contact": "@climber", "page": "/?page=profile"})
        self.assertEqual(submitted.status_code, 201, submitted.text)

        inbox = await self.client.get("/api/v1/admin/feedback", headers=headers)
        self.assertEqual(inbox.status_code, 200, inbox.text)
        self.assertEqual(inbox.json()["total"], 1)
        item = inbox.json()["items"][0]
        self.assertEqual(item["kind"], "bug")
        self.assertIsNone(item["user_name"])
        self.assertEqual(item["status"], "new")

        marked = await self.client.patch(f"/api/v1/admin/feedback/{item['id']}",
                                         headers=headers, json={"status": "read"})
        self.assertEqual(marked.status_code, 200, marked.text)
        self.assertEqual(marked.json()["status"], "read")

        filtered = await self.client.get("/api/v1/admin/feedback?status=new", headers=headers)
        self.assertEqual(filtered.json()["total"], 0)

        other = await self.login("910002")
        denied = await self.client.get("/api/v1/admin/feedback", headers=other)
        self.assertEqual(denied.status_code, 403, denied.text)

    async def test_feedback_rate_limit(self):
        for index in range(5):
            response = await self.client.post("/api/v1/feedback", json={
                "message": f"Сообщение номер {index}"})
            self.assertEqual(response.status_code, 201, response.text)
        blocked = await self.client.post("/api/v1/feedback", headers={"X-Forwarded-For": "198.51.100.45"}, json={
            "message": "Шестое сообщение за час"})
        self.assertEqual(blocked.status_code, 429, blocked.text)

    async def test_feedback_attaches_web_session_owner(self):
        headers = await self.login("920")
        uid = (await self.client.get("/api/v1/me", headers=headers)).json()["id"]
        token = "feedback-web-session-token"
        await self.conn.execute(insert(AuthSession).values(
            user_id=uid, token_hash=hash_token(token), channel="web",
            expires_at=datetime.now(UTC) + timedelta(hours=1)))
        submitted = await self.client.post("/api/v1/feedback",
            cookies={SESSION_COOKIE: token}, json={"message": "Отзыв из веб-сессии"})
        self.assertEqual(submitted.status_code, 201, submitted.text)
        owner = await self.conn.scalar(select(Feedback.user_id).where(
            Feedback.id == submitted.json()["id"]))
        self.assertEqual(owner, uid)
