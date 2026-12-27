"""Pure pose math for the Engine 3 stick actor rig (`anime/actor.toon.json`).

No numpy, no Pillow and no Node: the API process can import this. The anime
scene builder uses these numbers to make the pull-up channels, and the tests
check the pull-up rules directly against the rig geometry:

- the bar is overhead and the hands hold it at +/-GRIP_X;
- the body hangs straight down under the bar, vertical, feet off the ground;
- at the bottom the arms are straight;
- at the top the chin is clearly above the bar and the elbows are bent down at
  the sides;
- the full pull-up travel (ROOT_TOP - ROOT_BOTTOM) is visible.
"""
from __future__ import annotations

import math

# Rig geometry (character units, y down, matches anime/actor.toon.json).
SHOULDER_L = (-30.0, -318.0)
SHOULDER_R = (30.0, -318.0)
ARM_L1_END = (-46.0, -242.0)
ARM_L2_END = (-54.0, -164.0)
ARM_R1_END = (46.0, -242.0)
ARM_R2_END = (54.0, -164.0)
HIP_Y = -190.0
SPINE_TOP_Y = -330.0
HEAD_CENTER_Y = -396.0
HEAD_RADIUS = 34.0
CHIN_Y = HEAD_CENTER_Y + HEAD_RADIUS  # -362: bottom of the head circle
HEAD_TOP_Y = HEAD_CENTER_Y - HEAD_RADIUS  # -430
FOOT_L_REST = (-18.0, -8.0)
FOOT_R_REST = (18.0, -8.0)
GROUND_Y = 0.0

HAND_L_REST = ARM_L2_END
HAND_R_REST = ARM_R2_END

# Pull-up setup shared by all scenes.
BAR_Y = -500.0
GRIP_X = 82.0
ROOT_BOTTOM = -36.0
ROOT_TOP = -172.0

_L1 = math.hypot(ARM_L1_END[0] - SHOULDER_L[0], ARM_L1_END[1] - SHOULDER_L[1])
_L2 = math.hypot(ARM_L2_END[0] - ARM_L1_END[0], ARM_L2_END[1] - ARM_L1_END[1])
ARM_LENGTH = _L1 + _L2


def offset_for(rest: tuple[float, float], target: tuple[float, float]) -> tuple[float, float]:
    """Convert an absolute character-space target to ik.<id>.x/y offsets."""
    return (round(target[0] - rest[0], 3), round(target[1] - rest[1], 3))


def _joint(shoulder: tuple[float, float], hand: tuple[float, float], l1: float, l2: float, down: bool = True):
    """Two-bone IK. Returns (elbow, angle_deg) where angle_deg is the elbow bend
    angle between upper arm and forearm (180 = straight, 0 = folded shut)."""
    dx, dy = hand[0] - shoulder[0], hand[1] - shoulder[1]
    d = math.hypot(dx, dy)
    d = max(1e-6, min(d, l1 + l2 - 1e-6))
    a = (l1 * l1 - l2 * l2 + d * d) / (2 * d)
    h = math.sqrt(max(0.0, l1 * l1 - a * a))
    ux, uy = dx / d, dy / d
    mx, my = shoulder[0] + ux * a, shoulder[1] + uy * a
    # Two circle intersections: pick the lower one (larger y) for a natural hang.
    c1 = (mx - uy * h, my + ux * h)
    c2 = (mx + uy * h, my - ux * h)
    elbow = c1 if (c1[1] >= c2[1]) == down else c2
    cos_angle = (l1 * l1 + l2 * l2 - d * d) / (2 * l1 * l2)
    angle = math.degrees(math.acos(max(-1.0, min(1.0, cos_angle))))
    return elbow, angle


def pullup_pose(root_y: float, root_x: float = 0.0, grip_x: float = GRIP_X, bar_y: float = BAR_Y) -> dict:
    """Pose math for one frame of a pull-up. Body is vertical and the hands are
    fixed on the bar, so only root_y (height) changes through the move."""
    shoulder_l = (SHOULDER_L[0] + root_x, SHOULDER_L[1] + root_y)
    shoulder_r = (SHOULDER_R[0] + root_x, SHOULDER_R[1] + root_y)
    hand_l = (-grip_x, bar_y)
    hand_r = (grip_x, bar_y)
    elbow_l, angle_l = _joint(shoulder_l, hand_l, _L1, _L2)
    elbow_r, angle_r = _joint(shoulder_r, hand_r, _L1, _L2)
    chin_y = CHIN_Y + root_y
    head_top_y = HEAD_TOP_Y + root_y
    feet_y = FOOT_L_REST[1] + root_y  # FK legs follow the root while hanging
    hips_y = HIP_Y + root_y
    return {
        "root_x": root_x,
        "root_y": root_y,
        "bar_y": bar_y,
        "bar_overhead": bar_y < head_top_y,
        "chin_y": chin_y,
        "chin_above_bar": chin_y < bar_y,
        "chin_clearance": bar_y - chin_y,
        "shoulder_l": shoulder_l,
        "shoulder_r": shoulder_r,
        "hand_l": hand_l,
        "hand_r": hand_r,
        "elbow_l": elbow_l,
        "elbow_r": elbow_r,
        "elbow_angle_l": angle_l,
        "elbow_angle_r": angle_r,
        "hips_y": hips_y,
        "feet_y": feet_y,
        "feet_above_ground": feet_y < GROUND_Y,
        "body_vertical": abs(shoulder_l[0] / 2 + shoulder_r[0] / 2 - root_x) < 1e-6
        and abs(shoulder_r[1] - shoulder_l[1]) < 1e-6,
        "arm_span_l": math.hypot(hand_l[0] - shoulder_l[0], hand_l[1] - shoulder_l[1]),
        "arm_span_r": math.hypot(hand_r[0] - shoulder_r[0], hand_r[1] - shoulder_r[1]),
    }


def pullup_channels(root_y: float, grip_x: float = GRIP_X, bar_y: float = BAR_Y) -> dict[str, float]:
    """Character channels for the rig at one pull-up height."""
    hand_l = (-grip_x, bar_y)
    hand_r = (grip_x, bar_y)
    dl = offset_for(HAND_L_REST, hand_l)
    dr = offset_for(HAND_R_REST, hand_r)
    return {
        "bones.root.y": round(root_y, 3),
        "bones.root.x": 0.0,
        "bones.spine.rotation": 0.0,
        "bones.hips.rotation": 0.0,
        "bones.head.rotation": 0.0,
        "ik.handL.x": dl[0],
        "ik.handL.y": dl[1],
        "ik.handR.x": dr[0],
        "ik.handR.y": dr[1],
        "ik.handL.mix": 1.0,
        "ik.handR.mix": 1.0,
        "ik.footL.mix": 0.0,
        "ik.footR.mix": 0.0,
        "ik.footL.x": 0.0,
        "ik.footL.y": 0.0,
        "ik.footR.x": 0.0,
        "ik.footR.y": 0.0,
    }


def actor_anchor_y(count: int) -> float:
    """Scene y of the actor origin (the rig's local ground line)."""
    return 1520.0 if count <= 1 else 1470.0


def actor_scale(count: int) -> float:
    return 1.2 if count <= 1 else (0.92 if count == 2 else 0.70)


def actor_xs(count: int, width: int = 1080) -> list[float]:
    if count <= 1:
        return [width / 2]
    if count == 2:
        return [width * 0.33, width * 0.67]
    return [width * 0.20, width * 0.50, width * 0.80]


def bar_scene_y(actor_y: float, scale: float, bar_y: float = BAR_Y) -> float:
    return actor_y + bar_y * scale
