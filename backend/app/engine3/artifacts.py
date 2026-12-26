"""Names shared by the Engine 3 worker and API for GitHub Actions artifacts.

The worker uploads each finished mp4 as its own artifact right after the file is
written, so Play and Share work while the rest of the batch is still rendering.
The batch artifact (engine3-videos) stays as the second option.
"""
from __future__ import annotations

import re

ARTIFACT_NAME = "engine3-videos"
ARTIFACT_SCHEME = "github-artifact://"
VIDEO_ARTIFACT_PREFIX = "engine3-video-"


def video_artifact_name(rel: str) -> str:
    """Artifact name for one video path such as ``<batch_id>/<slug>.mp4``.

    Example: ``batch-1/money-habits.mp4`` -> ``engine3-video-batch-1-money-habits``.
    """
    stem = str(rel or "")
    if stem.lower().endswith(".mp4"):
        stem = stem[:-4]
    safe = re.sub(r"[^A-Za-z0-9._-]+", "-", stem.replace("/", "-")).strip("-.")
    if not safe:
        safe = "video"
    return (VIDEO_ARTIFACT_PREFIX + safe)[:240]
