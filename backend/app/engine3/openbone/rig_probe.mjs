// Evaluate the OpenBone rig, the action library, continuity and scene expansion.
// Prints one JSON report; used by tests/test_engine3_openbone.py and CI.
import { readFileSync, writeFileSync, mkdirSync } from "node:fs";
import { fileURLToPath } from "node:url";
import path from "node:path";
import { parseDocument, validate } from "@openbone/core";
import { Skeleton } from "@openbone/runtime";
import { ACTIONS, PORTED_ACTIONS, EXTRA_MOVES, ARM_LEN, LEG_LEN, PULLUP as APULLUP, actionPose, poseDiff, hasAction } from "./actions.mjs";
import { buildTimeline, expandBeat, MAX_FIGURES, activeBeat } from "./timeline.mjs";

const HERE = path.dirname(fileURLToPath(import.meta.url));
const docRaw = readFileSync(path.join(HERE, "actor.obone"));
const doc = parseDocument(new Uint8Array(docRaw));
const actorJson = JSON.parse(docRaw.toString("utf8"));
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

// Solve one pose on the OpenBone skeleton and report character-space joints.
export function solvePose(pose) {
  sk.setToSetupPose();
  const hp = sk.constraintValues.get("head_follow");
  if (hp) hp.mix = 0;
  const root = sk.findBone("root");
  root.x = pose.rootX; root.y = pose.rootUp;
  const hips = sk.findBone("hips"), spine = sk.findBone("spine"), head = sk.findBone("head");
  hips.rotation = pose.hipsRot;
  spine.rotation = pose.spineRot;
  head.rotation = pose.headRot;
  const targets = [
    ["target_handL", pose.handL[0], pose.handL[1]],
    ["target_handR", pose.handR[0], pose.handR[1]],
    ["target_footL", pose.footL[0], pose.footL[1]],
    ["target_footR", pose.footR[0], pose.footR[1]],
  ];
  for (const [name, x, y] of targets) {
    const b = sk.findBone(name);
    b.x = x - pose.rootX; b.y = y - pose.rootUp;
  }
  sk.update(0); sk.updateWorldTransform();
  const upperL = sk.findBone("armL_upper"), foreL = sk.findBone("armL_fore");
  const upperR = sk.findBone("armR_upper"), foreR = sk.findBone("armR_fore");
  const shoulderL = [upperL.worldX, upperL.worldY], shoulderR = [upperR.worldX, upperR.worldY];
  const elbowL = [foreL.worldX, foreL.worldY], elbowR = [foreR.worldX, foreR.worldY];
  const handL = tip("armL_fore"), handR = tip("armR_fore");
  const l1 = upperL.data.length, l2 = foreL.data.length;
  const headB = sk.findBone("head");
  const headCenter = [headB.worldX + Math.cos(rad(headB.worldRotation)) * 66,
                      headB.worldY + Math.sin(rad(headB.worldRotation)) * 66];
  const chinY = headCenter[1] - 34;
  const footL = tip("legL_fore"), footR = tip("legR_fore");
  const hipsB = sk.findBone("hips"), spineB = sk.findBone("spine");
  return {
    rootUp: pose.rootUp, rootX: pose.rootX,
    shoulderL, shoulderR, elbowL, elbowR, handL, handR, chinY, footL, footR,
    hipsWorld: hipsB.worldRotation, spineWorld: spineB.worldRotation,
    elbowAngleL: jointAngle(shoulderL, handL, l1, l2),
    elbowAngleR: jointAngle(shoulderR, handR, l1, l2),
    targetErrHandL: Math.hypot(handL[0] - pose.handL[0], handL[1] - pose.handL[1]),
    targetErrHandR: Math.hypot(handR[0] - pose.handR[0], handR[1] - pose.handR[1]),
    targetErrFootL: Math.hypot(footL[0] - pose.footL[0], footL[1] - pose.footL[1]),
    targetErrFootR: Math.hypot(footR[0] - pose.footR[0], footR[1] - pose.footR[1]),
  };
}

function pullupCheck() {
  let maxHandErr = 0, maxTilt = 0, maxSpineErr = 0, minFeet = 999, maxHipsErr = 0;
  let bottomMinAngle = 180, topMinClearance = 999, topMaxAngle = 0, topElbowOk = true;
  let bottomCount = 0, topCount = 0, maxStep = 0;
  const frames = [];
  const period = 1.45;
  const N = 360;
  for (let i = 0; i < N; i++) {
    const t = (i / N) * period;
    const pose = actionPose("pullup", t, 0);
    const s = solvePose(pose);
    frames.push({ t, pose, s });
    maxHandErr = Math.max(maxHandErr, Math.hypot(s.handL[0] + APULLUP.gripX, s.handL[1] - APULLUP.barY),
      Math.hypot(s.handR[0] - APULLUP.gripX, s.handR[1] - APULLUP.barY));
    maxTilt = Math.max(maxTilt, Math.abs(s.shoulderL[0] + s.shoulderR[0]), Math.abs(s.shoulderL[1] - s.shoulderR[1]));
    maxSpineErr = Math.max(maxSpineErr, Math.abs(s.spineWorld - 90));
    maxHipsErr = Math.max(maxHipsErr, Math.abs(s.hipsWorld - 90));
    minFeet = Math.min(minFeet, s.footL[1], s.footR[1]);
    if (pose.rootUp <= APULLUP.rootBottom + 0.5) {
      bottomCount++;
      bottomMinAngle = Math.min(bottomMinAngle, s.elbowAngleL, s.elbowAngleR);
    }
    if (pose.rootUp >= APULLUP.rootTop - 0.5) {
      topCount++;
      topMinClearance = Math.min(topMinClearance, s.chinY - APULLUP.barY);
      topMaxAngle = Math.max(topMaxAngle, s.elbowAngleL, s.elbowAngleR);
      for (const [sh, el] of [[s.shoulderL, s.elbowL], [s.shoulderR, s.elbowR]]) {
        if (!(el[1] < sh[1] - 50 && Math.abs(el[0]) > Math.abs(sh[0]))) topElbowOk = false;
      }
    }
    if (i > 0) {
      const prev = frames[i - 1].pose;
      maxStep = Math.max(maxStep, poseDiff(prev, pose));
    }
  }
  const bottom = solvePose(actionPose("pullup", 0, 0));
  const top = solvePose(actionPose("pullup", 0.52 * period, 0));
  const travel = Math.max(...frames.map((f) => f.pose.rootUp)) - Math.min(...frames.map((f) => f.pose.rootUp));
  return {
    period, frames_checked: N,
    root_bottom: APULLUP.rootBottom, root_top: APULLUP.rootTop, travel,
    bar_y: APULLUP.barY, grip_x: APULLUP.gripX,
    hand_lock_max_error: +maxHandErr.toFixed(5),
    body_max_tilt: +maxTilt.toFixed(5),
    spine_max_rotation_error: +maxSpineErr.toFixed(5),
    hips_max_rotation_error: +maxHipsErr.toFixed(5),
    min_foot_height: +minFeet.toFixed(2),
    bottom_frames: bottomCount, bottom_min_elbow_angle: +bottomMinAngle.toFixed(1),
    top_frames: topCount, top_min_chin_clearance: +topMinClearance.toFixed(1),
    top_max_elbow_angle: +topMaxAngle.toFixed(1), top_elbows_down_and_out: topElbowOk,
    bottom_chin_y: +bottom.chinY.toFixed(2), top_chin_y: +top.chinY.toFixed(2),
    bottom_chin_below_bar: bottom.chinY < APULLUP.barY,
    top_chin_above_bar: top.chinY > APULLUP.barY && topMinClearance >= 30,
    top_elbow_angle: +Math.max(top.elbowAngleL, top.elbowAngleR).toFixed(1),
    bottom_elbow_angle: +Math.min(bottom.elbowAngleL, bottom.elbowAngleR).toFixed(1),
    max_pose_step_per_frame: +maxStep.toFixed(2),
    checks: {
      hands_locked: maxHandErr < 0.01,
      torso_vertical: maxTilt < 1e-4 && maxSpineErr < 1e-3 && maxHipsErr < 1e-3,
      feet_off_ground: minFeet > 0,
      bottom_arms_nearly_straight: bottomMinAngle > 160,
      top_elbows_bent_at_sides: topMaxAngle < 60 && topElbowOk,
      top_chin_clearly_above_bar: bottom.chinY < APULLUP.barY && top.chinY > APULLUP.barY && topMinClearance >= 30,
      full_travel: travel >= 120,
      smooth: maxStep < 25,
    },
  };
}

function actionCheck() {
  const out = {};
  for (const name of ACTIONS) {
    let maxArmOver = 0, maxLegOver = 0, changed = 0, bad = 0;
    let first = null;
    for (let i = 0; i < 90; i++) {
      const t = (i / 90) * 2.8;
      const pose = actionPose(name, t, 0);
      if (!first) first = pose;
      changed = Math.max(changed, poseDiff(first, pose));
      for (const [k, v] of Object.entries(pose)) if (Array.isArray(v) && (Number.isNaN(v[0]) || Number.isNaN(v[1]))) bad++;
      if (Number.isNaN(pose.rootUp)) bad++;
      if (pose.handMix > 0.5) {
        for (const [side, sx] of [["L", -30], ["R", 30]]) {
          const h = pose["hand" + side];
          const d = Math.hypot(h[0] - (sx + pose.rootX), h[1] - (318 + pose.rootUp));
          maxArmOver = Math.max(maxArmOver, d - ARM_LEN);
        }
      }
      if (pose.footMix > 0.5) {
        for (const [side, hx] of [["L", -16], ["R", 16]]) {
          const f = pose["foot" + side];
          const d = Math.hypot(f[0] - (hx + pose.rootX), f[1] - (190 + pose.rootUp));
          maxLegOver = Math.max(maxLegOver, d - LEG_LEN);
        }
      }
    }
    out[name] = {
      changed: +changed.toFixed(2),
      max_arm_reach_over: +maxArmOver.toFixed(2),
      max_leg_reach_over: +maxLegOver.toFixed(2),
      bad_values: bad,
      ok: changed > 0.5 && maxArmOver <= 0.6 && maxLegOver <= 0.6 && bad === 0,
    };
  }
  return out;
}

function continuityCheck() {
  // Same actor crosses 3 beats: pullup spans beats 2->3 and layout goes 1->3->1.
  const plan = {
    mode: "batch", width: 1080, height: 1920, fps: 30, duration: 10, frames: 300,
    beats: [
      { index: 0, start: 0.0, end: 3.0, scene: "one", args: {}, action: "pullup", actors: [{ action: "pullup", label: "" }] },
      { index: 1, start: 3.0, end: 6.0, scene: "two", args: {}, action: "pullup", actors: [{ action: "pullup", label: "" }] },
      { index: 2, start: 6.0, end: 10.0, scene: "one", args: {}, action: "pullup", actors: [{ action: "pullup", label: "" }] },
    ],
    chunks: [],
  };
  const tl = buildTimeline(plan);
  let maxPosJump = 0, maxScaleJump = 0, maxPoseJump = 0, rootMin = 999, rootMax = -999;
  let continuousAtBoundaries = true, rootChangedNearBoundary = true;
  for (let f = 1; f < tl.frames; f++) {
    const prevA = tl.framesData[f - 1].actors.find((a) => a.slot === 0);
    const curA = tl.framesData[f].actors.find((a) => a.slot === 0);
    if (!prevA || !curA) continue;
    maxPosJump = Math.max(maxPosJump, Math.hypot(curA.x - prevA.x, curA.y - prevA.y));
    maxScaleJump = Math.max(maxScaleJump, Math.abs(curA.scale - prevA.scale));
    maxPoseJump = Math.max(maxPoseJump, poseDiff(curA.pose, prevA.pose));
    rootMin = Math.min(rootMin, curA.pose.rootUp); rootMax = Math.max(rootMax, curA.pose.rootUp);
    if ([90, 180].includes(f)) {
      if (poseDiff(prevA.pose, curA.pose) > 2.0) continuousAtBoundaries = false;
    }
  }
  // Beat 1 -> beat 2 boundary at frame 90, beat 2 -> 3 at 180.
  const endBeat1 = tl.framesData[89].actors.find((a) => a.slot === 0).pose.rootUp;
  const startBeat2 = tl.framesData[90].actors.find((a) => a.slot === 0).pose.rootUp;
  const endBeat2 = tl.framesData[179].actors.find((a) => a.slot === 0).pose.rootUp;
  const startBeat3 = tl.framesData[180].actors.find((a) => a.slot === 0).pose.rootUp;
  rootChangedNearBoundary = Math.abs(startBeat2 - endBeat2) < 20 && Math.abs(startBeat3 - endBeat2) < 20;
  // Layout must change smoothly (1 figure -> 3 figures -> 1 figure).
  const xAt = (f) => tl.framesData[f].actors.find((a) => a.slot === 0).x;
  return {
    max_position_step_per_frame: +maxPosJump.toFixed(2),
    max_scale_step_per_frame: +maxScaleJump.toFixed(4),
    max_pose_step_per_frame: +maxPoseJump.toFixed(2),
    pullup_root_range: [+rootMin.toFixed(1), +rootMax.toFixed(1)],
    positions_at_beat_starts: [xAt(90), xAt(180)],
    boundary_pose_steps: [
      +poseDiff(tl.framesData[89].actors.find((a) => a.slot === 0).pose, tl.framesData[90].actors.find((a) => a.slot === 0).pose).toFixed(2),
      +poseDiff(tl.framesData[179].actors.find((a) => a.slot === 0).pose, tl.framesData[180].actors.find((a) => a.slot === 0).pose).toFixed(2),
    ],
    no_teleport: maxPosJump < 12,
    no_resize_jump: maxScaleJump < 0.06,
    smooth_actions: maxPoseJump < 20,
    carried_pullup_across_beats: rootChangedNearBoundary && Math.abs(endBeat1 - startBeat2) < 25,
  };
}

function crowdCheck() {
  const scenes = ["two", "vs", "race", "circle_people", "shovels"];
  const out = {};
  for (const scene of scenes) {
    const base = [{ action: scene === "race" ? "run" : (scene === "shovels" ? "work" : "present"), label: "" }];
    const specs = expandBeat({ scene, action: base[0].action, actors: base, args: {} }, 4);
    const phases = specs.map((s) => +s.phase.toFixed(3));
    const poses = specs.map((s) => actionPose(s.action, 0.4, s.slot, { phase: s.phase }));
    let distinct = true;
    for (let i = 1; i < poses.length; i++) if (poseDiff(poses[0], poses[i]) < 1e-6) distinct = false;
    out[scene] = {
      count: specs.length, max: MAX_FIGURES,
      actions: specs.map((s) => s.action),
      crowd_count: specs.filter((s) => s.crowd).length,
      phases,
      distinct_phases: new Set(phases).size === phases.length,
      distinct_poses: distinct,
      ok: (scene === "circle_people" || scene === "shovels" ? (specs.length >= 5 && specs.some((s) => s.crowd)) :
        (scene === "race" || scene === "vs" || scene === "two" ? specs.length >= 2 : true))
        && specs.length <= MAX_FIGURES && distinct && new Set(phases).size === phases.length,
    };
  }
  return out;
}

function structureCheck() {
  const names = actorJson.skeleton.bones.map((b) => b.name);
  const iks = actorJson.skeleton.ik.map((i) => i.name);
  const slots = actorJson.skeleton.slots.map((s) => s.name);
  const issues = validate(doc);
  return {
    valid: issues.length === 0, issues,
    bones: names, ik: iks, slots,
    checks: {
      proper_joints: ["root", "hips", "spine", "head", "armL_upper", "armL_fore", "armR_upper", "armR_fore",
        "legL_upper", "legL_fore", "legR_upper", "legR_fore"].every((n) => names.includes(n)),
      four_ik: ["handL", "handR", "footL", "footR"].every((n) => iks.includes(n)),
      shapes: slots.includes("head") && slots.includes("torso"),
    },
  };
}

const report = {
  structure: structureCheck(),
  pullup: pullupCheck(),
  actions: actionCheck(),
  continuity: continuityCheck(),
  crowd: crowdCheck(),
  action_list: { ported: PORTED_ACTIONS, extra: EXTRA_MOVES, aliases_ok: hasAction("pull-up") && hasAction("look-around") && hasAction("push-up") },
};
report.ok = report.structure.valid && Object.values(report.structure.checks).every(Boolean)
  && report.pullup.checks && Object.values(report.pullup.checks).every(Boolean)
  && Object.values(report.actions).every((a) => a.ok)
  && report.continuity.no_teleport && report.continuity.no_resize_jump && report.continuity.smooth_actions
  && report.continuity.carried_pullup_across_beats
  && Object.values(report.crowd).every((c) => c.ok);
mkdirSync(path.join(HERE, "out"), { recursive: true });
writeFileSync(path.join(HERE, "out", "rig-probe.json"), JSON.stringify(report, null, 2));
if (process.argv.includes("--summary")) {
  console.log(JSON.stringify({
    ok: report.ok, pullup: report.pullup.checks, continuity: report.continuity,
    crowd: Object.fromEntries(Object.entries(report.crowd).map(([k, v]) => [k, v.ok])),
    actions_ok: Object.fromEntries(Object.entries(report.actions).filter(([, v]) => !v.ok)),
  }, null, 2));
} else {
  console.log(JSON.stringify(report));
}
process.exit(report.ok ? 0 : 1);
