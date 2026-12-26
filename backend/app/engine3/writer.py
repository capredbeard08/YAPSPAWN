"""Script writer for Engine 3: Cerebras primary (gpt-oss-120b), Groq fallback.

Cerebras free tier: 5 requests/min, 1M tokens/day. One model request per video,
calls staggered ~15 seconds (the stagger is also the render pace in the worker).
"""
from __future__ import annotations

import asyncio
import json
import re

import httpx

from app.config import settings
from .rules import (
    TYPES,
    check_video,
    ensure_scene_variety,
    estimate_seconds,
    mix_for_count,
    norm,
    repair_video,
    word_count,
)
from .scenes import SCENE_CATALOG

CEREBRAS_BASE = "https://api.cerebras.ai/v1"
CEREBRAS_MODEL = "gpt-oss-120b"
GROQ_BASE = "https://api.groq.com/openai/v1"
GROQ_MODEL_DEFAULT = "openai/gpt-oss-120b"
STAGGER_SECONDS = 15.0

_TRANSPORT: httpx.AsyncBaseTransport | None = None  # tests inject a mock transport


class WriterError(Exception):
    """The writer model could not produce a script."""


class WriterConfigError(WriterError):
    """The writer key is missing on the server."""


def _cerebras_model() -> str:
    return getattr(settings, "cerebras_model", "") or CEREBRAS_MODEL


def _groq_key() -> str:
    return getattr(settings, "groq_api_key", "") or ""


def _groq_base() -> str:
    return getattr(settings, "groq_base_url", "") or GROQ_BASE


def _groq_model() -> str:
    return getattr(settings, "groq_model", "") or GROQ_MODEL_DEFAULT


def system_prompt() -> str:
    return (
        "You write short spoken scripts for faceless vertical stick-figure videos (white stick drawings on black, "
        "big ALL-CAPS title, yellow captions, calm voiceover). You return ONLY one JSON object and nothing else.\n"
        "Rules:\n"
        "- Each video runs 64-75 seconds: exactly 15-17 beats, 175-200 words in total, one spoken sentence per beat.\n"
        "- Structure: hook first (under 15 words, never start with 'Hey guys'), then set-up, turn, number payoff, "
        "lesson, and the LAST beat must be 'Send this to the friend who...'.\n"
        "- Every number you state must be correct. Do the maths.\n"
        "- TITLE: list of 1-2 lines, ALL CAPS, about 14 characters per line (max 18).\n"
        "- SUBTITLE: ALL CAPS, under 35 characters.\n"
        "- CAPTION: one line, a question or curiosity hook.\n"
        "- TAGS: 4-6 hashtags with #, niche first.\n"
        "- TYPE must be exactly one of: " + ", ".join(TYPES) + ".\n"
        "- BEATS: list of 15-17 objects {\"sentence\": string, \"scene\": name, \"args\": object}.\n"
        "- Change the scene every beat. Use at least 5 different scene types per video. Use big() at most 3 times.\n"
        "- SCENES AVAILABLE (scene name and allowed args):\n  " + "\n  ".join(SCENE_CATALOG) + "\n"
        "- Headers, tags and labels must be short ALL-CAPS strings (under 20 characters).\n"
        "- JSON shape: {\"slug\": \"short-topic-slug\", \"TYPE\": \"...\", \"TITLE\": [\"LINE ONE\", \"LINE TWO\"], "
        "\"SUBTITLE\": \"...\", \"CAPTION\": \"...\", \"TAGS\": [\"#money\", ...], "
        "\"BEATS\": [{\"sentence\": \"...\", \"scene\": \"one\", \"args\": {\"header\": \"SEND THIS\", \"pose\": \"point\", \"prop\": \"phone\", \"hcol\": \"YEL\"}}]}"
    )


def user_prompt(niche: str, video_type: str, index: int, total: int, used_titles: list[str],
                used_hooks: list[str], feedback: list[str] | None = None) -> str:
    titles = "; ".join(used_titles[-60:]) or "(none yet)"
    hooks = "; ".join(used_hooks[-30:]) or "(none yet)"
    lines = [
        f"Niche: {niche}.",
        f"Write video {index} of {total} for today's batch.",
        f"FORMAT for this video: {video_type}. Follow that format's style.",
        f"Titles already used (never repeat or reword these): {titles}",
        f"Opening lines already used (never repeat): {hooks}",
        "Return the JSON object for one original video now.",
    ]
    if feedback:
        lines.append("Your previous attempt had these problems; fix every one: " + " | ".join(feedback))
    return "\n".join(lines)


def parse_json_object(content: str) -> dict | None:
    text = str(content or "").strip()
    text = re.sub(r"^```(?:json)?\s*", "", text)
    text = re.sub(r"\s*```$", "", text)
    start = text.find("{")
    if start < 0:
        return None
    try:
        data, _ = json.JSONDecoder().raw_decode(text[start:])
    except ValueError:
        return None
    return data if isinstance(data, dict) else None


async def _post(base_url: str, api_key: str, model: str, messages: list[dict], sleep) -> str:
    payload = {
        "model": model,
        "messages": messages,
        "temperature": 0.8,
        "max_tokens": 4000,
        "response_format": {"type": "json_object"},
    }
    retry_delays = [20, 40]
    last_error = ""
    async with httpx.AsyncClient(timeout=httpx.Timeout(90.0, connect=15.0), transport=_TRANSPORT) as client:
        for attempt in range(len(retry_delays) + 1):
            try:
                response = await client.post(
                    base_url.rstrip("/") + "/chat/completions",
                    headers={"Authorization": "Bearer " + api_key, "Content-Type": "application/json"},
                    json=payload,
                )
            except httpx.HTTPError as exc:
                last_error = type(exc).__name__
                if attempt < len(retry_delays):
                    await sleep(retry_delays[attempt])
                    continue
                raise WriterError("The script writer could not be reached (" + last_error + "). Try again shortly.")
            if response.status_code == 429 or response.status_code >= 500:
                last_error = f"HTTP {response.status_code}"
                if attempt < len(retry_delays):
                    await sleep(retry_delays[attempt])
                    continue
                raise WriterError("The script writer is busy (" + last_error + "). Try again shortly.")
            if response.status_code >= 400:
                detail = ""
                try:
                    detail = str(response.json().get("error", {}).get("message", ""))[:200]
                except Exception:
                    detail = response.text[:200]
                raise WriterError(f"The script writer refused the request (HTTP {response.status_code}): {detail}")
            try:
                data = response.json()
                return data["choices"][0]["message"]["content"]
            except Exception:
                raise WriterError("The script writer returned an unreadable response.")
    raise WriterError("The script writer failed (" + last_error + ").")


async def complete(messages: list[dict], sleep=asyncio.sleep) -> str:
    """Call Cerebras first. On failure (after 429 retries) fall back to Groq."""
    cerebras_key = getattr(settings, "cerebras_api_key", "") or ""
    if not cerebras_key:
        raise WriterConfigError("Stick studio writer key is missing (CEREBRAS_API_KEY)")
    try:
        return await _post(CEREBRAS_BASE, cerebras_key, _cerebras_model(), messages, sleep)
    except WriterError as primary_error:
        groq_key = _groq_key()
        if not groq_key:
            raise primary_error
        try:
            return await _post(_groq_base(), groq_key, _groq_model(), messages, sleep)
        except WriterError as fallback_error:
            raise WriterError(str(primary_error) + " Fallback also failed: " + str(fallback_error))


async def write_script(
    niche: str,
    video_type: str,
    index: int,
    total: int,
    used_titles: list[str],
    used_hooks: list[str],
    sleep=asyncio.sleep,
) -> tuple[dict, list[str]]:
    """Write, repair and check one script. Returns (video, remaining_problems)."""
    history_titles = {norm(t) for t in used_titles}
    history_hooks = {norm(h)[:40] for h in used_hooks}
    feedback: list[str] | None = None
    best: dict | None = None
    best_problems: list[str] = ["no script returned"]
    for attempt in range(2):
        messages = [
            {"role": "system", "content": system_prompt()},
            {"role": "user", "content": user_prompt(niche, video_type, index, total, used_titles, used_hooks, feedback)},
        ]
        content = await complete(messages, sleep=sleep)
        data = parse_json_object(content)
        if data is None:
            feedback = ["response was not a valid JSON object"]
            best_problems = feedback
            continue
        video, _notes = repair_video(data, index=index, forced_type=video_type)
        ensure_scene_variety(video)
        problems = check_video(video, history_titles, set(), set()) + check_video(video, set(), set(), history_hooks)
        # drop duplicate reports from the two checks
        problems = list(dict.fromkeys(problems))
        if best is None or len(problems) < len(best_problems):
            best, best_problems = video, problems
        if not problems:
            break
        feedback = problems
    if best is None:
        raise WriterError("The script writer did not return a usable script. " + "; ".join(best_problems[:2]))
    return best, best_problems


async def generate_scripts(batch_id: str, niche: str, count: int, history: list[str],
                           on_video=None, sleep=asyncio.sleep) -> list[dict]:
    """Write `count` original scripts with the batch format mix, one model request each."""
    plan = mix_for_count(count)
    used_titles = list(history)
    used_hooks: list[str] = []
    videos: list[dict] = []
    for i in range(count):
        video_type = plan[i] if i < len(plan) else TYPES[i % len(TYPES)]
        if i > 0:
            await sleep(STAGGER_SECONDS)
        video, problems = await write_script(niche, video_type, i + 1, count, used_titles, used_hooks, sleep=sleep)
        used_titles.append(" ".join(video["TITLE"]))
        beats = video.get("BEATS") or []
        if beats:
            used_hooks.append(beats[0]["sentence"][:80])
        entry = {
            "position": i + 1,
            "video": video,
            "problems": problems,
            "estimated_seconds": round(estimate_seconds(beats), 1),
            "words": word_count(beats),
        }
        videos.append(entry)
        if on_video is not None:
            await on_video(entry)
    return videos
