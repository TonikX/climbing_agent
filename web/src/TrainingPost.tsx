import { useEffect, useRef, useState } from "react";
import { ApiError, request, type Training } from "./api";
import { buildTrainingPost } from "./training-post";
import { TrainingStory } from "./TrainingStory";

type PostPhoto = { id: string; image_url: string; thumbnail_url: string };
type DeliveryStatus = {
  status: "queued" | "sent" | "failed" | "partial";
  error?: string;
};

export function TrainingPost({
  trainings,
  demo,
  csrf,
}: {
  trainings: Training[];
  demo: boolean;
  csrf: string;
}) {
  const [draftTrainings, setDraftTrainings] = useState<Training[] | null>(null);
  return (
    <>
      <button
        type="button"
        className="btn btn-primary btn-lg social-post-button"
        disabled={!trainings.length}
        onClick={() => setDraftTrainings(trainings)}
      >
        Создать пост в социальных сетях
      </button>
      {draftTrainings && (
        <PostDialog
          trainings={draftTrainings}
          demo={demo}
          csrf={csrf}
          onClose={() => setDraftTrainings(null)}
        />
      )}
    </>
  );
}

function PostDialog({
  trainings,
  demo,
  csrf,
  onClose,
}: {
  trainings: Training[];
  demo: boolean;
  csrf: string;
  onClose: () => void;
}) {
  const modal = useRef<HTMLDialogElement>(null);
  const textarea = useRef<HTMLTextAreaElement>(null);
  const [caption, setCaption] = useState(() => {
    if (trainings.length === 1) return buildTrainingPost(trainings[0]);
    const ordered = [...trainings].sort((a, b) => a.local_date.localeCompare(b.local_date));
    const text = [`🧗 Тренировки · ${ordered.length}`, ...ordered.map((training) => buildTrainingPost(training, true))].join("\n\n");
    return text.length > 2000 ? text.slice(0, 1999).trimEnd() + "…" : text;
  });
  const [photos, setPhotos] = useState<PostPhoto[]>([]);
  const [selected, setSelected] = useState<string[]>([]);
  const [loading, setLoading] = useState(!demo);
  const [photoError, setPhotoError] = useState("");
  const [retry, setRetry] = useState(0);
  const [notice, setNotice] = useState("");
  const [suggestion, setSuggestion] = useState("");
  const [generating, setGenerating] = useState(false);
  const [generationError, setGenerationError] = useState("");
  const generation = useRef<AbortController | null>(null);
  const [deliveryId, setDeliveryId] = useState("");
  const [delivery, setDelivery] = useState<DeliveryStatus | null>(null);
  const [sending, setSending] = useState(false);
  const [deliveryError, setDeliveryError] = useState("");
  const sendKey = useRef<{ draft: string; key: string } | null>(null);
  const sendingRef = useRef(false);
  const trainingPath = `/trainings/${encodeURIComponent(trainings[0].id)}`;
  const scope = trainings.length > 1
    ? { additional_training_ids: trainings.slice(1).map(({ id }) => id) }
    : undefined;
  const selectedPhotos = selected.flatMap((id) => {
    const photo = photos.find((item) => item.id === id);
    return photo ? [photo] : [];
  });

  useEffect(() => {
    modal.current?.showModal();
    return () => generation.current?.abort();
  }, []);

  useEffect(() => {
    if (demo) return;
    const abort = new AbortController();
    setLoading(true);
    setPhotoError("");
    Promise.all(trainings.map(({ id }) => request<{ photos: PostPhoto[] }>(
      `/trainings/${encodeURIComponent(id)}/memories`, abort.signal,
    )))
      .then((results) => {
        if (!abort.signal.aborted) setPhotos(results.flatMap(({ photos }) => photos));
      })
      .catch(() => {
        if (!abort.signal.aborted)
          setPhotoError("Не удалось загрузить фотографии.");
      })
      .finally(() => {
        if (!abort.signal.aborted) setLoading(false);
      });
    return () => abort.abort();
  }, [trainings, demo, retry]);

  useEffect(() => {
    if (!deliveryId) return;
    const abort = new AbortController();
    let timer: ReturnType<typeof setTimeout>;
    async function poll() {
      try {
        const result = await request<DeliveryStatus>(
          `${trainingPath}/telegram-posts/${encodeURIComponent(deliveryId)}`,
          abort.signal,
        );
        if (abort.signal.aborted) return;
        setDelivery(result);
        setDeliveryError("");
        if (result.status !== "queued") return;
      } catch {
        if (abort.signal.aborted) return;
        setDeliveryError(
          "Статус отправки временно недоступен. Проверяем снова…",
        );
      }
      timer = setTimeout(poll, 2000);
    }
    void poll();
    return () => {
      abort.abort();
      clearTimeout(timer);
    };
  }, [deliveryId, trainingPath]);

  function movePhoto(index: number, offset: number) {
    setSelected((ids) => {
      const next = [...ids];
      const target = index + offset;
      if (target < 0 || target >= next.length) return ids;
      [next[index], next[target]] = [next[target], next[index]];
      return next;
    });
  }

  async function sendToTelegram() {
    if (
      sendingRef.current ||
      demo ||
      !csrf ||
      !caption.trim() ||
      caption.length > 2000
    )
      return;
    sendingRef.current = true;
    setSending(true);
    setDeliveryError("");
    const body = { text: caption.trim(), photo_ids: selected, ...scope };
    const draft = JSON.stringify(body);
    if (sendKey.current?.draft !== draft)
      sendKey.current = { draft, key: crypto.randomUUID() };
    try {
      const { delivery_id } = await request<{ delivery_id: string }>(
        trainingPath + "/telegram-posts",
        undefined,
        { method: "POST", csrf, body, key: sendKey.current.key },
      );
      sendKey.current = null;
      setDelivery({ status: "queued" });
      setDeliveryId(delivery_id);
    } catch (error) {
      setDeliveryError(
        error instanceof ApiError && error.status === 409
          ? "Не удалось подтвердить чат Telegram или тренировка снова открыта."
          : "Не удалось поставить пост в очередь. Попробуйте ещё раз.",
      );
    } finally {
      sendingRef.current = false;
      setSending(false);
    }
  }

  async function copy() {
    try {
      await navigator.clipboard.writeText(caption);
      setNotice("Текст поста скопирован.");
    } catch {
      textarea.current?.focus();
      textarea.current?.select();
      setNotice("Текст выделен. Скопируйте его вручную.");
    }
  }

  async function suggest() {
    if (generation.current || demo || !csrf) return;
    const abort = new AbortController();
    generation.current = abort;
    setGenerating(true);
    setGenerationError("");
    try {
      const result = await request<{ caption: string }>(
        trainingPath + "/post-suggestion",
        abort.signal,
        { method: "POST", csrf, body: scope },
      );
      if (!abort.signal.aborted) setSuggestion(result.caption);
    } catch (error) {
      if (abort.signal.aborted) return;
      const status = error instanceof ApiError ? error.status : undefined;
      setGenerationError(
        status === 429
          ? "Дневной лимит AI исчерпан или бюджет пока не настроен."
          : status === 503
            ? "AI временно недоступен."
            : status === 404
              ? "Тренировка недоступна. Откройте черновик заново."
              : "Не удалось получить вариант от AI. Попробуйте позже.",
      );
    } finally {
      generation.current = null;
      if (!abort.signal.aborted) setGenerating(false);
    }
  }

  return (
    <dialog
      ref={modal}
      className="training-dialog memories-dialog"
      aria-labelledby="training-post-title"
      onCancel={(event) => {
        event.preventDefault();
        onClose();
      }}
    >
      <h2 id="training-post-title">{trainings.length > 1 ? "Черновик общего поста" : "Черновик поста"}</h2>
      <p>Отредактируйте текст и выберите фото для публикации.</p>
      <label>
        Текст поста
        <textarea
          ref={textarea}
          className="form-control"
          rows={10}
          maxLength={2000}
          value={caption}
          onChange={(event) => {
            setCaption(event.target.value);
            setNotice("");
          }}
        />
      </label>
      <fieldset className="memory-upload">
        <legend>Фотографии к посту</legend>
        {loading && <p role="status">Загружаем галерею…</p>}
        {photoError && (
          <p role="alert">
            {photoError}{" "}
            <button
              type="button"
              className="btn btn-link"
              onClick={() => setRetry((value) => value + 1)}
            >
              Повторить
            </button>
          </p>
        )}
        {!loading && !photoError && !photos.length && (
          <p>В тренировке пока нет фотографий.</p>
        )}
        <div className="memory-gallery">
          {photos.map((photo, index) => {
            const position = selected.indexOf(photo.id) + 1;
            return (
              <label key={photo.id}>
                <img loading="lazy" src={photo.thumbnail_url} alt="" />
                <span className="training-post-photo-choice">
                  <input
                    type="checkbox"
                    className="form-check-input me-2"
                    checked={position > 0}
                    disabled={!position && selected.length >= 20}
                    onChange={(event) => {
                      const checked = event.target.checked;
                      setSelected((ids) =>
                        checked
                          ? [...ids, photo.id]
                          : ids.filter((id) => id !== photo.id),
                      );
                    }}
                  />
                  Фото {index + 1}
                  {position > 0 && ` · в посте №${position}`}
                </span>
              </label>
            );
          })}
        </div>
        {selected.length > 0 && (
          <ol
            className="list-group list-group-numbered mt-3"
            aria-label="Порядок фотографий"
          >
            {selectedPhotos.map((photo, index) => (
              <li key={photo.id} className="list-group-item">
                <a
                  href={photo.image_url}
                  download={`training-photo-${index + 1}.jpg`}
                >
                  Фото {photos.indexOf(photo) + 1} · скачать
                </a>
                <div className="d-flex flex-wrap gap-2 mt-2">
                  <button
                    type="button"
                    className="btn btn-outline-secondary btn-sm"
                    disabled={index === 0}
                    aria-label={`Передвинуть фото ${index + 1} выше`}
                    onClick={() => movePhoto(index, -1)}
                  >
                    ↑ Выше
                  </button>
                  <button
                    type="button"
                    className="btn btn-outline-secondary btn-sm"
                    disabled={index === selected.length - 1}
                    aria-label={`Передвинуть фото ${index + 1} ниже`}
                    onClick={() => movePhoto(index, 1)}
                  >
                    ↓ Ниже
                  </button>
                  <button
                    type="button"
                    className="btn btn-outline-secondary btn-sm"
                    aria-label={`Убрать фото ${index + 1} из поста`}
                    onClick={() =>
                      setSelected((ids) =>
                        ids.filter((photoId) => photoId !== photo.id),
                      )
                    }
                  >
                    Убрать
                  </button>
                </div>
              </li>
            ))}
          </ol>
        )}
      </fieldset>
      {!demo && (
        <section className="mb-3" aria-label="Текст с AI">
          <p>
            DeepSeek подготовит текст по сохранённому комментарию и данным тренировки.
          </p>
          <button
            type="button"
            className="btn btn-outline-primary"
            disabled={generating || !csrf}
            onClick={suggest}
          >
            {generating ? "Готовим вариант…" : "Предложить текст с AI"}
          </button>
          {generationError && (
            <p className="mt-2" role="alert">
              {generationError}
            </p>
          )}
          {suggestion && (
            <div className="mt-3">
              <label>
                Вариант от AI
                <textarea
                  className="form-control"
                  rows={7}
                  value={suggestion}
                  readOnly
                />
              </label>
              <button
                type="button"
                className="btn btn-primary"
                onClick={() => {
                  setCaption(suggestion.slice(0, 2000));
                  setSuggestion("");
                  setNotice("");
                }}
              >
                Использовать этот текст
              </button>
            </div>
          )}
        </section>
      )}
      {!demo && (
        <section className="mb-3" aria-label="Отправка в Telegram">
          <p>
            Пост придёт в ваш личный чат с ботом. Фото сохранят выбранный
            порядок.
          </p>
          <button
            type="button"
            className="btn btn-primary"
            disabled={
              sending ||
              loading ||
              !csrf ||
              !caption.trim() ||
              caption.length > 2000 ||
              delivery?.status === "queued"
            }
            onClick={sendToTelegram}
          >
            {sending
              ? "Отправляем…"
              : delivery?.status === "sent"
                ? "Отправить ещё раз в Telegram"
                : "Отправить в Telegram"}
          </button>
          {delivery?.status === "queued" && (
            <p role="status" className="mt-2">
              Пост в очереди на отправку.
            </p>
          )}
          {delivery?.status === "sent" && (
            <p role="status" className="mt-2">
              Пост отправлен в Telegram.
            </p>
          )}
          {delivery?.status === "partial" && (
            <p role="alert" className="mt-2">
              Доставлена только часть поста. Проверьте личный чат с ботом.
            </p>
          )}
          {delivery?.status === "failed" && (
            <p role="alert" className="mt-2">
              {delivery.error === "telegram_delivery_unconfirmed"
                ? "Telegram не подтвердил доставку. Проверьте личный чат перед повторной отправкой."
                : delivery.error === "telegram_forbidden"
                  ? "Откройте личный чат с ботом и нажмите Start, затем повторите отправку."
                  : "Не удалось доставить пост. Попробуйте позже."}
            </p>
          )}
          {deliveryError && (
            <p role="alert" className="mt-2">
              {deliveryError}
            </p>
          )}
        </section>
      )}
      <section className="mb-3" aria-label="Пост в Instagram">
        <h3 className="h6">Пост в Instagram</h3>
        <p className="small">
          Скопируйте подпись и выберите Instagram в меню «Поделиться». Если его
          там нет, скачайте фото из списка выше и добавьте их в Instagram из
          галереи. Вставьте подпись перед публикацией.
        </p>
        <button
          type="button"
          className="btn btn-outline-primary"
          onClick={copy}
          disabled={!caption.trim()}
        >
          Скопировать текст
        </button>
        {notice && (
          <p role="status" className="mt-2">
            {notice}
          </p>
        )}
        {!!selectedPhotos.length &&
          typeof navigator.share === "function" &&
          typeof navigator.canShare === "function" && (
            <PostPhotoShare
              key={JSON.stringify(
                selectedPhotos.map(({ image_url }) => image_url),
              )}
              photos={selectedPhotos}
            />
          )}
      </section>
      <TrainingStory
        caption={caption}
        photoUrl={selectedPhotos[0]?.image_url}
        trainingIds={trainings.map(({ id }) => id)}
        demo={demo}
        csrf={csrf}
      />
      <button
        type="button"
        className="btn btn-outline-secondary"
        onClick={onClose}
      >
        Закрыть
      </button>
    </dialog>
  );
}

function PostPhotoShare({ photos }: { photos: PostPhoto[] }) {
  const [files, setFiles] = useState<File[]>();
  const [sharing, setSharing] = useState(false);
  const [error, setError] = useState("");
  const preparation = useRef<AbortController | null>(null);
  const [preparing, setPreparing] = useState(false);

  useEffect(() => () => preparation.current?.abort(), []);

  async function prepare() {
    if (preparation.current) return;
    const abort = new AbortController();
    preparation.current = abort;
    setPreparing(true);
    setError("");
    try {
      const images: File[] = [];
      for (const [index, photo] of photos.entries()) {
        const response = await fetch(photo.image_url, { signal: abort.signal });
        if (!response.ok) throw new Error("Photo unavailable");
        const blob = await response.blob();
        if (blob.type !== "image/jpeg" || !blob.size)
          throw new Error("Expected JPEG");
        images.push(
          new File([blob], `training-photo-${index + 1}.jpg`, {
            type: blob.type,
          }),
        );
      }
      if (abort.signal.aborted) return;
      if (!navigator.canShare({ files: images })) {
        setError(
          "Этот браузер не может передать выбранные фото. Скачайте их из списка выше.",
        );
        return;
      }
      setFiles(images);
    } catch {
      if (!abort.signal.aborted)
        setError(
          "Не удалось подготовить фото. Повторите или скачайте их из списка выше.",
        );
    } finally {
      preparation.current = null;
      if (!abort.signal.aborted) setPreparing(false);
    }
  }

  async function share() {
    if (!files || sharing) return;
    setSharing(true);
    setError("");
    try {
      await navigator.share({ files });
    } catch (failure) {
      if (!(failure instanceof DOMException && failure.name === "AbortError"))
        setError("Не удалось поделиться фото. Скачайте их из списка выше.");
    } finally {
      setSharing(false);
    }
  }

  return (
    <div className="mt-2">
      <button
        type="button"
        className="btn btn-outline-primary"
        disabled={preparing || sharing}
        onClick={files ? share : prepare}
      >
        {files
          ? "Поделиться фото"
          : preparing
            ? "Готовим фото…"
            : "Подготовить фото для Instagram"}
      </button>
      {error && (
        <p role="alert" className="mt-2">
          {error}
        </p>
      )}
    </div>
  );
}
