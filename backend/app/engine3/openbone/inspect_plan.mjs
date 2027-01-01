// Inspect the exact OpenBone plan used by a real render.
// Reports pull-up geometry over every pull-up frame and crowd layout over every
// crowd frame. Usage: node inspect_plan.mjs <plan.json> [out.json]
import { readFileSync, writeFileSync } from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { parseDocument } from "@openbone/core";
import { Skeleton } from "@openbone/runtime";
import { buildTimeline, expandBeat } from "./timeline.mjs";
import { PULLUP, poseDiff } from "./actions.mjs";

const HERE = path.dirname(fileURLToPath(import.meta.url));
const W = 1080, H = 1920;
const docRaw = readFileSync(path.join(HERE, "actor.obone"));
const doc = parseDocument(new Uint8Array(docRaw));
const actorJson = JSON.parse(docRaw.toString("utf8"));
const sk = new Skeleton(doc);
const rad = (d) => (d * Math.PI) / 180;

function tip(name) {
  const b = sk.findBone(name);
  return [b.worldX + Math.cos(rad(b.worldRotation)) * b.data.length,
          b.worldY + Math.sin(rad(b.worldRotation)) * b.data.length];
}

function solvePose(pose) {
  sk.setToSetupPose();
  const hp = sk.constraintValues.get("head_follow");
  if (hp) hp.mix = 0;
  const root = sk.findBone("root");
  root.x = pose.rootX; root.y = pose.rootUp;
  for (const [name, rot] of [["hips", "hipsRot"], ["spine", "spineRot"], ["head", "headRot"]]) {
    sk.findBone(name).rotation = pose[rot];
  }
  for (const [name, x, y] of [
    ["target_handL", pose.handL[0], pose.handL[1]],
    ["target_handR", pose.handR[0], pose.handR[1]],
    ["target_footL", pose.footL[0], pose.footL[1]],
    ["target_footR", pose.footR[0], pose.footR[1]],
  ]) {
    const b = sk.findBone(name);
    b.x = x - pose.rootX; b.y = y - pose.rootUp;
  }
  sk.update(0);
  sk.updateWorldTransform();
  const handL = tip("armL_fore"), handR = tip("armR_fore");
  const footL = tip("legL_fore"), footR = tip("legR_fore");
  const shoulderL = [sk.findBone("armL_upper").worldX, sk.findBone("armL_upper").worldY];
  const shoulderR = [sk.findBone("armR_upper").worldX, sk.findBone("armR_upper").worldY];
  const headB = sk.findBone("head");
  const headCenter = [headB.worldX + Math.cos(rad(headB.worldRotation)) * 66,
                      headB.worldY + Math.sin(rad(headB.worldRotation)) * 66];
  const chinY = headCenter[1] - 34;
  const hips = sk.findBone("hips").worldRotation;
  const spine = sk.findBone("spine").worldRotation;
  return {
    handL, handR, footL, footR, shoulderL, shoulderR, headCenter, chinY, hips, spine,
    handErrL: Math.hypot(handL[0] + PULLUP.gripX, handL[1] - PULLUP.barY),
    handErrR: Math.hypot(handR[0] - PULLUP.gripX, handR[1] - PULLUP.barY),
    bodyTilt: Math.max(Math.abs(shoulderL[0] + shoulderR[0]), Math.abs(shoulderL[1] - shoulderR[1])),
    hipsErr: Math.abs(hips - 90), spineErr: Math.abs(spine - 90),
    footMin: Math.min(footL[1], footR[1]),
  };
}

function actorBBox(pose, actor) {
  // Conservative character-space bounds from every bone segment and the head.
  sk.setToSetupPose();
  const hp = sk.constraintValues.get("head_follow");
  if (hp) hp.mix = 0;
  const root = sk.findBone("root");
  root.x = pose.rootX; root.y = pose.rootUp;
  sk.findBone("hips").rotation = pose.hipsRot;
  sk.findBone("spine").rotation = pose.spineRot;
  sk.findBone("head").rotation = pose.headRot;
  for (const [name, x, y] of [
    ["target_handL", pose.handL[0], pose.handL[1]],
    ["target_handR", pose.handR[0], pose.handR[1]],
    ["target_footL", pose.footL[0], pose.footL[1]],
    ["target_footR", pose.footR[0], pose.footR[1]],
  ]) {
    const b = sk.findBone(name);
    b.x = x - pose.rootX; b.y = y - pose.rootUp;
  }
  sk.update(0);
  sk.updateWorldTransform();
  let minX = 1e9, maxX = -1e9, minY = 1e9, maxY = -1e9;
  const add = (x, y, m = 0) => {
    minX = Math.min(minX, x - m); maxX = Math.max(maxX, x + m);
    minY = Math.min(minY, y - m); maxY = Math.max(maxY, y + m);
  };
  for (const b of sk.bones) {
    const x = b.worldX, y = b.worldY;
    const tx = x + Math.cos(rad(b.worldRotation)) * b.data.length;
    const ty = y + Math.sin(rad(b.worldRotation)) * b.data.length;
    const thick = b.data.name === "head" ? 42 : 10;
    add(x, y, thick); add(tx, ty, thick);
  }
  const headB = sk.findBone("head");
  add(headB.worldX + Math.cos(rad(headB.worldRotation)) * 66,
      headB.worldY + Math.sin(rad(headB.worldRotation)) * 66, 40);
  // Transform character bounds to screen pixels (renderer: sk.x=actor.x, sk.y=H-actor.y).
  const x1 = actor.x + minX * actor.scale, x2 = actor.x + maxX * actor.scale;
  const y1 = actor.y - maxY * actor.scale, y2 = actor.y - minY * actor.scale;
  return { x1: +Math.min(x1, x2).toFixed(1), x2: +Math.max(x1, x2).toFixed(1),
           y1: +Math.min(y1, y2).toFixed(1), y2: +Math.max(y1, y2).toFixed(1) };
}

function bboxGap(a, b) {
  const dx = Math.max(a.x1 - b.x2, b.x1 - a.x2);
  const dy = Math.max(a.y1 - b.y2, b.y1 - a.y2);
  if (dx < 0 && dy < 0) {
    return { overlap: +(-dx * -dy).toFixed(1), gap: +Math.max(dx, dy).toFixed(1) };
  }
  return { overlap: 0, gap: +Math.max(dx, dy).toFixed(1) };
}

export function inspectPlan(plan) {
  const fps = plan.fps || 30;
  const frames = plan.frames || Math.round((plan.duration || 0) * fps);
  const tl = buildTimeline(plan);
  const pulls = [];
  const crowds = [];
  for (const beat of plan.beats) {
    const idx = beat.index ?? plan.beats.indexOf(beat);
    const specs = tl.specsByIndex[idx] || expandBeat(beat, idx);
    const f0 = Math.max(0, Math.ceil((beat.start - 1e-9) * fps));
    const f1 = Math.min(frames, Math.ceil((beat.end - 1e-9) * fps));
    const hasPull = specs.some((s) => s.action === "pullup");
    const isCrowd = beat.scene === "circle_people" || beat.scene === "shovels";
    if (!hasPull && !isCrowd) continue;

    if (hasPull) {
      const row = {
        beat: idx + 1, scene: beat.scene, start: +beat.start.toFixed(2), end: +beat.end.toFixed(2),
        frames_checked: 0, actors: [], max_hand_error_px: 0, max_hand_error_char: 0,
        max_body_tilt_px: 0, max_body_tilt_char: 0, max_hips_rotation_error: 0, max_spine_rotation_error: 0,
        max_root_x_swing_char: 0, min_foot_height_px: 9999,
        bottom_chin_below_bar_px: null, top_chin_above_bar_px: null,
        top_chin_above_bar_min_px: null, travel_px: null, travel_char: null, bottom_frames: 0, top_frames: 0,
        max_pose_step_per_frame: 0, top_time: null, bottom_time: null,
      };
      const prevBySlot = new Map();
      const rootRangeBySlot = new Map();
      for (let f = f0; f < f1; f++) {
        const actors = (tl.framesData[f] || { actors: [] }).actors.filter((a) => a.action === "pullup");
        if (!actors.length) continue;
        row.frames_checked += 1;
        row.actors = actors.map((a) => ({ slot: a.slot, scale: a.scale, x: a.x, y: a.y }));
        const t = f / fps;
        for (const a of actors) {
          const s = solvePose(a.pose);
          const he = Math.max(s.handErrL, s.handErrR);
          row.max_hand_error_char = Math.max(row.max_hand_error_char, he);
          row.max_hand_error_px = Math.max(row.max_hand_error_px, he * a.scale);
          row.max_body_tilt_char = Math.max(row.max_body_tilt_char, s.bodyTilt);
          row.max_body_tilt_px = Math.max(row.max_body_tilt_px, s.bodyTilt * a.scale);
          row.max_hips_rotation_error = Math.max(row.max_hips_rotation_error, s.hipsErr);
          row.max_spine_rotation_error = Math.max(row.max_spine_rotation_error, s.spineErr);
          row.max_root_x_swing_char = Math.max(row.max_root_x_swing_char, Math.abs(a.pose.rootX));
          row.min_foot_height_px = Math.min(row.min_foot_height_px, s.footMin * a.scale);
          if (Math.abs(a.pose.rootUp - PULLUP.rootBottom) <= 0.5) {
            row.bottom_frames += 1;
            const below = (PULLUP.barY - s.chinY) * a.scale;
            if (row.bottom_chin_below_bar_px === null || below < row.bottom_chin_below_bar_px) {
              row.bottom_chin_below_bar_px = below;
              if (row.bottom_time === null) row.bottom_time = +t.toFixed(3);
            }
          }
          if (Math.abs(a.pose.rootUp - PULLUP.rootTop) <= 0.5) {
            row.top_frames += 1;
            const above = (s.chinY - PULLUP.barY) * a.scale;
            if (row.top_chin_above_bar_px === null || above < row.top_chin_above_bar_px) {
              row.top_chin_above_bar_px = above;
              if (row.top_time === null) row.top_time = +t.toFixed(3);
            }
            row.top_chin_above_bar_min_px = row.top_chin_above_bar_px;
          }
          if (prevBySlot.has(a.slot)) row.max_pose_step_per_frame = Math.max(row.max_pose_step_per_frame, poseDiff(prevBySlot.get(a.slot), a.pose));
          prevBySlot.set(a.slot, a.pose);
          const rr = rootRangeBySlot.get(a.slot) || { min: 999, max: -999 };
          rr.min = Math.min(rr.min, a.pose.rootUp); rr.max = Math.max(rr.max, a.pose.rootUp);
          rootRangeBySlot.set(a.slot, rr);
        }
      }
      row.travel_char = +(Math.max(...[...rootRangeBySlot.values()].map((r) => r.max - r.min), 0)).toFixed(1);
      row.travel_px = +(row.travel_char * (row.actors[0]?.scale || 1)).toFixed(1);
      for (const k of ["max_hand_error_px", "max_body_tilt_px", "min_foot_height_px"]) row[k] = +row[k].toFixed(3);
      row.max_hand_error_char = +row.max_hand_error_char.toFixed(5);
      row.max_body_tilt_char = +row.max_body_tilt_char.toFixed(5);
      row.max_hips_rotation_error = +row.max_hips_rotation_error.toFixed(5);
      row.max_spine_rotation_error = +row.max_spine_rotation_error.toFixed(5);
      row.max_root_x_swing_char = +row.max_root_x_swing_char.toFixed(5);
      row.max_pose_step_per_frame = +row.max_pose_step_per_frame.toFixed(2);
      row.bottom_chin_below_bar_px = +(row.bottom_chin_below_bar_px ?? 0).toFixed(1);
      row.top_chin_above_bar_px = +(row.top_chin_above_bar_px ?? 0).toFixed(1);
      row.top_chin_above_bar_min_px = +(row.top_chin_above_bar_min_px ?? 0).toFixed(1);
      row.checks = {
        all_frames_locked: row.max_hand_error_char < 0.01 && row.max_hand_error_px < 0.02,
        body_vertical: row.max_body_tilt_char < 1e-4 && row.max_hips_rotation_error < 1e-3 && row.max_spine_rotation_error < 1e-3,
        no_swing: row.max_root_x_swing_char < 1e-4 && row.max_hand_error_char < 0.01,
        feet_off_ground: row.min_foot_height_px > 0,
        chin_above_bar_at_top: row.top_chin_above_bar_min_px >= 20,
        chin_below_bar_at_bottom: row.bottom_chin_below_bar_px > 0,
        full_travel: row.travel_char >= 120 && row.travel_px >= 80,
      };
      row.ok = row.frames_checked > 0 && Object.values(row.checks).every(Boolean);
      pulls.push(row);
    }

    if (isCrowd) {
      const row = {
        beat: idx + 1, scene: beat.scene, start: +beat.start.toFixed(2), end: +beat.end.toFixed(2),
        expected_count: specs.length, frames_checked: 0, actor_counts: [], phases: [],
        distinct_phases: 0, distinct_poses_min_diff: null,
        max_overlap_area_px2: 0, min_gap_px: 9999, min_x: 9999, max_x: -9999,
        min_y: 9999, max_y: -9999, cut_by_frame_edge: false,
        pair_max_pose_diff_min: null,
      };
      const pairMax = new Map();
      row.phases = specs.map((s) => +s.phase.toFixed(4));
      row.distinct_phases = new Set(row.phases).size;
      for (let f = f0; f < f1; f++) {
        const actors = (tl.framesData[f] || { actors: [] }).actors;
        if (!actors.length) continue;
        row.frames_checked += 1;
        row.actor_counts.push(actors.length);
        const boxes = actors.map((a) => actorBBox(a.pose, a));
        for (let i = 0; i < actors.length; i++) {
          const b = boxes[i];
          row.min_x = Math.min(row.min_x, b.x1); row.max_x = Math.max(row.max_x, b.x2);
          row.min_y = Math.min(row.min_y, b.y1); row.max_y = Math.max(row.max_y, b.y2);
          if (b.x1 < 0 || b.x2 > W || b.y1 < 0 || b.y2 > H) row.cut_by_frame_edge = true;
          for (let j = i + 1; j < actors.length; j++) {
            const g = bboxGap(b, boxes[j]);
            row.max_overlap_area_px2 = Math.max(row.max_overlap_area_px2, g.overlap);
            row.min_gap_px = Math.min(row.min_gap_px, g.gap);
          }
        }
        for (let i = 0; i < actors.length; i++) {
          for (let j = i + 1; j < actors.length; j++) {
            const d = poseDiff(actors[i].pose, actors[j].pose);
            const key = actors[i].slot + ":" + actors[j].slot;
            pairMax.set(key, Math.max(pairMax.get(key) || 0, d));
          }
        }
      }
      row.unique_actor_counts = [...new Set(row.actor_counts)];
      row.max_overlap_area_px2 = +row.max_overlap_area_px2.toFixed(1);
      row.min_gap_px = +row.min_gap_px.toFixed(1);
      row.distinct_poses_min_diff = +(row.distinct_poses_min_diff ?? 0).toFixed(4);
      row.pair_max_pose_diff_min = +(Math.min(...pairMax.values())).toFixed(2);
      row.checks = {
        right_number: row.unique_actor_counts.length === 1 && row.unique_actor_counts[0] === row.expected_count && row.expected_count >= 5,
        no_overlap: row.max_overlap_area_px2 === 0,
        own_phase: row.distinct_phases === row.expected_count && row.pair_max_pose_diff_min > 5,
        inside_frame: !row.cut_by_frame_edge,
      };
      row.ok = row.frames_checked > 0 && Object.values(row.checks).every(Boolean);
      crowds.push(row);
    }
  }
  return {
    plan_frames: frames, fps, duration: plan.duration,
    pullup_beats: pulls, crowd_beats: crowds,
    ok: pulls.length > 0 && crowds.length > 0 && pulls.every((p) => p.ok) && crowds.every((c) => c.ok),
  };
}

if (process.argv[1] && path.resolve(process.argv[1]) === fileURLToPath(import.meta.url)) {
  const planPath = process.argv[2];
  if (!planPath) throw new Error("usage: node inspect_plan.mjs <plan.json> [out.json]");
  const plan = JSON.parse(readFileSync(planPath, "utf8"));
  const report = inspectPlan(plan);
  const outPath = process.argv[3];
  if (outPath) writeFileSync(outPath, JSON.stringify(report, null, 2));
  console.log(JSON.stringify(report, null, 2));
  process.exit(report.ok ? 0 : 1);
}
