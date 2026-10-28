import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock
from sqlalchemy import insert, select
from sqlalchemy.ext.asyncio import AsyncSession
from app.models import Location, Section, Route, RouteAttempt, User
from app.public_models import DialogState
from app.db import set_user_context
from tests import test_auth_postgres as fixtures

class RouteReplacementTest(unittest.IsolatedAsyncioTestCase):
    asyncSetUp = fixtures.AuthPostgresTest.asyncSetUp
    asyncTearDown = fixtures.AuthPostgresTest.asyncTearDown
    login = fixtures.AuthPostgresTest.login

    async def prepare(self):
        headers = await self.login("9911")
        created = await self.client.post("/api/v1/web-attempts", headers=headers, json={
            "date":"2026-10-23", "region":"Old area", "sector":"Old sector", "name":"Old route",
            "grade":"6A", "style":"flash", "belay":"lead"})
        self.assertEqual(created.status_code, 201, created.text)
        tid, aid = created.json()["trainingId"], created.json()["attempt"]["id"]
        ended = await self.client.post(f"/api/v1/trainings/{tid}/finish", headers=headers, json={})
        await self.conn.execute(insert(Location).values(id="shared",name="New area",type="outdoor",visibility="public"))
        await self.conn.execute(insert(Section).values(id="shared-sector",location_id="shared",name="New sector",type="sector"))
        await self.conn.execute(insert(Route).values(id="shared-route",section_id="shared-sector",name="New route",grade="6B+"))
        return headers, tid, aid, ended.json()["version"]

    async def test_catalogue_switch_updates_link_and_snapshot_preserves_attempt(self):
        headers, tid, aid, version = await self.prepare()
        payload = {"expected_version":version,"route_id":"shared-route"}
        keyed = {**headers,"Idempotency-Key":"replace-route"}
        for _ in range(2):
            response = await self.client.patch(f"/api/v1/attempts/{aid}", headers=keyed, json=payload)
            self.assertEqual(response.status_code, 200, response.text)
            self.assertEqual(response.json()["version"], version+1)
        detail = (await self.client.get(f"/api/v1/trainings/{tid}", headers=headers)).json()
        self.assertEqual(detail["status"], "completed")
        row = detail["attempts"][0]
        self.assertEqual(row["route_snapshot"], {"name":"New route","grade":"6B+","areaId":"shared","sectorId":"shared-sector"})
        self.assertEqual((row["style"],row["belay"],row["clean_ascent"]), ("flash","lead",True))
        self.assertEqual(await self.conn.scalar(select(RouteAttempt.route_id)), "shared-route")
        stale = await self.client.patch(f"/api/v1/attempts/{aid}", headers=headers,json=payload)
        self.assertEqual(stale.status_code,409)
        other = await self.login("9912")
        forbidden = await self.client.patch(f"/api/v1/attempts/{aid}",headers=other,json={**payload,"expected_version":version+1})
        self.assertEqual(forbidden.status_code,404)
        owner = (await self.client.get("/api/v1/me",headers=other)).json()["id"]
        await self.conn.execute(insert(Location).values(id="foreign",name="Private",type="outdoor",visibility="private",owner_id=owner))
        await self.conn.execute(insert(Section).values(id="foreign-sector",location_id="foreign",name="Private",type="sector"))
        await self.conn.execute(insert(Route).values(id="foreign-route",section_id="foreign-sector",name="Private",grade="7A"))
        forbidden = await self.client.patch(f"/api/v1/attempts/{aid}",headers=headers,json={"expected_version":version+1,"route_id":"foreign-route"})
        self.assertEqual(forbidden.status_code,404)

    async def test_custom_name_creates_owned_copy_without_changing_public_route(self):
        headers,tid,aid,version = await self.prepare()
        response = await self.client.patch(f"/api/v1/attempts/{aid}",headers=headers,json={"expected_version":version,"route_id":"shared-route"})
        self.assertEqual(response.status_code,200,response.text)
        response = await self.client.patch(f"/api/v1/attempts/{aid}",headers=headers,
            json={"expected_version":response.json()["version"],"route_id":None,"name":"My route"})
        self.assertEqual(response.status_code,200,response.text)
        self.assertEqual(await self.conn.scalar(select(Route.name).where(Route.id=="shared-route")),"New route")
        link = await self.conn.scalar(select(RouteAttempt.route_id))
        self.assertNotEqual(link,"shared-route")
        private = (await self.conn.execute(select(Route.name,Location.visibility,Location.owner_id).select_from(Route).join(Section).join(Location).where(Route.id==link))).one()
        self.assertEqual(private[:2],("My route","private"))
        self.assertEqual(private[2],(await self.client.get("/api/v1/me",headers=headers)).json()["id"])

    async def test_telegram_search_and_pick_on_completed_training(self):
        from app.attempt_management import handle, dialog_set
        headers,tid,aid,version = await self.prepare()
        uid = (await self.client.get("/api/v1/me",headers=headers)).json()["id"]
        async with AsyncSession(bind=self.conn,expire_on_commit=False,join_transaction_mode="create_savepoint") as session:
            async with session.begin():
                await set_user_context(session,uid)
                user = await session.get(User,uid)
                await dialog_set(session,uid,"attempt_edit",dict(form="attempt_manage",training_id=tid,version=version,ids=[aid],editor_token="editor"))
                reply=AsyncMock()
                async def send(command):
                    self.assertTrue(await handle(session,user,SimpleNamespace(id="job",lane="fast",payload={"command":command}),reply))
                await send("am:route:editor")
                await send("New route")
                state=await session.get(DialogState,uid)
                index=state.data["route_ids"].index("shared-route")
                await send(f"am:rp:{state.data['route_token']}:{index}")
                item=await session.get(RouteAttempt,aid)
                self.assertEqual(item.route_id,"shared-route")
                self.assertTrue(reply.call_args.args[2].startswith("Трасса изменена."))

                await send("am:pick:"+aid)
                state=await session.get(DialogState,uid)
                await send("am:rn:"+state.data["editor_token"])
                await send("My Telegram route")
                self.assertNotEqual(item.route_id,"shared-route")
                self.assertEqual(item.route_snapshot["name"],"My Telegram route")
