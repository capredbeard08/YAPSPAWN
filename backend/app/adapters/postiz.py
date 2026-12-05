"""Postiz publishing adapter boundary.

The API token remains server-side. Publishing is disabled until a connected
Postiz instance and its current API contract have been verified.
"""
from __future__ import annotations

import httpx

from app.config import settings


class PostizUnavailable(RuntimeError):
    pass


class PostizClient:
    def __init__(self, transport=None):
        if not settings.postiz_base_url or not settings.postiz_api_key:
            raise PostizUnavailable("POSTIZ_BASE_URL and POSTIZ_API_KEY must be configured")
        self.base_url = settings.postiz_base_url.rstrip("/")
        self.api_key = settings.postiz_api_key
        self.transport = transport

    async def request(self, method: str, path: str, **kwargs):
        try:
            async with httpx.AsyncClient(
                base_url=self.base_url,
                headers={"Authorization": self.api_key, "Accept": "application/json"},
                timeout=20,
                transport=self.transport,
            ) as client:
                response = await client.request(method, path, **kwargs)
                response.raise_for_status()
                return response.json() if response.content else {}
        except httpx.HTTPError as exc:
            raise PostizUnavailable(
                "Postiz request failed: " + type(exc).__name__
            ) from exc
