import {
  ArrowRight,
  ArrowUpRight,
  Check,
  MapPin,
  Mountain,
  Send,
} from "lucide-react";
import { ThemeToggle } from "./ThemeToggle";
import { FeedbackButton } from "./FeedbackButton";
import "./landing.css";

const botUrl = "https://t.me/anton_climbing_bot";
const telegramAuth = "/api/v1/auth/telegram/start";
const vkAuth = "/api/v1/auth/vk/start";
const demoUrl = "/?demo=1";

const tripPhotos = [
  ["mountain-valley", "Горная долина с извилистой рекой", 512, 911],
  ["climber-on-wall", "Скалолаз на стене над долиной", 512, 911],
  ["foothold", "Нога скалолаза на зацепке, вид сверху", 512, 911],
] as const;

export function LandingPage({
  loginEnabled,
  vkLoginEnabled,
  openRegistration,
  loginConfigStatus,
  onRetryLoginConfig,
  notice,
  onRetry,
}: {
  loginEnabled: boolean;
  vkLoginEnabled: boolean;
  openRegistration: boolean;
  loginConfigStatus: "loading" | "ready" | "failed";
  onRetryLoginConfig: () => void;
  notice?: string;
  onRetry?: () => void;
}) {
  return (
    <div className="landing" id="top">
      <header className="landing-header">
        <div className="landing-wrap landing-header-inner">
          <a className="landing-brand" href="/" aria-label="Climbing Journal, главная">
            <span className="landing-brand-mark">
              <Mountain size={20} aria-hidden="true" />
            </span>
            <span className="landing-brand-name">
              climbing<span>JOURNAL</span>
            </span>
          </a>
          <nav className="landing-nav" aria-label="Разделы страницы">
            <a href="#how">Как это работает</a>
            <a href="#features">Возможности</a>
            <a href="#catalog">Трассы</a>
            <a href="#photos">Фото</a>
          </nav>
          <div className="landing-header-actions">
            <ThemeToggle />
            {vkLoginEnabled || loginEnabled ? (
              <a
                className="landing-btn landing-btn-sm landing-btn-primary"
                href={vkLoginEnabled ? vkAuth : telegramAuth}
              >
                Войти
              </a>
            ) : (
              <a className="landing-btn landing-btn-sm landing-btn-primary" href={botUrl}>
                Бот <ArrowUpRight size={16} aria-hidden="true" />
              </a>
            )}
          </div>
        </div>
      </header>

      <main>
        {notice && (
          <div className="landing-wrap">
            <div className="landing-notice" role="status">
              <span>{notice}</span>
              {onRetry && (
                <button type="button" className="landing-retry" onClick={onRetry}>
                  Повторить
                </button>
              )}
            </div>
          </div>
        )}

        <div className="landing-wrap">
          <section className="landing-hero">
            <div className="landing-hero-copy">
              <p className="landing-eyebrow">Журнал скалолаза</p>
              <h1>
                Лазай.
                <br />
                Записывай.
                <br />
                Замечай <span className="landing-mark">прогресс.</span>
              </h1>
              <p className="landing-lead">
                Записывай пролазы в Telegram или прямо на сайте. Тренировки,
                статистика и фотографии — в одном журнале.
              </p>
              <div className="landing-hero-actions">
                {vkLoginEnabled && (
                  <a className="landing-btn landing-btn-primary" href={vkAuth}>
                    Войти через VK ID
                  </a>
                )}
                {loginEnabled && (
                  <a
                    className={`landing-btn ${vkLoginEnabled ? "landing-btn-outline" : "landing-btn-primary"}`}
                    href={telegramAuth}
                  >
                    Войти через Telegram
                  </a>
                )}
                <a
                  className={`landing-btn ${vkLoginEnabled || loginEnabled ? "landing-btn-outline" : "landing-btn-primary"}`}
                  href={botUrl}
                >
                  Перейти в Telegram-бот{" "}
                  <ArrowUpRight size={17} aria-hidden="true" />
                </a>
              </div>
              <a className="landing-demo-link" href={demoUrl}>
                Попробовать демо без регистрации{" "}
                <ArrowRight size={15} aria-hidden="true" />
              </a>
              <div aria-live="polite">
                {loginConfigStatus === "loading" && (
                  <p className="landing-fineprint">Загружаем способы входа…</p>
                )}
                {loginConfigStatus === "failed" && (
                  <div className="landing-notice">
                    <span>
                      Не удалось загрузить способы входа на сайт. Можно открыть
                      демо или перейти в Telegram-бота.
                    </span>
                    <button type="button" className="landing-retry" onClick={onRetryLoginConfig}>
                      Повторить загрузку
                    </button>
                  </div>
                )}
              </div>
              {loginConfigStatus === "ready" && (
                <p className="landing-fineprint">
                  {openRegistration
                    ? vkLoginEnabled
                      ? loginEnabled
                        ? "Регистрация без подтверждения: VK ID или Telegram."
                        : "Регистрация без подтверждения через VK ID."
                      : loginEnabled
                        ? "Регистрация без подтверждения через Telegram."
                        : "Регистрация без подтверждения в Telegram-боте."
                    : vkLoginEnabled
                      ? loginEnabled
                        ? "VK ID открывает журнал сразу, Telegram — после заявки в боте."
                        : "VK ID открывает журнал сразу."
                      : loginEnabled
                        ? "Доступ к журналу — после заявки в Telegram-боте."
                        : "Свой журнал — после заявки в Telegram-боте."}
                </p>
              )}
            </div>

            <div className="landing-hero-visual">
              <article className="landing-sheet" aria-label="Пример записи тренировки">
                <div className="landing-sheet-photo">
                  <img
                    src="/landing/climber-above-valley.webp"
                    alt="Скалолаз с верёвкой на скале над горной долиной"
                    width={512}
                    height={911}
                  />
                  <span className="landing-sheet-place">
                    <MapPin size={15} aria-hidden="true" /> Тырныауз · Ренессанс
                  </span>
                  <span className="landing-sheet-saved">
                    <Check size={15} aria-hidden="true" /> Пролаз сохранён
                  </span>
                </div>
                <div className="landing-sheet-body">
                  <p className="landing-sheet-kicker">
                    Тренировка на скалах · 1 ч 35 мин
                  </p>
                  <p className="landing-sheet-title">
                    Ангельская пыль <span className="landing-grade">6А</span>
                  </p>
                  <p className="landing-sheet-meta">Флэш · Нижняя страховка</p>
                  <dl className="landing-sheet-stats">
                    <div>
                      <dt>Трассы</dt>
                      <dd>4</dd>
                    </div>
                    <div>
                      <dt>Попыток</dt>
                      <dd>7</dd>
                    </div>
                    <div>
                      <dt>Чисто</dt>
                      <dd>2</dd>
                    </div>
                  </dl>
                </div>
              </article>
              <figure className="landing-chat">
                <span className="landing-chat-icon">
                  <Send size={16} aria-hidden="true" />
                </span>
                <figcaption>«Ангельская пыль» 6А, флэш с нижней.</figcaption>
              </figure>
            </div>
          </section>

          <section className="landing-section landing-how" id="how">
            <div className="landing-section-head">
              <div>
                <p className="landing-eyebrow">Как это работает</p>
                <h2>Три шага — и тренировка в журнале</h2>
              </div>
              <p className="landing-section-note">
                В веб-интерфейсе или в Telegram-боте — как удобнее в моменте.
              </p>
            </div>
            <ol className="landing-steps">
              <li className="landing-step">
                <span className="landing-step-num">01</span>
                <h3>Начни тренировку</h3>
                <p>
                  Тренировку можно начать в веб-интерфейсе или в Telegram-боте.
                  Выбери место: скалы или скалодром.
                </p>
              </li>
              <li className="landing-step">
                <span className="landing-step-num">02</span>
                <h3>Записывай пролазы</h3>
                <p>
                  Записывай пролазы голосом или текстом в Telegram-боте либо в
                  веб-интерфейсе. Можно оставить комментарий и добавить
                  фотографии.
                </p>
                <blockquote className="landing-sample">
                  Тырныауз, сектор Ренессанс. «Ангельская пыль» 6А, флэш с
                  нижней.
                </blockquote>
              </li>
              <li className="landing-step">
                <span className="landing-step-num">03</span>
                <h3>Подводи итоги</h3>
                <p>
                  Смотри статистику, следи за прогрессом и готовь посты для
                  Telegram и Instagram.
                </p>
              </li>
            </ol>
          </section>

          <section className="landing-section landing-features" id="features">
            <div className="landing-section-head">
              <div>
                <p className="landing-eyebrow">Возможности</p>
                <h2>Больше, чем список пролазов</h2>
              </div>
              <p className="landing-section-note">
                Всё, что остаётся после тренировки, — в одном месте.
              </p>
            </div>
            <div className="landing-feature-grid">
              <article className="landing-feature">
                <div className="landing-feature-art" aria-hidden="true">
                  <div className="landing-mini-list">
                    <div className="landing-mini-row">
                      <strong>Ангельская пыль</strong>
                      <span className="landing-mini-grade">6А</span>
                      <span className="landing-mini-state">флэш</span>
                    </div>
                    <div className="landing-mini-row">
                      <strong>Север</strong>
                      <span className="landing-mini-grade">6Б</span>
                      <span className="landing-mini-state">редпоинт</span>
                    </div>
                    <div className="landing-mini-row">
                      <strong>Проект в зале</strong>
                      <span className="landing-mini-grade">6С</span>
                      <span className="landing-mini-state">попытка</span>
                    </div>
                    <span className="landing-mini-more">+ ещё 4 пролаза</span>
                  </div>
                </div>
                <div className="landing-feature-body">
                  <h3>Помни свои попытки</h3>
                  <p>
                    На скалах — название трассы, в зале — цвет и категорию.
                    Сохрани результат и вернись к своему проекту.
                  </p>
                </div>
              </article>

              <article className="landing-feature">
                <div className="landing-feature-art" aria-hidden="true">
                  <div className="landing-chart">
                    <div className="landing-chart-bar">
                      <i style={{ height: "42%" }} />
                      <span>6А</span>
                    </div>
                    <div className="landing-chart-bar">
                      <i style={{ height: "68%" }} />
                      <span>6Б</span>
                    </div>
                    <div className="landing-chart-bar">
                      <i style={{ height: "54%" }} />
                      <span>6С</span>
                    </div>
                    <div className="landing-chart-bar landing-chart-bar-lime">
                      <i style={{ height: "92%" }} />
                      <span>7А</span>
                    </div>
                  </div>
                  <span className="landing-chart-note">Пройдено чисто, за месяц</span>
                </div>
                <div className="landing-feature-body">
                  <h3>Видь свой прогресс</h3>
                  <p>
                    Сколько лазал, какие категории пробовал и что прошёл чисто
                    — за месяц или за всё время.
                  </p>
                </div>
              </article>

              <article className="landing-feature">
                <div className="landing-feature-art" aria-hidden="true">
                  <div className="landing-post">
                    <img src="/landing/rock-face.webp" alt="" width={512} height={911} />
                    <div className="landing-post-text">
                      <span className="landing-post-line landing-post-line-1" />
                      <span className="landing-post-line landing-post-line-2" />
                      <span className="landing-post-line landing-post-line-3" />
                      <div className="landing-post-chips">
                        <span className="landing-post-cta">
                          <Send size={12} /> Telegram
                        </span>
                        <span className="landing-post-cta landing-post-cta-outline">
                          Instagram
                        </span>
                      </div>
                    </div>
                  </div>
                </div>
                <div className="landing-feature-body">
                  <h3>Поделись впечатлениями</h3>
                  <p>
                    Добавь фото и комментарий, а затем сделай пост для Telegram
                    или подготовь его для Instagram.
                  </p>
                </div>
              </article>
            </div>
          </section>

          <section className="landing-section landing-catalog" id="catalog">
            <div className="landing-catalog-panel">
              <img
                className="landing-catalog-photo"
                src="/landing/granite-slab.webp"
                alt=""
                aria-hidden="true"
                loading="lazy"
                decoding="async"
              />
              <div className="landing-catalog-copy">
                <p className="landing-eyebrow landing-eyebrow-lime">Каталог</p>
                <h2>Трассы Гейкбаири и Тырныауза уже на сайте</h2>
                <p>
                  Найди свою по названию. Не нашлась — добавь сам: она попадёт
                  в журнал и статистику.
                </p>
                <p className="landing-catalog-note">Примеры из каталога</p>
              </div>
              <ul className="landing-route-list">
                <li className="landing-route">
                  <span className="landing-route-area">Тырныауз</span>
                  <span className="landing-route-name">Ангельская пыль</span>
                  <span className="landing-route-grade">6А</span>
                </li>
                <li className="landing-route">
                  <span className="landing-route-area">Тырныауз</span>
                  <span className="landing-route-name">Север</span>
                  <span className="landing-route-grade">6Б</span>
                </li>
                <li className="landing-route">
                  <span className="landing-route-area">Гейкбаири</span>
                  <span className="landing-route-name">Engesh</span>
                  <span className="landing-route-grade">6А</span>
                </li>
              </ul>
            </div>
          </section>

          <section className="landing-section landing-photos" id="photos">
            <div className="landing-section-head">
              <div>
                <p className="landing-eyebrow">Впечатления</p>
                <h2>Сохрани не только цифры</h2>
              </div>
              <p className="landing-section-note">
                Любимые места, попытки и хорошие дни с друзьями — в фотографиях
                к тренировкам.
              </p>
            </div>
            <div className="landing-photo-grid">
              {tripPhotos.map(([name, alt, width, height]) => (
                <div className="landing-photo" key={name}>
                  <img
                    src={`/landing/${name}.webp`}
                    alt={alt}
                    width={width}
                    height={height}
                    loading="lazy"
                    decoding="async"
                  />
                </div>
              ))}
            </div>
          </section>

          <section className="landing-final" aria-labelledby="landing-final-heading">
            <p className="landing-eyebrow landing-eyebrow-lime">Пора на скалы</p>
            <h2 id="landing-final-heading">
              Следующая тренировка — уже в журнале
            </h2>
            <p className="landing-final-lead">
              {vkLoginEnabled
                ? "Войди через VK ID — журнал откроется сразу."
                : openRegistration
                  ? "Войди через Telegram или начни вести журнал в боте."
                  : loginEnabled
                  ? "Запроси доступ в Telegram-боте."
                  : "Посмотри, как устроен журнал, на демо-записях."}
            </p>
            <div className="landing-final-actions">
              {vkLoginEnabled && (
                <a className="landing-btn landing-btn-lg landing-btn-primary" href={vkAuth}>
                  Войти через VK ID
                </a>
              )}
              {loginEnabled && (
                <a
                  className={`landing-btn landing-btn-lg ${vkLoginEnabled ? "landing-btn-outline" : "landing-btn-primary"}`}
                  href={telegramAuth}
                >
                  Войти через Telegram
                </a>
              )}
              <a
                className={`landing-btn landing-btn-lg ${vkLoginEnabled || loginEnabled ? "landing-btn-outline" : "landing-btn-primary"}`}
                href={botUrl}
              >
                Перейти в Telegram-бот{" "}
                <ArrowUpRight size={18} aria-hidden="true" />
              </a>
            </div>
            <a className="landing-demo-link landing-demo-link-final" href={demoUrl}>
              Попробовать демо без регистрации{" "}
              <ArrowRight size={15} aria-hidden="true" />
            </a>
          </section>
        </div>
      </main>

      <footer className="landing-footer">
        <div className="landing-wrap landing-footer-inner">
          <span className="landing-footer-brand">
            <Mountain size={16} aria-hidden="true" /> Climbing Journal
          </span>
          <span className="landing-footer-note">
            Журнал тренировок на скалах и в зале
          </span>
          <div className="landing-footer-links">
            <a href={demoUrl}>Демо</a>
            <a href={botUrl}>Telegram-бот</a>
            <a href="#top">Наверх ↑</a>
          </div>
        </div>
      </footer>
      <FeedbackButton page="landing" />
    </div>
  );
}
