// Figure renderer for Pomodoro: POST /render {"source": "<TikZ>"} → {"ok": true, "svg", "width", "height"}.
// Only the Pomodoro app may call it (shared secret in RENDER_TOKEN). One figure renders at a time per instance;
// a figure that runs longer than RENDER_TIMEOUT_MS is stopped by killing the TeX process.
import { fork } from "node:child_process";
import { timingSafeEqual } from "node:crypto";
import { createServer } from "node:http";

const TOKEN = process.env.RENDER_TOKEN || "";
const PORT = Number(process.env.PORT || 8080);
const TIMEOUT_MS = Number(process.env.RENDER_TIMEOUT_MS || 20000);
const MAX_SOURCE = 20000;          // characters of TikZ per figure
const MAX_BODY = 100_000;          // bytes per request
const MAX_QUEUE = 4;               // waiting figures per instance before we answer "busy"

if (TOKEN.length < 32 && process.env.NODE_ENV !== "test") {
  console.error("RENDER_TOKEN must be set (32+ random characters).");
  process.exit(1);
}

// ---------- the TeX worker ----------

let worker = null, workerReady = false, broken = false, backoff = 0, current = null;
const queue = [];
let nextId = 1;

function startWorker() {
  workerReady = false;
  const w = fork(new URL("./worker.js", import.meta.url), [], {
    env: { ...process.env, FIGURE_WORKER: "1", RENDER_TOKEN: "" },   // the worker never needs the secret
    execArgv: ["--max-old-space-size=640"],
    serialization: "json",
  });
  let wasReady = false;
  worker = w;
  w.on("message", (m) => {
    if (w !== worker) return;                                  // a worker we already gave up on
    if (m.ready) { wasReady = true; workerReady = true; broken = false; backoff = 0; pump(); return; }
    if (current && m.id === current.id) finish({ ok: m.ok, kind: m.kind, error: m.error, svg: m.svg, width: m.width, height: m.height, warnings: m.warnings });
  });
  w.on("exit", () => {
    if (w !== worker) return;                                  // retired on purpose; its replacement already runs
    worker = null; workerReady = false;
    if (current) finish({ ok: false, kind: "crash", error: "The figure couldn't be drawn (the renderer stopped). Try a simpler figure." });
    if (!wasReady) {
      // A worker that dies before it is ready is broken, not busy: answer at once and retry slower each time.
      broken = true;
      backoff = Math.min(30000, backoff ? backoff * 2 : 1000);
      for (const job of queue.splice(0)) job.resolve(BROKEN);
      setTimeout(startWorker, backoff);
      return;
    }
    startWorker();
  });
}

// Stop a worker that is stuck on a figure and start a fresh one; nothing more is sent to the old one.
function replaceWorker() {
  const old = worker;
  worker = null; workerReady = false;
  if (old) old.kill("SIGKILL");
  startWorker();
}

// "unavailable", not "crash": this is about the renderer, not the figure, so the app must not store it as the
// figure's result (it would then never be drawn, for anyone using the same source).
const BROKEN = { ok: false, kind: "unavailable", error: "The renderer isn't working right now. Try again later." };

function finish(result) {
  const job = current;
  current = null;
  if (!job) return;
  clearTimeout(job.timer);
  job.resolve(result);
  pump();
}

function pump() {
  if (current || !queue.length || !worker || !workerReady) return;
  const job = current = queue.shift();
  job.timer = setTimeout(() => {
    if (current !== job) return;
    current = null;
    job.resolve({ ok: false, kind: "timeout", error: `The figure took longer than ${Math.round(TIMEOUT_MS / 1000)} s. Use fewer samples or plots.` });
    replaceWorker();
    pump();
  }, TIMEOUT_MS);
  worker.send({ id: job.id, source: job.source });
}

export function renderFigure(source) {
  if (broken) return Promise.resolve(BROKEN);
  return new Promise((resolve) => {
    queue.push({ id: nextId++, source, resolve });
    pump();
  });
}

export const queueLength = () => queue.length;

// ---------- HTTP ----------

function authorized(req) {
  const h = req.headers.authorization || "";
  const given = Buffer.from(h.startsWith("Bearer ") ? h.slice(7) : "");
  const want = Buffer.from(TOKEN);
  return TOKEN.length > 0 && given.length === want.length && timingSafeEqual(given, want);
}

function send(res, status, obj) {
  const body = JSON.stringify(obj);
  res.writeHead(status, { "Content-Type": "application/json", "Content-Length": Buffer.byteLength(body), "Cache-Control": "no-store" });
  res.end(body);
}

export const server = createServer((req, res) => {
  if (req.method === "GET" && req.url === "/healthz") { send(res, 200, { ok: true }); return; }
  if (req.url !== "/render") { send(res, 404, { ok: false, error: "Not found" }); return; }
  if (req.method !== "POST") { send(res, 405, { ok: false, error: "Use POST" }); return; }
  if (!authorized(req)) { send(res, 401, { ok: false, error: "Unauthorized" }); return; }
  if (!/^application\/json\b/.test(req.headers["content-type"] || "")) { send(res, 415, { ok: false, error: "Send JSON" }); return; }
  if (Number(req.headers["content-length"] || 0) > MAX_BODY) { send(res, 413, { ok: false, error: "Too large" }); req.resume(); return; }
  const chunks = [];
  let size = 0, tooBig = false;
  req.on("data", (c) => {
    size += c.length;
    if (size > MAX_BODY) tooBig = true; else chunks.push(c);
  });
  req.on("end", async () => {
    if (tooBig) { send(res, 413, { ok: false, error: "Too large" }); return; }
    let source;
    try { source = JSON.parse(Buffer.concat(chunks).toString("utf8")).source; } catch { source = undefined; }
    if (typeof source !== "string" || !source.trim()) { send(res, 400, { ok: false, kind: "input", error: "No figure source." }); return; }
    if (source.length > MAX_SOURCE) { send(res, 200, { ok: false, kind: "input", error: `The figure is longer than ${MAX_SOURCE} characters.` }); return; }
    if (queueLength() >= MAX_QUEUE) { send(res, 503, { ok: false, kind: "busy", error: "Busy, try again shortly." }); return; }
    send(res, 200, await renderFigure(source));
  });
  req.on("error", () => {});
});

if (process.env.NODE_ENV !== "test" || process.env.START_SERVER === "1") {
  startWorker();
  server.listen(PORT, () => console.log(`figure renderer on :${PORT}`));
}
