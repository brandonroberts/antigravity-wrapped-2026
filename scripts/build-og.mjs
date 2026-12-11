#!/usr/bin/env node
/**
 * Builds the static site into an output directory (default: _site) and renders
 * a 1200x630 Open Graph image (og.png) from the DATA block in index.html using
 * headless Chrome. Zero npm dependencies.
 *
 * Usage:
 *   node scripts/build-og.mjs
 *   node scripts/build-og.mjs --base-url https://you.github.io/antigravity-wrapped-2026 --out-dir _site
 *
 * Env:
 *   CHROME_PATH     Path to a Chrome/Chromium binary (auto-detected otherwise)
 *   PAGES_BASE_URL  Absolute site URL used for og:image / og:url
 *   GITHUB_SHA      Used as a cache-busting version on og:image
 */
import { readFileSync, writeFileSync, mkdirSync, copyFileSync, existsSync, rmSync, mkdtempSync } from "node:fs";
import { execFileSync, spawn } from "node:child_process";
import { resolve, join, dirname } from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";
import { tmpdir } from "node:os";

const ROOT = resolve(dirname(fileURLToPath(import.meta.url)), "..");
const WIDTH = 1200;
const HEIGHT = 630;

function parseArgs(argv) {
  const args = {};
  for (let i = 0; i < argv.length; i++) {
    const a = argv[i];
    if (a.startsWith("--")) {
      const key = a.slice(2);
      const next = argv[i + 1];
      if (next && !next.startsWith("--")) {
        args[key] = next;
        i++;
      } else {
        args[key] = true;
      }
    }
  }
  return args;
}

function esc(v) {
  return String(v ?? "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}

function extractData(html) {
  const m = html.match(/\/\* WRAPPED_DATA_START \*\/([\s\S]*?)\/\* WRAPPED_DATA_END \*\//);
  if (!m) throw new Error("Could not find WRAPPED_DATA_START/END markers in index.html");
  // eslint-disable-next-line no-new-func
  return new Function(`${m[1]}; return DATA;`)();
}

function findChrome() {
  const candidates = [
    process.env.CHROME_PATH,
    "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
    "/Applications/Chromium.app/Contents/MacOS/Chromium",
    "/Applications/Google Chrome Canary.app/Contents/MacOS/Google Chrome Canary",
    "C:\\Program Files\\Google\\Chrome\\Application\\chrome.exe",
    "google-chrome",
    "google-chrome-stable",
    "chromium",
    "chromium-browser",
  ].filter(Boolean);

  for (const c of candidates) {
    if (c.includes("/") || c.includes("\\")) {
      if (existsSync(c)) return c;
      continue;
    }
    try {
      const p = execFileSync("which", [c], { stdio: ["ignore", "pipe", "ignore"] }).toString().trim();
      if (p) return p;
    } catch {}
  }
  throw new Error("Chrome/Chromium not found. Set CHROME_PATH to your Chrome binary.");
}

function pngSize(path) {
  const buf = readFileSync(path);
  return { width: buf.readUInt32BE(16), height: buf.readUInt32BE(20) };
}

/**
 * Screenshot a URL at an exact viewport via the Chrome DevTools Protocol.
 * (Chrome's --screenshot flag produces inconsistent viewports in --headless=new.)
 */
async function captureScreenshot(chrome, url, outPath, profileDir) {
  const proc = spawn(
    chrome,
    [
      "--headless=new",
      "--disable-gpu",
      "--no-sandbox",
      "--no-first-run",
      "--no-default-browser-check",
      "--hide-scrollbars",
      "--remote-debugging-port=0",
      "--remote-allow-origins=*",
      `--user-data-dir=${profileDir}`,
      "about:blank",
    ],
    { stdio: ["ignore", "ignore", "pipe"] }
  );

  try {
    const browserWs = await new Promise((res, rej) => {
      let buf = "";
      const timer = setTimeout(() => rej(new Error("Timed out waiting for Chrome DevTools endpoint")), 30000);
      proc.stderr.on("data", (d) => {
        buf += d.toString();
        const m = buf.match(/DevTools listening on (ws:\/\/\S+)/);
        if (m) {
          clearTimeout(timer);
          res(m[1]);
        }
      });
      proc.on("exit", (code) => {
        clearTimeout(timer);
        rej(new Error(`Chrome exited early (code ${code}): ${buf.slice(-500)}`));
      });
    });

    const { port } = new URL(browserWs);
    const targets = await (await fetch(`http://127.0.0.1:${port}/json/list`)).json();
    const page = targets.find((t) => t.type === "page");
    if (!page) throw new Error("No page target found in Chrome");

    const ws = new WebSocket(page.webSocketDebuggerUrl);
    await new Promise((res, rej) => {
      ws.onopen = res;
      ws.onerror = () => rej(new Error("Failed to connect to Chrome DevTools WebSocket"));
    });

    let nextId = 0;
    const pending = new Map();
    const listeners = [];
    ws.onmessage = (ev) => {
      const msg = JSON.parse(typeof ev.data === "string" ? ev.data : ev.data.toString());
      if (msg.id && pending.has(msg.id)) {
        const { res, rej } = pending.get(msg.id);
        pending.delete(msg.id);
        msg.error ? rej(new Error(msg.error.message)) : res(msg.result);
      } else if (msg.method) {
        listeners.forEach((l) => l(msg));
      }
    };
    const send = (method, params = {}) =>
      new Promise((res, rej) => {
        const id = ++nextId;
        pending.set(id, { res, rej });
        ws.send(JSON.stringify({ id, method, params }));
      });

    await send("Page.enable");
    await send("Emulation.setDeviceMetricsOverride", { width: WIDTH, height: HEIGHT, deviceScaleFactor: 1, mobile: false });
    const loaded = new Promise((res) => listeners.push((m) => m.method === "Page.loadEventFired" && res()));
    await send("Page.navigate", { url });
    await loaded;
    await send("Runtime.evaluate", { expression: "document.fonts.ready.then(() => true)", awaitPromise: true });

    const { data } = await send("Page.captureScreenshot", {
      format: "png",
      clip: { x: 0, y: 0, width: WIDTH, height: HEIGHT, scale: 1 },
    });
    writeFileSync(outPath, Buffer.from(data, "base64"));
    ws.close();
  } finally {
    proc.kill();
  }
}

function renderOgHtml(D) {
  const hours = D.hours || [];
  const maxH = Math.max(1, ...hours.map((h) => h.steps));
  const peakH = D.peakHour?.h;
  const bars = hours
    .map((h) => {
      const pct = h.steps === 0 ? 2 : Math.max(5, Math.round((h.steps / maxH) * 100));
      const isPeak = h.h === peakH;
      return `<div class="bar" style="height:${pct}%;background:${isPeak ? "#818cf8" : h.steps >= maxH * 0.5 ? "#38bdf8" : "#334155"}"></div>`;
    })
    .join("");
  const firstLabel = hours[0]?.label ?? "";
  const lastLabel = hours[hours.length - 1]?.label ?? "";

  const topProject = D.projects?.[0]?.name ?? "—";
  const topModel = D.models?.[0]?.name ?? "—";
  const period = String(D.period || "").replace(`, ${D.year}`, "");
  let host = "";
  try {
    host = D.siteUrl ? new URL(D.siteUrl).host + new URL(D.siteUrl).pathname.replace(/\/$/, "") : "";
  } catch {}

  const stats = [
    { label: "Sessions", value: Number(D.totalSessions || 0).toLocaleString("en-US"), sub: `${D.subagentRuns ?? 0} subagents` },
    { label: "Tool Calls", value: Number(D.toolCalls || 0).toLocaleString("en-US"), sub: `${D.toolCallsPerPrompt}× per prompt` },
    { label: "Cache Hit Rate", value: `${D.tokens?.cacheHitRate ?? 0}%`, sub: `${D.tokens?.cacheReadM ?? ""} cached` },
    { label: "Best Streak", value: `${D.longestStreak ?? 0} days`, sub: `Peak ${D.peakHour?.shortLabel ?? ""} ${D.powerDay ?? ""}` },
  ];

  return `<!DOCTYPE html>
<html>
<head>
<meta charset="utf-8" />
<style>
  * { box-sizing: border-box; margin: 0; padding: 0; }
  html, body { width: ${WIDTH}px; height: ${HEIGHT}px; overflow: hidden; background: #090b10; }
  .card {
    position: absolute; top: 0; left: 0;
    width: ${WIDTH}px; height: ${HEIGHT}px;
    font-family: "Inter", "SF Pro Display", -apple-system, BlinkMacSystemFont, "Segoe UI", "Helvetica Neue", "Liberation Sans", "DejaVu Sans", Arial, sans-serif;
    color: #f3f6fc;
    background: #090b10;
    background-image:
      radial-gradient(ellipse 60% 55% at 10% 0%, rgba(129, 140, 248, 0.30), transparent 70%),
      radial-gradient(ellipse 55% 50% at 96% 12%, rgba(56, 189, 248, 0.20), transparent 70%),
      radial-gradient(ellipse 50% 45% at 70% 115%, rgba(52, 211, 153, 0.16), transparent 70%);
    padding: 52px 64px 48px;
    display: flex;
    flex-direction: column;
    justify-content: space-between;
    -webkit-font-smoothing: antialiased;
  }
  .top { display: flex; justify-content: space-between; align-items: center; }
  .brand { display: flex; align-items: center; gap: 16px; }
  .logo { width: 56px; height: 56px; border-radius: 16px; background: #818cf8; color: #090b10; font-weight: 800; font-size: 22px; display: flex; align-items: center; justify-content: center; }
  .brand-title { font-size: 26px; font-weight: 800; letter-spacing: -0.01em; }
  .brand-sub { font-size: 18px; color: #94a3b8; margin-top: 2px; }
  .pill { font-size: 18px; font-weight: 600; padding: 9px 18px; border-radius: 999px; background: #1b2234; color: #cbd5e1; border: 1px solid #2a3348; }
  .hero { display: flex; justify-content: space-between; align-items: flex-end; gap: 40px; }
  .eyebrow { font-size: 17px; font-weight: 700; letter-spacing: 0.16em; color: #a5b4fc; text-transform: uppercase; }
  h1 { font-size: 88px; line-height: 1; font-weight: 800; letter-spacing: -0.035em; margin-top: 14px; white-space: nowrap; }
  h1 span { color: #818cf8; }
  .arch { font-size: 30px; font-weight: 700; color: #e2e8f0; margin-top: 16px; }
  .chart { width: 340px; flex-shrink: 0; background: rgba(17, 21, 32, 0.85); border: 1px solid #232a3b; border-radius: 18px; padding: 16px 18px 12px; }
  .chart-title { font-size: 15px; color: #94a3b8; display: flex; justify-content: space-between; }
  .chart-title strong { color: #f3f6fc; }
  .bars { display: flex; align-items: flex-end; gap: 4px; height: 110px; margin-top: 12px; }
  .bar { flex: 1; border-radius: 4px 4px 0 0; }
  .axis { display: flex; justify-content: space-between; font-size: 13px; color: #64748b; margin-top: 6px; }
  .stats { display: grid; grid-template-columns: repeat(4, 1fr); gap: 16px; }
  .stat { background: rgba(17, 21, 32, 0.85); border: 1px solid #232a3b; border-radius: 18px; padding: 16px 20px; }
  .stat .label { font-size: 16px; color: #94a3b8; }
  .stat .value { font-size: 38px; font-weight: 800; margin-top: 4px; font-variant-numeric: tabular-nums; letter-spacing: -0.02em; }
  .stat .sub { font-size: 15px; color: #94a3b8; margin-top: 2px; }
  .s1 .value { color: #818cf8; } .s2 .value { color: #38bdf8; } .s3 .value { color: #fbbf24; } .s4 .value { color: #34d399; }
  .foot { display: flex; justify-content: space-between; font-size: 17px; color: #94a3b8; }
  .foot strong { color: #e2e8f0; font-weight: 600; }
</style>
</head>
<body>
<div class="card">
  <div class="top">
    <div class="brand">
      <div class="logo">AG</div>
      <div>
        <div class="brand-title">Antigravity Wrapped ${esc(D.year)}</div>
        <div class="brand-sub">${esc(D.handle)}</div>
      </div>
    </div>
    <div class="pill">${esc(period)}</div>
  </div>

  <div class="hero">
    <div>
      <div class="eyebrow">Tokens processed</div>
      <h1><span>${esc(D.tokens?.totalM)}</span> tokens</h1>
      <div class="arch">${esc(D.archetype?.name)}</div>
    </div>
    <div class="chart">
      <div class="chart-title"><span>Activity by hour</span><span>Peak <strong>${esc(D.peakHour?.label)}</strong></span></div>
      <div class="bars">${bars}</div>
      <div class="axis"><span>${esc(firstLabel)}</span><span>${esc(lastLabel)}</span></div>
    </div>
  </div>

  <div class="stats">
    ${stats
      .map(
        (s, i) => `<div class="stat s${i + 1}"><div class="label">${esc(s.label)}</div><div class="value">${esc(s.value)}</div><div class="sub">${esc(s.sub)}</div></div>`
      )
      .join("")}
  </div>

  <div class="foot">
    <span>#1 Project <strong>${esc(topProject)}</strong> &nbsp;·&nbsp; #1 Model <strong>${esc(topModel)}</strong></span>
    <span>${esc(host)}</span>
  </div>
</div>
</body>
</html>`;
}

function injectMeta(html, { imageUrl, pageUrl, alt, twitterHandle }) {
  // Remove any previously injected image/url tags so the build is idempotent
  let out = html.replace(/[ \t]*<meta (?:property|name)="(?:og:image(?::[a-z]+)?|og:url|twitter:(?:image(?::[a-z]+)?|site|creator))"[^>]*>\r?\n?/g, "");
  const tags = [
    pageUrl ? `<meta property="og:url" content="${esc(pageUrl)}" />` : "",
    `<meta property="og:image" content="${esc(imageUrl)}" />`,
    `<meta property="og:image:width" content="${WIDTH}" />`,
    `<meta property="og:image:height" content="${HEIGHT}" />`,
    `<meta property="og:image:alt" content="${esc(alt)}" />`,
    `<meta name="twitter:image" content="${esc(imageUrl)}" />`,
    twitterHandle ? `<meta name="twitter:site" content="${esc(twitterHandle)}" />` : "",
    twitterHandle ? `<meta name="twitter:creator" content="${esc(twitterHandle)}" />` : "",
  ]
    .filter(Boolean)
    .map((t) => `  ${t}\n`)
    .join("");
  return out.replace("</head>", `${tags}</head>`);
}

async function main() {
  const args = parseArgs(process.argv.slice(2));
  const outDir = resolve(ROOT, args["out-dir"] || "_site");
  const html = readFileSync(join(ROOT, "index.html"), "utf8");
  const DATA = extractData(html);

  const rawBase = args["base-url"] || process.env.PAGES_BASE_URL || DATA.siteUrl || "";
  const baseUrl = rawBase ? rawBase.replace(/\/?$/, "/") : "";
  const version = args.version || (process.env.GITHUB_SHA || "").slice(0, 7) || String(Date.now());
  if (baseUrl) DATA.siteUrl = baseUrl;

  rmSync(outDir, { recursive: true, force: true });
  mkdirSync(outDir, { recursive: true });

  // Render OG image with headless Chrome
  const work = mkdtempSync(join(tmpdir(), "ag-wrapped-og-"));
  const ogHtmlPath = join(work, "og.html");
  const ogPngPath = join(outDir, "og.png");
  writeFileSync(ogHtmlPath, renderOgHtml(DATA), "utf8");

  const chrome = findChrome();
  console.log(`Using Chrome: ${chrome}`);
  await captureScreenshot(chrome, pathToFileURL(ogHtmlPath).href, ogPngPath, join(work, "profile"));

  if (!existsSync(ogPngPath)) throw new Error("Chrome did not produce og.png");
  const size = pngSize(ogPngPath);
  console.log(`Rendered og.png (${size.width}x${size.height})`);
  if (size.width !== WIDTH || size.height !== HEIGHT) {
    console.warn(`Warning: expected ${WIDTH}x${HEIGHT}, got ${size.width}x${size.height}`);
  }
  if (args["keep-html"]) copyFileSync(ogHtmlPath, join(outDir, "og.html"));
  try {
    rmSync(work, { recursive: true, force: true });
  } catch {}

  // Write site files
  const imageUrl = `${baseUrl}og.png?v=${version}`;
  const alt = `Antigravity Wrapped ${DATA.year} for ${DATA.handle}: ${DATA.tokens?.totalM} tokens, ${DATA.totalSessions} sessions, ${DATA.toolCalls} tool calls`;
  const rawTwitter = String(DATA.twitterHandle || "").trim().replace(/^@?/, "");
  const twitterHandle = rawTwitter ? `@${rawTwitter}` : "";
  writeFileSync(join(outDir, "index.html"), injectMeta(html, { imageUrl, pageUrl: baseUrl, alt, twitterHandle }), "utf8");
  writeFileSync(join(outDir, ".nojekyll"), "");

  console.log(`Site built -> ${outDir}`);
  console.log(`og:image -> ${imageUrl}`);
}

main().catch((err) => {
  console.error(err);
  process.exit(1);
});
