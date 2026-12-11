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
            assert kwargs["data"]["response_format"] == "verbose_json"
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
    monkeypatch.setattr(discovery.settings, "youtube_api_key", "mock-key")
    calls = []
    async def fake_search(query, include_stats=True):
        assert include_stats is False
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


def test_twitch_discovery_normalizes_channel_results(monkeypatch):
    from app.adapters import twitch
    async def fake_request(path, params):
        assert path == "search/channels"
        assert params["query"] == "variety gaming"
        return {"data": [
            {"id": "123", "broadcaster_login": "playerone", "display_name": "Player One", "title": "Ranked", "is_live": True},
            {"id": "", "broadcaster_login": "", "display_name": "Invalid"},
        ]}
    monkeypatch.setattr(twitch, "_request", fake_request)
    rows = asyncio.run(twitch.search_twitch_channels("variety gaming"))
    assert len(rows) == 1
    assert rows[0]["platform_creator_id"] == "123"
    assert rows[0]["channels"]["twitch"] == "https://www.twitch.tv/playerone"
    assert rows[0]["metadata_json"]["live"]["viewers"] == 0


def test_twitch_vod_listing_returns_data_only(monkeypatch):
    from app.adapters import twitch
    async def fake_request(path, params):
        assert path == "videos"
        assert params["user_id"] == "123"
        return {"data": [{"id": "vod-1", "url": "https://www.twitch.tv/videos/vod-1"}]}
    monkeypatch.setattr(twitch, "_request", fake_request)
    assert asyncio.run(twitch.list_twitch_videos("123"))[0]["id"] == "vod-1"


def test_acquisition_download_requires_output_and_returns_file(tmp_path, monkeypatch):
    from app.adapters.acquisition import YtDlpAdapter
    adapter = YtDlpAdapter(tmp_path)
    async def fake_run(*args):
        output_template = args[args.index("-o") + 1]
        output_path = Path(output_template.replace("%(ext)s", "mp4"))
        output_path.parent.mkdir(parents=True, exist_ok=True)
        output_path.write_bytes(b"fixture-video")
        return ""
    monkeypatch.setattr(adapter, "_run", fake_run)
    result = asyncio.run(adapter.download("https://www.youtube.com/watch?v=fixture", "12345678-1234"))
    assert Path(result["path"]).read_bytes() == b"fixture-video"
    assert result["bytes"] == len(b"fixture-video")


def test_storage_playback_url_uses_private_signed_get(monkeypatch):
    from app import storage
    class FakeStorage:
        def generate_presigned_url(self, operation, *, Params, ExpiresIn):
            assert operation == "get_object"
            assert Params == {"Bucket": "fixture-bucket", "Key": "clips/job/clip.mp4"}
            assert ExpiresIn == 900
            return "https://storage.example/signed"
    monkeypatch.setattr(storage, "storage_client", lambda: FakeStorage())
    monkeypatch.setattr(storage.settings, "aws_s3_bucket", "fixture-bucket")
    assert storage.create_playback_url("clips/job/clip.mp4", 900) == "https://storage.example/signed"



def test_transcription_normalizes_timestamped_segments(monkeypatch):
    monkeypatch.setattr(transcription.settings, "transcription_base_url", "https://speech.example/v1")
    monkeypatch.setattr(transcription.settings, "transcription_model", "mock-whisper")
    async def fake_subprocess(*args, **kwargs):
        Path(args[-1]).write_bytes(b"mock-audio")
        class Process:
            returncode = 0
            async def communicate(self): return b"", b""
        return Process()
    monkeypatch.setattr(transcription.asyncio, "create_subprocess_exec", fake_subprocess)
    class Response:
        def raise_for_status(self): pass
        def json(self):
            return {"text": "Nice clutch", "segments": [
                {"start": 0.2, "end": 1.4, "text": " Nice clutch "},
                {"start": -1, "end": 0, "text": "invalid"},
                {"start": "bad", "end": 2, "text": "bad timing"},
            ]}
    class Client:
        def __init__(self, *args, **kwargs): pass
        async def __aenter__(self): return self
        async def __aexit__(self, *args): pass
        async def post(self, *args, **kwargs): return Response()
    monkeypatch.setattr(transcription.httpx, "AsyncClient", Client)
    result = asyncio.run(transcription.transcribe_candidate_result(Path("source.mp4"), 5, 10))
    assert result["text"] == "Nice clutch"
    assert result["segments"] == [{"start": 0.2, "end": 1.4, "text": "Nice clutch"}]


def test_srt_generation_sorts_and_clips_timestamped_captions(tmp_path):
    from app.captions import write_srt
    output = tmp_path / "captions.srt"
    count = write_srt([
        {"start": 2.0, "end": 4.0, "text": "Second"},
        {"start": 0.2, "end": 1.1, "text": " First  caption "},
        {"start": 9.0, "end": 12.0, "text": "Outside clip"},
        {"start": 3.0, "end": 2.0, "text": "Invalid"},
    ], output, 10)
    content = output.read_text()
    assert count == 3
    assert content.index("First caption") < content.index("Second")
    assert "00:00:09,000 --> 00:00:10,000" in content
    assert "Invalid" not in content



def test_discovery_catalog_covers_multiple_game_categories():
    terms = " ".join(discovery.DISCOVERY_TERMS).lower()
    for game in ("fortnite", "minecraft", "valorant", "call of duty", "ea sports fc",
                 "roblox", "apex legends", "rocket league", "counter-strike", "overwatch",
                 "rainbow six", "pubg", "horror", "racing"):
        assert game in terms
