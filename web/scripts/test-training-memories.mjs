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
    }).outputText,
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
