import { useEffect, useRef, useState } from "react";
import { request, type Training } from "./api";
import { buildTrainingPost } from "./training-post";

type PostPhoto = { id: string; image_url: string; thumbnail_url: string };

export function TrainingPost({
  training,
  demo,
}: {
  training: Training;
  demo: boolean;
}) {
  const [open, setOpen] = useState(false);
  return (
    <>
      <button
        type="button"
        className="btn btn-outline-secondary"
        onClick={() => setOpen(true)}
      >
        Создать пост
      </button>
      {open && (
        <PostDialog
          training={training}
          demo={demo}
          onClose={() => setOpen(false)}
        />
      )}
    </>
  );
}

function PostDialog({
  training,
  demo,
  onClose,
}: {
  training: Training;
  demo: boolean;
  onClose: () => void;
}) {
  const modal = useRef<HTMLDialogElement>(null);
  const textarea = useRef<HTMLTextAreaElement>(null);
  const [caption, setCaption] = useState(() => buildTrainingPost(training));
  const [photos, setPhotos] = useState<PostPhoto[]>([]);
  const [selected, setSelected] = useState<string[]>([]);
  const [loading, setLoading] = useState(!demo);
  const [photoError, setPhotoError] = useState("");
  const [retry, setRetry] = useState(0);
  const [notice, setNotice] = useState("");

  useEffect(() => {
    modal.current?.showModal();
  }, []);

  useEffect(() => {
    if (demo) return;
    const abort = new AbortController();
    setLoading(true);
    setPhotoError("");
    request<{ photos: PostPhoto[] }>(
      `/trainings/${encodeURIComponent(training.id)}/memories`,
      abort.signal,
    )
      .then(({ photos }) => {
        if (!abort.signal.aborted) setPhotos(photos);
      })
      .catch(() => {
        if (!abort.signal.aborted)
          setPhotoError("Не удалось загрузить фотографии.");
      })
      .finally(() => {
        if (!abort.signal.aborted) setLoading(false);
      });
    return () => abort.abort();
  }, [training.id, demo, retry]);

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
      <h2 id="training-post-title">Черновик поста</h2>
      <p>Отредактируйте текст и выберите фото для публикации.</p>
      <label>
        Текст поста
        <textarea
          ref={textarea}
          className="form-control"
          rows={10}
          value={caption}
          onChange={(event) => {
            setCaption(event.target.value);
            setNotice("");
          }}
        />
      </label>
      <button
        type="button"
        className="btn btn-primary mt-3"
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
          <ol className="mb-0">
            {selected.map((id, index) => {
              const photo = photos.find((photo) => photo.id === id);
              return (
                photo && (
                  <li key={id}>
                    <a
                      href={photo.image_url}
                      download={`training-photo-${index + 1}.jpg`}
                    >
                      Скачать фото {index + 1}
                    </a>
                  </li>
                )
              );
            })}
          </ol>
        )}
      </fieldset>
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
