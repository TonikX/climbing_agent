import React, { useEffect, useRef, useState } from "react";
import { createRoot } from "react-dom/client";
import {
  AreaChart,
  Area,
  CartesianGrid,
  XAxis,
  YAxis,
  Tooltip,
  ResponsiveContainer,
} from "recharts";
import {
  Mountain,
  LayoutDashboard,
  ChartNoAxesCombined,
  NotebookTabs,
  UserRound,
  ArrowUpRight,
  ChevronRight,
  ArrowLeft,
  Menu,
  X,
  ExternalLink,
  ShieldCheck,
} from "lucide-react";
import {
  ApiError,
  dashboard,
  request,
  trainingPage,
  type Filters,
  type Training,
  type Attempt,
  type Summary,
  type Grade,
  type Period,
  type User,
  type BrowserSession,
  type PlaceFilters,
} from "./api";
import * as demo from "./demo";
import { readStatisticsView, type StatisticsView } from "./statistics-view";
import "bootstrap/dist/css/bootstrap.min.css";
import "./style.css";
import { Pyramid } from "./Pyramid";
import { AttemptForm } from "./AttemptForm";
import { BelaySummary } from "./BelaySummary";
import { TrainingControls } from "./TrainingControls";
import { TrainingMemories } from "./TrainingMemories";
import { TrainingPost } from "./TrainingPost";
import { TrainingEdit } from "./TrainingEdit";
import { AttemptEdit } from "./AttemptEdit";
import "./bootstrap-theme.css";
import { ThemeToggle } from "./ThemeToggle";
import "./themes.css";
import "./concept-design.css";
import { LandingPage } from "./LandingPage";
import { VkAccountLink } from "./VkAccountLink";
import { AdminPage } from "./AdminPage";
import { FeedbackButton } from "./FeedbackButton";
type Page = "overview" | "trainings" | "profile" | "admin";
const navigation = [
  { id: "overview", label: "Обзор", icon: LayoutDashboard },
  { id: "trainings", label: "Тренировки", icon: NotebookTabs },
  { id: "profile", label: "Профиль", icon: UserRound },
  { id: "admin", label: "Админка", icon: ShieldCheck },
] as const;
const date = (value: string) =>
  new Intl.DateTimeFormat("ru", { day: "numeric", month: "long" }).format(
    new Date(value + "T12:00:00"),
  );
const month = (value: string) =>
  new Intl.DateTimeFormat("ru", { month: "short" })
    .format(new Date(value + "-01T12:00:00"))
    .replace(".", "");
const labels: Record<string, string> = {
  lead: "Нижняя",
  toprope: "Верхняя",
  top_rope: "Верхняя",
  auto_belay: "Автостраховка",
  bouldering: "Боулдеринг",
  flash: "Flash",
  onsight: "Onsight",
  redpoint: "Red Point",
  hang: "С зависанием",
  with_hangs: "С зависанием",
  not_reached: "Не долез",
  fall: "Со срывом",
  with_falls: "Со срывом",
  unknown: "Не указано",
};
const label = (v: string) => labels[v] ?? v;
const trainingPlace = (t: Training) =>
  t.locations?.map((p) => p.name).join(" · ") ||
  t.demoLocation ||
  "Место не указано";
const trainingContext = (t: Training) => {
  const regions = [
    ...new Set(t.locations?.map((p) => p.region).filter(Boolean)),
  ].join(", ");
  const sectors = t.sectors?.join(", ") || t.demoSector;
  return (
    [regions, sectors && `Секторы: ${sectors}`].filter(Boolean).join(" · ") ||
    "Регион и сектор не указаны"
  );
};
function App() {
  const params = new URLSearchParams(location.search);
  const [statisticsView, setStatisticsView] = useState<StatisticsView>(() =>
    readStatisticsView(location.search),
  );
  const advanced = statisticsView === "advanced";
  const [isDemo, setDemo] = useState(params.get("demo") === "1");
  const [page, setPage] = useState<Page>(() =>
    location.pathname.replace(/\/+$/, "") === "/admin"
      ? "admin"
      : ((navigation.some((n) => n.id === params.get("page"))
          ? params.get("page")
          : "overview") as Page),
  );
  const iso = (d: Date) =>
    `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
  const [filters, setFilters] = useState<Filters>({
    from: params.get("from") ?? "",
    to: params.get("to") ?? "",
    grade: params.get("grade") || "",
    region: params.get("region") || "",
    areaId: params.get("area_id") || "",
    environment: params.get("environment") || "",
    discipline: params.get("discipline") || "",
  });
  const [preset, setPreset] = useState(
    params.get("from") || params.get("to") ? "custom" : "all",
  );
  const [mobile, setMobile] = useState(false);
  const [selected, setSelected] = useState<Training | null>(null);
  const [postTrainings, setPostTrainings] = useState<Training[]>([]);
  useEffect(() => setPostTrainings([]), [isDemo]);
  const [editing, setEditing] = useState(false);
  const [editingAttempt, setEditingAttempt] = useState<Attempt | null>(null);
  const reopenTraining = useRef<Training | null>(null);
  const [capture, setCapture] = useState(false);
  const [repeatAttempt, setRepeatAttempt] = useState<Attempt | null>(null);
  const [user, setUser] = useState<User | null>(null);
  const isAdmin = user?.role === "admin";
  const visibleNavigation = isAdmin
    ? navigation
    : navigation.filter((n) => n.id !== "admin");
  const [csrf, setCsrf] = useState("");
  const [loginEnabled, setLoginEnabled] = useState(false);
  const [vkLoginEnabled, setVkLoginEnabled] = useState(false);
  const [openRegistration, setOpenRegistration] = useState(true);
  const [loginConfigStatus, setLoginConfigStatus] = useState<"loading" | "ready" | "failed">("loading");
  const [loginConfigRetry, setLoginConfigRetry] = useState(0);
  const [authError] = useState(params.get("auth_error"));
  const authMessages: Record<string, string> = {
    expired: "Время входа истекло. Попробуйте ещё раз.",
    failed: "Telegram не подтвердил вход. Попробуйте ещё раз.",
    cancelled: "Вход отменён.",
    approval: "Сначала запросите доступ через бота и дождитесь подтверждения.",
    vk_failed: "VK ID не подтвердил вход. Попробуйте ещё раз.",
    vk_conflict: "Этот VK ID уже связан с журналом или в профиле привязан другой аккаунт.",
    vk_access_denied: "Доступ к этому журналу ограничен.",
  };
  const [data, setData] = useState<{
    summary: Summary;
    grades: Grade[];
    periods: Period[];
  } | null>(null);
  const [trainings, setTrainings] = useState<Training[]>([]);
  const [cursor, setCursor] = useState<string | null>(null);
  const [busy, setBusy] = useState(true);
  const [moreBusy, setMoreBusy] = useState(false);
  const [error, setError] = useState<Error | null>(null);
  const [retry, setRetry] = useState(0);
  const [places, setPlaces] = useState<PlaceFilters>({
    regions: [],
    areas: [],
  });
  const generation = useRef(0);
  useEffect(() => {
    if (user && page === "admin" && !isAdmin) setPage("overview");
  }, [user, page, isAdmin]);
  useEffect(() => {
    if (isDemo) return;
    const ac = new AbortController();
    setLoginConfigStatus("loading");
    const timeout = window.setTimeout(() => {
      setLoginConfigStatus("failed");
      ac.abort();
    }, 10000);
    request<{ telegramLoginEnabled: boolean; vkLoginEnabled?: boolean; openRegistration?: boolean }>("/auth/config", ac.signal)
      .then((c) => {
        if (ac.signal.aborted) return;
        if (typeof c?.telegramLoginEnabled !== "boolean" ||
            (c.vkLoginEnabled !== undefined && typeof c.vkLoginEnabled !== "boolean")) {
          throw new Error("Invalid login configuration");
        }
        setLoginEnabled(c.telegramLoginEnabled);
        setVkLoginEnabled(c.vkLoginEnabled === true);
        setOpenRegistration(c.openRegistration !== false);
        setLoginConfigStatus("ready");
      })
      .catch(() => {
        if (ac.signal.aborted) return;
        setLoginConfigStatus("failed");
      })
      .finally(() => window.clearTimeout(timeout));
    return () => {
      window.clearTimeout(timeout);
      ac.abort();
    };
  }, [isDemo, retry, loginConfigRetry]);
  useEffect(() => {
    const q = new URLSearchParams({ page, from: filters.from, to: filters.to });
    if (isDemo) q.set("demo", "1");
    if (filters.grade) q.set("grade", filters.grade);
    if (filters.region) q.set("region", filters.region);
    if (filters.areaId) q.set("area_id", filters.areaId);
    if (filters.environment) q.set("environment", filters.environment);
    if (filters.discipline) q.set("discipline", filters.discipline);
    q.set("view", statisticsView);
    if (page === "admin") {
      history.replaceState(null, "", "/admin");
      return;
    }
    history.replaceState(null, "", "/?" + q);
  }, [page, filters, isDemo, statisticsView]);
  useEffect(() => {
    const ac = new AbortController();
    generation.current += 1;
    setMoreBusy(false);
    setCursor(null);
    setBusy(true);
    setError(null);
    setSelected(reopenTraining.current);
    reopenTraining.current = null;
    setEditing(false);
    setEditingAttempt(null);
    setData(null);
    setTrainings([]);
    if (isDemo) {
      setUser({
        id: "demo",
        name: "Александр",
        timezone: "Europe/Moscow",
        status: "active",
        role: "user",
      });
      setData({
        summary: demo.summary,
        grades: demo.grades,
        periods: demo.periods,
      });
      setTrainings(demo.trainings);
      setCursor(null);
      setBusy(false);
      return () => ac.abort();
    }
    request<BrowserSession>("/auth/session", ac.signal)
      .then(async (auth) => {
        if (ac.signal.aborted) return;
        setUser(auth.user);
        setCsrf(auth.csrfToken);
        const [d, t, options] = await Promise.all([
          dashboard(filters, ac.signal),
          trainingPage(filters, null, ac.signal),
          request<PlaceFilters>("/training-filters", ac.signal),
        ]);
        if (ac.signal.aborted) return;
        setData(d);
        setTrainings(t.items);
        setCursor(t.next_cursor);
        setPlaces(options);
      })
      .catch((e) => {
        if (ac.signal.aborted) return;
        if (e instanceof ApiError && e.status === 401) {
          setUser(null);
          setCsrf("");
          setPostTrainings([]);
        }
        setError(e);
      })
      .finally(() => {
        if (!ac.signal.aborted) setBusy(false);
      });
    return () => ac.abort();
  }, [isDemo, filters, retry]);
  async function logout(all = false) {
    setMoreBusy(true);
    try {
      await request<void>(
        all ? "/auth/logout-all" : "/auth/logout",
        undefined,
        { method: "POST", csrf },
      );
      setUser(null);
      setData(null);
      setTrainings([]);
      setPostTrainings([]);
      setCsrf("");
      setRetry((v) => v + 1);
    } catch (e) {
      setError(e as Error);
    } finally {
      setMoreBusy(false);
    }
  }
  function navigate(p: Page) {
    setPage(p);
    setSelected(null);
    setMobile(false);
  }
  function exitDemo() {
    setBusy(true);
    setUser(null);
    setDemo(false);
  }
  function onTrainingSaved(updated: Training) {
    setEditing(false);
    setEditingAttempt(null);
    setSelected(updated);
    if (isDemo) {
      setTrainings((items) =>
        items.map((t) => (t.id === updated.id ? updated : t)),
      );
    } else {
      reopenTraining.current = updated;
      setRetry((v) => v + 1);
    }
  }
  function choosePeriod(value: string) {
    setPreset(value);
    if (value === "all") {
      setFilters({ ...filters, from: "", to: "" });
      return;
    }
    const end = new Date();
    const start = new Date(end);
    if (value === "month") start.setDate(1);
    if (value === "week")
      start.setDate(start.getDate() - ((start.getDay() + 6) % 7));
    if (value === "year") {
      start.setMonth(0, 1);
    }
    setFilters({ ...filters, from: iso(start), to: iso(end) });
  }
  async function loadMore() {
    if (!cursor) return;
    const currentGeneration = generation.current;
    setMoreBusy(true);
    try {
      const t = await trainingPage(
        filters,
        cursor,
        new AbortController().signal,
      );
      if (currentGeneration !== generation.current) return;
      setTrainings((v) => [...v, ...t.items]);
      setCursor(t.next_cursor);
    } catch (e) {
      if (currentGeneration !== generation.current) return;
      setError(e as Error);
    } finally {
      if (currentGeneration === generation.current) setMoreBusy(false);
    }
  }
  const s = data?.summary;
  if (!isDemo && !user) {
    if (busy) return <div role="status" className="loading">Открываем Climbing Journal…</div>;
    const failed = error && !(error instanceof ApiError && error.status === 401);
    return (
      <LandingPage
        loginEnabled={loginEnabled}
        vkLoginEnabled={vkLoginEnabled}
        openRegistration={openRegistration}
        loginConfigStatus={loginConfigStatus}
        onRetryLoginConfig={() => setLoginConfigRetry((value) => value + 1)}
        notice={(authError && authMessages[authError]) || (failed ? "Не удалось подключиться к журналу." : undefined)}
        onRetry={failed ? () => setRetry((v) => v + 1) : undefined}
      />
    );
  }
  const counts = [
    ["Тренировки", s?.trainingsCount, NotebookTabs],
    ["Пролазы", s?.ascentsCount, Mountain],
  ] as const;

  return (
    <div
      className={`shell journal-concept ${page === "overview" && !selected ? "is-overview" : ""}`}
    >
      <aside className={mobile ? "sidebar open" : "sidebar"}>
        <a className="brand" href="/">
          <span className="brand-icon">
            <Mountain size={26} />
          </span>
          <span>
            climbing<span className="brand-sub">JOURNAL</span>
          </span>
        </a>
        <button
          className="mobile-close icon-button btn btn-light"
          aria-label="Закрыть меню"
          onClick={() => setMobile(false)}
        >
          <X />
        </button>
        <div className="nav-label">
          {page === "admin" ? "УПРАВЛЕНИЕ" : "ЛИЧНЫЙ КАБИНЕТ"}
        </div>
        <nav aria-label="Основная навигация">
          {visibleNavigation.map((n) => (
            <button
              key={n.id}
              className={
                page === n.id ? "nav-item nav-link active" : "nav-item nav-link"
              }
              onClick={() => navigate(n.id)}
            >
              <n.icon size={20} />
              {n.label}
              {page === n.id && <span className="nav-dot" />}
            </button>
          ))}
        </nav>
        <div className="sidebar-bottom">
          <div className="bot-card card">
            <Mountain size={23} />
            <strong>
              Каждый пролаз —<br />
              часть твоего пути.
            </strong>
            <p>Записывай тренировки в Telegram, следи за прогрессом здесь.</p>
            <a
              href="https://t.me/anton_climbing_bot"
              target="_blank"
              rel="noreferrer"
            >
              Открыть бота <ArrowUpRight size={16} />
            </a>
          </div>
          <button className="account" onClick={() => navigate("profile")}>
            <span className="avatar">{user?.name[0] ?? "Г"}</span>
            <span>
              <strong>{user?.name ?? "Гость"}</strong>
              <small>{isDemo ? "Демо-профиль" : "Личный журнал"}</small>
            </span>
            <ChevronRight size={16} />
          </button>
        </div>
      </aside>
      <div className="workspace">
        <header className="topbar">
          <button
            className="mobile-menu icon-button btn btn-light"
            aria-label="Открыть меню"
            onClick={() => setMobile(true)}
          >
            <Menu />
          </button>
          <span>
            {page === "admin" ? "Управление" : "Личный журнал"}{" "}
            <span className="crumb">
              / {navigation.find((n) => n.id === page)?.label}
            </span>
          </span>
          <div className="top-actions">
            <ThemeToggle />
            {page !== "admin" && (
              <span className="privacy">
                <span /> Только ваши данные
              </span>
            )}
            <a
              href="https://t.me/anton_climbing_bot"
              target="_blank"
              rel="noreferrer"
            >
              Telegram <ExternalLink size={14} />
            </a>
          </div>
        </header>
        <main>
          {page !== "admin" && (
          <div
            className={
              page === "overview" && !selected && user
                ? "overview-hero"
                : "page-hero"
            }
          >
            <div className="page-heading">
              <div>
                <div className="eyebrow">ТВОЙ ЛИЧНЫЙ ЖУРНАЛ</div>
                <h1>
                  {selected
                    ? "Тренировка"
                    : {
                        overview: (
                          <>
                            Выше.
                            <br />С каждой попыткой.
                          </>
                        ),
                        trainings: "Твои тренировки",
                        profile: "Личный профиль",
                        admin: "Админ-панель",
                      }[page]}
                </h1>
                <p>
                  {selected
                    ? date(selected.local_date)
                    : {
                        overview:
                          "Тренировки, маршруты и твой прогресс — в одном месте.",
                        trainings:
                          "История выходов, маршрутов и маленьких побед.",
                        profile: "Один аккаунт для сайта и Telegram-бота.",
                        admin: "Пользователи, статистика и обратная связь.",
                      }[page]}
                </p>
              </div>
              {user && !busy && page !== "overview" ? (
                <button
                  className="capture-open btn btn-primary"
                  onClick={() => {
                    setRepeatAttempt(null);
                    setCapture(true);
                  }}
                >
                  + Записать пролаз
                </button>
              ) : (
                <span className="heading-mark" aria-hidden="true">
                  <Mountain size={52} strokeWidth={1} />
                </span>
              )}
            </div>
            {user && !busy && (
              <TrainingControls
                onRecord={
                  page === "overview"
                    ? () => {
                        setRepeatAttempt(null);
                        setCapture(true);
                      }
                    : undefined
                }
                csrf={csrf}
                demo={isDemo}
                timezone={user.timezone}
                refresh={retry}
                onChanged={() => setRetry((v) => v + 1)}
                onOpen={(t) => {
                  setSelected(t);
                  setPage("trainings");
                }}
              />
            )}
          </div>
          )}
          {page === "admin" &&
            (isAdmin ? (
              <AdminPage csrf={csrf} />
            ) : (
              <section className="panel card">
                <h2>Админ-панель</h2>
                <p>Доступ только для администраторов.</p>
              </section>
            ))}
          {isDemo && (
            <div className="demo-banner alert alert-warning">
              <span>
                <strong>Демонстрационный журнал</strong> · Пример интерфейса, не
                ваши тренировки. Фильтры не изменяют пример.
              </span>
              <button
                className="btn btn-outline-secondary"
                onClick={exitDemo}
              >
                Перейти к своим данным <ArrowUpRight size={14} />
              </button>
            </div>
          )}
          {page !== "admin" && (
          <>
              {page !== "profile" && !selected && (
                <div className="filterbar">
                  <div className="segments btn-group" aria-label="Период">
                    {[
                      ["week", "Неделя"],
                      ["month", "Месяц"],
                      ["year", "Год"],
                      ["all", "Всё время"],
                    ].map(([id, title]) => (
                      <button
                        key={id}
                        disabled={isDemo}
                        className={
                          preset === id
                            ? "btn btn-primary chosen"
                            : "btn btn-outline-secondary"
                        }
                        onClick={() => choosePeriod(id)}
                      >
                        {title}
                      </button>
                    ))}
                  </div>
                  <div className="date-filters">
                    <label>
                      <span className="sr-only">Начало периода</span>
                      <input
                        className="form-control"
                        disabled={isDemo}
                        type="date"
                        value={filters.from}
                        max={filters.to}
                        onChange={(e) => {
                          setPreset("custom");
                          setFilters({ ...filters, from: e.target.value });
                        }}
                      />
                    </label>
                    <span>—</span>
                    <label>
                      <span className="sr-only">Конец периода</span>
                      <input
                        className="form-control"
                        disabled={isDemo}
                        type="date"
                        value={filters.to}
                        min={filters.from}
                        onChange={(e) => {
                          setPreset("custom");
                          setFilters({ ...filters, to: e.target.value });
                        }}
                      />
                    </label>
                    <label>
                      <span className="sr-only">Категория</span>
                      <select
                        className="form-select"
                        disabled={isDemo}
                        value={filters.grade}
                        onChange={(e) =>
                          setFilters({ ...filters, grade: e.target.value })
                        }
                      >
                        <option value="">Все категории</option>
                        {[
                          "5A",
                          "5B",
                          "5C",
                          "6A",
                          "6A+",
                          "6B",
                          "6B/6B+",
                          "6B+",
                          "6C",
                          "6C+",
                          "7A",
                          "7A+",
                          "7B",
                          "7C",
                          "8A",
                          "8B",
                          "8C",
                          "9A",
                        ].map((g) => (
                          <option key={g}>{g}</option>
                        ))}
                      </select>
                    </label>
                  </div>
                  <div className="place-filters">
                    <label>
                      <span>Место лазания</span>
                      <select
                        className="form-select"
                        disabled={isDemo}
                        value={filters.environment || ""}
                        onChange={(e) =>
                          setFilters({
                            ...filters,
                            environment: e.target.value,
                          })
                        }
                      >
                        <option value="">Скалы и скалодром</option>
                        <option value="outdoor">Скалы</option>
                        <option value="indoor">Скалодром</option>
                      </select>
                    </label>
                    <label>
                      <span>Дисциплина</span>
                      <select
                        className="form-select"
                        disabled={isDemo}
                        value={filters.discipline || ""}
                        onChange={(e) =>
                          setFilters({ ...filters, discipline: e.target.value })
                        }
                      >
                        <option value="">Все дисциплины</option>
                        <option value="rope">Трудность</option>
                        <option value="bouldering">Боулдеринг</option>
                      </select>
                    </label>
                    <label>
                      <span>Регион</span>
                      <select
                        className="form-select"
                        disabled={isDemo}
                        value={filters.region}
                        onChange={(e) =>
                          setFilters({
                            ...filters,
                            region: e.target.value,
                            areaId: "",
                          })
                        }
                      >
                        <option value="">Все регионы</option>
                        {places.regions.map((region) => (
                          <option key={region} value={region}>
                            {region}
                          </option>
                        ))}
                      </select>
                    </label>
                    <label>
                      <span>Район</span>
                      <select
                        className="form-select"
                        disabled={isDemo}
                        value={filters.areaId}
                        onChange={(e) =>
                          setFilters({ ...filters, areaId: e.target.value })
                        }
                      >
                        <option value="">Все районы</option>
                        {places.areas
                          .filter(
                            (area) =>
                              !filters.region || area.region === filters.region,
                          )
                          .map((area) => (
                            <option key={area.id} value={area.id}>
                              {area.name}
                              {!filters.region && area.region
                                ? ` · ${area.region}`
                                : ""}
                            </option>
                          ))}
                      </select>
                    </label>
                    {(filters.region || filters.areaId) && (
                      <button
                        className="text-button btn btn-link"
                        onClick={() =>
                          setFilters({ ...filters, region: "", areaId: "" })
                        }
                      >
                        Сбросить место
                      </button>
                    )}
                  </div>
                </div>
              )}
              {page === "overview" && !selected && (
                <div className="statistics-view">
                  <div>
                    <strong>Отображение статистики</strong>
                    <span>
                      {advanced
                        ? "Все показатели, графики и подробные таблицы"
                        : "Главное за выбранный период"}
                    </span>
                  </div>
                  <div
                    className="segments btn-group"
                    role="group"
                    aria-label="Режим статистики"
                  >
                    {(
                      [
                        ["simple", "Простой"],
                        ["advanced", "Расширенный"],
                      ] as const
                    ).map(([value, title]) => (
                      <button
                        key={value}
                        type="button"
                        className={
                          statisticsView === value
                            ? "btn btn-primary chosen"
                            : "btn btn-outline-secondary"
                        }
                        aria-pressed={statisticsView === value}
                        onClick={() => setStatisticsView(value)}
                      >
                        {title}
                      </button>
                    ))}
                  </div>
                </div>
              )}
              {busy ? (
                <div role="status" className="loading">
                  <span className="spinner" /> Загружаем журнал…
                </div>
              ) : (
                <>
                  {error && (
                    <div
                      role="alert"
                      className="demo-banner alert alert-warning"
                    >
                      {error.message}
                      <button
                        className="btn btn-outline-secondary"
                        onClick={() => setRetry((v) => v + 1)}
                      >
                        Повторить
                      </button>
                    </div>
                  )}
                  {selected ? (
                    <section className="panel detail card">
                      <button
                        className="text-button back btn btn-link"
                        onClick={() => setSelected(null)}
                      >
                        <ArrowLeft size={16} /> К тренировкам
                      </button>
                      <div className="section-heading">
                        <div>
                          <h2>
                            {trainingPlace(selected)} ·{" "}
                            {date(selected.local_date)}
                          </h2>
                          <p>
                            {trainingContext(selected)} ·{" "}
                            {selected.duration_minutes === null
                              ? "Длительность не указана"
                              : selected.duration_minutes + " мин"}
                          </p>
                        </div>
                        <div className="training-buttons">
                          {selected.status === "completed" && (
                            <TrainingPost key={selected.id} trainings={[selected]} demo={isDemo} csrf={csrf} />
                          )}
                          <button
                            className="btn btn-outline-secondary"
                            onClick={() => setEditing(true)}
                          >
                            Изменить тренировку
                          </button>
                          <span className="badge">
                            {selected.status === "active"
                              ? "Идёт сейчас"
                              : "Завершена"}
                          </span>
                        </div>
                      </div>
                      {selected.physical_state && (
                        <p>Самочувствие: {selected.physical_state}</p>
                      )}
                      <TrainingMemories key={selected.id + ":" + selected.version} training={selected} csrf={csrf} demo={isDemo}
                        onChanged={() => {
                          if (!isDemo) void request<Training>(`/trainings/${encodeURIComponent(selected.id)}`).then(setSelected).catch(() => {});
                        }} />
                      {selected.attempts.filter((a) => !a.is_test).length ===
                      0 ? (
                        <p className="empty">Реальных попыток пока нет.</p>
                      ) : (
                        selected.attempts
                          .filter((a) => !a.is_test)
                          .map((a) => (
                            <article className="attempt" key={a.id}>
                              <div className="attempt-title">
                                <span className="grade-chip badge rounded-pill">
                                  {a.route_snapshot.grade ?? "—"}
                                </span>
                                <div>
                                  <h3>
                                    {a.route_snapshot.name ?? "Без названия"}
                                  </h3>
                                </div>
                                <span
                                  className={
                                    a.clean_ascent ? "badge clean" : "badge"
                                  }
                                >
                                  {a.clean_ascent === true
                                    ? "✓ Чисто"
                                    : a.reached_top === true
                                      ? a.clean_ascent === false
                                        ? "Дошёл до конца · не чисто"
                                        : "Дошёл до конца · чистота неизвестна"
                                      : a.reached_top === false
                                        ? "Не долез"
                                        : a.clean_ascent === false
                                          ? "Не чисто · результат неизвестен"
                                          : "Результат неизвестен"}
                                </span>
                              </div>
                              {(a.route_snapshot.color ||
                                a.route_snapshot.description ||
                                a.route_snapshot.zone) && (
                                <p>
                                  {[
                                    a.route_snapshot.zone,
                                    a.route_snapshot.color,
                                    a.route_snapshot.description,
                                  ]
                                    .filter(Boolean)
                                    .join(" · ")}
                                </p>
                              )}
                              <dl className="attempt-fields">
                                <div>
                                  <dt>Стиль</dt>
                                  <dd>{label(a.style)}</dd>
                                </div>
                                <div>
                                  <dt>Страховка</dt>
                                  <dd>{label(a.belay)}</dd>
                                </div>
                                <div>
                                  <dt>Срывы / зависания</dt>
                                  <dd>
                                    {a.falls ?? "—"} / {a.hangs ?? "—"}
                                  </dd>
                                </div>
                              </dl>
                              {a.notes && (
                                <p className="attempt-note">{a.notes}</p>
                              )}
                              {selected.environment === "indoor" &&
                                selected.status === "active" && (
                                  <div className="training-buttons">
                                    <button
                                      className="btn btn-outline-secondary"
                                      onClick={() => {
                                        setRepeatAttempt(a);
                                        setCapture(true);
                                      }}
                                    >
                                      Ещё попытка
                                    </button>
                                    <button
                                      className="btn btn-outline-secondary"
                                      onClick={() => {
                                        setRepeatAttempt(null);
                                        setCapture(true);
                                      }}
                                    >
                                      Другая трасса
                                    </button>
                                  </div>
                                )}
                              <div className="training-buttons">
                                <button
                                  className="btn btn-outline-secondary"
                                  onClick={() => setEditingAttempt(a)}
                                >
                                  Изменить пролаз
                                </button>
                              </div>
                            </article>
                          ))
                      )}
                    </section>
                  ) : (
                    <>
                      {page === "overview" && (
                        <>
                          <div
                            className={`overview-summary ${advanced ? "summary-advanced" : ""}`}
                          >
                            <div className="kpis">
                              {counts.map(([title, value, Icon]) => (
                                <div key={title} className="kpi card">
                                  <div>
                                    <span>{title}</span>
                                    <Icon size={18} />
                                  </div>
                                  <strong>{value ?? "—"}</strong>
                                  <small>
                                    {title === "Пролазы"
                                      ? "Дошёл до конца"
                                      : "За выбранный период"}
                                  </small>
                                </div>
                              ))}
                            </div>
                            <div className="maxima">
                              <span className="max-label">ТВОЙ МАКСИМУМ</span>
                              {(advanced
                                ? [
                                    ["Пробовал", s?.maxAttemptedGrade],
                                    ["Дошёл до конца", s?.maxReachedTopGrade],
                                    ["Пролез чисто", s?.maxCompletedGrade],
                                  ]
                                : [["Пролез чисто", s?.maxCompletedGrade]]
                              ).map(([title, g]) => (
                                <div key={title}>
                                  <span>{title}</span>
                                  <strong>{g ?? "—"}</strong>
                                </div>
                              ))}
                              <Mountain
                                className="max-mountain"
                                size={62}
                                strokeWidth={1}
                              />
                            </div>
                          </div>
                          <BelaySummary summary={s} advanced={advanced} />
                        </>
                      )}
                      {advanced && page === "overview" && (
                        <div className="charts">
                          <section className="panel card">
                            <div className="section-heading">
                              <div>
                                <h2>Движение вверх</h2>
                                <p>
                                  До 6 последних месяцев с тренировками в
                                  периоде
                                </p>
                              </div>
                              <ChartNoAxesCombined size={20} />
                            </div>
                            <div className="legend">
                              <span>
                                <i /> Попытки
                              </span>
                              <span>
                                <i className="light" /> Чистые пролазы
                              </span>
                            </div>
                            {!data?.periods.length ? (
                              <p className="empty">
                                В выбранном периоде тренировок нет.
                              </p>
                            ) : (
                              <div className="chart">
                                <ResponsiveContainer width="100%" height="100%">
                                  <AreaChart
                                    data={[...data.periods]
                                      .reverse()
                                      .map((p) => ({
                                        ...p,
                                        name: month(p.period),
                                      }))}
                                    margin={{
                                      top: 10,
                                      right: 12,
                                      left: -24,
                                      bottom: 0,
                                    }}
                                  >
                                    <defs>
                                      <linearGradient
                                        id="fade"
                                        x1="0"
                                        y1="0"
                                        x2="0"
                                        y2="1"
                                      >
                                        <stop
                                          offset="0%"
                                          stopColor="var(--journal-chart-attempts, #24664f)"
                                          stopOpacity={0.18}
                                        />
                                        <stop
                                          offset="100%"
                                          stopColor="var(--journal-chart-attempts, #24664f)"
                                          stopOpacity={0}
                                        />
                                      </linearGradient>
                                    </defs>
                                    <CartesianGrid
                                      vertical={false}
                                      stroke="#edf0eb"
                                    />
                                    <XAxis
                                      dataKey="name"
                                      axisLine={false}
                                      tickLine={false}
                                      tick={{ fill: "#808982", fontSize: 12 }}
                                    />
                                    <YAxis
                                      axisLine={false}
                                      tickLine={false}
                                      allowDecimals={false}
                                      tick={{ fill: "#808982", fontSize: 12 }}
                                    />
                                    <Tooltip />
                                    <Area
                                      name="Попытки"
                                      type="monotone"
                                      dataKey="attemptsCount"
                                      stroke="var(--journal-chart-attempts, #24664f)"
                                      fill="url(#fade)"
                                      strokeWidth={2.5}
                                    />
                                    <Area
                                      name="Чистые пролазы"
                                      type="monotone"
                                      dataKey="completedRoutes"
                                      stroke="#a4b970"
                                      fill="transparent"
                                      strokeWidth={2.5}
                                    />
                                  </AreaChart>
                                </ResponsiveContainer>
                              </div>
                            )}
                            <details>
                              <summary>Показать данные таблицей</summary>
                              <div className="table-wrap table-responsive">
                                <table className="table table-hover align-middle">
                                  <thead>
                                    <tr>
                                      <th>Месяц</th>
                                      <th>Попытки</th>
                                      <th>Чисто</th>
                                      <th>Максимум чисто</th>
                                    </tr>
                                  </thead>
                                  <tbody>
                                    {data?.periods.map((p) => (
                                      <tr key={p.period}>
                                        <td>{p.period}</td>
                                        <td>{p.attemptsCount ?? "—"}</td>
                                        <td>{p.completedRoutes ?? "—"}</td>
                                        <td>{p.maxCompletedGrade ?? "—"}</td>
                                      </tr>
                                    ))}
                                  </tbody>
                                </table>
                              </div>
                            </details>
                          </section>
                          <Pyramid
                            grades={data?.grades ?? []}
                            filters={filters}
                            demo={isDemo}
                          />
                        </div>
                      )}
                      {!advanced && page === "overview" && (
                        <Pyramid
                          grades={data?.grades ?? []}
                          filters={filters}
                          demo={isDemo}
                          simple
                        />
                      )}
                      {(page === "overview" || page === "trainings") && (
                        <section className="panel training-panel card">
                          <div className="section-heading">
                            <div>
                              <h2>
                                {page === "overview"
                                  ? "Последние тренировки"
                                  : "Журнал тренировок"}
                              </h2>
                              <p>
                                За выбранный период · с учётом региона, района и
                                категории
                              </p>
                            </div>
                            {page === "overview" && (
                              <button
                                className="text-button btn btn-link"
                                onClick={() => navigate("trainings")}
                              >
                                Весь журнал <ArrowUpRight size={16} />
                              </button>
                            )}
                          </div>
                          {page === "trainings" && (
                            <div className="social-post-actions">
                              <TrainingPost trainings={postTrainings} demo={isDemo} csrf={csrf} />
                              <span>
                                {postTrainings.length
                                  ? `Выбрано тренировок: ${postTrainings.length} из 10`
                                  : "Отметьте до 10 завершённых тренировок для поста."}
                              </span>
                              {postTrainings.length > 0 && (
                                <button type="button" className="btn btn-link" onClick={() => setPostTrainings([])}>
                                  Сбросить выбор
                                </button>
                              )}
                            </div>
                          )}
                          {trainings.length === 0 ? (
                            <p className="empty">
                              По выбранным фильтрам тренировок нет.
                            </p>
                          ) : (
                            (page === "overview"
                              ? trainings.slice(0, 3)
                              : trainings
                            ).map((t) => {
                              const checked = postTrainings.some(({ id }) => id === t.id);
                              return (
                                <div className="training-list-row" key={t.id}>
                                  {page === "trainings" && t.status === "completed" && (
                                    <input
                                      type="checkbox"
                                      className="form-check-input"
                                      aria-label={`Выбрать тренировку ${trainingPlace(t)} · ${date(t.local_date)} для поста`}
                                      checked={checked}
                                      disabled={!checked && postTrainings.length >= 10}
                                      onChange={(event) => {
                                        const include = event.target.checked;
                                        setPostTrainings((items) => include
                                          ? [...items, t]
                                          : items.filter(({ id }) => id !== t.id));
                                      }}
                                    />
                                  )}
                                  <button
                                    className="training-row"
                                    onClick={() => {
                                      setSelected(t);
                                      setPage("trainings");
                                    }}
                                  >
                                    <span className="date-tile">
                                      <strong>
                                        {Number(t.local_date.slice(-2))}
                                      </strong>
                                      <small>
                                        {month(t.local_date.slice(0, 7))}
                                      </small>
                                    </span>
                                    <div className="training-name">
                                      <strong>{trainingPlace(t)}</strong>
                                      <span>{trainingContext(t)}</span>
                                      <span className="training-grades">
                                        Категории:{" "}
                                        {t.grades?.length
                                          ? t.grades.join(" · ")
                                          : "не указаны"}
                                      </span>
                                    </div>
                                    {t.duration_minutes != null && (
                                      <span className="training-duration">
                                        {t.duration_minutes} мин
                                      </span>
                                    )}
                                    <span
                                      className={
                                        "badge " +
                                        (t.status === "active" ? "clean" : "")
                                      }
                                    >
                                      {t.status === "active"
                                        ? "Идёт сейчас"
                                        : "Завершена"}
                                    </span>
                                    <ChevronRight size={18} />
                                  </button>
                                </div>
                              );
                            })
                          )}
                          {page === "trainings" && cursor && (
                            <button
                              className="secondary-button load-more btn btn-outline-secondary"
                              disabled={moreBusy}
                              onClick={loadMore}
                            >
                              {moreBusy ? "Загрузка…" : "Загрузить ещё"}
                            </button>
                          )}
                        </section>
                      )}
                      {page === "profile" && (
                        <section className="panel profile card">
                          <span className="avatar big">{user?.name[0]}</span>
                          <h2>{user?.name}</h2>
                          <dl>
                            <dt>Часовой пояс</dt>
                            <dd>{user?.timezone}</dd>
                            <dt>Доступ</dt>
                            <dd>
                              {user?.status === "active"
                                ? "Подтверждён"
                                : user?.status}
                            </dd>
                            <dt>Источник данных</dt>
                            <dd>
                              {isDemo
                                ? "Демонстрационный пример"
                                : "Личный журнал PostgreSQL"}
                            </dd>
                          </dl>
                          <p className="muted">
                            Запись и редактирование тренировок доступны в
                            Telegram.
                          </p>
                          <a
                            className="primary-button btn btn-primary"
                            href="https://t.me/anton_climbing_bot"
                          >
                            Открыть бота <ArrowUpRight size={16} />
                          </a>
                          {isDemo && (
                            <button
                              className="secondary-button btn btn-outline-secondary"
                              onClick={exitDemo}
                            >
                              Выйти из демонстрации
                            </button>
                          )}
                          {!isDemo && (
                            <div>
                              {vkLoginEnabled && <VkAccountLink csrf={csrf} notice={authError ? authMessages[authError] : undefined} />}
                              <button
                                className="secondary-button btn btn-outline-secondary"
                                disabled={moreBusy}
                                onClick={() => logout()}
                              >
                                Выйти
                              </button>
                              <button
                                className="text-button btn btn-link"
                                disabled={moreBusy}
                                onClick={() => logout(true)}
                              >
                                Выйти со всех устройств
                              </button>
                            </div>
                          )}
                        </section>
                      )}
                    </>
                  )}
                </>
              )}
          </>
          )}
          {editing && selected && (
            <TrainingEdit
              key={selected.id}
              training={selected}
              csrf={csrf}
              demo={isDemo}
              onClose={() => setEditing(false)}
              onSaved={onTrainingSaved}
            />
          )}
          {editingAttempt && selected && (
            <AttemptEdit
              key={editingAttempt.id}
              attempt={editingAttempt}
              training={selected}
              csrf={csrf}
              demo={isDemo}
              onClose={() => setEditingAttempt(null)}
              onSaved={onTrainingSaved}
            />
          )}
          {capture && user && (
            <AttemptForm
              repeat={repeatAttempt}
              csrf={csrf}
              demo={isDemo}
              timezone={user.timezone}
              onClose={() => setCapture(false)}
              onSaved={() => {
                setCapture(false);
                setRetry((v) => v + 1);
              }}
            />
          )}
          <footer>
            <span>
              CLIMBING JOURNAL <span className="footer-dot">·</span> Свой темп.
              Свой маршрут.
            </span>
            <span>
              {isDemo
                ? "Демонстрационные данные"
                : (user?.timezone ?? "Личная статистика")}{" "}
              <span className="footer-dot">·</span> Без LLM при просмотре
            </span>
          </footer>
        </main>
        <nav className="mobile-bottom-nav" aria-label="Навигация на телефоне">
          {visibleNavigation.map((n) => (
            <button
              key={n.id}
              className={page === n.id ? "active" : ""}
              aria-current={page === n.id ? "page" : undefined}
              onClick={() => navigate(n.id)}
            >
              <n.icon size={20} />
              <span>{n.label}</span>
            </button>
          ))}
        </nav>
      </div>
      {page !== "admin" && (
        <FeedbackButton
          csrf={csrf || undefined}
          page={isDemo ? "demo" : "app:" + page}
        />
      )}
    </div>
  );
}
createRoot(document.getElementById("root")!).render(
  <React.StrictMode>
    <App />
  </React.StrictMode>,
);
