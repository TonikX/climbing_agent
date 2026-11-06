import type { Training } from "./api";

export function buildTrainingPost(training: Training, compact = false): string {
  const date = new Intl.DateTimeFormat("ru", {
    day: "numeric",
    month: "long",
  }).format(new Date(training.local_date + "T12:00:00"));
  const venue =
    training.environment === "outdoor"
      ? " на скалах"
      : training.environment === "indoor"
        ? " на скалодроме"
        : "";
  const rows = training.attempts.filter((attempt) => !attempt.is_test);
  const hasTests = rows.length !== training.attempts.length;
  const place =
    training.locations
      ?.filter(
        ({ id }) =>
          !hasTests ||
          rows.some(({ route_snapshot }) => route_snapshot.areaId === id),
      )
      .map(({ name }) => name)
      .join(", ") ||
    (!hasTests && training.demoLocation);
  const sectors =
    !hasTests && (training.sectors?.join(", ") || training.demoSector);
  const top = rows.filter((attempt) => attempt.reached_top === true).length;
  const clean = rows.filter((attempt) => attempt.clean_ascent === true).length;
  const stats = [
    rows.length &&
      `Попыток — ${rows.reduce((sum, attempt) => sum + attempt.attempts, 0)}`,
    rows.some((attempt) => attempt.reached_top != null) && `До конца — ${top}`,
    rows.some((attempt) => attempt.clean_ascent != null) && `Чисто — ${clean}`,
  ].filter(Boolean);
  const routes = [
    ...new Set(
      rows
        .filter(
          (attempt) =>
            attempt.clean_ascent === true && !attempt.route_snapshot.anonymous,
        )
        .map(
          ({ route_snapshot: route }) =>
            route.name && [route.name, route.grade].filter(Boolean).join(" · "),
        )
        .filter(Boolean),
    ),
  ].slice(0, 3);
  const comment = compact ? undefined : training.notes?.trim();
  return [
    `🧗 Тренировка${venue} · ${date}`,
    (place || sectors) && `📍 ${[place, sectors].filter(Boolean).join(" · ")}`,
    training.duration_minutes && `⏱ ${training.duration_minutes} мин`,
    stats.length && `\n${stats.join(" · ")}`,
    routes.length &&
      `\n✅ Чистые пролазы\n${routes.map((route) => `• ${route}`).join("\n")}`,
    comment &&
      `\n${comment.length > 500 ? comment.slice(0, 499).trimEnd() + "…" : comment}`,
  ]
    .filter(Boolean)
    .join("\n");
}
