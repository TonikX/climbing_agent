const WIDTH = 1080;
const HEIGHT = 1920;
const TEXT_WIDTH = 888;
export const STORY_TEXT_LIMIT = 200;

export function storyExcerpt(text: string): string {
  const chars = Array.from(text.trim().replace(/\s+/g, " "));
  return chars.length <= STORY_TEXT_LIMIT
    ? chars.join("")
    : chars
        .slice(0, STORY_TEXT_LIMIT - 1)
        .join("")
        .trimEnd() + "…";
}

function wrap(ctx: CanvasRenderingContext2D, text: string): string[] {
  const lines: string[] = [];
  let line = "";
  for (const word of text.split(/\s+/).filter(Boolean)) {
    const combined = line ? `${line} ${word}` : word;
    if (ctx.measureText(combined).width <= TEXT_WIDTH) {
      line = combined;
      continue;
    }
    if (line) lines.push(line);
    line = "";
    for (const char of word) {
      if (ctx.measureText(line + char).width > TEXT_WIDTH) {
        lines.push(line);
        line = "";
      }
      line += char;
    }
  }
  if (line) lines.push(line);
  return lines;
}

export async function renderStory(
  text: string,
  photoUrl: string | undefined,
  signal: AbortSignal,
) {
  const canvas = document.createElement("canvas");
  canvas.width = WIDTH;
  canvas.height = HEIGHT;
  const ctx = canvas.getContext("2d");
  if (!ctx) throw new Error("Canvas unavailable");
  const base = ctx.createLinearGradient(0, 0, WIDTH, HEIGHT);
  base.addColorStop(0, "#405642");
  base.addColorStop(1, "#101c18");
  ctx.fillStyle = base;
  ctx.fillRect(0, 0, WIDTH, HEIGHT);

  if (photoUrl) {
    const response = await fetch(photoUrl, {
      signal,
      credentials: "same-origin",
    });
    if (!response.ok) throw new Error("Photo unavailable");
    const photo = await createImageBitmap(await response.blob());
    try {
      const scale = Math.max(WIDTH / photo.width, HEIGHT / photo.height);
      const width = photo.width * scale;
      const height = photo.height * scale;
      ctx.drawImage(
        photo,
        (WIDTH - width) / 2,
        (HEIGHT - height) / 2,
        width,
        height,
      );
    } finally {
      photo.close();
    }
  }
  signal.throwIfAborted();

  ctx.font = "600 62px Arial, sans-serif";
  const lines = wrap(ctx, text);
  const lineHeight = 78;
  const lastBaseline = 1610;
  const firstBaseline = lastBaseline - (lines.length - 1) * lineHeight;
  const shade = ctx.createLinearGradient(0, firstBaseline - 260, 0, HEIGHT);
  shade.addColorStop(0, "rgba(10, 20, 15, 0)");
  shade.addColorStop(0.32, "rgba(10, 20, 15, 0.88)");
  shade.addColorStop(1, "rgba(10, 20, 15, 0.97)");
  ctx.fillStyle = shade;
  ctx.fillRect(0, 0, WIDTH, HEIGHT);
  ctx.fillStyle = "#fff";
  lines.forEach((line, index) =>
    ctx.fillText(line, 96, firstBaseline + index * lineHeight),
  );
  ctx.font = "600 34px Arial, sans-serif";
  ctx.fillStyle = "#bde1b8";
  ctx.fillText("Climbing Journal", 96, 1700);

  const blob = await new Promise<Blob>((resolve, reject) => {
    canvas.toBlob(
      (value) =>
        value ? resolve(value) : reject(new Error("JPEG export failed")),
      "image/jpeg",
      0.88,
    );
  });
  signal.throwIfAborted();
  const file = new File([blob], "climbing-story.jpg", { type: "image/jpeg" });
  const preview = await new Promise<string>((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve(String(reader.result));
    reader.onerror = () => reject(reader.error);
    reader.readAsDataURL(file);
  });
  return { file, preview };
}
