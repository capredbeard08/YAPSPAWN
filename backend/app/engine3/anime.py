"""Engine 3 animation renderer built on the animeStudio spike (`anime/`).

One `toon-scene` is built for the whole script. Every beat shows 1-3 actors.
Each actor has its own action (IK hands and feet, root, spine, head, emotion),
so the figure moves smoothly with real joints. Title, grey subtitle, yellow
captions and background are all layers in the same scene. Captions use the
real voice chunk times, so they stay in sync with the audio.

`toon video --mute` renders the picture with resvg/ffmpeg, then ffmpeg muxes
the existing engine mix (`work/mix.wav`). If anything in the anime path is
missing or fails, the caller falls back to the old Pillow renderer.
"""
from __future__ import annotations

import html
import json
import logging
import os
import shutil
import subprocess
import time
from pathlib import Path

from . import rig
from .actions import plan_actors

logger = logging.getLogger("syncral.engine3")

WIDTH = 1080
HEIGHT = 1920
FPS = 30
ANIME_DIR = Path(__file__).resolve().parent / "anime"
ACTOR_FILE = "actor.toon.json"
FONTS_DIR = ANIME_DIR / "fonts"
FONT_FAMILY = "DejaVu Sans"
WHITE = "#F5F5F5"
GREY = "#BDBDBD"
YELLOW = "#FFD21E"
DIM = "#8F8F8F"
GROUND_Y = 1548.0

CHANNEL_KEYS = [
    "bones.root.y", "bones.root.x", "bones.spine.rotation", "bones.hips.rotation",
    "bones.head.rotation", "ik.handL.x", "ik.handL.y", "ik.handR.x", "ik.handR.y",
    "ik.footL.x", "ik.footL.y", "ik.footR.x", "ik.footR.y",
    "ik.handL.mix", "ik.handR.mix", "ik.footL.mix", "ik.footR.mix",
]


# ---------------------------------------------------------------------------
# Pose helpers
# ---------------------------------------------------------------------------

def pose(*, handL=None, handR=None, footL=None, footR=None, root_x=0.0, root_y=0.0,
         spine=0.0, hips=0.0, head=0.0, hand_mix=1.0, foot_mix=1.0) -> dict:
    """Build one full rig pose from absolute hand/foot targets (character space)."""
    # Omitted targets follow the body: arms hang at rest with the body, and
    # planted feet stay on the ground while the root bends down (knees bend).
    hl = handL if handL is not None else (rig.HAND_L_REST[0] + root_x, rig.HAND_L_REST[1] + root_y)
    hr = handR if handR is not None else (rig.HAND_R_REST[0] + root_x, rig.HAND_R_REST[1] + root_y)
    fl = footL if footL is not None else (rig.FOOT_L_REST[0] + root_x, rig.FOOT_L_REST[1] + min(0.0, root_y))
    fr = footR if footR is not None else (rig.FOOT_R_REST[0] + root_x, rig.FOOT_R_REST[1] + min(0.0, root_y))
    dl = rig.offset_for(rig.HAND_L_REST, hl)
    dr = rig.offset_for(rig.HAND_R_REST, hr)
    fl_o = rig.offset_for(rig.FOOT_L_REST, fl)
    fr_o = rig.offset_for(rig.FOOT_R_REST, fr)
    return {
        "bones.root.x": round(root_x, 3), "bones.root.y": round(root_y, 3),
        "bones.spine.rotation": round(spine, 3), "bones.hips.rotation": round(hips, 3),
        "bones.head.rotation": round(head, 3),
        "ik.handL.x": dl[0], "ik.handL.y": dl[1], "ik.handR.x": dr[0], "ik.handR.y": dr[1],
        "ik.footL.x": fl_o[0], "ik.footL.y": fl_o[1], "ik.footR.x": fr_o[0], "ik.footR.y": fr_o[1],
        "ik.handL.mix": hand_mix, "ik.handR.mix": hand_mix,
        "ik.footL.mix": foot_mix, "ik.footR.mix": foot_mix,
    }


REST = pose()
EMOTION = {
    "pullup": "effort", "climb": "effort", "run": "effort", "push": "effort",
    "work": "effort", "chop": "effort", "jump": "effort",
    "celebrate": "happy", "money": "happy", "give": "happy", "present": "happy",
    "leak": "tired", "stop": "tired", "shrug": "tired", "think": "tired",
}


def _cycle(dur: float, period: float) -> tuple[int, float]:
    cycles = max(1, int(round(dur / max(0.4, period))))
    return cycles, dur / cycles


def _moves(action: str, dur: float, idx: int) -> tuple[dict, list[tuple[float, float, dict, str]]]:
    """Initial pose and timed moves for one action on one actor."""
    if action == "pullup":
        period = 1.45 + 0.22 * idx
        cycles, cd = _cycle(dur, period)
        initial = rig.pullup_channels(rig.ROOT_BOTTOM)
        moves = []
        for c in range(cycles):
            t = c * cd
            moves.append((t + 0.06 * cd, 0.40 * cd, rig.pullup_channels(rig.ROOT_TOP), "sineInOut"))
            moves.append((t + 0.52 * cd, 0.40 * cd, rig.pullup_channels(rig.ROOT_BOTTOM), "sineInOut"))
        return initial, moves

    def rep(templates, period, offset=0.0):
        cycles, cd = _cycle(dur, period)
        out = []
        for c in range(cycles):
            for (fs, fd, p, ease) in templates:
                out.append((c * cd + fs * cd + offset, fd * cd, p, ease))
        return out

    if action == "climb":
        a = pose(footL=(-24, -80), handR=(58, -356), handL=(-72, -200), spine=4)
        b = pose(footR=(24, -80), handL=(-58, -356), handR=(72, -200), spine=4)
        return a, rep([(0.0, 0.08, a, "sineInOut"), (0.50, 0.42, b, "sineInOut")], 1.0)
    if action == "money":
        a = pose(handR=(48, -345), handL=(-36, -265), head=-4, root_y=-4)
        b = pose(handR=(98, -330), handL=(-44, -230), head=4, root_y=-8)
        return pose(), rep([(0.08, 0.30, a, "easeOut"), (0.42, 0.26, b, "sineInOut"), (0.72, 0.24, REST, "sineInOut")], 1.6)
    if action == "save":
        a = pose(handR=(92, -180), handL=(-54, -164), spine=8, head=5)
        b = pose(handR=(84, -200), spine=10, head=6)
        return pose(), rep([(0.06, 0.28, a, "easeInOut"), (0.36, 0.12, b, "easeOut"), (0.50, 0.34, REST, "sineInOut")], 1.5)
    if action == "leak":
        a = pose(handL=(-34, -300), handR=(34, -300), spine=-3)
        b = pose(handL=(-96, -180), handR=(96, -180), spine=5, head=5, root_y=5)
        return a, rep([(0.08, 0.22, a, "sineInOut"), (0.34, 0.34, b, "easeOut"), (0.74, 0.24, a, "sineInOut")], 1.6)
    if action == "grow":
        a = pose(handL=(-104, -410), handR=(104, -410), root_y=-8, spine=-2)
        b = pose(handL=(-112, -438), handR=(112, -438), root_y=-15, spine=-4)
        return pose(), rep([(0.06, 0.34, a, "easeOut"), (0.42, 0.30, b, "sineInOut"), (0.76, 0.22, pose(root_y=-8), "sineInOut")], 1.8)
    if action == "count":
        a = pose(handR=(68, -345), handL=(-30, -250), head=-4)
        b = pose(handR=(104, -378), handL=(-34, -250), head=-7, root_y=-5)
        c = pose(handR=(84, -300), head=2)
        return a, rep([(0.0, 0.10, a, "easeInOut"), (0.16, 0.14, b, "easeOut"), (0.34, 0.12, c, "sineInOut"), (0.52, 0.14, a, "sineInOut")], 1.3)
    if action == "think":
        a = pose(handR=(22, -362), handL=(-48, -230), head=8, spine=-2)
        b = pose(handR=(26, -370), handL=(-52, -225), head=-4, spine=-3)
        return pose(), rep([(0.06, 0.34, a, "easeOut"), (0.44, 0.38, b, "sineInOut"), (0.86, 0.12, a, "sineInOut")], 2.0)
    if action == "point":
        a = pose(handR=(106, -352), handL=(-34, -230), head=-5, root_y=-3)
        b = pose(handR=(96, -334), handL=(-30, -220), head=-2, root_y=0)
        return pose(), rep([(0.06, 0.22, a, "easeOut"), (0.34, 0.14, b, "sineInOut"), (0.52, 0.14, a, "sineInOut"), (0.72, 0.22, REST, "sineInOut")], 1.7)
    if action == "present":
        a = pose(handL=(-118, -298), handR=(118, -298), spine=-3, root_y=-4)
        b = pose(handL=(-104, -280), handR=(104, -280), spine=2, root_y=0)
        return pose(), rep([(0.06, 0.30, a, "easeOut"), (0.42, 0.28, b, "sineInOut"), (0.74, 0.22, pose(root_y=-2), "sineInOut")], 1.7)
    if action == "walk":
        a = pose(footL=(-24, -84), handR=(52, -205), handL=(-62, -190), spine=2)
        b = pose(footR=(24, -84), handL=(-52, -205), handR=(62, -190), spine=2)
        n = max(1, int(round(dur / 0.46)))
        moves = []
        for k in range(n):
            moves.append((k / n, (0.9 / n), a if k % 2 == 0 else b, "sineInOut"))
        return pose(), moves
    if action == "run":
        a = pose(footL=(-28, -88), handR=(42, -332), handL=(-78, -240), spine=10, head=-4)
        b = pose(footR=(28, -88), handL=(-42, -332), handR=(78, -240), spine=10, head=-4)
        n = max(1, int(round(dur / 0.27)))
        moves = []
        for k in range(n):
            moves.append((k / n, 0.9 / n, a if k % 2 == 0 else b, "sineInOut"))
        return pose(spine=8), moves
    if action == "jump":
        up = pose(handL=(-106, -428), handR=(106, -428), root_y=-104, foot_mix=0, spine=-3)
        land = pose(root_y=18, handL=(-66, -230), handR=(66, -230), foot_mix=1, spine=5)
        return pose(), rep([(0.04, 0.10, pose(root_y=16, handL=(-60, -220), handR=(60, -220), spine=5), "easeInOut"),
                            (0.16, 0.24, up, "easeOut"), (0.42, 0.24, land, "easeIn"), (0.68, 0.24, pose(root_y=4), "sineInOut")], 1.5)
    if action == "celebrate":
        a = pose(handL=(-110, -432), handR=(110, -432), root_y=-12, foot_mix=0, spine=-3, head=4)
        b = pose(handL=(-114, -444), handR=(114, -444), root_y=-26, foot_mix=0, spine=3, head=-4)
        return pose(), rep([(0.04, 0.20, a, "easeOut"), (0.26, 0.20, b, "sineInOut"), (0.50, 0.20, a, "sineInOut")], 0.9)
    if action == "push":
        a = pose(handL=(-58, -286), handR=(58, -286), root_y=34, foot_mix=1, spine=10, head=-6)
        b = pose(handL=(-66, -304), handR=(66, -304), root_y=22, foot_mix=1, spine=14, head=-8)
        return pose(), rep([(0.06, 0.24, a, "easeInOut"), (0.32, 0.26, b, "easeOut"), (0.64, 0.28, pose(root_y=40, spine=8), "sineInOut")], 1.3)
    if action == "stop":
        a = pose(handR=(126, -332), handL=(-44, -210), head=-6, root_x=-8, spine=-3)
        b = pose(handR=(130, -344), handL=(-44, -210), head=6, root_x=-10, spine=-4)
        return pose(), rep([(0.05, 0.16, a, "easeOut"), (0.24, 0.16, b, "sineInOut"), (0.46, 0.18, a, "sineInOut"), (0.72, 0.22, REST, "sineInOut")], 1.6)
    if action == "shrug":
        a = pose(handL=(-130, -252), handR=(130, -252), head=7, spine=-2, root_y=-10)
        b = pose(handL=(-122, -240), handR=(122, -240), head=4, spine=0, root_y=0, foot_mix=1)
        return pose(), rep([(0.06, 0.26, a, "easeOut"), (0.38, 0.20, b, "sineInOut"), (0.62, 0.30, REST, "sineInOut")], 1.8)
    if action == "write":
        a = pose(handR=(12, -308), handL=(-40, -252), spine=8, head=7)
        b = pose(handR=(28, -294), handL=(-40, -252), spine=9, head=8)
        c = pose(handR=(14, -286), handL=(-40, -252), spine=9, head=8)
        return a, rep([(0.0, 0.10, a, "easeInOut"), (0.14, 0.10, b, "easeInOut"), (0.28, 0.10, c, "easeInOut"),
                       (0.42, 0.10, b, "easeInOut"), (0.58, 0.10, a, "easeInOut")], 1.1)
    if action == "give":
        a = pose(handL=(-42, -262), handR=(42, -262), spine=6, head=4, root_y=4)
        b = pose(handL=(-34, -286), handR=(34, -286), spine=9, head=5, root_y=8)
        return pose(), rep([(0.06, 0.24, a, "easeOut"), (0.34, 0.24, b, "easeOut"), (0.64, 0.26, REST, "sineInOut")], 1.6)
    if action == "work":
        dig = pose(handL=(-14, -112), handR=(14, -112), root_y=58, foot_mix=1, spine=6, head=4)
        lift = pose(handL=(-36, -180), handR=(38, -300), root_y=16, foot_mix=1, spine=-4, head=-4)
        return pose(), rep([(0.04, 0.18, dig, "easeIn"), (0.26, 0.22, lift, "easeOut"), (0.54, 0.14, dig, "easeIn"),
                            (0.72, 0.20, pose(root_y=26, spine=2), "sineInOut")], 1.4)
    if action == "chop":
        up = pose(handR=(74, -398), handL=(-46, -190), spine=-8, head=-5)
        down = pose(handR=(34, -146), handL=(-46, -180), spine=12, root_y=20, foot_mix=1, head=6)
        return pose(), rep([(0.04, 0.18, up, "easeOut"), (0.26, 0.16, down, "easeIn"), (0.48, 0.22, pose(root_y=4, spine=4), "sineInOut")], 1.2)
    if action == "cross":
        a = pose(handL=(-122, -268), handR=(122, -268), footL=(-24, -70), root_x=-30)
        b = pose(handL=(-122, -274), handR=(122, -274), footR=(24, -70), root_x=0)
        c = pose(handL=(-122, -268), handR=(122, -268), footL=(-24, -70), root_x=30)
        return a, [(0.0, 0.34, b, "sineInOut"), (0.36, 0.34, c, "sineInOut"), (0.72, 0.26, c, "sineInOut")]
    if action == "hold":
        a = pose(handL=(-36, -272), handR=(36, -272), root_y=-3, spine=2, head=3)
        b = pose(handL=(-38, -266), handR=(38, -266), root_y=2, spine=4, head=5)
        return pose(), rep([(0.06, 0.30, a, "easeOut"), (0.42, 0.30, b, "sineInOut"), (0.78, 0.20, a, "sineInOut")], 1.9)
    # stand / fallback: calm breathing with a small weight shift
    a = pose(root_y=-5, spine=-1, head=-2)
    b = pose(root_y=1, spine=1, head=2)
    return pose(), rep([(0.10, 0.35, a, "sineInOut"), (0.55, 0.35, b, "sineInOut")], 2.6)


# ---------------------------------------------------------------------------
# SVG layer helpers
# ---------------------------------------------------------------------------

def _esc(text: object) -> str:
    return html.escape(str(text or ""), quote=True)


def _fit(text: str, base: float, max_width: float) -> float:
    length = max(1, len(text))
    width = length * base * 0.62
    if width <= max_width:
        return base
    return max(16.0, round(base * max_width / width, 1))


def text_layer(text: str, *, x: float, y: float, size: float, fill: str = WHITE,
               weight: str = "bold", anchor: str = "middle", max_width: float = 920,
               stroke: str | None = "#000000", stroke_width: float = 0) -> str:
    size = _fit(text, size, max_width)
    extra = f" stroke='{stroke}' stroke-width='{stroke_width}' paint-order='stroke'" if stroke_width else ""
    return (f"<text x='{x:.1f}' y='{y:.1f}' text-anchor='{anchor}' font-family='{FONT_FAMILY}' "
            f"font-size='{size}' font-weight='{weight}' fill='{fill}'{extra}>{_esc(text)}</text>")


def _layer(id_: str, z: int, art: str, opacity: float = 1.0) -> dict:
    return {"id": id_, "z": z, "art": art, "opacity": opacity}


def _set_key(track: list, time_s: float, value: float, ease: str | None = None) -> None:
    t = round(max(0.0, time_s), 3)
    entry = [t, round(value, 4)] + ([ease] if ease else [])
    for i, key in enumerate(track):
        if abs(key[0] - t) < 1e-6:
            track[i] = entry
            track.sort(key=lambda k: k[0])
            return
    track.append(entry)
    track.sort(key=lambda k: k[0])


def _visible(track: list, start: float, end: float, total: float,) -> None:
    _set_key(track, max(0.0, start - 0.02), 0.0, "step")
    _set_key(track, start, 1.0, "step")
    if end < total - 0.02:
        _set_key(track, end, 0.0, "step")


def _coins_art(x: float, y: float, r: float = 22, label: str = "$") -> str:
    return (f"<circle cx='{x:.1f}' cy='{y:.1f}' r='{r:.1f}' fill='none' stroke='{YELLOW}' stroke-width='5'/>"
            f"<text x='{x:.1f}' y='{y + r * 0.42:.1f}' text-anchor='middle' font-family='{FONT_FAMILY}' "
            f"font-size='{r * 1.25:.1f}' font-weight='bold' fill='{YELLOW}'>{_esc(label)}</text>")


def _jar_art(x: float, y: float) -> str:
    return (f"<path d='M{x - 42:.1f} {y - 86:.1f} L{x - 34:.1f} {y:.1f} L{x + 34:.1f} {y:.1f} L{x + 42:.1f} {y - 86:.1f} Z' "
            f"fill='none' stroke='{WHITE}' stroke-width='6' stroke-linejoin='round'/>"
            f"<path d='M{x - 52:.1f} {y - 94:.1f} L{x + 52:.1f} {y - 94:.1f}' stroke='{WHITE}' stroke-width='8' stroke-linecap='round'/>"
            + _coins_art(x - 8, y - 34, 14) + _coins_art(x + 16, y - 22, 13) + _coins_art(x - 12, y - 14, 12))


def _bars_art(xs: list[float], base_y: float = GROUND_Y, heights: list[float] | None = None) -> str:
    heights = heights or [90, 130, 175, 220, 270, 325]
    out = [f"<path d='M90 {base_y:.1f} L990 {base_y:.1f}' stroke='{DIM}' stroke-width='5' stroke-linecap='round'/>"]
    for i, (x, h) in enumerate(zip(xs, heights)):
        out.append(f"<rect x='{x - 30:.1f}' y='{base_y - h:.1f}' width='60' height='{h:.1f}' fill='none' stroke='{WHITE}' stroke-width='5' rx='6'/>")
    return "".join(out)


def _stairs_art() -> str:
    pts = [(140, 1548), (140, 1470), (290, 1470), (290, 1390), (440, 1390), (440, 1310), (590, 1310), (590, 1230), (740, 1230), (740, 1150), (890, 1150), (890, 1070), (1010, 1070)]
    step = "M" + " L".join(f"{x} {y}" for x, y in pts)
    return f"<path d='{step}' fill='none' stroke='{DIM}' stroke-width='6' stroke-linejoin='round'/>"


def _prop_art(action: str, actors: list[dict], xs: list[float], scale: float, actor_y: float) -> str:
    if action == "save":
        x = 700.0 if len(xs) <= 2 else 950.0
        return _jar_art(x, GROUND_Y - 8)
    if action == "money":
        x = 810.0 if len(xs) <= 2 else 930.0
        return _jar_art(x, GROUND_Y - 8)
    if action == "grow":
        return _bars_art([170, 310, 450, 590, 730, 880])
    if action == "count":
        return _bars_art([170, 310, 450, 590, 730, 880], heights=[70, 105, 150, 190, 235, 275])
    if action == "climb":
        return _stairs_art()
    if action == "write":
        return (f"<rect x='488' y='1250' width='104' height='132' rx='8' fill='none' stroke='{WHITE}' stroke-width='6'/>"
                f"<path d='M508 1280 L572 1280 M508 1310 L572 1310 M508 1340 L552 1340' stroke='{DIM}' stroke-width='4' stroke-linecap='round'/>")
    if action == "hold":
        return (f"<rect x='492' y='1262' width='96' height='86' rx='10' fill='none' stroke='{WHITE}' stroke-width='6'/>"
                f"<path d='M528 1262 Q540 1238 552 1262' fill='none' stroke='{WHITE}' stroke-width='5'/>")
    if action == "work":
        return (f"<path d='M600 1540 L720 1300' stroke='{DIM}' stroke-width='7' stroke-linecap='round'/>"
                f"<path d='M690 1285 L754 1312 L742 1342 L678 1312 Z' fill='none' stroke='{WHITE}' stroke-width='5' stroke-linejoin='round'/>")
    if action == "chop":
        return (f"<path d='M790 1548 L840 1548' stroke='{DIM}' stroke-width='8' stroke-linecap='round'/>"
                f"<path d='M750 1250 L820 1210 L838 1250 L770 1290 Z' fill='none' stroke='{WHITE}' stroke-width='5' stroke-linejoin='round'/>")
    if action == "stop":
        return f"<circle cx='540' cy='1070' r='150' fill='none' stroke='#3A2A10' stroke-width='5'/>"
    if action == "celebrate":
        return "".join(_coins_art(x, 1040, 24) for x in (220, 380, 700, 860))
    return ""


# ---------------------------------------------------------------------------
# Scene builder
# ---------------------------------------------------------------------------

def build_scene_document(title: list[str] | str, subtitle: str, handle: str, timed_beats: list[dict],
                         chunks: list[tuple[float, float, str]], total: float) -> dict:
    """Build the full `toon-scene` document for the whole script.

    timed_beats: list of {'sentence','start','end','scene','args','action','actors'}
    chunks: list of (start, end, text) caption chunks from the voice timing.
    """
    total = round(float(total), 3)
    if isinstance(title, str):
        title = [title]
    title = [str(t) for t in (title or [])][:2]
    subtitle = str(subtitle or "")
    handle = str(handle or "")

    actors = []
    tracks: dict[str, list] = {}
    for i in range(3):
        aid = f"a{i}"
        actors.append({"id": aid, "character": "actor", "x": WIDTH / 2, "y": rig.actor_anchor_y(1),
                       "scale": rig.actor_scale(1), "opacity": 0, "seed": f"engine3-{i}"})
        tracks[f"actors.{aid}.opacity"] = [[0.0, 0.0, "step"]]
        tracks[f"actors.{aid}.x"] = [[0.0, round(WIDTH / 2, 2), "step"]]
        tracks[f"actors.{aid}.y"] = [[0.0, rig.actor_anchor_y(1), "step"]]
        tracks[f"actors.{aid}.scale"] = [[0.0, rig.actor_scale(1), "step"]]

    layers: list[dict] = []
    script: list[dict] = []
    beats_meta: list[dict] = []

    # Static background, title, subtitle, ground, handle.
    bg = [f"<rect x='0' y='0' width='{WIDTH}' height='{HEIGHT}' fill='#000000'/>"]
    bg.append(f"<circle cx='540' cy='1080' r='430' fill='#0E0C08'/>")
    bg.append(f"<circle cx='540' cy='1080' r='260' fill='#15120B'/>")
    layers.append(_layer("bg", -100, "".join(bg)))
    layers.append(_layer("ground", -60, f"<path d='M70 {GROUND_Y:.1f} L1010 {GROUND_Y:.1f}' stroke='{DIM}' stroke-width='5' stroke-linecap='round' opacity='0.7'/>"))

    title_art = []
    ty = 205.0
    if title:
        size = 104.0 if len(title) == 1 else 92.0
        for j, line in enumerate(title):
            title_art.append(text_layer(line.upper(), x=540, y=ty + j * (size + 6), size=size, fill=WHITE, max_width=960))
        ty = ty + len(title) * (size + 6)
    if subtitle:
        title_art.append(text_layer(subtitle.upper(), x=540, y=ty + 6, size=34, fill=GREY, weight="normal", max_width=900))
    layers.append(_layer("title", 45, "".join(title_art) or f"<rect x='0' y='0' width='1' height='1' fill='none'/>"))
    if handle:
        layers.append(_layer("handle", 44, text_layer(handle, x=540, y=1872, size=28, fill="#8A8A8A", weight="normal", max_width=900)))

    label_tracks: dict[int, list] = {}
    prop_tracks: dict[str, list] = {}
    header_tracks: dict[int, list] = {}

    for i, beat in enumerate(timed_beats):
        start = round(float(beat.get("start", 0.0)), 3)
        end = round(float(beat.get("end", total)), 3)
        if end <= start:
            end = min(total, start + 0.2)
        dur = max(0.2, end - start)
        sentence = str(beat.get("sentence") or "")
        args = beat.get("args") if isinstance(beat.get("args"), dict) else {}
        planned = plan_actors({"sentence": sentence, "scene": beat.get("scene"), "args": args,
                               "action": beat.get("action"), "actors": beat.get("actors")})
        count = max(1, min(3, len(planned)))
        xs = rig.actor_xs(count)
        actor_y = rig.actor_anchor_y(count)
        scale = rig.actor_scale(count)
        actions = [a["action"] for a in planned]

        # Actor placement and visibility tracks.
        for k in range(count):
            aid = f"a{k}"
            _set_key(tracks[f"actors.{aid}.x"], start, xs[k], "step")
            _set_key(tracks[f"actors.{aid}.y"], start, actor_y, "step")
            _set_key(tracks[f"actors.{aid}.scale"], start, scale, "step")

        # Close opacity for slots that are not active in this beat.
        for k in range(3):
            aid = f"a{k}"
            if k < count:
                continue
            # only close if active before this beat
            if tracks[f"actors.{aid}.opacity"][-1][1] > 0:
                _set_key(tracks[f"actors.{aid}.opacity"], start, 0.0, "step")
        for k in range(count):
            aid = f"a{k}"
            tr = tracks[f"actors.{aid}.opacity"]
            if not tr or tr[-1][1] == 0.0:
                _set_key(tr, max(0.0, start - 0.02), 0.0, "step")
                _set_key(tr, start, 1.0, "step")
            if end < total - 0.02:
                _set_key(tr, end, 0.0, "step")

        # Actor actions: pose reset at beat start, then smooth channel moves.
        for k, info in enumerate(planned):
            aid = f"a{k}"
            action = info["action"]
            initial, moves = _moves(action, dur, k)
            prev = dict(initial)
            for ch in CHANNEL_KEYS:
                val = float(prev.get(ch, 0.0))
                script.append({"at": start, "actor": aid, "action": "set", "channel": ch, "value": round(val, 3)})
            script.append({"at": start, "actor": aid, "action": "pose", "control": "emotion",
                           "value": EMOTION.get(action, "neutral"), "duration": 0.18})
            for (at, mdur, target, ease) in moves:
                changed = set(prev) | set(target)
                for ch in CHANNEL_KEYS:
                    if ch not in changed:
                        continue
                    val = round(float(target.get(ch, prev.get(ch, 0.0))), 3)
                    if ch in prev and abs(val - float(prev[ch])) < 1e-3:
                        continue
                    script.append({"at": round(start + at, 3), "actor": aid, "action": "set", "channel": ch,
                                   "value": val, "duration": round(max(0.05, mdur), 3), "ease": ease})
                prev = {**prev, **{ch: target.get(ch, prev.get(ch, 0.0)) for ch in CHANNEL_KEYS}}
            if info.get("label"):
                lx = xs[k]
                ly = GROUND_Y + (46 if count == 1 else 30)
                art = text_layer(info["label"], x=lx, y=ly, size=42 if count == 1 else (34 if count == 2 else 29),
                                 fill=WHITE, max_width=(420 if count == 1 else (300 if count == 2 else 210)),
                                 stroke="#000000", stroke_width=6)
                layers.append(_layer(f"label_{i}_{k}", 38, art, opacity=0.0))
                label_tracks[i * 10 + k] = (start, end)

        # Beat header (uses the writer's header/label if given).
        header = str(args.get("header") or "").strip()
        if header:
            art = text_layer(header.upper(), x=540, y=680, size=62, fill=YELLOW, max_width=940,
                             stroke="#000000", stroke_width=8)
            layers.append(_layer(f"hdr_{i}", 36, art, opacity=0.0))
            header_tracks[i] = (start, end)

        # Bars and props for this beat.
        has_pullup = any(a == "pullup" for a in actions)
        if has_pullup:
            bars = []
            for k, a in enumerate(actions):
                if a != "pullup":
                    continue
                by = rig.bar_scene_y(actor_y, scale)
                half = (rig.GRIP_X + 62) * scale
                bars.append(f"<rect x='{xs[k] - half:.1f}' y='{by - 9:.1f}' width='{2 * half:.1f}' height='18' rx='9' fill='{DIM}'/>")
                px = (rig.GRIP_X + 48) * scale
                for s in (-1, 1):
                    bars.append(f"<rect x='{xs[k] + s * px - 7:.1f}' y='{by:.1f}' width='14' height='{GROUND_Y - by:.1f}' fill='#3A3A3A'/>")
            art = "".join(bars)
            if art:
                lid = f"rack_{i}"
                layers.append(_layer(lid, -20, art, opacity=0.0))
                prop_tracks[lid] = [(start, end)]
        prop_action = next((a for a in actions if a in ("save", "money", "grow", "count", "climb", "write", "hold", "work", "chop", "stop", "celebrate")), "")
        if prop_action:
            art = _prop_art(prop_action, planned, xs, scale, actor_y)
            if art:
                lid = f"prop_{i}"
                layers.append(_layer(lid, -40, art, opacity=0.0))
                prop_tracks[lid] = [(start, end)]
        # Falling coins for leak beats.
        if any(a == "leak" for a in actions):
            for j, (cx, delay) in enumerate(((170, 0.0), (300, 0.25), (780, 0.1), (900, 0.38))):
                lid = f"coin_{i}_{j}"
                layers.append(_layer(lid, -35, _coins_art(cx, 0, 24), opacity=0.0))
                tr = tracks.setdefault(f"layers.{lid}.y", [[0.0, 0.0, "step"]])
                _set_key(tr, start, -900.0, "step")
                _set_key(tr, start, 960.0, "linear")
                _set_key(tr, min(end, start + dur * (0.75 - delay) + 0.1), 1490.0, "linear")
                prop_tracks[lid] = [(start, end)]

        beats_meta.append({"index": i, "start": start, "end": end, "actions": actions,
                           "actors": planned, "scene": beat.get("scene"), "sentence": sentence})

    # Opacity tracks for headers, labels, props, and falling coin y tracks.
    for i, (start, end) in header_tracks.items():
        tr = tracks.setdefault(f"layers.hdr_{i}.opacity", [[0.0, 0.0, "step"]])
        _set_key(tr, max(0.0, start - 0.02), 0.0, "step")
        _set_key(tr, start, 1.0, "step")
        if end < total - 0.02:
            _set_key(tr, end, 0.0, "step")
    for lid, spans in prop_tracks.items():
        tr = tracks.setdefault(f"layers.{lid}.opacity", [[0.0, 0.0, "step"]])
        for (start, end) in spans:
            _set_key(tr, max(0.0, start - 0.02), 0.0, "step")
            _set_key(tr, start, 1.0, "step")
            if end < total - 0.02:
                _set_key(tr, end, 0.0, "step")
    # Label layers: find by id prefix in layers list.
    for layer in layers:
        lid = layer["id"]
        if lid.startswith("label_"):
            parts = lid.split("_")
            key = int(parts[1]) * 10 + int(parts[2])
            if key in label_tracks:
                start, end = label_tracks[key]
                tr = tracks.setdefault(f"layers.{lid}.opacity", [[0.0, 0.0, "step"]])
                _set_key(tr, max(0.0, start - 0.02), 0.0, "step")
                _set_key(tr, start, 1.0, "step")
                if end < total - 0.02:
                    _set_key(tr, end, 0.0, "step")

    # Yellow captions from the real voice chunk timings.
    cap_count = 0
    for j, chunk in enumerate(chunks or []):
        a, b, text = float(chunk[0]), float(chunk[1]), str(chunk[2] or "").strip()
        if not text:
            continue
        a = max(0.0, round(a, 3))
        b = min(total, round(b + 0.06, 3))
        if b <= a + 0.05:
            continue
        text = text.upper()
        size = 68.0 if len(text) <= 18 else (60.0 if len(text) <= 26 else 52.0)
        # wrap long captions into up to two lines at word boundaries
        lines = [text]
        if len(text) > 24 and " " in text:
            words = text.split(" ")
            best_i, best_diff = 1, 10 ** 9
            for k in range(1, len(words)):
                diff = abs(len(" ".join(words[:k])) - len(text) / 2)
                if diff < best_diff:
                    best_i, best_diff = k, diff
            lines = [" ".join(words[:best_i]), " ".join(words[best_i:])]
        art_parts = []
        base_y = 1756.0 if len(lines) == 1 else 1722.0
        for li, line in enumerate(lines):
            art_parts.append(text_layer(line, x=540, y=base_y + li * (size + 4), size=size, fill=YELLOW,
                                        max_width=980, stroke="#000000", stroke_width=10))
        lid = f"cap_{j}"
        layers.append(_layer(lid, 52, "".join(art_parts), opacity=0.0))
        tr = tracks.setdefault(f"layers.{lid}.opacity", [[0.0, 0.0, "step"]])
        _set_key(tr, max(0.0, a - 0.02), 0.0, "step")
        _set_key(tr, a, 1.0, "step")
        if b < total - 0.02:
            _set_key(tr, b, 0.0, "step")
        cap_count += 1

    # Keep only non-empty tracks and sort.
    clean_tracks = {}
    for key, tr in tracks.items():
        if tr:
            clean_tracks[key] = sorted(tr, key=lambda k: k[0])
    script.sort(key=lambda s: float(s["at"]))

    scene = {
        "format": "toon-scene",
        "version": 1,
        "width": WIDTH,
        "height": HEIGHT,
        "fps": FPS,
        "duration": total,
        "background": "#000000",
        "characters": {"actor": ACTOR_FILE},
        "camera": {"x": WIDTH / 2, "y": HEIGHT / 2, "zoom": 1, "rotation": 0},
        "layers": layers,
        "actors": actors,
        "tracks": clean_tracks,
        "script": script,
    }
    return scene


# ---------------------------------------------------------------------------
# Render
# ---------------------------------------------------------------------------

def toon_bin() -> Path | None:
    env = os.environ.get("ENGINE3_TOON_BIN")
    if env and Path(env).exists():
        return Path(env)
    local = ANIME_DIR / "node_modules" / ".bin" / ("toon.cmd" if os.name == "nt" else "toon")
    if local.exists():
        return local
    found = shutil.which("toon")
    return Path(found) if found else None


def render_animation(*, timed_beats: list[dict], chunks: list[tuple[float, float, str]], total: float,
                     title, subtitle: str, handle: str, work: Path, out_path: Path,
                     mix_path: Path, ffmpeg: str = "ffmpeg", workers: int | None = None) -> dict | None:
    """Render the anime scene to `out_path` with audio from `mix_path`.

    Returns stats, or None when the anime path is unavailable (caller falls back).
    """
    toon = toon_bin()
    if toon is None:
        logger.warning("Engine 3 anime: toon binary not found; using the Pillow renderer")
        return None
    work = Path(work)
    mix_path = Path(mix_path)
    out_path = Path(out_path)
    if not mix_path.exists():
        logger.warning("Engine 3 anime: %s missing; using the Pillow renderer", mix_path)
        return None
    work.mkdir(parents=True, exist_ok=True)
    scene = build_scene_document(title, subtitle, handle, timed_beats, chunks, total)
    scene_path = work / "anime.scene.json"
    scene_path.write_text(json.dumps(scene, ensure_ascii=False), encoding="utf-8")
    actor_src = ANIME_DIR / ACTOR_FILE
    actor_dst = work / ACTOR_FILE
    if actor_src.resolve() != actor_dst.resolve():
        shutil.copyfile(actor_src, actor_dst)
    anim_mp4 = work / "anime.anim.mp4"
    frames = int(round(float(total) * FPS))
    env = dict(os.environ)
    ff = Path(ffmpeg)
    env["PATH"] = str(ff.parent) + os.pathsep + env.get("PATH", "")
    cmd = [str(toon), "video", str(scene_path), "-o", str(anim_mp4), "--mute",
           "--fonts", str(FONTS_DIR), "--crf", "20"]
    if workers:
        cmd += ["--workers", str(workers)]
    t0 = time.monotonic()
    proc = subprocess.run(cmd, cwd=str(work), env=env, capture_output=True, text=True)
    anim_seconds = round(time.monotonic() - t0, 2)
    if proc.returncode != 0 or not anim_mp4.exists():
        tail = (proc.stderr or proc.stdout or "")[-1500:]
        logger.warning("Engine 3 anime: toon video failed (%s): %s", proc.returncode, tail)
        return None
    mux = subprocess.run([str(ff), "-v", "error", "-y", "-i", str(anim_mp4), "-i", str(mix_path),
                          "-c:v", "copy", "-c:a", "aac", "-b:a", "160k", "-ar", "44100", "-ac", "2",
                          "-shortest", "-movflags", "+faststart", str(out_path)],
                         capture_output=True, text=True)
    if mux.returncode != 0 or not out_path.exists():
        logger.warning("Engine 3 anime: audio mux failed (%s): %s", mux.returncode, (mux.stderr or "")[-800:])
        return None
    stats = {
        "path": "anime",
        "beats": len(timed_beats),
        "frames": frames,
        "duration": round(float(total), 2),
        "animation_seconds": anim_seconds,
        "scene_bytes": scene_path.stat().st_size,
        "script_actions": len(scene["script"]),
        "captions": sum(1 for layer in scene["layers"] if layer["id"].startswith("cap_")),
        "layers": len(scene["layers"]),
        "beats_meta": [{"start": b["start"], "end": b["end"], "actions": b["actions"],
                        "labels": [a.get("label", "") for a in b["actors"]]} for b in
                       [{"start": round(float(tb.get("start", 0.0)), 3),
                         "end": round(float(tb.get("end", total)), 3),
                         "actions": [a["action"] for a in plan_actors(tb)],
                         "actors": plan_actors(tb)} for tb in timed_beats]],
    }
    logger.info("Engine 3 anime: rendered %s beats, %s frames in %.1fs (%s)", stats["beats"], frames, anim_seconds, out_path)
    return stats
