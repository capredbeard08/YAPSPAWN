"""Optional Twitch Helix client for creator search and VOD monitoring."""
from __future__ import annotations

import time
import httpx
from app.config import settings

_TOKEN = ""
_TOKEN_EXPIRES = 0.0


class TwitchUnavailable(RuntimeError):
    pass


async def _app_token(client: httpx.AsyncClient) -> str:
    global _TOKEN, _TOKEN_EXPIRES
    if not settings.twitch_client_id or not settings.twitch_client_secret:
        raise TwitchUnavailable("Twitch discovery requires TWITCH_CLIENT_ID and TWITCH_CLIENT_SECRET")
    if _TOKEN and _TOKEN_EXPIRES > time.time() + 60:
        return _TOKEN
    response = await client.post(
        "https://id.twitch.tv/oauth2/token",
        data={
            "client_id": settings.twitch_client_id,
            "client_secret": settings.twitch_client_secret,
            "grant_type": "client_credentials",
        },
    )
    response.raise_for_status()
    data = response.json()
    _TOKEN = data["access_token"]
    _TOKEN_EXPIRES = time.time() + int(data.get("expires_in", 3600))
    return _TOKEN


async def _request(path: str, params: dict) -> dict:
    async with httpx.AsyncClient(timeout=20) as client:
        token = await _app_token(client)
        response = await client.get(
            "https://api.twitch.tv/helix/" + path.lstrip("/"),
            params=params,
            headers={"Client-Id": settings.twitch_client_id, "Authorization": "Bearer " + token},
        )
        response.raise_for_status()
        return response.json()


async def search_twitch_channels(query: str) -> list[dict]:
    data = await _request("search/channels", {"query": query[:80], "first": 25, "live_only": "false"})
    rows = []
    for item in data.get("data", []):
        login = str(item.get("broadcaster_login") or "").strip()
        user_id = str(item.get("id") or "").strip()
        if not login or not user_id:
            continue
        url = "https://www.twitch.tv/" + login
        rows.append({
            "platform": "twitch",
            "platform_creator_id": user_id,
            "display_name": str(item.get("display_name") or login)[:250],
            "profile_url": url,
            "channels": {"twitch": url},
            "metadata_json": {"source": "twitch-helix", "title": str(item.get("title") or "")[:250], "live": {"viewers": 0} if item.get("is_live") else {}},
        })
    return rows


async def list_twitch_videos(user_id: str) -> list[dict]:
    data = await _request("videos", {"user_id": user_id, "first": 10, "type": "archive"})
    return data.get("data", [])


async def resolve_twitch_user(login: str) -> dict | None:
    data = await _request("users", {"login": login[:25]})
    rows = data.get("data", [])
    return rows[0] if rows else None
