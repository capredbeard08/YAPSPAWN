"""Subtitle generation helpers for timestamped transcription segments."""
from pathlib import Path


def _srt_timestamp(seconds: float) -> str:
    milliseconds = max(0, round(float(seconds) * 1000))
    hours, remainder = divmod(milliseconds, 3_600_000)
    minutes, remainder = divmod(remainder, 60_000)
    whole_seconds, millis = divmod(remainder, 1000)
    return f"{hours:02}:{minutes:02}:{whole_seconds:02},{millis:03}"


def write_srt(segments: list[dict], destination: Path, duration: float) -> int:
    """Write safe clip-relative SRT cues, clipping invalid/out-of-range timestamps."""
    cues = []
    for segment in segments:
        try:
            start = max(0.0, float(segment.get("start", 0)))
            end = min(float(duration), float(segment.get("end", 0)))
            text = " ".join(str(segment.get("text") or "").replace("\n", " ").split())
            if not text or end <= start:
                continue
            cues.append((start, end, text[:500]))
        except (TypeError, ValueError, AttributeError):
            continue
    cues.sort(key=lambda cue: (cue[0], cue[1]))
    lines = []
    for index, (start, end, text) in enumerate(cues, 1):
        lines.extend([str(index), f"{_srt_timestamp(start)} --> {_srt_timestamp(end)}", text, ""])
    Path(destination).write_text("\n".join(lines), encoding="utf-8")
    return len(cues)
