import asyncio
from types import SimpleNamespace

import pytest

from app.intelligence import creator_score, detect_game, package_clip


def test_creator_score_is_bounded():
    assert 0 <= creator_score({"metadata_json": {"followers": 100000, "live": {"viewers": 5000}}}) <= 100


def test_creator_score_empty():
    assert creator_score({"metadata_json": {}}) == 0


def test_creator_score_grows_with_real_audience_counts():
    small = creator_score({"metadata_json": {"followers": 10}})
    large = creator_score({"metadata_json": {"followers": 100000}})
    assert large > small


@pytest.mark.parametrize(("metadata", "expected"), [
    ("Fortnite ranked stream highlights", "fortnite"),
    ("EA Sports FC 26 funny moments", "ea_sports_fc"),
    ("Call of Duty Warzone clutch", "call_of_duty"),
    ("Minecraft survival build", "minecraft"),
    ("Roblox horror experience", "roblox"),
    ("Rocket League overtime", "rocket_league"),
    ("Phasmophobia funny reactions", "horror"),
    ("Forza Horizon racing", "racing"),
    ("Unknown variety stream", "gaming"),
])
def test_game_detection_covers_multiple_genres(metadata, expected):
    assert detect_game(metadata) == expected


def test_packaging_uses_detected_game_tags_when_ai_is_off(monkeypatch):
    from app import intelligence
    monkeypatch.setattr(intelligence.settings, "ai_base_url", "")
    monkeypatch.setattr(intelligence.settings, "ai_model", "")
    result = asyncio.run(package_clip("What a goal!", game="EA Sports FC 26"))
    assert "EASportsFC" in result["hashtags"]
    assert result["hook"] == "What a goal!"


def test_packaging_sanitizes_non_list_hashtags_from_model(monkeypatch):
    from app import intelligence
    monkeypatch.setattr(intelligence.settings, "ai_base_url", "https://llm.example/v1")
    monkeypatch.setattr(intelligence.settings, "ai_model", "mock")
    class Response:
        def raise_for_status(self): pass
        def json(self):
            return {"choices": [{"message": {"content": '{"hook":"Nice goal","caption":"A goal","hashtags":"not-a-list"}'}}]}
    class Client:
        def __init__(self, *args, **kwargs): pass
        async def __aenter__(self): return self
        async def __aexit__(self, *args): pass
        async def post(self, *args, **kwargs): return Response()
    monkeypatch.setattr(intelligence.httpx, "AsyncClient", Client)
    result = asyncio.run(package_clip("Goal!", game="FIFA"))
    assert isinstance(result["hashtags"], list)
    assert result["hashtags"]
