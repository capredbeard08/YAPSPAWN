"""Voice for Engine 3: Kokoro-82M (Apache 2.0, CPU only, 24 kHz) with a Piper fallback.

Kokoro makes the voiceover sound natural: it handles punctuation and short
pauses by itself. The renderer measures the real audio length of every beat,
so the animation timing always follows the voice. The speaking speed is tuned
so the finished video stays inside the 64-75 second rule in rules.py. If Kokoro
is missing, cannot load, or fails on any sentence, engine.py falls back to Piper
so a batch never dies. This module loads kokoro/numpy only when it is called,
so the API process can import it cheaply.
"""
from __future__ import annotations

import logging
import os

logger = logging.getLogger("syncral.engine3.voice")

# Warm male American English voice. Other good picks: af_heart, bm_george.
DEFAULT_VOICE = "am_michael"
SAMPLE_RATE = 24000  # Kokoro always outputs 24 kHz mono audio

# Timing plan (seconds). Short, natural pauses; no robotic constant pace.
LEAD_IN = 0.6
TAIL = 0.8
PAUSE_SENTENCE = 0.55
PAUSE_QUESTION = 0.6
PAUSE_COMMA = 0.3
PAUSE_INNER = 0.12  # small breath between Kokoro chunks inside one beat
GAP_PIPER = 0.75  # old Piper gap, kept for the fallback path

TARGET_MIN = 64.0
TARGET_MAX = 75.0
TARGET_MID = 69.5
MIN_SPEED = 0.8
MAX_SPEED = 1.3

# Small deterministic speed changes per beat (+/- 3%) so the pace is not flat.
_BEAT_WOBBLE = (0.0, -0.03, 0.025, -0.02, 0.03, -0.025, 0.015)

_pipeline = None
_pipeline_failed = False


def voice_name() -> str:
    return os.environ.get("STICK_KOKORO_VOICE", "").strip() or DEFAULT_VOICE


def get_pipeline():
    """Return one shared Kokoro KPipeline (American English, CPU). Raises on failure."""
    global _pipeline, _pipeline_failed
    if _pipeline is not None:
        return _pipeline
    if _pipeline_failed:
        raise RuntimeError("Kokoro pipeline is not available")
    try:
        from kokoro import KPipeline

        _pipeline = KPipeline(lang_code="a", repo_id="hexgrad/Kokoro-82M", device="cpu")
    except Exception:
        _pipeline_failed = True
        raise
    return _pipeline


def warmup() -> bool:
    """Load Kokoro and speak one word so the model is cached before a batch runs."""
    try:
        pipe = get_pipeline()
        for _ in pipe("Ready.", voice=voice_name(), speed=1.0):
            pass
        return True
    except Exception as exc:
        logger.warning(
            "Kokoro warmup failed (%s: %s); the worker will use Piper",
            type(exc).__name__, exc,
        )
        return False


def kokoro_tts(text: str, voice: str | None = None, speed: float = 1.0):
    """Speak one sentence with Kokoro. Returns (float32 samples, sample_rate). Raises on failure."""
    import numpy as np

    pipe = get_pipeline()
    parts = []
    for item in pipe(text, voice=voice or voice_name(), speed=float(speed)):
        audio = item[2] if len(item) >= 3 else None
        if audio is None:
            continue
        if hasattr(audio, "detach"):
            audio = audio.detach().cpu().numpy()
        arr = np.asarray(audio, dtype=np.float32).reshape(-1)
        if arr.size:
            parts.append(arr)
    if not parts:
        raise RuntimeError("Kokoro returned no audio for: " + text[:60])
    if len(parts) == 1:
        out = parts[0]
    else:
        breath = np.zeros(int(PAUSE_INNER * SAMPLE_RATE), dtype=np.float32)
        pieces = []
        for i, part in enumerate(parts):
            if i:
                pieces.append(breath)
            pieces.append(part)
        out = np.concatenate(pieces)
    return np.clip(out, -1.0, 1.0).astype(np.float32), SAMPLE_RATE


def pause_after(text: str) -> float:
    """Natural pause after one beat, based on how the sentence ends."""
    t = str(text or "").rstrip()
    if t.endswith("?"):
        return PAUSE_QUESTION
    if t.endswith(","):
        return PAUSE_COMMA
    if t.endswith(("!", ".")):
        return PAUSE_SENTENCE
    return PAUSE_SENTENCE if len(t) > 40 else PAUSE_COMMA + 0.1


def beat_speed(base_speed: float, index: int) -> float:
    """Slightly different speed for each beat so the pace feels human."""
    wobble = _BEAT_WOBBLE[index % len(_BEAT_WOBBLE)]
    return round(max(0.7, min(1.5, base_speed * (1.0 + wobble))), 3)


def timeline_fixed(sentences: list[str]) -> float:
    """Seconds in the video that are not speech: lead-in, pauses and tail."""
    return LEAD_IN + TAIL + sum(pause_after(s) for s in sentences)


def total_seconds(durations: list[float], sentences: list[str]) -> float:
    return timeline_fixed(sentences) + sum(durations)


def in_window(seconds: float) -> bool:
    return TARGET_MIN <= seconds <= TARGET_MAX


def next_speed(current: float, voice_seconds: float, fixed: float, target: float = TARGET_MID) -> float:
    """Next Kokoro speed that should move the total near target seconds."""
    want = max(1.0, target - fixed)
    if voice_seconds <= 0:
        return current
    nxt = current * (voice_seconds / want)
    return round(max(MIN_SPEED, min(MAX_SPEED, nxt)), 3)
