// Build the per-frame actor timeline for a plan: scene expansion, crowd,
// layout transitions, action blending and per-actor phase.
import { actionPose, lerpPose, normalizeAction, phaseFor } from "./actions.mjs";
import { ease } from "./motion.mjs";

export const MAX_FIGURES = 6;
export const LAYOUT_BLEND = 0.9;
export const ACTION_BLEND = 0.35;

const CROWD_SCENES = new Set(["circle_people", "shovels"]);
const PAIR_SCENES = new Set(["two", "vs", "race"]);
const CROWD_ACTIONS = {
  circle_people: ["shrug", "stand", "wave", "hold"],
  shovels: ["work", "work", "chop", "work"],
};

export function layoutFor(scene, n, baseCount = n) {
  if (CROWD_SCENES.has(scene)) {
    // Main figure(s) in front, small background crowd behind and to the sides.
    const mainCount = Math.min(2, Math.max(1, baseCount));
    const xsMain = mainCount === 1 ? [540] : [405, 675];
    const out = [];
    for (let i = 0; i < mainCount; i++) out.push({ x: xsMain[i], y: 1508, scale: mainCount === 1 ? 1.08 : 0.92, crowd: false });
    // Keep every crowd figure inside the frame and clear of the main figure(s).
    const crowdXs = [80, 200, 880, 1000];
    for (let i = mainCount; i < n; i++) {
      out.push({ x: crowdXs[(i - mainCount) % crowdXs.length], y: 1512, scale: 0.42, crowd: true });
    }
    return out;
  }
  if (n <= 1) return [{ x: 540, y: 1520, scale: 1.2, crowd: false }];
  if (n === 2) return [{ x: 356, y: 1470, scale: 0.92, crowd: false }, { x: 724, y: 1470, scale: 0.92, crowd: false }];
  const xs = n === 3 ? [216, 540, 864] : [150, 330, 510, 690, 870, 960].slice(0, n);
  return xs.map((x) => ({ x, y: 1470, scale: n === 3 ? 0.70 : 0.60, crowd: false }));
}

// Keep the writer's actor plan untouched, then fill in the scene requirements.
export function expandBeat(beat, beatIndex = 0) {
  const scene = String(beat.scene || "one");
  const raw = Array.isArray(beat.actors) && beat.actors.length ? beat.actors : [{ action: beat.action || "stand", label: "" }];
  const base = raw.slice(0, 3).map((a) => ({
    action: normalizeAction(typeof a === "string" ? a : a.action),
    label: typeof a === "string" ? "" : String(a.label || ""),
    crowd: false,
  }));
  let list = base.slice();
  if (PAIR_SCENES.has(scene) && list.length < 2) {
    list.push({ action: list[0].action === "walk" ? "walk" : (scene === "race" ? "run" : list[0].action), label: "", crowd: false });
  }
  if (CROWD_SCENES.has(scene)) {
    const target = Math.min(MAX_FIGURES, Math.max(5, list.length + 1));
    const pool = CROWD_ACTIONS[scene] || ["stand"];
    let j = 0;
    while (list.length < target) {
      list.push({ action: pool[j % pool.length], label: "", crowd: true });
      j++;
    }
  }
  list = list.slice(0, MAX_FIGURES);
  const layout = layoutFor(scene, list.length, base.length);
  return list.map((a, k) => ({
    ...a,
    slot: k,
    x: layout[k].x, y: layout[k].y, scale: layout[k].scale,
    crowd: a.crowd || layout[k].crowd,
    phase: phaseFor(k, beatIndex),
  }));
}

function layoutLerp(a, b, t) {
  return {
    x: a.x + (b.x - a.x) * t,
    y: a.y + (b.y - a.y) * t,
    scale: a.scale + (b.scale - a.scale) * t,
  };
}
function layoutDiff(a, b) {
  return Math.abs(a.x - b.x) > 1e-6 || Math.abs(a.y - b.y) > 1e-6 || Math.abs(a.scale - b.scale) > 1e-6;
}

export function activeBeat(plan, t) {
  for (const b of plan.beats) if (t >= b.start - 1e-6 && t < b.end - 1e-6) return b;
  return null;
}

// Returns { frames, beats, specs } where frames[f].actors is in draw order
// (crowd behind main figures) and each actor frame has pose, layout, opacity.
export function buildTimeline(plan) {
  const fps = plan.fps || 30;
  const frames = plan.frames || Math.round((plan.duration || 0) * fps);
  const clip = plan.mode === "clip";
  const specsByIndex = plan.beats.map((b, i) => expandBeat(b, b.index ?? i));
  const states = Array.from({ length: MAX_FIGURES }, () => ({
    active: false, action: null, elapsed: 0, pose: null,
    layout: null, targetLayout: null, layoutFrom: null, layoutT: 0,
    blendFrom: null, blendT: 0, beatIndex: null, phase: 0,
  }));
  const out = new Array(frames);

  for (const beat of plan.beats) {
    const idx = beat.index ?? plan.beats.indexOf(beat);
    const specs = specsByIndex[idx] || expandBeat(beat, idx);
    const crowdBeat = CROWD_SCENES.has(String(beat.scene || ""));
    const f0 = Math.max(0, Math.ceil((beat.start - 1e-9) * fps));
    const f1 = Math.min(frames, Math.ceil((beat.end - 1e-9) * fps));
    for (let f = f0; f < f1; f++) {
      const t = f / fps;
      const localT = Math.max(0, t - beat.start);
      const dt = 1 / fps;
      const draw = [];
      for (const spec of specs) {
        const st = states[spec.slot];
        const targetLayout = { x: spec.x, y: spec.y, scale: spec.scale };
        const newBeat = st.beatIndex !== idx;
        if (!st.active) {
          st.active = true;
          st.action = spec.action;
          st.phase = spec.phase;
          st.elapsed = localT;
          st.pose = actionPose(spec.action, st.elapsed, spec.slot, { clip, phase: st.phase });
          st.layout = { ...targetLayout };
          st.targetLayout = { ...targetLayout };
          st.layoutFrom = null; st.layoutT = 0;
          st.blendFrom = null; st.blendT = 0;
          st.beatIndex = idx;
        } else {
          if (newBeat && crowdBeat) {
            // Enter a crowd scene directly in its final slots. Sliding old slot
            // layouts across a crowd makes figures overlap at the beat start.
            st.layout = { ...targetLayout };
            st.targetLayout = { ...targetLayout };
            st.layoutFrom = null; st.layoutT = 0;
          } else if (newBeat && layoutDiff(st.layout, targetLayout)) {
            st.layoutFrom = { ...st.layout };
            st.targetLayout = { ...targetLayout };
            st.layoutT = 0;
          }
          if (newBeat) {
            if (st.action === spec.action) {
              st.elapsed += dt; // continue the move across the beat boundary
              st.blendFrom = null; st.blendT = 0;
            } else {
              // A pull-up beat starts with hands already locked on the bar.
              // Never blend the hands in from the previous beat's free pose.
              st.blendFrom = spec.action === "pullup" ? null : { ...st.pose };
              st.blendT = 0;
              st.elapsed = localT;
              st.action = spec.action;
              st.phase = spec.phase;
            }
            st.beatIndex = idx;
          } else {
            st.elapsed += dt;
          }
          if (st.layoutFrom) {
            st.layoutT += dt;
            const q = Math.min(1, st.layoutT / LAYOUT_BLEND);
            st.layout = layoutLerp(st.layoutFrom, st.targetLayout, ease("sineInOut", q));
            if (q >= 1) { st.layout = { ...st.targetLayout }; st.layoutFrom = null; }
          } else {
            st.layout = { ...st.targetLayout };
          }
          const rawPose = actionPose(spec.action, st.elapsed, spec.slot, { clip, phase: st.phase });
          if (st.blendFrom) {
            st.blendT += dt;
            const q = Math.min(1, st.blendT / ACTION_BLEND);
            st.pose = lerpPose(st.blendFrom, rawPose, ease("sineInOut", q));
            if (q >= 1) { st.pose = rawPose; st.blendFrom = null; }
          } else {
            st.pose = rawPose;
          }
        }
        draw.push({
          slot: spec.slot, action: spec.action, label: spec.label, crowd: spec.crowd,
          x: st.layout.x, y: st.layout.y, scale: st.layout.scale,
          opacity: 1, pose: st.pose, phase: spec.phase,
        });
      }
      // Draw crowd behind main figures; keep stable slot order within each group.
      draw.sort((a, b) => (a.crowd === b.crowd ? a.slot - b.slot : (a.crowd ? -1 : 1)));
      if (!out[f]) out[f] = { actors: [] };
      out[f].actors = draw;
    }
  }
  // Frames outside any beat keep an empty actor list (same as the old renderer).
  for (let f = 0; f < frames; f++) if (!out[f]) out[f] = { actors: [] };
  return { fps, frames, beats: plan.beats, specsByIndex, framesData: out };
}

export function timelineAt(timeline, t) {
  const f = Math.max(0, Math.min(timeline.frames - 1, Math.floor(t * timeline.fps + 1e-6)));
  return timeline.framesData[f] || { actors: [] };
}
