const fs = require('node:fs');
const path = require('node:path');
const {spawn} = require('node:child_process');
const {chromium} = require('playwright');

const root = __dirname;
const out = path.join(root, 'out');
fs.mkdirSync(out, {recursive:true});
const video = path.join(out, 'video.mp4');

(async () => {
  const browser = await chromium.launch({headless:true,args:['--no-sandbox','--disable-dev-shm-usage']});
  let ff;
  try {
    const page = await browser.newPage({viewport:{width:1080,height:1920},deviceScaleFactor:1});
    page.on('console', msg => { if (msg.type()==='error') process.stderr.write('[browser] '+msg.text()+'\\n'); });
    page.on('pageerror', err => process.stderr.write('[browser error] '+err.message+'\\n'));
    await page.goto('file://' + path.join(root,'index.html') + '?render=1', {waitUntil:'load'});
    await page.evaluate(() => window.READY);
    const {duration, frames, fps} = await page.evaluate(() => ({duration:window.DURATION,frames:Math.ceil(window.DURATION*window.FPS),fps:window.FPS}));
    if (!duration || !frames) throw new Error('Engine did not expose a valid duration/frame count');
    ff = spawn('ffmpeg', [
      '-y','-loglevel','error','-f','image2pipe','-vcodec','png','-framerate',String(fps),'-i','pipe:0',
      '-an','-c:v','libx264','-preset','veryfast','-crf','20','-pix_fmt','yuv420p','-movflags','+faststart',video
    ], {stdio:['pipe','inherit','inherit']});
    const finished = new Promise((resolve,reject) => {
      ff.on('error', reject);
      ff.on('close', code => code === 0 ? resolve() : reject(new Error('ffmpeg exited with code '+code)));
    });
    const canvas = page.locator('#c');
    for (let i=0; i<frames; i++) {
      const t = i / fps;
      await page.evaluate(t => window.seek(t), t);
      const png = await canvas.screenshot({type:'png'});
      if (!ff.stdin.write(png)) await new Promise(resolve => ff.stdin.once('drain', resolve));
      if (i===0 || i===Math.floor(frames/4) || i===Math.floor(frames/2) || i===Math.floor(frames*3/4)) {
        fs.writeFileSync(path.join(out, 'frame-'+String(i).padStart(4,'0')+'.png'), png);
      }
      if (i % 90 === 0) console.log('Rendered', i, '/', frames);
    }
    ff.stdin.end();
    await finished;
    console.log('VIDEO=' + video);
    console.log('DURATION=' + duration);
  } finally {
    if (ff && ff.exitCode === null) ff.kill('SIGTERM');
    await browser.close();
  }
})().catch(err => { console.error(err); process.exitCode=1; });
