import asyncio

import httpx
import pytest

from app.adapters.peakcut import PeakCutClient, PeakCutUnavailable
from app.config import settings


def test_peakcut_status_uses_authenticated_api(monkeypatch):
    monkeypatch.setattr(settings, "peakcut_base_url", "https://peakcut.example/")
    monkeypatch.setattr(settings, "peakcut_cookie", "session=test-session")

    def handler(request):
        assert request.url.path == "/api/status"
        assert request.headers.get("cookie") == "session=test-session"
        return httpx.Response(200, json={"user": {"name": "Owner"}, "release": "test"})

    client = PeakCutClient(transport=httpx.MockTransport(handler))
    result = asyncio.run(client.status())
    assert result["user"]["name"] == "Owner"


def test_peakcut_expired_session_is_reported_safely(monkeypatch):
    monkeypatch.setattr(settings, "peakcut_base_url", "https://peakcut.example/")
    monkeypatch.setattr(settings, "peakcut_cookie", "session=expired")

    def handler(_request):
        return httpx.Response(401, json={"detail": "private server detail"})

    client = PeakCutClient(transport=httpx.MockTransport(handler))
    with pytest.raises(PeakCutUnavailable, match="authentication is missing or expired"):
        asyncio.run(client.status())


def test_peakcut_requires_base_url(monkeypatch):
    monkeypatch.setattr(settings, "peakcut_base_url", "")
    with pytest.raises(PeakCutUnavailable, match="PEAKCUT_BASE_URL"):
        PeakCutClient()
