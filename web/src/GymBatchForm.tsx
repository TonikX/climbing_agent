import { useRef, useState, type FormEvent } from "react";
import type { Training } from "./api";

function blank(belay: string) {
  return {grade: "", belay, top: "", style: "unknown", falls: "", hangs: "", notes: ""};
}
type Row = ReturnType<typeof blank>;
const clean = (style: string) => ["onsight", "flash", "redpoint"].includes(style);

export function GymBatchForm({training, csrf, busy, setBusy, onSaved}: {
  training: Training; csrf: string; busy: boolean; setBusy: (busy: boolean) => void; onSaved: () => void;
}) {
  const boulder = training.discipline === "bouldering";
  const mixed = !training.discipline || training.discipline === "mixed";
  const [rows, setRows] = useState(() => [blank(boulder ? "bouldering" : ""), blank(boulder ? "bouldering" : "")]);
  const [error, setError] = useState("");
  const key = useRef("");
  const pending = useRef(false);
  function change(next: Row[]) {
    key.current = "";
    setError("");
    setRows(next);
  }
  function update(i: number, patch: Partial<Row>) {
    const row = {...rows[i], ...patch};
    if (patch.belay === "bouldering") {
      row.falls = row.hangs = "";
      if (["with_falls", "with_hangs"].includes(row.style)) row.style = "unknown";
    }
    if (patch.top === "no") row.style = "not_reached";
    if (patch.top === "yes" && row.style === "not_reached") row.style = "unknown";
    if (patch.style === "not_reached") row.top = "no";
    else if (patch.style && row.top === "no") row.top = "";
    if (clean(row.style)) row.top = "yes";
    change(rows.map((old, index) => index === i ? row : old));
  }
  async function submit(event: FormEvent) {
    event.preventDefault();
    if (pending.current) return;
    const invalid = rows.findIndex(r => !r.grade.trim() || !r.belay || !r.top ||
      (clean(r.style) && (Number(r.falls) || Number(r.hangs))) ||
      (r.style === "with_falls" && r.falls === "0") || (r.style === "with_hangs" && r.hangs === "0"));
    if (invalid >= 0) {
      setError(`Строка ${invalid + 1}. Проверьте категорию, результат и соответствие стиля числу срывов и зависаний.`);
      return;
    }
    pending.current = true;
    setBusy(true);
    setError("");
    try {
      key.current ||= crypto.randomUUID();
      const response = await fetch(`/api/v1/trainings/${encodeURIComponent(training.id)}/gym-batch`, {
        method: "POST", credentials: "include",
        headers: {"Content-Type": "application/json", "X-CSRF-Token": csrf, "Idempotency-Key": key.current},
        body: JSON.stringify({rows: rows.map(r => ({
          grade: r.grade.trim(), belay: r.belay, reached_top: r.top === "yes", style: r.style,
          notes: r.notes.trim() || null,
          falls: r.falls === "" ? null : Number(r.falls), hangs: r.hangs === "" ? null : Number(r.hangs),
        }))}),
      });
      if (!response.ok) {
        const data = await response.json().catch(() => null);
        setError(response.status === 409 ? "Тренировка изменилась. Откройте её заново." :
          typeof data?.detail === "string" ? data.detail : "Не удалось сохранить список. Проверьте записи.");
        return;
      }
      onSaved();
    } catch {
      setError("Нет ответа сервера. Повторите сохранение без изменения строк, чтобы избежать дублей.");
    } finally {
      pending.current = false;
      setBusy(false);
    }
  }
  return <form onSubmit={submit}>
    <p className="capture-intro">Каждая строка — новая трасса. {mixed ? "Выберите дисциплину для каждого пролаза." :
      boulder ? "Укажите категорию и результат." : "Укажите категорию, страховку и результат."}</p>
    <fieldset disabled={busy}>
      {rows.map((row, i) => <section key={i} className="border rounded-3 p-3 mb-3">
        <div className="d-flex align-items-center justify-content-between mb-2">
          <strong>Пролаз №{i + 1}</strong>
          <button type="button" className="btn btn-sm btn-outline-danger" disabled={rows.length === 1}
            onClick={() => change(rows.filter((_, n) => n !== i))}>Убрать</button>
        </div>
        <div className="capture-grid">
          <label>Категория *<input required maxLength={30} placeholder="6A+" value={row.grade} onChange={e => update(i, {grade: e.target.value})} /></label>
          {mixed && <label>Дисциплина<select value={row.belay === "bouldering" ? "bouldering" : "rope"}
            onChange={e => update(i, {belay: e.target.value === "bouldering" ? "bouldering" : ""})}>
            <option value="rope">Трудность</option><option value="bouldering">Боулдеринг</option>
          </select></label>}
          {row.belay !== "bouldering" && <label>Страховка *<select required value={row.belay} onChange={e => update(i, {belay: e.target.value})}>
            <option value="">Выберите</option>
            <option value="lead">Нижняя</option><option value="top_rope">Верхняя</option><option value="auto_belay">Автостраховка</option>
          </select></label>}
          <label>Долез до конца *<select required value={row.top} onChange={e => update(i, {top: e.target.value})}>
            <option value="">Выберите</option><option value="yes">Да</option><option value="no">Нет</option>
          </select></label>
          <label>Стиль<select value={row.style} onChange={e => update(i, {style: e.target.value})}>
            <option value="unknown">Неизвестно</option><option value="onsight">Onsight</option><option value="flash">Flash</option>
            <option value="redpoint">Red Point</option>
            {row.belay !== "bouldering" && <><option value="with_falls">Со срывом</option>
              <option value="with_hangs">С зависанием</option></>}
            <option value="not_reached">Не долез</option>
          </select></label>
          {row.belay !== "bouldering" && (["falls", "hangs"] as const).map(field => <label key={field}>{field === "falls" ? "Срывы" : "Зависания"}
            <input type="number" inputMode="numeric" min={0} max={999} placeholder={clean(row.style) ? "0" : "—"}
              value={row[field]} onChange={e => update(i, {[field]: e.target.value})} /></label>)}
        </div>
        <label className="mt-2">Комментарий к пролазу (необязательно)
          <textarea rows={2} maxLength={1000} value={row.notes}
            placeholder="Например, красная трасса справа от арки"
            onChange={e => update(i, {notes: e.target.value})} />
        </label>
      </section>)}
      <button type="button" className="btn btn-outline-success" disabled={rows.length >= 30}
        onClick={() => change([...rows, blank(rows[rows.length - 1].belay)])}>+ Ещё пролаз</button>
      {error && <p className="alert alert-danger mt-3" role="alert">{error}</p>}
      <button className="capture-submit mt-3" type="submit">{busy ? "Сохраняем…" : `Сохранить все (${rows.length})`}</button>
    </fieldset>
  </form>;
}
