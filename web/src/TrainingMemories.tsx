import { useEffect, useRef, useState } from "react";
import { request, type Training } from "./api";
import "./training-memories.css";

type Photo = { id: string; image_url: string; thumbnail_url: string };
type Memories = {
  version: number;
  comment: string;
  photos: Photo[];
  uploads_enabled: boolean;
  max_photos: number;
};

async function photoRequest(
  path: string,
  csrf: string,
  method: string,
  file?: File,
  key?: string,
) {
  const response = await fetch("/api/v1" + path, {
    method,
    credentials: "include",
    headers: {
      "X-CSRF-Token": csrf,
      ...(file
        ? { "Content-Type": file.type || "application/octet-stream" }
        : {}),
      ...(key ? { "Idempotency-Key": key } : {}),
    },
    body: file,
  });
  if (!response.ok) {
    const detail = await response.json().catch(() => null);
    throw new Error(
      typeof detail?.detail === "string"
        ? detail.detail
        : `Ошибка загрузки (${response.status})`,
    );
  }
}

export function useTrainingPhotoQueue(csrf: string, demo: boolean) {
  const [files, setFiles] = useState<{ file: File; key: string }[]>([]);
  const [error, setError] = useState("");

  function select(selected: File[]) {
    if (
      selected.length > 20 ||
      selected.some(
        (file) =>
          !["image/jpeg", "image/png", "image/webp"].includes(file.type) ||
          file.size > 12 * 1024 * 1024,
      )
    ) {
      setError("Выберите до 20 фото в JPEG, PNG или WebP, каждое до 12 МБ.");
      return;
    }
    setError("");
    setFiles(selected.map((file) => ({ file, key: crypto.randomUUID() })));
  }

  async function upload(trainingId: string) {
    for (const item of files) {
      if (!demo) {
        await photoRequest(
          `/trainings/${encodeURIComponent(trainingId)}/photos`,
          csrf,
          "POST",
          item.file,
          item.key,
        );
      }
      setFiles((remaining) => remaining.filter(({ key }) => key !== item.key));
    }
  }

  return { files, error, select, upload };
}

export function TrainingPhotoPicker({
  queue,
  disabled,
}: {
  queue: ReturnType<typeof useTrainingPhotoQueue>;
  disabled: boolean;
}) {
  return (
    <div className="memory-upload">
      <label>
        Фотографии к тренировке
        <input
          type="file"
          className="form-control"
          accept="image/jpeg,image/png,image/webp"
          multiple
          disabled={disabled}
          onChange={(event) => {
            queue.select(Array.from(event.currentTarget.files ?? []));
            event.currentTarget.value = "";
          }}
        />
      </label>
      <small>JPEG, PNG, WebP · до 12 МБ на фото</small>
      {queue.files.length > 0 && (
        <div>
          <span>К загрузке: {queue.files.length} </span>
          <button
            type="button"
            className="btn btn-link"
            disabled={disabled}
            onClick={() => queue.select([])}
          >
            Убрать выбранные фото
          </button>
        </div>
      )}
      {queue.error && <p role="alert">{queue.error}</p>}
    </div>
  );
}

export function TrainingMemories({
  training,
  csrf,
  demo,
  onChanged,
  onDone,
}: {
  training: Training;
  csrf: string;
  demo: boolean;
  onChanged?: () => void;
  onDone?: () => void;
}) {
  const [data, setData] = useState<Memories | null>(null);
  const [comment, setComment] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [retry, setRetry] = useState(0);
  const [failedSave, setFailedSave] = useState(false);
  const [conflict, setConflict] = useState(false);
  const locked = useRef(false);
  const keys = useRef(new Map<File, string>());
  const demoUrls = useRef<string[]>([]);
  const pending = useRef<File[]>([]);
  const path = `/trainings/${encodeURIComponent(training.id)}`;
  async function reload() {
    const next = await request<Memories>(path + "/memories");
    setData(next);
    return next;
  }
  useEffect(() => {
    const abort = new AbortController();
    setError("");
    (demo
      ? Promise.resolve({
          version: training.version,
          comment: training.notes || "",
          photos: [],
          uploads_enabled: true,
          max_photos: 20,
        })
      : request<Memories>(path + "/memories", abort.signal)
    )
      .then((next) => {
        if (!abort.signal.aborted) {
          setData(next);
          setComment(next.comment);
        }
      })
      .catch((e) => {
        if (!abort.signal.aborted) setError(e.message);
      });
    return () => abort.abort();
  }, [path, demo, retry]);
  useEffect(() => () => demoUrls.current.forEach(URL.revokeObjectURL), []);

  async function saveComment() {
    if (!data || locked.current) return;
    locked.current = true;
    setBusy(true);
    setError("");
    setNotice("");
    try {
      const next = demo
        ? { ...data, comment, version: data.version + 1 }
        : await request<Memories>(path + "/memories", undefined, {
            method: "PATCH",
            csrf,
            body: { expected_version: data.version, comment },
          });
      setData(next);
      setComment(next.comment);
      setFailedSave(false);
      setConflict(false);
      setNotice(
        demo
          ? "Демонстрация: изменения не сохраняются"
          : "Комментарий сохранён",
      );
      onChanged?.();
    } catch (e) {
      setFailedSave(true);
      setConflict((e as { status?: number }).status === 409);
      setError((e as Error).message);
    } finally {
      locked.current = false;
      setBusy(false);
    }
  }
  async function upload(files: File[]) {
    if (locked.current || !data) return;
    locked.current = true;
    setBusy(true);
    setError("");
    setNotice("");
    pending.current = [...files];
    try {
      for (const file of files) {
        if (file.size > 12 * 1024 * 1024)
          throw new Error(`${file.name}: размер больше 12 МБ`);
        if (!/^image\/(jpeg|png|webp)$/.test(file.type))
          throw new Error(`${file.name}: нужен JPEG, PNG или WebP`);
        if (demo) {
          const url = URL.createObjectURL(file);
          demoUrls.current.push(url);
          setData(
            (d) =>
              d && {
                ...d,
                photos: [
                  ...d.photos,
                  { id: url, image_url: url, thumbnail_url: url },
                ],
              },
          );
        } else {
          if (!keys.current.has(file))
            keys.current.set(file, crypto.randomUUID());
          await photoRequest(
            path + "/photos",
            csrf,
            "POST",
            file,
            keys.current.get(file),
          );
          await reload();
        }
        pending.current.shift();
      }
      setNotice(
        demo
          ? "Демонстрация: фотографии не отправлены на сервер"
          : "Фотографии сохранены",
      );
    } catch (e) {
      setError((e as Error).message);
    } finally {
      locked.current = false;
      setBusy(false);
    }
  }
  async function remove(photo: Photo) {
    if (locked.current) return;
    locked.current = true;
    setBusy(true);
    setError("");
    try {
      if (demo)
        setData(
          (d) =>
            d && { ...d, photos: d.photos.filter((p) => p.id !== photo.id) },
        );
      else {
        await photoRequest(
          path + "/photos/" + encodeURIComponent(photo.id),
          csrf,
          "DELETE",
        );
        await reload();
      }
    } catch (e) {
      setError((e as Error).message);
    } finally {
      locked.current = false;
      setBusy(false);
    }
  }
  return (
    <section
      className="training-memories"
      aria-label="Фото и комментарий к тренировке"
    >
      <h3>Фото и впечатления</h3>
      <p>Сохраните фотографии и общий комментарий. Они видны только вам.</p>
      {!data && !error && <p role="status">Загружаем…</p>}
      {data && (
        <>
          <label>
            Комментарий к тренировке
            <textarea
              className="form-control"
              rows={3}
              maxLength={10000}
              value={comment}
              disabled={busy}
              onChange={(e) => setComment(e.target.value)}
              placeholder="Что получилось? Что попробовать в следующий раз?"
            />
          </label>
          <button
            className="btn btn-outline-secondary"
            disabled={
              busy || conflict || (!demo && !csrf) || comment === data.comment
            }
            onClick={saveComment}
          >
            Сохранить комментарий
          </button>
          {(training.status === "active" ||
            training.status === "completed") && (
            <div className="memory-upload">
              {data.uploads_enabled ? (
                <label>
                  Добавить фотографии
                  <input
                    className="form-control"
                    type="file"
                    multiple
                    accept="image/jpeg,image/png,image/webp"
                    disabled={
                      busy ||
                      data.photos.length >= data.max_photos ||
                      (!demo && !csrf)
                    }
                    onChange={(e) => {
                      const files = Array.from(e.target.files || []);
                      e.target.value = "";
                      void upload(files);
                    }}
                  />
                </label>
              ) : (
                <p>Загрузка фотографий появится после подключения хранилища.</p>
              )}
              <small>
                JPEG, PNG, WebP · до 12 МБ · {data.photos.length}/
                {data.max_photos} фото. Фото с iPhone в HEIC нужно сохранить как
                JPEG.
              </small>
            </div>
          )}
          <div className="memory-gallery">
            {data.photos.map((photo) => (
              <figure key={photo.id}>
                <a
                  href={photo.image_url}
                  target="_blank"
                  rel="noopener noreferrer"
                >
                  <img
                    loading="lazy"
                    src={photo.thumbnail_url}
                    alt="Фотография с тренировки"
                  />
                </a>
                <button
                  className="btn btn-outline-danger btn-sm"
                  disabled={busy}
                  onClick={() => void remove(photo)}
                >
                  Удалить фото
                </button>
              </figure>
            ))}
          </div>
        </>
      )}
      {busy && <p role="status">Сохраняем…</p>}
      {notice && <p role="status">{notice}</p>}
      {error && (
        <div role="alert" className="alert alert-danger">
          {error}
          <button
            className="btn btn-outline-secondary"
            disabled={busy}
            onClick={() => {
              if (conflict) {
                setBusy(true);
                void reload()
                  .then(() => {
                    setConflict(false);
                    setError("");
                    setNotice(
                      "Версия обновлена. Проверьте свой текст и сохраните комментарий ещё раз.",
                    );
                  })
                  .catch((e) => setError(e.message))
                  .finally(() => setBusy(false));
              } else if (failedSave) void saveComment();
              else if (pending.current.length)
                void upload([...pending.current]);
              else if (data) {
                setBusy(true);
                void reload()
                  .then(() => setError(""))
                  .catch((e) => setError(e.message))
                  .finally(() => setBusy(false));
              } else setRetry((v) => v + 1);
            }}
          >
            {conflict ? "Обновить версию, сохранив мой текст" : "Повторить"}
          </button>
        </div>
      )}
      {onDone && (
        <button
          className="btn btn-primary"
          disabled={busy}
          onClick={() => {
            if (
              data &&
              comment !== data.comment &&
              !window.confirm("Закрыть без сохранения комментария?")
            )
              return;
            onDone();
          }}
        >
          Готово / Пропустить
        </button>
      )}
    </section>
  );
}

export function TrainingMemoriesDialog(
  props: Parameters<typeof TrainingMemories>[0],
) {
  const dialog = useRef<HTMLDialogElement>(null);
  useEffect(() => {
    dialog.current?.showModal();
  }, []);
  return (
    <dialog
      ref={dialog}
      className="training-dialog memories-dialog"
      onCancel={(e) => e.preventDefault()}
    >
      <TrainingMemories {...props} />
    </dialog>
  );
}
