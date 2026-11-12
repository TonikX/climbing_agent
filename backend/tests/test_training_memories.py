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

    async def test_post_suggestion_uses_text_only_real_stats_and_shared_budget(self):
        import json
        import httpx
        from pydantic import SecretStr
        from sqlalchemy.ext.asyncio import async_sessionmaker
        from app.config import get_settings
        from app.models import Location, Route, RouteAttempt, Section, TrainingSession
        from app.public_models import Usage

        owner, other = await self.login("7301"), await self.login("7302")
        tid = await self.make_training(owner)
        second_tid = await self.make_training(owner)
        foreign_tid = await self.make_training(other)
        await self.conn.execute(Location.__table__.insert(), {
            "id": "post-area", "type": "outdoor", "visibility": "public",
            "name": "Гейкбаири", "region": "Анталья",
        })
        await self.conn.execute(Section.__table__.insert(), {
            "id": "post-sector", "location_id": "post-area", "type": "sector", "name": "Кебап",
        })
        await self.conn.execute(Route.__table__.insert(), {
            "id": "post-route", "section_id": "post-sector", "name": "Engesh",
        })
        engesh = {"name": "Engesh", "grade": "6A", "areaId": "post-area", "sectorId": "post-sector"}
        await self.conn.execute(RouteAttempt.__table__.insert(), [
            {"training_id": tid, "sequence": 1, "attempts": 3, "belay": "lead", "reached_top": True,
             "clean_ascent": True, "is_test": False, "route_snapshot": engesh,
             "route_id": "post-route", "route_session_key": "post-first", "style": "redpoint"},
            {"training_id": tid, "sequence": 2, "attempts": 99, "belay": "lead", "reached_top": True,
             "clean_ascent": True, "is_test": True, "route_snapshot": {"name": "Тестовая трасса"},
             "route_id": None, "route_session_key": None, "style": "unknown"},
            {"training_id": tid, "sequence": 3, "attempts": 2, "belay": "top_rope", "reached_top": True,
             "clean_ascent": False, "is_test": False,
             "route_snapshot": {"name": "Другая трасса", "grade": "6B", "sectorId": "post-sector"},
             "route_id": None, "route_session_key": None, "style": "with_hangs"},
            {"training_id": tid, "sequence": 4, "attempts": 1, "belay": "top_rope", "reached_top": True,
             "clean_ascent": True, "is_test": False, "route_snapshot": engesh,
             "route_id": "post-route", "route_session_key": "post-repeat", "style": "unknown"},
        ])
        await self.conn.execute(TrainingSession.__table__.update().where(TrainingSession.id == tid)
                                .values(notes="Хороший день на скалах"))
        calls = []

        def provider(request):
            calls.append(json.loads(request.content))
            return httpx.Response(200, json={"choices": [{"message": {"content": "Мой день на скалах."}}],
                                             "usage": {"total_tokens": 123}})

        cfg = get_settings().model_copy(update={"cloudru_api_key": SecretStr("mock-key"),
            "cloudru_model": "deepseek-ai/DeepSeek-V4-Flash",
            "ai_daily_budget_units": 1000, "ai_post_reservation_units": 1000})
        factory = async_sessionmaker(bind=self.conn, join_transaction_mode="create_savepoint", expire_on_commit=False)
        upstream = httpx.AsyncClient(transport=httpx.MockTransport(provider))
        endpoint = f"/api/v1/trainings/{tid}/post-suggestion"
        with (
            patch("app.training_post_ai.get_settings", return_value=cfg),
            patch("app.jobs.get_settings", return_value=cfg),
            patch("app.training_post_ai.ControlSessionFactory", factory),
            patch("app.training_memories.get_store", side_effect=AssertionError("Caption must not access photos")),
            patch("app.training_post_ai.httpx.AsyncClient", return_value=upstream),
        ):
            denied = await self.client.post(endpoint, headers=other)
            self.assertEqual(denied.status_code, 404)
            denied = await self.client.post(endpoint, headers=owner, json={"additional_training_ids": [foreign_tid]})
            self.assertEqual(denied.status_code, 404)
            self.assertFalse(calls)
            result = await self.client.post(endpoint, headers=owner,
                json={"additional_training_ids": [second_tid, tid], "photo_ids": ["legacy-photo-id"]})
            self.assertEqual(result.status_code, 200, result.text)
            self.assertEqual(result.json()["caption"], "Мой день на скалах.")
            over_budget = await self.client.post(endpoint, headers=owner)
            self.assertEqual(over_budget.status_code, 429)
        self.assertEqual(len(calls), 1)
        self.assertEqual(calls[0]["model"], cfg.cloudru_model)
        content = calls[0]["messages"][1]["content"]
        self.assertIsInstance(content, str)
        self.assertNotIn("legacy-photo-id", content)
        summaries = json.loads(content)["trainings"]
        self.assertEqual(len(summaries), 2)
        facts, empty = sorted(summaries, key=lambda summary: -summary["attempts"])
        self.assertEqual(empty["routes_tried"], 0)
        self.assertEqual((facts["attempts"], facts["routes_tried"], facts["routes_reached_top"],
                          facts["routes_clean"]), (6, 2, 2, 1))
        self.assertEqual(facts["comment"], "Хороший день на скалах")
        self.assertEqual(facts["places"], [{"region": "Анталья", "area": "Гейкбаири", "sector": "Кебап"}])
        self.assertEqual([(row["name"], row["belay"], row["clean_ascent"], row["style"], row["sector"])
                          for row in facts["ascents"]],
                         [("Engesh", "lead", True, "redpoint", "Кебап"),
                          ("Другая трасса", "top_rope", False, "with_hangs", "Кебап"),
                          ("Engesh", "top_rope", True, None, "Кебап")])
        self.assertEqual(await self.conn.scalar(select(Usage.budget_units).where(Usage.scope == "global")), 1000)
    async def make_training(self, h, *, finish=True):
        r = await self.client.post("/api/v1/trainings", headers=h, json={"date": "2026-11-05"})
        self.assertEqual(r.status_code, 201, r.text)
        tid = r.json()["id"]
        if finish:
            await self.client.post(f"/api/v1/trainings/{tid}/finish", headers=h, json={})
        return tid

    async def test_telegram_post_queues_ordered_photos_for_owner_and_serves_only_leased_selection(self):
        from app.public_models import Outbox

        owner, other = await self.login("7301"), await self.login("7302")
        tid = await self.make_training(owner)
        second_tid = await self.make_training(owner)
        store = MemoryStore()
        ids = []
        with patch("app.training_memories.get_store", return_value=store):
            for number in range(3):
                photo_tid = second_tid if number == 2 else tid
                response = await self.client.post(f"/api/v1/trainings/{photo_tid}/photos",
                    headers={**owner, "Idempotency-Key": f"telegram-photo-{number}"},
                    content=image_bytes(size=(80 + number, 60)))
                self.assertEqual(response.status_code, 201, response.text)
                ids.append(response.json()["id"])

        path = f"/api/v1/trainings/{tid}/telegram-posts"
        command = {"text": "Общий пост", "photo_ids": [ids[2], ids[0]],
                   "additional_training_ids": [second_tid]}
        headers = {**owner, "Idempotency-Key": "share-post"}
        rejected = await self.client.post(path, headers={**other, "Idempotency-Key": "foreign"}, json=command)
        self.assertEqual(rejected.status_code, 404)
        rejected = await self.client.post(path, headers={**owner, "Idempotency-Key": "outside-scope"},
                                          json={"text": command["text"], "photo_ids": command["photo_ids"]})
        self.assertEqual(rejected.status_code, 404)
        result = await self.client.post(path, headers=headers, json=command)
        self.assertEqual(result.status_code, 202, result.text)
        repeated = await self.client.post(path, headers=headers, json=command)
        self.assertEqual(repeated.json(), result.json())
        row = (await self.conn.execute(select(Outbox.__table__).where(
            Outbox.payload["post_delivery_id"].astext == result.json()["delivery_id"],
        ))).mappings().one()
        self.assertEqual(row["chat_id"], "7301")
        self.assertEqual(row["payload"]["photo_ids"], [ids[2], ids[0]])
        self.assertEqual(row["payload"]["text"], command["text"])
        status_url = f"{path}/{result.json()['delivery_id']}"
        self.assertEqual((await self.client.get(status_url, headers=owner)).json()["status"], "queued")
        self.assertEqual((await self.client.get(status_url, headers=other)).status_code, 404)

        internal = {"X-API-Key": "test-auth-key"}
        worker = {"worker_id": "post-worker"}
        claim = await self.client.post("/api/v1/internal/jobs/claim", headers=internal,
                                       json={**worker, "lane": "delivery"})
        self.assertEqual(claim.json()["item"]["id"], row["id"])
        photo_url = f"/api/v1/internal/jobs/delivery/{row['id']}/post-photos"
        denied = await self.client.post(f"{photo_url}/{ids[0]}", headers=internal,
                                        json={"worker_id": "different-worker"})
        self.assertEqual(denied.status_code, 409)
        excluded = await self.client.post(f"{photo_url}/{ids[1]}", headers=internal, json=worker)
        self.assertEqual(excluded.status_code, 404)
        with patch("app.photo_storage.get_store", return_value=store):
            image = await self.client.post(f"{photo_url}/{ids[2]}", headers=internal, json=worker)
        self.assertEqual(image.status_code, 200, image.text if image.status_code != 200 else "")
        self.assertEqual(image.headers["content-type"], "image/jpeg")
        start = await self.client.post(f"/api/v1/internal/jobs/delivery/{row['id']}/post-start",
                                      headers=internal, json=worker)
        self.assertEqual(start.status_code, 200, start.text)
        delivered = await self.client.post(f"/api/v1/internal/jobs/delivery/{row['id']}/complete",
                                           headers=internal, json={**worker, "telegram_message_id": 123})
        self.assertEqual(delivered.status_code, 200, delivered.text)
        self.assertEqual((await self.client.get(status_url, headers=owner)).json()["status"], "sent")

        second = await self.client.post(path, headers={**owner, "Idempotency-Key": "second-post"},
                                        json={"text": "Другой пост", "photo_ids": []})
        claim = await self.client.post("/api/v1/internal/jobs/claim", headers=internal,
                                       json={**worker, "lane": "delivery"})
        item = f"/api/v1/internal/jobs/delivery/{claim.json()['item']['id']}"
        self.assertEqual((await self.client.post(item + "/post-start", headers=internal, json=worker)).status_code, 200)
        lost = await self.client.post(item + "/fail", headers=internal,
                                      json={**worker, "code": "network_timeout", "retry_seconds": 10})
        self.assertEqual(lost.status_code, 200, lost.text)
        status = await self.client.get(f"{path}/{second.json()['delivery_id']}", headers=owner)
        self.assertEqual(status.json(), {"status": "failed", "error": "telegram_delivery_unconfirmed"})

    async def test_story_delivery_uses_expiring_media_and_the_owners_chat(self):
        from urllib.parse import parse_qs, urlsplit
        from app.public_models import Outbox
        from app.story_media import STORY_LIFETIME
        from time import time

        owner, other = await self.login("7301"), await self.login("7302")
        tid = await self.make_training(owner)
        url = f"/api/v1/trainings/{tid}/telegram-stories"
        store = MemoryStore()
        headers = {**owner, "Idempotency-Key": "send-story"}
        image = image_bytes(size=(1080, 1920))
        with (
            patch("app.story_media.web_origin", return_value="https://journal.example"),
            patch("app.story_media.get_store", return_value=store),
        ):
            rejected = await self.client.post(url, headers={**other, "Idempotency-Key": "foreign"}, content=image)
            self.assertEqual(rejected.status_code, 404)
            invalid = await self.client.post(url, headers=headers, content=image_bytes())
            self.assertEqual(invalid.status_code, 422)
            created = await self.client.post(url, headers=headers, content=image)
            self.assertEqual(created.status_code, 202, created.text)
            replay = await self.client.post(url, headers=headers, content=image)
            self.assertEqual(created.json(), replay.json())
            self.assertEqual(len(store.objects), 1)
            row = (await self.conn.execute(select(Outbox.__table__))).mappings().one()
            self.assertEqual(row["chat_id"], "7301")
            launch = row["payload"]["reply_markup"]["inline_keyboard"][0][0]["web_app"]["url"]
            token = parse_qs(urlsplit(launch).query)["story"][0]
            media = f"/api/v1/trainings/story-media/{token}"
            available = await self.client.get(media)
            self.assertEqual(available.status_code, 200)
            self.assertEqual(available.headers["content-type"], "image/jpeg")
            self.assertIn("no-store", available.headers["cache-control"])
            tampered = media[:-1] + ("0" if media[-1] != "0" else "1")
            self.assertEqual((await self.client.get(tampered)).status_code, 404)
            with patch("app.story_media.time", return_value=time() + STORY_LIFETIME + 5):
                self.assertEqual((await self.client.get(media)).status_code, 404)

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
