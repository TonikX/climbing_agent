import { useEffect, useState } from "react";
import { request } from "./api";

export function VkAccountLink({ csrf, notice }: { csrf: string; notice?: string }) {
  const [linked, setLinked] = useState<boolean>();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [retry, setRetry] = useState(0);

  useEffect(() => {
    const controller = new AbortController();
    request<{ linked: boolean }>("/auth/vk/link", controller.signal)
      .then(({ linked }) => setLinked(linked))
      .catch(() => {
        if (!controller.signal.aborted) setError("Не удалось проверить привязку VK ID.");
      });
    return () => controller.abort();
  }, [retry]);

  async function link() {
    setBusy(true);
    setError("");
    try {
      const { url } = await request<{ url: string }>("/auth/vk/link", undefined, { method: "POST", csrf });
      window.location.assign(url);
    } catch {
      setError("Не удалось начать привязку VK ID. Попробуйте ещё раз.");
      setBusy(false);
    }
  }

  return (
    <section className="my-3 border-top pt-3" aria-label="VK ID">
      {notice && <p role="status">{notice}</p>}
      {linked === true && <p className="mb-2">VK ID привязан. Через него можно войти в этот журнал.</p>}
      {linked === false && (
        <button type="button" className="btn btn-outline-primary" onClick={link} disabled={!csrf || busy}>
          {busy ? "Переходим в VK ID…" : "Привязать VK ID"}
        </button>
      )}
      {linked === undefined && !error && <p role="status">Проверяем привязку VK ID…</p>}
      {error && <p role="alert" className="mt-2">{error}{linked === undefined && (
        <button type="button" className="btn btn-link" onClick={() => { setError(""); setRetry(retry + 1); }}>Повторить</button>
      )}</p>}
    </section>
  );
}
