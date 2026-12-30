/* Render-level regression checks for Engine 2.
   Runs against the real browser engine, the built film.js and the aligned captions.js.

   HEADER_RESET   no two hook/header text layers are active (alpha > 0.05) on one
                  anchor at the same time (all frames plus every cut window).
   SAFE_BOUNDS    every active map callout and every caption stays inside the
                  Shorts UI safe area (zero clipping).
   TOKEN_ATOMICITY  caption cues do not split numbers with commas, decimals,
                  percentages or number+unit phrases.
*/
const fs = require('node:fs');
const path = require('node:path');
const http = require('node:http');
const { chromium } = require('playwright');

const root = __dirname;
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
    server.listen(0, '127.0.0.1', () => resolve(server.address().port));
  });
}

(async () => {
  const port = await startServer();
  const browser = await chromium.launch({
    headless: true,
    args: ['--no-sandbox', '--disable-dev-shm-usage', '--disable-background-timer-throttling'],
  });
  try {
    const page = await browser.newPage({ viewport: { width: 1080, height: 1920 }, deviceScaleFactor: 1 });
    await page.goto(`http://127.0.0.1:${port}/index.html?render=1&bake=1`, { waitUntil: 'load' });
    await page.waitForFunction(() => window.READY && window.FILM && window.__ENGINE_DEBUG, null, { timeout: 120000 });
    await page.evaluate(() => window.READY);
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
      const cues = (dbg.caps || []).map(c => String(c[2] || ''));
      const tokenProblems = [];
      const numUnit = /(?:^|\s)(\d{1,3}(?:,\d{3})+(?:\.\d+)?|\d+(?:\.\d+)?)\s*(%|km²|km2|km|mi|kg|m|cm|mm)?(?=\s|$|[.,;:!?])/gi;
      cues.forEach((text, index) => {
        const words = text.split(/\s+/).filter(Boolean);
        words.forEach(word => {
          if (/^\d+[,.]$/.test(word) || /^[,.]\d+$/.test(word)) {
            tokenProblems.push({ cue: index, text, reason: 'split number fragment' });
          }
          if (/^\d+%?$/.test(word) && index + 1 < cues.length) {
            const nextFirst = (cues[index + 1].split(/\s+/)[0] || '');
            if (/^(\d{3}|%)/.test(nextFirst)) tokenProblems.push({ cue: index, text, next: cues[index + 1], reason: 'number split across cues' });
          }
          if (/^(?:%|km²|km2|km|mi|kg|cm|mm)$/i.test(word)) {
            const prevText = index > 0 ? cues[index - 1] : '';
            const prevLast = prevText.split(/\s+/).filter(Boolean).pop() || '';
            if (/\d$/.test(prevLast)) tokenProblems.push({ cue: index, text, previous: prevText, reason: 'unit split across cues' });
          }
          const match = word.match(/(\d{1,3}(?:,\d{3})+|\d+\.\d)(?![0-9])/);
          if (match && /(^|[,.])\d+[,.]$/.test(word)) tokenProblems.push({ cue: index, text, reason: 'broken decimal or comma number' });
        });
        void numUnit;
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
    await browser.close();
  }
})().catch(err => { console.error(err); process.exitCode = 1; });
