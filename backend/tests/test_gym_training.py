import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from app.db import set_user_context
from app.models import RouteAttempt, TrainingSession, User
from app.public_models import DialogState
from tests import test_auth_postgres as fixtures

class GymTrainingTest(unittest.IsolatedAsyncioTestCase):
    asyncSetUp = fixtures.AuthPostgresTest.asyncSetUp
    asyncTearDown = fixtures.AuthPostgresTest.asyncTearDown
    login = fixtures.AuthPostgresTest.login

    async def start(self, environment="indoor", discipline="rope", day="2026-10-29"):
        headers = await self.login("9911")
        r = await self.client.post("/api/v1/trainings",headers=headers,json=dict(date=day,environment=environment,discipline=discipline))
        self.assertEqual(r.status_code,201,r.text)
        return headers,r.json()["id"]

    async def test_anonymous_routes_repeat_only_explicitly_and_are_training_local(self):
        h,tid=await self.start()
        url=f"/api/v1/trainings/{tid}/attempts"
        first=await self.client.post(url,headers=h,json=dict(grade="6а",belay="top_rope",color="красная",description="справа от арки",style="with_hangs"))
        self.assertEqual(first.status_code,201,first.text)
        a=first.json()
        second=await self.client.post(url,headers=h,json=dict(grade="6A",belay="top_rope",color="красная"))
        self.assertEqual(second.status_code,201,second.text)
        b=second.json()
        self.assertEqual((a["route_snapshot"]["name"],b["route_snapshot"]["name"]),("Трасса 1","Трасса 2"))
        repeated=await self.client.post(url,headers=h,json=dict(continue_attempt_id=a["id"],belay="top_rope",style="redpoint"))
        self.assertEqual(repeated.status_code,201,repeated.text)
        c=repeated.json()
        self.assertEqual(c["route_snapshot"],a["route_snapshot"])
        rows=(await self.conn.execute(select(RouteAttempt.route_session_key).order_by(RouteAttempt.sequence))).scalars().all()
        self.assertEqual(rows[0],rows[2]); self.assertNotEqual(rows[0],rows[1])
        self.assertEqual((c["falls"],c["hangs"]),(0,0))
        stats=(await self.client.get("/api/v1/statistics/all?environment=indoor&discipline=rope",headers=h)).json()
        self.assertEqual((stats["routesCount"],stats["attemptsCount"]),(2,3))
        await self.client.post(f"/api/v1/trainings/{tid}/finish",headers=h,json={})
        h,newtid=await self.start(day="2026-10-30")
        r=await self.client.post(f"/api/v1/trainings/{newtid}/attempts",headers=h,json=dict(continue_attempt_id=a["id"],belay="top_rope"))
        self.assertEqual(r.status_code,404)

    async def test_web_anonymous_gym_and_boulder_defaults(self):
        h,tid=await self.start(discipline="bouldering")
        # Direct API can omit belay because discipline supplies it.
        r=await self.client.post(f"/api/v1/trainings/{tid}/attempts",headers=h,json=dict(grade="6B",style="flash"))
        self.assertEqual(r.status_code,201,r.text)
        r=await self.client.post("/api/v1/web-attempts",headers=h,json=dict(training_id=tid,date="2026-10-29",grade="6A",belay="bouldering",style="not_reached"))
        self.assertEqual(r.status_code,201,r.text)
        self.assertEqual(r.json()["attempt"]["route_snapshot"]["name"],"Трасса 2")
        r=await self.client.get("/api/v1/statistics/all?discipline=bouldering",headers=h)
        self.assertEqual(r.json()["routesCount"],2)
        r=await self.client.get("/api/v1/statistics/all?discipline=rope",headers=h)
        self.assertEqual(r.json()["routesCount"],0)
        r=await self.client.get("/api/v1/trainings?environment=outdoor",headers=h)
        self.assertEqual(len(r.json()["items"]),0)
        r=await self.client.post(f"/api/v1/trainings/{tid}/attempts",headers=h,json=dict(grade="6B",belay="lead"))
        self.assertEqual(r.status_code,422)

    async def test_outdoor_still_requires_named_route_and_web_place(self):
        h,tid=await self.start(environment="outdoor")
        r=await self.client.post(f"/api/v1/trainings/{tid}/attempts",headers=h,json=dict(grade="6A",belay="lead"))
        self.assertEqual(r.status_code,422)
        r=await self.client.post("/api/v1/web-attempts",headers=h,json=dict(training_id=tid,date="2026-10-29",grade="6A",belay="lead"))
        self.assertEqual(r.status_code,422)

    async def test_telegram_indoor_draft_and_repeat_button(self):
        from app.attempt_capture import complete_facts
        from app.manual_form import handle
        from app.tool_service import _active
        h,tid=await self.start(discipline="bouldering")
        uid=(await self.client.get("/api/v1/me",headers=h)).json()["id"]
        async with AsyncSession(bind=self.conn,expire_on_commit=False,join_transaction_mode="create_savepoint") as session:
            async with session.begin():
                await set_user_context(session,uid)
                user=await session.get(User,uid)
                training=await _active(session,uid)
                reply=AsyncMock(); job=SimpleNamespace(id="gym-save",payload={"command":"6b флэш"})
                await complete_facts(session,user,job,training,dict(grade="6B",style="flash"),reply)
                source=await session.scalar(select(RouteAttempt).where(RouteAttempt.training_id==tid))
                self.assertIsNotNone(source)
                self.assertEqual(source.belay,"bouldering")
                self.assertIn("gym:repeat:",str(reply.call_args.args[3]))
                await handle(session,user,SimpleNamespace(id="repeat",payload={"command":"gym:repeat:"+source.id}),reply)
                draft=await session.get(DialogState,uid)
                self.assertEqual(draft.data["facts"]["continue_attempt_id"],source.id)
                self.assertNotIn("clean_ascent",draft.data["facts"])

    async def test_migration_adds_discipline_without_rewriting_old_attempts(self):
        import importlib.util
        from pathlib import Path
        from sqlalchemy import text
        from alembic.migration import MigrationContext
        from alembic.operations import Operations
        h,tid=await self.start()
        await self.conn.execute(text("ALTER TABLE training_sessions DROP COLUMN discipline CASCADE"))
        spec=importlib.util.spec_from_file_location("gym_migration",Path(__file__).parents[1]/"migrations/versions/20261029_0023_gym_training.py")
        migration=importlib.util.module_from_spec(spec); spec.loader.exec_module(migration)
        def run(conn):
            with Operations.context(MigrationContext.configure(conn)): migration.upgrade()
        await self.conn.run_sync(run)
        self.assertEqual(await self.conn.scalar(text("SELECT discipline FROM training_sessions WHERE id=:tid"),dict(tid=tid)),"mixed")

    async def test_gym_same_named_routes_do_not_merge_and_web_can_repeat(self):
        h,tid=await self.start(discipline="mixed")
        payload=dict(training_id=tid,date="2026-10-29",name="Красная",grade="6A",belay="lead")
        first=await self.client.post("/api/v1/web-attempts",headers=h,json=payload)
        second=await self.client.post("/api/v1/web-attempts",headers=h,json=payload)
        self.assertEqual((first.status_code,second.status_code),(201,201))
        repeated=await self.client.post("/api/v1/web-attempts",headers=h,json={**payload,"name":None,"continue_attempt_id":first.json()["attempt"]["id"],"style":"redpoint"})
        self.assertEqual(repeated.status_code,201,repeated.text)
        stats=(await self.client.get("/api/v1/statistics/all?environment=indoor",headers=h)).json()
        self.assertEqual((stats["routesCount"],stats["attemptsCount"]),(2,3))

    async def test_journal_combines_grade_and_discipline_on_same_attempt(self):
        h,tid=await self.start(discipline="mixed")
        for grade,belay in (("6A","lead"),("6B","bouldering")):
            r=await self.client.post(f"/api/v1/trainings/{tid}/attempts",headers=h,json=dict(grade=grade,belay=belay))
            self.assertEqual(r.status_code,201,r.text)
        for grade,expected in (("6A",0),("6B",1)):
            r=await self.client.get(f"/api/v1/trainings?grade={grade}&discipline=bouldering",headers=h)
            self.assertEqual(len(r.json()["items"]),expected)

    async def test_legacy_unknown_environment_uses_saved_location(self):
        from sqlalchemy import update
        h,tid=await self.start(environment="outdoor")
        r=await self.client.post("/api/v1/web-attempts",headers=h,json=dict(training_id=tid,date="2026-10-29",region="Район",sector="Сектор",name="Трасса",grade="6A",belay="lead"))
        self.assertEqual(r.status_code,201,r.text)
        await self.conn.execute(update(TrainingSession).where(TrainingSession.id==tid).values(environment="unknown"))
        for env,expected in (("outdoor",1),("indoor",0)):
            r=await self.client.get(f"/api/v1/statistics/all?environment={env}",headers=h)
            self.assertEqual(r.json()["routesCount"],expected,r.text)
            r=await self.client.get(f"/api/v1/trainings?environment={env}",headers=h)
            self.assertEqual(len(r.json()["items"]),expected,r.text)
            r=await self.client.get(f"/api/v1/statistics/grade-ascents?grade=6A&environment={env}",headers=h)
            self.assertEqual(len(r.json()["items"]),expected,r.text)
