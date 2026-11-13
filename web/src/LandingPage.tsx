import { ArrowDown, ArrowUpRight, Check, Image, MapPin, Monitor, Mountain, Send, TrendingUp } from "lucide-react";
import { ThemeToggle } from "./ThemeToggle";
import "./landing.css";

const botUrl = "https://t.me/anton_climbing_bot";

const tripPhotos = [
  ["climber-above-valley", "Скалолаз с верёвкой на скале над горной долиной", 512, 911],
  ["mountain-valley", "Горная долина с извилистой рекой", 512, 911],
  ["climber-on-wall", "Скалолаз на стене над долиной", 512, 911],
] as const;

export function LandingPage({
  loginEnabled,
  vkLoginEnabled,
  notice,
  onRetry,
}: {
  loginEnabled: boolean;
  vkLoginEnabled: boolean;
  notice?: string;
  onRetry?: () => void;
}) {
  return (
    <div className="landing">
      <header className="landing-header landing-wrap">
        <a className="landing-brand" href="/" aria-label="Climbing Journal, главная">
          <Mountain size={24} aria-hidden="true" /> Climbing Journal
        </a>
        <div className="landing-actions">
          <ThemeToggle />
          {loginEnabled && <a href="/api/v1/auth/telegram/start">{vkLoginEnabled ? "Войти через Telegram" : "Войти"}</a>}
          {vkLoginEnabled && <a href="/api/v1/auth/vk/start">Войти через VK ID</a>}
        </div>
      </header>
      <main className="landing-wrap">
        {notice && (
          <div className="landing-notice" role="status">
            <span>{notice}</span>
            {onRetry && <button type="button" className="btn btn-link" onClick={onRetry}>Повторить</button>}
          </div>
        )}
        <section className="landing-hero">
          <div>
            <p className="landing-kicker">На скалах и на скалодроме</p>
            <h1>Лазай. Записывай.<br />Замечай прогресс.</h1>
            <p className="landing-lead">
              Записывай тренировки и пролазы через Telegram-бота или прямо на сайте.
              Все записи сохраняются в одном журнале.
            </p>
            <div className="landing-entry-points">
              <section>
                <h2><Send size={19} aria-hidden="true" /> Telegram-бот</h2>
                <p>Записывай пролазы текстом или голосом, пока отдыхаешь между попытками.</p>
                <a className="landing-cta" href={botUrl}>
                  Открыть бота <ArrowUpRight size={17} aria-hidden="true" />
                </a>
              </section>
              <section>
                <h2><Monitor size={19} aria-hidden="true" /> Личный журнал на сайте</h2>
                <p>Начинай тренировки и добавляй пролазы прямо на сайте. Здесь же смотри статистику и фотографии.</p>
                <a className="landing-demo" href="/?demo=1">Попробовать без входа</a>
              </section>
            </div>
            <p className="landing-caption">{vkLoginEnabled ? "Вход через VK ID сразу открывает личный журнал. Для доступа через Telegram-бота нужно подать заявку." : "Для своего журнала запроси доступ в боте. Мы подтвердим заявку вручную."}</p>
          </div>
          <section className="landing-preview" aria-labelledby="landing-preview-title">
            <h2 id="landing-preview-title">Вот так проходит тренировка</h2>
            <div className="landing-preview-stage">
              <strong>1. Нажми «Начать тренировку»</strong>
              <small>Выбери, где лазишь — на скалах или на скалодроме.</small>
            </div>
            <div className="landing-preview-label"><Send size={16} aria-hidden="true" /> 2. Расскажи, что пролез</div>
            <p className="landing-bubble">Тырныауз, сектор Ренессанс. «Ангельская пыль» 6А, флэш с нижней.</p>
            <ArrowDown className="landing-flow-arrow" size={20} aria-hidden="true" />
            <div className="landing-saved">
              <p><Check size={17} aria-hidden="true" /> Пролаз сохранён</p>
              <strong>Ангельская пыль <span>6А</span></strong>
              <small>Флэш · Нижняя страховка</small>
            </div>
            <p className="landing-preview-repeat">
              <span aria-hidden="true">⋯</span> Запиши столько пролазов, сколько нужно
            </p>
            <div className="landing-preview-stage">
              <strong>3. Заверши и посмотри итоги</strong>
            </div>
            <div className="landing-training-summary">
              <h3>Твоя тренировка</h3>
              <p className="landing-caption">Тырныауз · сектор Ренессанс · 1 ч 35 мин</p>
              <p><strong>4 трассы · 7 попыток</strong></p>
              <p>3 трассы до конца, из них 2 чисто (флэш и редпоинт).</p>
            </div>
            <p className="landing-caption">Пример одной тренировки</p>
          </section>
        </section>

        <section className="landing-catalog" aria-labelledby="landing-catalog-heading">
          <MapPin size={25} aria-hidden="true" />
          <div>
            <h2 id="landing-catalog-heading">Трассы России и Турции уже в каталоге</h2>
            <p>Найди свою по названию. Не нашлась? Добавь её сам.</p>
          </div>
        </section>

        <section className="landing-examples" aria-labelledby="landing-examples-heading">
          <div>
            <h2 id="landing-examples-heading">Больше, чем список пролазов</h2>
          </div>
          <div className="landing-example-grid">
            <article>
              <Mountain size={24} aria-hidden="true" />
              <h3>Помни свои попытки</h3>
              <p>На скалах — название трассы. В зале можно указать цвет и категорию. Сохрани результат и вернись к своему проекту.</p>
            </article>
            <article>
              <TrendingUp size={24} aria-hidden="true" />
              <h3>Видь свой прогресс</h3>
              <p>Сколько лазал, какие категории пробовал, что прошёл чисто. Смотри результаты за месяц или за всё время.</p>
            </article>
            <article>
              <Image size={24} aria-hidden="true" />
              <h3>Поделись впечатлениями</h3>
              <p>Добавь фото и комментарий. Получи черновик поста за тренировку или весь выезд, поправь под себя и отправь себе в Telegram.</p>
            </article>
          </div>
        </section>

        <section className="landing-photo-section" aria-labelledby="landing-photo-heading">
          <h2 id="landing-photo-heading">Сохрани не только цифры</h2>
          <p>Любимые места, попытки и хорошие дни с друзьями — в фотографиях к тренировкам.</p>
          <div className="landing-photo-grid">
            {tripPhotos.map(([name, alt, width, height]) => (
              <img
                key={name}
                src={`/landing/${name}.webp`}
                alt={alt}
                width={width}
                height={height}
                loading="lazy"
                decoding="async"
              />
            ))}
          </div>
        </section>
        <section className="landing-start" aria-labelledby="landing-start-heading">
          <h2 id="landing-start-heading">Следующая тренировка — уже в журнале</h2>
          <p>{vkLoginEnabled ? "Войди через VK ID, чтобы сразу открыть личный журнал." : "Посмотри, как всё устроено, на примере готовых записей."}</p>
          <div className="landing-actions">
            {vkLoginEnabled && <a className="landing-cta" href="/api/v1/auth/vk/start">Войти через VK ID</a>}
            <a className="landing-cta" href="/?demo=1">Попробовать демо <ArrowUpRight size={17} aria-hidden="true" /></a>
            <a className="landing-demo" href={botUrl}>Открыть Telegram-бота</a>
          </div>
        </section>
      </main>
      <footer className="landing-wrap landing-footer">
        <span>Climbing Journal</span>
        <a href="/?demo=1">Открыть демо <ArrowUpRight size={15} aria-hidden="true" /></a>
      </footer>
    </div>
  );
}
