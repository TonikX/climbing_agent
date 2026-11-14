from types import SimpleNamespace
import unittest
from unittest.mock import patch

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.access import telegram_user
from app.models import ExternalRef, User
from app.public_models import AccessRequest, AuditEvent
from tests import test_auth_postgres as fixtures


class OpenRegistrationTest(unittest.IsolatedAsyncioTestCase):
    asyncSetUp = fixtures.AuthPostgresTest.asyncSetUp
    asyncTearDown = fixtures.AuthPostgresTest.asyncTearDown
    async def test_new_telegram_user_is_active_without_request(self):
        with patch("app.access.get_settings", return_value=SimpleNamespace(open_registration=True)):
            async with AsyncSession(bind=self.conn, expire_on_commit=False,
                                    join_transaction_mode="create_savepoint") as session:
                user = await telegram_user(session, "990001", "Новый")
                await session.commit()
                self.assertEqual(user.status, "active")
                self.assertEqual(await self.conn.scalar(select(ExternalRef.external_id).where(
                    ExternalRef.user_id == user.id)), "990001")
                self.assertEqual(await self.conn.scalar(select(AuditEvent.action).where(
                    AuditEvent.subject_id == user.id)), "access:open-registration")
                self.assertEqual(await self.conn.scalar(select(AccessRequest.id).where(
                    AccessRequest.user_id == user.id)), None)

    async def test_pending_account_is_activated_and_request_is_closed(self):
        async with AsyncSession(bind=self.conn, expire_on_commit=False,
                                join_transaction_mode="create_savepoint") as fixture:
            user = User(name="Старый", status="pending_approval")
            fixture.add(user)
            await fixture.flush()
            fixture.add(ExternalRef(system="telegram", entity_type="user",
                                    external_id="990002", user_id=user.id))
            request = AccessRequest(user_id=user.id, status="pending")
            fixture.add(request)
            await fixture.commit()
            uid = user.id
        with patch("app.access.get_settings", return_value=SimpleNamespace(open_registration=True)):
            async with AsyncSession(bind=self.conn, expire_on_commit=False,
                                    join_transaction_mode="create_savepoint") as session:
                current = await telegram_user(session, "990002", "Старый")
                await session.commit()
                self.assertEqual(current.status, "active")
        self.assertEqual(await self.conn.scalar(select(AccessRequest.status).where(
            AccessRequest.user_id == uid)), "approved")
        self.assertEqual(await self.conn.scalar(select(User.status).where(User.id == uid)), "active")

    async def test_internal_telegram_login_registers_active_user(self):
        with patch("app.access.get_settings", return_value=SimpleNamespace(open_registration=True)):
            result = await self.client.post("/api/v1/internal/auth/telegram",
                json={"telegram_id": "990003"}, headers={"X-API-Key": "test-auth-key"})
        self.assertEqual(result.status_code, 200, result.text)
        self.assertEqual(await self.conn.scalar(select(User.status).join(
            ExternalRef, ExternalRef.user_id == User.id).where(
            ExternalRef.external_id == "990003")), "active")
