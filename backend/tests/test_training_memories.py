import unittest
from unittest.mock import patch
from sqlalchemy import select
from app.models import User
from tests import test_auth_postgres as fixtures
from tests.test_photo_storage import image_bytes


class MemoryStore:
    def __init__(self):
        self.objects = {}

    def put(self, key, data):
        self.objects[key] = data

    def get(self, key):
        return self.objects[key]

    def delete(self, keys):
        for key in keys:
            self.objects.pop(key, None)


class TrainingMemoriesTest(unittest.IsolatedAsyncioTestCase):
    asyncSetUp = fixtures.AuthPostgresTest.asyncSetUp
    asyncTearDown = fixtures.AuthPostgresTest.asyncTearDown
    login = fixtures.AuthPostgresTest.login
    async def make_training(self, h, *, finish=True):
        r = await self.client.post("/api/v1/trainings", headers=h, json={"date": "2026-11-05"})
        self.assertEqual(r.status_code, 201, r.text)
        tid = r.json()["id"]
        if finish:
            await self.client.post(f"/api/v1/trainings/{tid}/finish", headers=h, json={})
        return tid

    async def test_comment_is_versioned_and_private_even_without_s3(self):
        a, b = await self.login("7301"), await self.login("7302")
        tid = await self.make_training(a)
        url = f"/api/v1/trainings/{tid}/memories"
        r = await self.client.get(url, headers=a)
        self.assertEqual(r.status_code, 200, r.text)
        version = r.json()["version"]
        r = await self.client.patch(url, headers=a, json={"expected_version": version, "comment": "Хорошая тренировка"})
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual(r.json()["comment"], "Хорошая тренировка")
        r = await self.client.patch(url, headers=a, json={"expected_version": version, "comment": "устарело"})
        self.assertEqual(r.status_code, 409)
        self.assertEqual((await self.client.get(url, headers=b)).status_code, 404)
        training = (await self.client.get(f"/api/v1/trainings/{tid}", headers=a)).json()
        self.assertEqual(training["notes"], "Хорошая тренировка")

    async def test_photos_are_private_retry_safe_and_deletable(self):
        a, b = await self.login("7301"), await self.login("7302")
        tid = await self.make_training(a, finish=False)
        url = f"/api/v1/trainings/{tid}/photos"
        raw = image_bytes()
        store = MemoryStore()
        with patch("app.training_memories.get_store", return_value=store):
            upload = {**a, "Content-Type": "image/jpeg", "Idempotency-Key": "one-photo"}
            r = await self.client.post(url, headers=upload, content=raw)
            self.assertEqual(r.status_code, 201, r.text)
            photo = r.json()
            finished = await self.client.post(f"/api/v1/trainings/{tid}/finish", headers=a, json={})
            self.assertEqual(finished.status_code, 200, finished.text)
            again = await self.client.post(url, headers=upload, content=raw)
            self.assertEqual(again.json()["id"], photo["id"])
            self.assertEqual(len(store.objects), 2)
            different = await self.client.post(url, headers=upload, content=image_bytes(size=(80, 80)))
            self.assertEqual(different.status_code, 409)
            image_url = photo["thumbnail_url"]
            self.assertEqual((await self.client.get(image_url, headers=b)).status_code, 404)
            own = await self.client.get(image_url, headers=a)
            self.assertEqual(own.headers["content-type"], "image/jpeg")
            self.assertIn("no-store", own.headers["cache-control"])
            r = await self.client.delete(f"{url}/{photo['id']}", headers=b)
            self.assertEqual(r.status_code, 404)
            r = await self.client.delete(f"{url}/{photo['id']}", headers=a)
            self.assertEqual(r.status_code, 204, r.text)
            self.assertEqual((await self.client.get(image_url, headers=a)).status_code, 404)

    async def test_limits_and_unconfigured_storage_do_not_create_rows(self):
        from app.models import TrainingPhoto
        from sqlalchemy import func
        h = await self.login("7301")
        tid = await self.make_training(h)
        url = f"/api/v1/trainings/{tid}/photos"
        with patch("app.training_memories.get_store", return_value=MemoryStore()):
            r = await self.client.post(url, headers={**h, "Idempotency-Key": "bad"}, content=b"not an image")
            self.assertEqual(r.status_code, 422)
            with patch("app.training_memories.MAX_PHOTOS", 0):
                r = await self.client.post(url, headers={**h, "Idempotency-Key": "full"}, content=image_bytes())
                self.assertEqual(r.status_code, 409)
        from fastapi import HTTPException
        with patch("app.training_memories.get_store", side_effect=HTTPException(503, "Storage disabled")):
            r = await self.client.post(url, headers={**h, "Idempotency-Key": "disabled"}, content=image_bytes())
            self.assertEqual(r.status_code, 503)
        self.assertEqual(await self.conn.scalar(select(func.count()).select_from(TrainingPhoto)), 0)

    async def test_migration_enforces_photo_row_security(self):
        import importlib.util
        from pathlib import Path
        from alembic.operations import Operations
        from alembic.migration import MigrationContext
        from sqlalchemy import text
        await self.conn.execute(text("DROP TABLE training_photos"))
        spec = importlib.util.spec_from_file_location("photo_migration", Path(__file__).parents[1] / "migrations/versions/20261105_0024_training_photos.py")
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        def upgrade(conn):
            with Operations.context(MigrationContext.configure(conn)):
                module.upgrade()
        await self.conn.run_sync(upgrade)
        a, b = await self.login("7301"), await self.login("7302")
        tid = await self.make_training(a)
        uid = (await self.client.get("/api/v1/me", headers=a)).json()["id"]
        other = (await self.client.get("/api/v1/me", headers=b)).json()["id"]
        with patch("app.training_memories.get_store", return_value=MemoryStore()):
            r = await self.client.post(f"/api/v1/trainings/{tid}/photos", headers={**a, "Idempotency-Key": "rls"}, content=image_bytes())
            self.assertEqual(r.status_code, 201, r.text)
        await self.conn.execute(text("GRANT USAGE ON SCHEMA " + self.conn.dialect.identifier_preparer.quote(
            await self.conn.scalar(text("SELECT current_schema()"))) + " TO climbing_runtime"))
        await self.conn.execute(text("GRANT SELECT ON users, training_sessions TO climbing_runtime"))
        await self.conn.execute(text("SET LOCAL ROLE climbing_runtime"))
        await self.conn.execute(text("SELECT set_config('app.user_id', :uid, true)"), {"uid": uid})
        self.assertEqual(await self.conn.scalar(text("SELECT count(*) FROM training_photos")), 1)
        await self.conn.execute(text("SELECT set_config('app.user_id', :uid, true)"), {"uid": other})
        self.assertEqual(await self.conn.scalar(text("SELECT count(*) FROM training_photos")), 0)
        await self.conn.execute(text("RESET ROLE"))
