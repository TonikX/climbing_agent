import { useEffect, useRef, useState } from "react";
import { ApiError, request } from "./api";
import { renderStory, storyExcerpt, STORY_TEXT_LIMIT } from "./training-story";

export function TrainingStory({
  caption,
  photoUrl,
  trainingIds,
  demo,
  csrf,
}: {
  caption: string;
  photoUrl?: string;
  trainingIds: string[];
  demo: boolean;
  csrf: string;
}) {
  const [open, setOpen] = useState(false);
  const [draftText, setText] = useState<string>();
  const text = draftText ?? "";
  const [rendered, setRendered] = useState<{
    key: string;
    file: File;
    preview: string;
  }>();
  const [renderError, setRenderError] = useState("");
  const [retry, setRetry] = useState(0);
  const [sharingError, setSharingError] = useState("");
  const [delivery, setDelivery] = useState<{ id: string; status: string }>();
  const [sending, setSending] = useState(false);
  const send = useRef<{ file: File; key: string } | null>(null);
  const upload = useRef<AbortController | null>(null);
  const path = `/trainings/${encodeURIComponent(trainingIds[0])}`;
  const previewKey = JSON.stringify([text, photoUrl]);
  const story = rendered?.key === previewKey ? rendered : undefined;

  useEffect(() => {
    if (!open) return;
    const abort = new AbortController();
    setRenderError("");
    const timer = window.setTimeout(() => {
      renderStory(text, photoUrl, abort.signal)
        .then((result) => {
          if (!abort.signal.aborted)
            setRendered({ ...result, key: previewKey });
        })
        .catch(() => {
          if (!abort.signal.aborted)
            setRenderError(
              "Не удалось создать сторис. Проверьте фото и повторите.",
            );
        });
    }, 180);
    return () => {
      window.clearTimeout(timer);
      abort.abort();
    };
  }, [open, photoUrl, previewKey, retry, text]);

  useEffect(() => () => upload.current?.abort(), []);
  const deliveryId = delivery?.id;
  useEffect(() => {
    if (!deliveryId) return;
    const id = deliveryId;
    const abort = new AbortController();
    let timer: ReturnType<typeof setTimeout>;
    let attempts = 0;
    async function poll() {
      try {
        const result = await request<{ status: string }>(
          `${path}/telegram-posts/${encodeURIComponent(id)}`,
          abort.signal,
        );
        if (abort.signal.aborted) return;
        if (result.status !== "queued") {
          setDelivery({ id, status: result.status });
          return;
        }
      } catch {
        if (abort.signal.aborted) return;
      }
      if (++attempts >= 30) setDelivery({ id, status: "unknown" });
      else timer = setTimeout(poll, 2000);
    }
    void poll();
    return () => {
      abort.abort();
      clearTimeout(timer);
    };
  }, [deliveryId, path]);

  async function sendToTelegram() {
    if (!story || upload.current || demo || !csrf) return;
    const abort = new AbortController();
    upload.current = abort;
    if (send.current?.file !== story.file)
      send.current = { file: story.file, key: crypto.randomUUID() };
    const query = new URLSearchParams();
    trainingIds
      .slice(1)
      .forEach((id) => query.append("additional_training_id", id));
    setSending(true);
    setSharingError("");
    try {
      const response = await fetch(`/api/v1${path}/telegram-stories?${query}`, {
        method: "POST",
        credentials: "same-origin",
        signal: abort.signal,
        headers: {
          "X-CSRF-Token": csrf,
          "Idempotency-Key": send.current.key,
          "Content-Type": "image/jpeg",
        },
        body: story.file,
      });
      if (!response.ok) throw new ApiError(response.status);
      const result = (await response.json()) as { delivery_id: string };
      if (abort.signal.aborted) return;
      send.current = null;
      setDelivery({ id: result.delivery_id, status: "queued" });
    } catch (error) {
      if (!abort.signal.aborted)
        setSharingError(
          error instanceof ApiError && error.status === 409
            ? "Проверьте, что тренировки завершены и у журнала есть ваш чат с ботом."
            : "Не удалось отправить сторис в Telegram. Картинку можно скачать.",
        );
    } finally {
      upload.current = null;
      if (!abort.signal.aborted) setSending(false);
    }
  }

  const canShare =
    !!story &&
    typeof navigator.share === "function" &&
    navigator.canShare?.({ files: [story.file] });

  return (
    <section className="training-story mb-3" aria-label="Сторис тренировки">
      <button
        type="button"
        className="btn btn-outline-primary"
        aria-expanded={open}
        onClick={() => {
          if (!open && draftText === undefined) setText(storyExcerpt(caption));
          setOpen(!open);
        }}
      >
        {open ? "Свернуть сторис" : "Создать сторис"}
      </button>
      {open && (
        <div className="training-story-editor mt-3">
          <label className="d-block mb-2">
            Текст на сторис
            <textarea
              className="form-control"
              rows={3}
              value={text}
              maxLength={STORY_TEXT_LIMIT}
              onChange={(event) => setText(event.target.value)}
            />
          </label>
          <button
            type="button"
            className="btn btn-link p-0 mb-2"
            onClick={() => setText(storyExcerpt(caption))}
          >
            Взять начало текста поста
          </button>
          <p className="small mb-2">
            {photoUrl
              ? "Фон — первое выбранное фото."
              : "Выберите фото в черновике, чтобы добавить его на фон."}
          </p>
          {story && (
            <img
              className="training-story-preview"
              src={story.preview}
              alt="Предпросмотр вертикальной сторис"
            />
          )}
          {!story && !renderError && <p role="status">Готовим картинку…</p>}
          {renderError && (
            <p role="alert">
              {renderError}{" "}
              <button
                type="button"
                className="btn btn-link p-0"
                onClick={() => setRetry((value) => value + 1)}
              >
                Повторить
              </button>
            </p>
          )}
          {story && (
            <div className="d-flex flex-wrap gap-2 mt-3">
              {!demo && (
                <button
                  type="button"
                  className="btn btn-primary"
                  disabled={!csrf || sending || delivery?.status === "queued"}
                  onClick={sendToTelegram}
                >
                  {sending ? "Отправляем…" : "В редактор сторис Telegram"}
                </button>
              )}
              {canShare && (
                <button
                  type="button"
                  className="btn btn-outline-primary"
                  onClick={async () => {
                    setSharingError("");
                    try {
                      await navigator.share({ files: [story.file] });
                    } catch (error) {
                      if (!(
                        error instanceof DOMException &&
                        error.name === "AbortError"
                      ))
                        setSharingError(
                          "Скачайте JPG и откройте его из галереи.",
                        );
                    }
                  }}
                >
                  Поделиться JPG
                </button>
              )}
              <a
                className="btn btn-outline-primary"
                href={story.preview}
                download={story.file.name}
              >
                Скачать сторис для Instagram
              </a>
            </div>
          )}
          {story && (
            <p className="small mt-2 mb-0">
              Если Instagram есть в меню «Поделиться», выберите его там. Или
              скачайте картинку и добавьте её из галереи в новую историю.
            </p>
          )}
          {delivery?.status === "queued" && (
            <p role="status" className="mt-2">
              Отправляем кнопку в личный чат с ботом…
            </p>
          )}
          {delivery?.status === "sent" && (
            <p role="status" className="mt-2">
              Откройте кнопку «Открыть редактор сторис» в чате с ботом. Ссылка
              действует 30 минут.
            </p>
          )}
          {delivery && !["queued", "sent"].includes(delivery.status) && (
            <p role="alert" className="mt-2">
              Telegram не подтвердил доставку. Проверьте чат с ботом перед
              повторной отправкой.
            </p>
          )}
          {sharingError && (
            <p role="alert" className="mt-2">
              {sharingError}
            </p>
          )}
        </div>
      )}
    </section>
  );
}
