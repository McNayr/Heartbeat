// Offscreen render check for Obsidian notes over the Chrome DevTools Protocol.
// Usage (see references/render-check.md for the launch recipe):
//   CDP_PORT=9555 OUT_DIR=/path NOTES='[{"path":"a.md","name":"a","w":1400,"h":1000}]' node render_check.mjs
// Optional: PLUGINS='["dataview","obsidian-tasks-plugin","obsidian-kanban"]', CLOSE_AT_END=1 (untested).
import fs from "node:fs";

const port = process.env.CDP_PORT || "9555";
const outDir = process.env.OUT_DIR;
if (outDir) fs.mkdirSync(outDir, { recursive: true });
const notes = JSON.parse(process.env.NOTES || "[]");
const plugins = JSON.parse(process.env.PLUGINS || '["dataview","obsidian-tasks-plugin","obsidian-kanban"]');
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

async function pageTarget() {
  for (let i = 0; i < 90; i++) {
    try {
      const list = await (await fetch(`http://127.0.0.1:${port}/json/list`)).json();
      const t = list.find((x) => x.type === "page" && !/devtools/.test(x.url));
      if (t) return t;
    } catch {}
    await sleep(500);
  }
  throw new Error("no page target on CDP port " + port);
}

const target = await pageTarget();
console.log("target:", target.url);
const ws = new WebSocket(target.webSocketDebuggerUrl);
await new Promise((res, rej) => { ws.onopen = res; ws.onerror = rej; });
let seq = 0;
const pending = new Map();
ws.onmessage = (ev) => {
  const m = JSON.parse(ev.data);
  if (m.id && pending.has(m.id)) { pending.get(m.id)(m); pending.delete(m.id); }
};
const send = (method, params = {}) => new Promise((res) => {
  const id = ++seq; pending.set(id, res); ws.send(JSON.stringify({ id, method, params }));
});
const evaluate = async (expr) => {
  const r = await send("Runtime.evaluate", { expression: expr, awaitPromise: true, returnByValue: true });
  if (r.result && r.result.exceptionDetails) {
    const d = r.result.exceptionDetails;
    return { evalError: (d.exception && d.exception.description) || d.text };
  }
  return r.result && r.result.result ? r.result.result.value : r;
};

console.log("layoutReady:", await evaluate(`(async () => {
  for (let i = 0; i < 200; i++) {
    if (window.app && app.workspace && app.workspace.layoutReady) return true;
    await new Promise((r) => setTimeout(r, 200));
  }
  return false;
})()`));

console.log("plugins:", JSON.stringify(await evaluate(`(async () => {
  const log = [];
  try { if (!app.plugins.isEnabled()) { await app.plugins.setEnable(true); log.push("restricted mode off"); } }
  catch (e) { log.push("setEnable failed: " + e); }
  try { await app.plugins.loadManifests(); } catch (e) { log.push("loadManifests: " + e); }
  for (const id of ${JSON.stringify(plugins)}) {
    if (!app.plugins.plugins[id]) {
      try { await app.plugins.enablePlugin(id); } catch (e) { log.push(id + ": " + e); }
    }
  }
  await new Promise((r) => setTimeout(r, 4000));
  document.querySelectorAll(".modal-container .modal-close-button").forEach((b) => b.click());
  return { log, loaded: Object.keys(app.plugins.plugins) };
})()`)));

// EVAL: one JavaScript expression (an async IIFE for awaits) run in the scratch
// instance after the plugins load, e.g. to read a core plugin's loaded options
// or run a command; its value prints as one JSON line "EVAL: {...}".
if (process.env.EVAL) console.log("EVAL:", JSON.stringify(await evaluate(process.env.EVAL)));

for (const n of notes) {
  await send("Emulation.setDeviceMetricsOverride", { width: n.w || 1400, height: n.h || 1000, deviceScaleFactor: 1, mobile: false });
  await sleep(500);
  const res = await evaluate(`(async () => {
    const f = app.vault.getAbstractFileByPath(${JSON.stringify(n.path)});
    if (!f) return { error: "file not found in vault" };
    const leaf = app.workspace.getMostRecentLeaf() || app.workspace.getLeaf(false);
    await leaf.openFile(f, { state: { mode: "preview" } });
    let txt = "";
    for (let i = 0; i < 30; i++) {
      await new Promise((r) => setTimeout(r, 500));
      txt = leaf.view.containerEl.innerText || "";
      if (i > 6 && !/Loading/i.test(txt) && !leaf.view.containerEl.querySelector(".is-loading")) break;
    }
    const root = leaf.view.containerEl;
    const q = (sel) => [...root.querySelectorAll(sel)];
    const lanes = q(".kanban-plugin__lane").map((l) => {
      const title = (l.querySelector(".kanban-plugin__lane-title") || l).innerText.split("\\n")[0].trim();
      return title + " (" + l.querySelectorAll(".kanban-plugin__item").length + ")";
    });
    const errs = (txt.match(/[^\\n]*(error|do not understand|Tasks query|Dataview:|Invalid|Unknown)[^\\n]*/gi) || []).slice(0, 12);
    return {
      view: leaf.view.getViewType(),
      lanes,
      tasksBlocks: q(".block-language-tasks").length,
      tasksSamples: q(".block-language-tasks").slice(0, 12).map((b) => b.innerText.replace(/\\s+/g, " ").slice(0, 160)).filter((s) => s.length),
      dataview: q(".block-language-dataview").map((b) => b.innerText.replace(/\\s+/g, " ").slice(0, 200)),
      // Bases blocks: result count, then each row's cells joined by " | " (the header row first).
      bases: q(".block-language-base").map((b) => ({
        count: ((b.querySelector(".bases-toolbar-result-count") || {}).innerText || "").trim(),
        loading: !!b.querySelector(".is-loading"),
        error: ((b.querySelector(".bases-error") || {}).innerText || "").trim(),
        rows: [...b.querySelectorAll(".bases-tr")].slice(0, 15).map((r) =>
          [...r.children].map((c) => ((c.innerText || c.textContent || "").trim()
            || [...c.querySelectorAll("input")].map((i) => i.value).join(" ")).replace(/\\s+/g, " ").trim()).join(" | ")),
        // list and cards views: one line per item
        items: [...b.querySelectorAll(".bases-list-item, .bases-cards-item")].slice(0, 15).map((r) =>
          (r.innerText || "").replace(/\\s+/g, " ").trim()),
      })),
      errs,
      chars: txt.length,
      text: ${Number(process.env.TEXT_CHARS || 0)} > 0 ? txt.slice(0, ${Number(process.env.TEXT_CHARS || 0)}) : undefined,
    };
  })()`);
  console.log("NOTE", n.path, JSON.stringify(res));
  const shot = await send("Page.captureScreenshot", { format: "png" });
  if (outDir && shot.result && shot.result.data) {
    const file = `${outDir}/${n.name}.png`;
    fs.writeFileSync(file, Buffer.from(shot.result.data, "base64"));
    console.log("screenshot:", file);
  }
}
ws.close();

if (process.env.CLOSE_AT_END === "1") {
  try {
    const ver = await (await fetch(`http://127.0.0.1:${port}/json/version`)).json();
    const bws = new WebSocket(ver.webSocketDebuggerUrl);
    await new Promise((res, rej) => { bws.onopen = res; bws.onerror = rej; });
    bws.send(JSON.stringify({ id: 1, method: "Browser.close" }));
    await sleep(1500);
    console.log("sent Browser.close");
  } catch (e) {
    console.log("Browser.close failed:", String(e));
  }
}
process.exit(0);
