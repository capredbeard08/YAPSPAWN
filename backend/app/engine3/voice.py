"""Voice for Engine 3: Chatterbox-Nano (MIT, CPU) primary, Kokoro and Piper fallback.

Set STICK_TTS to choose the voice:
  chatterbox (default) - Chatterbox-Nano 110M on CPU, 24 kHz mono.
  kokoro               - Kokoro-82M (am_michael) on CPU, 24 kHz mono.
  piper                - Piper en_US-ryan-high only.

Chatterbox speaks one beat at a time, in natural order, with no speed change.
The renderer measures the real audio length of every beat, so the animation and
captions always follow the voice. The video stays inside 64-75 seconds because
the script words are changed, never because the audio is sped up or stretched.

The voice keeps a fixed neutral reference clip (a small WAV under this folder).
It is made once with the model's own built-in synthetic voice and reused for
every video, so all videos sound the same and no real person's voice is cloned.
Inline emotion tags such as [sigh], [chuckle] and [laugh] are passed to the
model in the speech text and removed from captions and subtitles by strip_tags.

This module imports only the standard library at load time, so the API process
can import it cheaply. numpy/torch/chatterbox load only inside a render call.
"""
from __future__ import annotations

import logging
import os
import re
import wave
from pathlib import Path

logger = logging.getLogger("syncral.engine3.voice")

# Kokoro fallback settings (kept so STICK_TTS=kokoro still works).
DEFAULT_VOICE = "am_michael"
SAMPLE_RATE = 24000  # Kokoro and Chatterbox both output 24 kHz mono audio

PROVIDERS = ("chatterbox", "kokoro", "piper")
DEFAULT_PROVIDER = "chatterbox"

# Chatterbox settings. Nano is the 110M CPU model; Turbo is the 350M model.
DEFAULT_CHATTERBOX_MODEL = "nano"
# Expressive storyteller setting. The value is passed to the model conditioning.
# Chatterbox-Nano/Turbo ignore the exaggeration flag (their code logs that it is
# not supported); the fixed reference clip and the script punctuation set the
# warmth. Keep the setting so the value is visible, tested and ready for models
# that support it (the original Chatterbox 500M / Multilingual V3).
DEFAULT_EXAGGERATION = 0.7

# Pause plan (seconds). Natural pauses, no constant robotic pace and no speed change.
LEAD_IN = 0.6
TAIL = 0.8
PAUSE_COMMA = 0.20        # after a comma or a clause that continues
PAUSE_SENTENCE = 0.40     # after a full stop inside the same beat
PAUSE_BEAT = 0.55         # after a full stop at a beat change (slightly longer)
PAUSE_QUESTION = 0.45     # after a question
GAP_PIPER = 0.55          # Piper fallback gap

TARGET_MIN = 64.0
TARGET_MAX = 75.0
TARGET_MID = 69.5
MIN_SPEED = 1.0  # kept for API compatibility; Engine 3 never speeds up audio
MAX_SPEED = 1.0

# Inline emotion tags that Chatterbox understands. They stay in the speech text
# and are removed from captions, subtitles and on-screen text.
EMOTION_TAGS = (
    "laugh", "sigh", "chuckle", "cough", "gasp", "groan", "sniff", "sob",
    "giggle", "yawn", "hmph", "uhm", "whisper", "cry",
)
_TAG_RE = re.compile(r"\[(?:" + "|".join(EMOTION_TAGS) + r")\]", re.IGNORECASE)

# A neutral narration passage (no real person) used once to make the fixed
# reference clip when the packaged WAV is missing.
REFERENCE_TEXT = (
    "Let me tell you a story. It is not about luck, and it is not about working harder. "
    "It is about one small choice you make every single day, and the quiet power it gives "
    "you over time."
)
REFERENCE_FILE = "chatterbox_reference.wav"
REFERENCE_MIN_SECONDS = 5.0

_pipeline = None
_pipeline_failed = False
_model = None
_model_failed = False
_model_key = None
_conditioned_key = None
_warned_ignored = False


# ---------- provider and settings ----------

def provider() -> str:
    """Active voice provider: chatterbox (default), kokoro or piper."""
    value = os.environ.get("STICK_TTS", "").strip().lower()
    if value in PROVIDERS:
        return value
    if value:
        logger.warning("Unknown STICK_TTS=%r; using %s", value, DEFAULT_PROVIDER)
    return DEFAULT_PROVIDER


def uses_chatterbox() -> bool:
    return provider() == "chatterbox"


def chatterbox_model() -> str:
    """Chatterbox checkpoint: nano (default, 110M CPU) or turbo (350M)."""
    value = os.environ.get("STICK_TTS_MODEL", "").strip().lower()
    return "turbo" if value == "turbo" else DEFAULT_CHATTERBOX_MODEL


def chatterbox_device() -> str:
    value = os.environ.get("STICK_TTS_DEVICE", "").strip().lower()
    if value in ("cpu", "cuda", "mps"):
        return value
    # Default is CPU on the runner. "auto" uses CUDA only when it is present.
    if value == "auto":
        try:
            import torch

            return "cuda" if torch.cuda.is_available() else "cpu"
        except Exception:
            return "cpu"
    return "cpu"


def chatterbox_exaggeration() -> float:
    """Expressive control (0.0-2.0). Read from STICK_TTS_EXAGGERATION."""
    raw = os.environ.get("STICK_TTS_EXAGGERATION", "").strip()
    try:
        value = float(raw) if raw else DEFAULT_EXAGGERATION
    except ValueError:
        value = DEFAULT_EXAGGERATION
    return round(max(0.0, min(2.0, value)), 2)


def voice_name() -> str:
    return os.environ.get("STICK_KOKORO_VOICE", "").strip() or DEFAULT_VOICE


def _packaged_reference() -> Path:
    return Path(__file__).resolve().with_name("voices") / REFERENCE_FILE


def reference_path() -> Path:
    """Path of the fixed reference clip: env override, voice dir, then packaged WAV."""
    override = os.environ.get("STICK_TTS_REFERENCE", "").strip()
    if override:
        return Path(override)
    voice_dir = os.environ.get("STICK_VOICE_DIR", "").strip()
    if voice_dir:
        candidate = Path(voice_dir) / REFERENCE_FILE
        if candidate.is_file():
            return candidate
    return _packaged_reference()


def _reference_target() -> Path:
    """Where a newly generated reference clip is written."""
    override = os.environ.get("STICK_TTS_REFERENCE", "").strip()
    if override:
        return Path(override)
    return _packaged_reference()


# ---------- text helpers ----------

def strip_tags(text: str) -> str:
    """Remove inline emotion tags and extra spaces for captions and subtitles."""
    clean = _TAG_RE.sub(" ", str(text or ""))
    return re.sub(r"\s+", " ", clean).strip()


def has_tags(text: str) -> bool:
    return bool(_TAG_RE.search(str(text or "")))


def pause_after(text: str, beat_change: bool = True) -> float:
    """Natural pause after one beat, based on how the sentence ends.

    A beat change (a new sentence in the script) gets a slightly longer pause
    than a sentence inside one beat. A comma gets a short natural pause.
    """
    t = strip_tags(text).rstrip()
    if t.endswith(","):
        return PAUSE_COMMA
    if t.endswith("?"):
        return PAUSE_QUESTION
    if t.endswith(("!", ".")):
        return PAUSE_BEAT if beat_change else PAUSE_SENTENCE
    return (PAUSE_BEAT if beat_change else PAUSE_SENTENCE) if len(t) > 40 else PAUSE_COMMA + 0.05


def timeline_fixed(sentences: list[str], beat_change: bool = True) -> float:
    """Seconds in the video that are not speech: lead-in, pauses and tail."""
    return LEAD_IN + TAIL + sum(pause_after(s, beat_change=beat_change) for s in sentences)


def total_seconds(durations: list[float], sentences: list[str], beat_change: bool = True) -> float:
    return timeline_fixed(sentences, beat_change=beat_change) + sum(durations)


def in_window(seconds: float) -> bool:
    return TARGET_MIN <= seconds <= TARGET_MAX


# ---------- WAV helper ----------

def _write_wav(path: Path, samples, sample_rate: int) -> None:
    import numpy as np

    path.parent.mkdir(parents=True, exist_ok=True)
    arr = np.clip(np.asarray(samples, dtype=np.float32).reshape(-1), -1.0, 1.0)
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(int(sample_rate))
        wf.writeframes((arr * 32767.0).astype(np.int16).tobytes())


def _to_numpy(audio):
    import numpy as np

    if hasattr(audio, "detach"):
        audio = audio.detach().cpu().numpy()
    return np.asarray(audio, dtype=np.float32).reshape(-1)


# ---------- Chatterbox ----------

def get_model():
    """Return one shared Chatterbox model (Nano on CPU by default). Raises on failure."""
    global _model, _model_failed, _model_key, _warned_ignored
    key = (chatterbox_model(), chatterbox_device())
    if _model is not None and _model_key == key:
        return _model
    if _model_failed and _model_key == key:
        raise RuntimeError("Chatterbox model is not available")
    try:
        from chatterbox.tts_turbo import ChatterboxTurboTTS

        model = ChatterboxTurboTTS.from_pretrained(
            device=key[1], nano=(key[0] != "turbo"),
        )
    except Exception:
        _model_failed = True
        _model_key = key
        raise
    _model = model
    _model_key = key
    _model_failed = False
    _conditioned_key = None
    logger.info(
        "Chatterbox model=%s device=%s sr=%s",
        getattr(model, "model_label", key[0]), key[1], getattr(model, "sr", SAMPLE_RATE),
    )
    if chatterbox_exaggeration() > 0 and not _warned_ignored:
        _warned_ignored = True
        logger.info(
            "Chatterbox exaggeration=%.2f is requested; Nano/Turbo ignore this flag and use the fixed reference clip",
            chatterbox_exaggeration(),
        )
    return _model


def ensure_reference(model=None) -> Path:
    """Return the fixed neutral reference clip. Make it once with the built-in voice if missing."""
    path = reference_path()
    if path.is_file() and path.stat().st_size > 1000:
        return path
    model = model if model is not None else get_model()
    target = _reference_target()
    if target.is_file() and target.stat().st_size > 1000:
        return target
    # No reference clip yet: speak the neutral passage with the model's built-in
    # synthetic voice (never a real person's voice), save it, and reuse it forever.
    wav = model.generate(REFERENCE_TEXT)
    samples = _to_numpy(wav)
    sr = int(getattr(model, "sr", SAMPLE_RATE))
    if samples.size / sr < REFERENCE_MIN_SECONDS:
        raise RuntimeError("Chatterbox reference clip is too short")
    _write_wav(target, samples, sr)
    logger.info("Wrote fixed Chatterbox reference clip: %s (%.1fs)", target, samples.size / sr)
    return target


def _ensure_conditionals(model) -> Path:
    """Condition the model once on the fixed reference clip and the exaggeration value."""
    global _conditioned_key
    ref = ensure_reference(model)
    key = (str(ref), chatterbox_exaggeration())
    if _conditioned_key == key:
        return ref
    model.prepare_conditionals(str(ref), exaggeration=chatterbox_exaggeration())
    _conditioned_key = key
    return ref


def chatterbox_tts(text: str):
    """Speak one sentence with Chatterbox. Returns (float32 samples, sample_rate). Raises on failure."""
    model = get_model()
    _ensure_conditionals(model)
    wav = model.generate(str(text))
    arr = _to_numpy(wav)
    if arr.size == 0:
        raise RuntimeError("Chatterbox returned no audio for: " + str(text)[:60])
    sr = int(getattr(model, "sr", SAMPLE_RATE))
    return arr, sr


# ---------- Kokoro fallback ----------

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


def kokoro_tts(text: str, voice: str | None = None):
    """Speak one sentence with Kokoro at its natural pace (no speed change). Returns (samples, sr)."""
    import numpy as np

    pipe = get_pipeline()
    parts = []
    for item in pipe(text, voice=voice or voice_name(), speed=1.0):
        audio = item[2] if len(item) >= 3 else None
        if audio is None:
            continue
        arr = _to_numpy(audio)
        if arr.size:
            parts.append(arr)
    if not parts:
        raise RuntimeError("Kokoro returned no audio for: " + text[:60])
    out = parts[0] if len(parts) == 1 else np.concatenate(parts)
    return np.clip(out, -1.0, 1.0).astype(np.float32), SAMPLE_RATE


# ---------- warmup ----------

def warmup() -> bool:
    """Load the selected voice and speak one word so the model is cached before a batch runs."""
    active = provider()
    if active == "piper":
        return False
    if active == "kokoro":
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
    try:
        model = get_model()
        _ensure_conditionals(model)
        model.generate("Ready.")
        ensure_reference(model)
        return True
    except Exception as exc:
        logger.warning(
            "Chatterbox warmup failed (%s: %s); the worker will use Piper",
            type(exc).__name__, exc,
        )
        return False
