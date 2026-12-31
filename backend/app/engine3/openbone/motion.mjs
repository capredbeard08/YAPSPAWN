// Pull-up height curve shared by the renderer and the geometry check.
// Character space is y up: root 36 at the bottom, 172 at the top; bar at 500.
export const PULLUP = {
  barY: 500,
  gripX: 82,
  rootBottom: 36,
  rootTop: 172,
  travel: 136,
};

const clamp01 = (v) => (v < 0 ? 0 : v > 1 ? 1 : v);
export const smooth = (t) => {
  t = clamp01(t);
  return t * t * (3 - 2 * t);
};
export const ease = (name, t) => {
  t = clamp01(t);
  switch (name) {
    case "linear": return t;
    case "sineInOut": return (1 - Math.cos(Math.PI * t)) / 2;
    case "easeOut": return 1 - Math.pow(1 - t, 3);
    case "easeIn": return t * t * t;
    case "easeInOut": return t < 0.5 ? 4 * t * t * t : 1 - Math.pow(-2 * t + 2, 3) / 2;
    default: return (1 - Math.cos(Math.PI * t)) / 2;
  }
};

// Root height for a timed pull-up beat. Every cycle starts and ends at the
// bottom; the top hold keeps the chin visibly above the bar.
export function pullupRoot(localT, duration, idx = 0, clip = false) {
  const target = clip ? 3.1 : 3.0 + 0.35 * idx;
  const cycles = Math.max(1, Math.round(Math.max(1.6, duration - 0.05) / target));
  const cd = duration / cycles;
  const p = (((localT % cd) + cd) % cd) / cd;
  const up0 = 0.06, up1 = 0.46, down0 = 0.58, down1 = 0.96;
  let s;
  if (p <= up0) s = 0;
  else if (p < up1) s = smooth((p - up0) / (up1 - up0));
  else if (p <= down0) s = 1;
  else if (p < down1) s = 1 - smooth((p - down0) / (down1 - down0));
  else s = 0;
  return PULLUP.rootBottom + PULLUP.travel * s;
}
