"""Render one validated Engine 3 script to an mp4 with the ported renderer.

Runs inside the media worker (needs ffmpeg, numpy and Pillow). Voice: Chatterbox
when selected and installed (default), Kokoro optional, with a Piper fallback
(ensure_voice below prepares the fallback).
"""
from __future__ import annotations

import types

from . import scenes


def render_video(video: dict, out_path: str, seed: int = 0, handle: str = "") -> float:
    """Render a batch-format video dict to out_path. Returns the duration in seconds."""
    from . import engine  # lazy: numpy/Pillow/ffmpeg only in the worker
    # Prepare the Piper fallback voice. Chatterbox (or Kokoro) is tried first by engine.render().
    engine.ensure_voice()
    beats = []
    for beat in video.get("BEATS") or []:
        sentence = str(beat.get("sentence") or "").strip()
        if not sentence:
            continue
        args = beat.get("args") or {}
        beats.append((sentence, scenes.build_scene(beat.get("scene"), args), {
            "scene": beat.get("scene"), "args": args, "action": beat.get("action"), "actors": beat.get("actors"),
        }))
    if not beats:
        raise ValueError("The script has no spoken beats to render.")
    script = types.SimpleNamespace(
        TITLE=list(video.get("TITLE") or ["WATCH THIS"])[:2],
        SUBTITLE=str(video.get("SUBTITLE") or ""),
        BEATS=beats,
        HANDLE=handle,
    )
    return float(engine.render(script, out_path, seed=seed))
