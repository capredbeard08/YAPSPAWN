"""One-tap Engine 2 scripts.

Pick an evergreen topic, ground it in the Wikipedia article, have a writer model
(Groq first, then Gemini, then Cerebras when configured) write the narration, place
every scene on the map from Wikipedia's coordinates (the model never supplies
coordinates), and fact-check the draft before it reaches the renderer.

The model can only see the article text we give it. Every sentence has to quote the
supporting line of that text, and the quote must appear in the article word for word.
"""
from __future__ import annotations

import asyncio
import json
import logging
import random
import re
import unicodedata
from functools import lru_cache
from pathlib import Path
from urllib.parse import quote

import httpx
from fastapi import APIRouter, Body, Depends, HTTPException
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.db import get_session
from app.engine2 import validate_spec
from app.engine2_topics import TOPICS
from app.engine2_validation import entity_accuracy_problems, single_arc_problems
from app.models import Engine2Topic
from app.security import require_app_token

router = APIRouter(prefix="/v1/engine2", dependencies=[Depends(require_app_token)])
logger = logging.getLogger(__name__)

WIKI_API = "https://en.wikipedia.org/w/api.php"
GROQ_URL = "https://api.groq.com/openai/v1/chat/completions"
GEMINI_BASE = "https://generativelanguage.googleapis.com/v1beta"
GEMINI_MODEL_DEFAULT = "gemini-helium"
CEREBRAS_BASE = "https://api.cerebras.ai/v1"
CEREBRAS_MODEL_DEFAULT = "gpt-oss-120b"
USER_AGENT = "SyncralEngine2/1.0 (https://github.com/capredbeard08/YAPSPAWN; personal project)"
SCALES = {"close": 14.0, "region": 32.0, "wide": 70.0, "global": 120.0}
MAX_SOURCE_CHARS = 9000
MIN_SOURCE_CHARS = 600
MAX_HEADLINE_WORDS = 8
MAX_WRITE_ATTEMPTS = 4  # first draft plus at least 3 repair rounds
CANDIDATE_TOPICS = 6  # try at least this many topics when none was typed

_WIKI_TRANSPORT: httpx.AsyncBaseTransport | None = None  # tests inject mocks
_GROQ_TRANSPORT: httpx.AsyncBaseTransport | None = None
_GEMINI_TRANSPORT: httpx.AsyncBaseTransport | None = None
_CEREBRAS_TRANSPORT: httpx.AsyncBaseTransport | None = None
_sleep = asyncio.sleep


# --- Small helpers ---------------------------------------------------------

_THOUSAND_SEP = re.compile(r"(?<=\d)[,\u00a0\u202f\u2009](?=\d)")
_UNIT_WORDS = {
    "zero": 0, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6,
    "seven": 7, "eight": 8, "nine": 9, "ten": 10, "eleven": 11, "twelve": 12,
    "thirteen": 13, "fourteen": 14, "fifteen": 15, "sixteen": 16, "seventeen": 17,
    "eighteen": 18, "nineteen": 19,
}
_TENS_WORDS = {
    "twenty": 20, "thirty": 30, "forty": 40, "fifty": 50, "sixty": 60,
    "seventy": 70, "eighty": 80, "ninety": 90,
}
_SCALE_WORDS = {"hundred": 100, "thousand": 1000, "million": 1_000_000, "billion": 1_000_000_000}
_NUMBER_WORDS = frozenset(_UNIT_WORDS) | frozenset(_TENS_WORDS) | frozenset(_SCALE_WORDS)


def _parse_number_words(words: list[str]) -> int:
    total = 0
    current = 0
    for word in words:
        if word == "and":
            continue
        if word in _UNIT_WORDS:
            current += _UNIT_WORDS[word]
        elif word in _TENS_WORDS:
            current += _TENS_WORDS[word]
        elif word == "hundred":
            current = (current or 1) * 100
        elif word in _SCALE_WORDS:
            total += (current or 1) * _SCALE_WORDS[word]
            current = 0
    return total + current


def _words_to_digits(text: str) -> str:
    """Turn runs of number words ("twenty-five thousand") into digits ("25000")."""
    tokens = text.split()
    out: list[str] = []
    index = 0
    while index < len(tokens):
        token = tokens[index]
        if token not in _NUMBER_WORDS:
            out.append(token)
            index += 1
            continue
        end = index + 1
        while end < len(tokens):
            following = tokens[end]
            if following in _NUMBER_WORDS:
                end += 1
            elif following == "and" and end + 1 < len(tokens) and tokens[end + 1] in _NUMBER_WORDS:
                end += 1
            else:
                break
        out.append(str(_parse_number_words(tokens[index:end])))
        index = end
    return " ".join(out)


def _norm(text: str) -> str:
    """Case, accent, punctuation and number-insensitive form used to compare quotes."""
    text = unicodedata.normalize("NFKD", text)
    text = "".join(ch for ch in text if not unicodedata.combining(ch))
    text = _THOUSAND_SEP.sub("", text)  # "25,000" and "2,000" become "25000" and "2000"
    clean = " ".join(re.sub(r"[^\w\s]", " ", text.casefold()).split())
    # "twenty-five thousand" -> "25000", so it matches "25,000" or "25000" in the source.
    # NFKD also turns "km²" into "km2", so the unit matches either spelling.
    return _words_to_digits(clean)


@lru_cache(maxsize=1)
def _countries() -> frozenset[str]:
    path = Path(__file__).parent / "data" / "engine2_countries.json"
    return frozenset(json.loads(path.read_text(encoding="utf-8")))


def _clean_title(title: str) -> str:
    title = re.sub(r"\s*\(.*?\)", "", title).strip()
    return title[:28]


def _safe_wiki_title(value: object) -> str | None:
    if not isinstance(value, str):
        return None
    value = value.replace("|", " ").strip()
    return value[:120] if value else None


def _wiki_client() -> httpx.AsyncClient:
    return httpx.AsyncClient(
        headers={"User-Agent": USER_AGENT, "Accept": "application/json"},
        timeout=httpx.Timeout(20.0),
        transport=_WIKI_TRANSPORT,
    )


# --- Wikipedia ---------------------------------------------------------------

async def _wiki_get(client: httpx.AsyncClient, params: dict):
    try:
        response = await client.get(WIKI_API, params={"format": "json", "formatversion": "2", **params})
    except httpx.HTTPError:
        raise HTTPException(502, "Wikipedia could not be reached just now. Try again in a minute.")
    if not response.is_success:
        raise HTTPException(502, f"Wikipedia returned HTTP {response.status_code}.")
    return response.json()


async def find_article(client: httpx.AsyncClient, text: str) -> str:
    """Resolve something the user typed to an English Wikipedia article title."""
    data = await _wiki_get(client, {"action": "opensearch", "search": text, "limit": "1", "namespace": "0"})
    try:
        return data[1][0]
    except (IndexError, TypeError, KeyError):
        raise HTTPException(422, f'I could not find a Wikipedia article for "{text}". Try a place, river, mountain or country.')


async def fetch_source(client: httpx.AsyncClient, title: str) -> dict | None:
    """Return the article's title, plain text and main coordinates, or None if unusable."""
    data = await _wiki_get(client, {
        "action": "query", "titles": title, "redirects": "1", "prop": "extracts|coordinates",
        "explaintext": "1", "exlimit": "1", "exsectionformat": "plain", "coprimary": "primary", "colimit": "1",
    })
    pages = (data.get("query") or {}).get("pages") or []
    page = next((p for p in pages if not p.get("missing") and not p.get("invalid")), None)
    if page is None:
        return None
    text = (page.get("extract") or "").strip()
    if len(text) < MIN_SOURCE_CHARS:
        return None
    if len(text) > MAX_SOURCE_CHARS:
        cut = text.rfind("\n", 0, MAX_SOURCE_CHARS)
        text = text[: cut if cut > MAX_SOURCE_CHARS // 2 else MAX_SOURCE_CHARS]
    coords = (page.get("coordinates") or [{}])[0]
    point = (coords["lon"], coords["lat"]) if "lon" in coords and "lat" in coords else None
    return {"title": page["title"], "text": text, "point": point}


async def resolve_places(client: httpx.AsyncClient, titles: set[str]) -> dict[str, tuple[float, float, str]]:
    """Map each requested article title to (lon, lat, final title) using Wikipedia's coordinates."""
    wanted = sorted({t for t in titles if t})
    found: dict[str, tuple[float, float, str]] = {}
    for start in range(0, len(wanted), 40):
        batch = wanted[start:start + 40]
        data = await _wiki_get(client, {
            "action": "query", "titles": "|".join(batch), "redirects": "1",
            "prop": "coordinates", "coprimary": "primary", "colimit": "max",
        })
        query = data.get("query") or {}
        alias: dict[str, str] = {}
        for entry in (query.get("normalized") or []) + (query.get("redirects") or []):
            alias[entry["from"]] = entry["to"]
        by_title = {}
        for page in query.get("pages") or []:
            coords = (page.get("coordinates") or [{}])[0]
            if page.get("missing") or "lon" not in coords or "lat" not in coords:
                continue
            by_title[page["title"]] = (float(coords["lon"]), float(coords["lat"]), page["title"])
        for original in batch:
            final = original
            for _ in range(3):  # normalized, then redirected
                final = alias.get(final, final)
            if final in by_title:
                found[original] = by_title[final]
    return found


# --- Topic choice --------------------------------------------------------------

async def _used_keys(session: AsyncSession) -> set[str]:
    return set((await session.scalars(select(Engine2Topic.key))).all())


async def _mark_used(session: AsyncSession, key: str, title: str) -> None:
    if await session.get(Engine2Topic, key) is None:
        session.add(Engine2Topic(key=key, title=title[:255]))
    await session.commit()


async def _reset_used(session: AsyncSession) -> None:
    await session.execute(delete(Engine2Topic))
    await session.commit()


async def next_topics(session: AsyncSession, count: int = 3) -> list[str]:
    """Unused evergreen topics in random order; starts the list again once all are used."""
    used = await _used_keys(session)
    await session.rollback()  # free the pooled connection before slow network calls
    fresh = [t for t in TOPICS if t.casefold() not in used]
    if not fresh:
        await _reset_used(session)
        fresh = list(TOPICS)
    random.shuffle(fresh)
    return fresh[:count]


# --- Writer providers ----------------------------------------------------------

SYSTEM_PROMPT = (
    "You write narration for short vertical map documentaries in a 'did you know' style, about 40 seconds long. "
    "The top on-screen headline is always a short curiosity hook, never a topic label or a Wikipedia section heading. "
    "You may use ONLY facts that are stated in the SOURCE text you are given. Never add facts from memory. "
    "Reply with one JSON object and nothing else."
)

USER_PROMPT = """TOPIC: {topic}

SOURCE (English Wikipedia article "{title}"):
\"\"\"
{source}
\"\"\"

Write the film.
Rules:
- 6 to 8 sentences, 85 to 115 words in total. Plain spoken English. No markdown, no emojis, no digits: write every number as words, for example "two hundred and forty".
- Sentence 1 must begin with a short, complete hook clause of at most 4 words that works alone as the first on-screen caption (for example: "This border shouldn't exist, yet..." or "Nobody agrees where it runs, but..."). That opening must be a bold contradiction, a mystery, or a short direct statement from the SOURCE. Never open with a date, a year, a slow setup, or a textbook introduction (bad: "In nineteen sixty-seven...", "Located in...", "The history of...", "Did you know"). Start with the surprise at once.
- The last sentence must loop cleanly back to the opening line: echo its key words, answer its mystery or flip its contradiction so the video loops without a seam.
- Every sentence must be true according to the SOURCE. For each sentence give "source_quote": an excerpt of 5 to 25 words copied EXACTLY from the SOURCE that supports it. Only the first and last sentence may use null, and only if they make no factual claim.
- Each sentence becomes one map scene. "center" is the English Wikipedia article title of a real place named in the SOURCE that the scene is about (a town, river, lake, region, country). "scale" is one of: close, region, wide, global. "country" is the common English name of one country if the scene is mostly inside it, else null. "labels" is up to two Wikipedia article titles of places to label on the map. "arrow_from" and "arrow_to" are Wikipedia article titles of two places for a flow or journey, else null.
- "title" is the top on-screen headline: a punchy curiosity hook of at most 8 words that opens a mystery, question or contradiction, like "Why this tiny border shouldn't exist". Never use a 2 to 3 word generic topic label or a Wikipedia section heading (bad: "Colonial Era", "Lock Expansion", "Population Count", "Modern Measurement", "World Heritage"). Do not end it with a period.
- "youtube": "title" (at most 80 characters), "description" (two sentences, at most 300 characters), "hashtags" (3 to 5 words, no spaces, no # sign), "tags" (up to 8 short search terms).

JSON shape:
{{"sentences": [{{"text": "...", "source_quote": "...", "title": "...", "center": "...", "scale": "region", "country": null, "labels": [], "arrow_from": null, "arrow_to": null}}],
  "youtube": {{"title": "...", "description": "...", "hashtags": ["..."], "tags": ["..."]}}}}"""


def build_messages(topic: str, source: dict) -> list[dict]:
    return [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": USER_PROMPT.format(topic=topic, title=source["title"], source=source["text"])},
    ]


def _parse_json(content: str) -> dict:
    content = content.strip()
    if content.startswith("```"):
        content = re.sub(r"^```(?:json)?\s*|\s*```$", "", content)
    data = json.loads(content)
    if not isinstance(data, dict):
        raise ValueError("not an object")
    return data


class _ProviderError(Exception):
    """One provider could not return a usable JSON object."""


def _gemini_key() -> str:
    return getattr(settings, "gemini_api_key", "") or ""


def _gemini_model() -> str:
    return getattr(settings, "gemini_model", "") or GEMINI_MODEL_DEFAULT


def _gemini_base() -> str:
    return getattr(settings, "gemini_base_url", "") or GEMINI_BASE


def _cerebras_key() -> str:
    return getattr(settings, "cerebras_api_key", "") or ""


def _cerebras_model() -> str:
    return getattr(settings, "cerebras_model", "") or CEREBRAS_MODEL_DEFAULT


async def _try_groq(messages: list[dict]) -> dict:
    """Call the Groq models in order. Raises _ProviderError with a short reason."""
    if not settings.groq_api_key:
        raise _ProviderError("GROQ_API_KEY is missing")
    models = [m for m in (settings.groq_model, settings.groq_fallback_model) if m]
    if not models:
        raise _ProviderError("no model configured")
    errors: list[str] = []
    async with httpx.AsyncClient(
        headers={"Authorization": f"Bearer {settings.groq_api_key}"},
        timeout=httpx.Timeout(20.0, read=90.0),
        transport=_GROQ_TRANSPORT,
    ) as client:
        for model in models:
            for attempt in range(2):
                body = {
                    "model": model, "messages": messages, "temperature": 0.4,
                    "max_completion_tokens": 6000, "response_format": {"type": "json_object"},
                }
                if attempt == 0 and "gpt-oss" in model:
                    body["reasoning_effort"] = "low"
                try:
                    response = await client.post(GROQ_URL, json=body)
                except httpx.HTTPError as exc:
                    errors.append(f"{model}: {type(exc).__name__}")
                    break
                if response.status_code == 401:
                    raise _ProviderError("API key rejected")
                if response.status_code == 400 and attempt == 0 and "reasoning" in response.text.lower():
                    continue  # that model does not take reasoning_effort; retry without it
                if response.status_code in (429, 500, 502, 503):
                    errors.append(f"{model}: HTTP {response.status_code}")
                    await _sleep(1)
                    break  # try the fallback model
                if not response.is_success:
                    errors.append(f"{model}: HTTP {response.status_code}")
                    break
                try:
                    return _parse_json(response.json()["choices"][0]["message"]["content"])
                except (KeyError, IndexError, ValueError, TypeError):
                    errors.append(f"{model}: unreadable answer")
                    continue
    raise _ProviderError(", ".join(errors) or "no usable answer")


async def _gemini_text(messages: list[dict]) -> str:
    """Plain REST call to Gemini generateContent using the same messages."""
    key = _gemini_key()
    if not key:
        raise _ProviderError("GEMINI_API_KEY is missing")
    model = _gemini_model()
    system_text = "\n\n".join(
        str(m.get("content") or "") for m in messages if m.get("role") == "system"
    ).strip()
    contents = []
    for message in messages:
        role = message.get("role")
        if role == "system":
            continue
        contents.append({
            "role": "model" if role == "assistant" else "user",
            "parts": [{"text": str(message.get("content") or "")}],
        })
    generation_config: dict = {
        "temperature": 0.4,
        "maxOutputTokens": 8192,
        "responseMimeType": "application/json",
    }
    # Gemini 3/4 models (Helium included) spend output tokens on thinking by default.
    if model.startswith(("gemini-helium", "gemini-4", "gemini-3")):
        generation_config["thinkingConfig"] = {"thinkingLevel": "LOW"}
    payload: dict = {"contents": contents, "generationConfig": generation_config}
    if system_text:
        payload["systemInstruction"] = {"parts": [{"text": system_text}]}
    url = _gemini_base().rstrip("/") + "/models/" + model + ":generateContent"
    async with httpx.AsyncClient(
        timeout=httpx.Timeout(90.0, connect=15.0), transport=_GEMINI_TRANSPORT
    ) as client:
        try:
            response = await client.post(
                url,
                headers={"x-goog-api-key": key, "Content-Type": "application/json"},
                json=payload,
            )
        except httpx.HTTPError as exc:
            raise _ProviderError(f"{model}: {type(exc).__name__}")
    if not response.is_success:
        raise _ProviderError(f"{model}: HTTP {response.status_code}")
    try:
        data = response.json()
    except ValueError:
        raise _ProviderError(f"{model}: unreadable answer")
    candidates = data.get("candidates") or []
    if not candidates:
        raise _ProviderError(f"{model}: no answer")
    candidate = candidates[0] if isinstance(candidates[0], dict) else {}
    parts = (candidate.get("content") or {}).get("parts") or []
    text = "".join(
        str(part.get("text") or "") for part in parts
        if isinstance(part, dict) and not part.get("thought")
    )
    if not text.strip():
        raise _ProviderError(f"{model}: empty answer")
    return text


async def _try_cerebras(messages: list[dict]) -> dict:
    """OpenAI-compatible Cerebras call, same messages and JSON object answer."""
    model = _cerebras_model()
    body = {
        "model": model, "messages": messages, "temperature": 0.4,
        "max_tokens": 6000, "response_format": {"type": "json_object"},
    }
    async with httpx.AsyncClient(
        headers={"Authorization": f"Bearer {_cerebras_key()}"},
        timeout=httpx.Timeout(20.0, read=90.0),
        transport=_CEREBRAS_TRANSPORT,
    ) as client:
        try:
            response = await client.post(CEREBRAS_BASE.rstrip("/") + "/chat/completions", json=body)
        except httpx.HTTPError as exc:
            raise _ProviderError(f"{model}: {type(exc).__name__}")
    if not response.is_success:
        raise _ProviderError(f"{model}: HTTP {response.status_code}")
    try:
        return _parse_json(response.json()["choices"][0]["message"]["content"])
    except (KeyError, IndexError, ValueError, TypeError):
        raise _ProviderError(f"{model}: unreadable answer")


async def call_writer(messages: list[dict]) -> dict:
    """Try Groq first, then Gemini, then Cerebras when configured.

    Every provider gets the same messages and must return one JSON object. The
    result then goes through the same checks in _write_film (headline, opening,
    loop, source quotes and validate_spec). If every provider fails, the error
    names each provider tried and why it failed.
    """
    has_groq = bool(settings.groq_api_key)
    has_gemini = bool(_gemini_key())
    has_cerebras = bool(_cerebras_key())
    if not (has_groq or has_gemini or has_cerebras):
        raise HTTPException(
            424,
            "Script writing is not set up on the server yet: set GROQ_API_KEY, GEMINI_API_KEY or CEREBRAS_API_KEY.",
        )
    failures: list[str] = []
    groq_rejected = False
    if has_groq:
        try:
            return await _try_groq(messages)
        except _ProviderError as exc:
            reason = str(exc)
            groq_rejected = reason == "API key rejected"
            failures.append(f"Groq ({reason})")
        except Exception as exc:
            failures.append(f"Groq ({type(exc).__name__})")
    if has_gemini:
        model = _gemini_model()
        try:
            return _parse_json(await _gemini_text(messages))
        except _ProviderError as exc:
            failures.append(f"Gemini ({exc})")
        except (ValueError, TypeError):
            failures.append(f"Gemini ({model}: unreadable answer)")
        except Exception as exc:
            failures.append(f"Gemini ({model}: {type(exc).__name__})")
    if has_cerebras:
        try:
            return await _try_cerebras(messages)
        except _ProviderError as exc:
            failures.append(f"Cerebras ({exc})")
        except Exception as exc:
            failures.append(f"Cerebras ({type(exc).__name__})")
    # Only a bad Groq key and no other provider configured: tell the operator what to fix.
    if groq_rejected and not has_gemini and not has_cerebras:
        raise HTTPException(424, "Groq rejected the API key. Check GROQ_API_KEY on the server.")
    detail = "; ".join(failures) or "no provider configured"
    logger.warning("Engine 2 script writer failed: %s", detail)
    raise HTTPException(
        502,
        f"The script writer is unavailable right now. Tried {detail}. Try again in a minute.",
    )


# Old name kept so other Engine 2 helpers that import call_groq get the fallback too.
call_groq = call_writer


# --- Checking and building ----------------------------------------------------

_STOPWORDS = frozenset({
    "about", "after", "again", "against", "also", "among", "because", "been", "before", "being",
    "between", "both", "could", "does", "doing", "down", "during", "each", "from", "further",
    "have", "having", "here", "into", "itself", "just", "more", "most", "only", "other", "over",
    "same", "should", "some", "such", "than", "that", "their", "them", "then", "there", "these",
    "they", "this", "those", "through", "under", "until", "very", "were", "what", "when", "where",
    "which", "while", "with", "would", "your",
})
_GENERIC_HEADLINES = frozenset({
    "colonial era", "lock expansion", "population count", "modern measurement", "world heritage",
    "history of", "geography of", "overview", "background", "early life", "climate", "economy",
    "culture", "government", "tourism", "geology", "etymology", "location", "demographics",
})
_GENERIC_HEADLINE_START = re.compile(
    r"^(?:history|geography|economy|culture|climate|government|tourism|geology|etymology|overview|"
    r"background|location|demographics|colonial era|lock expansion|population count|modern measurement|"
    r"world heritage)\b",
    re.IGNORECASE,
)
_HOOK_WORDS = re.compile(
    r"\b(?:why|how|what|who|where|when|which|secret|secrets|hidden|impossible|shouldn'?t|should not|"
    r"doesn'?t|does not|never|only|actually|really|strange|weird|wrong|tiny|smallest|largest|longest|"
    r"shortest|oldest|youngest|forgotten|vanished|last|first|no one|nobody|nothing|despite|but|yet|"
    r"instead|away|trap|trapped|paradox|divided|stolen|missing|lost|myth|truth|real|lie|split|twist|warped|border|edge)\b",
    re.IGNORECASE,
)
_DATE_OPENER = re.compile(
    r"^(?:in|during|on|by|since|from|at)\s+(?:the\s+)?(?:year\s+|early\s+|late\s+|mid[- ]?)?"
    r"(?:one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|thirteen|fourteen|fifteen|"
    r"sixteen|seventeen|eighteen|nineteen|twenty|thirty|forty|fifty|sixty|seventy|eighty|ninety|"
    r"hundred|thousand|century|centuries)\b",
    re.IGNORECASE,
)
_SLOW_OPENER = re.compile(
    r"^(?:located|situated|the history of|the story of|this (?:is|article|video|film|short)|"
    r"did you know|welcome|today|let's|let us|introduction)\b",
    re.IGNORECASE,
)
_DIRECT_HOOK = re.compile(
    r"\b(?:yet|but|however|only|never|not|no|without|instead|secret|hidden|impossible|tiny|strange|"
    r"weird|wrong|away|forgotten|vanished|divided|trap|trapped|paradox|mystery|why|how|what|"
    r"actually|really|still|despite|warped|twist|lie|lost|border|edge)\b",
    re.IGNORECASE,
)


def _headline_words(title: str) -> list[str]:
    return re.findall(r"[A-Za-z0-9'\u2019-]+", title)


def headline_problems(title: object) -> list[str]:
    """Reasons a scene headline reads like a label instead of a curiosity hook."""
    if not isinstance(title, str) or not title.strip():
        return ["needs an on-screen headline: a curiosity hook of at most 8 words."]
    clean = " ".join(title.split()).strip()
    words = _headline_words(clean)
    problems: list[str] = []
    if len(words) > MAX_HEADLINE_WORDS:
        problems.append(f'headline "{clean}" has {len(words)} words; the maximum is {MAX_HEADLINE_WORDS}.')
    if len(words) <= 3:
        problems.append(f'headline "{clean}" is a short topic label; use a curiosity hook of 4 to {MAX_HEADLINE_WORDS} words.')
    folded = clean.casefold().strip(" .!?")
    if folded in _GENERIC_HEADLINES or _GENERIC_HEADLINE_START.match(folded):
        problems.append(f'headline "{clean}" reads like a Wikipedia section title; replace it with a mystery or contradiction.')
    if "?" not in clean and "!" not in clean and not _HOOK_WORDS.search(clean):
        problems.append(f'headline "{clean}" is a flat label; open a mystery, question or contradiction.')
    return problems


def first_sentence_problem(text: str) -> str | None:
    """Sentence 1 must hook at once: no date, slow setup or textbook intro."""
    clean = " ".join(text.split())
    if _DATE_OPENER.match(clean) or _SLOW_OPENER.match(clean):
        return "opens with a date or a slow setup; start with a bold contradiction, mystery or direct statement."
    words = clean.split()
    if len(words) > 22:
        return f"has {len(words)} words; open with a short, punchy sentence of 22 words or fewer."
    if not (_DIRECT_HOOK.search(clean) or "?" in clean or "!" in clean or len(words) <= 14):
        return "is a slow setup; make it a bold contradiction, a mystery or a short direct statement."
    return None


def _key_words(text: str) -> set[str]:
    return {
        word for word in re.findall(r"[a-z']+", text.casefold())
        if len(word) >= 4 and word not in _STOPWORDS
    }


def loop_problem(first: str, last: str) -> str | None:
    """The closing line must echo the opening so the Short loops cleanly."""
    if not (_key_words(first) & _key_words(last)):
        return "must loop back to the first sentence: reuse a key word or image from the opening line so the ending answers or flips the opening."
    return None


def check_draft(draft: dict, source_text: str, source_title: str = "", topic_title: str = "") -> list[str]:
    """Return a list of problems; an empty list means the draft passed the checks."""
    problems: list[str] = []
    sentences = draft.get("sentences")
    if not isinstance(sentences, list) or not 5 <= len(sentences) <= 9:
        return ["Provide between 6 and 8 sentences in the sentences list."]
    source = _norm(source_text)
    unquoted = 0
    words = 0
    for index, item in enumerate(sentences, start=1):
        if not isinstance(item, dict) or not isinstance(item.get("text"), str) or not item["text"].strip():
            problems.append(f"Sentence {index} needs a text.")
            continue
        text = item["text"].strip()
        count = len(text.split())
        words += count
        if re.search(r"\d", text):
            problems.append(f"Sentence {index} contains digits; write numbers as words.")
        if not 5 <= count <= 40:
            problems.append(f"Sentence {index} should be 5 to 40 words long.")
        for reason in headline_problems(item.get("title")):
            problems.append(f"Sentence {index} {reason}")
        quoted = item.get("source_quote")
        if quoted is None or (isinstance(quoted, str) and not quoted.strip()):
            unquoted += 1
            if index not in (1, len(sentences)):
                problems.append(f"Sentence {index} needs a source_quote copied exactly from the SOURCE.")
        elif not isinstance(quoted, str) or len(quoted.split()) < 4 or _norm(quoted) not in source:
            problems.append(f'Sentence {index}: the source_quote was not found word for word in the SOURCE: "{str(quoted)[:80]}".')
    if not 70 <= words <= 135:
        problems.append(f"The narration has {words} words; it must be 85 to 115.")
    if unquoted > 2:
        problems.append("Only the first and last sentence may have a null source_quote.")
    first_text = sentences[0].get("text") if isinstance(sentences[0], dict) else None
    last_text = sentences[-1].get("text") if isinstance(sentences[-1], dict) else None
    if isinstance(first_text, str) and first_text.strip():
        reason = first_sentence_problem(first_text)
        if reason:
            problems.append(f"Sentence 1 {reason}")
    if isinstance(first_text, str) and isinstance(last_text, str) and first_text.strip() and last_text.strip():
        reason = loop_problem(first_text, last_text)
        if reason:
            problems.append(f"Sentence {len(sentences)} {reason}")
    problems.extend(entity_accuracy_problems(draft, source_text, source_title, topic_title, _countries()))
    problems.extend(single_arc_problems(draft, source_text, source_title, topic_title))
    return problems


_QUOTE_WORD = re.compile(r"[A-Za-z][\w'\u2019.-]*")
_QUOTE_CONNECTORS = frozenset({"of", "the", "and", "on", "in", "at", "de", "la", "el"})
_QUOTE_SKIP_STARTERS = frozenset({
    "The", "A", "An", "In", "On", "At", "It", "This", "That", "These", "Those", "But", "And",
    "Yet", "When", "While", "After", "Before", "From", "To", "By", "For", "With", "As", "Its",
    "Their", "His", "Her", "Our", "Your", "There", "Then", "Now", "Today", "Only", "Even", "Most",
    "Some", "Many", "No", "Not", "So", "If", "Because", "Despite", "Unlike", "Like", "Across", "Along",
    "Around", "Between", "Through", "Under", "Over", "Near", "Inside", "Outside", "Having",
})


def _quote_place_names(quote: object) -> list[str]:
    """Capitalised place-like names in a source_quote, in the order they appear."""
    if not isinstance(quote, str):
        return []
    names: list[str] = []
    current: list[str] = []

    def flush() -> None:
        nonlocal current
        while current and current[-1].casefold() in _QUOTE_CONNECTORS:
            current.pop()
        while current and current[0] in _QUOTE_SKIP_STARTERS:
            current = current[1:]
        if current:
            names.append(" ".join(current))
        current = []

    for token in _QUOTE_WORD.findall(quote):
        if token[0].isupper() or (current and token.casefold() in _QUOTE_CONNECTORS):
            current.append(token)
        else:
            flush()
    flush()
    return names


def _titles_in(draft: dict) -> set[str]:
    titles: set[str] = set()
    for item in draft.get("sentences", []):
        for key in ("center", "arrow_from", "arrow_to"):
            title = _safe_wiki_title(item.get(key))
            if title:
                titles.add(title)
        for label in item.get("labels") or []:
            title = _safe_wiki_title(label)
            if title:
                titles.add(title)
    return titles


def _title_case_hashtag(word: str) -> str:
    word = re.sub(r"[^\w]", "", word)
    return "#" + word if word else ""


def _publish_block(draft: dict, topic_title: str, source_title: str) -> dict:
    youtube = draft.get("youtube") if isinstance(draft.get("youtube"), dict) else {}
    raw_title = str(youtube.get("title") or "").strip() or f"{topic_title}: did you know?"
    raw_title = re.sub(r"\s*#Shorts\s*$", "", raw_title, flags=re.IGNORECASE).strip()
    suffix = " #Shorts"
    title = raw_title[:100 - len(suffix)].rstrip() + suffix if raw_title else f"{topic_title[:80]} #Shorts"
    summary = str(youtube.get("description") or "").strip()[:400]
    hashtags = []
    for tag in youtube.get("hashtags") or []:
        formatted = _title_case_hashtag(str(tag))
        if formatted and formatted.lower() not in {h.lower() for h in hashtags}:
            hashtags.append(formatted)
    for required in ("#Shorts", "#Geography"):
        if required.lower() not in {h.lower() for h in hashtags}:
            hashtags.append(required)
    for fallback in ("#Maps", "#DidYouKnow", "#BorderlineLore"):
        if len(hashtags) >= 5:
            break
        if fallback.lower() not in {h.lower() for h in hashtags}:
            hashtags.append(fallback)
    hashtags = hashtags[:6]
    description = "\n\n".join(part for part in (
        summary,
        f'Facts from Wikipedia: "{source_title}" (CC BY-SA 4.0).',
        " ".join(hashtags),
    ) if part)
    tags: list[str] = []
    for tag in [topic_title, *(youtube.get("tags") or []), "geography", "map documentary"]:
        tag = str(tag).strip()
        if tag and len(tag) <= 30 and tag.lower() not in {t.lower() for t in tags}:
            tags.append(tag)
    return {"title": title, "description": description, "tags": tags[:10]}


def build_spec(draft: dict, source: dict, places: dict[str, tuple[float, float, str]], topic_title: str) -> tuple[dict, list[str], list[str]]:
    """Return (spec, warnings, problems). Problems mean the draft must be rewritten."""
    sentences = draft["sentences"]
    warnings: list[str] = []
    scenes: list[dict] = []
    previous_focus = None
    placed = 0
    for index, item in enumerate(sentences, start=1):
        center = places.get(_safe_wiki_title(item.get("center")) or "")
        if center is None:
            # Fall back to the first resolvable place named in the scene's own source_quote.
            for name in _quote_place_names(item.get("source_quote")):
                spot = places.get(name) or places.get(_safe_wiki_title(name) or "")
                if spot is not None:
                    center = spot
                    break
        if center is None and source["point"] is not None:
            center = (source["point"][0], source["point"][1], source["title"])
        if center is not None:
            focus = {"lon": round(center[0], 3), "lat": round(center[1], 3)}
            placed += 1
        elif previous_focus is not None:
            focus = dict(previous_focus)
            warnings.append(f"Scene {index}: the map position was not found, so it stays where the previous scene was.")
        else:
            focus = None
        scale = item.get("scale") if item.get("scale") in SCALES else "region"
        scene: dict = {"narration_excerpt": item["text"].strip()}
        if focus is not None:
            focus["span"] = SCALES[scale]
            scene["focus"] = focus
            previous_focus = focus
        title = " ".join(str(item.get("title") or "").split()).rstrip(".")
        if title:
            # Hook headlines run to 8 words; never cut them to 26 characters.
            scene["title"] = title if len(title) <= 64 else title[:64].rsplit(" ", 1)[0]
        country = item.get("country")
        if isinstance(country, str) and country in _countries():
            scene["country"] = country
        labels = []
        source_fold = (source["title"] + " " + source["text"]).casefold()
        for label in (item.get("labels") or [])[:2]:
            spot = places.get(_safe_wiki_title(label) or "")
            # Only keep labels that come from the article/source metadata.
            if spot is not None and focus is not None and _clean_title(spot[2]).casefold() in source_fold:
                labels.append({"text": _clean_title(spot[2]), "lon": round(spot[0], 3), "lat": round(spot[1] + focus["span"] * 0.03, 3)})
        if labels:
            scene["labels"] = labels
        start, end = places.get(_safe_wiki_title(item.get("arrow_from")) or ""), places.get(_safe_wiki_title(item.get("arrow_to")) or "")
        if start is not None and end is not None and start[:2] != end[:2]:
            scene["arrows"] = [{"from": [round(start[0], 3), round(start[1], 3)], "dest": [round(end[0], 3), round(end[1], 3)], "bend": 0.12}]
        scenes.append(scene)
    if scenes and "focus" not in scenes[0]:
        first_focus = next((s["focus"] for s in scenes if "focus" in s), None)
        if first_focus is not None:
            scenes[0]["focus"] = dict(first_focus)
    problems = []
    if placed < max(4, len(sentences) // 2):
        problems.append("Too few scenes could be placed on the map. Choose centers that are real Wikipedia places with coordinates, such as towns, rivers, lakes and countries named in the SOURCE.")
    if any("focus" not in scene for scene in scenes):
        problems.append("Some scenes have no usable center.")
    if problems:
        return {}, warnings, problems
    scenes[-1]["source"] = "Source: Wikipedia"
    narration = " ".join(item["text"].strip() for item in sentences)
    words = len(narration.split())
    spec = {
        "topic": topic_title,
        "narration": narration,
        "scene_plan": {"duration": round(words / 2.4), "size": [1080, 1920], "fps": 30, "scenes": scenes},
        "publish": _publish_block(draft, topic_title, source["title"]),
    }
    return spec, warnings, []


# --- Orchestration --------------------------------------------------------------

async def _write_film(client: httpx.AsyncClient, source: dict, topic_title: str) -> tuple[dict, list[str]]:
    messages = build_messages(topic_title, source)
    problems: list[str] = []
    for round_number in range(MAX_WRITE_ATTEMPTS):
        draft = await call_writer(messages)
        problems = check_draft(draft, source["text"], source["title"], topic_title)
        warnings: list[str] = []
        if not problems:
            quote_names = {
                name for item in draft.get("sentences", [])
                for name in _quote_place_names(item.get("source_quote"))
            }
            places = await resolve_places(client, _titles_in(draft) | {source["title"]} | quote_names)
            spec, warnings, problems = build_spec(draft, source, places, topic_title)
            if not problems:
                try:
                    validate_spec(spec)
                except HTTPException as exc:
                    problems = [str(exc.detail)]
        if not problems:
            return spec, warnings
        logger.info("Engine 2 draft rejected (round %s): %s", round_number + 1, problems[:3])
        messages = messages + [
            {"role": "assistant", "content": json.dumps(draft, ensure_ascii=False)},
            {"role": "user", "content": "That draft failed these checks:\n- " + "\n- ".join(problems) + "\nReturn the complete corrected JSON again."},
        ]
    raise ValueError("; ".join(problems[:3]))


async def generate(session: AsyncSession, requested: str | None) -> dict:
    async with _wiki_client() as client:
        if requested:
            candidates = [await find_article(client, requested)]
            await session.rollback()
        else:
            candidates = await next_topics(session, CANDIDATE_TOPICS)
        failures: list[str] = []
        for candidate in candidates:
            source = await fetch_source(client, candidate)
            if source is None:
                failures.append(f"{candidate}: no usable Wikipedia text")
                continue
            topic_title = source["title"]
            try:
                spec, warnings = await _write_film(client, source, topic_title)
            except ValueError as exc:
                failures.append(f"{topic_title}: {exc}")
                continue
            if not requested:
                await _mark_used(session, candidate.casefold(), topic_title)
            return {
                "topic": topic_title,
                "source_title": source["title"],
                "source_url": "https://en.wikipedia.org/wiki/" + quote(source["title"].replace(" ", "_")),
                "narration": spec["narration"],
                "scenes": [{"title": s.get("title", ""), "text": s["narration_excerpt"]} for s in spec["scene_plan"]["scenes"]],
                "publish": spec["publish"],
                "spec": spec,
                "warnings": warnings,
            }
    raise HTTPException(502, "I could not write a script that passed the fact checks. " + " | ".join(failures[:3]))


@router.post("/generate")
async def generate_film(payload: dict = Body(default_factory=dict), session: AsyncSession = Depends(get_session)):
    topic = str(payload.get("topic") or "").strip()[:120] or None
    return await generate(session, topic)
