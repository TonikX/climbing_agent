import json
import unittest
from types import SimpleNamespace
from unittest.mock import patch

import httpx
from pydantic import SecretStr

from app.bot import app


class TelegramWebhookTest(unittest.IsolatedAsyncioTestCase):
    async def test_callback_with_link_preview_reaches_internal_api(self):
        private_chat = {"id": 42, "type": "private"}
        user = {"id": 42, "is_bot": False, "first_name": "Test"}
        payload = {"update_id": 987, "callback_query": {
            "id": "test-callback", "from": user, "chat_instance": "test-chat", "data": "journal",
            "message": {"message_id": 12, "date": 1790000000, "chat": private_chat,
                        "text": "https://example.com", "link_preview_options": {"is_disabled": False}},
        }}
        forwarded = []

        def receive(request):
            forwarded.append((request.headers["content-type"], json.loads(request.content)))
            return httpx.Response(200, json={"accepted": True})

        settings = SimpleNamespace(telegram_webhook_secret=SecretStr("test-secret"))
        async with httpx.AsyncClient(transport=httpx.MockTransport(receive), base_url="http://api") as internal:
            with patch("app.bot.get_settings", return_value=settings), patch.object(app.state, "client", internal, create=True):
                async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://bot") as client:
                    result = await client.post("/telegram/webhook", json=payload,
                        headers={"X-Telegram-Bot-Api-Secret-Token": "test-secret"})
        self.assertEqual(result.json(), {"ok": True})
        self.assertEqual(forwarded, [("application/json", payload)])
