import { readFile } from "node:fs/promises";
import { test } from "node:test";
import assert from "node:assert/strict";
import ts from "typescript";
const source = await readFile(
  new URL("../src/api.ts", import.meta.url),
  "utf8",
);
const js = ts.transpileModule(source, {
  compilerOptions: {
    target: ts.ScriptTarget.ES2022,
    module: ts.ModuleKind.ES2022,
  },
}).outputText;
const api = await import(
  "data:text/javascript;base64," + Buffer.from(js).toString("base64")
);

test("training post counts recorded outcomes and leaves test attempts out", async () => {
  const source = await readFile(new URL("../src/training-post.ts", import.meta.url), "utf8");
  const compiled = ts.transpileModule(source, {
    compilerOptions: { target: ts.ScriptTarget.ES2022, module: ts.ModuleKind.ES2022 },
  }).outputText;
  const { buildTrainingPost } = await import(
    "data:text/javascript;base64," + Buffer.from(compiled).toString("base64")
  );
  const caption = buildTrainingPost({
    local_date: "2026-11-06", environment: "outdoor", notes: "Хороший день на скалах.",
    locations: [{ id: "real", name: "Гейкбаири" }, { id: "test", name: "Тестовый район" }],
    sectors: ["Тестовый сектор"],
    attempts: [
      { attempts: 3, reached_top: true, clean_ascent: true, is_test: false,
        route_snapshot: { name: "Engesh", grade: "6A", areaId: "real" } },
      { attempts: 2, reached_top: null, clean_ascent: null, is_test: false, route_snapshot: {} },
      { attempts: 99, reached_top: true, clean_ascent: true, is_test: true,
        route_snapshot: { name: "Тестовая трасса", areaId: "test" } },
    ],
  });
  assert.match(caption, /Попыток — 5 · До конца — 1 · Чисто — 1/);
  assert.match(caption, /Engesh · 6A/);
  assert.match(caption, /Гейкбаири/);
  assert.match(caption, /Хороший день на скалах/);
  assert.doesNotMatch(caption, /Тестов/);
});

test("attempt edit reloads canonical training after a versioned patch", async () => {
  const original = globalThis.fetch;
  const calls = [];
  globalThis.fetch = async (url, options) => {
    calls.push(url);
    assert.equal(options.credentials, "include");
    if (options.method === "PATCH") {
      assert.equal(url, "/api/v1/attempts/attempt%2F1");
      assert.equal(options.headers["X-CSRF-Token"], "csrf");
      assert.equal(options.headers["Idempotency-Key"], "edit-once");
      assert.deepEqual(JSON.parse(options.body), { expected_version: 3, grade: "6а+", notes: null });
      return new Response(JSON.stringify({ success: true, version: 4 }));
    }
    assert.equal(url, "/api/v1/trainings/training%2F1");
    return new Response(JSON.stringify({ id: "training/1", version: 4, attempts: [{ route_snapshot: { grade: "6A+" } }] }));
  };
  try {
    const saved = await api.editAttempt("training/1", "attempt/1", { expected_version: 3, grade: "6а+", notes: null }, "csrf", "edit-once");
    assert.equal(saved.version, 4);
    assert.equal(saved.attempts[0].route_snapshot.grade, "6A+");
    assert.equal(calls.length, 2);
  } finally { globalThis.fetch = original; }
});

test("attempt edit stops on a stale version without loading or replacing training", async () => {
  const original = globalThis.fetch;
  let calls = 0;
  globalThis.fetch = async () => { calls++; return new Response("", { status: 409 }); };
  try {
    await assert.rejects(api.editAttempt("training", "attempt", { expected_version: 2 }, "csrf", "key"), (e) => e.status === 409);
    assert.equal(calls, 1);
  } finally { globalThis.fetch = original; }
});

test("training patch sends version, explicit clears and browser CSRF", async () => {
  const original = globalThis.fetch;
  globalThis.fetch = async (url, options) => {
    assert.equal(url, "/api/v1/trainings/training-1");
    assert.equal(options.method, "PATCH");
    assert.equal(options.credentials, "include");
    assert.equal(options.headers["X-CSRF-Token"], "csrf");
    assert.equal(options.headers["Idempotency-Key"], "edit-once");
    assert.deepEqual(JSON.parse(options.body), { expected_version: 3, notes: null });
    return new Response(JSON.stringify({ id: "training-1", version: 4 }));
  };
  try {
    const saved = await api.request("/trainings/training-1", undefined, {
      method: "PATCH", csrf: "csrf", key: "edit-once", body: { expected_version: 3, notes: null },
    });
    assert.equal(saved.version, 4);
  } finally { globalThis.fetch = original; }
});

test("training controls find an empty active training without date or statistics filters", async () => {
  const original = globalThis.fetch;
  const calls = [];
  globalThis.fetch = async (url, options) => {
    calls.push(url);
    const q = new URL(url, "https://journal.test").searchParams;
    assert.equal(q.get("include_test"), "true");
    assert.equal(q.has("date_from"), false);
    assert.equal(options.credentials, "include");
    return new Response(
      JSON.stringify(
        q.has("cursor")
          ? {
              items: [{ id: "empty-active", status: "active", attempts: [] }],
              next_cursor: null,
            }
          : {
              items: [{ id: "completed", status: "completed" }],
              next_cursor: "completed",
            },
      ),
    );
  };
  try {
    assert.equal((await api.activeTraining()).id, "empty-active");
    assert.equal(calls.length, 2);
  } finally {
    globalThis.fetch = original;
  }
});

test("attempt mutation sends JSON, session CSRF and stable retry key", async () => {
  const original = globalThis.fetch;
  globalThis.fetch = async (url, options) => {
    assert.equal(url, "/api/v1/web-attempts");
    assert.equal(options.credentials, "include");
    assert.equal(options.method, "POST");
    assert.equal(options.headers["X-CSRF-Token"], "csrf");
    assert.equal(options.headers["Idempotency-Key"], "retry-once");
    assert.equal(options.headers["Content-Type"], "application/json");
    assert.deepEqual(JSON.parse(options.body), {
      reached_top: false,
      clean_ascent: false,
    });
    return new Response(JSON.stringify({ trainingId: "training" }), {
      status: 201,
    });
  };
  try {
    assert.equal(
      (
        await api.request("/web-attempts", undefined, {
          method: "POST",
          csrf: "csrf",
          key: "retry-once",
          body: { reached_top: false, clean_ascent: false },
        })
      ).trainingId,
      "training",
    );
  } finally {
    globalThis.fetch = original;
  }
});
const viewSource = await readFile(
  new URL("../src/statistics-view.ts", import.meta.url),
  "utf8",
);
const viewJs = ts.transpileModule(viewSource, {
  compilerOptions: {
    target: ts.ScriptTarget.ES2022,
    module: ts.ModuleKind.ES2022,
  },
}).outputText;
const { readStatisticsView } = await import(
  "data:text/javascript;base64," + Buffer.from(viewJs).toString("base64")
);

test("statistics view defaults to simple and honors only an explicit view link", () => {
  assert.equal(
    readStatisticsView("?view=advanced", () => "simple"),
    "advanced",
  );
  assert.equal(
    readStatisticsView("?view=simple", () => "advanced"),
    "simple",
  );
  assert.equal(
    readStatisticsView("?page=progress", () => "advanced"),
    "simple",
  );
  assert.equal(
    readStatisticsView("?view=invalid", () => "invalid"),
    "simple",
  );
  const denied = () => {
    throw new Error("Storage is disabled");
  };
  assert.equal(readStatisticsView("", denied), "simple");
  assert.equal(readStatisticsView("?view=advanced", denied), "advanced");
});
test("dashboard reads flat DTO, passes filters and cookies without a bearer key", async () => {
  const original = globalThis.fetch;
  const calls = [];
  globalThis.fetch = async (url, options) => {
    calls.push([url, options]);
    return new Response(
      JSON.stringify(
        url.includes("/month?")
          ? {
              trainingsCount: 2,
              routesCount: 4,
              completedRoutes: 1,
              grades: [{ grade: "6B", routesCount: 4 }],
            }
          : { periods: [] },
      ),
      { status: 200 },
    );
  };
  try {
    const result = await api.dashboard(
      {
        from: "2026-10-01",
        to: "2026-10-22",
        grade: "6B+",
        region: "Анталья",
        areaId: "area-geyik",
      },
      new AbortController().signal,
    );
    assert.equal(result.summary.routesCount, 4);
    assert.equal(result.summary.trainingsCount, 2);
    assert.equal(result.grades[0].grade, "6B");
    assert.equal(calls.length, 2);
    for (const [url, options] of calls) {
      assert.equal(options.credentials, "include");
      assert.equal(options.headers.Authorization, undefined);
      const q = new URL(url, "http://localhost").searchParams;
      assert.equal(q.get("grade"), "6B+");
      assert.equal(q.get("date_from"), "2026-10-01");
      assert.equal(q.get("region"), "Анталья");
      assert.equal(q.get("area_id"), "area-geyik");
    }
  } finally {
    globalThis.fetch = original;
  }
});

test("training pagination preserves period, grade and place filters", async () => {
  const original = globalThis.fetch;
  globalThis.fetch = async (url) => {
    const parsed = new URL(url, "http://localhost");
    assert.equal(parsed.pathname, "/api/v1/trainings");
    const q = parsed.searchParams;
    for (const [key, value] of Object.entries({
      date_from: "2026-01-01",
      date_to: "2026-10-22",
      grade: "6A",
      region: "Анталья",
      area_id: "area-geyik",
      cursor: "training:test",
      include_test: "false",
    })) {
      assert.equal(q.get(key), value);
    }
    return new Response(JSON.stringify({ items: [], next_cursor: null }));
  };
  try {
    await api.trainingPage(
      {
        from: "2026-01-01",
        to: "2026-10-22",
        grade: "6A",
        region: "Анталья",
        areaId: "area-geyik",
      },
      "training:test",
      new AbortController().signal,
    );
  } finally {
    globalThis.fetch = original;
  }
});
test("unauthorized response becomes an explicit login error", async () => {
  const original = globalThis.fetch;
  globalThis.fetch = async () => new Response("{}", { status: 401 });
  try {
    await assert.rejects(
      api.request("/me"),
      (e) => e instanceof api.ApiError && e.status === 401,
    );
  } finally {
    globalThis.fetch = original;
  }
});
test("logout sends CSRF with cookies and accepts an empty 204 response", async () => {
  const original = globalThis.fetch;
  globalThis.fetch = async (url, options) => {
    assert.equal(url, "/api/v1/auth/logout");
    assert.equal(options.method, "POST");
    assert.equal(options.credentials, "include");
    assert.equal(options.headers["X-CSRF-Token"], "session-bound-csrf");
    return new Response(null, { status: 204 });
  };
  try {
    assert.equal(
      await api.request("/auth/logout", undefined, {
        method: "POST",
        csrf: "session-bound-csrf",
      }),
      undefined,
    );
  } finally {
    globalThis.fetch = original;
  }
});
test("pyramid drill-down preserves filters and encodes grade/style/page", async () => {
  const original = globalThis.fetch;
  globalThis.fetch = async (url) => {
    const parsed = new URL(url, "http://localhost");
    assert.equal(parsed.pathname, "/api/v1/statistics/grade-ascents");
    assert.deepEqual(parsed.searchParams.getAll("member_grade"), ["6B", "6B+", "6B/6B+"]);
    for (const [key, value] of Object.entries({
      grade: "6B",
      group_style: "flash",
      offset: "20",
      date_from: "2026-10-01",
      date_to: "2026-10-22",
      region: "Анталья",
      area_id: "geyik",
    })) {
      assert.equal(parsed.searchParams.get(key), value);
    }
    return new Response(
      JSON.stringify({ items: [], total: 0, nextOffset: null }),
    );
  };
  try {
    await api.gradeAscents(
      {
        from: "2026-10-01",
        to: "2026-10-22",
        grade: "",
        region: "Анталья",
        areaId: "geyik",
      },
      "6B",
      "flash",
      20,
      new AbortController().signal,
      undefined,
      ["6B", "6B+", "6B/6B+"],
    );
  } finally {
    globalThis.fetch = original;
  }
});

test("all-time requests omit date bounds and preserve other filters", async () => {
  const original = globalThis.fetch, calls = [];
  globalThis.fetch = async (url) => {
    calls.push(String(url));
    return new Response(JSON.stringify({ grades: [], periods: [], items: [], next_cursor: null }));
  };
  try {
    const filters = { from: "", to: "", grade: "6A", region: "Region", areaId: "area", environment: "indoor", discipline: "bouldering" };
    const signal = new AbortController().signal;
    await api.dashboard(filters, signal);
    await api.trainingPage(filters, null, signal);
    assert.ok(calls.some(url => url.includes("/statistics/all?")));
    for (const url of calls) {
      const q = new URL(url, "https://journal.test").searchParams;
      assert.equal(q.has("date_from"), false);
      assert.equal(q.has("date_to"), false);
      assert.equal(q.get("grade"), "6A");
      assert.equal(q.get("region"), "Region");
      assert.equal(q.get("area_id"), "area");
      assert.equal(q.get("environment"), "indoor");
      assert.equal(q.get("discipline"), "bouldering");
    }
  } finally { globalThis.fetch = original; }
});
