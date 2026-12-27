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
from .actions import WRITER_ACTION_RULES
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


JSON_ONLY_RULE = "Return ONLY one valid JSON object. No markdown, no code fences, no comments, no text before or after the JSON."


def system_prompt() -> str:
    return (
        "You write spoken scripts for faceless vertical stick-figure videos (white stick drawings on black, "
        "big ALL-CAPS title, yellow captions, calm voiceover). " + JSON_ONLY_RULE + "\n"
        + FORMULA_RULES +
        "Video rules:\n"
        "- 64-75 seconds: 15-17 beats, 175-200 words total, one spoken sentence per beat.\n"
        "- Structure: hook, set-up with stakes, one turn, payoff/lesson; the LAST beat starts 'Send this to the friend who...'.\n"
        "- TITLE: 1-2 ALL-CAPS lines, about 14 characters per line (max 18).\n"
        "- SUBTITLE: ALL-CAPS, under 35 characters.\n"
        "- CAPTION: one line, a question or curiosity hook.\n"
        "- TAGS: 4-6 hashtags with #, niche first.\n"
        "- TYPE: exactly one of " + ", ".join(TYPES) + ".\n"
        "- BEATS: 15-17 objects {\"sentence\": string, \"scene\": name, \"args\": object}. Change scene every beat; use at least 5 scene types; big() at most 3 times.\n"
        "- Headers, tags and labels: short ALL-CAPS strings (under 20 characters). Colours (col, hcol, rcol): "
        "\"YEL\", \"WHITE\", \"GREY\" or a hex code like \"#FFD640\".\n"
        "- SCENES (name and allowed args):\n  " + "\n  ".join(SCENE_CATALOG) + "\n"
        + WRITER_ACTION_RULES +
        "JSON shape: {\"slug\": \"short-topic-slug\", \"TYPE\": \"...\", \"TITLE\": [\"LINE ONE\", \"LINE TWO\"], "
        "\"SUBTITLE\": \"...\", \"CAPTION\": \"...\", \"TAGS\": [\"#money\"], "
        "\"BEATS\": [{\"sentence\": \"...\", \"scene\": \"one\", \"action\": \"money\", \"actors\": [{\"action\": \"money\", \"label\": \"\"}], "
        "\"args\": {\"header\": \"SEND THIS\", \"pose\": \"point\", \"prop\": \"phone\", \"hcol\": \"YEL\"}}]}"
    )


def editor_system_prompt() -> str:
    return (
        "You are a strict short-form editor. You get one JSON script for a faceless vertical stick-figure "
        "video and return the improved JSON object. " + JSON_ONLY_RULE + "\n"
        "Fix every weak point:\n"
        "1. Hook: first sentence grabs attention in 3 seconds (under 15 words, bold claim, number, question). Never 'Hey guys'.\n"
        "2. Open loop: an early question or promise stays open until the payoff.\n"
        "3. Concrete numbers: real, correct numbers and examples. Check every calculation.\n"
        "4. One clear turn: exactly one surprise or reveal.\n"
        "5. Payoff line lands clearly near the end, before the last beat.\n"
        "6. Spoken words: short sentences, contractions, plain words. Cut filler, clichés and generic advice.\n"
        "7. Last beat starts 'Send this to the friend who...'.\n"
        "Hard limits: keep 64-75 seconds, 15-17 beats, 175-200 words, one sentence per beat, at least 4 scene "
        "types, big() at most 3 times, same TYPE as the draft.\n"
        "Keep the exact JSON shape: slug, TYPE, TITLE (1-2 ALL-CAPS lines, max 18 characters), "
        "SUBTITLE (ALL-CAPS, under 35 characters), CAPTION, TAGS (4-6 hashtags), "
        "BEATS ({\"sentence\", \"scene\", \"action\", \"actors\", \"args\"}). Keep or improve every beat's action so the "
        "figure acts out the sentence; keep the same 1-3 actors when present. Use only these scenes:\n  " + "\n  ".join(SCENE_CATALOG) + "\n"
        + WRITER_ACTION_RULES +
        "JSON shape example: {\"slug\": \"money-trap\", \"TYPE\": \"money truth\", \"TITLE\": [\"LINE ONE\"], "
        "\"SUBTITLE\": \"...\", \"CAPTION\": \"...\", \"TAGS\": [\"#money\"], "
        "\"BEATS\": [{\"sentence\": \"...\", \"scene\": \"one\", \"action\": \"money\", \"actors\": [{\"action\": \"money\", \"label\": \"\"}], "
        "\"args\": {\"header\": \"...\"}}]}"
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
    # Strip code fences (with or without a language tag), then take the first JSON object.
    text = re.sub(r"^```[a-zA-Z]*\s*", "", text)
    text = re.sub(r"\s*```\s*$", "", text)
    start = text.find("{")
    if start < 0:
        return None
    try:
        data, _ = json.JSONDecoder().raw_decode(text[start:])
    except ValueError:
        # Sometimes a closing fence or trailing text sits inside; try again without fences.
        cleaned = text.replace("```json", "").replace("```", "")
        start = cleaned.find("{")
        if start < 0:
            return None
        try:
            data, _ = json.JSONDecoder().raw_decode(cleaned[start:])
        except ValueError:
            return None
    return data if isinstance(data, dict) else None


def script_schema_error(data: object) -> str:
    """Return why `data` is not a usable script object, or '' when it looks valid."""
    if not isinstance(data, dict):
        return "not a JSON object"
    beats = data.get("BEATS") if "BEATS" in data else data.get("beats")
    if not isinstance(beats, list) or not beats:
        return "BEATS is missing or empty"
    for item in beats:
        if isinstance(item, dict):
            sentence = item.get("sentence") if "sentence" in item else item.get("text")
        elif isinstance(item, (list, tuple)) and len(item) >= 2:
            sentence = item[0]
        else:
            return "a beat is not an object"
        if not isinstance(sentence, str) or not sentence.strip():
            return "a beat has no sentence"
    title = data.get("TITLE") if "TITLE" in data else data.get("title")
    if not (isinstance(title, (list, tuple, str)) and title):
        return "TITLE is missing"
    return ""


def parse_script(content: str) -> tuple[dict | None, str]:
    """Parse and validate one writer reply. Returns (script, problem)."""
    data = parse_json_object(content)
    if data is None:
        return None, "the reply was not valid JSON"
    problem = script_schema_error(data)
    if problem:
        return None, problem
    return data, ""


def repair_messages(messages: list[dict], bad_content: str, problem: str) -> list[dict]:
    """Add one short repair request so the same writer can fix its JSON."""
    bad = str(bad_content or "")[:4000]
    return list(messages) + [{
        "role": "user",
        "content": (
            "Your last reply was not a valid script JSON object (" + problem + "). "
            "Return ONLY the corrected, complete JSON object now. No markdown, no code fences, no extra text. "
            "Your last reply began: " + bad
        ),
    }]


async def _gemini_post(messages: list[dict], sleep) -> str:
    """Plain REST call to the Gemini generateContent endpoint. Raises WriterError on failure."""
    key = _gemini_key()
    if not key:
        raise WriterError("The Gemini script writer key is missing (GEMINI_API_KEY).")
    system_text = "\n\n".join(str(m.get("content") or "") for m in messages if m.get("role") == "system").strip()
    user_text = "\n\n".join(str(m.get("content") or "") for m in messages if m.get("role") != "system").strip()
    model = _gemini_model()
    generation_config: dict = {
        "temperature": 0.85,
        "maxOutputTokens": 16384,
        "responseMimeType": "application/json",
    }
    # Gemini 3/4 models (Helium included) spend output tokens on thinking by default.
    # LOW keeps the JSON answer short and stops empty replies from token limits.
    if model.startswith(("gemini-helium", "gemini-4", "gemini-3")):
        generation_config["thinkingConfig"] = {"thinkingLevel": "LOW"}
    payload: dict = {
        "contents": [{"role": "user", "parts": [{"text": user_text}]}],
        "generationConfig": generation_config,
    }
    if system_text:
        payload["systemInstruction"] = {"parts": [{"text": system_text}]}
    url = _gemini_base().rstrip("/") + "/models/" + model + ":generateContent"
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
                finish = ""
                try:
                    reason = str((data.get("promptFeedback") or {}).get("blockReason") or "")[:80]
                    finish = str((data.get("candidates") or [{}])[0].get("finishReason") or "")[:40]
                except Exception:
                    reason = ""
                detail = ", ".join(x for x in (f"blockReason: {reason}" if reason else "", f"finishReason: {finish}" if finish else "") if x)
                logger.warning("Gemini script writer returned no candidates (%s)", detail or "no detail")
                raise WriterError("The Gemini script writer returned no script" + (f" ({detail})." if detail else "."))
            candidate = candidates[0] if isinstance(candidates[0], dict) else {}
            parts = (candidate.get("content") or {}).get("parts") or []
            text = "".join(
                str(part.get("text") or "") for part in parts if isinstance(part, dict) and not part.get("thought")
            )
            if not text.strip():
                finish = str(candidate.get("finishReason") or "").strip()
                logger.warning("Gemini script writer returned an empty script (model=%s finishReason=%s)", model, finish or "unknown")
                raise WriterError(
                    "The Gemini script writer returned an empty script" + (f" (finishReason: {finish})." if finish else ".")
                )
            return text
    raise WriterError("The Gemini script writer failed (" + last_error + ").")


async def _post(base_url: str, api_key: str, model: str, messages: list[dict], sleep) -> str:
    """OpenAI-compatible chat call (Cerebras, Groq). Asks for JSON, with one retry
    without JSON mode when the provider rejects JSON validation (Groq failed_generation)."""
    retry_delays = [20, 40]
    last_error = ""
    json_mode = True
    async with httpx.AsyncClient(timeout=httpx.Timeout(90.0, connect=15.0), transport=_TRANSPORT) as client:
        for attempt in range(len(retry_delays) + 1):
            payload = {
                "model": model,
                "messages": messages,
                "temperature": 0.8,
                "max_tokens": 7000,
            }
            if json_mode:
                payload["response_format"] = {"type": "json_object"}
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
                # Groq (and some models) reject JSON mode with "Failed to validate JSON" /
                # failed_generation. Ask once more without JSON mode and let the parser check it.
                if response.status_code == 400 and json_mode and (
                    "failed to validate json" in detail.lower() or "failed_generation" in str(response.text).lower()
                ):
                    json_mode = False
                    continue
                raise WriterError(f"The script writer refused the request (HTTP {response.status_code}): {detail}")
            try:
                data = response.json()
                content = data["choices"][0]["message"]["content"]
            except Exception:
                raise WriterError("The script writer returned an unreadable response.")
            if content is None:
                raise WriterError("The script writer returned an empty response.")
            return str(content)
    raise WriterError("The script writer failed (" + last_error + ").")


def _provider_calls(sleep):
    """Writer calls in order: Gemini, then Cerebras, then Groq. Each key is used once."""
    calls = []
    if _gemini_key():
        calls.append(("Gemini", lambda msgs: _gemini_post(msgs, sleep)))
    if _cerebras_key():
        calls.append(("Cerebras", lambda msgs: _post(CEREBRAS_BASE, _cerebras_key(), _cerebras_model(), msgs, sleep)))
    if _groq_key():
        calls.append(("Groq", lambda msgs: _post(_groq_base(), _groq_key(), _groq_model(), msgs, sleep)))
    return calls


def _error_text(name: str, exc: Exception) -> str:
    if isinstance(exc, WriterError):
        text = str(exc)
    elif name == "Gemini":
        text = f"The Gemini script writer failed ({type(exc).__name__})."
    else:
        text = f"{name} fallback also failed: {type(exc).__name__}."
    if name != "Gemini":
        return text if text.startswith(f"{name} fallback") else f"{name} fallback also failed: {text}"
    return text


async def complete(messages: list[dict], sleep=asyncio.sleep) -> str:
    """Call Gemini first. If the key is missing or Gemini fails, fall back to Cerebras, then Groq."""
    calls = _provider_calls(sleep)
    if not calls:
        raise WriterConfigError(MISSING_KEY_ERROR)
    errors: list[str] = []
    for name, call in calls:
        try:
            return await call(messages)
        except Exception as exc:
            if name == "Gemini" and len(calls) > 1:
                logger.warning("Gemini script writer failed (%s). Using the fallback writer.", exc)
            errors.append(_error_text(name, exc))
    if not errors:
        raise WriterConfigError(MISSING_KEY_ERROR)
    raise WriterError(" ".join(errors))


async def complete_json(messages: list[dict], sleep=asyncio.sleep) -> tuple[dict, str]:
    """Ask each writer once for a script JSON object, in order (Gemini, Cerebras, Groq).

    A reply that is not valid JSON or fails the script schema gets one repair retry
    on the same writer before the chain moves to the next writer. Returns (script, writer).
    """
    calls = _provider_calls(sleep)
    if not calls:
        raise WriterConfigError(MISSING_KEY_ERROR)
    errors: list[str] = []
    for name, call in calls:
        try:
            content = await call(messages)
        except Exception as exc:
            if name == "Gemini" and len(calls) > 1:
                logger.warning("Gemini script writer failed (%s). Using the fallback writer.", exc)
            errors.append(_error_text(name, exc))
            continue
        data, problem = parse_script(content)
        if data is not None:
            return data, name
        # One repair retry on the same writer before falling back.
        try:
            fixed = await call(repair_messages(messages, content, problem))
            data, problem2 = parse_script(fixed)
        except Exception as exc:
            data, problem2 = None, str(exc)
        if data is not None:
            return data, name
        logger.warning("%s script writer returned JSON that could not be read (%s).", name, problem2 or problem)
        if name == "Gemini":
            errors.append(f"The Gemini script writer returned JSON that could not be read ({problem2 or problem}).")
        else:
            errors.append(f"{name} fallback also failed: the reply was not valid script JSON ({problem2 or problem}).")
    if not errors:
        raise WriterConfigError(MISSING_KEY_ERROR)
    raise WriterError(" ".join(errors))


def _script_problems(video: dict, history_titles: set[str], history_hooks: set[str]) -> list[str]:
    problems = check_video(video, history_titles, set(), set()) + check_video(video, set(), set(), history_hooks)
    return list(dict.fromkeys(problems))


async def _gemini_json(messages: list[dict], sleep) -> dict | None:
    """Gemini call that must return script JSON, with one repair retry. None on failure."""
    try:
        content = await _gemini_post(messages, sleep)
    except Exception as exc:
        logger.warning("Gemini rewrite pass failed (%s); keeping the first draft.", exc)
        return None
    data, problem = parse_script(content)
    if data is not None:
        return data
    try:
        fixed = await _gemini_post(repair_messages(messages, content, problem), sleep)
    except Exception as exc:
        logger.warning("Gemini rewrite repair failed (%s); keeping the first draft.", exc)
        return None
    data, _problem = parse_script(fixed)
    return data


async def rewrite_script(video: dict, video_type: str, index: int = 1, sleep=asyncio.sleep) -> dict | None:
    """Second Gemini call: strict short-form editor pass. Returns the improved script, or None."""
    if not _gemini_key():
        return None
    messages = [
        {"role": "system", "content": editor_system_prompt()},
        {"role": "user", "content": editor_user_prompt(video, video_type)},
    ]
    data = await _gemini_json(messages, sleep)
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
        # Tries each writer once; malformed JSON gets one repair retry before fallback.
        data, _writer = await complete_json(messages, sleep=sleep)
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
