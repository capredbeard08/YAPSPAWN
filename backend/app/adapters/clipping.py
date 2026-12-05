"""Local media-activity candidate generator.

This is deliberately a heuristic, not a semantic gaming-event AI. It combines
short-window audio energy and FFmpeg scene-change density to rank candidate
moments for human review. It never claims to understand gameplay or speech.
"""
from __future__ import annotations

import asyncio
import math
import re
import tempfile
import wave
from dataclasses import dataclass
from pathlib import Path


class ClippingError(RuntimeError):
    pass


@dataclass
class ClipCandidate:
    start_seconds: float
    end_seconds: float
    score: float
    reason: str = ""


def _audio_energy(path: Path) -> list[float]:
    values: list[float] = []
    with wave.open(str(path), "rb") as audio:
        channels, width, rate = audio.getnchannels(), audio.getsampwidth(), audio.getframerate()
        if width != 2:
            raise ClippingError("Audio analysis expected 16-bit PCM")
        while True:
            raw = audio.readframes(rate)
            if not raw:
                break
            count = len(raw) // 2
            if not count:
                continue
            total = 0.0
            for i in range(0, len(raw) - 1, 2):
                sample = int.from_bytes(raw[i:i+2], "little", signed=True)
                total += sample * sample
            values.append(math.sqrt(total / count) / 32768.0)
    return values


class ActivityClipAnalyzer:
    def __init__(self, clip_seconds: int = 35, max_candidates: int = 5):
        self.clip_seconds = clip_seconds
        self.max_candidates = max_candidates

    async def analyze(self, source: str | Path, duration: float | None = None) -> list[ClipCandidate]:
        source = Path(source)
        if not source.is_file():
            raise ClippingError("Source media does not exist")
        with tempfile.TemporaryDirectory(prefix="yapspawn-analysis-") as tmp:
            wav_path = Path(tmp) / "audio.wav"
            audio_proc = await asyncio.create_subprocess_exec(
                "ffmpeg", "-v", "error", "-y", "-i", str(source), "-vn",
                "-ac", "1", "-ar", "16000", "-c:a", "pcm_s16le", str(wav_path),
                stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.PIPE,
            )
            _, err = await asyncio.wait_for(audio_proc.communicate(), timeout=600)
            if audio_proc.returncode:
                raise ClippingError("Audio analysis failed: " + err.decode("utf-8", "replace")[-500:])
            audio = _audio_energy(wav_path)

        scene_proc = await asyncio.create_subprocess_exec(
            "ffmpeg", "-hide_banner", "-i", str(source), "-vf",
            "select='gt(scene,0.25)',showinfo", "-an", "-f", "null", "-",
            stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.PIPE,
        )
        _, scene_err = await asyncio.wait_for(scene_proc.communicate(), timeout=600)
        scene_times = [float(x) for x in re.findall(rb"pts_time:([0-9.]+)", scene_err)]
        actual_duration = float(duration or len(audio) or 0)
        if actual_duration <= 0:
            actual_duration = max(len(audio), 1)
        length = min(float(self.clip_seconds), actual_duration)
        if actual_duration <= length:
            return [ClipCandidate(0.0, actual_duration, 50.0, "Entire source is shorter than the target clip.")]

        energies = audio or [0.0]
        peak = max(energies) or 1.0
        stride = max(5, self.clip_seconds // 3)
        candidates: list[ClipCandidate] = []
        start = 0
        while start + length <= actual_duration + 0.01:
            end = min(actual_duration, start + length)
            lo, hi = max(0, int(start)), min(len(energies), int(math.ceil(end)))
            window_energy = energies[lo:hi] or [0.0]
            energy_score = min(1.0, (sum(window_energy) / len(window_energy)) / peak)
            scene_count = sum(start <= t <= end for t in scene_times)
            scene_score = min(1.0, scene_count / max(3.0, length / 8.0))
            score = round((0.6 * energy_score + 0.4 * scene_score) * 100, 1)
            candidates.append(ClipCandidate(start, end, score,
                f"Audio activity {energy_score:.2f}; scene-change density {scene_count}"))
            start += stride

        # Prefer distinct moments rather than returning overlapping windows.
        selected: list[ClipCandidate] = []
        for candidate in sorted(candidates, key=lambda item: item.score, reverse=True):
            if all(candidate.end_seconds <= item.start_seconds or candidate.start_seconds >= item.end_seconds for item in selected):
                selected.append(candidate)
            if len(selected) >= self.max_candidates:
                break
        return sorted(selected, key=lambda item: item.start_seconds)


class ClipsAIAdapter:
    """Optional integration placeholder; not enabled without a pinned test suite."""
    def __init__(self):
        raise ClippingError("ClipsAI is not enabled; YAPSPAWN uses its local activity analyzer.")
