"""Workers have no database credentials and act only on API-issued leases."""
import asyncio
import contextlib
import json
import logging
import sys
import base64
from io import BytesIO
from uuid import uuid4

import httpx
from aiogram import Bot
from aiogram.exceptions import TelegramRetryAfter, TelegramForbiddenError, TelegramNetworkError, TelegramServerError
from aiohttp import ClientError
from aiogram.types import BufferedInputFile, InlineKeyboardMarkup, ReplyKeyboardMarkup

from app.ai_provider import interpret
from app.config import get_settings

log = logging.getLogger("worker")


async def run(lane: str):
    if lane not in ("fast", "ai", "delivery", "media"):
        raise ValueError("Unknown worker lane")
    cfg, worker_id = get_settings(), str(uuid4())
    bot = Bot(cfg.telegram_bot_token.get_secret_value()) if lane in ("ai", "delivery", "media") else None
    async with httpx.AsyncClient(base_url=cfg.api_url, headers={"X-API-Key": cfg.internal_api_key.get_secret_value()}, timeout=30) as client:
        async def post(path, payload):
            response = await client.post("/api/v1/internal/" + path, json=payload)
            response.raise_for_status()
            return response.json()

        async def heartbeat(item_id):
            while True:
                await asyncio.sleep(30)
                await post(f"jobs/{lane}/{item_id}/heartbeat", {"worker_id": worker_id})

        try:
            maintenance_at = 0
            while True:
                try:
                    if lane == "fast" and asyncio.get_running_loop().time() >= maintenance_at:
                        await post("maintenance/retention", {})
                        maintenance_at = asyncio.get_running_loop().time() + 60
                    item = (await post("jobs/claim", {"lane": lane, "worker_id": worker_id}))["item"]
                except httpx.HTTPError:
                    await asyncio.sleep(2)
                    continue
                if not item:
                    await asyncio.sleep(0.5)
                    continue
                pulse = asyncio.create_task(heartbeat(item["id"]))
                result = {"worker_id": worker_id}
                retry, code = 0, "processing_failed"
                try:
                    if lane == "ai":
                        async def guard():
                            await post(f"jobs/{lane}/{item['id']}/heartbeat", {"worker_id": worker_id})
                        work = asyncio.create_task(interpret(item["payload"], bot, guard))
                        try:
                            done, _ = await asyncio.wait([work, pulse], return_when=asyncio.FIRST_COMPLETED)
                            if pulse in done:
                                pulse.result()
                            intent, tokens = await work
                        finally:
                            if not work.done():
                                work.cancel()
                                with contextlib.suppress(asyncio.CancelledError, Exception):
                                    await work
                        result.update(intent=intent.model_dump(mode="json", exclude_none=True, exclude_unset=True), tokens=tokens)
                    elif lane == "media":
                        from app.photo_storage import MAX_UPLOAD_BYTES
                        class BoundedBuffer(BytesIO):
                            def write(self, data):
                                if self.tell() + len(data) > MAX_UPLOAD_BYTES:
                                    raise ValueError("Photo too large")
                                return super().write(data)
                        info = await bot.get_file(item["payload"]["photo"]["file_id"])
                        if (info.file_size or 0) > MAX_UPLOAD_BYTES:
                            raise ValueError("Photo too large")
                        buffer = BoundedBuffer()
                        await bot.download_file(info.file_path, destination=buffer, timeout=20)
                        result["photo_base64"] = base64.b64encode(buffer.getvalue()).decode("ascii")
                    elif lane == "delivery":
                        payload = item["payload"]
                        raw_markup = payload.get("reply_markup")
                        markup_type = ReplyKeyboardMarkup if raw_markup and "keyboard" in raw_markup else InlineKeyboardMarkup
                        markup = markup_type.model_validate(raw_markup) if raw_markup else None
                        if "callback_id" in payload:
                            await bot.answer_callback_query(payload["callback_id"])
                        elif "document" in payload:
                            document = BufferedInputFile(json.dumps(payload["document"], ensure_ascii=False).encode(), "climbing-journal.json")
                            sent = await bot.send_document(item["chat_id"], document, caption=payload["text"][:1000])
                            result["telegram_message_id"] = sent.message_id
                        else:
                            sent = await bot.send_message(item["chat_id"], payload["text"], reply_markup=markup,
                                                          entities=payload.get("entities"))
                            result["telegram_message_id"] = sent.message_id
                    if pulse.done():
                        pulse.result()  # Do not apply a result after heartbeat failure.
                    await post(f"jobs/{lane}/{item['id']}/complete", result)
                    log.info("completed lane=%s item=%s", lane, item["id"])
                except TelegramRetryAfter as exc:
                    retry, code = min(int(exc.retry_after)+1, 3600), "telegram_rate_limit"
                except TelegramForbiddenError:
                    code = "telegram_forbidden"
                except httpx.HTTPStatusError as exc:
                    code = "upstream_http"
                    if exc.response.status_code == 429 or exc.response.status_code >= 500:
                        try:
                            retry = min(max(int(exc.response.headers.get("Retry-After", "10")), 1), 3600)
                        except ValueError:
                            retry = 10
                except (httpx.TransportError, TimeoutError, TelegramNetworkError, TelegramServerError, ClientError):
                    retry, code = 10, "network_timeout"
                except Exception:
                    code = "invalid_result"
                else:
                    code = ""
                finally:
                    pulse.cancel()
                    with contextlib.suppress(asyncio.CancelledError, Exception):
                        await pulse
                if code:
                    # Log only identifiers/codes: exception strings can contain bot tokens/audio URLs.
                    log.warning("failed lane=%s item=%s code=%s", lane, item["id"], code)
                    with contextlib.suppress(httpx.HTTPError):
                        await post(f"jobs/{lane}/{item['id']}/fail", {"worker_id": worker_id, "code": code, "retry_seconds": retry})
        finally:
            if bot:
                await bot.session.close()


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    logging.getLogger("httpx").setLevel(logging.WARNING)
    asyncio.run(run(sys.argv[1]))
