import base64
import unittest
from unittest.mock import patch
from sqlalchemy import select, func
from tests import test_auth_postgres as fixtures
from tests.test_training_memories import MemoryStore
from tests.test_photo_storage import image_bytes
from app.models import TrainingSession, TrainingPhoto
from app.public_models import DialogState, Job, Outbox


class TrainingReflectionTest(unittest.IsolatedAsyncioTestCase):
    asyncSetUp = fixtures.AuthPostgresTest.asyncSetUp
    asyncTearDown = fixtures.AuthPostgresTest.asyncTearDown
    login = fixtures.AuthPostgresTest.login

    async def send(self, tid, text, callback=False):
        self.n = getattr(self, "n", 0) + 1
        actor = {"id": int(tid), "is_bot": False, "first_name": "Test"}
        message = {"message_id": self.n, "date": 1790000000, "chat": {"id": int(tid), "type": "private"}, "from": actor, "text": text}
        if callback:
            raw = {"callback_query": {"id": str(self.n), "from": actor, "chat_instance": "test", "message": message, "data": text}}
        else:
            raw = {"message": message}
        r = await self.client.post("/api/v1/internal/telegram/updates", headers={"X-API-Key": "test-auth-key"}, json={"update_id": self.n, **raw})
        self.assertEqual(r.status_code, 200, r.text)

    async def process(self):
        headers = {"X-API-Key": "test-auth-key"}
        r = await self.client.post("/api/v1/internal/jobs/claim", headers=headers, json={"worker_id": "fast-worker", "lane": "fast"})
        item = r.json()["item"]
        self.assertIsNotNone(item)
        r = await self.client.post(f"/api/v1/internal/jobs/fast/{item['id']}/complete", headers=headers, json={"worker_id": "fast-worker"})
        self.assertEqual(r.status_code, 200, r.text)

    async def test_queued_comment_survives_navigation_and_targets_original_training(self):
        from sqlalchemy import insert, update
        h = await self.login("2")
        r = await self.client.post("/api/v1/trainings", headers=h, json={"date": "2026-11-05"})
        tid = r.json()["id"]
        await self.client.post(f"/api/v1/trainings/{tid}/finish", headers=h, json={})
        await self.send("2", "review:open:" + tid, True)
        await self.process()
        uid = await self.conn.scalar(select(TrainingSession.user_id).where(TrainingSession.id == tid))
        await self.conn.execute(insert(Job).values(id="blocking-media", user_id=uid, lane="media",
            payload={"mutation": True, "command": "training:photo"}))
        await self.send("2", "Комментарий до перехода")
        await self.send("2", "/journal")
        await self.process()  # Read-only journal overtakes the blocked comment and clears the dialog.
        await self.conn.execute(update(Job).where(Job.id == "blocking-media").values(status="cancelled"))
        await self.client.post("/api/v1/trainings", headers=h, json={"date": "2026-11-06"})
        await self.process()
        self.assertEqual(await self.conn.scalar(select(TrainingSession.notes).where(TrainingSession.id == tid)), "Комментарий до перехода")

    async def test_finish_comments_and_photos_use_no_ai_and_capture_training(self):
        h = await self.login("2")
        start = await self.client.post("/api/v1/trainings", headers=h, json={"date": "2026-11-05"})
        tid = start.json()["id"]
        await self.send("2", "training:finish", True)
        await self.process()
        self.assertEqual(await self.conn.scalar(select(DialogState.state)), "training_reflection")
        await self.send("2", "Итог: было здорово!")
        await self.process()
        self.assertEqual(await self.conn.scalar(select(TrainingSession.notes)), "Итог: было здорово!")
        raw = {"update_id": 900, "message": {"message_id": 900, "date": 1790000000,
            "from": {"id": 2, "is_bot": False, "first_name": "Test"}, "chat": {"id": 2, "type": "private"},
            "caption": "Фото со скал", "photo": [{"file_id": "photo", "file_unique_id": "photo", "width": 120, "height": 80}]}}
        internal = {"X-API-Key": "test-auth-key"}
        r = await self.client.post("/api/v1/internal/telegram/updates", headers=internal, json=raw)
        self.assertEqual(r.status_code, 200, r.text)
        self.assertTrue((await self.client.post("/api/v1/internal/telegram/updates", headers=internal, json=raw)).json()["duplicate"])
        claimed = await self.client.post("/api/v1/internal/jobs/claim", headers=internal, json={"worker_id": "media-worker", "lane": "media"})
        item = claimed.json()["item"]
        self.assertEqual(item["payload"]["reflection_training_id"], tid)
        wrong_lane = await self.client.post(f"/api/v1/internal/jobs/fast/{item['id']}/heartbeat", headers=internal, json={"worker_id": "media-worker"})
        self.assertEqual(wrong_lane.status_code, 409)
        with patch("app.training_memories.get_store", return_value=MemoryStore()):
            body = {"worker_id": "media-worker", "photo_base64": base64.b64encode(image_bytes()).decode()}
            r = await self.client.post(f"/api/v1/internal/jobs/media/{item['id']}/complete", headers=internal, json=body)
            self.assertEqual(r.status_code, 200, r.text)
            r = await self.client.post(f"/api/v1/internal/jobs/media/{item['id']}/complete", headers=internal, json=body)
            self.assertEqual(r.status_code, 409)
        self.assertEqual(await self.conn.scalar(select(func.count()).select_from(TrainingPhoto)), 1)
        self.assertIn("Фото со скал", await self.conn.scalar(select(TrainingSession.notes)))
        self.assertEqual(await self.conn.scalar(select(func.count(Job.id)).where(Job.lane == "ai")), 0)
        await self.send("2", "review:done", True)
        await self.process()
        self.assertIsNone(await self.conn.scalar(select(DialogState.user_id)))
