"""Mock coverage for optional integrations and partially configured product paths.

These tests verify behavior without contacting real platform APIs or paid services.
They are not substitutes for live integration/device tests.
"""
import asyncio
from pathlib import Path
from types import SimpleNamespace

import pytest

from app.adapters import discovery, transcription
from app import intelligence
from app import storage


def test_transcription_is_explicitly_disabled_without_endpoint(monkeypatch):
    monkeypatch.setattr(transcription.settings, "transcription_base_url", "")
    monkeypatch.setattr(transcription.settings, "transcription_model", "")
    result = asyncio.run(transcription.transcribe_candidate(Path("missing.mp4"), 0, 10))
    assert result == ""


def test_transcription_extracts_audio_and_returns_bounded_text(tmp_path, monkeypatch):
    monkeypatch.setattr(transcription.settings, "transcription_base_url", "https://speech.example/v1")
    monkeypatch.setattr(transcription.settings, "transcription_model", "mock-whisper")
    monkeypatch.setattr(transcription.settings, "transcription_api_key", "test-only")

    async def fake_subprocess(*args, **kwargs):
        Path(args[-1]).write_bytes(b"mock-audio")
        class Process:
            returncode = 0
            async def communicate(self): return b"", b""
        return Process()
    monkeypatch.setattr(transcription.asyncio, "create_subprocess_exec", fake_subprocess)

    class Response:
        def raise_for_status(self): pass
        def json(self): return {"text": "  clutch moment!  "}
    class Client:
        def __init__(self, *args, **kwargs): pass
        async def __aenter__(self): return self
        async def __aexit__(self, *args): pass
        async def post(self, url, **kwargs):
            assert url == "https://speech.example/v1/audio/transcriptions"
            assert kwargs["headers"]["Authorization"] == "Bearer test-only"
            assert kwargs["data"]["model"] == "mock-whisper"
            assert Path(kwargs["files"]["file"][1].name).exists()
            return Response()
    monkeypatch.setattr(transcription.httpx, "AsyncClient", Client)
    result = asyncio.run(transcription.transcribe_candidate(tmp_path / "source.mp4", -3, 12))
    assert result == "clutch moment!"


def test_transcription_extraction_failure_is_reported(monkeypatch):
    monkeypatch.setattr(transcription.settings, "transcription_base_url", "https://speech.example/v1")
    monkeypatch.setattr(transcription.settings, "transcription_model", "mock-whisper")
    async def failed_process(*args, **kwargs):
        class Process:
            returncode = 1
            async def communicate(self): return b"", b"ffmpeg fixture failure"
        return Process()
    monkeypatch.setattr(transcription.asyncio, "create_subprocess_exec", failed_process)
    with pytest.raises(RuntimeError, match="Could not extract candidate audio"):
        asyncio.run(transcription.transcribe_candidate(Path("source.mp4"), 0, 8))


def test_clip_packaging_has_game_agnostic_fallback(monkeypatch):
    monkeypatch.setattr(intelligence.settings, "ai_base_url", "")
    monkeypatch.setattr(intelligence.settings, "ai_model", "")
    result = asyncio.run(intelligence.package_clip("That was unbelievable", game="Unknown variety game"))
    assert result["hook"]
    assert result["caption"]
    assert "Gaming" in result["hashtags"] or "GamingClips" in result["hashtags"]


def test_candidate_ranking_uses_valid_model_index(monkeypatch):
    monkeypatch.setattr(intelligence.settings, "ai_base_url", "https://llm.example/v1")
    monkeypatch.setattr(intelligence.settings, "ai_model", "mock-model")
    candidate = SimpleNamespace(start_seconds=10, end_seconds=25, score=70)
    class Response:
        def raise_for_status(self): pass
        def json(self): return {"choices": [{"message": {"content": '{"index": 0, "reason": "clear reaction"}'}}]}
    class Client:
        def __init__(self, *args, **kwargs): pass
        async def __aenter__(self): return self
        async def __aexit__(self, *args): pass
        async def post(self, *args, **kwargs): return Response()
    monkeypatch.setattr(intelligence.httpx, "AsyncClient", Client)
    result = asyncio.run(intelligence.rank_clip_candidates([candidate], ["No way!"], game="Fortnite"))
    assert result == {"index": 0, "reason": "clear reaction"}


@pytest.mark.parametrize("payload", ['{"index": 99, "reason": "out of range"}', "not json"])
def test_candidate_ranking_rejects_invalid_model_output(monkeypatch, payload):
    monkeypatch.setattr(intelligence.settings, "ai_base_url", "https://llm.example/v1")
    monkeypatch.setattr(intelligence.settings, "ai_model", "mock-model")
    candidate = SimpleNamespace(start_seconds=0, end_seconds=10, score=50)
    class Response:
        def raise_for_status(self): pass
        def json(self): return {"choices": [{"message": {"content": payload}}]}
    class Client:
        def __init__(self, *args, **kwargs): pass
        async def __aenter__(self): return self
        async def __aexit__(self, *args): pass
        async def post(self, *args, **kwargs): return Response()
    monkeypatch.setattr(intelligence.httpx, "AsyncClient", Client)
    assert asyncio.run(intelligence.rank_clip_candidates([candidate], ["speech"])) is None


def test_storage_fails_closed_when_credentials_are_missing(monkeypatch):
    for name in ("aws_endpoint_url_s3", "aws_access_key_id", "aws_secret_access_key"):
        monkeypatch.setattr(storage.settings, name, "")
    with pytest.raises(RuntimeError, match="Object storage is not configured"):
        storage.create_playback_url("clips/mock/output.mp4")


def test_creator_discovery_deduplicates_across_game_searches(monkeypatch):
    calls = []
    async def fake_search(query):
        calls.append(query)
        return [
            {"platform": "twitch", "platform_creator_id": "42", "display_name": "Streamer"},
            {"platform": "youtube", "platform_creator_id": "UC42", "display_name": "Streamer"},
        ]
    monkeypatch.setattr(discovery, "search_creators", fake_search)
    rows = asyncio.run(discovery.discover_many())
    assert len(calls) == len(discovery.DISCOVERY_TERMS)
    assert len(rows) == 2
    assert {row["platform"] for row in rows} == {"twitch", "youtube"}


def test_creator_discovery_returns_empty_without_credentials(monkeypatch):
    monkeypatch.setattr(discovery.settings, "youtube_api_key", "")
    monkeypatch.setattr(discovery.settings, "twitch_client_id", "")
    monkeypatch.setattr(discovery.settings, "twitch_client_secret", "")
    assert asyncio.run(discovery.discover_many()) == []
