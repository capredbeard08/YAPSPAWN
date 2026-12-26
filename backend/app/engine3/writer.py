"""Script writer for Engine 3: Gemini primary (free tier), Cerebras and Groq fallback.

Gemini runs first (plain REST call to generateContent, no extra SDK). If
GEMINI_API_KEY is missing or Gemini fails, the writer falls back to Cerebras
(gpt-oss-120b, or the CEREBRAS_MODEL setting such as inkling-2-small) and then
to Groq. Each video is written in two steps when Gemini is available: a first
draft, then a strict short-form editor pass that improves the draft against the
script formula checklist. Calls are staggered ~15 seconds (also the render pace
in the worker).
"""
from __future__ import annotations

import asyncio
import json
import logging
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

logger = logging.getLogger("syncral.engine3.writer")

GEMINI_BASE = "https://generativelanguage.googleapis.com/v1beta"
GEMINI_MODEL_DEFAULT = "gemini-helium"
CEREBRAS_BASE = "https://api.cerebras.ai/v1"
CEREBRAS_MODEL = "gpt-oss-120b"
GROQ_BASE = "https://api.groq.com/openai/v1"
GROQ_MODEL_DEFAULT = "openai/gpt-oss-120b"
STAGGER_SECONDS = 15.0
MISSING_KEY_ERROR = "Stick studio writer key is missing (GEMINI_API_KEY or CEREBRAS_API_KEY)"

_TRANSPORT: httpx.AsyncBaseTransport | None = None  # tests inject a mock transport


class WriterError(Exception):
    """The writer model could not produce a script."""


class WriterConfigError(WriterError):
    """The writer key is missing on the server."""


def _gemini_key() -> str:
    return getattr(settings, "gemini_api_key", "") or ""


def _gemini_model() -> str:
    return getattr(settings, "gemini_model", "") or GEMINI_MODEL_DEFAULT


def _gemini_base() -> str:
    return getattr(settings, "gemini_base_url", "") or GEMINI_BASE


def _cerebras_key() -> str:
    return getattr(settings, "cerebras_api_key", "") or ""


def _cerebras_model() -> str:
    return getattr(settings, "cerebras_model", "") or CEREBRAS_MODEL


def _groq_key() -> str:
    return getattr(settings, "groq_api_key", "") or ""


def _groq_base() -> str:
    return getattr(settings, "groq_base_url", "") or GROQ_BASE


def _groq_model() -> str:
    return getattr(settings, "groq_model", "") or GROQ_MODEL_DEFAULT


FORMULA_RULES = (
    "SCRIPT FORMULA (follow every point):\n"
    "- First 3 seconds: the first sentence is a strong hook. Use a bold claim, a surprising number, a sharp question "
    "or a pattern interrupt. Under 15 words. Never start with 'Hey guys'.\n"
    "- Open loop: open a clear question or promise in the first 2-3 beats. Do not answer it until the payoff.\n"
    "- Concrete numbers and details: use real, specific numbers, prices, times, ages or examples. Every number you "
    "state must be correct. Do the maths. No vague words where a number fits.\n"
    "- One clear turn: exactly one surprise, reversal or reveal in the middle. One story, one lesson.\n"
    "- Payoff line: the key insight lands in a clear payoff sentence near the end, before the last beat.\n"
    "- Spoken-word register: write how a friend talks out loud. Short sentences, contractions, plain words. "
    "No filler ('in today's video', 'let's dive in', 'at the end of the day') and no generic advice "
    "('just work hard', 'believe in yourself'). Every line adds a new fact, number or picture.\n"
    "- Last beat must start with 'Send this to the friend who...' (a short, specific call to share).\n"
)


def system_prompt() -> str:
    return (
        "You write short spoken scripts for faceless vertical stick-figure videos (white stick drawings on black, "
        "big ALL-CAPS title, yellow captions, calm voiceover). You return ONLY one JSON object and nothing else.\n"
        "Rules:\n"
        "- Each video runs 64-75 seconds: exactly 15-17 beats, 175-200 words in total, one spoken sentence per beat.\n"
        "- Structure: hook(s), set-up with stakes, turn, payoff/lesson, and the LAST beat must be "
        "'Send this to the friend who...'.\n"
        + FORMULA_RULES +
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


def editor_system_prompt() -> str:
    return (
        "You are a strict short-form editor. You get one JSON script for a faceless vertical stick-figure "
        "video and you return an improved JSON object only.\n"
        "Review the script against this checklist and fix every weak point:\n"
        "1. Hook: the first sentence grabs attention in the first 3 seconds (under 15 words, bold claim, number, "
        "question or pattern interrupt). Never 'Hey guys'.\n"
        "2. Open loop: an early question or promise stays open until the payoff.\n"
        "3. Concrete numbers and details: keep real, correct numbers and specific examples; replace vague words "
        "with facts. Check every calculation.\n"
        "4. One clear turn: exactly one surprise, reversal or reveal.\n"
        "5. Payoff line: the key insight lands clearly near the end, before the last beat.\n"
        "6. Spoken-word register: short spoken sentences, contractions, plain words. Cut filler, clichés and "
        "generic advice. Every line must add a fact, number or picture.\n"
        "7. Last beat must be 'Send this to the friend who...'.\n"
        + FORMULA_RULES +
        "Hard limits: keep 64-75 seconds, 15-17 beats, 175-200 words total, one spoken sentence per beat, at least 4 "
        "different scene types, big() at most 3 times, and the same format (TYPE) as the draft.\n"
        "- Keep the exact JSON shape: slug, TYPE, TITLE (1-2 ALL-CAPS lines, about 14 characters each, max 18), "
        "SUBTITLE (ALL-CAPS, under 35 characters), CAPTION (one line), TAGS (4-6 hashtags), "
        "BEATS ({\"sentence\", \"scene\", \"args\"}).\n"
        "- Use only these scenes (scene name and allowed args):\n  " + "\n  ".join(SCENE_CATALOG) + "\n"
        "Return ONLY the improved JSON object and nothing else."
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


def editor_user_prompt(video: dict, video_type: str) -> str:
    return (
        f"FORMAT for this video (keep it): {video_type}.\n"
        "Improve this draft as a strict short-form editor. Keep its topic and format, fix every weak point in the "
        "checklist, and return the improved JSON object only.\n\n"
        + json.dumps(video, ensure_ascii=False)
    )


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


async def _gemini_post(messages: list[dict], sleep) -> str:
    """Plain REST call to the Gemini generateContent endpoint. Raises WriterError on failure."""
    key = _gemini_key()
    if not key:
        raise WriterError("The Gemini script writer key is missing (GEMINI_API_KEY).")
    system_text = "\n\n".join(str(m.get("content") or "") for m in messages if m.get("role") == "system").strip()
    user_text = "\n\n".join(str(m.get("content") or "") for m in messages if m.get("role") != "system").strip()
    payload: dict = {
        "contents": [{"role": "user", "parts": [{"text": user_text}]}],
        "generationConfig": {
            "temperature": 0.85,
            "maxOutputTokens": 8192,
            "responseMimeType": "application/json",
        },
    }
    if system_text:
        payload["systemInstruction"] = {"parts": [{"text": system_text}]}
    url = _gemini_base().rstrip("/") + "/models/" + _gemini_model() + ":generateContent"
    retry_delays = [20, 40]
    last_error = ""
    async with httpx.AsyncClient(timeout=httpx.Timeout(120.0, connect=15.0), transport=_TRANSPORT) as client:
        for attempt in range(len(retry_delays) + 1):
            try:
                response = await client.post(
                    url,
                    headers={"x-goog-api-key": key, "Content-Type": "application/json"},
                    json=payload,
                )
            except httpx.HTTPError as exc:
                last_error = type(exc).__name__
                if attempt < len(retry_delays):
                    await sleep(retry_delays[attempt])
                    continue
                raise WriterError("The Gemini script writer could not be reached (" + last_error + "). Try again shortly.")
            if response.status_code == 429 or response.status_code >= 500:
                last_error = f"HTTP {response.status_code}"
                if attempt < len(retry_delays):
                    await sleep(retry_delays[attempt])
                    continue
                raise WriterError("The Gemini script writer is busy (" + last_error + "). Try again shortly.")
            if response.status_code >= 400:
                detail = ""
                try:
                    detail = str(response.json().get("error", {}).get("message", ""))[:200]
                except Exception:
                    detail = response.text[:200]
                raise WriterError(f"The Gemini script writer refused the request (HTTP {response.status_code}): {detail}")
            try:
                data = response.json()
            except Exception:
                raise WriterError("The Gemini script writer returned an unreadable response.")
            candidates = data.get("candidates") or []
            if not candidates:
                reason = ""
                try:
                    reason = str((data.get("promptFeedback") or {}).get("blockReason") or "")[:80]
                except Exception:
                    reason = ""
                raise WriterError("The Gemini script writer returned no script" + (f" ({reason})." if reason else "."))
            parts = (candidates[0].get("content") or {}).get("parts") or []
            text = "".join(
                str(part.get("text") or "") for part in parts if isinstance(part, dict) and not part.get("thought")
            )
            if not text.strip():
                raise WriterError("The Gemini script writer returned an empty script.")
            return text
    raise WriterError("The Gemini script writer failed (" + last_error + ").")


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
    """Call Gemini first. If the key is missing or Gemini fails, fall back to Cerebras, then Groq."""
    gemini_key = _gemini_key()
    cerebras_key = _cerebras_key()
    groq_key = _groq_key()
    if not gemini_key and not cerebras_key:
        raise WriterConfigError(MISSING_KEY_ERROR)
    errors: list[str] = []
    if gemini_key:
        try:
            return await _gemini_post(messages, sleep)
        except WriterError as exc:
            if not cerebras_key and not groq_key:
                raise
            logger.warning("Gemini script writer failed (%s). Using the fallback writer.", exc)
            errors.append(str(exc))
    if cerebras_key:
        try:
            return await _post(CEREBRAS_BASE, cerebras_key, _cerebras_model(), messages, sleep)
        except WriterError as exc:
            errors.append("Cerebras fallback also failed: " + str(exc))
    if groq_key:
        try:
            return await _post(_groq_base(), groq_key, _groq_model(), messages, sleep)
        except WriterError as exc:
            errors.append("Groq fallback also failed: " + str(exc))
    if not errors:
        raise WriterConfigError(MISSING_KEY_ERROR)
    raise WriterError(" ".join(errors))


def _script_problems(video: dict, history_titles: set[str], history_hooks: set[str]) -> list[str]:
    problems = check_video(video, history_titles, set(), set()) + check_video(video, set(), set(), history_hooks)
    return list(dict.fromkeys(problems))


async def rewrite_script(video: dict, video_type: str, index: int = 1, sleep=asyncio.sleep) -> dict | None:
    """Second Gemini call: strict short-form editor pass. Returns the improved script, or None."""
    if not _gemini_key():
        return None
    messages = [
        {"role": "system", "content": editor_system_prompt()},
        {"role": "user", "content": editor_user_prompt(video, video_type)},
    ]
    try:
        content = await _gemini_post(messages, sleep)
    except WriterError as exc:
        logger.warning("Gemini rewrite pass failed (%s); keeping the first draft.", exc)
        return None
    data = parse_json_object(content)
    if data is None:
        return None
    improved, _notes = repair_video(data, index=index, forced_type=video_type)
    ensure_scene_variety(improved)
    return improved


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
        problems = _script_problems(video, history_titles, history_hooks)
        if best is None or len(problems) < len(best_problems):
            best, best_problems = video, problems
        if not problems:
            break
        feedback = problems
    if best is None:
        raise WriterError("The script writer did not return a usable script. " + "; ".join(best_problems[:2]))
    # Rewrite pass: a strict editor review by Gemini, only when the first draft is valid.
    if not best_problems:
        improved = await rewrite_script(best, video_type, index=index, sleep=sleep)
        if improved is not None:
            improved_problems = _script_problems(improved, history_titles, history_hooks)
            if not improved_problems:
                best, best_problems = improved, []
            else:
                logger.info(
                    "Gemini rewrite broke a rule (%s); keeping the first draft.",
                    "; ".join(improved_problems[:2]),
                )
    return best, best_problems


async def generate_scripts(batch_id: str, niche: str, count: int, history: list[str],
                           on_video=None, sleep=asyncio.sleep) -> list[dict]:
    """Write `count` original scripts with the batch format mix."""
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
