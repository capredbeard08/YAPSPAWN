"""Build the Step 1/2 proof plan from the recorded Engine 3 script and timings.

The timing list below is the recorded beat timing from the previous Render run
(engine3-anime-result.json, 65.44 s, 1963 frames). The voice and beat timing are
not changed. Each beat keeps the writer's actor plan; the renderer expands
`two` / `vs` / `race` to at least two figures and `circle_people` / `shovels`
to a small background crowd with its own phase per figure.

For this proof only, the "friends" beat (index 8) is tagged `circle_people`
so the 65 s clip exercises a crowd beat with the recorded voice. Real batches
use the writer's scene unchanged.
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[3]
sys.path.insert(0, str(ROOT / "backend"))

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


def main():
    script = json.loads((ROOT / "spike" / "anime" / "script.json").read_text())
    beats = []
    timed = []
    for i, (beat, (start, end)) in enumerate(zip(script["BEATS"], TIMES)):
        dur = max(0.2, end - start)
        timed.append((start, dur, beat["sentence"]))
        scene = beat.get("scene")
        sentence = beat["sentence"]
        # Proof-only scene tag: the friends beat shows a small crowd.
        if i == 8 or (scene == "one" and "friends" in sentence.lower()):
            scene = "circle_people"
        planned = plan_actors({**beat, "scene": scene})
        actors = [{"action": a["action"], "label": a.get("label", "")} for a in planned[:3]]
        beats.append({
            "index": i, "start": start, "end": end, "duration": round(dur, 4),
            "sentence": sentence, "scene": scene, "args": beat.get("args") or {},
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
    print("wrote", out, "beats", len(beats), "captions", len(chunks),
          "crowd", [b["index"] for b in beats if b["scene"] == "circle_people"],
          "pair", [b["index"] for b in beats if b["scene"] in ("two", "vs", "race")])


if __name__ == "__main__":
    main()
