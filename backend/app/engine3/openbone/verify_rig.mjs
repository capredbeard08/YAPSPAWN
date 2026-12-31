// Geometry check for the Step 0 pull-up: uses the OpenBone-solved bones.
import { readFileSync, writeFileSync, mkdirSync } from "node:fs";
import { fileURLToPath } from "node:url";
import path from "node:path";
import { parseDocument } from "@openbone/core";
import { Skeleton } from "@openbone/runtime";
import { pullupRoot, PULLUP } from "./motion.mjs";

const HERE = path.dirname(fileURLToPath(import.meta.url));
const doc = parseDocument(new Uint8Array(readFileSync(path.join(HERE, "actor.obone"))));
const sk = new Skeleton(doc);
const rad = (d) => (d * Math.PI) / 180;
const deg = (r) => (r * 180) / Math.PI;

function tip(name) {
  const b = sk.findBone(name);
  return [b.worldX + Math.cos(rad(b.worldRotation)) * b.data.length,
          b.worldY + Math.sin(rad(b.worldRotation)) * b.data.length];
}
function jointAngle(shoulder, hand, l1, l2) {
  const d = Math.hypot(hand[0] - shoulder[0], hand[1] - shoulder[1]);
  const c = (l1 * l1 + l2 * l2 - d * d) / (2 * l1 * l2);
  return deg(Math.acos(Math.max(-1, Math.min(1, c))));
}
function solve(rootUp) {
  sk.setToSetupPose();
  const hp = sk.constraintValues.get("head_follow");
  if (hp) hp.mix = 0;
  const root = sk.findBone("root");
  root.x = 0; root.y = rootUp;
  sk.findBone("hips").rotation = 90;
  sk.findBone("spine").rotation = 0;
  sk.findBone("head").rotation = 0;
  for (const [name, rest, x, y] of [
    ["target_handL", PULLUP.gripX, -PULLUP.gripX, PULLUP.barY],
    ["target_handR", PULLUP.gripX, PULLUP.gripX, PULLUP.barY],
  ]) {
    const b = sk.findBone(name);
    b.x = x; b.y = y - rootUp;
  }
  sk.update(0); sk.updateWorldTransform();

  const upperL = sk.findBone("armL_upper"), foreL = sk.findBone("armL_fore");
  const upperR = sk.findBone("armR_upper"), foreR = sk.findBone("armR_fore");
  const shoulderL = [upperL.worldX, upperL.worldY], shoulderR = [upperR.worldX, upperR.worldY];
  const elbowL = [foreL.worldX, foreL.worldY], elbowR = [foreR.worldX, foreR.worldY];
  const handL = tip("armL_fore"), handR = tip("armR_fore");
  const l1 = upperL.data.length, l2 = foreL.data.length;
  const head = sk.findBone("head");
  const headCenter = [head.worldX + Math.cos(rad(head.worldRotation)) * 66,
                      head.worldY + Math.sin(rad(head.worldRotation)) * 66];
  const chinY = headCenter[1] - 34;
  const footL = tip("legL_fore"), footR = tip("legR_fore");
  const spine = sk.findBone("spine");
  return {
    rootUp, shoulderL, shoulderR, elbowL, elbowR, handL, handR,
    chinY, footL, footR, spineWorld: spine.worldRotation,
    elbowAngleL: jointAngle(shoulderL, handL, l1, l2),
    elbowAngleR: jointAngle(shoulderR, handR, l1, l2),
  };
}

const frames = [];
for (let i = 0; i < 300; i++) {
  const t = i / 30;
  const localT = Math.max(0, Math.min(9.3, t - 0.5));
  const p = solve(pullupRoot(localT, 9.3, 0, true));
  frames.push({ t, ...p });
}
let maxHandErr = 0, maxTilt = 0, maxSpineErr = 0;
let bottomMinAngle = 180, topMinClearance = 999, topMaxAngle = 0, topElbowOk = true, minFeet = 999;
let topCount = 0, bottomCount = 0;
for (const f of frames) {
  maxHandErr = Math.max(maxHandErr, Math.hypot(f.handL[0] + 82, f.handL[1] - 500),
    Math.hypot(f.handR[0] - 82, f.handR[1] - 500));
  maxTilt = Math.max(maxTilt, Math.abs(f.shoulderL[0] + f.shoulderR[0]), Math.abs(f.shoulderL[1] - f.shoulderR[1]));
  maxSpineErr = Math.max(maxSpineErr, Math.abs(f.spineWorld - 90));
  minFeet = Math.min(minFeet, f.footL[1], f.footR[1]);
  if (f.rootUp <= PULLUP.rootBottom + 0.5) {
    bottomCount++;
    bottomMinAngle = Math.min(bottomMinAngle, f.elbowAngleL, f.elbowAngleR);
  }
  if (f.rootUp >= PULLUP.rootTop - 0.5) {
    topCount++;
    topMinClearance = Math.min(topMinClearance, f.chinY - 500);
    topMaxAngle = Math.max(topMaxAngle, f.elbowAngleL, f.elbowAngleR);
    for (const [s, e] of [[f.shoulderL, f.elbowL], [f.shoulderR, f.elbowR]]) {
      if (!(e[1] < s[1] - 50 && Math.abs(e[0]) > Math.abs(s[0]))) topElbowOk = false;
    }
  }
}
const bottom = solve(PULLUP.rootBottom), top = solve(PULLUP.rootTop);
const report = {
  frames_checked: frames.length,
  root_bottom: PULLUP.rootBottom, root_top: PULLUP.rootTop, travel: PULLUP.travel,
  bar_y: PULLUP.barY, grip_x: PULLUP.gripX,
  hand_lock_max_error: +maxHandErr.toFixed(5),
  body_max_tilt: +maxTilt.toFixed(5),
  spine_max_rotation_error: +maxSpineErr.toFixed(5),
  min_foot_height: +minFeet.toFixed(2),
  bottom_frames: bottomCount, bottom_min_elbow_angle: +bottomMinAngle.toFixed(1),
  top_frames: topCount, top_min_chin_clearance: +topMinClearance.toFixed(1),
  top_max_elbow_angle: +topMaxAngle.toFixed(1), top_elbows_down_and_out: topElbowOk,
  bottom_chin_below_bar: bottom.chinY < 500,
  top_chin_above_bar: top.chinY > 500,
  top_elbow_angle: +Math.max(top.elbowAngleL, top.elbowAngleR).toFixed(1),
  bottom_elbow_angle: +Math.min(bottom.elbowAngleL, bottom.elbowAngleR).toFixed(1),
  checks: {
    hands_locked: maxHandErr < 0.01,
    torso_vertical: maxTilt < 1e-4 && maxSpineErr < 1e-3,
    feet_off_ground: minFeet > 0,
    bottom_arms_nearly_straight: bottomMinAngle > 160,
    top_elbows_bent_at_sides: topMaxAngle < 60 && topElbowOk,
    top_chin_clearly_above_bar: top.chinY > 500 && topMinClearance >= 30,
    bottom_chin_below_bar: bottom.chinY < 500,
  },
};
report.ok = Object.values(report.checks).every(Boolean);
mkdirSync(path.join(HERE, "out"), { recursive: true });
writeFileSync(path.join(HERE, "out", "rig-check.json"), JSON.stringify(report, null, 2));
console.log(JSON.stringify(report, null, 2));
process.exit(report.ok ? 0 : 1);
