"""Game-agnostic creator scoring and optional AI-assisted clip packaging/ranking."""
import json
import math
import re

import httpx
from app.config import settings


GAME_ALIASES = {
    "gta": ("gta", "grand theft auto", "gta v", "gta 5", "gta vi", "gta 6"),
    "fortnite": ("fortnite",),
    "minecraft": ("minecraft",),
    "valorant": ("valorant",),
    "call_of_duty": ("call of duty", "cod", "warzone"),
    "ea_sports_fc": ("ea sports fc", "fifa", "fc 24", "fc 25", "fc 26"),
    "roblox": ("roblox",),
    "rocket_league": ("rocket league",),
    "apex_legends": ("apex legends",),
    "league_of_legends": ("league of legends", "lol"),
    "counter_strike": ("counter-strike", "counter strike", "cs2", "cs:go"),
    "overwatch": ("overwatch",),
    "rainbow_six": ("rainbow six", "r6 siege"),
    "pubg": ("pubg", "playerunknown"),
    "horror": ("horror game", "phasmophobia", "resident evil", "outlast", "silent hill"),
    "racing": ("forza", "gran turismo", "need for speed", "assetto corsa"),
}
GAME_TAGS = {
    "gta": ["GTA", "GamingClips", "RockstarGames"],
    "fortnite": ["Fortnite", "FortniteClips", "BattleRoyale"],
    "minecraft": ["Minecraft", "MinecraftClips", "Gaming"],
    "valorant": ["Valorant", "FPS", "GamingClips"],
    "call_of_duty": ["CallOfDuty", "Warzone", "FPS"],
    "ea_sports_fc": ["EASportsFC", "FC26", "FootballGaming"],
    "roblox": ["Roblox", "RobloxGaming"],
    "rocket_league": ["RocketLeague", "GamingClips"],
    "apex_legends": ["ApexLegends", "FPS"],
    "league_of_legends": ["LeagueOfLegends", "Gaming"],
    "counter_strike": ["CounterStrike", "CS2", "FPS"],
    "overwatch": ["Overwatch", "FPS"],
    "rainbow_six": ["RainbowSixSiege", "FPS"],
    "pubg": ["PUBG", "BattleRoyale"],
    "horror": ["HorrorGaming", "ScaryGames"],
    "racing": ["RacingGames", "Gaming"],
    "gaming": ["Gaming", "GamingClips", "StreamHighlights"],
}


def detect_game(value: str) -> str:
    """Infer a broad game category from creator/video metadata; never claim certainty."""
    text = str(value or "").lower()
    for game, aliases in GAME_ALIASES.items():
        if any(alias in text for alias in aliases):
            return game
    return "gaming"


def creator_score(candidate):
    """Bounded logarithmic discovery score; raw audience counts dominate digit length."""
    meta = candidate.get("metadata_json") or {}
    followers = max(0, int(meta.get("followers") or 0))
    live = meta.get("live") or {}
    viewers = max(0, int(live.get("viewers") or 0))
    follower_score = 45.0 * min(1.0, math.log10(followers + 1) / 6.0)
    viewer_score = 45.0 * min(1.0, math.log10(viewers + 1) / 4.0)
    live_bonus = 10.0 if live else 0.0
    return round(min(100.0, follower_score + viewer_score + live_bonus), 1)


async def package_clip(transcript, game="", context=""):
    game_key = detect_game(game)
    tags = list(dict.fromkeys(
        GAME_TAGS.get(game_key, GAME_TAGS["gaming"])
        + re.findall(r"[A-Za-z0-9]{3,24}", (game + " " + transcript).lower())
    ))[:12]
    fallback = {
        "hook": (context or transcript or "The moment you missed").strip()[:70],
        "caption": (context or transcript or "Watch the full moment.").strip()[:220],
        "hashtags": tags,
    }
    if not settings.ai_base_url or not settings.ai_model:
        return fallback
    prompt = (
        "Return JSON with hook (max 8 words), caption (one concise sentence), hashtags (5-10 tags without #). "
        "Do not invent events. Game category: " + game_key + ". Transcript: " + transcript[:2500]
        + ". Context: " + context[:500]
    )
    try:
        async with httpx.AsyncClient(timeout=35) as client:
            response = await client.post(
                settings.ai_base_url.rstrip("/") + "/chat/completions",
                headers={"Authorization": "Bearer " + settings.ai_api_key} if settings.ai_api_key else {},
                json={"model": settings.ai_model, "messages": [{"role": "user", "content": prompt}], "temperature": 0.4},
            )
            response.raise_for_status()
            match = re.search(r"\{.*\}", response.json()["choices"][0]["message"]["content"], re.S)
            if not match:
                return fallback
            data = json.loads(match.group(0))
            raw_tags = data.get("hashtags", tags)
            if not isinstance(raw_tags, list):
                raw_tags = tags
            return {
                "hook": str(data.get("hook") or fallback["hook"])[:70],
                "caption": str(data.get("caption") or fallback["caption"])[:220],
                "hashtags": [str(tag).lstrip("#")[:30] for tag in raw_tags[:12]],
            }
    except Exception:
        return fallback


async def rank_clip_candidates(candidates, transcripts, game=""):
    """Rank supplied transcript-backed windows; reject malformed/out-of-range model output."""
    if not settings.ai_base_url or not settings.ai_model or not any(str(t).strip() for t in transcripts):
        return None
    windows = []
    for index, (candidate, transcript) in enumerate(zip(candidates, transcripts)):
        windows.append({
            "index": index,
            "start_seconds": round(candidate.start_seconds, 1),
            "end_seconds": round(candidate.end_seconds, 1),
            "activity_score": candidate.score,
            "speech": str(transcript)[:1800],
        })
    prompt = (
        "Choose the strongest short-form gaming creator moment from these supplied candidate windows. "
        "Prefer clear jokes, surprise, tension, strong reactions, funny exchanges, clutch/conflict language, "
        "or a satisfying story beat. Do not infer visual gameplay events that are not in the speech. "
        "Return JSON only: {\"index\": integer, \"reason\": string}. "
        "The index must be one of the supplied indices. If speech is uninformative, choose highest activity_score. "
        "Game category: " + detect_game(game) + "\nCandidates: " + json.dumps(windows, ensure_ascii=False)
    )
    try:
        async with httpx.AsyncClient(timeout=35) as client:
            response = await client.post(
                settings.ai_base_url.rstrip("/") + "/chat/completions",
                headers={"Authorization": "Bearer " + settings.ai_api_key} if settings.ai_api_key else {},
                json={"model": settings.ai_model, "messages": [{"role": "user", "content": prompt}], "temperature": 0.1},
            )
            response.raise_for_status()
            match = re.search(r"\{.*\}", response.json()["choices"][0]["message"]["content"], re.S)
            if not match:
                return None
            result = json.loads(match.group(0))
            index = int(result.get("index"))
            if index < 0 or index >= len(candidates):
                return None
            return {"index": index, "reason": str(result.get("reason") or "Transcript-based ranking")[:300]}
    except Exception:
        return None
