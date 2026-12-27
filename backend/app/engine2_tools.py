"""Extra Engine 2 tools: a keyword scout for titles, and a safe check of whether uploads can be public."""
from __future__ import annotations

import asyncio
import logging
import re
import tempfile
import time
from collections import Counter
from datetime import datetime, timedelta, timezone
from pathlib import Path

import httpx
from fastapi import APIRouter, Body, Depends, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession

from app import engine2
from app.config import settings
from app.db import get_session
from app.engine2 import clean_text as _clean
from app.engine2_generate import call_groq
from app.engine2_testvideo import test_video_bytes
from app.security import require_app_token

router = APIRouter(prefix="/v1/engine2", dependencies=[Depends(require_app_token)])
logger = logging.getLogger(__name__)

YT_API = "https://www.googleapis.com/youtube/v3"
_YT_TRANSPORT: httpx.AsyncBaseTransport | None = None  # tests inject mocks
_last_visibility_test: float | None = None


# --- Keyword scout -------------------------------------------------------------

async def competitor_videos(topic: str) -> list[dict]:
    """Public, recent, popular short videos for the topic, with the tags their owners chose."""
    if not settings.youtube_api_key:
        raise HTTPException(424, "The keyword scout is not set up on the server yet: YOUTUBE_API_KEY is missing.")
    since = (datetime.now(timezone.utc) - timedelta(days=365)).strftime("%Y-%m-%dT%H:%M:%SZ")
    async with httpx.AsyncClient(base_url=YT_API, timeout=httpx.Timeout(10.0, read=25.0), transport=_YT_TRANSPORT) as client:
        found = await client.get("/search", params={
            "part": "snippet", "q": topic, "type": "video", "videoDuration": "short", "order": "viewCount",
            "publishedAfter": since, "relevanceLanguage": "en", "maxResults": 12, "key": settings.youtube_api_key,
        })
        if found.status_code == 403:
            raise HTTPException(429, "YouTube's daily search allowance for this project is used up. Try again tomorrow.")
        if not found.is_success:
            raise HTTPException(502, f"YouTube search returned HTTP {found.status_code}.")
        ids = [item["id"]["videoId"] for item in found.json().get("items", []) if item.get("id", {}).get("videoId")]
        if not ids:
            return []
        details = await client.get("/videos", params={"part": "snippet,statistics", "id": ",".join(ids), "key": settings.youtube_api_key})
        if not details.is_success:
            raise HTTPException(502, f"YouTube video lookup returned HTTP {details.status_code}.")
    videos = []
    for item in details.json().get("items", []):
        snippet, stats = item.get("snippet", {}), item.get("statistics", {})
        videos.append({
            "title": snippet.get("title", ""),
            "channel": snippet.get("channelTitle", ""),
            "views": int(stats.get("viewCount", 0) or 0),
            "tags": [str(t) for t in (snippet.get("tags") or [])][:12],
        })
    videos.sort(key=lambda v: v["views"], reverse=True)
    return videos[:8]


def common_tags(videos: list[dict], limit: int = 10) -> list[str]:
    counts: Counter = Counter()
    first_seen: dict[str, int] = {}
    for video in videos:
        for tag in dict.fromkeys(t.casefold() for t in video["tags"]):  # once per video, in a stable order
            counts[tag] += 1
            first_seen.setdefault(tag, len(first_seen))
    ranked = sorted(counts, key=lambda tag: (-counts[tag], first_seen[tag]))
    return [tag for tag in ranked if counts[tag] >= 2][:limit]


def _check_options(data: dict) -> dict:
    titles = []
    for raw in data.get("titles") or []:
        title = _clean(raw, 100)
        if 10 <= len(title) and title not in titles:
            titles.append(title)
    if len(titles) < 3:
        raise HTTPException(502, "The title writer did not return enough usable options. Try again.")
    hashtags = []
    for raw in (data.get("hashtags") or [])[:5]:
        tag = re.sub(r"[^\w]", "", str(raw))[:30]
        if tag and f"#{tag}" not in hashtags:
            hashtags.append(f"#{tag}")
    tags = [t for t in dict.fromkeys(_clean(x, 30) for x in (data.get("tags") or [])[:10]) if t]
    return {"titles": titles[:5], "hashtags": hashtags[:5], "tags": tags}


@router.post("/scout")
async def scout(payload: dict = Body(...)):
    topic = _clean(payload.get("topic"), 120)
    narration = _clean(payload.get("narration"), 1500)
    if not topic:
        raise HTTPException(422, "A topic is required.")
    videos = await competitor_videos(topic)
    listing = "\n".join(f'- "{v["title"]}" ({v["views"]:,} views) tags: {", ".join(v["tags"][:6]) or "none"}' for v in videos) or "(no comparable videos found)"
    messages = [
        {"role": "system", "content": "You write YouTube Shorts titles. Reply with one JSON object and nothing else."},
        {"role": "user", "content": (
            f"TOPIC: {topic}\nOUR NARRATION (titles must be true to this):\n{narration or '(not provided)'}\n\n"
            f"POPULAR RECENT SHORTS ON THIS TOPIC (for patterns only; never copy a title):\n{listing}\n\n"
            "Write 5 distinct title options: at most 70 characters, the main keyword in the first 40 characters, a curiosity hook, "
            "no ALL CAPS words, no claim that the narration does not support. Also give 3 to 5 hashtags (no # sign, no spaces) and up to 8 search tags.\n"
            'Answer as {"titles": ["..."], "hashtags": ["..."], "tags": ["..."]}'
        )},
    ]
    options = _check_options(await call_groq(messages))
    return {
        "options": options,
        "reference": {"videos": [{"title": v["title"], "views": v["views"]} for v in videos], "common_tags": common_tags(videos)},
        "note": "These are patterns from popular videos, not rules from YouTube's algorithm.",
    }


# --- Public-upload check -----------------------------------------------------------

@router.post("/upload-test")
async def upload_test(payload: dict = Body(default={}), session: AsyncSession = Depends(get_session)):
    """Upload a 2-second test video as UNLISTED. If YouTube applies 'unlisted', public uploads are allowed; 'private' means locked."""
    global _last_visibility_test
    if _last_visibility_test is not None and time.monotonic() - _last_visibility_test < 300:
        raise HTTPException(429, "A test upload was just made. Wait a few minutes before testing again.")
    credentials = await engine2._load_credentials(session, _clean(payload.get("channel_id"), 64) or None)
    _last_visibility_test = time.monotonic()
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / "visibility-test.mp4"
        path.write_bytes(test_video_bytes())
        metadata = {
            "title": "Syncral visibility test (safe to delete)",
            "description": "A two-second test upload from Syncral to check upload visibility. Safe to delete.",
            "tags": [], "privacy_status": "unlisted", "category_id": "27",
        }
        try:
            result = await asyncio.to_thread(engine2.upload_video, credentials, str(path), metadata)
        except Exception as exc:
            logger.exception("Visibility test upload failed (%s)", type(exc).__name__)
            raise HTTPException(502, "YouTube rejected or interrupted the test upload: " + type(exc).__name__)
    applied = result.get("privacy_status")
    locked = applied == "private"
    return {
        "requested": "unlisted",
        "applied": applied,
        "public_uploads_allowed": not locked,
        "video_url": result.get("url"),
        "message": (
            "YouTube forced the test video to private. Your Google project has not passed YouTube's API audit, so uploads and scheduled releases will stay private until it does."
            if locked else
            f"YouTube applied '{applied}', so public uploads and scheduled releases should work."
        ),
        "cleanup": "A test video named 'Syncral visibility test (safe to delete)' is now in YouTube Studio. You can delete it.",
    }
