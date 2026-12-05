from urllib.parse import urljoin

import httpx

from app.config import settings


class PeakCutUnavailable(RuntimeError):
    """PeakCut is unreachable, unauthenticated, or returned an unusable response."""


class PeakCutClient:
    def __init__(self, transport=None):
        if not settings.peakcut_base_url:
            raise PeakCutUnavailable("PEAKCUT_BASE_URL is not configured")
        self.base = settings.peakcut_base_url.rstrip("/") + "/"
        self.headers = {"Accept": "application/json"}
        if settings.peakcut_cookie:
            # Supply the complete Cookie header value from the authenticated PeakCut session.
            # Keep it in the server environment; never expose it to the browser.
            self.headers["Cookie"] = settings.peakcut_cookie
        self.transport = transport

    async def request(self, method, path, **kwargs):
        try:
            async with httpx.AsyncClient(
                timeout=25,
                follow_redirects=True,
                transport=self.transport,
            ) as client:
                response = await client.request(
                    method,
                    urljoin(self.base, path.lstrip("/")),
                    headers=self.headers,
                    **kwargs,
                )
                if response.status_code in (401, 403):
                    raise PeakCutUnavailable(
                        "PeakCut authentication is missing or expired. Refresh PEAKCUT_COOKIE."
                    )
                response.raise_for_status()
                if not response.content:
                    return {}
                try:
                    return response.json()
                except ValueError as exc:
                    raise PeakCutUnavailable("PeakCut returned a non-JSON response") from exc
        except PeakCutUnavailable:
            raise
        except httpx.HTTPStatusError as exc:
            raise PeakCutUnavailable(
                f"PeakCut returned HTTP {exc.response.status_code}"
            ) from exc
        except httpx.HTTPError as exc:
            raise PeakCutUnavailable(
                "PeakCut request failed: " + type(exc).__name__
            ) from exc

    async def status(self):
        """Authenticated status endpoint used to verify the live integration."""
        return await self.request("GET", "/api/status")

    async def search(self, query):
        data = await self.request("GET", "/api/discover/search", params={"q": query})
        return data.get("results", []) if isinstance(data, dict) else []

    async def famous(self):
        return await self.request("GET", "/api/discover/famous")

    async def live(self, kind="gaming", lang="en"):
        return await self.request(
            "GET", "/api/discover/live", params={"kind": kind, "lang": lang}
        )

    async def follow(self, name, channels, record=True):
        return await self.request(
            "POST",
            "/api/discover/follow",
            json={"name": name, "channels": channels, "record": record},
        )

    async def create_video_job(self, url, creator_id=None, options=None):
        return await self.request(
            "POST",
            "/api/jobs",
            json={"url": url, "creator": creator_id, "options": options or {}},
        )

    async def get_job(self, job_id):
        return await self.request("GET", "/api/jobs/" + str(job_id))

    async def enqueue_post(self, job_id, clip_id, account_ids, now=False):
        return await self.request(
            "POST",
            "/api/posts",
            json={
                "job": job_id,
                "clip": clip_id,
                "accounts": account_ids,
                "now": now,
            },
        )

    async def accounts(self):
        return await self.request("GET", "/api/accounts")

    async def rising(self):
        return await self.request("GET", "/api/rising")
