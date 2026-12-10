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


def test_postiz_create_post_uses_uploaded_video_and_provider_settings(monkeypatch):
    monkeypatch.setattr(settings, "postiz_api_key", "test-key")
    monkeypatch.setattr(settings, "postiz_base_url", "https://postiz.example/public/v1")
    captured = {}

    def handler(request):
        captured["payload"] = __import__("json").loads(request.content)
        return httpx.Response(200, json={"id": "post-1"})

    client = PostizClient(transport=httpx.MockTransport(handler))
    result = asyncio.run(client.create_post(
        ["channel-1"],
        "A reviewed gaming clip",
        {"id": "media-1", "path": "https://uploads.postiz.com/clip.mp4"},
        post_type="draft",
        platform_settings={"channel-1": {"__type": "x", "who_can_reply_post": "everyone"}},
    ))
    assert result["id"] == "post-1"
    post = captured["payload"]["posts"][0]
    assert post["integration"]["id"] == "channel-1"
    assert post["settings"]["who_can_reply_post"] == "everyone"
    assert post["value"][0]["image"][0]["path"] == "https://uploads.postiz.com/clip.mp4"
