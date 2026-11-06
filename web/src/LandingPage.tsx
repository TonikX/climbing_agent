import { ArrowDown, ArrowUpRight, Check, Image, MapPin, Mountain, Send } from "lucide-react";
import { ThemeToggle } from "./ThemeToggle";
import "./landing.css";

const botUrl = "https://t.me/anton_climbing_bot";

const tripPhotos = [
  ["climbing-wall", "Скалолаз на широкой скальной стене", 1280, 720],
  ["mountain-valley", "Горная долина с извилистой рекой", 512, 911],
  ["on-rope", "Скалолаз в каске на верёвке у скалы", 512, 911],
  ["rock-face", "Вид снизу на скальную стену", 512, 911],
  ["climber-on-wall", "Скалолаз на стене над долиной", 512, 911],
  ["foothold", "Скальник на зацепе рядом с верёвкой и оттяжкой", 512, 911],
] as const;

export function LandingPage({
  loginEnabled,
  notice,
  onRetry,
}: {
  loginEnabled: boolean;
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
          {loginEnabled && <a href="/api/v1/auth/telegram/start">Войти</a>}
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
            <p className="landing-kicker">Личный журнал скалолаза</p>
            <h1>Запоминай пролазы. Следи за прогрессом.</h1>
            <p className="landing-lead">
              Веди журнал тренировок на скалах и в зале. Записывай пролазы
              голосом или текстом в Telegram, сравнивай результаты на сайте
              и собирай посты с фотографиями после тренировки или выезда.
            </p>
            <div className="landing-actions">
              <a className="landing-cta" href={botUrl}>
                Запросить доступ в Telegram <ArrowUpRight size={17} aria-hidden="true" />
              </a>
              <a className="landing-demo" href="/?demo=1">Посмотреть демо</a>
            </div>
            <p className="landing-caption">Доступ подтверждается вручную. Демо открывается без входа.</p>
          </div>
          <img
            className="landing-hero-photo"
            src="/landing/climber-above-valley.webp"
            alt="Скалолаз с верёвкой на скале над горной долиной"
            width={512}
            height={911}
            fetchPriority="high"
          />
        </section>

        <div className="landing-training-grid">
          <section className="landing-preview" aria-labelledby="landing-preview-title">
            <h2 id="landing-preview-title">Тренировка от старта до итогов</h2>
            <div className="landing-preview-stage">
              <strong>Начать тренировку</strong>
              <small>Выбери, где лазишь — на скалах или на скалодроме.</small>
            </div>
            <div className="landing-preview-label"><Send size={16} aria-hidden="true" /> Записать пролаз</div>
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
              <strong>Завершить тренировку</strong>
              <small>Открой «Статистика» → «Последняя тренировка».</small>
            </div>
            <div className="landing-training-summary">
              <h3>Последняя тренировка</h3>
              <p className="landing-caption">Тырныауз · сектор Ренессанс · 1 ч 35 мин</p>
              <p><strong>4 трассы · 7 попыток</strong></p>
              <p>3 трассы до конца, из них 2 чисто (флэш и редпоинт).</p>
            </div>
          </section>

          <section className="landing-workflow" aria-labelledby="landing-workflow-heading">
            <p className="landing-kicker">Как пользоваться</p>
            <h2 id="landing-workflow-heading">От первой попытки до итогов выезда</h2>
            <ol>
              <li>
                <h3>Начни тренировку</h3>
                <p>В меню бота нажми «Начать тренировку» и выбери, где лазишь — на скалах или на скалодроме. На сайте тренировку можно начать из личного обзора.</p>
              </li>
              <li>
                <h3>Записывай пролазы по ходу тренировки</h3>
                <p>Нажми «Записать пролаз» и отправь текст или голосовое. Укажи трассу и страховку. Бот предложит похожие маршруты из каталога и уточнит недостающие данные. Стиль, число попыток и результат можно добавить сразу.</p>
              </li>
              <li>
                <h3>Заверши тренировку и посмотри итоги</h3>
                <p>Нажми «Завершить тренировку». В боте открой «Статистика» → «Последняя тренировка», чтобы увидеть итоги. В журнале на сайте можно посмотреть все попытки, добавить комментарий и фотографии.</p>
              </li>
              <li>
                <h3>Отслеживай прогресс</h3>
                <p>Открой «Обзор» на сайте. Сравнивай периоды, смотри, сколько тренировок и пролазов записал, и разбирай результаты по категориям, стилям и страховке.</p>
              </li>
              <li>
                <h3>Подготовь пост</h3>
                <p>Открой завершённую тренировку или отметь несколько в журнале и нажми «Создать пост в социальных сетях». Сгенерируй черновик, отредактируй текст, расставь фотографии и отправь пост себе в Telegram.</p>
              </li>
            </ol>
          </section>
        </div>

        <section className="landing-catalog" aria-labelledby="landing-catalog-heading">
          <MapPin size={25} aria-hidden="true" />
          <div>
            <h2 id="landing-catalog-heading">Каталог трасс России и Турции</h2>
            <p>В каталоге уже собрано много скальных маршрутов в обеих странах. При записи пролаза можно найти район, сектор и трассу по названию. Если нужной трассы ещё нет, её можно добавить вручную.</p>
          </div>
        </section>

        <section className="landing-examples" aria-labelledby="landing-examples-heading">
          <div>
            <p className="landing-kicker">После тренировки</p>
            <h2 id="landing-examples-heading">От трассы в зале до целого выезда</h2>
          </div>
          <div className="landing-example-grid">
            <article>
              <Mountain size={24} aria-hidden="true" />
              <h3>Даже если у трассы нет названия</h3>
              <p>На скалодроме можно записать боулдер по цвету и категории и сохранить число попыток.</p>
              <p className="landing-example-note">«Синяя 6B, боулдеринг, три попытки»</p>
            </article>
            <article>
              <Image size={24} aria-hidden="true" />
              <h3>Один пост за весь выезд</h3>
              <p>Выбери несколько тренировок, собери фотографии и отредактируй общий черновик. Готовый пост можно отправить себе в Telegram.</p>
              <p className="landing-example-note">«Три дня в Тырныаузе. Начал с флэша на 6А, а к концу выезда вернулся к своему проекту».</p>
            </article>
          </div>
        </section>

        <section className="landing-photo-section" aria-labelledby="landing-photo-heading">
          <p className="landing-kicker">Фотодневник</p>
          <h2 id="landing-photo-heading">Кадры со скал</h2>
          <p>Добавляй фотографии к тренировкам и выбирай любимые кадры для поста о выезде.</p>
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
      </main>
      <footer className="landing-wrap landing-footer">
        <span>Climbing Journal</span>
        <a href="/?demo=1">Открыть демо <ArrowUpRight size={15} aria-hidden="true" /></a>
      </footer>
    </div>
  );
}
