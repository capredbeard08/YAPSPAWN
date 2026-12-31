"""Render an Engine 3 script through the OpenBone rig (Step 1/2).

Called by engine.py only when ENGINE3_RENDERER=openbone. Returns stats, or
None on any problem so engine.py can fall back to the animeStudio path.
The voice mix is passed through unchanged; this module never edits or speeds
up the audio.
"""
from __future__ import annotations

import json
import logging
import os
import shutil
import subprocess
import time
from pathlib import Path

from .actions import plan_actors

logger = logging.getLogger("syncral.engine3")

HERE = Path(__file__).resolve().parent
OPENBONE_DIR = HERE / "openbone"
RENDERER = OPENBONE_DIR / "render.mjs"
WIDTH, HEIGHT, FPS = 1080, 1920, 30


def node_bin() -> str | None:
    env = os.environ.get("ENGINE3_NODE_BIN")
    if env and Path(env).exists():
        return env
    return shutil.which("node")


def build_plan(*, timed_beats: list[dict], chunks: list[tuple[float, float, str]], total: float,
               title, subtitle: str, handle: str) -> dict:
    """Build the OpenBone plan from the same voice-timed beats as animeStudio."""
    if isinstance(title, str):
        title = [title]
    title = [str(t) for t in (title or [])][:2]
    beats = []
    for i, tb in enumerate(timed_beats):
        start = round(float(tb.get("start", 0.0)), 3)
        end = round(float(tb.get("end", total)), 3)
        if end <= start:
            end = min(float(total), start + 0.2)
        planned = plan_actors(tb)
        beats.append({
            "index": i, "start": start, "end": end, "duration": round(max(0.2, end - start), 4),
            "sentence": str(tb.get("sentence") or ""),
            "scene": tb.get("scene"), "args": tb.get("args") if isinstance(tb.get("args"), dict) else {},
            "action": tb.get("action"),
            "actors": [{"action": a["action"], "label": a.get("label", "")} for a in planned],
        })
    return {
        "mode": "batch", "width": WIDTH, "height": HEIGHT, "fps": FPS,
        "duration": round(float(total), 3), "frames": int(round(float(total) * FPS)),
        "title": title, "subtitle": str(subtitle or ""), "handle": str(handle or ""),
        "beats": beats,
        "chunks": [[round(float(a), 3), round(float(b), 3), str(t)] for a, b, t in (chunks or [])],
    }


def render_animation(*, timed_beats: list[dict], chunks: list[tuple[float, float, str]], total: float,
                     title, subtitle: str, handle: str, work: Path, out_path: Path,
                     mix_path: Path, ffmpeg: str = "ffmpeg", workers: int | None = None,
                     preset: str | None = None) -> dict | None:
    """Render with OpenBone and mux the existing voice mix. Returns stats or None."""
    node = node_bin()
    if node is None or not RENDERER.exists():
        logger.warning("Engine 3 OpenBone: node or renderer missing; using the animeStudio path")
        return None
    work = Path(work)
    out_path = Path(out_path)
    mix_path = Path(mix_path)
    if not mix_path.exists():
        logger.warning("Engine 3 OpenBone: %s missing; using the animeStudio path", mix_path)
        return None
    work.mkdir(parents=True, exist_ok=True)
    plan_path = work / "openbone.plan.json"
    plan = build_plan(timed_beats=timed_beats, chunks=chunks, total=total,
                      title=title, subtitle=subtitle, handle=handle)
    plan_path.write_text(json.dumps(plan, ensure_ascii=False), encoding="utf-8")
    env = dict(os.environ)
    ff = Path(ffmpeg)
    env["PATH"] = str(ff.parent) + os.pathsep + env.get("PATH", "")
    cmd = [node, str(RENDERER), "--plan", str(plan_path), "--out", str(out_path),
           "--audio", str(mix_path), "--preset", preset or os.environ.get("ENGINE3_OPENBONE_PRESET", "veryfast")]
    t0 = time.monotonic()
    proc = subprocess.run(cmd, cwd=str(work), env=env, capture_output=True, text=True)
    seconds = round(time.monotonic() - t0, 2)
    if proc.returncode != 0 or not out_path.exists():
        tail = (proc.stderr or proc.stdout or "")[-1500:]
        logger.warning("Engine 3 OpenBone: render failed (%s): %s", proc.returncode, tail)
        return None
    render_stats = {}
    stats_file = out_path.with_suffix(".stats.json")
    if stats_file.exists():
        try:
            render_stats = json.loads(stats_file.read_text(encoding="utf-8"))
        except Exception:
            render_stats = {}
    stats = {
        "path": "openbone",
        "beats": len(plan["beats"]),
        "frames": plan["frames"],
        "duration": round(float(total), 2),
        "animation_seconds": seconds,
        "picture_seconds": render_stats.get("picture_seconds"),
        "mux_seconds": render_stats.get("mux_seconds"),
        "full_seconds": render_stats.get("full_seconds"),
        "figures_max": 6,
        "captions": len(plan["chunks"]),
        "beats_meta": [{"start": b["start"], "end": b["end"],
                        "actions": [a["action"] for a in b["actors"]],
                        "labels": [a.get("label", "") for a in b["actors"]]} for b in plan["beats"]],
    }
    logger.info("Engine 3 OpenBone: rendered %s beats, %s frames in %.1fs (%s)",
                stats["beats"], stats["frames"], seconds, out_path)
    return stats
