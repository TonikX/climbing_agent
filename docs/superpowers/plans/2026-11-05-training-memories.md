# Training memories Implementation Plan

> **For agentic workers:** Use superpowers:executing-plans to implement this plan inline; track steps below.

**Goal:** Добавлять приватные фотографии и общий комментарий после завершения тренировки.
**Architecture:** PostgreSQL хранит ссылки и владельцев; закрытый S3 — нормализованные JPEG и миниатюры. FastAPI проверяет доступ и файлы. Worker-media скачивает фото Telegram и использует API с проверкой lease.
**Tech Stack:** FastAPI, SQLAlchemy, PostgreSQL, boto3, Pillow, aiogram, React.
**Spec:** docs/superpowers/specs/2026-11-05-training-memories.md

## Global Constraints
- Фото JPEG/PNG/WebP ≤12 МиБ, ≤20 на тренировку, ≤1 ГиБ на пользователя.
- Все медиа доступны только владельцу; RLS и CSRF сохраняются.
- Тесты используют отдельную БД и подмену объектного хранилища; рабочие данные не изменяются.
- Без S3 работает комментарий; загрузка возвращает явную недоступность.

## Review Focus
- Подмена training_id/photo_id и отзыв доступа: не выдавать чужие объекты.
- Повтор upload-key или Telegram update: один объект, конфликт при другом содержимом.
- Повреждённые и слишком большие файлы: отказ до записи в S3.
- Ошибка S3 и потеря ответа: повторяемость и очистка бесхозных файлов.
- Комментарий после новой тренировки: редактируется только явно выбранная завершённая.

## Task 1 · Storage and data API
- [x] Add image-validation and ownership/idempotency integration tests; validation RED observed before implementation.
- [x] Implement app/photo_storage.py, app/training_memories.py and photo model; migration 0024 with RLS/grants.
- [x] Add list/comment/upload/image/delete routes, preserving training version checks.
- [x] Run focused tests on disposable PostgreSQL and an in-memory object-store adapter.

## Task 2 · Telegram
- [x] Test finish dialog, caption/photo routing and media lease isolation.
- [x] Add training_reflection.py, ingress photo payload and worker-media; no LLM for reflection.
- [x] Add paginated S3 orphan sweep command and Compose service/environment.
- [x] Run reflection regression and retry tests.

## Task 3 · Website and documentation
- [x] Add TrainingMemories component and binary upload helper, completion dialog and training gallery.
- [x] Verify demo completion/comment flow in browser; web API and DOM retry tests/build.
- [x] Write Cloud.ru bucket/IAM/environment instructions and local test guide.
- [x] Review changed code, record actual results and limitations; include only task files in the commit.

## Execution ledger
- Storage provider not provisioned; implement disabled-by-default configuration and document setup.
- Existing checkout has only unrelated untracked artifacts; keep them untouched and work in the current feature branch.
- Task 1: PostgreSQL checks cover ownership, stale versions, upload retries/conflicts, deletion, limits, disabled storage and migration RLS. Cloud credentials are not provisioned.
- Task 2: finish → text/photo/caption → done tested without LLM; media lease rejected from another lane.
- Task 3: local browser showed optional reflection dialog after completion and saved demo comment; frontend build passes.
- Final review: fresh-context reviewer found three Important issues; all reproduced before correction.
- Final: fixed queued comment losing its target after navigation — test_queued_comment_survives_navigation_and_targets_original_training RED→GREEN, PostgreSQL suite 20/20.
- Final: fixed Retry discarding a web comment draft — DOM test retrying a failed comment save preserves the draft and retries PATCH RED→GREEN, web suite 13/13.
- Final: fixed transient aiogram/aiohttp download errors failing without retry — test_transient_telegram_download_errors_are_retried RED→GREEN, local worker/image suite 4/4.
- Final: Ruling: live Cloud.ru compatibility cannot be exercised before provisioning — use the official endpoint/key format and document a real-bucket smoke test before production; first connection may require provider-specific adjustments.
- Cleanup is an operator-scheduled daily command, dry run by default; instructions include cron and the 24-hour safety window. No production deployment or resource provisioning performed.
- Final: Ruling: keep unrelated existing Telegram test failures out of this feature — 22 old Telegram/auth checks run both on HEAD dfe149b and the candidate; the same 14 cases fail (7 failures, 7 errors), with no new failing case. Some fixtures still expect training:start to create a session before choosing outdoor/indoor. Cost if wrong: full legacy Telegram coverage remains red until those tests are updated and diagnosed separately.
- Final verification: disposable PostgreSQL feature/regression suite 20/20; worker/image unit suite 4/4; web API/DOM suite 13/13; TypeScript, Vite production build and git diff --check pass. Live Cloud.ru smoke test remains required after bucket creation.
