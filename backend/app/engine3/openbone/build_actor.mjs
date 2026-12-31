// Build the Engine 3 OpenBone actor rig (Step 0 pull-up proof).
// Run: node build_actor.mjs
import { writeFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import path from "node:path";
import { DocumentStore, createDocument, serialize, validate } from "@openbone/core";

const HERE = path.dirname(fileURLToPath(import.meta.url));
const rad = (d) => (d * Math.PI) / 180;
const deg = (r) => (r * 180) / Math.PI;
const angle = (a, b) => deg(Math.atan2(b[1] - a[1], b[0] - a[0]));
const len = (a, b) => Math.hypot(b[0] - a[0], b[1] - a[1]);
const round = (v) => Math.round(v * 1000) / 1000;

// Character space, y up, origin at the ground between the feet.
const P = {
  root: [0, 0],
  hips: [0, 190],
  spine: [0, 210],
  head: [0, 330],
  shoulderL: [-30, 318],
  elbowL: [-46, 242],
  handL: [-54, 164],
  shoulderR: [30, 318],
  elbowR: [46, 242],
  handR: [54, 164],
  hipL: [-16, 190],
  kneeL: [-20, 100],
  footL: [-18, 8],
  hipR: [16, 190],
  kneeR: [20, 100],
  footR: [18, 8],
};
const HIPS_WORLD = 90; // bone points up

const store = new DocumentStore(createDocument("actor"));
store.apply("setDocument", {
  name: "actor", width: 1080, height: 1920, originX: 0, originY: 1920,
  background: null, fps: 30,
});

// Root -> hips -> spine -> head.
store.apply("addBone", { name: "hips", parent: "root", x: 0, y: P.hips[1], rotation: HIPS_WORLD, length: 20 });
store.apply("addBone", { name: "spine", parent: "hips", x: 20, y: 0, rotation: 0, length: 120 });
store.apply("addBone", { name: "head", parent: "spine", x: 120, y: 0, rotation: 0, length: 100 });

// Arm chains. Local position (x, y) is in the parent's frame; a bone's +x runs along the bone.
const armULen = len(P.shoulderL, P.elbowL);
const armFLen = len(P.elbowL, P.handL);
const legULen = len(P.hipL, P.kneeL);
const legFLen = len(P.kneeL, P.footL);
const armLAngle = angle(P.shoulderL, P.elbowL);
const armRAngle = angle(P.shoulderR, P.elbowR);
const foreLAngle = angle(P.elbowL, P.handL);
const foreRAngle = angle(P.elbowR, P.handR);
const legLAngle = angle(P.hipL, P.kneeL);
const legRAngle = angle(P.hipR, P.kneeR);
const shinLAngle = angle(P.kneeL, P.footL);
const shinRAngle = angle(P.kneeR, P.footR);

store.apply("addBone", { name: "armL_upper", parent: "spine", x: P.shoulderL[1] - P.spine[1], y: 30, rotation: armLAngle - 90, length: armULen });
store.apply("addBone", { name: "armL_fore", parent: "armL_upper", x: armULen, y: 0, rotation: foreLAngle - armLAngle, length: armFLen });
store.apply("addBone", { name: "armR_upper", parent: "spine", x: P.shoulderR[1] - P.spine[1], y: -30, rotation: armRAngle - 90, length: armULen });
store.apply("addBone", { name: "armR_fore", parent: "armR_upper", x: armULen, y: 0, rotation: foreRAngle - armRAngle, length: armFLen });
store.apply("addBone", { name: "legL_upper", parent: "hips", x: 0, y: 16, rotation: legLAngle - HIPS_WORLD, length: legULen });
store.apply("addBone", { name: "legL_fore", parent: "legL_upper", x: legULen, y: 0, rotation: shinLAngle - legLAngle, length: legFLen });
store.apply("addBone", { name: "legR_upper", parent: "hips", x: 0, y: -16, rotation: legRAngle - HIPS_WORLD, length: legULen });
store.apply("addBone", { name: "legR_fore", parent: "legR_upper", x: legULen, y: 0, rotation: shinRAngle - legRAngle, length: legFLen });

// IK target bones. Setup targets are the resting hands and feet.
for (const [name, p] of [
  ["target_handL", P.handL], ["target_handR", P.handR],
  ["target_footL", P.footL], ["target_footR", P.footR],
]) {
  store.apply("addBone", { name, parent: "root", x: p[0], y: p[1], rotation: 0, length: 0 });
}

// IK constraints. Direction signs are corrected after the geometry check below.
// Checked with check_ik.mjs: left arm bends negative, right arm positive; legs rest aligned.
const bends = { handL: false, handR: true, footL: false, footR: true };
store.apply("addIkConstraint", { name: "handL", bones: ["armL_upper", "armL_fore"], target: "target_handL", mix: 1, bendPositive: bends.handL });
store.apply("addIkConstraint", { name: "handR", bones: ["armR_upper", "armR_fore"], target: "target_handR", mix: 1, bendPositive: bends.handR });
store.apply("addIkConstraint", { name: "footL", bones: ["legL_upper", "legL_fore"], target: "target_footL", mix: 1, bendPositive: bends.footL });
store.apply("addIkConstraint", { name: "footR", bones: ["legR_upper", "legR_fore"], target: "target_footR", mix: 1, bendPositive: bends.footR });

// Draw order: far arm, far leg, near leg, torso, near arm, head, face.
const limb = (slot, bone, length, thickness, fill) => {
  store.apply("addSlot", { name: slot, bone });
  store.apply("addShape", { slot, name: "limb", shape: "rect", x: round(length / 2), y: 0, width: round(length + thickness * 0.45), height: thickness, radius: round(thickness / 2), fill });
};
limb("armL_upper", "armL_upper", armULen, 13, "#B8B8B8");
limb("armL_fore", "armL_fore", armFLen, 11, "#B8B8B8");
limb("legL_upper", "legL_upper", legULen, 16, "#B8B8B8");
limb("legL_fore", "legL_fore", legFLen, 12, "#B8B8B8");
limb("legR_upper", "legR_upper", legULen, 16, "#F5F5F5");
limb("legR_fore", "legR_fore", legFLen, 12, "#F5F5F5");

store.apply("addSlot", { name: "torso", bone: "spine" });
store.apply("addShape", { slot: "torso", name: "torso", shape: "rect", x: 42.5, y: 0, width: 155, height: 24, radius: 12, fill: "#F5F5F5" });

limb("armR_upper", "armR_upper", armULen, 13, "#F5F5F5");
limb("armR_fore", "armR_fore", armFLen, 11, "#F5F5F5");

store.apply("addSlot", { name: "head", bone: "head" });
store.apply("addShape", { slot: "head", name: "head", shape: "ellipse", x: 66, y: 0, width: 68, height: 68, fill: "#070707", stroke: "#F5F5F5", strokeWidth: 10 });
store.apply("addSlot", { name: "eyeL", bone: "head" });
store.apply("addShape", { slot: "eyeL", name: "eye", shape: "ellipse", x: 72, y: 13, width: 9, height: 9, fill: "#F5F5F5" });
store.apply("addSlot", { name: "eyeR", bone: "head" });
store.apply("addShape", { slot: "eyeR", name: "eye", shape: "ellipse", x: 72, y: -13, width: 9, height: 9, fill: "#F5F5F5" });
store.apply("addSlot", { name: "mouth", bone: "head" });
store.apply("addShape", { slot: "mouth", name: "mouth", shape: "rect", x: 41, y: 0, width: 18, height: 4, radius: 2, fill: "#F5F5F5" });

// Very light head follow-through for later; kept at zero for the Step 0 pull-up proof.
store.apply("addPhysicsConstraint", {
  name: "head_follow", bone: "head",
  x: 0, y: 0, rotate: 0.12, scaleX: 0, inertia: 0.35, strength: 0.8, damping: 0.6,
  mass: 0.35, gravity: 0, wind: 0, mix: 1, fps: 60,
});

const issues = validate(store.doc);
if (issues.length) {
  console.error(issues);
  process.exit(1);
}
writeFileSync(path.join(HERE, "actor.obone"), serialize(store.doc, true));
console.log("wrote actor.obone", store.doc.skeleton.bones.length, "bones", store.doc.skeleton.slots.length, "slots");
