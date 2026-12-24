const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const http = require('node:http');
const { spawn } = require('node:child_process');
const { chromium } = require('playwright');

const root = __dirname;
const out = path.join(root, 'out');
fs.mkdirSync(out, { recursive: true });
const video = path.join(out, 'video.mp4');
const platePath = path.join(out, 'map-plate.webp');
const mapSource = path.join(root, 'assets', 'earth.jpg');
const startedAt = Date.now();

const log = (...args) => console.log(...args);
const stamp = (label, t0) => log(`${label}=${((Date.now() - t0) / 1000).toFixed(2)}`);

function run(cmd, args) {
  return new Promise((resolve, reject) => {
    const child = spawn(cmd, args, { stdio: 'inherit' });
    child.on('error', reject);
    child.on('close', code => code === 0 ? resolve() : reject(new Error(`${cmd} exited with code ${code}`)));
  });
}

function timingInfo() {
  try {
    const timing = JSON.parse(fs.readFileSync(path.join(out, 'caption-timing.json'), 'utf8'));
    const duration = Number(timing.duration);
    return Number.isFinite(duration) && duration > 0 ? { duration } : null;
  } catch (err) { return null; }
}

function cliValue(flag) {
  const i = process.argv.indexOf(flag);
  return i >= 0 && i + 1 < process.argv.length ? process.argv[i + 1] : null;
}

/* ---------- local server: static files + raw frame pipe + preview images ---------- */
const MIME = {
  '.html': 'text/html; charset=utf-8',
  '.js': 'text/javascript; charset=utf-8',
  '.mjs': 'text/javascript; charset=utf-8',
  '.json': 'application/json; charset=utf-8',
  '.css': 'text/css; charset=utf-8',
  '.jpg': 'image/jpeg',
  '.jpeg': 'image/jpeg',
  '.png': 'image/png',
  '.webp': 'image/webp',
  '.svg': 'image/svg+xml',
  '.woff2': 'font/woff2',
  '.ttf': 'font/ttf',
};
let server = null;
let serverPort = 0;
let rawFrameBytes = 0;
const workerInputs = new Map();

function startServer() {
  return new Promise((resolve, reject) => {
    server = http.createServer((req, res) => {
      const url = new URL(req.url, 'http://127.0.0.1');
      const pathname = decodeURIComponent(url.pathname);

      // Raw RGBA frame from a worker page -> that worker's long-lived ffmpeg stdin.
      if (req.method === 'POST' && pathname === '/frame') {
        const worker = Number(url.searchParams.get('w'));
        const entry = workerInputs.get(worker);
        if (!entry) {
          res.writeHead(409, { 'Content-Type': 'text/plain' });
          res.end('no ffmpeg input for worker ' + worker);
          req.resume();
          return;
        }
        const declared = Number(req.headers['content-length'] || 0);
        if (declared && declared !== rawFrameBytes) {
          res.writeHead(400, { 'Content-Type': 'text/plain' });
          res.end(`bad frame size ${declared}, expected ${rawFrameBytes}`);
          req.resume();
          return;
        }
        let count = 0;
        let failed = false;
        req.on('data', chunk => {
          if (failed) return;
          count += chunk.length;
          if (!entry.stdin.write(chunk)) {
            req.pause();
            entry.stdin.once('drain', () => { if (!failed) req.resume(); });
          }
        });
        req.on('end', () => {
          if (failed) return;
          if (count !== rawFrameBytes) {
            res.writeHead(400, { 'Content-Type': 'text/plain' });
            res.end(`short frame ${count}, expected ${rawFrameBytes}`);
            return;
          }
          res.writeHead(200, { 'Content-Type': 'text/plain' });
          res.end('ok');
        });
        req.on('error', err => {
          failed = true;
          res.writeHead(500, { 'Content-Type': 'text/plain' });
          res.end(String(err.message));
        });
        return;
      }

      // Preview PNGs for the artifact (only four frames per run).
      if (req.method === 'POST' && pathname === '/preview') {
        const name = url.searchParams.get('name') || '';
        if (!/^frame-\d{4,6}\.png$/.test(name)) {
          res.writeHead(400, { 'Content-Type': 'text/plain' });
          res.end('bad preview name');
          req.resume();
          return;
        }
        const chunks = [];
        req.on('data', chunk => chunks.push(chunk));
        req.on('end', () => {
          try {
            fs.writeFileSync(path.join(out, name), Buffer.concat(chunks));
            res.writeHead(200, { 'Content-Type': 'text/plain' });
            res.end('ok');
          } catch (err) {
            res.writeHead(500, { 'Content-Type': 'text/plain' });
            res.end(String(err.message));
          }
        });
        req.on('error', () => {
          res.writeHead(500, { 'Content-Type': 'text/plain' });
          res.end('preview error');
        });
        return;
      }

      if (req.method !== 'GET' && req.method !== 'HEAD') {
        res.writeHead(405, { 'Content-Type': 'text/plain' });
        res.end('method not allowed');
        return;
      }
      const rel = pathname === '/' ? '/index.html' : pathname;
      const filePath = path.resolve(root, '.' + rel);
      if (filePath !== root && !filePath.startsWith(root + path.sep)) {
        res.writeHead(403, { 'Content-Type': 'text/plain' });
        res.end('forbidden');
        return;
      }
      fs.stat(filePath, (err, stat) => {
        if (err || !stat.isFile()) {
          res.writeHead(404, { 'Content-Type': 'text/plain' });
          res.end('not found');
          return;
        }
        const ext = path.extname(filePath).toLowerCase();
        res.writeHead(200, {
          'Content-Type': MIME[ext] || 'application/octet-stream',
          'Content-Length': stat.size,
          'Cache-Control': 'no-store',
        });
        if (req.method === 'HEAD') { res.end(); return; }
        fs.createReadStream(filePath).pipe(res);
      });
    });
    server.on('error', reject);
    server.listen(0, '127.0.0.1', () => {
      serverPort = server.address().port;
      resolve(serverPort);
    });
  });
}

function renderUrl(query) {
  return `http://127.0.0.1:${serverPort}/index.html?render=1${query}`;
}

function wire(page, label) {
  page.on('console', msg => {
    if (msg.type() === 'error') process.stderr.write(`[browser ${label}] ${msg.text()}\n`);
  });
  page.on('pageerror', err => process.stderr.write(`[browser error ${label}] ${err.message}\n`));
}

async function captureFrame(page, t, worker, frame, previewName) {
  // Draw one frame, read raw RGBA pixels from the canvas, and POST them straight into the
  // worker's ffmpeg stdin. No PNG encode for video frames and no per-frame process start.
  await page.evaluate(async ({ t, w, f, preview }) => {
    window.seek(t);
    const canvas = document.getElementById('c');
    const ctx = canvas.getContext('2d');
    const img = ctx.getImageData(0, 0, canvas.width, canvas.height);
    // A Blob body transfers raw bytes much faster than a bare typed array in Chromium.
    const body = new Blob([img.data.buffer], { type: 'application/octet-stream' });
    const res = await fetch('/frame?w=' + w + '&f=' + f, { method: 'POST', body });
    if (!res.ok) throw new Error('frame POST failed: ' + res.status + ' ' + (await res.text()));
    if (preview) {
      const blob = await new Promise((resolve, reject) => {
        canvas.toBlob(b => b ? resolve(b) : reject(new Error('canvas.toBlob returned no data')), 'image/png');
      });
      const pr = await fetch('/preview?name=' + encodeURIComponent(preview), { method: 'POST', body: blob });
      if (!pr.ok) throw new Error('preview POST failed: ' + pr.status);
    }
  }, { t, w: worker, f: frame, preview: previewName || '' });
}

(async () => {
  // clear outputs of a previous local run so the artifact matches this run
  fs.rmSync(video, { force: true });
  for (const name of fs.readdirSync(out)) {
    if (/^frame-.*\.png$/.test(name) || /^seg-.*\.mp4$/.test(name)) {
      fs.rmSync(path.join(out, name), { force: true });
    }
  }

  await startServer();
  log(`CAPTURE_MODE=raw-rgba-ffmpeg`);
  log(`LOCAL_SERVER_PORT=${serverPort}`);

  const browser = await chromium.launch({
    headless: true,
    args: [
      '--no-sandbox',
      '--disable-dev-shm-usage',
      '--allow-file-access-from-files',
      '--disable-background-timer-throttling',
      '--disable-renderer-backgrounding',
    ],
  });
  let pages = [];
  const ffmpegs = [];
  try {
    // ---- 1. load the engine once, bake (or reuse) the static map plate ----
    const browserStart = Date.now();
    const bakePage = await browser.newPage({ viewport: { width: 1080, height: 1920 }, deviceScaleFactor: 1 });
    wire(bakePage, 'bake');
    await bakePage.goto(renderUrl('&bake=1'), { waitUntil: 'load' });
    await bakePage.waitForFunction(() => window.READY && window.FILM);
    await bakePage.evaluate(() => window.READY);
    const filmInfo = await bakePage.evaluate(() => ({
      duration: window.DURATION,
      fps: window.FPS,
      size: window.SIZE,
      map: window.FILM.map || 'assets/earth.jpg',
      gsap: Boolean(window.gsap && window.gsap.version),
      gsapVersion: window.gsap ? window.gsap.version : null,
      timelinePaused: window.TIMELINE ? window.TIMELINE.paused() : null,
    }));
    log('BROWSER_LAUNCHES=1');
    if (!filmInfo || !filmInfo.duration || !filmInfo.fps) {
      throw new Error('Engine did not expose a valid duration/fps');
    }
    if (!filmInfo.gsap || !filmInfo.timelinePaused) {
      throw new Error('GSAP timeline is missing or not paused');
    }
    log(`GSAP_VERSION=${filmInfo.gsapVersion}`);
    log(`TIMELINE_PAUSED=${filmInfo.timelinePaused}`);
    const timing = timingInfo();
    const duration = timing ? timing.duration : filmInfo.duration;
    if (timing && Math.abs(timing.duration - filmInfo.duration) > 0.25) {
      log(`TIMING_NOTE=caption-timing ${timing.duration.toFixed(3)}s vs film ${filmInfo.duration.toFixed(3)}s`);
    }

    // fps parameter: RENDER_FPS=60 npm run render, or npm run render -- --fps 60
    const fpsRaw = process.env.RENDER_FPS !== undefined && process.env.RENDER_FPS !== ''
      ? process.env.RENDER_FPS : cliValue('--fps');
    let fps = Number(filmInfo.fps) || 30;
    if (fpsRaw !== null && fpsRaw !== undefined) {
      const v = Number(fpsRaw);
      if (!Number.isFinite(v) || v <= 0 || v > 120) throw new Error('Invalid fps: ' + fpsRaw);
      fps = v;
      log(`FPS_OVERRIDE=${fps}`);
    }
    const [width, height] = filmInfo.size;
    const frames = Math.max(1, Math.ceil(duration * fps - 1e-6));
    rawFrameBytes = width * height * 4;
    log(`DURATION=${duration.toFixed(3)}`);
    log(`FPS=${fps}`);
    log(`FRAMES=${frames}`);
    log(`SIZE=${width}x${height}`);
    log(`FRAME_BYTES=${rawFrameBytes}`);

    const defaultMap = filmInfo.map === 'assets/earth.jpg';
    const srcMtime = fs.existsSync(mapSource) ? fs.statSync(mapSource).mtimeMs : 0;
    let plateCache = 'MISS';
    if (defaultMap && fs.existsSync(platePath) &&
        fs.statSync(platePath).size > 1000 && fs.statSync(platePath).mtimeMs >= srcMtime) {
      plateCache = 'HIT';
    }
    if (plateCache === 'HIT') {
      log('PLATE_BAKE_SECONDS=0.00 (cached)');
    } else {
      const bakeStart = Date.now();
      const dataUrl = await bakePage.evaluate(() => window.BAKE_PLATE());
      if (!dataUrl || !dataUrl.startsWith('data:image/')) throw new Error('Map plate bake returned no image');
      fs.writeFileSync(platePath, Buffer.from(dataUrl.slice(dataUrl.indexOf(',') + 1), 'base64'));
      stamp('PLATE_BAKE_SECONDS', bakeStart);
      log(`PLATE_BYTES=${fs.statSync(platePath).size}`);
    }
    log(`PLATE_CACHE=${plateCache}`);
    const plateUrl = 'out/' + path.basename(platePath);

    // ---- 2. prepare one reusable page per worker ----
    const cpuCount = typeof os.availableParallelism === 'function' ? os.availableParallelism() : os.cpus().length;
    let workers = parseInt(process.env.RENDER_WORKERS || '0', 10);
    if (!Number.isFinite(workers) || workers < 1) workers = Math.min(4, Math.max(1, cpuCount || 1));
    workers = Math.max(1, Math.min(workers, frames, 8));
    log(`WORKERS=${workers}`);

    const ranges = [];
    const base = Math.floor(frames / workers), extra = frames % workers;
    let cursor = 0;
    for (let i = 0; i < workers; i++) {
      const count = base + (i < extra ? 1 : 0);
      ranges.push([cursor, cursor + count]);
      cursor += count;
    }
    const previewTargets = new Set([
      0,
      Math.floor(frames / 4),
      Math.floor(frames / 2),
      Math.floor((frames * 3) / 4),
    ]);

    pages = [bakePage];
    for (let i = 1; i < workers; i++) {
      const page = await browser.newPage({
        viewport: { width, height },
        deviceScaleFactor: 1,
      });
      wire(page, String(i));
      pages.push(page);
    }
    for (let i = 0; i < workers; i++) {
      const page = i === 0 ? bakePage : pages[i];
      await page.goto(renderUrl('&plate=' + plateUrl), { waitUntil: 'load' });
      await page.waitForFunction(() => window.READY && window.FILM);
      await page.evaluate(() => window.READY);
    }
    log(`PAGES_READY_SECONDS=${((Date.now() - browserStart) / 1000).toFixed(2)}`);

    // ---- 3. render frame ranges in parallel: page -> raw RGBA -> worker ffmpeg stdin ----
    const renderStart = Date.now();
    const segmentPaths = ranges.map((_, i) => path.join(out, `seg-${i}.mp4`));
    await Promise.all(ranges.map(async ([start, end], index) => {
      if (end <= start) return;
      const segment = segmentPaths[index];
      const ff = spawn('ffmpeg', [
        '-y', '-loglevel', 'error',
        '-f', 'rawvideo', '-pix_fmt', 'rgba', '-s', `${width}x${height}`,
        '-framerate', String(fps), '-i', 'pipe:0',
        '-an', '-c:v', 'libx264', '-preset', 'veryfast', '-crf', '20',
        '-pix_fmt', 'yuv420p', '-g', '60', '-threads', '1',
        '-movflags', '+faststart', segment,
      ], { stdio: ['pipe', 'inherit', 'inherit'] });
      ffmpegs.push(ff);
      const finished = new Promise((resolve, reject) => {
        ff.on('error', reject);
        ff.on('close', code => code === 0 ? resolve() : reject(new Error('ffmpeg exited with code ' + code)));
      });
      ff.stdin.on('error', () => { });
      workerInputs.set(index, { stdin: ff.stdin });
      const page = pages[index];
      const total = end - start;
      let lastReported = -1;
      for (let frame = start; frame < end; frame++) {
        const previewName = previewTargets.has(frame)
          ? 'frame-' + String(frame).padStart(4, '0') + '.png' : '';
        try {
          await captureFrame(page, frame / fps, index, frame, previewName);
        } catch (err) {
          throw new Error(`Frame ${frame} failed: ${err.message}`);
        }
        const done = frame - start + 1;
        const report = Math.floor((done / total) * 4);
        if (report !== lastReported) {
          lastReported = report;
          log(`WORKER ${index} ${Math.round((done / total) * 100)}% (${done}/${total})`);
        }
      }
      ff.stdin.end();
      workerInputs.delete(index);
      await finished;
      log(`WORKER ${index} DONE frames=${start}-${end - 1}`);
    }));
    stamp('RENDER_SECONDS', renderStart);

    // ---- 4. join segments without re-encoding ----
    if (segmentPaths.length === 1) {
      fs.renameSync(segmentPaths[0], video);
    } else {
      const listPath = path.join(out, 'segments.txt');
      fs.writeFileSync(listPath, segmentPaths.map(p => `file '${p.replace(/\\/g, '/').replace(/'/g, "'\\''")}'`).join('\n') + '\n');
      await run('ffmpeg', ['-y', '-loglevel', 'error', '-f', 'concat', '-safe', '0', '-i', listPath, '-c', 'copy', '-movflags', '+faststart', video]);
      for (const segment of segmentPaths) fs.rmSync(segment, { force: true });
      fs.rmSync(listPath, { force: true });
    }
    if (!fs.existsSync(video) || fs.statSync(video).size === 0) throw new Error('Video output is missing');
    stamp('TOTAL_SECONDS', startedAt);
    log('VIDEO=' + video);
    log('DURATION=' + duration.toFixed(3));
    log('FRAMES=' + frames);
  } finally {
    for (const ff of ffmpegs) {
      try {
        if (ff.stdin && !ff.stdin.destroyed) ff.stdin.destroy();
        if (ff.exitCode === null && ff.signalCode === null) ff.kill('SIGKILL');
      } catch (err) { /* ignore cleanup errors */ }
    }
    try { await browser.close(); } catch (err) { /* ignore close errors */ }
    if (server) {
      await new Promise(resolve => {
        server.close(resolve);
        if (typeof server.closeAllConnections === 'function') server.closeAllConnections();
      });
    }
  }
})().catch(err => { console.error(err); process.exitCode = 1; });
