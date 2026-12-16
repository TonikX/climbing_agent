"""Deterministic UI and validated intent application; no response-formatting model."""
import hashlib
import hmac
from datetime import timedelta

from fastapi import HTTPException
from sqlalchemy import delete, select, update

from app.access import decide_access, message, request_access, require_approver
from app.config import get_settings
from app.db import set_user_context
from app.models import ExternalRef, Gear, Location, TrainingSession, User
from app.public_models import AccessRequest, DeletionRecord, Job, Outbox, Usage, TelegramUpdate
from app.public_schemas import Intent
from app.telegram_format import attempts, button, menu, reply_menu, statistics, stats_menu, table_entities, active_training_actions
from app.tool_service import _active, _get_current, _get_trainings, _statistics, execute_tool, _gear_dict
from app.auth import user_payload
from app.jobs import now
from app.profile_service import ProfileService
from app.application_services import StatisticsService, TrainingService
from app.manual_form import handle as handle_manual_form
from app.attempt_management import handle as handle_attempt_management, apply_intent, dialog_set
from app.attempt_capture import save_or_ask, place
from app.catalog_capture import handle as handle_catalog
from app.gym_capture import handle as handle_gym_place
from app.gym_batch_chat import handle as handle_gym_batch


async def reply(session, job: Job, value: str, keyboard=None, suffix="", document=None, access_request_id=None, monospace_tables=False):
    actor = await session.get(User, job.user_id) if job.user_id else None
    admin = bool(actor and actor.role == "admin")
    if isinstance(keyboard, dict) and "keyboard" in keyboard:
        keyboard = reply_menu(bool(await _active(session, job.user_id)), admin=admin)
    elif isinstance(keyboard, list):
        keyboard = [[item for item in row if admin or item.get("callback_data") != "test:menu"] for row in keyboard]
        keyboard = [row for row in keyboard if row]
        if admin and any(item.get("callback_data") == "profile" for row in keyboard for item in row):
            keyboard.append([button("🧪 Тестовый режим", "test:menu")])
    if len(value) <= 3500 or document:
        await message(session, job.user_id, job.payload["chat_id"], f"job:{job.id}{suffix}", value, keyboard, document, access_request_id,
                      entities=table_entities(value) if monospace_tables else None)
    else:
        chunks, current = [], ""
        for line in value.splitlines():
            if len(current)+len(line)+1 > 3500:
                chunks.append(current)
                current = ""
            current += line[:3400]+"\n"
        chunks.append(current)
        for i, chunk in enumerate(chunks):
            await message(session, job.user_id, job.payload["chat_id"], f"job:{job.id}{suffix}:part:{i}", chunk,
                          keyboard if i == len(chunks)-1 else None,
                          entities=table_entities(chunk) if monospace_tables else None)


async def complete(session, job: Job, intent: Intent | None = None, tokens: int = 0):
    from app.training_reflection import handle as handle_reflection
    user = await session.scalar(select(User).where(User.id == job.user_id).with_for_update())
    if not user:
        raise HTTPException(404, "Account deleted")
    await set_user_context(session, user.id)
    if user.role != "admin":
        user.test_mode_enabled = False
    command = job.payload["command"]
    identity = {"user": {"id": user.id}}
    if command.startswith(("approve:", "reject:")):
        value = await decide_access(session, user, job.payload["telegram_id"], job.payload["chat_id"],
                                     command.split(":", 1)[1], command.startswith("approve:"), job.payload)
        await reply(session, job, value)
    elif command in ("/start", "/access", "access:request", "/status", "/help", "/privacy"):
        if command in ("/access", "access:request"):
            value = await request_access(session, user, job.payload["telegram_id"], job.payload.get("username"))
        elif command == "/privacy":
            value = "Журнал виден только вам. Текст и аудио для распознавания передаются в Cloud.ru. Экспорт и удаление доступны в профиле."
        else:
            status = {"active": "Доступ открыт", "pending_approval": "Ожидается подтверждение владельца", "blocked": "Доступ заблокирован"}[user.status]
            value = f"🧗 Climbing Journal\n{status}"
        keyboard = reply_menu(bool(await _active(session, user.id))) if user.status == "active" else None if user.status == "blocked" else [[button("Запросить доступ", "access:request")]]
        await reply(session, job, value, keyboard)
    elif user.status != "active":
        await reply(session, job, "Нужен доступ владельца. Подайте заявку через /start.", [[button("Запросить доступ", "access:request")]])
    elif await handle_gym_batch(session, user, job, reply):
        pass
    elif await handle_reflection(session, user, job, reply):
        pass
    elif await handle_gym_place(session, user, job, reply):
        pass
    elif await handle_catalog(session, user, job, reply):
        pass
    elif command == "training:resume" or command.startswith("rs:"):
        from app.attempt_management import training_for
        if await _active(session, user.id):
            await reply(session, job, "Уже есть текущая тренировка. Сначала завершите её.", reply_menu(True))
        elif command == "training:resume":
            training = await training_for(session, user.id, "last")
            if not training:
                await reply(session, job, "Завершённых тренировок пока нет.", menu(False))
            else:
                await reply(session, job, f"Возобновить последнюю тренировку от {training.local_date:%d.%m.%Y}?\n"
                            "Дата, место и попытки сохранятся. Длительность будет считаться от исходного начала, включая перерыв.",
                            [[button("↩️ Возобновить", f"rs:{training.id}:{training.version}")],
                             [button("Отмена", "journal")]])
        else:
            parts = command.split(":")
            if len(parts) != 3 or not parts[2].isdigit():
                raise HTTPException(422, "Invalid resume callback")
            try:
                await TrainingService.resume(session, user.id, parts[1], int(parts[2]))
            except HTTPException as exc:
                if exc.status_code not in (404, 409):
                    raise
                await reply(session, job, "Тренировка уже изменилась или больше не является последней. Откройте меню заново.", menu(False))
            else:
                from app.public_models import DialogState
                await session.execute(delete(DialogState).where(DialogState.user_id == user.id))
                await reply(session, job, "Тренировка возобновлена. Можно продолжать записывать пролазы.", reply_menu(True))
    elif await handle_attempt_management(session, user, job, reply):
        pass
    elif await handle_manual_form(session, user, job, reply):
        pass
    elif command in ("/journal", "journal"):
        await reply(session, job, "🧗 Журнал тренировок\nВыберите действие:", menu(bool(await _active(session, user.id))))
    elif command in ("/stats", "stats:menu"):
        await reply(session, job, "📊 Статистика", stats_menu())
    elif command.startswith("stats:"):
        parts = command.split(":")
        scope = {"last-training": "last_training"}.get(parts[1], parts[1])
        if scope not in ("current", "last_training", "week", "month", "progress", "grades", "locations", "projects", "records"):
            raise HTTPException(422, "Unknown statistics scope")
        filters = {"scope": scope, **identity}
        if len(parts) == 3:
            filters["dateFrom"] = parts[2]
        dto = await TrainingService.current(session, identity) if scope == "current" else await StatisticsService.read(session, filters)
        keyboard = [[button("← Статистика", "stats:menu")]]
        if dto.get("active") is not False and not (scope == "last_training" and dto.get("training") is None):
            keyboard.insert(0, [button("📋 Подробнее", "training:details:current" if scope == "current" else "training:details:last")])
        await reply(session, job, statistics(dto), keyboard, monospace_tables=True)
    elif command.startswith("training:details:"):
        current = command.endswith("current")
        if current:
            dto = await TrainingService.current(session, {**identity, "detail": "full", "includeTest": True})
            training = await _active(session, user.id)
            if not training:
                await reply(session, job, "Текущая тренировка не начата.", menu(False))
            else:
                from app.public_models import DialogState
                dialog = await session.get(DialogState, user.id)
                if not dialog or dialog.data.get("form") != "attempt_capture":
                    await dialog_set(session, user.id, "training_selected", {"form": "attempt_manage",
                        "training_id": training.id, "version": training.version, "ids": []})
                location = await place(session, training)
                heading = f"🧗 Текущая тренировка · {training.local_date:%d.%m.%Y}"
                if training.environment == "indoor":
                    heading += "\nСкалодром: " + (location["region"] or "Не указан")
                else:
                    heading += "\nРегион: " + (location["region"] or "Не указан") + "\nСектор: " + (location["sector"] or "Не указан")
                records = sorted(training.attempts, key=lambda x: x.sequence)
                keyboard = [[button(f"✏️ №{x.sequence} · {x.route_snapshot.get('name') or 'Трасса'}"[:80], "am:pick:"+x.id)] for x in records[:15]]
                if len(records) > 15:
                    keyboard.append([button("Другие попытки", "attempts:current:0")])
                keyboard.extend(active_training_actions(training))
                chunks = attempts(dto)
                for i, chunk in enumerate(chunks):
                    await reply(session, job, (heading+"\n\n" if i == 0 else "")+chunk,
                                keyboard if i == len(chunks)-1 else None, f":{i}")
        else:
            dto = (await StatisticsService.read(session, {**identity, "scope": "last_training", "detail": "full"})).get("training") or {}
            for i, chunk in enumerate(attempts(dto)):
                await reply(session, job, chunk, [[button("✏️ Изменить попытку", "attempts:last:0")],
                             [button("← Статистика", "stats:menu")]], f":{i}")
    elif command in ("training:start", "/training") or command.startswith("training:start:"):
        if await _active(session, user.id):
            await reply(session, job, "Тренировка уже начата.", menu(True))
        elif command in ("training:start", "/training"):
            await reply(session, job, "Где будет тренировка?", [
                [button("🏔 Скалы", "training:start:outdoor")],
                [button("🧗 Скалодром", "training:start:indoor")]])
        elif command == "training:start:indoor":
            await reply(session, job, "Выберите дисциплину на скалодроме:", [
                [button("🧗 Трудность", "training:start:rope")],
                [button("🪨 Боулдеринг", "training:start:bouldering")],
                [button("🔀 Смешанная", "training:start:mixed")],
                [button("← Выбор места", "training:start")]])
        else:
            mode = command.rsplit(":",1)[1]
            if mode != "outdoor":
                raise HTTPException(422,"Unknown training mode")
            await execute_tool(session, "start_climbing_training", {**identity, "startedAt": now().isoformat(),
                "environment":"outdoor", "discipline":"rope"}, job.id)
            await reply(session, job, "🧗 Тренировка начата!", reply_menu(True, admin=user.role == "admin"))
            await reply(session, job,
                "Отправьте текст или голосовое: «Гейкбаири, Кебап, Engesh 6a, нижняя страховка».\n"
                "Нужны район, сектор, трасса, категория и страховка. Недостающие данные бот уточнит.",
                [[button("📖 Как записать пролаз", "attempt:help")]], suffix=":help")
    elif command in ("training:finish", "training:finish:cancel", "/finish"):
        pending = list((await session.scalars(select(Job).where(Job.user_id == user.id, Job.id != job.id,
                   Job.lane == "ai", Job.status.in_(["pending", "processing"])).with_for_update())).all())
        if pending and command != "training:finish:cancel":
            await reply(session, job, "Есть необработанные записи. Дождитесь ответов и завершите тренировку, либо отмените их.",
                        [[button("Отменить записи и завершить", "training:finish:cancel")], [button("Вернуться", "journal")]])
        else:
            for queued in pending:
                queued.status = "cancelled"
            finished = await _active(session, user.id)
            if finished:
                await execute_tool(session, "finish_climbing_training", identity, job.id)
            from app.public_models import DialogState
            draft = await session.get(DialogState, user.id)
            if draft and draft.data.get("form") == "attempt_capture":
                await session.delete(draft)
            await reply(session, job, "Тренировка завершена.", reply_menu(False))
            if finished:
                from app.training_reflection import open_reflection
                await open_reflection(session, user, job, finished.id, reply)
    elif command in ("/profile", "profile"):
        await reply(session, job, f"👤 {user.name}\nЧасовой пояс: {user.timezone}\nТестовый режим: {'включён' if user.test_mode_enabled else 'выключен'}",
                    [[button("Имя", "profile:name"), button("Часовой пояс", "profile:timezone")], [button("Снаряжение", "gear:menu")],
                     [button("Экспорт", "profile:export")], [button("Удалить аккаунт", "profile:delete")], [button("← Главное меню", "journal")]])
    elif command in ("/gear", "gear:menu") or command.startswith("gear:menu:"):
        cursor = command.split(":", 2)[2] if command.startswith("gear:menu:") else ""
        query = select(Gear).where(Gear.user_id == user.id, Gear.id > cursor).order_by(Gear.id).limit(11)
        items = list((await session.scalars(query)).all())
        for item in items[:10]:
            await reply(session, job, f"{item.type}: {item.brand or ''} {item.model or ''}\nРазмер: {item.size or 'не указан'}\nАктивно: {'да' if item.active else 'нет'}",
                        [[button("Активировать/убрать", f"gear:toggle:{item.id}"), button("В текущую тренировку", f"gear:training:{item.id}")]], f":{item.id}")
        keyboard = [[button("Добавить", "gear:form")], [button("← Профиль", "profile")]]
        if len(items) > 10:
            keyboard.insert(0, [button("Следующая страница", f"gear:menu:{items[9].id}")])
        await reply(session, job, "Снаряжение" if items else "Снаряжения пока нет.", keyboard)
    elif command.startswith(("gear:toggle:", "gear:training:")):
        item_id = command.split(":", 2)[2]
        item = await session.scalar(select(Gear).where(Gear.id == item_id, Gear.user_id == user.id).with_for_update())
        if not item:
            raise HTTPException(404, "Gear not found")
        if command.startswith("gear:toggle:"):
            item.active = not item.active
            await reply(session, job, "Активность снаряжения обновлена.")
        else:
            active = await _active(session, user.id)
            if not active:
                await reply(session, job, "Сначала начните тренировку.", menu(False))
            else:
                if item in active.gear:
                    active.gear.remove(item)
                else:
                    active.gear.append(item)
                active.version += 1
                await reply(session, job, "Снаряжение тренировки обновлено.", menu(True))
    elif command == "profile:export":
        await reply(session, job, "Экспорт личных данных. Файл в очереди хранится до 24 часов.",
                    document=await ProfileService.export(session, user.id))
    elif command == "profile:delete":
        job.result = {"delete_confirmation": True}
        await reply(session, job, "Удалить журнал и аккаунт? Отменить удаление нельзя. Подтверждение действует 5 минут.",
                    [[button("Подтверждаю удаление", f"delete:{job.id}")], [button("Отмена", "profile")]])
    elif command.startswith("delete:"):
        confirmation = await session.scalar(select(Job).where(Job.id == command.split(":", 1)[1], Job.user_id == user.id).with_for_update())
        if not confirmation or confirmation.created_at < now()-timedelta(minutes=5) or not (confirmation.result or {}).get("delete_confirmation"):
            raise HTTPException(409, "Deletion confirmation expired")
        await ProfileService.delete(session, user.id, job.payload["telegram_id"])
        await message(session, None, job.payload["chat_id"], f"deleted:{job.id}", "Аккаунт и журнал удалены.")
        return
    elif command.startswith("test:"):
        await require_approver(session, user, job.payload["telegram_id"], job.payload["chat_id"])
        if command == "test:menu":
            await reply(session, job, "Тестовые записи не участвуют в статистике. Режим применяется к новым пролазам.\n"
                        "Для уже сохранённого пролаза откройте его редактор → «🧪 Тестовая запись» → «Да».",
                        [[button("Включить", "test:on"), button("Выключить", "test:off")]])
        elif command in ("test:on", "test:off"):
            user.test_mode_enabled = command == "test:on"
            await reply(session, job, "Тестовый режим " + ("включён" if user.test_mode_enabled else "выключен"), menu(bool(await _active(session, user.id))))
    elif command.startswith("/requests"):
        await require_approver(session, user, job.payload["telegram_id"], job.payload["chat_id"])
        cursor = command.partition(" ")[2]
        query = select(AccessRequest).where(AccessRequest.status == "pending")
        if cursor:
            query = query.where(AccessRequest.id > cursor)
        items = list((await session.scalars(query.order_by(AccessRequest.id).limit(10))).all())
        for item in items:
            target = await session.get(User, item.user_id)
            await reply(session, job, f"{item.id}\n{target.name}", [[button("Разрешить", f"approve:{item.id}"), button("Отклонить", f"reject:{item.id}")]], f":{item.id}", access_request_id=item.id)
        await reply(session, job, f"Следующая страница: /requests {items[-1].id}" if len(items) == 10 else "Конец списка.")
    elif job.lane == "ai" and intent:
        if intent.kind == "statistics":
            filters = {**identity, "scope": intent.scope, "grade": intent.grade, "environment":intent.environment, "discipline":intent.discipline,
                       "dateFrom": intent.date_from.isoformat() if intent.date_from else None,
                       "dateTo": intent.date_to.isoformat() if intent.date_to else None}
            dto = await TrainingService.current(session, identity) if intent.scope == "current" else await StatisticsService.read(session, filters)
            await reply(session, job, statistics(dto), [[button("← Статистика", "stats:menu")]], monospace_tables=True)
        elif intent.kind in ("update_attempts", "delete_attempts"):
            await apply_intent(session, user, job, intent, reply)
        elif intent.kind == "attempt" or (intent.kind == "clarify" and job.payload.get("pending_attempt")):
            # The saved draft, rather than model-written prose, determines what
            # still needs clarification. Merge any extracted facts first.
            await save_or_ask(session, user, job, intent, reply)
        else:
            await reply(session, job, intent.question or "Уточните трассу, категорию и результат попытки.")
        if job.reservation_day:
            usage = await session.scalar(select(Usage).where(Usage.scope == user.id, Usage.day == job.reservation_day).with_for_update())
            if usage:
                usage.tokens += tokens
    else:
        await reply(session, job, "Очередь AI заполнена. Дождитесь ответа или запишите попытку через форму." if command == "quota:queued" else "Используйте /journal или опишите попытку текстом/голосом.")
    job.status, job.lease_until, job.worker_id = "succeeded", None, None
