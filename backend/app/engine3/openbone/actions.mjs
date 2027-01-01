// Engine 3 OpenBone action library.
// Ported from anime.py (`_moves`) plus the extra moves requested for Step 1/2.
// Poses use the same y-down character units as the animeStudio rig and convert
// to the OpenBone y-up rig in p(). Actions are cyclic keyframes with smooth
// (sineInOut) segments so a pose carried across a beat boundary never snaps.
import { ease, smooth } from "./motion.mjs";

export const ARM_LEN = 77.6659513557904 + 78.40918313565064;
export const LEG_LEN = 90.08884503644165 + 92.02173656261874;
export const REST_HAND_L = [-54, 164], REST_HAND_R = [54, 164];
export const REST_FOOT_L = [-18, 8], REST_FOOT_R = [18, 8];
export const PULLUP = { barY: 500, gripX: 82, rootBottom: 36, rootTop: 172, travel: 136 };

const clamp = (v, lo, hi) => (v < lo ? lo : v > hi ? hi : v);
const mod = (v, m) => ((v % m) + m) % m;

// y-down pose builder (same arguments as anime.pose) -> y-up OpenBone pose.
export function p(o = {}) {
  const rootX = o.root_x ?? 0;
  const rootYDown = o.root_y ?? 0;
  const rootUp = -rootYDown;
  const handMix = o.hand_mix ?? 1;
  const footMix = o.foot_mix ?? 1;
  const handL = o.handL ? [o.handL[0], -o.handL[1]] : [REST_HAND_L[0] + rootX, REST_HAND_L[1] + rootUp];
  const handR = o.handR ? [o.handR[0], -o.handR[1]] : [REST_HAND_R[0] + rootX, REST_HAND_R[1] + rootUp];
  const footL = o.footL ? [o.footL[0], -o.footL[1]] : [REST_FOOT_L[0] + rootX, REST_FOOT_L[1] - Math.min(0, rootYDown)];
  const footR = o.footR ? [o.footR[0], -o.footR[1]] : [REST_FOOT_R[0] + rootX, REST_FOOT_R[1] - Math.min(0, rootYDown)];
  return {
    rootX, rootUp,
    hipsRot: 90 + (o.hips ?? 0),
    spineRot: -(o.spine ?? 0),
    headRot: -(o.head ?? 0),
    handL, handR, footL, footR,
    handMix, footMix,
  };
}

export const REST = p();

export function lerpPose(a, b, t) {
  const m = (x, y) => x + (y - x) * t;
  return {
    rootX: m(a.rootX, b.rootX), rootUp: m(a.rootUp, b.rootUp),
    hipsRot: m(a.hipsRot, b.hipsRot), spineRot: m(a.spineRot, b.spineRot), headRot: m(a.headRot, b.headRot),
    handL: [m(a.handL[0], b.handL[0]), m(a.handL[1], b.handL[1])],
    handR: [m(a.handR[0], b.handR[0]), m(a.handR[1], b.handR[1])],
    footL: [m(a.footL[0], b.footL[0]), m(a.footL[1], b.footL[1])],
    footR: [m(a.footR[0], b.footR[0]), m(a.footR[1], b.footR[1])],
    handMix: m(a.handMix, b.handMix), footMix: m(a.footMix, b.footMix),
  };
}

export function poseDiff(a, b) {
  let d = 0;
  for (const key of ["rootX", "rootUp", "hipsRot", "spineRot", "headRot", "handMix", "footMix"]) d = Math.max(d, Math.abs(a[key] - b[key]));
  for (const key of ["handL", "handR", "footL", "footR"]) {
    d = Math.max(d, Math.abs(a[key][0] - b[key][0]), Math.abs(a[key][1] - b[key][1]));
  }
  return d;
}

// Build cyclic keyframes from anime-style repeat templates: [start, duration, pose, ease].
export function makeAction(period, initial, templates) {
  const keys = [{ at: 0, pose: initial, ease: "sineInOut" }];
  let cur = initial, lastAt = 0;
  for (const [fs, fd, target, e] of templates) {
    const start = clamp(fs, 0, 1), end = clamp(fs + fd, 0, 1);
    if (start > lastAt + 1e-6) keys.push({ at: start, pose: cur, ease: "sineInOut" });
    if (end > lastAt + 1e-6) {
      keys.push({ at: end, pose: target, ease: e || "sineInOut" });
      cur = target;
      lastAt = end;
    }
  }
  if (lastAt < 1 - 1e-6) keys.push({ at: 1, pose: initial, ease: "sineInOut" });
  keys.sort((a, b) => a.at - b.at);
  return { period, initial, keys };
}

function sampleKeys(action, t, phase = 0) {
  const u = mod(t / action.period + phase, 1);
  const keys = action.keys;
  for (let i = 1; i < keys.length; i++) {
    const k1 = keys[i];
    if (u <= k1.at + 1e-9) {
      const k0 = keys[i - 1];
      const span = Math.max(1e-6, k1.at - k0.at);
      const q = clamp((u - k0.at) / span, 0, 1);
      return lerpPose(k0.pose, k1.pose, ease(k1.ease, q));
    }
  }
  return keys[keys.length - 1].pose;
}

// ---------------------------------------------------------------------------
// Ported animeStudio actions (same pose values as anime.py `_moves`).
// ---------------------------------------------------------------------------
const A = {};
const add = (name, period, initial, templates) => { A[name] = makeAction(period, initial, templates); };

// Climb: same alternating reach as anime.py, returned smoothly to the start.
{
  const a = p({ footL: [-24, -80], handR: [58, -356], handL: [-72, -200], spine: 4 });
  const b = p({ footR: [24, -80], handL: [-58, -356], handR: [72, -200], spine: 4 });
  add("climb", 1.1, a, [[0.0, 0.08, a, "sineInOut"], [0.48, 0.34, b, "sineInOut"], [0.84, 0.16, a, "sineInOut"]]);
}
{
  const a = p({ handR: [48, -345], handL: [-36, -265], head: -4, root_y: -4 });
  const b = p({ handR: [98, -330], handL: [-44, -230], head: 4, root_y: -8 });
  add("money", 1.6, REST, [[0.08, 0.30, a, "easeOut"], [0.42, 0.26, b, "sineInOut"], [0.72, 0.22, REST, "sineInOut"]]);
}
{
  const a = p({ handR: [92, -180], handL: [-54, -164], spine: 8, head: 5 });
  const b = p({ handR: [84, -200], spine: 10, head: 6 });
  add("save", 1.5, REST, [[0.06, 0.28, a, "easeInOut"], [0.36, 0.12, b, "easeOut"], [0.50, 0.32, REST, "sineInOut"]]);
}
{
  const a = p({ handL: [-34, -300], handR: [34, -300], spine: -3 });
  const b = p({ handL: [-96, -180], handR: [96, -180], spine: 5, head: 5, root_y: 5 });
  add("leak", 1.6, a, [[0.08, 0.22, a, "sineInOut"], [0.34, 0.34, b, "easeOut"], [0.74, 0.24, a, "sineInOut"]]);
}
{
  const a = p({ handL: [-104, -410], handR: [104, -410], root_y: -8, spine: -2 });
  const b = p({ handL: [-112, -438], handR: [112, -438], root_y: -15, spine: -4 });
  add("grow", 1.8, REST, [[0.06, 0.34, a, "easeOut"], [0.42, 0.28, b, "sineInOut"], [0.74, 0.22, REST, "sineInOut"]]);
}
{
  const a = p({ handR: [68, -345], handL: [-30, -250], head: -4 });
  const b = p({ handR: [104, -378], handL: [-34, -250], head: -7, root_y: -5 });
  const c = p({ handR: [84, -300], head: 2 });
  add("count", 1.3, a, [[0.0, 0.10, a, "easeInOut"], [0.16, 0.14, b, "easeOut"], [0.34, 0.12, c, "sineInOut"], [0.52, 0.14, a, "sineInOut"]]);
}
{
  const a = p({ handR: [22, -362], handL: [-48, -230], head: 8, spine: -2 });
  const b = p({ handR: [26, -370], handL: [-52, -225], head: -4, spine: -3 });
  add("think", 2.0, REST, [[0.06, 0.34, a, "easeOut"], [0.44, 0.34, b, "sineInOut"], [0.80, 0.18, REST, "sineInOut"]]);
}
{
  const a = p({ handR: [106, -352], handL: [-34, -230], head: -5, root_y: -3 });
  const b = p({ handR: [96, -334], handL: [-30, -220], head: -2, root_y: 0 });
  add("point", 1.7, REST, [[0.06, 0.22, a, "easeOut"], [0.34, 0.14, b, "sineInOut"], [0.52, 0.14, a, "sineInOut"], [0.72, 0.22, REST, "sineInOut"]]);
}
{
  const a = p({ handL: [-118, -298], handR: [118, -298], spine: -3, root_y: -4 });
  const b = p({ handL: [-104, -280], handR: [104, -280], spine: 2, root_y: 0 });
  add("present", 1.7, REST, [[0.06, 0.30, a, "easeOut"], [0.42, 0.26, b, "sineInOut"], [0.72, 0.22, REST, "sineInOut"]]);
}
{
  const a = p({ footL: [-24, -84], handR: [52, -205], handL: [-62, -190], spine: 2 });
  const b = p({ footR: [24, -84], handL: [-52, -205], handR: [62, -190], spine: 2 });
  add("walk", 0.95, REST, [[0.05, 0.20, a, "sineInOut"], [0.30, 0.15, REST, "sineInOut"], [0.55, 0.20, b, "sineInOut"], [0.80, 0.15, REST, "sineInOut"]]);
}
{
  const base = p({ spine: 8 });
  const a = p({ footL: [-28, -88], handR: [42, -332], handL: [-78, -240], spine: 10, head: -4 });
  const b = p({ footR: [28, -88], handL: [-42, -332], handR: [78, -240], spine: 10, head: -4 });
  add("run", 0.62, base, [[0.05, 0.22, a, "sineInOut"], [0.52, 0.22, b, "sineInOut"], [0.82, 0.14, base, "sineInOut"]]);
}
{
  const up = p({ handL: [-106, -428], handR: [106, -428], root_y: -104, foot_mix: 0, spine: -3 });
  const land = p({ root_y: 18, handL: [-66, -230], handR: [66, -230], foot_mix: 1, spine: 5 });
  add("jump", 1.5, REST, [[0.04, 0.10, p({ root_y: 16, handL: [-60, -220], handR: [60, -220], spine: 5 }), "easeInOut"],
    [0.16, 0.24, up, "easeOut"], [0.42, 0.24, land, "easeIn"], [0.68, 0.22, REST, "sineInOut"]]);
}
{
  const a = p({ handL: [-110, -432], handR: [110, -432], root_y: -12, foot_mix: 0, spine: -3, head: 4 });
  const b = p({ handL: [-114, -444], handR: [114, -444], root_y: -26, foot_mix: 0, spine: 3, head: -4 });
  add("celebrate", 0.9, REST, [[0.04, 0.20, a, "easeOut"], [0.26, 0.20, b, "sineInOut"], [0.50, 0.18, a, "sineInOut"], [0.70, 0.20, REST, "sineInOut"]]);
}
{
  const a = p({ handL: [-58, -286], handR: [58, -286], root_y: 34, foot_mix: 1, spine: 10, head: -6 });
  const b = p({ handL: [-66, -304], handR: [66, -304], root_y: 22, foot_mix: 1, spine: 14, head: -8 });
  add("push", 1.3, REST, [[0.06, 0.24, a, "easeInOut"], [0.32, 0.26, b, "easeOut"], [0.64, 0.26, REST, "sineInOut"]]);
}
{
  const a = p({ handR: [126, -332], handL: [-44, -210], head: -6, root_x: -8, spine: -3 });
  const b = p({ handR: [130, -344], handL: [-44, -210], head: 6, root_x: -10, spine: -4 });
  add("stop", 1.6, REST, [[0.05, 0.16, a, "easeOut"], [0.24, 0.16, b, "sineInOut"], [0.46, 0.18, a, "sineInOut"], [0.72, 0.22, REST, "sineInOut"]]);
}
{
  const a = p({ handL: [-130, -252], handR: [130, -252], head: 7, spine: -2, root_y: -10 });
  const b = p({ handL: [-122, -240], handR: [122, -240], head: 4, spine: 0, root_y: 0, foot_mix: 1 });
  add("shrug", 1.8, REST, [[0.06, 0.26, a, "easeOut"], [0.38, 0.20, b, "sineInOut"], [0.62, 0.30, REST, "sineInOut"]]);
}
{
  const a = p({ handR: [12, -308], handL: [-40, -252], spine: 8, head: 7 });
  const b = p({ handR: [28, -294], handL: [-40, -252], spine: 9, head: 8 });
  const c = p({ handR: [14, -286], handL: [-40, -252], spine: 9, head: 8 });
  add("write", 1.1, a, [[0.0, 0.10, a, "easeInOut"], [0.14, 0.10, b, "easeInOut"], [0.28, 0.10, c, "easeInOut"],
    [0.42, 0.10, b, "easeInOut"], [0.58, 0.10, a, "easeInOut"]]);
}
{
  const a = p({ handL: [-42, -262], handR: [42, -262], spine: 6, head: 4, root_y: 4 });
  const b = p({ handL: [-34, -286], handR: [34, -286], spine: 9, head: 5, root_y: 8 });
  add("give", 1.6, REST, [[0.06, 0.24, a, "easeOut"], [0.34, 0.24, b, "easeOut"], [0.64, 0.26, REST, "sineInOut"]]);
}
{
  const dig = p({ handL: [-14, -112], handR: [14, -112], root_y: 58, foot_mix: 1, spine: 6, head: 4 });
  const lift = p({ handL: [-36, -180], handR: [38, -300], root_y: 16, foot_mix: 1, spine: -4, head: -4 });
  add("work", 1.4, REST, [[0.04, 0.18, dig, "easeIn"], [0.26, 0.22, lift, "easeOut"], [0.54, 0.14, dig, "easeIn"], [0.72, 0.20, REST, "sineInOut"]]);
}
{
  const up = p({ handR: [74, -398], handL: [-46, -190], spine: -8, head: -5 });
  const down = p({ handR: [34, -146], handL: [-46, -180], spine: 12, root_y: 20, foot_mix: 1, head: 6 });
  add("chop", 1.2, REST, [[0.04, 0.18, up, "easeOut"], [0.26, 0.16, down, "easeIn"], [0.48, 0.22, REST, "sineInOut"]]);
}
{
  const a = p({ handL: [-122, -268], handR: [122, -268], footL: [-24, -70], root_x: -30 });
  const b = p({ handL: [-122, -274], handR: [122, -274], footR: [24, -70], root_x: 0 });
  const c = p({ handL: [-122, -268], handR: [122, -268], footL: [-24, -70], root_x: 30 });
  add("cross", 1.6, a, [[0.0, 0.30, b, "sineInOut"], [0.34, 0.30, c, "sineInOut"], [0.70, 0.12, c, "sineInOut"], [0.84, 0.16, a, "sineInOut"]]);
}
{
  const a = p({ handL: [-36, -272], handR: [36, -272], root_y: -3, spine: 2, head: 3 });
  const b = p({ handL: [-38, -266], handR: [38, -266], root_y: 2, spine: 4, head: 5 });
  add("hold", 1.9, REST, [[0.06, 0.28, a, "easeOut"], [0.40, 0.28, b, "sineInOut"], [0.72, 0.22, REST, "sineInOut"]]);
}
{
  const a = p({ root_y: -5, spine: -1, head: -2 });
  const b = p({ root_y: 1, spine: 1, head: 2 });
  add("stand", 2.6, REST, [[0.10, 0.35, a, "sineInOut"], [0.55, 0.35, b, "sineInOut"], [0.90, 0.10, REST, "sineInOut"]]);
}

// ---------------------------------------------------------------------------
// Extra moves named in the Step 1/2 brief.
// ---------------------------------------------------------------------------
{
  const down = p({ root_y: 78, handL: [-68, -232], handR: [68, -232], footL: [-22, -8], footR: [22, -8], spine: 10, head: 4 });
  add("squat", 2.0, REST, [[0.08, 0.28, down, "easeOut"], [0.40, 0.18, down, "sineInOut"], [0.60, 0.28, REST, "sineInOut"]]);
}
{
  const down = p({ root_y: 96, footL: [-28, -8], footR: [34, -8], handL: [-56, -206], handR: [58, -190], spine: 8, head: 5 });
  const up = p({ root_y: 42, footL: [-22, -8], footR: [26, -8], handL: [-52, -220], handR: [52, -214], spine: 3, head: 2 });
  add("kneel", 2.2, REST, [[0.08, 0.30, down, "easeOut"], [0.42, 0.20, down, "sineInOut"], [0.64, 0.26, up, "sineInOut"], [0.82, 0.16, REST, "sineInOut"]]);
}
{
  const sit = p({ root_y: 112, footL: [-30, -8], footR: [30, -8], handL: [-46, -128], handR: [46, -128], spine: 5, head: 2 });
  const slouch = p({ root_y: 116, footL: [-34, -8], footR: [34, -8], handL: [-46, -122], handR: [46, -122], spine: 8, head: 5 });
  add("sit", 2.5, REST, [[0.10, 0.30, sit, "easeOut"], [0.48, 0.24, slouch, "sineInOut"], [0.76, 0.20, sit, "sineInOut"]]);
}
{
  const a = p({ handR: [92, -418], handL: [-54, -164], head: -4 });
  const b = p({ handR: [132, -396], handL: [-54, -164], head: 4 });
  add("wave", 1.0, REST, [[0.06, 0.22, a, "easeOut"], [0.36, 0.20, b, "sineInOut"], [0.64, 0.20, a, "sineInOut"], [0.84, 0.12, REST, "sineInOut"]]);
}
{
  const wind = p({ handR: [88, -412], handL: [-50, -250], spine: -8, head: -4 });
  const release = p({ handR: [126, -338], handL: [-58, -220], spine: 12, head: 4, root_y: 4 });
  const follow = p({ handR: [72, -228], handL: [-42, -200], spine: 14, head: 6, root_y: 10 });
  add("throw", 1.4, REST, [[0.08, 0.22, wind, "easeOut"], [0.34, 0.14, release, "easeIn"], [0.50, 0.20, follow, "easeOut"], [0.78, 0.18, REST, "sineInOut"]]);
}
{
  // Hang: straight under the bar, feet off the ground, small leg swing.
  const base = { rootX: 0, rootUp: PULLUP.rootBottom, hipsRot: 90, spineRot: 0, headRot: 0,
    handL: [-PULLUP.gripX, PULLUP.barY], handR: [PULLUP.gripX, PULLUP.barY],
    footL: [-22, 8 + PULLUP.rootBottom], footR: [22, 8 + PULLUP.rootBottom], handMix: 1, footMix: 0 };
  const sway = { ...base, rootX: 0, rootUp: PULLUP.rootBottom + 4, headRot: 4,
    footL: [-18, 8 + PULLUP.rootBottom + 4], footR: [26, 8 + PULLUP.rootBottom + 4] };
  A.hang = makeAction(1.8, base, [[0.12, 0.30, sway, "sineInOut"], [0.56, 0.34, base, "sineInOut"]]);
}
{
  // Dip: hands on parallel bars, body lowers between the arms, feet off the floor.
  // Feet follow the root down (legs hang straight) while the hands stay on the bars.
  const top = p({ root_y: 22, foot_mix: 0, footL: [-18, 14], footR: [18, 14], handL: [-92, -262], handR: [92, -262], spine: 1 });
  const bottom = p({ root_y: 92, foot_mix: 0, footL: [-18, 84], footR: [18, 84], handL: [-92, -262], handR: [92, -262], spine: 3, head: 3 });
  add("dip", 2.0, top, [[0.08, 0.32, bottom, "sineInOut"], [0.48, 0.20, bottom, "sineInOut"], [0.72, 0.24, top, "sineInOut"]]);
}
{
  // Push-up: body held low, hands on the floor, elbows fold on the down phase.
  const high = p({ root_y: 134, foot_mix: 1, footL: [-64, -8], footR: [-78, -8],
    handL: [-72, -54], handR: [72, -54], spine: 10, head: -4 });
  const low = p({ root_y: 150, foot_mix: 1, footL: [-64, -8], footR: [-78, -8],
    handL: [-68, -40], handR: [68, -40], spine: 12, head: -4 });
  add("pushup", 1.8, high, [[0.08, 0.32, low, "sineInOut"], [0.50, 0.20, low, "sineInOut"], [0.74, 0.24, high, "sineInOut"]]);
}
{
  // Plank: low straight body line, hands and feet planted, small brace hold.
  const hold = p({ root_y: 134, foot_mix: 1, footL: [-64, -8], footR: [-78, -8],
    handL: [-72, -54], handR: [72, -54], spine: 10, head: -4 });
  const brace = p({ root_y: 138, foot_mix: 1, footL: [-64, -8], footR: [-78, -8],
    handL: [-71, -50], handR: [71, -50], spine: 11, head: -3 });
  add("plank", 2.2, hold, [[0.16, 0.24, brace, "sineInOut"], [0.58, 0.26, hold, "sineInOut"]]);
}
{
  // Sprint: faster, longer stride than run.
  const base = p({ spine: 13, head: -5 });
  const a = p({ footL: [-40, -90], handR: [46, -354], handL: [-88, -258], spine: 15, head: -5 });
  const b = p({ footR: [40, -90], handL: [-46, -354], handR: [88, -258], spine: 15, head: -5 });
  add("sprint", 0.46, base, [[0.04, 0.20, a, "sineInOut"], [0.50, 0.20, b, "sineInOut"], [0.82, 0.14, base, "sineInOut"]]);
}
{
  const air = p({ root_y: -72, foot_mix: 0, handL: [-104, -418], handR: [104, -418], spine: -4, head: 4 });
  const down = p({ root_y: 16, foot_mix: 1, handL: [-82, -252], handR: [82, -252], spine: 6, head: 4 });
  add("fall", 1.25, air, [[0.10, 0.35, down, "easeIn"], [0.56, 0.28, air, "sineInOut"]]);
}
{
  const air = p({ root_y: -24, foot_mix: 0, handL: [-84, -336], handR: [84, -336], spine: 2 });
  const crouch = p({ root_y: 54, foot_mix: 1, footL: [-24, -8], footR: [24, -8], handL: [-74, -238], handR: [74, -238], spine: 12, head: 5 });
  add("land", 1.6, air, [[0.06, 0.18, crouch, "easeOut"], [0.44, 0.20, crouch, "sineInOut"], [0.72, 0.26, REST, "sineInOut"]]);
}
{
  const center = p({ spine: 0, head: 0, handL: [-54, -164], handR: [54, -164] });
  const left = p({ spine: -4, head: -18, handR: [64, -376], handL: [-52, -210] });
  const right = p({ spine: 4, head: 18, handL: [-64, -376], handR: [52, -210] });
  add("lookaround", 2.4, center, [[0.10, 0.26, left, "sineInOut"], [0.46, 0.26, right, "sineInOut"], [0.80, 0.18, center, "sineInOut"]]);
}

export const PORTED_ACTIONS = ["pullup", "climb", "money", "save", "leak", "grow", "count", "think", "point", "present",
  "walk", "run", "jump", "celebrate", "push", "stop", "shrug", "write", "give", "work", "chop", "cross", "hold", "stand"];
export const EXTRA_MOVES = ["squat", "kneel", "sit", "wave", "throw", "hang", "dip", "pushup", "plank", "sprint", "fall", "land", "lookaround"];
export const ACTIONS = [...PORTED_ACTIONS, ...EXTRA_MOVES];

const ALIASES = {
  pull_up: "pullup", pullups: "pullup", pullup: "pullup", "chin-up": "pullup", chinup: "pullup",
  push_up: "pushup", pushup: "pushup", "push-up": "pushup",
  look_around: "lookaround", "look-around": "lookaround", lookaround: "lookaround",
  sit_down: "sit", kneel_down: "kneel", sprint: "sprint", run_fast: "sprint",
};
export function normalizeAction(name) {
  const key = String(name || "").trim().toLowerCase().replace(/ /g, "_");
  const mapped = ALIASES[key] || key;
  return mapped in A || mapped === "pullup" ? mapped : "stand";
}
export function hasAction(name) {
  const key = normalizeAction(name);
  return key === "pullup" || key in A;
}

function pullupAt(elapsed, idx, options = {}) {
  const target = options.clip ? 3.1 : 1.45 + 0.22 * idx;
  const offset = options.clip ? 0 : 0.35 * idx;
  const u = mod((elapsed + offset) / target, 1);
  const up0 = 0.06, up1 = 0.46, down0 = 0.58, down1 = 0.96;
  let s;
  if (u <= up0) s = 0;
  else if (u < up1) s = smooth((u - up0) / (up1 - up0));
  else if (u <= down0) s = 1;
  else if (u < down1) s = 1 - smooth((u - down0) / (down1 - down0));
  else s = 0;
  const rootUp = PULLUP.rootBottom + PULLUP.travel * s;
  return {
    rootX: 0, rootUp, hipsRot: 90, spineRot: 0, headRot: 0,
    handL: [-PULLUP.gripX, PULLUP.barY], handR: [PULLUP.gripX, PULLUP.barY],
    footL: [-18, 8 + rootUp], footR: [18, 8 + rootUp], handMix: 1, footMix: 0,
  };
}

// Phase gives each figure its own timing so figures never move in lockstep.
export function actionPose(name, elapsed, idx = 0, options = {}) {
  const key = normalizeAction(name);
  if (key === "pullup") return pullupAt(elapsed, idx, options);
  const action = A[key] || A.stand;
  const phase = options.phase ?? ((idx * 0.19 + (options.offset ?? 0)) % 1);
  return sampleKeys(action, elapsed, phase);
}

export function actionPeriod(name, idx = 0, options = {}) {
  const key = normalizeAction(name);
  if (key === "pullup") return options.clip ? 3.1 : 1.45 + 0.22 * idx;
  return (A[key] || A.stand).period;
}

export function phaseFor(idx, beatIndex = 0) {
  return mod(idx * 0.19 + beatIndex * 0.07, 1);
}
