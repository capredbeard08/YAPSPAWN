const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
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

function renderUrl(query) {
  return 'file://' + path.join(root, 'index.html') + '?render=1' + query;
}

function wire(page, label) {
  page.on('console', msg => {
    if (msg.type() === 'error') process.stderr.write(`[browser ${label}] ${msg.text()}\n`);
  });
  page.on('pageerror', err => process.stderr.write(`[browser error ${label}] ${err.message}\n`));
}

async function capturePng(page, t) {
  // Draw the frame and encode the canvas directly. This avoids a full
  // Playwright element screenshot per frame and keeps the PNG lossless.
  const base64 = await page.evaluate(t => new Promise((resolve, reject) => {
    window.seek(t);
    const canvas = document.getElementById('c');
    canvas.toBlob(blob => {
      if (!blob) { reject(new Error('canvas.toBlob returned no data')); return; }
      const reader = new FileReader();
      reader.onload = () => {
        const value = String(reader.result);
        resolve(value.slice(value.indexOf(',') + 1));
      };
      reader.onerror = () => reject(reader.error || new Error('read failed'));
      reader.readAsDataURL(blob);
    }, 'image/png');
  }), t);
  return Buffer.from(base64, 'base64');
}

(async () => {
  // clear outputs of a previous local run so the artifact matches this run
  fs.rmSync(video, { force: true });
  for (const name of fs.readdirSync(out)) {
    if (/^frame-.*\.png$/.test(name) || /^seg-.*\.mp4$/.test(name)) {
      fs.rmSync(path.join(out, name), { force: true });
    }
  }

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
  try {
    // ---- 1. load the engine once, bake (or reuse) the static map plate ----
    const browserStart = Date.now();
    const bakePage = await browser.newPage({ viewport: { width: 1080, height: 1920 }, deviceScaleFactor: 1 });
    wire(bakePage, 'bake');
    await bakePage.goto(renderUrl('&bake=1'), { waitUntil: 'load' });
    await bakePage.evaluate(() => window.READY);
    const filmInfo = await bakePage.evaluate(() => ({
      duration: window.DURATION,
      fps: window.FPS,
      size: window.SIZE,
      map: window.FILM.map || 'assets/earth.jpg',
    }));
    log('BROWSER_LAUNCHES=1');
    if (!filmInfo || !filmInfo.duration || !filmInfo.fps) {
      throw new Error('Engine did not expose a valid duration/fps');
    }
    const timing = timingInfo();
    const duration = timing ? timing.duration : filmInfo.duration;
    if (timing && Math.abs(timing.duration - filmInfo.duration) > 0.25) {
      log(`TIMING_NOTE=caption-timing ${timing.duration.toFixed(3)}s vs film ${filmInfo.duration.toFixed(3)}s`);
    }
    const fps = filmInfo.fps;
    const frames = Math.max(1, Math.ceil(duration * fps - 1e-6));
    log(`DURATION=${duration.toFixed(3)}`);
    log(`FPS=${fps}`);
    log(`FRAMES=${frames}`);
    log(`SIZE=${filmInfo.size.join('x')}`);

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
        viewport: { width: filmInfo.size[0], height: filmInfo.size[1] },
        deviceScaleFactor: 1,
      });
      wire(page, String(i));
      pages.push(page);
    }
    for (let i = 0; i < workers; i++) {
      if (i > 0) await pages[i].goto(renderUrl('&plate=' + plateUrl), { waitUntil: 'load' });
      else await bakePage.goto(renderUrl('&plate=' + plateUrl), { waitUntil: 'load' });
      await pages[i].evaluate(() => window.READY);
    }
    log(`PAGES_READY_SECONDS=${((Date.now() - browserStart) / 1000).toFixed(2)}`);

    // ---- 3. render frame ranges in parallel, each piped to its own ffmpeg ----
    const renderStart = Date.now();
    const segmentPaths = ranges.map((_, i) => path.join(out, `seg-${i}.mp4`));
    await Promise.all(ranges.map(async ([start, end], index) => {
      if (end <= start) return;
      const segment = segmentPaths[index];
      const ff = spawn('ffmpeg', [
        '-y', '-loglevel', 'error',
        '-f', 'image2pipe', '-vcodec', 'png', '-framerate', String(fps), '-i', 'pipe:0',
        '-an', '-c:v', 'libx264', '-preset', 'veryfast', '-crf', '20',
        '-pix_fmt', 'yuv420p', '-g', '60', '-threads', '1',
        '-movflags', '+faststart', segment,
      ], { stdio: ['pipe', 'inherit', 'inherit'] });
      const finished = new Promise((resolve, reject) => {
        ff.on('error', reject);
        ff.on('close', code => code === 0 ? resolve() : reject(new Error('ffmpeg exited with code ' + code)));
      });
      ff.stdin.on('error', () => {});
      const page = pages[index];
      const total = end - start;
      let lastReported = -1;
      for (let frame = start; frame < end; frame++) {
        let buffer;
        try {
          buffer = await capturePng(page, frame / fps);
        } catch (err) {
          throw new Error(`Frame ${frame} failed: ${err.message}`);
        }
        if (previewTargets.has(frame)) {
          fs.writeFileSync(path.join(out, 'frame-' + String(frame).padStart(4, '0') + '.png'), buffer);
        }
        if (!ff.stdin.write(buffer)) await new Promise(resolve => ff.stdin.once('drain', resolve));
        const done = frame - start + 1;
        const report = Math.floor((done / total) * 4);
        if (report !== lastReported) {
          lastReported = report;
          log(`WORKER ${index} ${Math.round((done / total) * 100)}% (${done}/${total})`);
        }
      }
      ff.stdin.end();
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
    await browser.close();
  }
})().catch(err => { console.error(err); process.exitCode = 1; });
