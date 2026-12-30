/* Map explainer engine. Every frame is a pure function of time: window.seek(t) draws frame t.
   The film is one paused GSAP timeline.  Rendering never plays the timeline or reads a clock;
   each frame calls timeline.seek(t) and then draws.
   The static map plate (colour grade, sea/land contrast, relief and coast light) is baked once
   per run and then drawn from one decoded image.  Borders, graticule and labels stay vector so
   they are sharp at video resolution.  All randomness is seeded. */
import { gsap } from 'gsap';
import CustomEase from 'gsap/CustomEase';
import MotionPathPlugin from 'gsap/MotionPathPlugin';
import TextPlugin from 'gsap/TextPlugin';
import ScrambleTextPlugin from 'gsap/ScrambleTextPlugin';
import DrawSVGPlugin from 'gsap/DrawSVGPlugin';
import EasePack from 'gsap/EasePack';
import CustomBounce from 'gsap/CustomBounce';

/* Deterministic PRNG for GSAP internals that call Math.random (ScrambleText character sets).
   The film's own random shapes use the fixed seeded rnd() below. */
let __seed = 0x9e3779b9;
Math.random = () => {
  __seed = (__seed + 0x6D2B79F5) | 0;
  let z = __seed;
  z = Math.imul(z ^ (z >>> 15), z | 1);
  z ^= z + Math.imul(z ^ (z >>> 7), z | 61);
  return ((z ^ (z >>> 14)) >>> 0) / 4294967296;
};

window.gsap = gsap;
gsap.registerPlugin(CustomEase);
gsap.registerPlugin(EasePack);
gsap.registerPlugin(CustomBounce);
gsap.registerPlugin(MotionPathPlugin);
gsap.registerPlugin(TextPlugin);
gsap.registerPlugin(ScrambleTextPlugin);
gsap.registerPlugin(DrawSVGPlugin);

CustomEase.create('filmCam', 'M0,0 C0.65,0 0.35,1 1,1');
CustomEase.create('filmWhip', 'M0,0 C0.82,0 0.18,1 1,1');
CustomEase.create('filmDraw', 'M0,0 C0.3,0 0.3,1 1,1');
CustomEase.create('filmReveal', 'M0,0 C0.16,1 0.3,1 1,1');
CustomEase.create('plumeGlide', 'M0,0 C0.45,0 0.2,1 1,1');
CustomEase.create('overlayIn', 'M0,0 C0.22,1 0.36,1 1,1');
CustomBounce.create('iconPop', { strength: 0.65, endAtStart: false, squash: 2 });

const easePlumeGrow = EasePack.ExpoScaleEase.config(0.35, 1, 'power2.out');
const easeCounter = EasePack.SlowMo.config(0.68, 0.72);

(function () {
  const F = window.FILM, [W, H] = F.size || [1080, 1920], FPS = F.fps || 30;
  const cv = document.getElementById('c'), g = cv.getContext('2d', { alpha: false, willReadFrequently: true });
  cv.width = W; cv.height = H;
  const S = W / 1080;
  const clamp = (x, a = 0, b = 1) => Math.min(b, Math.max(a, x));
  const lerp = (a, b, u) => a + (b - a) * u;
  const rnd = s => { const x = Math.sin(s * 127.1 + 311.7) * 43758.5453; return x - Math.floor(x); };
  const FONT = '"Inter","Helvetica Neue",Helvetica,Arial,sans-serif';
  const EMOJI = '"Apple Color Emoji","Segoe UI Emoji","Noto Color Emoji",sans-serif';
  // Shorts UI safe area (pixels).  Callouts and captions must stay inside it.
  const SAFE = F.safeArea || {
    left: Math.round(W * 0.067), right: Math.round(W * (1 - 0.067)),
    top: Math.round(H * 0.09), bottom: Math.round(H * (1 - 0.22)),
  };
  const rgba = (hex, a) => { const n = parseInt(hex.slice(1), 16); return `rgba(${n >> 16 & 255},${n >> 8 & 255},${n & 255},${a})`; };

  /* ---------- camera: one tweened camera object with CustomEase ---------- */
  const camKeys = F.camera.slice().sort((a, b) => a.t - b.t);
  const camState = {
    lon: camKeys[0]?.lon ?? 0,
    lat: camKeys[0]?.lat ?? 0,
    span: camKeys[0]?.span ?? 120,
    rot: camKeys[0]?.rot ?? 0,
  };
  function camAt(t) {
    // the camera never rests: a slow deterministic drift on top of the keyframes
    const span = camState.span;
    // Opening punch: an extra fast zoom-in and tilt during the first 1.35s
    // so frame 1 is never a flat, zoomed-out satellite plate.
    const openEase = 1 - Math.pow(1 - clamp(t / 1.35), 3);
    const openKick = 1 + .10 * (1 - openEase);
    const openTilt = (F.openRot ?? -2.0) * (1 - openEase);
    return {
      lon: camState.lon + span * .004 * Math.sin(t * .31),
      lat: camState.lat + span * .003 * Math.sin(t * .23 + 1.3),
      span: span * openKick * (1 + .014 * Math.sin(t * .19 + .5)),
      rot: (camState.rot + .35 * Math.sin(t * .17) + openTilt) * Math.PI / 180,
    };
  }
  let C = null;
  function P(lon, lat) {                                   // lon/lat -> screen px
    while (lon - C.lon > 180) lon -= 360; while (lon - C.lon < -180) lon += 360;
    const k = W / C.span, x = (lon - C.lon) * k, y = -(lat - C.lat) * k, c = Math.cos(C.rot), s = Math.sin(C.rot);
    return [W / 2 + x * c - y * s, H / 2 + x * s + y * c];
  }
  const DEG = () => W / C.span;                            // px per degree

  /* ---------- static map plate ---------- */
  const PAD_LAT = 20;                                      // baked padding above/below the poles, degrees
  const params = new URLSearchParams(location.search);
  const BAKE_MODE = params.has('bake');
  const plateParam = params.get('plate') || F.plate || '';
  let plate = null;                                        // decoded Image or baked canvas
  let baseImg = null;
  function loadImage(src) {
    return new Promise((resolve, reject) => {
      const img = new Image();
      img.onload = () => resolve(img);
      img.onerror = () => reject(new Error('image failed to load: ' + src));
      img.src = src;
    });
  }
  function bakePlate(base) {
    const SW = base.naturalWidth || base.width, SH = base.naturalHeight || base.height;
    const tex = document.createElement('canvas'); tex.width = SW; tex.height = SH;
    const tx = tex.getContext('2d', { willReadFrequently: true });
    tx.drawImage(base, 0, 0, SW, SH);
    let data = null;
    try {
      data = tx.getImageData(0, 0, SW, SH);
    } catch (err) {
      // file:// textures can taint a canvas; keep the base map usable.
      console.warn('plate bake skipped:', err.message);
      const fallback = document.createElement('canvas');
      fallback.width = SW; fallback.height = SH;
      fallback.getContext('2d').drawImage(base, 0, 0, SW, SH);
      return fallback;
    }
    const px = data.data, n = SW * SH;
    const lum = new Float32Array(n);
    for (let i = 0, p = 0; i < n; i++, p += 4) {
      lum[i] = 0.2126 * px[p] + 0.7152 * px[p + 1] + 0.0722 * px[p + 2];
    }
    for (let y = 0; y < SH; y++) {
      const row = y * SW;
      const latN = 1 - Math.abs((y / (SH - 1)) * 2 - 1);   // 0 at poles, 1 at equator
      for (let x = 0; x < SW; x++) {
        const i = row + x, p = i * 4;
        const r = px[p], gc = px[p + 1], b = px[p + 2], l = lum[i];
        // Blue Marble ocean is near-black (luma about 5); land starts around 24.
        const ocean = clamp((22 - l) / 10);
        const t = clamp(l / 28, 0, 1);
        const seaR = lerp(5, 16, t) + 1.5 * latN;
        const seaG = lerp(20, 48, t) + 3 * latN;
        const seaB = lerp(34, 62, t) + 4 * latN;
        let lr = l, lg = l, lb = l;
        if (ocean < 1) {
          // land: a little more contrast, saturation and warmth, then relief shading
          lr = l + (r - l) * 1.24; lg = l + (gc - l) * 1.24; lb = l + (b - l) * 1.24;
          lr = (lr - 118) * 1.10 + 118 + 5;
          lg = (lg - 118) * 1.10 + 118 + 2;
          lb = (lb - 118) * 1.10 + 118 - 2;
          const xm = x > 0 ? lum[i - 1] : l, xp = x < SW - 1 ? lum[i + 1] : l;
          const ym = y > 0 ? lum[i - SW] : l, yp = y < SH - 1 ? lum[i + SW] : l;
          const xs = x > 2 ? lum[i - 2] : l, xq = x < SW - 3 ? lum[i + 2] : l;
          const ys = y > 2 ? lum[i - SW * 2] : l, yq = y < SH - 3 ? lum[i + SW * 2] : l;
          const fine = ((l - xm) + (l - ym)) * .48;
          const coarse = ((l - xs) + (l - ys)) * .18 + ((xp - xq) + (yp - yq)) * .12;
          const shade = clamp(fine + coarse, -26, 26);
          lr += shade; lg += shade; lb += shade * .92;
        }
        px[p] = clamp(seaR + (lr - seaR) * (1 - ocean), 0, 255);
        px[p + 1] = clamp(seaG + (lg - seaG) * (1 - ocean), 0, 255);
        px[p + 2] = clamp(seaB + (lb - seaB) * (1 - ocean), 0, 255);
      }
    }
    tx.putImageData(data, 0, 0);

    // soft coastal light: blurred land mask tinted cool and screened over the plate
    try {
      const mw = Math.max(64, Math.round(SW / 8)), mh = Math.max(32, Math.round(SH / 8));
      const mask = document.createElement('canvas'); mask.width = mw; mask.height = mh;
      const mx = mask.getContext('2d');
      const md = mx.createImageData(mw, mh);
      for (let y = 0; y < mh; y++) {
        const sy = Math.min(SH - 1, Math.round(y * SH / mh));
        for (let x = 0; x < mw; x++) {
          const sx = Math.min(SW - 1, Math.round(x * SW / mw));
          const i = sy * SW + sx, l = lum[i];
          const p = (y * mw + x) * 4;
          const o = clamp((22 - l) / 10);
          md.data[p] = 99; md.data[p + 1] = 210; md.data[p + 2] = 232;
          md.data[p + 3] = Math.round(255 * (1 - o));
        }
      }
      mx.putImageData(md, 0, 0);
      const blurred = document.createElement('canvas'); blurred.width = mw; blurred.height = mh;
      const bx = blurred.getContext('2d');
      bx.filter = `blur(${Math.max(2, Math.round(mw / 260))}px)`;
      bx.drawImage(mask, 0, 0);
      tx.save();
      tx.globalCompositeOperation = 'screen';
      tx.globalAlpha = 0.20;
      tx.drawImage(blurred, 0, 0, SW, SH);
      tx.restore();
    } catch (err) { /* coast glow is optional */ }

    // polar padding: stretch the top and bottom rows so the plate never ends in a hard edge
    const padH = Math.round(SH * PAD_LAT / 180);
    const out = document.createElement('canvas'); out.width = SW; out.height = SH + 2 * padH;
    const ox = out.getContext('2d');
    ox.drawImage(tex, 0, 0, SW, 1, 0, 0, SW, padH);
    ox.drawImage(tex, 0, SH - 1, SW, 1, 0, padH + SH, SW, padH);
    ox.drawImage(tex, 0, padH);
    return out;
  }
  async function initMap() {
    if (BAKE_MODE) {
      try { baseImg = await loadImage(F.map || 'assets/earth.jpg'); } catch (err) { console.error(err); }
      plate = baseImg;
      return;
    }
    if (plateParam) {
      try { plate = await loadImage(plateParam); return; }
      catch (err) { console.warn('baked plate not found, baking in page'); }
    }
    try {
      baseImg = await loadImage(F.map || 'assets/earth.jpg');
      plate = bakePlate(baseImg);
    } catch (err) {
      console.error('map image failed to load');
      plate = null;
    }
  }
  window.BAKE_PLATE = async function () {
    if (!baseImg) baseImg = await loadImage(F.map || 'assets/earth.jpg');
    const baked = bakePlate(baseImg);
    return baked.toDataURL('image/webp', 0.94);
  };

  /* ---------- vector borders and graticule (sharp at any zoom) ---------- */
  let borderPath = null;
  function buildBorders() {
    if (borderPath || !window.COUNTRIES) return;
    borderPath = new Path2D();
    const seen = new Set();
    for (const name of Object.keys(window.COUNTRIES)) {
      const rings = window.COUNTRIES[name];
      if (!rings || seen.has(rings)) continue;
      seen.add(rings);
      for (const ring of rings) {
        if (!ring || ring.length < 2) continue;
        ring.forEach((p, i) => i ? borderPath.lineTo(p[0], p[1]) : borderPath.moveTo(p[0], p[1]));
        borderPath.closePath();
      }
    }
  }
  function worldTransform() {
    const k = DEG();
    g.translate(W / 2, H / 2);
    g.rotate(C.rot);
    g.scale(k, -k);
    g.translate(-C.lon, -C.lat);
  }
  function visibleWraps() {
    const half = C.span / 2 + 12;
    const wraps = [];
    for (const o of [-360, 0, 360]) {
      if (o + 180 > C.lon - half - 20 && o - 180 < C.lon + half + 20) wraps.push(o);
    }
    return wraps;
  }
  function drawGraticule(progress = 1) {
    const p = clamp(progress);
    if (p <= 0) return;
    const step = C.span < 24 ? 2 : C.span < 48 ? 5 : C.span < 96 ? 10 : C.span < 200 ? 15 : 30;
    const k = DEG(), halfLon = C.span * .62, halfLat = (C.span * H / W) * .62;
    const lon0 = Math.floor((C.lon - halfLon) / step) * step, lon1 = Math.ceil((C.lon + halfLon) / step) * step;
    const lat0 = Math.max(-89, Math.floor((C.lat - halfLat) / step) * step);
    const lat1 = Math.min(89, Math.ceil((C.lat + halfLat) / step) * step);
    g.save();
    worldTransform();
    // Canvas Path2D is not SVG, so DrawSVGPlugin cannot stroke it; a progress tween drives
    // a geographic sweep that draws the graticule on from west to east.
    const sweepLon = (C.lon - halfLon * 1.15);
    g.beginPath();
    g.rect(sweepLon, C.lat - halfLat * 1.25, Math.max(1e-4, halfLon * 2.3 * p), halfLat * 2.5);
    g.clip();
    g.lineWidth = 1.05 / k;
    g.lineCap = 'butt';
    const wrapLon = lon => ((lon - C.lon + 540) % 360) - 180 + C.lon;
    for (let lon = lon0; lon <= lon1; lon += step) {
      const major = Math.abs(((lon % 30) + 30) % 30) < 1e-6;
      const wx = wrapLon(lon);
      g.strokeStyle = `rgba(188,224,236,${(major ? .21 : .105) * p})`;
      g.beginPath(); g.moveTo(wx, lat0); g.lineTo(wx, lat1); g.stroke();
    }
    for (let lat = lat0; lat <= lat1; lat += step) {
      const major = lat === 0 || Math.abs(((lat % 30) + 30) % 30) < 1e-6;
      g.strokeStyle = `rgba(188,224,236,${(major ? .23 : .10) * p})`;
      g.beginPath(); g.moveTo(lon0, lat); g.lineTo(lon1, lat); g.stroke();
    }
    g.restore();
  }
  function drawBorders(progress = 1, t = 0) {
    if (!borderPath) return;
    const p = clamp(progress);
    if (p <= 0) return;
    const k = DEG();
    const alpha = clamp(1 - (C.span - 120) / 260, .45, .9) * p;
    const wraps = visibleWraps();
    const halfLon = C.span * .62;
    g.save();
    worldTransform();
    // Same reason as the graticule: borders are canvas vectors, so use a geographic sweep clip.
    g.beginPath();
    g.rect(C.lon - halfLon * 1.15, -90, Math.max(1e-4, halfLon * 2.3 * p), 180);
    g.clip();
    g.lineJoin = 'round'; g.lineCap = 'round';
    for (const o of wraps) {
      g.save(); g.translate(o, 0);
      g.lineWidth = 2.1 / k; g.strokeStyle = 'rgba(3,10,16,.48)'; g.stroke(borderPath);
      g.lineWidth = 0.85 / k; g.strokeStyle = `rgba(236,246,250,${.34 * alpha})`; g.stroke(borderPath);
      g.restore();
    }
    g.restore();
    // Opening border/path highlight: a glowing accent line sweeps along the
    // borders and fades during the first two seconds.
    const open = clamp((t + .12) / 1.9);
    if (open > 0 && open < 1) {
      const accent = F.accent || '#2dd4ff';
      g.save();
      worldTransform();
      g.beginPath();
      g.rect(C.lon - halfLon * 1.15, -90, Math.max(1e-4, halfLon * 2.3 * Math.min(1, open + .12)), 180);
      g.clip();
      g.lineJoin = 'round'; g.lineCap = 'round';
      g.globalAlpha = .92 * (1 - open * .55);
      g.shadowColor = accent; g.shadowBlur = 14;
      g.strokeStyle = accent;
      for (const o of wraps) {
        g.save(); g.translate(o, 0);
        g.lineWidth = 2.4 / k; g.stroke(borderPath);
        g.restore();
      }
      g.restore();
    }
  }
  function drawOpeningPulse(t) {
    if (t > 2.2) return;
    const u = clamp(t / 2.2), [x, y] = P(C.lon, C.lat), accent = F.accent || '#2dd4ff';
    // Visible on frame 1 and expands outward over the first two seconds.
    g.save();
    g.globalAlpha = (1 - u) * .9; g.strokeStyle = accent; g.lineWidth = 5 * S;
    g.shadowColor = accent; g.shadowBlur = 18;
    g.beginPath(); g.arc(x, y, (40 + 170 * u) * S, 0, Math.PI * 2); g.stroke();
    g.globalAlpha = .85; g.fillStyle = accent;
    g.beginPath(); g.arc(x, y, 8 * S, 0, Math.PI * 2); g.fill();
    g.restore();
  }

  /* ---------- geometry helpers ---------- */
  function curve(L, n = 40) {                              // bent path between two lon/lat points, in screen px
    const a = P(...L.from), b = P(...L.to2 || L.dest), dx = b[0] - a[0], dy = b[1] - a[1], bend = (L.bend ?? .12);
    const mx = (a[0] + b[0]) / 2 - dy * bend, my = (a[1] + b[1]) / 2 + dx * bend, pts = [];
    for (let i = 0; i <= n; i++) { const u = i / n, v = 1 - u; pts.push([v * v * a[0] + 2 * v * u * mx + u * u * b[0], v * v * a[1] + 2 * v * u * my + u * u * b[1]]); }
    return pts;
  }
  function curveGeo(from, to, bend = .06, n = 24) {        // same bent path in lon/lat for MotionPathPlugin
    const [alon, alat] = from, [blon, blat] = to;
    const dLon = ((blon - alon + 540) % 360) - 180;
    const bx = alon + dLon, dx = bx - alon, dy = blat - alat;
    const mx = (alon + bx) / 2 - dy * bend, my = (alat + blat) / 2 + dx * bend, pts = [];
    for (let i = 0; i <= n; i++) {
      const u = i / n, v = 1 - u;
      pts.push([v * v * alon + 2 * v * u * mx + u * u * bx, v * v * alat + 2 * v * u * my + u * u * blat]);
    }
    return pts;
  }
  const along = (pts, u) => { const f = clamp(u) * (pts.length - 1), i = Math.min(pts.length - 2, Math.floor(f)), k = f - i; return [lerp(pts[i][0], pts[i + 1][0], k), lerp(pts[i][1], pts[i + 1][1], k)]; };
  function glowText(txt, x, y, size, o) {
    g.font = `${o.weight || 800} ${size}px ${FONT}`; g.textAlign = o.align || 'center'; g.textBaseline = 'middle'; g.lineJoin = 'round';
    if (o.glow) { g.shadowColor = o.glow; g.fillStyle = o.glow; for (const b of [size * .9, size * .45, size * .2]) { g.shadowBlur = b; g.fillText(txt, x, y); } }
    // crisp dark outline keeps text readable on snow, desert and ocean
    g.shadowColor = 'rgba(0,0,0,.55)'; g.shadowBlur = size * .16; g.shadowOffsetY = size * .04;
    g.lineWidth = Math.max(2, size * .11); g.strokeStyle = 'rgba(2,10,16,.72)'; g.strokeText(txt, x, y);
    g.shadowBlur = 0; g.shadowOffsetY = 0; g.shadowColor = 'transparent';
    g.fillStyle = o.color || '#fff'; g.fillText(txt, x, y);
  }
  function wrapTextLines(text, maxWidth) {
    const words = String(text).split(/\s+/).filter(Boolean), lines = [];
    let line = '';
    for (const word of words) {
      const test = line ? line + ' ' + word : word;
      if (!line || g.measureText(test).width <= maxWidth) line = test;
      else { lines.push(line); line = word; }
    }
    if (line) lines.push(line);
    return lines;
  }
  function drawTitleText(txt, x, y, baseSize, o) {
    const maxWidth = W * .86;
    let size = baseSize, lines = [];
    for (let i = 0; i < 9; i++) {
      g.font = `${o.weight || 900} ${size}px ${FONT}`;
      lines = wrapTextLines(txt, maxWidth);
      const widest = Math.max(0, ...lines.map(line => g.measureText(line).width));
      if (lines.length <= 3 && widest <= maxWidth) break;
      if (size <= baseSize * .5) break;
      size *= .9;
    }
    const lineH = size * 1.06, startY = y - (lines.length - 1) * lineH / 2;
    lines.forEach((line, index) => glowText(line, x, startY + index * lineH, size, o));
  }
  function roundRectPath(x, y, w, h, r) {
    if (g.roundRect) { g.beginPath(); g.roundRect(x, y, w, h, r); return; }
    g.beginPath();
    g.moveTo(x + r, y); g.lineTo(x + w - r, y); g.quadraticCurveTo(x + w, y, x + w, y + r);
    g.lineTo(x + w, y + h - r); g.quadraticCurveTo(x + w, y + h, x + w - r, y + h);
    g.lineTo(x + r, y + h); g.quadraticCurveTo(x, y + h, x, y + h - r);
    g.lineTo(x, y + r); g.quadraticCurveTo(x, y, x + r, y); g.closePath();
  }

  /* ---------- GSAP timeline and per-layer state ---------- */
  const DURATION = F.duration;
  const drawOn = { grat: 0, border: 0 };
  const layerStates = F.layers.map(L => ({
    alpha: 0, move: 0, grow: 0.35, pop: 1, arrow: 0, ring: 0, count: 0,
    pin: 0, halo: 0, pill: 0, x: L.lon ?? 0, y: L.lat ?? 0, textDom: null,
  }));
  const domHost = document.createElement('div');
  domHost.style.cssText = 'position:absolute;left:-10000px;top:-10000px;visibility:hidden;white-space:nowrap;overflow:hidden;';
  document.body.appendChild(domHost);
  const timeline = gsap.timeline({ paused: true, defaults: { overwrite: false, lazy: false } });
  const labelItems = [];

  // camera tweens: unwrap longitude so every move takes the shortest path
  {
    let prev = { lon: camKeys[0]?.lon ?? 0, lat: camKeys[0]?.lat ?? 0, span: camKeys[0]?.span ?? 120, rot: camKeys[0]?.rot ?? 0 };
    let prevLon = prev.lon;
    for (let i = 1; i < camKeys.length; i++) {
      const a = camKeys[i - 1], b = camKeys[i];
      const start = b.hold ? Math.max(a.t, b.t - b.hold) : a.t;
      const dur = b.t - start;
      if (!(dur > 1e-6)) continue;
      const rawPrevLon = ((prevLon % 360) + 540) % 360 - 180;
      const delta = (((b.lon - rawPrevLon) + 540) % 360) - 180;
      const targetLon = prevLon + delta;
      const target = { lon: targetLon, lat: b.lat, span: b.span, rot: b.rot ?? 0 };
      const whip = Math.abs(delta) > 45 || Math.max(target.span / prev.span, prev.span / target.span) > 2.2;
      timeline.fromTo(camState, { ...prev }, {
        ...target, duration: dur, ease: whip ? 'filmWhip' : 'filmCam', immediateRender: false,
      }, start);
      prev = target; prevLon = targetLon;
    }
    camState.lon = camKeys[0]?.lon ?? 0;
    camState.lat = camKeys[0]?.lat ?? 0;
    camState.span = camKeys[0]?.span ?? 120;
    camState.rot = camKeys[0]?.rot ?? 0;
  }

  // graticule and borders draw on at the start of the film
  timeline.fromTo(drawOn, { grat: 0 }, { grat: 1, duration: Math.min(1.3, DURATION * .22), ease: 'filmDraw' }, 0);
  timeline.fromTo(drawOn, { border: 0 }, { border: 1, duration: Math.min(1.6, DURATION * .24), ease: 'filmDraw' }, 0);

  F.layers.forEach((L, index) => {
    const st = layerStates[index];
    const inT = Math.max(0, L.in || 0);
    const outT = L.out;
    const fadeIn = (L.type === 'icon' || L.type === 'title') ? 0.18 : 0.35;
    const instantLayer = L.type === 'title' && inT <= 0.001;
    if (instantLayer) {
      // The opening headline must be visible on frame 1.
      st.alpha = 1;
    } else {
      timeline.fromTo(st, { alpha: 0 }, { alpha: 1, duration: fadeIn, ease: 'filmReveal' }, inT);
    }
    if (outT !== undefined) {
      if (L.type === 'title') {
        // HEADER_RESET: the old headline reaches alpha 0 by its out time, before the cut.
        const outDur = Math.min(0.35, Math.max(0.05, outT - inT));
        timeline.to(st, { alpha: 0, duration: outDur, ease: 'power1.in' }, Math.max(inT, outT - outDur));
      } else {
        timeline.to(st, { alpha: 0, duration: 0.35, ease: 'power1.in' }, Math.max(inT, outT));
      }
    }

    const scheduleGenericMove = () => {
      if (!L.to) return;
      timeline.fromTo(st, { move: 0 }, {
        move: 1, duration: Math.max(0.001, L.to.dur || 1), ease: 'filmCam', immediateRender: false,
      }, L.to.at ?? inT);
    };

    if (L.type === 'label') {
      const dom = document.createElement('span');
      dom.textContent = '';
      domHost.appendChild(dom);
      st.textDom = dom;
      labelItems.push({ L, st, index, inT, typeDur: clamp(L.text.length * 0.024, 0.28, 0.65) });
    } else if (L.type === 'title') {
      const dom = document.createElement('span');
      dom.textContent = L.text;
      domHost.appendChild(dom);
      st.textDom = dom;
      // The opening hook is readable on frame 1: no scramble dots at t=0.
      const instant = inT <= 0.001 || L.instant;
      if (!instant) {
        const dur = clamp(0.24 + L.text.length * 0.014, 0.32, 0.6);
        timeline.to(dom, {
          duration: dur,
          scrambleText: { text: L.text, speed: 1e-9, revealDelay: 0, chars: '·', tweenLength: false },
          ease: 'none',
        }, inT);
      }
      timeline.fromTo(st, { pop: instant ? 0.94 : 0.84 }, { pop: 1, duration: 0.36, ease: 'back.out(2.4)' }, inT);
    } else if (L.type === 'icon') {
      timeline.fromTo(st, { pop: 0 }, { pop: 1, duration: 0.5, ease: 'iconPop' }, inT);
      scheduleGenericMove();
    } else if (L.type === 'zone') {
      timeline.fromTo(st, { grow: 0.35 }, { grow: 1, duration: L.grow || 0.8, ease: easePlumeGrow }, inT);
      if (L.to) {
        const toT = L.to.at ?? inT;
        const dur = Math.max(0.001, L.to.dur || 1);
        const path = curveGeo([L.lon, L.lat], [L.to.lon ?? L.lon, L.to.lat ?? L.lat], L.to.bend ?? 0.06, 24)
          .map(([lon, lat]) => ({ x: lon, y: lat }));
        // MotionPathPlugin moves the plume centre along a curved geographic path.
        timeline.to(st, { motionPath: { path, curviness: 0.5 }, duration: dur, ease: 'plumeGlide' }, toT);
        timeline.fromTo(st, { move: 0 }, { move: 1, duration: dur, ease: 'plumeGlide', immediateRender: false }, toT);
      }
    } else if (L.type === 'arrow') {
      timeline.fromTo(st, { arrow: 0 }, { arrow: 1, duration: L.dur || 0.8, ease: 'overlayIn' }, inT);
    } else if (L.type === 'ring') {
      timeline.fromTo(st, { ring: 0 }, { ring: 1, duration: L.dur || 0.6, ease: 'filmDraw' }, inT);
    } else if (L.type === 'counter') {
      timeline.fromTo(st, { count: 0 }, { count: 1, duration: L.dur || 1.4, ease: easeCounter }, inT);
    } else {
      scheduleGenericMove();
    }
  });

  // label pins: stagger labels that appear together, and stagger each label's pin, halo, pill and typing
  {
    labelItems.sort((a, b) => a.inT - b.inT);
    const groups = [];
    for (const item of labelItems) {
      const group = groups.find(gr => Math.abs(gr.t - item.inT) < 0.45);
      if (group) group.items.push(item); else groups.push({ t: item.inT, items: [item] });
    }
    for (const group of groups) {
      timeline.to(group.items.map(it => it.st), {
        pin: 1, duration: 0.42, ease: 'iconPop', stagger: 0.09,
      }, group.t);
      group.items.forEach((it, n) => {
        const at = group.t + n * 0.09;
        timeline.fromTo(it.st, { halo: 0 }, { halo: 1, duration: 0.55, ease: 'power2.out', immediateRender: false }, at + 0.05);
        timeline.fromTo(it.st, { pill: 0 }, { pill: 1, duration: 0.4, ease: 'filmReveal', immediateRender: false }, at + 0.09);
        timeline.to(it.st.textDom, {
          duration: it.typeDur, text: { value: it.L.text, delimiter: '' }, ease: 'none',
        }, at + 0.14);
      });
    }
  }

  /* ---------- place labels: pinned, pill-backed and collision-nudged ---------- */
  const labelRects = new Map();
  function layoutLabels(t) {
    labelRects.clear();
    const active = [];
    for (let i = 0; i < F.layers.length; i++) {
      const L = F.layers[i], st = layerStates[i];
      if (L.type !== 'label' || t < L.in || st.alpha <= 0) continue;
      active.push({ L, st });
    }
    const placed = [];
    const margin = 10 * S;
    const safeW = Math.max(1, SAFE.right - SAFE.left);
    const clampRect = (r) => ({
      x: clamp(r.x, SAFE.left, Math.max(SAFE.left, SAFE.right - r.w)),
      y: clamp(r.y, SAFE.top, Math.max(SAFE.top, SAFE.bottom - r.h)),
      w: r.w, h: r.h,
    });
    for (const { L } of active) {
      let size = (L.size || 36) * S;
      let padX = size * .42, padY = size * .26;
      g.font = `700 ${size}px ${FONT}`;
      const [px, py] = P(L.lon, L.lat);
      // Off-screen pins do not draw a callout (it would be clipped anyway).
      if (px < -80 * S || px > W + 80 * S || py < -80 * S || py > H + 80 * S) continue;
      let tw = g.measureText(L.text).width;
      let w = tw + padX * 2, h = size + padY * 2;
      if (w > safeW) {                                     // shrink long names to fit safely
        size *= safeW / w;
        padX = size * .42; padY = size * .26;
        g.font = `700 ${size}px ${FONT}`;
        tw = g.measureText(L.text).width;
        w = tw + padX * 2; h = size + padY * 2;
      }
      const baseX = px + (L.dx || 0) - w / 2;
      const baseY = py + (L.dy || 0) - h / 2;
      let rect = clampRect({ x: baseX, y: baseY, w, h });
      const hit = (r) => placed.some(o =>
        r.x < o.x + o.w + margin && r.x + r.w + margin > o.x &&
        r.y < o.y + o.h + margin && r.y + r.h + margin > o.y);
      let step = 0;
      while (hit(rect) && step < 14) {
        step++;
        const dir = step % 2 ? -1 : 1, jump = Math.ceil(step / 2) * (h + margin * 1.2);
        rect = clampRect({ x: baseX, y: baseY + dir * jump, w, h });
      }
      placed.push(rect);
      labelRects.set(L, { x: rect.x, y: rect.y, w, h, px, py, size });
    }
  }

  /* ---------- layers ---------- */
  function movedProps(L, st) {                             // L.to = {at, dur, ...numeric props}
    if (!L.to) return L;
    const u = clamp(st.move), o = Object.assign({}, L);
    for (const k in L.to) if (k !== 'at' && k !== 'dur' && k !== 'bend') o[k] = lerp(L[k], L.to[k], u);
    return o;
  }
  const DRAW = {
    zone(L0, st, t) {                                      // soft glowing blob: warm water, drought, dust, cold tongue...
      const L = movedProps(L0, st), k = DEG(), [x, y] = P(st.x, st.y), grow = clamp(st.grow, 0.001, 2);
      g.save(); g.translate(x, y); g.rotate(C.rot + (L.tilt || 0) * Math.PI / 180); g.globalCompositeOperation = L.blend || 'source-over';
      for (let i = 0; i < 6; i++) {                        // overlapping sub-blobs that breathe, so the edge is organic
        const s = (L.seed || 1) * 10 + i, ox = (rnd(s) - .5) * L.rx * (i ? 1.1 : 0), oy = (rnd(s + 1) - .5) * L.ry * (i ? .7 : 0);
        const w = (L.rx * (i ? .55 + .4 * rnd(s + 2) : 1)) * (1 + .05 * Math.sin(t * 1.1 + s)) * grow, h = (L.ry * (i ? .6 + .4 * rnd(s + 3) : 1)) * (1 + .05 * Math.sin(t * .9 + s * 2)) * grow;
        g.save(); g.translate(ox * k, oy * k); g.scale(w * k, h * k);
        const gr = g.createRadialGradient(0, 0, 0, 0, 0, 1), al = (L.alpha ?? .7) * st.alpha * (i ? .5 : 1);
        gr.addColorStop(0, rgba(L.color, al)); gr.addColorStop(.55, rgba(L.color, al * .8)); gr.addColorStop(1, rgba(L.color, 0));
        g.fillStyle = gr; g.beginPath(); g.arc(0, 0, 1, 0, 7); g.fill(); g.restore();
      }
      g.restore();
    },
    country(L, st, t) {                                    // filled, glowing country shape
      const a = st.alpha;
      for (const name of [].concat(L.name)) {
        const polys = window.COUNTRIES[name]; if (!polys) { console.warn('unknown country', name); continue; }
        g.beginPath();
        for (const ring of polys) { ring.forEach((p, i) => { const [x, y] = P(p[0], p[1]); i ? g.lineTo(x, y) : g.moveTo(x, y); }); g.closePath(); }
        g.save(); g.shadowColor = L.color; g.shadowBlur = 40 * a * S; g.fillStyle = rgba(L.color, (L.alpha ?? .55) * a * (.85 + .15 * Math.sin(t * 3))); g.fill();
        g.shadowBlur = 0; g.strokeStyle = rgba(L.edge || '#ffffff', .8 * a); g.lineWidth = 2.5 * S; g.stroke(); g.restore();
      }
    },
    wind(L, st, t) {                                       // streaks that travel along a bent path
      const pts = curve({ from: L.from, dest: L.dest, bend: L.bend }), n = L.count || 14, k = DEG(), spread = (L.spread || 6) * k, a = st.alpha;
      const A = pts[0], B = pts[pts.length - 1], len = Math.hypot(B[0] - A[0], B[1] - A[1]), nx = -(B[1] - A[1]) / len, ny = (B[0] - A[0]) / len;
      g.save(); g.lineCap = 'round';
      for (let i = 0; i < n; i++) {
        const off = (rnd(i + (L.seed || 0)) - .5) * 2 * spread, ph = rnd(i * 7 + 3), sp = (L.speed || .22) * (.7 + .6 * rnd(i * 3 + 1)), u0 = (t * sp + ph) % 1, sl = .10 + .12 * rnd(i * 5);
        const fade = Math.sin(Math.PI * u0) * a; g.beginPath();
        for (let j = 0; j <= 10; j++) { const u = u0 + sl * j / 10; if (u > 1) break; const [x, y] = along(pts, u); const wob = Math.sin(u * 9 + i) * spread * .08; j ? g.lineTo(x + nx * (off + wob), y + ny * (off + wob)) : g.moveTo(x + nx * (off + wob), y + ny * (off + wob)); }
        g.strokeStyle = rgba(L.color || '#ffffff', .75 * fade); g.lineWidth = (L.width || 3) * S * (.6 + .8 * rnd(i * 11)); g.stroke();
      }
      g.restore();
    },
    arrow(L, st, t) {                                      // thick arrow that draws itself along a bent path
      const u = clamp(st.arrow), a = st.alpha;
      if (u <= 0.001) return;
      const pts = curve({ from: L.from, dest: L.dest, bend: L.bend }), n = Math.max(2, Math.round(u * (pts.length - 1)));
      const w = (L.width || 14) * S; g.save(); g.lineCap = 'round'; g.lineJoin = 'round'; g.strokeStyle = g.fillStyle = rgba(L.color || '#dfe9ee', .9 * a);
      g.shadowColor = 'rgba(0,0,0,.35)'; g.shadowBlur = 12; g.lineWidth = w; g.beginPath(); pts.slice(0, n).forEach((p, i) => i ? g.lineTo(p[0], p[1]) : g.moveTo(p[0], p[1])); g.stroke();
      const p = pts[n - 1], q = pts[n - 2], ang = Math.atan2(p[1] - q[1], p[0] - q[0]); g.translate(p[0], p[1]); g.rotate(ang);
      g.beginPath(); g.moveTo(w * 2.2, 0); g.lineTo(-w * .6, -w * 1.5); g.lineTo(-w * .6, w * 1.5); g.closePath(); g.fill(); g.restore();
    },
    ring(L, st, t) {                                       // hand-drawn circle around a place
      const [x, y] = P(L.lon, L.lat), r = (L.r || 4) * DEG(), u = clamp(st.ring), a = st.alpha;
      g.save(); g.translate(x, y); g.rotate(-.5); g.strokeStyle = rgba(L.color || '#ffffff', a); g.lineWidth = (L.width || 5) * S; g.lineCap = 'round';
      g.shadowColor = 'rgba(0,0,0,.4)'; g.shadowBlur = 8; g.beginPath(); g.ellipse(0, 0, r * 1.08, r * .92, 0, 0, Math.PI * 2.08 * u); g.stroke(); g.restore();
    },
    pulse(L, st, t) {                                      // expanding rings: an event at a point
      const [x, y] = P(L.lon, L.lat), r = (L.r || 3) * DEG(), a = st.alpha;
      g.save(); for (let i = 0; i < 3; i++) { const u = ((t - L.in) * (L.speed || .7) + i / 3) % 1; g.strokeStyle = rgba(L.color || '#ff3b30', (1 - u) * a); g.lineWidth = 5 * S; g.beginPath(); g.arc(x, y, r * u, 0, 7); g.stroke(); }
      g.fillStyle = rgba(L.color || '#ff3b30', a); g.beginPath(); g.arc(x, y, r * .12, 0, 7); g.fill(); g.restore();
    },
    icon(L0, st, t) {                                      // emoji as a prop on the map
      const L = movedProps(L0, st), [x, y] = L.lon !== undefined ? P(L.lon, L.lat) : [L.x * W, L.y * H], s = (L.size || 110) * S * (.3 + .7 * clamp(st.pop));
      const bob = Math.sin(t * 2 + (L.seed || 0)) * (L.bob ?? 6);
      g.save(); g.globalAlpha = st.alpha; g.translate(x, y + bob); g.rotate(((L.rot || 0) + (L.spin || 0) * t) * Math.PI / 180);
      g.font = `${s}px ${EMOJI}`; g.textAlign = 'center'; g.textBaseline = 'middle'; g.shadowColor = 'rgba(0,0,0,.45)'; g.shadowBlur = s * .22; g.shadowOffsetY = s * .1; g.fillText(L.emoji, 0, 0); g.restore();
    },
    label(L, st, t) {                                      // place name pinned to the map with a legible pill
      const pl = labelRects.get(L);
      if (!pl) return;
      const { x, y, w, h, px, py, size } = pl;
      const a = st.alpha, pin = clamp(st.pin), pill = clamp(st.pill), halo = clamp(st.halo);
      if (a <= 0) return;
      g.save();
      const cx = x + w / 2, cy = y + h / 2, slide = (1 - pill) * 10 * S;
      // leader line when collision handling moved the pill away from its place
      const dist = Math.hypot(cx - px, cy - py);
      if (dist > Math.max(w, h) * .5 && pill > 0.01) {
        g.save(); g.globalAlpha = a * pill; g.strokeStyle = 'rgba(240,250,255,.75)'; g.lineWidth = 1.7 * S; g.lineCap = 'round';
        g.beginPath(); g.moveTo(px, py); g.lineTo(lerp(px, cx, pill), lerp(py, cy, pill)); g.stroke(); g.restore();
      }
      // anchor pin and expanding halo, driven by the staggered GSAP pin tween
      if (pin > 0.001) {
        g.save(); g.globalAlpha = a;
        g.shadowColor = 'rgba(0,0,0,.6)'; g.shadowBlur = 5 * S;
        g.fillStyle = 'rgba(4,14,22,.85)'; g.beginPath(); g.arc(px, py, 5.2 * S * pin, 0, 7); g.fill();
        g.shadowColor = 'transparent'; g.shadowBlur = 0;
        g.fillStyle = L.color || '#f8fcff'; g.beginPath(); g.arc(px, py, Math.max(0.4, 3.0 * S * pin), 0, 7); g.fill();
        g.restore();
      }
      if (halo > 0.001 && halo < 0.999) {
        g.save(); g.globalAlpha = a * (1 - halo) * .7; g.strokeStyle = L.color || '#f8fcff'; g.lineWidth = 1.6 * S;
        g.beginPath(); g.arc(px, py, (5.2 + 16 * halo) * S, 0, 7); g.stroke(); g.restore();
      }
      // pill backplate and typed label text
      if (pill > 0.001) {
        g.save(); g.globalAlpha = a * pill; g.translate(0, slide);
        roundRectPath(x, y, w, h, Math.min(h * .34, 14 * S));
        g.fillStyle = 'rgba(4,14,22,.72)'; g.fill();
        g.lineWidth = 1.3 * S; g.strokeStyle = 'rgba(240,250,255,.30)'; g.stroke();
        const txt = st.textDom ? st.textDom.textContent : L.text;
        if (txt) {
          g.font = `700 ${size}px ${FONT}`; g.textAlign = 'center'; g.textBaseline = 'middle';
          if (L.glow) { g.shadowColor = L.glow; g.shadowBlur = size * .5; g.fillStyle = L.glow; g.fillText(txt, cx, cy); }
          g.shadowColor = 'rgba(0,0,0,.65)'; g.shadowBlur = size * .15; g.shadowOffsetY = size * .04;
          g.fillStyle = L.color || '#f8fcff'; g.fillText(txt, cx, cy + size * .02);
        }
        g.restore();
      }
      g.restore();
    },
    title(L, st, t) {                                      // hook headline: wraps and fits to the frame, on the map or on screen
      const [x, y] = L.lon !== undefined ? P(L.lon, L.lat) : [(L.x ?? .5) * W, (L.y ?? .4) * H], p = clamp(st.pop);
      const txt = st.textDom ? st.textDom.textContent : L.text;
      if (!txt || st.alpha <= 0) return;
      g.save(); g.globalAlpha = st.alpha; g.translate(x, y); g.scale(.86 + .14 * p, .86 + .14 * p);
      drawTitleText(txt, 0, 0, (L.size || 96) * S, { weight: 900, glow: L.glow || '#2a6bff', color: L.color }); g.restore();
    },
    counter(L, st, t) {                                    // number that counts up, with optional small words either side
      const u = clamp(st.count), v = lerp(L.from || 0, L.value, u), num = v.toLocaleString('en-US', { minimumFractionDigits: L.decimals || 0, maximumFractionDigits: L.decimals || 0 });
      const [x, y] = [(L.x ?? .5) * W, (L.y ?? .45) * H], size = (L.size || 110) * S; g.save(); g.globalAlpha = st.alpha;
      glowText((L.prefix || '') + num + (L.suffix || ''), x, y, size, { weight: 900, glow: L.glow || '#ff2d2d', color: L.color });
      if (L.before) glowText(L.before, x, y - size * .78, size * .36, { weight: 700 }); if (L.after) glowText(L.after, x, y + size * .78, size * .4, { weight: 700 }); g.restore();
    },
    grade(L, st, t) {                                      // full-frame mood: 'dark' (history), 'heat', 'cold'
      const s = (L.strength ?? .6) * st.alpha; g.save();
      if (L.mode === 'dark') { g.globalCompositeOperation = 'saturation'; g.fillStyle = `rgba(128,128,128,${s})`; g.fillRect(0, 0, W, H); g.globalCompositeOperation = 'multiply'; g.fillStyle = `rgba(40,40,48,${s})`; g.fillRect(0, 0, W, H); }
      else { g.globalCompositeOperation = 'soft-light'; g.fillStyle = rgba(L.mode === 'cold' ? '#3db8ff' : '#ff6a1f', s); g.fillRect(0, 0, W, H); }
      g.restore();
    },
    source(L, st, t) { g.save(); g.globalAlpha = .75 * st.alpha; glowText(L.text, W / 2, H * .945, 28 * S, { weight: 600 }); g.restore(); },
  };

  /* ---------- captions: clause-aware 2-4 word cues with one accent keyword ---------- */
  const CAP_STOP = new Set(['a','an','and','are','as','at','be','but','by','for','from','has','have','he','her','his','in','into','is','it','its','of','on','or','she','so','that','the','their','them','then','there','these','they','this','those','to','was','were','with','you','your','not','no','only','very','just','than','when','what','which','who','will','would','can','could','about','over','more']);
  const CAP_BREAK = new Set(['and','but','or','so','because','which','that','when','while','if','though','although','as','then','yet','for','where','who','after','before','until','since']);
  const CAP_WEAK_END = new Set(['the','a','an','of','to','in','on','at','by','for','from','with','and','or','but','that','this','its','his','her','their','was','were','is','are','been','being','has','had','have','will','would','can','could','should','since','during','as','than','into','over','under','about','whose','which','while','when']);
  const capBare = w => String(w).replace(/[^\w'-]/g, '').replace(/^['-]+|['-]+$/g, '').toLowerCase();
  const capDisplay = w => {
    const word = String(w).trim().replace(/^["“”‘’]+/, '').replace(/^[,;:—–]+/, '').replace(/[,;:—–]+$/, '').trim();
    return /\w/.test(word) ? word : '';
  };
  function pickAccent(words) {
    let best = 0, bestScore = -100;
    words.forEach((word, index) => {
      const bare = capBare(word);
      if (!bare) return;
      let score = bare.length;
      if (/\d/.test(bare)) score += 4;
      if (CAP_STOP.has(bare)) score -= 8;
      if (score > bestScore) { best = index; bestScore = score; }
    });
    return best;
  }
  const CAP_GOOD_START = new Set([...CAP_BREAK, 'on','in','at','for','from','with','by','of','to','into','over','under','about','after','before','between','through','upon','across','along','around','without','within','near','beside','behind','during']);
  function splitClause(clause) {
    // Split one long clause into 2-4 word phrases at the cleanest boundary.
    if (clause.length <= 4) return [clause];
    let bestK = null, bestScore = -1e9;
    const upper = Math.min(4, clause.length - 2);
    for (let k = 2; k <= upper; k++) {
      const previous = clause[k - 1], following = clause[k];
      let score = -Math.abs(k - 3) * 0.4;
      if (previous.terminal || previous.clause) score += 4;
      if (CAP_WEAK_END.has(capBare(previous.disp))) score -= 5;
      if (CAP_GOOD_START.has(capBare(following.disp))) score += 3;
      if (score > bestScore) { bestK = k; bestScore = score; }
    }
    if (bestK === null) bestK = Math.min(4, clause.length - 1);
    return splitClause(clause.slice(0, bestK)).concat(splitClause(clause.slice(bestK)));
  }
  function clauseChunks(text) {
    // Fallback for old three-field cues: split at clause and phrase boundaries
    // into 2-4 words so no cue starts with a comma, an orphan number or a fragment.
    const tokens = String(text).trim().split(/\s+/).filter(Boolean).map(raw => ({
      raw, disp: capDisplay(raw),
      terminal: /[.!?…]["'”’)\]]*$/.test(raw),
      clause: /[,;:—–]$/.test(raw.replace(/["'”’)\]]+$/, '')),
    })).filter(token => token.disp);
    const clauses = [];
    let current = [];
    for (const token of tokens) {
      if (current.length >= 2 && CAP_BREAK.has(capBare(token.disp))) { clauses.push(current); current = []; }
      current.push(token);
      if ((token.terminal || token.clause) && current.length >= 2) { clauses.push(current); current = []; }
    }
    if (current.length) clauses.push(current);
    const merged = [];
    for (const clause of clauses) {
      if (clause.length === 1 && merged.length) {
        const prev = merged[merged.length - 1];
        if (prev.length < 4) prev.push(...clause);
        else { const moved = prev.pop(); merged.push([moved, ...clause]); }
      } else merged.push(clause.slice());
    }
    if (merged.length > 1 && merged[0].length === 1 && merged[1].length <= 3) merged[0].push(...merged.splice(1, 1)[0]);
    const out = [];
    for (const clause of merged) {
      for (const cue of splitClause(clause)) {
        const words = cue.map(token => token.disp);
        out.push({ words, text: words.join(' '), accent: pickAccent(words) });
      }
    }
    return out;
  }
  const caps = [];
  for (const cue of window.CAPTION_DATA || F.captions || []) {
    const t0 = Number(cue[0]), t1 = Math.max(t0 + 0.05, Number(cue[1])), text = String(cue[2] || '').trim();
    if (!text) continue;
    const words = text.split(/\s+/).filter(Boolean);
    let parts;
    if (words.length >= 2 && words.length <= 4) {
      // align_narration.py already split this cue at a clause boundary and gave its keyword.
      parts = [{ words, text, accent: Number.isInteger(cue[3]) ? cue[3] : pickAccent(words) }];
    } else {
      parts = clauseChunks(text);
    }
    const total = words.length || 1;
    let used = 0;
    for (const part of parts) {
      const count = part.words.length;
      const start = t0 + (t1 - t0) * used / total;
      used += count;
      const end = t0 + (t1 - t0) * used / total;
      caps.push([start, end, part.text, part.accent]);
    }
  }
  // Frame 1 always shows a caption: the first cue starts at 0.0.
  if (caps.length) caps[0][0] = 0;
  const debug = { layerStates, labelRects, caps, film: F, width: W, height: H, safe: SAFE, lastCaptionRect: null };
  window.__ENGINE_DEBUG = debug;
  function drawCaption(c, t) {
    const words = c[2].split(/\s+/).filter(Boolean);
    if (!words.length) return;
    const accentIndex = Number.isInteger(c[3]) ? c[3] : pickAccent(words);
    const accent = F.captionAccent || '#ffd23f';
    // Keep captions inside the safe vertical band above the Shorts bottom UI.
    let cy = H * clamp(F.captionY ?? .68, .58, .72);
    let size = (F.captionSize || 54) * S;
    const gap = () => size * .26;
    g.font = `700 ${size}px ${FONT}`;
    let widths = words.map(w => g.measureText(w).width);
    let totalW = widths.reduce((a, b) => a + b, 0) + gap() * (words.length - 1);
    const maxW = Math.max(1, SAFE.right - SAFE.left);
    if (totalW > maxW) {
      size *= maxW / totalW;
      g.font = `700 ${size}px ${FONT}`;
      widths = words.map(w => g.measureText(w).width);
      totalW = widths.reduce((a, b) => a + b, 0) + gap() * (words.length - 1);
    }
    cy = clamp(cy, SAFE.top + size * .62, SAFE.bottom - size * .62);
    debug.lastCaptionRect = { x: W / 2 - totalW / 2, y: cy - size * .62, w: totalW, h: size * 1.24, text: c[2] };
    g.save();
    // Frame 1 caption is fully visible at t=0; later cues fade in quickly.
    g.globalAlpha = c[0] <= 0.001 ? 1 : clamp((t - c[0]) / .06);
    g.font = `700 ${size}px ${FONT}`; g.textAlign = 'left'; g.textBaseline = 'middle'; g.lineJoin = 'round';
    let x = W / 2 - totalW / 2;
    words.forEach((word, index) => {
      g.shadowColor = 'rgba(0,0,0,.55)'; g.shadowBlur = size * .16; g.shadowOffsetY = size * .04;
      g.lineWidth = Math.max(2, size * .11); g.strokeStyle = 'rgba(2,10,16,.72)'; g.strokeText(word, x, cy);
      g.shadowBlur = 0; g.shadowOffsetY = 0; g.shadowColor = 'transparent';
      g.fillStyle = index === accentIndex ? accent : '#ffffff'; g.fillText(word, x, cy);
      x += widths[index] + gap();
    });
    g.restore();
  }

  /* ---------- frame ---------- */
  let vignette = null;
  function plateSize() {
    return [plate.naturalWidth || plate.width || 5400, plate.naturalHeight || plate.height || 2700];
  }
  function drawMap() {
    if (!plate) return;
    const k = DEG(), cl = ((C.lon + 180) % 360 + 360) % 360 - 180;
    const [pw, ph] = plateSize();
    const mapH = (180 + 2 * PAD_LAT) * k;
    // The plate is equirectangular with PAD_LAT degrees of stretched polar padding.
    const top = (C.lat - (90 + PAD_LAT)) * k;
    const bottom = top + mapH;
    const w360 = 360 * k + 1;
    const yLimit = (H / 2 + W / 2) / k;
    const latTopLimit = C.lat + yLimit, latBottomLimit = C.lat - yLimit;
    g.save(); g.translate(W / 2, H / 2); g.rotate(C.rot);
    g.imageSmoothingEnabled = true; g.imageSmoothingQuality = 'high';
    const wraps = visibleWraps();
    for (const o of wraps) {
      const x = (-180 - cl + o) * k;
      if (x > W || x + w360 < -W) continue;
      g.drawImage(plate, x, top, w360, mapH);
      if (latTopLimit > 90 + PAD_LAT) {
        const y0 = (C.lat - latTopLimit) * k, y1 = top;
        if (y1 > y0) g.drawImage(plate, 0, 0, pw, 1, x, y0, w360, y1 - y0);
      }
      if (latBottomLimit < -(90 + PAD_LAT)) {
        const y0 = bottom, y1 = (C.lat - latBottomLimit) * k;
        if (y1 > y0) g.drawImage(plate, 0, ph - 1, pw, 1, x, y0, w360, y1 - y0);
      }
    }
    g.restore();
  }
  function seek(t) {
    t = clamp(t, 0, DURATION - 1e-4);
    timeline.seek(t);
    C = camAt(t);
    g.setTransform(1, 0, 0, 1, 0, 0); g.globalAlpha = 1; g.fillStyle = '#061c28'; g.fillRect(0, 0, W, H);
    drawMap();
    if (plate) {
      // A small head start on the line draw keeps frame 1 from looking static.
      drawGraticule(Math.max(drawOn.grat, .05));
      drawBorders(Math.max(drawOn.border, .08), t);
      drawOpeningPulse(t);
    }
    layoutLabels(t);
    for (let i = 0; i < F.layers.length; i++) {
      const L = F.layers[i], st = layerStates[i];
      if (t < L.in || st.alpha <= 0.001) continue;
      const fn = DRAW[L.type];
      if (fn) fn(L, st, t);
    }
    debug.lastCaptionRect = null;
    if (!vignette) {
      vignette = g.createRadialGradient(W / 2, H / 2, H * .35, W / 2, H / 2, H * .75);
      vignette.addColorStop(0, 'rgba(0,0,0,0)'); vignette.addColorStop(1, 'rgba(0,10,16,.42)');
    }
    g.fillStyle = vignette; g.fillRect(0, 0, W, H);
    const c = caps.find(c => t >= c[0] && t < c[1]);
    if (c) drawCaption(c, t);
    bar.value = t / DURATION; tc.textContent = t.toFixed(1) + ' / ' + DURATION.toFixed(1) + 's'; window.NOW = t;
  }

  /* ---------- player (interactive preview only; render mode uses seek only) ---------- */
  const bar = document.getElementById('bar'), tc = document.getElementById('tc'), pp = document.getElementById('pp'), vo = document.getElementById('vo');
  if (F.audio) vo.src = F.audio;
  let previewTimer = null, previewTime = 0;
  const fit = () => { const s = Math.min(innerWidth / W, innerHeight / H); cv.style.transform = `translate(${(innerWidth - W * s) / 2}px,${(innerHeight - H * s) / 2}px) scale(${s})`; };
  function stopPreview() { if (previewTimer) { clearInterval(previewTimer); previewTimer = null; } pp.textContent = 'Play'; if (F.audio) vo.pause(); }
  function toggle() {
    if (previewTimer) { previewTime = window.NOW || 0; stopPreview(); return; }
    previewTime = window.NOW || 0; if (previewTime >= DURATION) previewTime = 0;
    pp.textContent = 'Pause';
    if (F.audio) { vo.currentTime = previewTime; vo.play().catch(() => { }); }
    // Preview only: fixed frame steps call seek(); the GSAP timeline stays paused.
    previewTimer = setInterval(() => {
      previewTime += 1 / FPS;
      if (previewTime >= DURATION) { previewTime = 0; if (F.audio) { vo.currentTime = 0; vo.play().catch(() => { }); } }
      seek(previewTime);
    }, 1000 / FPS);
  }
  pp.onclick = toggle;
  bar.oninput = () => { previewTime = bar.value * DURATION; if (previewTimer) stopPreview(); seek(previewTime); if (F.audio) vo.currentTime = previewTime; };
  addEventListener('keydown', e => { if (e.code === 'Space') { e.preventDefault(); toggle(); } }); addEventListener('resize', fit);
  if (params.has('render')) { document.getElementById('ui').style.display = 'none'; cv.style.transform = 'none'; } else fit();
  window.seek = seek; window.DURATION = DURATION; window.FPS = FPS; window.SIZE = [W, H]; window.TIMELINE = timeline;
  window.READY = initMap().then(() => {
    buildBorders();
    // Initialize every GSAP tween once in a fixed order so ScrambleText and TextPlugin state
    // is identical on every page and every run. Then park at frame 0.
    timeline.progress(1, true);
    timeline.progress(0, true);
    seek(0);
  });
})();
