import { useEffect, useRef, useState } from "react";
import { activeTraining, request, type Training } from "./api";
import * as fixtures from "./demo";
import { CatalogField, type Entry } from "./AttemptForm";
import "./training-controls.css";
import {
  TrainingMemoriesDialog,
  TrainingPhotoPicker,
  useTrainingPhotoQueue,
} from "./TrainingMemories";

export function TrainingControls({
  csrf,
  demo,
  timezone,
  refresh,
  onChanged,
  onOpen,
  onRecord,
}: {
  csrf: string;
  demo: boolean;
  timezone: string;
  refresh: number;
  onChanged: () => void;
  onOpen: (training: Training) => void;
  onRecord?: () => void;
}) {
  const [active, setActive] = useState<Training | null>(null);
  const [completed, setCompleted] = useState<Training | null>(null);
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");
  const [mode, setMode] = useState<"start" | "finish" | null>(null);
  const [started, setStarted] = useState<Training | null>(null);
  const photos = useTrainingPhotoQueue(csrf, demo);
  const [date, setDate] = useState(() =>
    new Intl.DateTimeFormat("en-CA", {
      timeZone: timezone,
      year: "numeric",
      month: "2-digit",
      day: "2-digit",
    }).format(new Date()),
  );
  const [environment, setEnvironment] = useState("");
  const [discipline, setDiscipline] = useState("rope");
  const [gym, setGym] = useState<Entry>({ name: "" });
  const [retry, setRetry] = useState(0);
  const modal = useRef<HTMLDialogElement>(null);
  const locked = useRef(false);
  const keys = useRef(new Map<string, string>());
  useEffect(() => {
    const ac = new AbortController();
    setLoading(true);
    setError("");
    const load = demo
      ? Promise.resolve(
          fixtures.trainings.find((t) => t.status === "active") || null,
        )
      : activeTraining(ac.signal);
    load
      .then((t) => {
        if (!ac.signal.aborted) setActive(t);
      })
      .catch((e) => {
        if (e.name !== "AbortError") setError(e.message);
      })
      .finally(() => {
        if (!ac.signal.aborted) setLoading(false);
      });
    return () => ac.abort();
  }, [demo, refresh, retry]);
  useEffect(() => {
    if (mode) modal.current?.showModal();
  }, [mode]);
  async function save(e: React.FormEvent) {
    e.preventDefault();
    if (locked.current || (mode === "start" && !environment)) return;
    if (mode === "start" && environment === "indoor" && !gym.name.trim()) {
      setError("Выберите скалодром или введите его название.");
      return;
    }
    locked.current = true;
    setSaving(true);
    setError("");
    const path =
      mode === "start"
        ? "/trainings"
        : `/trainings/${encodeURIComponent(active!.id)}/finish`;
    const gymPlace = gym.id ? { location_id: gym.id } : { gym_name: gym.name.trim() };
    const body =
      mode === "start"
        ? { date, environment, discipline, ...(environment === "indoor" ? gymPlace : {}) }
        : {};
    const fingerprint = path + JSON.stringify(body);
    if (!keys.current.has(fingerprint))
      keys.current.set(fingerprint, crypto.randomUUID());
    try {
      if (demo) {
        if (mode === "finish" && active)
          setCompleted({ ...active, status: "completed" });
        setActive(
          mode === "start"
            ? {
                ...fixtures.trainings[0],
                id: "demo-current",
                local_date: date,
                environment,
                discipline: discipline as Training["discipline"],
                status: "active",
                attempts: [],
                locations: environment === "indoor" ? [{ id: "demo-gym", name: gym.name.trim(), region: null }] : [],
              }
            : null,
        );
        await photos.upload("demo");
        setMode(null);
      } else {
        const result =
          started ??
          (await request<Training>(path, undefined, {
            method: "POST",
            csrf,
            body,
            key: keys.current.get(fingerprint),
          }));
        if (mode === "finish") setCompleted(result);
        if (mode === "start") {
          setStarted(result);
          setActive(result);
          await photos.upload(result.id);
        }
        setStarted(null);
        setMode(null);
        onChanged();
      }
    } catch (e) {
      setError((e as Error).message);
    } finally {
      locked.current = false;
      setSaving(false);
    }
  }

  function closeForm() {
    setMode(null);
    setError("");
    photos.select([]);
    if (started) {
      setStarted(null);
      onChanged();
    }
  }
  return (
    <section className="training-controls" aria-label="Управление тренировкой">
      {completed && (
        <TrainingMemoriesDialog
          key={completed.id}
          training={completed}
          csrf={csrf}
          demo={demo}
          onDone={() => {
            setCompleted(null);
            onChanged();
          }}
        />
      )}
      <div>
        <strong>
          {loading
            ? "Проверяем тренировку…"
            : active
              ? "Тренировка идёт"
              : "Нет активной тренировки"}
        </strong>
        {active && !loading && (
          <span className="current-training-place">
            {active.locations?.map((p) => p.name).join(" · ") ||
              (active.environment === "indoor"
                ? "Скалодром"
                : active.environment === "outdoor"
                  ? "Скалы"
                  : "Текущая тренировка")}
            {active.sectors?.length ? ` · ${active.sectors.join(", ")}` : ""}
          </span>
        )}
        {active && !loading && (
          <small>
            {active.local_date} · {active.attempts.length} записей
          </small>
        )}
        {demo && <small>Демонстрация · изменения не сохраняются</small>}
      </div>
      {!loading && (
        <div className="training-buttons">
          {active ? (
            <>
              {onRecord && (
                <button className="btn btn-primary" onClick={onRecord}>
                  + Записать пролаз
                </button>
              )}
              <button
                className="btn btn-outline-secondary"
                onClick={() => onOpen(active)}
              >
                Текущая тренировка
              </button>
              <button
                className="btn btn-outline-secondary"
                disabled={saving}
                onClick={() => {
                  setError("");
                  setMode("finish");
                }}
              >
                Завершить тренировку
              </button>
            </>
          ) : (
            <button
              className="training-primary btn btn-primary"
              disabled={saving || !!error || (!demo && !csrf)}
              onClick={() => {
                keys.current.clear();
                setEnvironment("");
                setMode("start");
              }}
            >
              Начать тренировку
            </button>
          )}
        </div>
      )}
      {error && !mode && (
        <div role="alert" className="training-error alert alert-danger">
          {error}{" "}
          <button
            className="btn btn-outline-secondary"
            onClick={() => setRetry((v) => v + 1)}
          >
            Повторить проверку
          </button>
        </div>
      )}
      {mode && (
        <dialog
          className="training-dialog"
          ref={modal}
          aria-labelledby="training-dialog-title"
          onCancel={(e) => {
            e.preventDefault();
            if (!saving) {
              closeForm();
            }
          }}
        >
          <form onSubmit={save}>
            <h2 id="training-dialog-title">
              {started
                ? "Тренировка начата"
                : mode === "start"
                  ? "Начать тренировку"
                  : "Завершить тренировку?"}
            </h2>
            {started ? (
              <p>
                Тренировка сохранена. Можно повторить загрузку оставшихся фото.
              </p>
            ) : mode === "start" ? (
              <>
                <p>Где будет тренировка?</p>
                <div className="training-buttons" aria-label="Место тренировки">
                  <button
                    type="button"
                    aria-pressed={environment === "outdoor"}
                    className={
                      environment === "outdoor" ? "training-primary" : ""
                    }
                    disabled={saving}
                    onClick={() => setEnvironment("outdoor")}
                  >
                    Скалы
                  </button>
                  <button
                    type="button"
                    aria-pressed={environment === "indoor"}
                    className={
                      environment === "indoor" ? "training-primary" : ""
                    }
                    disabled={saving}
                    onClick={() => setEnvironment("indoor")}
                  >
                    Скалодром
                  </button>
                </div>
                {environment && (
                  <>
                    <p>
                      Тренировка появится в журнале сразу. Пролазы можно
                      добавить позже на сайте или через бота.
                    </p>
                    <label>
                      Дата
                      <input
                        className="form-control"
                        type="date"
                        required
                        value={date}
                        disabled={saving}
                        onChange={(e) => setDate(e.target.value)}
                      />
                    </label>
                    {environment === "indoor" && (
                      <>
                        <CatalogField
                          title="Скалодром"
                          kind="locations"
                          locationType="gym"
                          value={gym}
                          onChange={setGym}
                          demo={demo}
                        />
                        <label>
                          Дисциплина
                          <select
                            className="form-select"
                            value={discipline}
                            onChange={(e) => setDiscipline(e.target.value)}
                            disabled={saving}
                          >
                            <option value="rope">Трудность</option>
                            <option value="bouldering">Боулдеринг</option>
                            <option value="mixed">Смешанная</option>
                          </select>
                        </label>
                      </>
                    )}
                  </>
                )}
              </>
            ) : (
              <p>
                Тренировка за {active?.local_date} будет завершена. Если бот ещё
                обрабатывает записи, сначала дождитесь их сохранения.
              </p>
            )}
            {mode === "start" && (
              <TrainingPhotoPicker queue={photos} disabled={saving} />
            )}
            {error && (
              <p role="alert" className="training-error alert alert-danger">
                {error}
              </p>
            )}
            <div className="training-buttons">
              <button
                className="btn btn-outline-secondary"
                type="button"
                disabled={saving}
                onClick={closeForm}
              >
                {started ? "Закрыть" : "Отмена"}
              </button>
              <button
                className="training-primary btn btn-primary"
                disabled={saving || (mode === "start" && !environment)}
                type="submit"
              >
                {saving
                  ? "Сохраняем…"
                  : started
                    ? "Повторить загрузку фото"
                    : mode === "start"
                      ? "Начать тренировку"
                      : "Завершить"}
              </button>
            </div>
          </form>
        </dialog>
      )}
    </section>
  );
}
