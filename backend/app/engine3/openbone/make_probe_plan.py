"""Build the Step 0 probe plan from the recorded Engine 3 script and its voice timings.

The timing list below is the recorded beat timing from the previous Render run
(engine3-anime-result.json, 65.44 s, 1963 frames). The voice and beat timing are
not changed. This script only turns each beat's action into OpenBone channels.
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[3]
sys.path.insert(0, str(ROOT / "backend"))

from app.engine3 import anime  # noqa: E402
from app.engine3 import rig  # noqa: E402
from app.engine3.actions import plan_actors  # noqa: E402

# start, end from the recorded 65.44 s render (16 beats).
TIMES = [
    (0.6, 4.91), (4.91, 8.26), (8.26, 12.61), (12.61, 16.36),
    (16.36, 20.23), (20.23, 24.74), (24.74, 28.41), (28.41, 32.32),
    (32.32, 36.47), (36.47, 40.98), (40.98, 44.81), (44.81, 49.24),
    (49.24, 53.11), (53.11, 56.58), (56.58, 60.49), (60.49, 65.44),
]
TOTAL = 65.44


def strip_tags(s: str) -> str:
    return re.sub(r"\[[a-zA-Z ]+\]", "", str(s or "")).strip()


def chunks_for(timed):
    chunks = []
    for st, du, sentence in timed:
        plain = strip_tags(sentence)
        groups, g = [], []
        for wd in plain.split():
            g.append(wd)
            if len(g) >= 4 or wd.endswith((",", ".", "?", "!")):
                groups.append(g)
                g = []
        if g:
            groups.append(g)
        nchar = sum(len(" ".join(x)) for x in groups) or 1
        tt = st
        for x in groups:
            text = " ".join(x)
            gd = du * len(text) / nchar
            chunks.append((tt, tt + gd, text))
            tt += gd
    return chunks


def actor_tracks(action: str, dur: float, idx: int):
    initial, moves = anime._moves(action, dur, idx)
    prev = {ch: float(initial.get(ch, 0.0)) for ch in anime.CHANNEL_KEYS}
    tracks = {ch: [] for ch in anime.CHANNEL_KEYS}
    for at, mdur, target, ease in moves:
        for ch in anime.CHANNEL_KEYS:
            to = float(target.get(ch, prev[ch]))
            if abs(to - prev[ch]) < 1e-3:
                continue
            tracks[ch].append([round(at, 4), round(max(0.05, mdur), 4),
                               round(prev[ch], 4), round(to, 4), ease])
        prev = {ch: float(target.get(ch, prev[ch])) for ch in anime.CHANNEL_KEYS}
    return {
        "initial": {ch: round(float(initial.get(ch, 0.0)), 4) for ch in anime.CHANNEL_KEYS},
        "tracks": tracks,
    }


def main():
    script = json.loads((ROOT / "spike" / "anime" / "script.json").read_text())
    beats = []
    timed = []
    for i, (beat, (start, end)) in enumerate(zip(script["BEATS"], TIMES)):
        dur = max(0.2, end - start)
        timed.append((start, dur, beat["sentence"]))
        planned = plan_actors(beat)
        count = max(1, min(3, len(planned)))
        xs = rig.actor_xs(count)
        actor_y = rig.actor_anchor_y(count)
        scale = rig.actor_scale(count)
        actors = []
        for k, info in enumerate(planned):
            action = info["action"]
            tr = actor_tracks(action, dur, k)
            actors.append({
                "action": action, "label": info.get("label", ""),
                "x": xs[k], "y": actor_y, "scale": scale,
                "initial": tr["initial"], "tracks": tr["tracks"],
            })
        beats.append({
            "index": i, "start": start, "end": end, "duration": round(dur, 4),
            "sentence": beat["sentence"], "scene": beat["scene"], "args": beat.get("args") or {},
            "action": beat.get("action"), "actors": actors,
        })
    chunks = chunks_for(timed)
    plan = {
        "mode": "probe", "width": 1080, "height": 1920, "fps": 30,
        "duration": TOTAL, "frames": int(round(TOTAL * 30)),
        "title": script["TITLE"], "subtitle": script["SUBTITLE"], "handle": "@syncral",
        "beats": beats,
        "chunks": [[round(a, 4), round(b, 4), t] for a, b, t in chunks],
    }
    out = HERE / "probe_plan.json"
    out.write_text(json.dumps(plan, ensure_ascii=False, indent=1))
    print("wrote", out, "beats", len(beats), "captions", len(chunks))


if __name__ == "__main__":
    main()
