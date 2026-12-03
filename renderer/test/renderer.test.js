// Run: npm test   (starts the real server with real TeX; takes about a minute)
import { test, before, after } from "node:test";
import assert from "node:assert/strict";
import { spawn } from "node:child_process";
import { fileURLToPath } from "node:url";
import { buildDocument, texError } from "../worker.js";
import { finishSvg } from "../svg.js";

const TOKEN = "t".repeat(40);
const PORT = 18000 + Math.floor(Math.random() * 1000);
const URL_ = `http://127.0.0.1:${PORT}`;
let proc;

before(async () => {
  proc = spawn(process.execPath, [fileURLToPath(new URL("../server.js", import.meta.url))], {
    env: { ...process.env, PORT: String(PORT), RENDER_TOKEN: TOKEN, RENDER_TIMEOUT_MS: "5000", NODE_ENV: "production" },
    stdio: "ignore",
  });
  for (let i = 0; i < 60; i++) {
    try { if ((await fetch(URL_ + "/healthz")).ok) return; } catch { /* starting */ }
    await new Promise((r) => setTimeout(r, 250));
  }
  throw new Error("server didn't start");
});
after(() => proc && proc.kill("SIGKILL"));

const render = (source, { token = TOKEN, body, type = "application/json" } = {}) =>
  fetch(URL_ + "/render", { method: "POST", headers: { Authorization: "Bearer " + token, "Content-Type": type },
    body: body ?? JSON.stringify({ source }) }).then(async (r) => ({ status: r.status, ...(await r.json()) }));

// ---------- building the TeX document ----------

test("strips \\documentclass and \\begin{document}, keeps the picture", () => {
  const d = buildDocument("\\documentclass{standalone}\n\\begin{document}\n\\begin{tikzpicture}\\draw (0,0)--(1,1);\\end{tikzpicture}\n\\end{document}");
  assert.doesNotMatch(d.body, /documentclass|\{document\}/);
  assert.match(d.body, /\\begin\{tikzpicture\}/);
  assert.equal(d.offset, 2);
});

test("only bundled packages are accepted", () => {
  assert.throws(() => buildDocument("\\usepackage{shell-escape}\n\\draw (0,0);"), /isn't available/);
  const d = buildDocument("\\usepackage[intlimits]{amsmath}\n\\usepackage{tikz-cd}\n\\draw (0,0)--(1,0);");
  assert.equal(d.packages.amsmath, "intlimits");
  assert.equal(d.packages["tikz-cd"], "");
  assert.throws(() => buildDocument("\\draw (0,0); \\usepackage{x}"), /own line/);
});

test("bare drawing commands get a tikzpicture, and packages are detected", () => {
  const bare = buildDocument("\\draw (0,0) circle (1);");
  assert.match(bare.body, /^\\begin\{tikzpicture\}/);
  assert.equal(bare.offset, 3);
  assert.equal(buildDocument("\\begin{tikzpicture}\\begin{axis}\\addplot {x};\\end{axis}\\end{tikzpicture}").packages.pgfplots, "");
  assert.equal(buildDocument("\\begin{tikzcd} A \\arrow[r] & B \\end{tikzcd}").packages["tikz-cd"], "");
  assert.throws(() => buildDocument("   \n  "), /empty/);
});

test("TeX errors point at the line in the figure", () => {
  const log = "noise\n! Undefined control sequence.\nl.5 \\foo\n! Emergency stop.\nl.5 \\foo";
  assert.equal(texError(log, 2), "Undefined control sequence (line 3: \\foo)");
  assert.equal(texError("nothing useful", 2), "TeX couldn't draw this figure.");
});

// ---------- cleaning the SVG ----------

test("the clean-up keeps drawing and drops everything active or external", () => {
  const raw = `<svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink" width="10" height="10" onload="alert(1)">
    <script>alert(1)</script><style>@import url(https://e.x/a.css);</style>
    <foreignObject><div xmlns="http://www.w3.org/1999/xhtml">x</div></foreignObject>
    <image href="https://e.x/i.png"/><a href="javascript:alert(1)"><path d="M0 0"/></a>
    <defs><clipPath id="c"><rect width="5" height="5"/></clipPath><linearGradient id="g"><stop offset="0" stop-color="red"/></linearGradient></defs>
    <g clip-path="url(#c)" style="fill:url(https://e.x/#g)"><path d="M0 0L5 5" fill="url(#g)" stroke="url(https://e.x/#g)"/></g>
    <use href="#c"/><use xlink:href="https://e.x/s.svg#a"/><!-- comment --></svg>`;
  const { svg } = finishSvg(raw);
  for (const bad of ["script", "style", "foreignObject", "image", "javascript", "onload", "e.x", "<a ", "comment"]) {
    assert.ok(!svg.includes(bad), `${bad} should be gone: ${svg}`);
  }
  assert.match(svg, /clip-path="url\(#c\)"/);
  assert.match(svg, /fill="url\(#g\)"/);
  assert.match(svg, /<use href="#c"/);
});

test("TeX-encoded text becomes outlines; unknown fonts are dropped with a warning", () => {
  const raw = `<svg xmlns="http://www.w3.org/2000/svg" width="20" height="20"><g font-size="10">
    <text x="1" y="9" font-family="cmmi10">¼</text><text x="1" y="19" font-family="evilfont">x</text></g></svg>`;
  const { svg, warnings } = finishSvg(raw);
  assert.ok(!svg.includes("<text"));
  assert.match(svg, /<path d="M/);
  assert.equal(warnings.length, 1);
});

test("an SVG without size or a non-SVG is refused", () => {
  assert.throws(() => finishSvg(`<svg xmlns="http://www.w3.org/2000/svg"></svg>`), /empty/);
  assert.throws(() => finishSvg(`<html></html>`));
});

// ---------- the HTTP service ----------

test("only the app may call it", async () => {
  assert.equal((await fetch(URL_ + "/healthz")).status, 200);
  assert.equal((await render("\\draw (0,0)--(1,1);", { token: "" })).status, 401);
  assert.equal((await render("\\draw (0,0)--(1,1);", { token: TOKEN.slice(1) + "x" })).status, 401);
  assert.equal((await fetch(URL_ + "/render")).status, 405);
  assert.equal((await fetch(URL_ + "/other")).status, 404);
});

test("bad requests are refused cleanly", async () => {
  assert.equal((await render("x", { type: "text/plain" })).status, 415);
  assert.equal((await render(null, { body: "{not json" })).status, 400);
  assert.equal((await render(null, { body: JSON.stringify({ source: 5 }) })).status, 400);
  assert.equal((await render(null, { body: JSON.stringify({ source: "x".repeat(200_000) }) })).status, 413);
  const long = await render("%".repeat(25_000));
  assert.equal(long.ok, false);
  assert.match(long.error, /longer than/);
});

test("a pgfplots graph renders to a self-contained SVG", async () => {
  const r = await render(String.raw`\begin{tikzpicture}\begin{axis}[axis lines=middle, xmin=-4, xmax=4, domain=-3:3, samples=60]
\addplot {x^2/3}; \node at (axis cs:1,2) {$\pi$};
\end{axis}\end{tikzpicture}`);
  assert.equal(r.ok, true, r.error);
  assert.match(r.svg, /^<svg/);
  assert.ok(!r.svg.includes("<text"));
  assert.ok(r.width > 50 && r.height > 50);
});

test("a TeX error comes back with its line", async () => {
  const r = await render("\\begin{tikzpicture}\n\\draw (0,0)--(1,1);\n\\nosuchcommand\n\\end{tikzpicture}");
  assert.equal(r.ok, false);
  assert.equal(r.kind, "tex");
  assert.match(r.error, /Undefined control sequence \(line 3/);
});

test("TeX can't read files on the server", async () => {
  for (const path of ["/etc/passwd", "../../../../etc/hostname", fileURLToPath(new URL("../server.js", import.meta.url))]) {
    const r = await render(`\\input{${path}}\n\\draw (0,0)--(1,1);`);
    assert.equal(r.ok, false, `${path} must not be readable`);
    assert.ok(!(r.error || "").includes("RENDER_TOKEN"));
    assert.ok(!(r.svg || "").includes("root:"));
  }
});

test("raw SVG passed through TeX is cleaned out", async () => {
  const r = await render(String.raw`\makeatletter\pgfsys@invoke{<script>alert(1)</script><image href="https://e.x/a.png"/>}\makeatother
\draw (0,0)--(1,1);`);
  assert.equal(r.ok, true, r.error);
  assert.ok(!/script|image|e\.x/.test(r.svg));
});

test("an endless loop is stopped, and the next figure still works", async () => {
  const loop = await render("\\def\\a{\\a}\\a");
  assert.equal(loop.ok, false);
  assert.equal(loop.kind, "timeout");
  const next = await render("\\draw (0,0) circle (1);");
  assert.equal(next.ok, true, next.error);
});

test("a flood of figures gets 'busy' instead of piling up", async () => {
  const many = await Promise.all(Array.from({ length: 9 }, (_, i) => render(`\\draw (0,0) circle (${i + 1});`)));
  assert.ok(many.some((r) => r.status === 503), "some should be told the renderer is busy");
  assert.ok(many.filter((r) => r.ok).length >= 4, "the first ones still render");
});
