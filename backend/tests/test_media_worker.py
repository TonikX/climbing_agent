import asyncio
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch
from aiogram.exceptions import TelegramNetworkError, TelegramServerError
from aiogram.methods import GetFile
from aiohttp import ClientConnectionError
from app.config import get_settings
from app.worker import run


class MediaWorkerTest(unittest.IsolatedAsyncioTestCase):
    async def test_transient_telegram_download_errors_are_retried(self):
        method = GetFile(file_id="test")
        for error in (TelegramNetworkError(method, "temporary"), TelegramServerError(method, "temporary"), ClientConnectionError("temporary")):
            with self.subTest(error=type(error).__name__):
                failures = []
                claims = 0
                async def post(path, json):
                    nonlocal claims
                    if path.endswith("/claim"):
                        claims += 1
                        if claims > 1:
                            raise asyncio.CancelledError()
                        value = {"item": {"id": "photo-job", "payload": {"photo": {"file_id": "test"}}}}
                    else:
                        failures.append(json)
                        value = {"ok": True}
                    return SimpleNamespace(raise_for_status=lambda: None, json=lambda: value)
                client = AsyncMock()
                client.__aenter__.return_value = client
                client.post.side_effect = post
                bot = SimpleNamespace(get_file=AsyncMock(side_effect=error), session=SimpleNamespace(close=AsyncMock()))
                cfg = get_settings().model_copy(update={"telegram_bot_token": "unused"})
                # Preserve SecretStr for the worker's existing configuration interface.
                from pydantic import SecretStr
                cfg.telegram_bot_token = SecretStr("123:test")
                with patch("app.worker.get_settings", return_value=cfg), patch("app.worker.Bot", return_value=bot), patch("app.worker.httpx.AsyncClient", return_value=client):
                    with self.assertRaises(asyncio.CancelledError):
                        await run("media")
                self.assertEqual(failures[0]["retry_seconds"], 10)
                self.assertEqual(failures[0]["code"], "network_timeout")
