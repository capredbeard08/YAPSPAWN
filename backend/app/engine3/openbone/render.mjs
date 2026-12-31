// Engine 3 OpenBone proof renderer (Step 0).
// Usage:
//   node render.mjs --plan probe_plan.json --out out/probe.mp4 [--audio out/voice.wav]
//   node render.mjs --clip --out out/pullup-10s.mp4 [--audio out/voice.wav]
//   node render.mjs --plan probe_plan.json --still 5.2 --out out/frame.png
import { spawn } from "node:child_process";
import { once } from "node:events";
import { mkdirSync, readFileSync, writeFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import path from "node:path";
import { createCanvas, GlobalFonts } from "@napi-rs/canvas";
import { parseDocument } from "@openbone/core";
import { Skeleton } from "@openbone/runtime";
import { CanvasRenderer } from "@openbone/render-canvas";
import { ease, pullupRoot, PULLUP } from "./motion.mjs";

const HERE = path.dirname(fileURLToPath(import.meta.url));
const W = 1080, H = 1920, FPS = 30;
const WHITE = "#F5F5F5", GREY = "#BDBDBD", YELLOW = "#FFD21E", DIM = "#8F8F8F";
const GROUND_Y = 1548.0;
const FONT_BOLD = "DejaVuSansBold";
const FONT_REG = "DejaVuSans";

GlobalFonts.registerFromPath(path.resolve(HERE, "../anime/fonts/DejaVuSans-Bold.ttf"), FONT_BOLD);
GlobalFonts.registerFromPath(path.resolve(HERE, "../anime/fonts/DejaVuSans.ttf"), FONT_REG);

const actorDoc = parseDocument(new Uint8Array(readFileSync(path.join(HERE, "actor.obone"))));
const renderCtx = { ctx: null, renderer: null, canvas: null };
const skeletons = [];

// ---------------------------------------------------------------------------
// OpenBone pose helpers
// ---------------------------------------------------------------------------
const REST = {
  handL: [-54, 164], handR: [54, 164],
  footL: [-18, 8], footR: [18, 8],
};

function channelAt(actor, ch, localT) {
  const list = actor.tracks?.[ch] || [];
  let active = null;
  for (const tw of list) {
    if (localT >= tw[0]) active = tw;
    else break;
  }
  if (!active) return Number(actor.initial?.[ch] ?? 0);
  const [t0, dur, v0, v1, e] = active;
  const p = Math.max(0, Math.min(1, (localT - t0) / Math.max(0.001, dur)));
  return v0 + (v1 - v0) * ease(e, p);
}

function setTarget(sk, name, absX, absY, rootX, rootUp) {
  const b = sk.findBone(name);
  b.x = absX - rootX;
  b.y = absY - rootUp;
}

function setMix(sk, id, mix) {
  const v = sk.constraintValues.get(id);
  if (v) v.mix = mix;
}

function poseActor(sk, actor, localT, dur, idx, clip) {
  sk.setToSetupPose();
  const headPhysics = sk.constraintValues.get("head_follow");
  if (headPhysics) headPhysics.mix = 0;
  const root = sk.findBone("root"), hips = sk.findBone("hips");
  const spine = sk.findBone("spine"), head = sk.findBone("head");

  if (actor.action === "pullup") {
    const rootUp = pullupRoot(localT, dur, idx, clip);
    root.x = 0;
    root.y = rootUp;
    spine.rotation = 0;
    head.rotation = 0;
    hips.rotation = 90;
    // Hands lock to the bar in character space: target children of root
    // subtract the root height, so their world point never moves.
    setTarget(sk, "target_handL", -PULLUP.gripX, PULLUP.barY, 0, rootUp);
    setTarget(sk, "target_handR", PULLUP.gripX, PULLUP.barY, 0, rootUp);
    setMix(sk, "handL", 1);
    setMix(sk, "handR", 1);
    setMix(sk, "footL", 0);
    setMix(sk, "footR", 0);
  } else {
    const rootX = channelAt(actor, "bones.root.x", localT);
    const rootUp = -channelAt(actor, "bones.root.y", localT);
    root.x = rootX;
    root.y = rootUp;
    hips.rotation = 90;
    spine.rotation = -channelAt(actor, "bones.spine.rotation", localT);
    head.rotation = -channelAt(actor, "bones.head.rotation", localT);

    for (const side of ["L", "R"]) {
      const handX = REST["hand" + side][0] + channelAt(actor, `ik.hand${side}.x`, localT);
      const handY = REST["hand" + side][1] - channelAt(actor, `ik.hand${side}.y`, localT);
      setTarget(sk, "target_hand" + side, handX, handY, rootX, rootUp);
      const footX = REST["foot" + side][0] + channelAt(actor, `ik.foot${side}.x`, localT);
      const footY = REST["foot" + side][1] - channelAt(actor, `ik.foot${side}.y`, localT);
      setTarget(sk, "target_foot" + side, footX, footY, rootX, rootUp);
      setMix(sk, "hand" + side, Math.max(0, Math.min(1, channelAt(actor, `ik.hand${side}.mix`, localT))));
      setMix(sk, "foot" + side, Math.max(0, Math.min(1, channelAt(actor, `ik.foot${side}.mix`, localT))));
    }
  }
  sk.update(0);
  sk.updateWorldTransform();
}

// ---------------------------------------------------------------------------
// Canvas drawing helpers
// ---------------------------------------------------------------------------
function font(weight, size) {
  return `${weight === "bold" ? "bold " : ""}${size.toFixed(1)}px ${weight === "bold" ? FONT_BOLD : FONT_REG}`;
}

function fit(ctx, text, base, maxWidth, weight = "bold") {
  ctx.font = font(weight, base);
  const w = ctx.measureText(text).width;
  if (w <= maxWidth || w <= 0) return base;
  return Math.max(16, Math.floor(base * maxWidth / w));
}

function text(ctx, str, x, y, size, fill = WHITE, weight = "bold", maxWidth = 920, strokeWidth = 0, stroke = "#000") {
  const s = fit(ctx, str, size, maxWidth, weight);
  ctx.font = font(weight, s);
  ctx.textAlign = "center";
  ctx.textBaseline = "alphabetic";
  if (strokeWidth > 0) {
    ctx.lineWidth = strokeWidth;
    ctx.strokeStyle = stroke;
    ctx.lineJoin = "round";
    ctx.strokeText(str, x, y);
  }
  ctx.fillStyle = fill;
  ctx.fillText(str, x, y);
}

function line(ctx, x1, y1, x2, y2, color, width, cap = "round") {
  ctx.beginPath();
  ctx.moveTo(x1, y1);
  ctx.lineTo(x2, y2);
  ctx.strokeStyle = color;
  ctx.lineWidth = width;
  ctx.lineCap = cap;
  ctx.stroke();
}

function roundRect(ctx, x, y, w, h, r) {
  r = Math.min(r, w / 2, h / 2);
  ctx.beginPath();
  ctx.moveTo(x + r, y);
  ctx.lineTo(x + w - r, y);
  ctx.quadraticCurveTo(x + w, y, x + w, y + r);
  ctx.lineTo(x + w, y + h - r);
  ctx.quadraticCurveTo(x + w, y + h, x + w - r, y + h);
  ctx.lineTo(x + r, y + h);
  ctx.quadraticCurveTo(x, y + h, x, y + h - r);
  ctx.lineTo(x, y + r);
  ctx.quadraticCurveTo(x, y, x + r, y);
  ctx.closePath();
}

function circle(ctx, x, y, r, stroke, width, fill = null) {
  ctx.beginPath();
  ctx.arc(x, y, r, 0, Math.PI * 2);
  if (fill) { ctx.fillStyle = fill; ctx.fill(); }
  if (stroke) { ctx.strokeStyle = stroke; ctx.lineWidth = width; ctx.stroke(); }
}

function jar(ctx, x, y) {
  ctx.strokeStyle = WHITE; ctx.lineWidth = 6; ctx.lineJoin = "round";
  ctx.beginPath();
  ctx.moveTo(x - 42, y - 86); ctx.lineTo(x - 34, y); ctx.lineTo(x + 34, y); ctx.lineTo(x + 42, y - 86); ctx.closePath();
  ctx.stroke();
  line(ctx, x - 52, y - 94, x + 52, y - 94, WHITE, 8);
  for (const [cx, cy, r] of [[x - 8, y - 34, 14], [x + 16, y - 22, 13], [x - 12, y - 14, 12]]) {
    circle(ctx, cx, cy, r, YELLOW, 5);
    text(ctx, "$", cx, cy + r * 0.45, r * 1.25, YELLOW, "bold", 100);
  }
}

function barsChart(ctx, xs, baseY, heights) {
  line(ctx, 90, baseY, 990, baseY, DIM, 5);
  xs.forEach((x, i) => {
    const h = heights[i];
    ctx.strokeStyle = WHITE; ctx.lineWidth = 5;
    roundRect(ctx, x - 30, baseY - h, 60, h, 6); ctx.stroke();
  });
}

function stairs(ctx) {
  const pts = [[140, 1548], [140, 1470], [290, 1470], [290, 1390], [440, 1390], [440, 1310], [590, 1310], [590, 1230], [740, 1230], [740, 1150], [890, 1150], [890, 1070], [1010, 1070]];
  ctx.beginPath();
  pts.forEach(([x, y], i) => i ? ctx.lineTo(x, y) : ctx.moveTo(x, y));
  ctx.strokeStyle = DIM; ctx.lineWidth = 6; ctx.lineJoin = "round"; ctx.stroke();
}

function drawBackground(ctx) {
  ctx.fillStyle = "#000000";
  ctx.fillRect(0, 0, W, H);
  circle(ctx, 540, 1080, 430, null, 0, "#0E0C08");
  circle(ctx, 540, 1080, 260, null, 0, "#15120B");
  ctx.globalAlpha = 0.7;
  line(ctx, 70, GROUND_Y, 1010, GROUND_Y, DIM, 5);
  ctx.globalAlpha = 1;
}

function drawRack(ctx, actor, beat) {
  const by = actor.y - PULLUP.barY * actor.scale;
  const half = (PULLUP.gripX + 62) * actor.scale;
  const px = (PULLUP.gripX + 48) * actor.scale;
  for (const s of [-1, 1]) {
    ctx.fillStyle = "#3A3A3A";
    ctx.fillRect(actor.x + s * px - 7, by, 14, GROUND_Y - by);
  }
  ctx.fillStyle = DIM;
  roundRect(ctx, actor.x - half, by - 9, half * 2, 18, 9);
  ctx.fill();
}

function drawProps(ctx, beat, t) {
  const actions = beat.actors.map((a) => a.action);
  const xs = beat.actors.map((a) => a.x);
  const n = beat.actors.length;
  const has = (a) => actions.includes(a);
  if (has("pullup")) {
    for (const actor of beat.actors) if (actor.action === "pullup") drawRack(ctx, actor, beat);
  }
  if (has("save")) jar(ctx, n <= 2 ? 700 : 950, GROUND_Y - 8);
  if (has("money")) jar(ctx, n <= 2 ? 810 : 930, GROUND_Y - 8);
  if (has("grow")) barsChart(ctx, [170, 310, 450, 590, 730, 880], GROUND_Y, [90, 130, 175, 220, 270, 325]);
  if (has("count")) barsChart(ctx, [170, 310, 450, 590, 730, 880], GROUND_Y, [70, 105, 150, 190, 235, 275]);
  if (has("climb")) stairs(ctx);
  if (has("write")) {
    ctx.strokeStyle = WHITE; ctx.lineWidth = 6;
    roundRect(ctx, 488, 1250, 104, 132, 8); ctx.stroke();
    for (const [y, w] of [[1280, 64], [1310, 64], [1340, 44]]) line(ctx, 508, y, 508 + w, y, DIM, 4);
  }
  if (has("hold")) {
    ctx.strokeStyle = WHITE; ctx.lineWidth = 6;
    roundRect(ctx, 492, 1262, 96, 86, 10); ctx.stroke();
    ctx.beginPath(); ctx.moveTo(528, 1262); ctx.quadraticCurveTo(540, 1238, 552, 1262); ctx.stroke();
  }
  if (has("work")) {
    line(ctx, 600, 1540, 720, 1300, DIM, 7);
    ctx.strokeStyle = WHITE; ctx.lineWidth = 5; ctx.lineJoin = "round";
    ctx.beginPath(); ctx.moveTo(690, 1285); ctx.lineTo(754, 1312); ctx.lineTo(742, 1342); ctx.lineTo(678, 1312); ctx.closePath(); ctx.stroke();
  }
  if (has("chop")) {
    line(ctx, 790, 1548, 840, 1548, DIM, 8);
    ctx.strokeStyle = WHITE; ctx.lineWidth = 5; ctx.lineJoin = "round";
    ctx.beginPath(); ctx.moveTo(750, 1250); ctx.lineTo(820, 1210); ctx.lineTo(838, 1250); ctx.lineTo(770, 1290); ctx.closePath(); ctx.stroke();
  }
  if (has("stop")) circle(ctx, 540, 1070, 150, "#3A2A10", 5);
  if (has("celebrate")) {
    for (const x of [220, 380, 700, 860]) { circle(ctx, x, 1040, 24, YELLOW, 5); text(ctx, "$", x, 1040 + 10, 30, YELLOW, "bold", 100); }
  }
  if (has("leak")) {
    const start = beat.start, dur = Math.max(0.2, beat.end - beat.start);
    [[170, 0.0], [300, 0.25], [780, 0.1], [900, 0.38]].forEach(([cx, delay]) => {
      const k = Math.max(0, Math.min(1, (t - start) / Math.max(0.2, dur * (0.75 - delay) + 0.1)));
      if (t < start) return;
      const cy = 960 + (1490 - 960) * k;
      circle(ctx, cx, cy, 24, YELLOW, 5);
      text(ctx, "$", cx, cy + 10, 30, YELLOW, "bold", 100);
    });
  }
}

function drawChrome(ctx, plan) {
  const title = (plan.title || []).map((s) => String(s).toUpperCase()).slice(0, 2);
  let ty = 205.0;
  if (title.length) {
    const size = title.length === 1 ? 104.0 : 92.0;
    title.forEach((lineTxt, j) => text(ctx, lineTxt, 540, ty + j * (size + 6), size, WHITE, "bold", 960));
    ty += title.length * (size + 6);
  }
  if (plan.subtitle) text(ctx, String(plan.subtitle).toUpperCase(), 540, ty + 6, 34, GREY, "normal", 900);
  if (plan.handle) text(ctx, String(plan.handle), 540, 1872, 28, "#8A8A8A", "normal", 900);
}

function drawBeatChrome(ctx, beat) {
  const header = String(beat.args?.header || "").trim();
  if (header) text(ctx, header.toUpperCase(), 540, 680, 62, YELLOW, "bold", 940, 8);
  beat.actors.forEach((actor, k) => {
    if (!actor.label) return;
    const n = beat.actors.length;
    const size = n === 1 ? 42 : n === 2 ? 34 : 29;
    const maxW = n === 1 ? 420 : n === 2 ? 300 : 210;
    text(ctx, actor.label, actor.x, GROUND_Y + (n === 1 ? 46 : 30), size, WHITE, "bold", maxW, 6);
  });
}

function drawCaptions(ctx, plan, t) {
  for (const [a, b, raw] of plan.chunks || []) {
    if (t + 1e-6 < a || t >= b) continue;
    let s = String(raw || "").trim().toUpperCase();
    if (!s) continue;
    const size = s.length <= 18 ? 68 : s.length <= 26 ? 60 : 52;
    let lines = [s];
    if (s.length > 24 && s.includes(" ")) {
      const words = s.split(" ");
      let best = 1, bestDiff = 1e9;
      for (let k = 1; k < words.length; k++) {
        const diff = Math.abs(words.slice(0, k).join(" ").length - s.length / 2);
        if (diff < bestDiff) { best = k; bestDiff = diff; }
      }
      lines = [words.slice(0, best).join(" "), words.slice(best).join(" ")];
    }
    const baseY = lines.length === 1 ? 1756.0 : 1722.0;
    lines.forEach((lineTxt, i) => text(ctx, lineTxt, 540, baseY + i * (size + 4), size, YELLOW, "bold", 980, 10));
    break;
  }
}

// ---------------------------------------------------------------------------
// Plans
// ---------------------------------------------------------------------------
function clipPlan() {
  const actor = {
    action: "pullup", label: "", x: 540, y: 1520, scale: 1.2,
    initial: {}, tracks: {},
  };
  return {
    mode: "clip", width: W, height: H, fps: FPS, duration: 10.0, frames: 300,
    title: ["PULL-UP PROOF"], subtitle: "OPENBONE RIG  \u2022  STEP 0", handle: "",
    beats: [{ index: 0, start: 0.5, end: 9.8, duration: 9.3, scene: "one", args: { header: "HANDS ON THE BAR" }, action: "pullup", actors: [actor] }],
    chunks: [
      [0.7, 3.3, "HANDS LOCKED TO THE BAR"],
      [3.7, 6.4, "CHIN CLEARLY ABOVE THE BAR"],
      [6.8, 9.5, "BODY STRAIGHT AND UPRIGHT"],
    ],
  };
}

function activeBeat(plan, t) {
  for (const b of plan.beats) if (t >= b.start - 1e-6 && t < b.end - 1e-6) return b;
  return null;
}

function ensureContext(canvas) {
  if (renderCtx.canvas === canvas) return;
  renderCtx.canvas = canvas;
  renderCtx.ctx = canvas.getContext("2d");
  renderCtx.renderer = new CanvasRenderer(renderCtx.ctx, () => null);
  while (skeletons.length < 3) skeletons.push(new Skeleton(actorDoc));
}

function drawFrame(ctx, plan, t, clip) {
  const beat = activeBeat(plan, t);
  ctx.setTransform(1, 0, 0, 1, 0, 0);
  ctx.globalAlpha = 1;
  drawBackground(ctx);
  drawChrome(ctx, plan);
  if (beat) {
    drawProps(ctx, beat, t);
    const localT = Math.max(0, Math.min(beat.duration, t - beat.start));
    beat.actors.slice(0, 3).forEach((actor, k) => {
      const sk = skeletons[k];
      sk.setToSetupPose();
      sk.x = actor.x;
      sk.y = H - actor.y;
      sk.scaleX = actor.scale;
      sk.scaleY = actor.scale;
      poseActor(sk, actor, localT, beat.duration, k, clip);
      renderCtx.renderer.render(sk, { clear: false });
      ctx.setTransform(1, 0, 0, 1, 0, 0);
    });
    drawBeatChrome(ctx, beat);
  }
  drawCaptions(ctx, plan, t);
}

// ---------------------------------------------------------------------------
// CLI
// ---------------------------------------------------------------------------
function parseArgs(argv) {
  const out = {};
  for (let i = 2; i < argv.length; i++) {
    const a = argv[i];
    if (a === "--clip") out.clip = true;
    else if (a === "--plan") out.plan = argv[++i];
    else if (a === "--out") out.out = argv[++i];
    else if (a === "--audio") out.audio = argv[++i];
    else if (a === "--still") out.still = Number(argv[++i]);
    else if (a === "--preset") out.preset = argv[++i];
  }
  return out;
}

function ffmpeg(args, label) {
  const p = spawn("ffmpeg", args, { stdio: ["pipe", "ignore", "pipe"] });
  let err = "";
  p.stderr.on("data", (d) => { err += d.toString(); if (err.length > 20000) err = err.slice(-20000); });
  p.on("error", (e) => { console.error(label, e); });
  return { p, getErr: () => err };
}

async function main() {
  const args = parseArgs(process.argv);
  if (!args.out) throw new Error("--out is required");
  const plan = args.clip ? clipPlan() : JSON.parse(readFileSync(path.resolve(args.plan || "probe_plan.json"), "utf8"));
  mkdirSync(path.dirname(path.resolve(args.out)), { recursive: true });
  const canvas = createCanvas(W, H);
  ensureContext(canvas);
  const ctx = canvas.getContext("2d");

  if (args.still !== undefined) {
    drawFrame(ctx, plan, args.still, plan.mode === "clip");
    writeFileSync(args.out, canvas.toBuffer("image/png"));
    console.log("still", args.still, args.out);
    return;
  }

  const frames = plan.frames || Math.round(plan.duration * plan.fps);
  const preset = args.preset || "medium";
  const ffArgs = [
    "-v", "error", "-y",
    "-f", "rawvideo", "-pix_fmt", "rgba", "-s", `${W}x${H}`, "-r", String(FPS), "-i", "-",
    "-c:v", "libx264", "-preset", preset, "-crf", "20", "-pix_fmt", "yuv420p",
    "-movflags", "+faststart", "-an", args.out,
  ];
  const enc = ffmpeg(ffArgs, "ffmpeg");
  let ffErr = "";
  enc.p.stderr.on("data", () => {});
  const done = new Promise((resolve, reject) => {
    enc.p.on("close", (code) => code === 0 ? resolve() : reject(new Error("ffmpeg failed " + code + ": " + enc.getErr())));
    enc.p.on("error", reject);
  });
  const t0 = performance.now();
  for (let i = 0; i < frames; i++) {
    const t = i / FPS;
    drawFrame(ctx, plan, t, plan.mode === "clip");
    const raw = canvas.data();
    if (!enc.p.stdin.write(raw)) await once(enc.p.stdin, "drain");
  }
  enc.p.stdin.end();
  await done;
  const pictureSeconds = (performance.now() - t0) / 1000;
  console.log(JSON.stringify({ mode: plan.mode, frames, picture_seconds: +pictureSeconds.toFixed(2), output: args.out, preset }));
  const statsPath = args.out.replace(/\.mp4$/i, ".stats.json");
  const stats = { mode: plan.mode, frames, picture_seconds: +pictureSeconds.toFixed(2), preset, output: args.out };
  writeFileSync(statsPath, JSON.stringify(stats, null, 2));

  if (args.audio) {
    const tmp = args.out.replace(/\.mp4$/i, ".mux.mp4");
    const t1 = performance.now();
    const mux = ffmpeg(["-v", "error", "-y", "-i", args.out, "-i", args.audio,
      "-c:v", "copy", "-c:a", "aac", "-b:a", "160k", "-ar", "44100", "-ac", "2",
      "-shortest", "-movflags", "+faststart", tmp], "mux");
    mux.p.stdin.end();
    await new Promise((resolve, reject) => {
      mux.p.on("close", (code) => code === 0 ? resolve() : reject(new Error("mux failed " + code + ": " + mux.getErr())));
      mux.p.on("error", reject);
    });
    const fs = await import("node:fs");
    fs.renameSync(tmp, args.out);
    const muxSeconds = (performance.now() - t1) / 1000;
    console.log(JSON.stringify({ mode: plan.mode, frames, mux_seconds: +muxSeconds.toFixed(2), full_seconds: +(pictureSeconds + muxSeconds).toFixed(2), output: args.out }));
    writeFileSync(args.out.replace(/\.mp4$/i, ".stats.json"), JSON.stringify({
      mode: plan.mode, frames, picture_seconds: +pictureSeconds.toFixed(2),
      mux_seconds: +muxSeconds.toFixed(2), full_seconds: +(pictureSeconds + muxSeconds).toFixed(2),
      preset, output: args.out,
    }, null, 2));
  }
}

main().catch((e) => { console.error(e); process.exit(1); });
