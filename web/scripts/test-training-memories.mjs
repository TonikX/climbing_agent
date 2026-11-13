import { test } from "node:test";
import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import ts from "typescript";
import { JSDOM } from "jsdom";

const dom = new JSDOM("<div id='root'></div>", { url: "http://localhost" });
globalThis.window = dom.window;
globalThis.document = dom.window.document;
globalThis.HTMLElement = dom.window.HTMLElement;
globalThis.IS_REACT_ACT_ENVIRONMENT = true;
dom.window.HTMLDialogElement.prototype.showModal ??= function () {
  this.open = true;
};
const React = await import("react");
const { createRoot } = await import("react-dom/client");
const moduleUrl = (source, jsx) =>
  "data:text/javascript;base64," +
  Buffer.from(
    ts.transpileModule(source, {
      compilerOptions: {
        target: ts.ScriptTarget.ES2022,
        module: ts.ModuleKind.ES2022,
        jsx: jsx ? ts.JsxEmit.ReactJSX : undefined,
      },
    }).outputText
      .replaceAll('"react"', JSON.stringify(import.meta.resolve("react")))
      .replaceAll('"react/jsx-runtime"', JSON.stringify(import.meta.resolve("react/jsx-runtime"))),
  ).toString("base64");
const api = moduleUrl(
  await readFile(new URL("../src/api.ts", import.meta.url), "utf8"),
);
const source = (
  await readFile(
    new URL("../src/TrainingMemories.tsx", import.meta.url),
    "utf8",
  )
)
  .replace('"./api"', JSON.stringify(api))
  .replace('import "./training-memories.css";', "");
const compiled = ts
  .transpileModule(source, {
    compilerOptions: {
      target: ts.ScriptTarget.ES2022,
      module: ts.ModuleKind.ES2022,
      jsx: ts.JsxEmit.ReactJSX,
    },
  })
  .outputText.replaceAll(
    '"react"',
    JSON.stringify(import.meta.resolve("react")),
  )
  .replaceAll(
    '"react/jsx-runtime"',
    JSON.stringify(import.meta.resolve("react/jsx-runtime")),
  );
const { TrainingMemories } = await import(
  "data:text/javascript;base64," + Buffer.from(compiled).toString("base64")
);

test("a shared post sends reordered photos and keeps the caption until a suggestion is accepted", async () => {
  const builder = moduleUrl(
    await readFile(new URL("../src/training-post.ts", import.meta.url), "utf8"),
  );
  const storyRenderer = moduleUrl(
    await readFile(new URL("../src/training-story.ts", import.meta.url), "utf8"),
  );
  const storyComponent = moduleUrl(
    (await readFile(new URL("../src/TrainingStory.tsx", import.meta.url), "utf8"))
      .replace('"./api"', JSON.stringify(api))
      .replace('"./training-story"', JSON.stringify(storyRenderer)),
    true,
  );
  const postSource = (
    await readFile(new URL("../src/TrainingPost.tsx", import.meta.url), "utf8")
  )
    .replace('"./api"', JSON.stringify(api))
    .replace('"lucide-react"', JSON.stringify(import.meta.resolve("lucide-react")))
    .replace('"./training-post"', JSON.stringify(builder))
    .replace('"./TrainingStory"', JSON.stringify(storyComponent));
  const postJs = ts
    .transpileModule(postSource, {
      compilerOptions: {
        target: ts.ScriptTarget.ES2022,
        module: ts.ModuleKind.ES2022,
        jsx: ts.JsxEmit.ReactJSX,
      },
    })
    .outputText.replaceAll(
      '"react"',
      JSON.stringify(import.meta.resolve("react")),
    )
    .replaceAll(
      '"react/jsx-runtime"',
      JSON.stringify(import.meta.resolve("react/jsx-runtime")),
    );
  const { TrainingPost } = await import(
    "data:text/javascript;base64," + Buffer.from(postJs).toString("base64")
  );
  const original = globalThis.fetch;
  const calls = [];
  const shared = [];
  const copied = [];
  Object.defineProperty(navigator, "clipboard", {
    configurable: true,
    value: { writeText: async (text) => copied.push(text) },
  });
  navigator.canShare = ({ files }) => files.length > 0;
  navigator.share = async ({ files }) => {
    shared.push(await Promise.all(files.map((file) => file.text())));
  };
  globalThis.fetch = async (url, options) => {
    if (url.startsWith("/photo/"))
      return new Response(url, { headers: { "Content-Type": "image/jpeg" } });
    if (url.endsWith("/memories")) {
      return Response.json({
        photos: (url.includes("/training-1/") ? ["a", "b"] : ["c"]).map((id) => ({
          id,
          image_url: `/photo/${id}`,
          thumbnail_url: `/thumbnail/${id}`,
        })),
      });
    }
    if (options.method === "POST") {
      calls.push({ url, body: JSON.parse(options.body) });
      return Response.json(
        url.endsWith("/post-suggestion")
          ? { caption: "Вариант AI" }
          : { delivery_id: "post-1" },
      );
    }
    return Response.json({ status: "sent" });
  };
  const root = createRoot(document.getElementById("root"));
  const click = async (name) => {
    const button = [...document.querySelectorAll("button")].find(
      (item) =>
        !item.closest("[hidden]") &&
        (item.getAttribute("aria-label") || item.textContent.trim()) === name,
    );
    assert.ok(button, name);
    await React.act(async () => button.click());
  };
  try {
    await React.act(async () =>
      root.render(
        React.createElement(TrainingPost, {
          trainings: [{
            id: "training-1",
            local_date: "2026-11-06",
            environment: "outdoor",
            attempts: [],
          }, {
            id: "training-2",
            local_date: "2026-11-07",
            environment: "indoor",
            attempts: [],
          }],
          demo: false,
          csrf: "csrf",
        }),
      ),
    );
    await click("Создать пост в социальных сетях");
    const textTab = document.querySelector('[role="tab"][aria-selected="true"]');
    assert.equal(textTab.textContent.trim(), "Текст");
    await React.act(async () => {
      textTab.focus();
      textTab.dispatchEvent(new dom.window.KeyboardEvent("keydown", { key: "ArrowRight", bubbles: true }));
    });
    const photoTab = document.activeElement;
    assert.equal(photoTab.textContent.trim(), "Фото");
    assert.equal(photoTab.getAttribute("aria-selected"), "true");
    assert.equal(document.getElementById(photoTab.getAttribute("aria-controls")).hidden, false);
    await click("Текст");
    assert.ok(document.querySelector('textarea:not([readonly])').closest("section").hidden === false);
    assert.ok(document.querySelector('[aria-label="Отправка в Telegram"]').closest("[hidden]"));
    await click("К фотографиям");
    await React.act(async () => {
      for (const photo of document.querySelectorAll('input[type="checkbox"]:not(:disabled)'))
        photo.click();
    });
    await click("Передвинуть фото 3 выше");
    await click("Передвинуть фото 2 выше");
    await click("Убрать фото 3 из поста");
    await click("Текст");
    const originalCaption = document.querySelector("textarea").value;
    assert.match(originalCaption, /Тренировки · 2/);
    await click("Предложить текст с AI");
    assert.deepEqual(calls[0].body, { additional_training_ids: ["training-2"] });
    assert.equal(document.querySelector("textarea").value, originalCaption);
    await click("Использовать этот текст");
    await click("Отправка");
    await click("Скопировать подпись");
    assert.deepEqual(copied, ["Вариант AI"]);
    await click("Подготовить фото для Instagram");
    await click("Поделиться фото");
    assert.deepEqual(shared, [["/photo/c", "/photo/a"]]);
    await click("Фото");
    await click("Передвинуть фото 2 выше");
    await click("К отправке");
    assert.ok(![...document.querySelectorAll("button")].some(
      (button) => button.textContent.trim() === "Поделиться фото",
    ));
    navigator.canShare = () => false;
    await click("Подготовить фото для Instagram");
    assert.match(document.querySelector('[aria-label="Пост в Instagram"]').textContent, /Скачайте фото вручную/);
    assert.deepEqual([...document.querySelectorAll('a[download]')].map((link) => link.getAttribute("href")), ["/photo/a", "/photo/c"]);
    await click("Фото");
    await click("Передвинуть фото 2 выше");
    await click("Отправка");
    await click("Отправить в Telegram");
    assert.deepEqual(calls[1].body, {
      text: "Вариант AI",
      photo_ids: ["c", "a"],
      additional_training_ids: ["training-2"],
    });
    assert.match(document.body.textContent, /Пост отправлен в Telegram/);
  } finally {
    await React.act(async () => root.unmount());
    globalThis.fetch = original;
    delete navigator.canShare;
    delete navigator.share;
    delete navigator.clipboard;
  }
});

test("retrying a failed comment save preserves the draft and retries PATCH", async () => {
  const original = globalThis.fetch;
  const data = {
    version: 1,
    comment: "",
    photos: [],
    uploads_enabled: false,
    max_photos: 20,
  };
  const patches = [];
  globalThis.fetch = async (_url, options) => {
    if (options.method === "PATCH") {
      patches.push(JSON.parse(options.body));
      if (patches.length === 1) return new Response("{}", { status: 503 });
      return Response.json({
        ...data,
        version: 2,
        comment: patches.at(-1).comment,
      });
    }
    return Response.json(data);
  };
  const root = createRoot(document.getElementById("root"));
  const click = async (label) => {
    const button = [...document.querySelectorAll("button")].find(
      (b) => b.textContent.trim() === label,
    );
    assert.ok(button, label);
    await React.act(async () => button.click());
  };
  try {
    await React.act(async () =>
      root.render(
        React.createElement(TrainingMemories, {
          training: { id: "test-training", status: "completed", version: 1 },
          csrf: "csrf",
          demo: false,
        }),
      ),
    );
    const textarea = document.querySelector("textarea");
    await React.act(async () => {
      Object.getOwnPropertyDescriptor(
        dom.window.HTMLTextAreaElement.prototype,
        "value",
      ).set.call(textarea, "Мой несохранённый комментарий");
      textarea.dispatchEvent(new dom.window.Event("input", { bubbles: true }));
    });
    await click("Сохранить комментарий");
    assert.equal(patches.length, 1);
    await click("Повторить");
    assert.equal(textarea.value, "Мой несохранённый комментарий");
    assert.equal(patches.length, 2);
    assert.equal(patches[1].comment, "Мой несохранённый комментарий");
  } finally {
    await React.act(async () => root.unmount());
    globalThis.fetch = original;
  }
});
