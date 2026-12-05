"""Provider-neutral clipping contracts and optional ClipsAI capability check."""
from __future__ import annotations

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


class ClipsAIAdapter:
    """Do not claim gaming highlight support until a real sample passes evaluation.

    ClipsAI is an optional candidate generator/reframing component. Its
    installation and model dependencies are intentionally isolated from the
    API image; the media-worker image will enable it after benchmark tests.
    """
    def __init__(self):
        try:
            import clipsai  # noqa: F401
        except ImportError as exc:
            raise ClippingError(
                "ClipsAI is not installed in this worker image; clipping is not configured"
            ) from exc

    async def analyze(self, source: str | Path) -> list[ClipCandidate]:
        raise ClippingError(
            "ClipsAI adapter requires a version-pinned integration test before activation"
        )
