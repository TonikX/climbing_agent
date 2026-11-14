import { useEffect, useState, type FormEvent } from "react";
import {
  CheckCheck,
  ChevronLeft,
  ChevronRight,
  MessageSquare,
  Mountain,
  Plus,
  RefreshCw,
  Search,
  ShieldCheck,
  Users,
  X,
} from "lucide-react";
import {
  ApiError,
  adminFeedback,
  adminStats,
  adminUsers,
  createAdminUser,
  setFeedbackStatus,
  type AdminFeedback,
  type AdminStats,
  type AdminUser,
  type AdminUserCreate,
} from "./api";
import "./admin.css";

const USERS_PAGE = 25;
const FEEDBACK_PAGE = 20;
const number = new Intl.NumberFormat("ru-RU");
const day = new Intl.DateTimeFormat("ru-RU", {
  day: "numeric",
  month: "short",
  year: "numeric",
});
const moment = new Intl.DateTimeFormat("ru-RU", {
  day: "numeric",
  month: "short",
  hour: "2-digit",
  minute: "2-digit",
});
const userStatus: Record<string, string> = {
  active: "Активен",
  pending_approval: "Ожидает",
  blocked: "Заблокирован",
};
const roles: Record<string, string> = {
  user: "Пользователь",
  support: "Поддержка",
  admin: "Администратор",
};
const feedbackStatus: Record<string, string> = {
  new: "Новое",
  read: "Прочитано",
  resolved: "Решено",
};
const kinds: Record<string, string> = {
  idea: "Идея",
  bug: "Проблема",
  other: "Другое",
};

function formatDate(value: string | null, withTime = false) {
  if (!value) return "—";
  const date = new Date(value);
  return Number.isNaN(date.getTime())
    ? "—"
    : (withTime ? moment : day).format(date);
}

function errorText(cause: unknown) {
  if (cause instanceof ApiError && cause.status === 403) {
    return "Нет доступа к админке.";
  }
  if (cause instanceof ApiError && cause.status === 401) {
    return "Сессия истекла. Обновите страницу и войдите снова.";
  }
  return "Не удалось загрузить данные. Попробуйте ещё раз.";
}

export function AdminPage({ csrf }: { csrf: string }) {
  const [stats, setStats] = useState<AdminStats | null>(null);
  const [loadingStats, setLoadingStats] = useState(true);
  const [users, setUsers] = useState<AdminUser[]>([]);
  const [userTotal, setUserTotal] = useState(0);
  const [loadingUsers, setLoadingUsers] = useState(true);
  const [search, setSearch] = useState("");
  const [query, setQuery] = useState("");
  const [statusFilter, setStatusFilter] = useState("");
  const [userOffset, setUserOffset] = useState(0);
  const [feedback, setFeedback] = useState<AdminFeedback[]>([]);
  const [feedbackTotal, setFeedbackTotal] = useState(0);
  const [loadingFeedback, setLoadingFeedback] = useState(true);
  const [feedbackFilter, setFeedbackFilter] = useState("");
  const [feedbackOffset, setFeedbackOffset] = useState(0);
  const [busyFeedback, setBusyFeedback] = useState<string | null>(null);
  const [error, setError] = useState("");
  const [refresh, setRefresh] = useState(0);
  const [createOpen, setCreateOpen] = useState(false);

  useEffect(() => {
    const controller = new AbortController();
    setLoadingStats(true);
    adminStats(controller.signal)
      .then((value) => {
        if (!controller.signal.aborted) setStats(value);
      })
      .catch((cause) => {
        if (!controller.signal.aborted) setError(errorText(cause));
      })
      .finally(() => {
        if (!controller.signal.aborted) setLoadingStats(false);
      });
    return () => controller.abort();
  }, [refresh]);

  useEffect(() => {
    const controller = new AbortController();
    setLoadingUsers(true);
    adminUsers(
      { q: query, status: statusFilter, offset: userOffset, limit: USERS_PAGE },
      controller.signal,
    )
      .then((page) => {
        if (controller.signal.aborted) return;
        setUsers(page.items);
        setUserTotal(page.total);
      })
      .catch((cause) => {
        if (!controller.signal.aborted) setError(errorText(cause));
      })
      .finally(() => {
        if (!controller.signal.aborted) setLoadingUsers(false);
      });
    return () => controller.abort();
  }, [query, statusFilter, userOffset, refresh]);

  useEffect(() => {
    const controller = new AbortController();
    setLoadingFeedback(true);
    adminFeedback(
      {
        status: feedbackFilter,
        offset: feedbackOffset,
        limit: FEEDBACK_PAGE,
      },
      controller.signal,
    )
      .then((page) => {
        if (controller.signal.aborted) return;
        setFeedback(page.items);
        setFeedbackTotal(page.total);
      })
      .catch((cause) => {
        if (!controller.signal.aborted) setError(errorText(cause));
      })
      .finally(() => {
        if (!controller.signal.aborted) setLoadingFeedback(false);
      });
    return () => controller.abort();
  }, [feedbackFilter, feedbackOffset, refresh]);

  function reload() {
    setError("");
    setRefresh((value) => value + 1);
  }

  async function changeFeedback(item: AdminFeedback, status: "read" | "resolved") {
    setBusyFeedback(item.id);
    setError("");
    try {
      await setFeedbackStatus(item.id, status, csrf);
      reload();
    } catch (cause) {
      setError(errorText(cause));
    } finally {
      setBusyFeedback(null);
    }
  }

  const statCards = [
    {
      label: "Пользователи",
      value: stats?.users.total,
      hint: stats
        ? `${stats.users.active} активных · +${stats.users.new_7d} за 7 дней`
        : "Загружаем…",
      icon: Users,
    },
    {
      label: "Тренировки",
      value: stats?.trainings.total,
      hint: stats
        ? `${stats.trainings.active} идут · +${stats.trainings.last_7d} за 7 дней`
        : "Загружаем…",
      icon: Mountain,
    },
    {
      label: "Пролазы",
      value: stats?.ascents.total,
      hint: stats
        ? `${stats.ascents.last_7d} за 7 дней`
        : "Загружаем…",
      icon: CheckCheck,
    },
    {
      label: "Обратная связь",
      value: stats?.feedback.total,
      hint: stats
        ? `${stats.feedback.new} новых · ${stats.feedback.last_7d} за 7 дней`
        : "Загружаем…",
      icon: MessageSquare,
    },
  ] as const;

  return (
    <section className="admin-page">
      <header className="admin-head">
        <div>
          <p className="eyebrow">УПРАВЛЕНИЕ</p>
          <h1>Админ-панель</h1>
          <p>
            Пользователи, простые показатели журнала и обратная связь с сайта.
          </p>
        </div>
        <button
          type="button"
          className="btn btn-outline-secondary admin-refresh"
          onClick={reload}
        >
          <RefreshCw size={16} /> Обновить
        </button>
      </header>

      {error && (
        <div className="admin-error" role="alert">
          {error}
          <button type="button" className="btn btn-link" onClick={reload}>
            Повторить
          </button>
        </div>
      )}

      <div className={`admin-stats ${loadingStats ? "is-loading" : ""}`}>
        {statCards.map((card) => (
          <article className="admin-stat" key={card.label}>
            <span className="admin-stat-icon">
              <card.icon size={19} aria-hidden="true" />
            </span>
            <span className="admin-stat-label">{card.label}</span>
            <strong>{card.value === undefined ? "—" : number.format(card.value)}</strong>
            <small>{card.hint}</small>
          </article>
        ))}
      </div>
      {stats && (
        <p className="admin-footnote">
          Каталог: {number.format(stats.catalog.locations)} локаций ·{" "}
          {number.format(stats.catalog.sections)} секторов ·{" "}
          {number.format(stats.catalog.routes)} трасс ·{" "}
          {number.format(stats.photos.total)} фото · новых пользователей за
          30 дней: {number.format(stats.users.new_30d)}
        </p>
      )}

      <div className="admin-grid">
        <section className="admin-panel" aria-labelledby="admin-users-heading">
          <header className="admin-panel-head">
            <div>
              <h2 id="admin-users-heading">Пользователи</h2>
              <p>{number.format(userTotal)} всего</p>
            </div>
            <button
              type="button"
              className="btn btn-primary admin-create"
              onClick={() => setCreateOpen(true)}
            >
              <Plus size={16} /> Создать
            </button>
          </header>
          <div className="admin-toolbar">
            <form
              className="admin-search"
              onSubmit={(event) => {
                event.preventDefault();
                setUserOffset(0);
                setQuery(search.trim());
              }}
            >
              <Search size={16} aria-hidden="true" />
              <input
                className="form-control"
                value={search}
                onChange={(event) => setSearch(event.target.value)}
                placeholder="Имя, ID или Telegram/VK"
                aria-label="Поиск пользователей"
              />
              <button type="submit" className="btn btn-outline-secondary">
                Найти
              </button>
            </form>
            <select
              className="form-select admin-filter"
              value={statusFilter}
              onChange={(event) => {
                setStatusFilter(event.target.value);
                setUserOffset(0);
              }}
              aria-label="Статус пользователя"
            >
              <option value="">Все статусы</option>
              <option value="active">Активные</option>
              <option value="pending_approval">Ожидают</option>
              <option value="blocked">Заблокированные</option>
            </select>
          </div>

          <div className="admin-table-wrap">
            <table className="admin-table">
              <thead>
                <tr>
                  <th>Пользователь</th>
                  <th>Доступ</th>
                  <th>Роль</th>
                  <th>Идентификаторы</th>
                  <th>Тренировки / пролазы</th>
                  <th>Создан</th>
                </tr>
              </thead>
              <tbody>
                {users.map((item) => (
                  <tr key={item.id}>
                    <td data-label="Пользователь">
                      <div className="admin-user-name">
                        <strong>{item.name}</strong>
                        <small>{item.id}</small>
                      </div>
                    </td>
                    <td data-label="Доступ">
                      <span className={`admin-status ${item.status}`}>
                        {userStatus[item.status] ?? item.status}
                      </span>
                    </td>
                    <td data-label="Роль">{roles[item.role] ?? item.role}</td>
                    <td data-label="Идентификаторы">
                      <div className="admin-identities">
                        {item.telegram_id && <span>TG {item.telegram_id}</span>}
                        {item.vk_id && <span>VK {item.vk_id}</span>}
                        {!item.telegram_id && !item.vk_id && (
                          <span className="admin-muted">не привязан</span>
                        )}
                      </div>
                    </td>
                    <td className="admin-counts" data-label="Тренировки / пролазы">
                      {number.format(item.trainings_count)} /{" "}
                      {number.format(item.ascents_count)}
                    </td>
                    <td data-label="Создан" title={formatDate(item.created_at, true)}>
                      {formatDate(item.created_at)}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
            {loadingUsers && <p className="admin-empty">Загружаем пользователей…</p>}
            {!loadingUsers && users.length === 0 && (
              <p className="admin-empty">Никого не нашли.</p>
            )}
          </div>
          <div className="admin-pager">
            <button
              type="button"
              className="btn btn-outline-secondary btn-sm"
              disabled={userOffset === 0}
              onClick={() => setUserOffset(Math.max(0, userOffset - USERS_PAGE))}
            >
              <ChevronLeft size={15} /> Назад
            </button>
            <span>
              {userTotal === 0
                ? "0"
                : `${userOffset + 1}–${Math.min(userOffset + USERS_PAGE, userTotal)} из ${number.format(userTotal)}`}
            </span>
            <button
              type="button"
              className="btn btn-outline-secondary btn-sm"
              disabled={userOffset + USERS_PAGE >= userTotal}
              onClick={() => setUserOffset(userOffset + USERS_PAGE)}
            >
              Дальше <ChevronRight size={15} />
            </button>
          </div>
        </section>

        <section className="admin-panel" aria-labelledby="admin-feedback-heading">
          <header className="admin-panel-head">
            <div>
              <h2 id="admin-feedback-heading">Обратная связь</h2>
              <p>{number.format(feedbackTotal)} всего</p>
            </div>
            <select
              className="form-select admin-filter"
              value={feedbackFilter}
              onChange={(event) => {
                setFeedbackFilter(event.target.value);
                setFeedbackOffset(0);
              }}
              aria-label="Статус обратной связи"
            >
              <option value="">Все сообщения</option>
              <option value="new">Новые</option>
              <option value="read">Прочитанные</option>
              <option value="resolved">Решённые</option>
            </select>
          </header>

          <div className="admin-feedback-list">
            {feedback.map((item) => (
              <article className={`admin-feedback ${item.status}`} key={item.id}>
                <header>
                  <span className={`admin-kind ${item.kind}`}>
                    {kinds[item.kind] ?? item.kind}
                  </span>
                  <time dateTime={item.created_at}>
                    {formatDate(item.created_at, true)}
                  </time>
                </header>
                <p className="admin-feedback-message">{item.message}</p>
                <div className="admin-feedback-meta">
                  <span>{item.user_name ?? "Гость"}</span>
                  {item.contact && <span>· {item.contact}</span>}
                  {item.page && <code>{item.page}</code>}
                </div>
                <footer>
                  <span className={`admin-status ${item.status}`}>
                    {feedbackStatus[item.status] ?? item.status}
                  </span>
                  <div className="admin-feedback-actions">
                    {item.status === "new" && (
                      <button
                        type="button"
                        className="btn btn-outline-secondary btn-sm"
                        disabled={busyFeedback === item.id}
                        onClick={() => void changeFeedback(item, "read")}
                      >
                        Прочитано
                      </button>
                    )}
                    {item.status !== "resolved" && (
                      <button
                        type="button"
                        className="btn btn-outline-secondary btn-sm"
                        disabled={busyFeedback === item.id}
                        onClick={() => void changeFeedback(item, "resolved")}
                      >
                        Решено
                      </button>
                    )}
                  </div>
                </footer>
              </article>
            ))}
            {loadingFeedback && <p className="admin-empty">Загружаем сообщения…</p>}
            {!loadingFeedback && feedback.length === 0 && (
              <p className="admin-empty">Сообщений пока нет.</p>
            )}
          </div>

          <div className="admin-pager">
            <button
              type="button"
              className="btn btn-outline-secondary btn-sm"
              disabled={feedbackOffset === 0}
              onClick={() =>
                setFeedbackOffset(Math.max(0, feedbackOffset - FEEDBACK_PAGE))
              }
            >
              <ChevronLeft size={15} /> Назад
            </button>
            <span>
              {feedbackTotal === 0
                ? "0"
                : `${feedbackOffset + 1}–${Math.min(feedbackOffset + FEEDBACK_PAGE, feedbackTotal)} из ${number.format(feedbackTotal)}`}
            </span>
            <button
              type="button"
              className="btn btn-outline-secondary btn-sm"
              disabled={feedbackOffset + FEEDBACK_PAGE >= feedbackTotal}
              onClick={() => setFeedbackOffset(feedbackOffset + FEEDBACK_PAGE)}
            >
              Дальше <ChevronRight size={15} />
            </button>
          </div>
        </section>
      </div>

      {createOpen && (
        <CreateUserDialog
          csrf={csrf}
          onClose={() => setCreateOpen(false)}
          onCreated={() => {
            setCreateOpen(false);
            reload();
          }}
        />
      )}
    </section>
  );
}

function CreateUserDialog({
  csrf,
  onClose,
  onCreated,
}: {
  csrf: string;
  onClose: () => void;
  onCreated: () => void;
}) {
  const [name, setName] = useState("");
  const [timezone, setTimezone] = useState("Europe/Moscow");
  const [role, setRole] = useState<AdminUserCreate["role"]>("user");
  const [status, setStatus] = useState<AdminUserCreate["status"]>("active");
  const [telegramId, setTelegramId] = useState("");
  const [vkId, setVkId] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      if (event.key === "Escape") onClose();
    };
    window.addEventListener("keydown", onKey);
    document.body.style.overflow = "hidden";
    return () => {
      window.removeEventListener("keydown", onKey);
      document.body.style.overflow = "";
    };
  }, [onClose]);

  async function submit(event: FormEvent) {
    event.preventDefault();
    const cleanName = name.trim();
    if (cleanName.length < 1) {
      setError("Укажите имя.");
      return;
    }
    const body: AdminUserCreate = {
      name: cleanName,
      timezone: timezone.trim(),
      role,
      status,
    };
    if (telegramId.trim()) body.telegram_id = telegramId.trim();
    if (vkId.trim()) body.vk_id = vkId.trim();
    setBusy(true);
    setError("");
    try {
      await createAdminUser(body, csrf);
      onCreated();
    } catch (cause) {
      if (cause instanceof ApiError && cause.status === 409) {
        setError("Такой Telegram или VK уже привязан к другому пользователю.");
      } else if (cause instanceof ApiError && cause.status === 422) {
        setError("Проверьте имя, часовой пояс и формат ID — только цифры.");
      } else if (cause instanceof ApiError && cause.status === 403) {
        setError("Недостаточно прав.");
      } else {
        setError("Не удалось создать пользователя. Попробуйте ещё раз.");
      }
    } finally {
      setBusy(false);
    }
  }

  return (
    <div
      className="admin-backdrop"
      onMouseDown={(event) => {
        if (event.target === event.currentTarget) onClose();
      }}
    >
      <section
        className="admin-dialog"
        role="dialog"
        aria-modal="true"
        aria-labelledby="admin-create-title"
      >
        <button
          type="button"
          className="admin-dialog-close"
          aria-label="Закрыть"
          onClick={onClose}
        >
          <X size={18} />
        </button>
        <header>
          <span className="admin-dialog-icon">
            <ShieldCheck size={20} aria-hidden="true" />
          </span>
          <div>
            <h2 id="admin-create-title">Новый пользователь</h2>
            <p>Аккаунт появится в каталоге сразу.</p>
          </div>
        </header>
        <form onSubmit={submit}>
          <div className="admin-form-grid">
            <label className="admin-field admin-field-wide">
              <span>Имя</span>
              <input
                className="form-control"
                value={name}
                onChange={(event) => setName(event.target.value)}
                maxLength={200}
                autoFocus
                required
              />
            </label>
            <label className="admin-field">
              <span>Часовой пояс</span>
              <input
                className="form-control"
                value={timezone}
                onChange={(event) => setTimezone(event.target.value)}
                maxLength={100}
                required
              />
            </label>
            <label className="admin-field">
              <span>Роль</span>
              <select
                className="form-select"
                value={role}
                onChange={(event) => setRole(event.target.value as AdminUserCreate["role"])}
              >
                <option value="user">Пользователь</option>
                <option value="support">Поддержка</option>
                <option value="admin">Администратор</option>
              </select>
            </label>
            <label className="admin-field">
              <span>Доступ</span>
              <select
                className="form-select"
                value={status}
                onChange={(event) =>
                  setStatus(event.target.value as AdminUserCreate["status"])
                }
              >
                <option value="active">Активен</option>
                <option value="pending_approval">Ожидает</option>
                <option value="blocked">Заблокирован</option>
              </select>
            </label>
            <label className="admin-field">
              <span>Telegram ID</span>
              <input
                className="form-control"
                value={telegramId}
                onChange={(event) => setTelegramId(event.target.value)}
                inputMode="numeric"
                pattern="[1-9][0-9]{0,19}"
                placeholder="123456789"
              />
            </label>
            <label className="admin-field">
              <span>VK ID</span>
              <input
                className="form-control"
                value={vkId}
                onChange={(event) => setVkId(event.target.value)}
                inputMode="numeric"
                pattern="[1-9][0-9]{0,19}"
                placeholder="123456789"
              />
            </label>
          </div>
          <p className="admin-form-note">
            Без Telegram или VK пользователь не сможет войти, но останется в
            списке. ID — только цифры; один ID нельзя привязать дважды.
          </p>
          {error && (
            <p className="admin-form-error" role="alert">
              {error}
            </p>
          )}
          <div className="admin-dialog-actions">
            <button type="button" className="btn btn-outline-secondary" onClick={onClose}>
              Отмена
            </button>
            <button type="submit" className="btn btn-primary" disabled={busy}>
              {busy ? "Создаём…" : "Создать"}
            </button>
          </div>
        </form>
      </section>
    </div>
  );
}
