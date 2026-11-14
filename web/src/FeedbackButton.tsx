import { useEffect, useRef, useState, type FormEvent } from "react";
import { MessageSquare, Send, X } from "lucide-react";
import { ApiError, sendFeedback, type FeedbackKind } from "./api";
import "./feedback.css";

const kinds: { value: FeedbackKind; label: string }[] = [
  { value: "idea", label: "Идея" },
  { value: "bug", label: "Проблема" },
  { value: "other", label: "Другое" },
];

export function FeedbackButton({
  csrf,
  page,
}: {
  csrf?: string;
  page?: string;
}) {
  const [open, setOpen] = useState(false);
  const [kind, setKind] = useState<FeedbackKind>("idea");
  const [message, setMessage] = useState("");
  const [contact, setContact] = useState("");
  const [busy, setBusy] = useState(false);
  const [sent, setSent] = useState(false);
  const [error, setError] = useState("");
  const textarea = useRef<HTMLTextAreaElement>(null);

  useEffect(() => {
    if (!open) return;
    const timer = window.setTimeout(() => textarea.current?.focus(), 30);
    const onKey = (event: KeyboardEvent) => {
      if (event.key === "Escape") setOpen(false);
    };
    window.addEventListener("keydown", onKey);
    document.body.style.overflow = "hidden";
    return () => {
      window.clearTimeout(timer);
      window.removeEventListener("keydown", onKey);
      document.body.style.overflow = "";
    };
  }, [open]);

  function close() {
    setOpen(false);
    setError("");
    setBusy(false);
  }

  function start() {
    setOpen(true);
    setSent(false);
    setError("");
  }

  async function submit(event: FormEvent) {
    event.preventDefault();
    const text = message.trim();
    if (text.length < 5) {
      setError("Напишите хотя бы несколько слов.");
      return;
    }
    setBusy(true);
    setError("");
    try {
      await sendFeedback(
        {
          kind,
          message: text,
          contact: contact.trim() || undefined,
          page: (page ?? location.pathname + location.search).slice(0, 200),
        },
        csrf,
      );
      setSent(true);
      setMessage("");
      setContact("");
    } catch (cause) {
      if (cause instanceof ApiError && cause.status === 429) {
        setError("Слишком много сообщений за час. Попробуйте позже.");
      } else {
        setError("Не удалось отправить. Попробуйте ещё раз.");
      }
    } finally {
      setBusy(false);
    }
  }

  return (
    <>
      <button
        type="button"
        className="feedback-fab"
        aria-haspopup="dialog"
        onClick={start}
      >
        <MessageSquare size={18} aria-hidden="true" />
        <span>Обратная связь</span>
      </button>
      {open && (
        <div
          className="feedback-backdrop"
          onMouseDown={(event) => {
            if (event.target === event.currentTarget) close();
          }}
        >
          <section
            className="feedback-dialog"
            role="dialog"
            aria-modal="true"
            aria-labelledby="feedback-title"
          >
            <button
              type="button"
              className="feedback-close"
              aria-label="Закрыть"
              onClick={close}
            >
              <X size={18} />
            </button>
            {sent ? (
              <div className="feedback-success" role="status">
                <span className="feedback-success-icon">
                  <Send size={22} aria-hidden="true" />
                </span>
                <h2 id="feedback-title">Спасибо!</h2>
                <p>Сообщение увидят администраторы журнала.</p>
                <button type="button" className="feedback-submit" onClick={close}>
                  Закрыть
                </button>
              </div>
            ) : (
              <form onSubmit={submit}>
                <h2 id="feedback-title">Обратная связь</h2>
                <p className="feedback-lead">
                  Что улучшить, что сломалось или чего не хватает? Сообщение
                  увидят только администраторы.
                </p>
                <label className="feedback-field">
                  <span>Тема</span>
                  <select
                    className="form-select"
                    value={kind}
                    onChange={(event) => setKind(event.target.value as FeedbackKind)}
                  >
                    {kinds.map((item) => (
                      <option key={item.value} value={item.value}>
                        {item.label}
                      </option>
                    ))}
                  </select>
                </label>
                <label className="feedback-field">
                  <span>Сообщение</span>
                  <textarea
                    ref={textarea}
                    className="form-control"
                    rows={5}
                    minLength={5}
                    maxLength={4000}
                    required
                    value={message}
                    onChange={(event) => setMessage(event.target.value)}
                    placeholder="Например: на телефоне неудобно выбирать категорию трассы"
                  />
                </label>
                <label className="feedback-field">
                  <span>
                    Контакт <small>необязательно</small>
                  </span>
                  <input
                    className="form-control"
                    maxLength={200}
                    value={contact}
                    onChange={(event) => setContact(event.target.value)}
                    placeholder="Telegram, VK или email"
                  />
                </label>
                {error && (
                  <p className="feedback-error" role="alert">
                    {error}
                  </p>
                )}
                <div className="feedback-actions">
                  <button
                    type="button"
                    className="btn btn-outline-secondary"
                    onClick={close}
                  >
                    Отмена
                  </button>
                  <button
                    type="submit"
                    className="feedback-submit"
                    disabled={busy}
                  >
                    {busy ? "Отправляем…" : "Отправить"}
                  </button>
                </div>
              </form>
            )}
          </section>
        </div>
      )}
    </>
  );
}
