import asyncio
import json

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app import engine3_routes
from app.config import settings
from app.db import get_session
from app.engine3 import writer
from app.engine3.estimate import estimate
from app.engine3.rules import (
    build_captions_md,
    build_posting_sheet,
    check_batch,
    ensure_scene_variety,
    mix_for_count,
    repair_video,
)
from app.engine3.scenes import SCENE_NAMES, clean_args, scene_name
from app.security import require_app_token, require_worker_token


def make_beats(n=16):
    scenes = ["one", "count", "bars", "big", "two", "jar", "leaky", "dots"]
    beats = []
    for i in range(n):
        phrase = "Money habits decide how fast your savings grow over time and what you keep"
        beats.append({"sentence": phrase + f" part {i}.", "scene": scenes[i % len(scenes)], "args": {"header": "MONEY"}})
    return beats


def make_video(**over):
    v = {
        "slug": "money-habits",
        "TYPE": "money truth",
        "TITLE": ["MONEY HABITS", "THAT WORK"],
        "SUBTITLE": "SAVE FIRST, SPEND LATER",
        "CAPTION": "Which habit is costing you the most?",
        "TAGS": ["#money", "#mindset", "#psychology", "#savings"],
        "BEATS": make_beats(),
    }
    v.update(over)
    return v


def test_mix_for_ten_matches_owner_recipe():
    plan = mix_for_count(10)
    assert len(plan) == 10
    assert plan.count("money truth") == 3
    assert plan.count("best-friend challenge") == 2
    assert plan.count("parable") == 2
    assert plan.count("business or psychology story") == 2
    assert plan.count("the number that shocks") == 1


def test_unknown_scene_is_mapped_never_left_unknown():
    beats = make_beats()
    beats[0]["scene"] = "not_a_scene"
    video, _notes = repair_video(make_video(BEATS=beats))
    assert all(b["scene"] in SCENE_NAMES for b in video["BEATS"])
    assert scene_name("kit.one") == "one"
    assert scene_name("one(header='X')") == "one"
    assert scene_name("nope") is None


def test_scene_variety_raises_to_at_least_four_types():
    video = repair_video(make_video(BEATS=[{"sentence": f"Line {i} of the story.", "scene": "one", "args": {}} for i in range(16)]))[0]
    ensure_scene_variety(video)
    assert len({b["scene"] for b in video["BEATS"]}) >= 4


def test_bad_args_are_dropped_safely():
    assert clean_args("one", {"pose": "fly", "prop": "rocket", "header": "OK", "bogus": 1}) == {"header": "OK"}
    assert clean_args("dots", {"n": 5000})["n"] == 95
    assert clean_args("count", {"fmt": "bad{"}) == {}


def test_check_batch_flags_short_and_repeated_title():
    long_video = make_video()
    short = make_video(slug="short-one", TITLE=["OTHER TITLE"], BEATS=make_beats(4))
    problems = check_batch([long_video, make_video(slug="dup"), short], [])
    joined = " ".join(problems)
    assert "already used" in joined
    assert "1 minute" in joined


def test_posting_sheet_and_captions_files():
    videos = [make_video(seconds=68.4)]
    sheet = build_posting_sheet(videos)
    assert "file,seconds,type,title,on_screen,caption,hashtags,status" in sheet.splitlines()[0]
    assert "money-habits.mp4" in sheet and "ready - not posted" in sheet
    md = build_captions_md(videos)
    assert "not posted" in md and "#money" in md


def test_estimate_is_labelled_estimate():
    data = estimate(per_day=3, views=[500, 5000, 15000])
    assert data["estimate"] is True and "estimate" in data["label"].lower()
    row = data["rows"][1]
    assert row["median_views"] == 5000
    assert row["monthly_views"] == 3 * 30 * 5000
    assert row["total"]["low"] <= row["total"]["high"]
    assert any("estimate" in g.lower() for g in data["gates"])


@pytest.fixture
def client():
    app = FastAPI()
    app.include_router(engine3_routes.router)

    async def allowed():
        return None

    async def no_session():
        yield None

    app.dependency_overrides[require_app_token] = allowed
    app.dependency_overrides[require_worker_token] = allowed
    app.dependency_overrides[get_session] = no_session
    yield TestClient(app)
    writer._TRANSPORT = None


def test_missing_cerebras_key_is_a_clear_plain_error(client, monkeypatch):
    monkeypatch.setattr(settings, "cerebras_api_key", "")
    response = client.post("/v1/engine3/batches", json={"count": 3})
    assert response.status_code == 424
    assert response.json()["detail"] == "Stick studio writer key is missing (CEREBRAS_API_KEY)"


def test_estimate_endpoint(client):
    body = client.get("/v1/engine3/estimate", params={"per_day": 2, "views": "500,5000"}).json()
    assert body["estimate"] is True and body["videos_per_month"] == 60
    assert [r["median_views"] for r in body["rows"]] == [500, 5000]


def test_writer_uses_cerebras_and_falls_back_to_groq_after_429(monkeypatch):
    monkeypatch.setattr(settings, "cerebras_api_key", "test-cerebras")
    monkeypatch.setattr(settings, "groq_api_key", "test-groq")
    calls = []

    def handler(request):
        calls.append(str(request.url))
        if "cerebras" in str(request.url):
            return httpx.Response(429, json={"error": {"message": "rate limit"}})
        return httpx.Response(200, json={"choices": [{"message": {"content": "hello from groq"}}]})

    writer._TRANSPORT = httpx.MockTransport(handler)

    async def no_sleep(_seconds):
        return None

    content = asyncio.run(writer.complete([{"role": "user", "content": "hi"}], sleep=no_sleep))
    assert content == "hello from groq"
    assert len(calls) == 4  # initial Cerebras call + two 429 retries, then Groq fallback
    assert "cerebras" in calls[0] and "groq" in calls[-1]


def test_write_script_repairs_model_output(monkeypatch):
    monkeypatch.setattr(settings, "cerebras_api_key", "test-cerebras")
    script = make_video()
    script["BEATS"][0]["scene"] = "unknown_scene"
    content = json.dumps(script)

    def handler(request):
        return httpx.Response(200, json={"choices": [{"message": {"content": "```json\n" + content + "\n```"}}]})

    writer._TRANSPORT = httpx.MockTransport(handler)

    async def no_sleep(_seconds):
        return None

    video, _problems = asyncio.run(writer.write_script("money", "money truth", 1, 1, [], [], sleep=no_sleep))
    assert all(b["scene"] in SCENE_NAMES for b in video["BEATS"])
    assert video["TYPE"] == "money truth"
    assert 1 <= len(video["TITLE"]) <= 2
    assert 4 <= len(video["TAGS"]) <= 6
