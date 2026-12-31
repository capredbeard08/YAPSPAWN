/* Render-level regression checks for Engine 2.
   Runs against the real browser engine, the built film.js and the aligned captions.js.

   HEADER_RESET   no two hook/header text layers are active (alpha > 0.05) on one
                  anchor at the same time (all frames plus every cut window).
   SAFE_BOUNDS    every active map callout and every caption stays inside the
                  Shorts UI safe area (zero clipping).
   TOKEN_ATOMICITY  caption cues do not split numbers with commas, decimals,
                  percentages or number+unit phrases.

   The script always finishes: it has a hard overall timeout, closes the browser
   and the local server in a finally block, and fails with a clear message when
   the page never becomes ready or when the run takes too long.
*/
const fs = require('node:fs');
const path = require('node:path');
const http = require('node:http');
const { chromium } = require('playwright');

const root = __dirname;
const OVERALL_TIMEOUT_MS = Number(process.env.CHECK_RENDER_TIMEOUT_MS) || 300000;
const LOAD_TIMEOUT_MS = Number(process.env.CHECK_RENDER_LOAD_TIMEOUT_MS) || 60000;
const READY_TIMEOUT_MS = Number(process.env.CHECK_RENDER_READY_TIMEOUT_MS) || 120000;
const MIME = {
  '.html': 'text/html; charset=utf-8', '.js': 'text/javascript; charset=utf-8',
  '.mjs': 'text/javascript; charset=utf-8', '.json': 'application/json; charset=utf-8',
  '.jpg': 'image/jpeg', '.jpeg': 'image/jpeg', '.png': 'image/png',
  '.webp': 'image/webp', '.svg': 'image/svg+xml', '.ttf': 'font/ttf',
};

function startServer() {
  return new Promise((resolve, reject) => {
    const server = http.createServer((req, res) => {
      const url = new URL(req.url, 'http://127.0.0.1');
      const rel = decodeURIComponent(url.pathname) === '/' ? '/index.html' : decodeURIComponent(url.pathname);
      const filePath = path.resolve(root, '.' + rel);
      if (filePath !== root && !filePath.startsWith(root + path.sep)) {
        res.writeHead(403); res.end('forbidden'); return;
      }
      fs.stat(filePath, (err, stat) => {
        if (err || !stat.isFile()) { res.writeHead(404); res.end('not found'); return; }
        res.writeHead(200, { 'Content-Type': MIME[path.extname(filePath).toLowerCase()] || 'application/octet-stream' });
        fs.createReadStream(filePath).pipe(res);
      });
    });
    server.on('error', reject);
    server.listen(0, '127.0.0.1', () => resolve(server));
  });
}

function withTimeout(promise, ms) {
  return Promise.race([
    promise,
    new Promise(resolve => setTimeout(resolve, ms)),
  ]);
}

async function waitForReady(page) {
  // The engine exposes window.READY as a Promise. A plain truthiness wait
  // passes immediately because a Promise is always truthy, and the following
  // await would then hang forever if the Promise never settles. Wait on a
  // real engine signal, then race READY against a bounded timeout.
  await page.waitForFunction(
    () => !!window.FILM && !!window.__ENGINE_DEBUG && typeof window.seek === 'function',
    null,
    { timeout: LOAD_TIMEOUT_MS },
  );
  const state = await page.evaluate(async (ms) => {
    if (!window.READY || typeof window.READY.then !== 'function') {
      return { ok: false, reason: 'window.READY is missing or not a Promise' };
    }
    let timer;
    const timeout = new Promise(resolve => {
      timer = setTimeout(() => resolve('__timeout__'), ms);
    });
    let outcome;
    try {
      outcome = await Promise.race([
        window.READY.then(() => '__ready__', err => '__reject__:' + String((err && err.message) || err)),
        timeout,
      ]);
    } catch (err) {
      return { ok: false, reason: 'window.READY threw: ' + String((err && err.message) || err) };
    } finally {
      clearTimeout(timer);
    }
    if (outcome === '__timeout__') {
      return { ok: false, reason: `window.READY did not settle within ${ms} ms` };
    }
    if (String(outcome).startsWith('__reject__')) {
      return { ok: false, reason: 'window.READY rejected: ' + String(outcome).slice('__reject__:'.length) };
    }
    const ok = typeof window.seek === 'function' && !!window.__ENGINE_DEBUG &&
      !!window.FILM && window.__ENGINE_DEBUG.film === window.FILM;
    return ok ? { ok: true } : { ok: false, reason: 'engine ready check failed: seek, FILM or __ENGINE_DEBUG is missing' };
  }, READY_TIMEOUT_MS);
  if (!state.ok) {
    throw new Error(`Engine did not become ready: ${state.reason}`);
  }
}

let server = null;
let browser = null;
let finished = false;

async function shutdown() {
  try {
    if (browser) await withTimeout(browser.close().catch(() => {}), 10000);
  } catch (err) { /* ignore close errors during shutdown */ }
  browser = null;
  try {
    if (server) {
      if (typeof server.closeAllConnections === 'function') server.closeAllConnections();
      await withTimeout(new Promise(resolve => server.close(() => resolve())), 5000);
    }
  } catch (err) { /* ignore close errors during shutdown */ }
  server = null;
}

const watchdog = setTimeout(() => {
  if (finished) return;
  finished = true;
  const msg = `CHECK_RENDER_TIMEOUT: check_render.cjs did not finish within ${OVERALL_TIMEOUT_MS} ms. Closing the browser and local server.`;
  try { fs.writeSync(2, msg + '\n'); } catch (err) { console.error(msg); }
  shutdown().finally(() => process.exit(1));
}, OVERALL_TIMEOUT_MS);

(async () => {
  try {
    server = await startServer();
    const port = server.address().port;
    browser = await chromium.launch({
      headless: true,
      args: ['--no-sandbox', '--disable-dev-shm-usage', '--disable-background-timer-throttling'],
    });
    const page = await browser.newPage({ viewport: { width: 1080, height: 1920 }, deviceScaleFactor: 1 });
    page.on('pageerror', err => console.error('PAGE_ERROR=' + String((err && err.message) || err)));
    await page.goto(`http://127.0.0.1:${port}/index.html?render=1&bake=1`, { waitUntil: 'load', timeout: LOAD_TIMEOUT_MS });
    await waitForReady(page);
    const result = await page.evaluate(async () => {
      const dbg = window.__ENGINE_DEBUG;
      const F = dbg.film, safe = dbg.safe, W = dbg.width, H = dbg.height;
      const fps = Number(F.fps) || 30, duration = Number(F.duration) || 0;
      const times = new Set();
      for (let frame = 0; frame <= Math.ceil(duration * fps); frame++) times.add(Math.min(duration - 1e-4, frame / fps));
      // Dense samples around every header cut so a short overlap cannot hide between frames.
      F.layers.forEach(L => {
        if (L.type !== 'title') return;
        [L.in, L.out].forEach(boundary => {
          if (boundary === undefined) return;
          for (let step = -24; step <= 24; step++) {
            const t = boundary + step / 120;
            if (t >= 0 && t < duration) times.add(t);
          }
        });
      });
      const sortedTimes = [...times].sort((a, b) => a - b);
      const headerOverlaps = [];
      const boundsViolations = [];
      const eps = 0.75;
      for (const t of sortedTimes) {
        window.seek(t);
        const groups = new Map();
        for (let i = 0; i < F.layers.length; i++) {
          const L = F.layers[i], st = dbg.layerStates[i];
          if (L.type !== 'title') continue;
          if (t < (L.in || 0) || st.alpha <= 0.05) continue;
          const anchor = L.lon !== undefined ? `geo:${L.lon.toFixed(3)},${L.lat.toFixed(3)}`
            : `screen:${(L.x ?? 0.5).toFixed(3)},${(L.y ?? 0.4).toFixed(3)}`;
          if (!groups.has(anchor)) groups.set(anchor, []);
          groups.get(anchor).push({ text: L.text, index: i, alpha: +st.alpha.toFixed(3) });
        }
        for (const [anchor, active] of groups.entries()) {
          if (active.length > 1 && headerOverlaps.length < 8) {
            headerOverlaps.push({ t: +t.toFixed(3), anchor, active });
          }
        }
        for (let i = 0; i < F.layers.length; i++) {
          const L = F.layers[i], st = dbg.layerStates[i];
          if (L.type !== 'label') continue;
          const rect = dbg.labelRects.get(L);
          if (!rect || t < (L.in || 0) || st.alpha <= 0.001) continue;
          if (rect.x < safe.left - eps || rect.y < safe.top - eps ||
              rect.x + rect.w > safe.right + eps || rect.y + rect.h > safe.bottom + eps) {
            if (boundsViolations.length < 8) boundsViolations.push({
              kind: 'label', t: +t.toFixed(3), text: L.text, rect: {
                x: +rect.x.toFixed(1), y: +rect.y.toFixed(1), w: +rect.w.toFixed(1), h: +rect.h.toFixed(1) },
              safe,
            });
          }
        }
        const cap = dbg.lastCaptionRect;
        if (cap && (cap.x < safe.left - eps || cap.y < safe.top - eps ||
            cap.x + cap.w > safe.right + eps || cap.y + cap.h > safe.bottom + eps)) {
          if (boundsViolations.length < 8) boundsViolations.push({
            kind: 'caption', t: +t.toFixed(3), text: cap.text, rect: {
              x: +cap.x.toFixed(1), y: +cap.y.toFixed(1), w: +cap.w.toFixed(1), h: +cap.h.toFixed(1) }, safe,
          });
        }
      }
      // Caption cue boundaries must never cut a numbered/unit token.
      // A sentence-ending period (for example "and 1902.") is not a split token.
      const cues = (dbg.caps || []).map(c => String(c[2] || ''));
      const cueWords = cues.map(text => text.split(/\s+/).filter(Boolean));
      const tokenProblems = [];
      const unitWords = new Set(['%', 'km²', 'km2', 'km', 'mi', 'kg', 'm', 'cm', 'mm', 'percent']);
      cueWords.forEach((words, index) => {
        words.forEach(word => {
          // A glued tail such as ",060" or ".2" means a number was split.
          if (/^[,.]\d+$/.test(word)) {
            tokenProblems.push({ cue: index, text: cues[index], reason: 'split number fragment' });
          }
        });
        if (index + 1 >= cueWords.length || !words.length || !cueWords[index + 1].length) return;
        const last = words[words.length - 1];
        const first = cueWords[index + 1][0].replace(/^["'“‘(]+/, '');
        const firstCore = first.replace(/[.,;:!?]+$/, '');
        if ((/\d,$/.test(last) && /^\d/.test(first)) ||
            (/\d$/.test(last) && (/^\d{3}$/.test(firstCore) || unitWords.has(firstCore.toLowerCase())))) {
          tokenProblems.push({ cue: index, text: cues[index], next: cues[index + 1], reason: 'token split across cues' });
        }
        if ((/\d+\.$/.test(last) || /\d+\.\d$/.test(last)) && /^\d/.test(first)) {
          tokenProblems.push({ cue: index, text: cues[index], next: cues[index + 1], reason: 'split decimal across cues' });
        }
      });
      return {
        HEADER_RESET: { pass: headerOverlaps.length === 0, failures: headerOverlaps },
        SAFE_BOUNDS: { pass: boundsViolations.length === 0, failures: boundsViolations },
        TOKEN_ATOMICITY: { pass: tokenProblems.length === 0, failures: tokenProblems },
        sampled: sortedTimes.length,
      };
    });
    let failed = false;
    for (const name of ['HEADER_RESET', 'SAFE_BOUNDS', 'TOKEN_ATOMICITY']) {
      const check = result[name];
      console.log(`${name}=${check.pass ? 'PASS' : 'FAIL'}`);
      if (!check.pass) {
        failed = true;
        console.log(`${name}_DETAIL=` + JSON.stringify(check.failures));
      }
    }
    console.log(`FRAMES_SAMPLED=${result.sampled}`);
    if (failed) process.exitCode = 1;
  } finally {
    finished = true;
    clearTimeout(watchdog);
    await shutdown();
  }
})().catch(err => {
  console.error('CHECK_RENDER_FAILED: ' + String((err && err.stack) || err));
  process.exitCode = 1;
});
