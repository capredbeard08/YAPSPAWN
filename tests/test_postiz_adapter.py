import asyncio
from datetime import datetime, timezone

import httpx

from app.adapters.postiz import PostizClient
from app.config import settings


def test_postiz_lists_channels_and_uploads_media(monkeypatch):
    monkeypatch.setattr(settings, "postiz_api_key", "test-key")
    monkeypatch.setattr(settings, "postiz_base_url", "https://postiz.example/public/v1")

    def handler(request):
        assert request.headers["Authorization"] == "test-key"
        assert request.url.path.startswith("/public/v1/")
        if request.url.path.endswith("/integrations"):
            return httpx.Response(200, json=[{"id": "channel-1", "identifier": "youtube"}])
        if request.url.path.endswith("/upload-from-url"):
            return httpx.Response(200, json={"id": "media-1", "path": "https://uploads.example/clip.mp4"})
        return httpx.Response(404)

    channels = asyncio.run(PostizClient(transport=httpx.MockTransport(handler)).integrations())
    media = asyncio.run(PostizClient(transport=httpx.MockTransport(handler)).upload_from_url("https://storage.example/signed.mp4"))
    assert channels[0]["identifier"] == "youtube"
    assert media["id"] == "media-1"


def test_postiz_create_post_requires_provider_settings(monkeypatch):
    monkeypatch.setattr(settings, "postiz_api_key", "test-key")
    monkeypatch.setattr(settings, "postiz_base_url", "https://postiz.example/public/v1")
    client = PostizClient(transport=httpx.MockTransport(lambda request: httpx.Response(200, json=[])))
    try:
        asyncio.run(client.create_post(
            ["channel-1"], "A clip", {"id": "media-1", "path": "https://uploads.example/clip.mp4"},
            post_type="schedule", publish_at=datetime.now(timezone.utc),
        ))
    except ValueError as exc:
        assert "Platform settings" in str(exc)
    else:
        raise AssertionError("Provider-specific settings must be required")
