import unittest
from sqlalchemy import select
from app.models import RouteAttempt
from tests import test_gym_training as gym


class GymBatchTest(unittest.IsolatedAsyncioTestCase):
    asyncSetUp = gym.GymTrainingTest.asyncSetUp
    asyncTearDown = gym.GymTrainingTest.asyncTearDown
    login = gym.GymTrainingTest.login
    start = gym.GymTrainingTest.start

    async def test_chat_rejects_bad_series_then_saves_once(self):
        from types import SimpleNamespace
        from unittest.mock import AsyncMock
        from sqlalchemy.ext.asyncio import AsyncSession
        from app.gym_batch_chat import handle
        from app.models import User
        from app.db import set_user_context
        headers, tid = await self.start()
        uid = (await self.client.get("/api/v1/me", headers=headers)).json()["id"]
        async with AsyncSession(bind=self.conn, join_transaction_mode="create_savepoint") as session:
            await set_user_context(session, uid)
            user = await session.get(User, uid)
            reply = AsyncMock()
            job = SimpleNamespace(training_id=tid, payload={"command": "gym:batch"})
            await handle(session, user, job, reply)
            await session.flush()
            job.payload = {"command": "gym:batch:submit", "gym_batch_text":
                "6а, верхняя, да, флэш\n6в, нижняя, нет, редпоинт"}
            await handle(session, user, job, reply)
            self.assertIn("Строка 2", reply.call_args.args[2])
            self.assertIsNone(await session.scalar(select(RouteAttempt.id)))
            job.payload["gym_batch_text"] = "6а, верхняя, да, флэш\n6в, нижняя, нет, -, 2, 1"
            await handle(session, user, job, reply)
            await session.flush()
            await handle(session, user, job, reply)
            self.assertEqual(len((await session.scalars(select(RouteAttempt.id))).all()), 2)

    async def test_independent_results_and_retry(self):
        headers, tid = await self.start()
        headers["Idempotency-Key"] = "gym-series"
        url = f"/api/v1/trainings/{tid}/gym-batch"
        body = {"rows": [
            {"grade": "6а", "belay": "lead", "reached_top": True, "style": "flash", "notes": "  Красная у арки  "},
            {"grade": "6A", "belay": "top_rope", "reached_top": False, "falls": 2, "hangs": 1},
        ]}
        first = await self.client.post(url, headers=headers, json=body)
        self.assertEqual(first.status_code, 201, first.text)
        self.assertEqual((await self.client.post(url, headers=headers, json=body)).json(), first.json())
        rows = (await self.conn.execute(select(RouteAttempt.style, RouteAttempt.reached_top,
            RouteAttempt.clean_ascent, RouteAttempt.falls, RouteAttempt.hangs, RouteAttempt.belay,
            RouteAttempt.route_session_key).order_by(RouteAttempt.sequence))).all()
        self.assertEqual([r[:6] for r in rows], [
            ("flash", True, True, 0, 0, "lead"), ("not_reached", False, False, 2, 1, "top_rope")])
        self.assertNotEqual(rows[0][-1], rows[1][-1])
        notes = await self.conn.scalars(select(RouteAttempt.notes).order_by(RouteAttempt.sequence))
        self.assertEqual(list(notes), ["Красная у арки", None])

    async def test_invalid_second_row_and_foreign_training(self):
        headers, tid = await self.start(discipline="bouldering")
        url = f"/api/v1/trainings/{tid}/gym-batch"
        row = {"grade": "6B", "reached_top": True}
        body = {"rows": [row, {**row, "belay": "lead"}]}
        self.assertEqual((await self.client.post(url, headers=headers, json=body)).status_code, 422)
        self.assertIsNone(await self.conn.scalar(select(RouteAttempt.id)))
        body["rows"][1] = {**row, "style": "flash", "hangs": 1}
        self.assertEqual((await self.client.post(url, headers=headers, json=body)).status_code, 422)
        body["rows"][1] = row
        other = await self.login("9912")
        self.assertEqual((await self.client.post(url, headers=other, json=body)).status_code, 404)
        self.assertEqual((await self.client.post(url, headers=headers, json=body)).status_code, 201)
        self.assertEqual(await self.conn.scalar(select(RouteAttempt.belay)), "bouldering")
