"""Postiz Public API client for channel discovery, media upload and publishing.

Postiz's public API uses the API key directly in the Authorization header.
The default base URL is Postiz Cloud; self-hosted instances can override it.
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

import httpx

from app.config import settings


class PostizUnavailable(RuntimeError):
    pass


class PostizClient:
    def __init__(self, transport=None):
        if not settings.postiz_api_key:
            raise PostizUnavailable("POSTIZ_API_KEY is not configured")
        self.base_url = (settings.postiz_base_url or "https://api.postiz.com/public/v1").rstrip("/")
        if not self.base_url.endswith("/public/v1"):
            self.base_url += "/public/v1"
        self.base_url += "/"
        self.api_key = settings.postiz_api_key
        self.transport = transport

    async def request(self, method: str, path: str, **kwargs) -> Any:
        try:
            async with httpx.AsyncClient(
                base_url=self.base_url,
                headers={"Authorization": self.api_key, "Accept": "application/json"},
                timeout=60,
                transport=self.transport,
            ) as client:
                response = await client.request(method, path.lstrip("/"), **kwargs)
                response.raise_for_status()
                return response.json() if response.content else {}
        except httpx.HTTPStatusError as exc:
            detail = exc.response.text[:500]
            raise PostizUnavailable(
                f"Postiz returned HTTP {exc.response.status_code}: {detail}"
            ) from exc
        except httpx.HTTPError as exc:
            raise PostizUnavailable("Postiz request failed: " + type(exc).__name__) from exc

    async def integrations(self) -> list[dict]:
        data = await self.request("GET", "/integrations")
        if isinstance(data, dict):
            data = data.get("integrations", data.get("data", []))
        return data if isinstance(data, list) else []

    async def upload_from_url(self, url: str) -> dict:
        # Postiz fetches the temporary signed object URL server-to-server.
        data = await self.request("POST", "/upload-from-url", json={"url": url})
        if not isinstance(data, dict) or not data.get("path"):
            raise PostizUnavailable("Postiz upload response did not contain a media path")
        return data

    async def create_post(
        self,
        integration_ids: list[str],
        content: str,
        media: dict,
        post_type: str = "draft",
        publish_at: datetime | None = None,
        platform_settings: dict | None = None,
    ) -> Any:
        if post_type not in {"draft", "now", "schedule"}:
            raise ValueError("Post type must be draft, now, or schedule")
        if not integration_ids:
            raise ValueError("Select at least one connected Postiz channel")
        if not content.strip():
            raise ValueError("Post caption cannot be empty")
        if post_type == "schedule" and publish_at is None:
            raise ValueError("A publish time is required for scheduled posts")
        date = (publish_at or datetime.now(timezone.utc)).astimezone(timezone.utc).isoformat()
        posts = []
        for integration_id in integration_ids:
            channel_settings = (platform_settings or {}).get(integration_id)
            if not channel_settings:
                raise ValueError(f"Platform settings are required for Postiz channel {integration_id}")
            posts.append({
                "integration": {"id": integration_id},
                "value": [{"content": content[:5000], "image": [media]}],
                "settings": channel_settings,
            })
        return await self.request(
            "POST",
            "/posts",
            json={
                "type": post_type,
                "date": date,
                "shortLink": False,
                "tags": [],
                "posts": posts,
            },
        )
