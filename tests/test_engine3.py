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


class FakeSession:
    """Minimal async session so batch create can be tested without a database."""

    def __init__(self):
        self.added = []

    def add(self, obj):
        self.added.append(obj)

    async def commit(self):
        return None

    async def refresh(self, obj):
        from datetime import datetime, timezone
        from uuid import uuid4

        if getattr(obj, "id", None) is None:
            obj.id = uuid4()
        if getattr(obj, "created_at", None) is None:
            obj.created_at = datetime.now(timezone.utc)
        if getattr(obj, "updated_at", None) is None:
            obj.updated_at = obj.created_at


def batch_client(session):
    from app import engine2

    app = FastAPI()
    app.include_router(engine3_routes.router)

    async def allowed():
        return None

    async def fake_session():
        yield session

    app.dependency_overrides[require_app_token] = allowed
    app.dependency_overrides[get_session] = fake_session
    return TestClient(app), engine2


def test_create_batch_wakes_engine3_worker_workflow(monkeypatch):
    monkeypatch.setattr(settings, "cerebras_api_key", "test-cerebras")
    monkeypatch.setattr(settings, "github_engine2_token", "test-token")
    monkeypatch.setattr(settings, "github_engine2_repo", "owner/repo")
    monkeypatch.setattr(settings, "github_engine3_workflow", "engine3-worker.yml")
    monkeypatch.setattr(settings, "github_engine3_ref", "feature/engine2-generator-app")
    calls = []

    def handler(request):
        calls.append(request)
        if request.method == "POST" and request.url.path.endswith("/dispatches"):
            return httpx.Response(204)
        raise AssertionError(f"unexpected request {request.method} {request.url}")

    session = FakeSession()
    client, engine2 = batch_client(session)
    engine2._TRANSPORT = httpx.MockTransport(handler)
    try:
        response = client.post("/v1/engine3/batches", json={"count": 2})
    finally:
        engine2._TRANSPORT = None
    assert response.status_code == 202
    body = response.json()
    assert body["status"] == "queued"
    assert body["dispatch"] == {"started": True, "ref": "feature/engine2-generator-app"}
    assert len(calls) == 1
    assert calls[0].url.path == "/repos/owner/repo/actions/workflows/engine3-worker.yml/dispatches"
    assert calls[0].headers["authorization"] == "Bearer test-token"
    sent = json.loads(calls[0].content)
    assert sent == {"ref": "feature/engine2-generator-app", "inputs": {"batch_id": body["id"]}}


def test_create_batch_survives_missing_github_token(monkeypatch):
    monkeypatch.setattr(settings, "cerebras_api_key", "test-cerebras")
    monkeypatch.setattr(settings, "github_engine2_token", "")

    def handler(request):
        raise AssertionError("GitHub must not be called without a token")

    session = FakeSession()
    client, engine2 = batch_client(session)
    engine2._TRANSPORT = httpx.MockTransport(handler)
    try:
        response = client.post("/v1/engine3/batches", json={"count": 1})
    finally:
        engine2._TRANSPORT = None
    assert response.status_code == 202
    body = response.json()
    assert body["status"] == "queued"
    assert body["dispatch"]["started"] is False
    assert "GITHUB_ENGINE2_TOKEN" in body["dispatch"]["detail"]


def test_create_batch_survives_github_refusal(monkeypatch):
    monkeypatch.setattr(settings, "cerebras_api_key", "test-cerebras")
    monkeypatch.setattr(settings, "github_engine2_token", "test-token")

    def handler(request):
        return httpx.Response(403, json={"message": "Resource not accessible by integration"})

    session = FakeSession()
    client, engine2 = batch_client(session)
    engine2._TRANSPORT = httpx.MockTransport(handler)
    try:
        response = client.post("/v1/engine3/batches", json={"count": 1})
    finally:
        engine2._TRANSPORT = None
    assert response.status_code == 202
    body = response.json()
    assert body["status"] == "queued"
    assert body["dispatch"]["started"] is False
    assert "Actions read and write" in body["dispatch"]["detail"]


def test_engine3_worker_drains_queue_then_exits(monkeypatch):
    from app import worker as worker_module

    monkeypatch.setattr(worker_module, "API_URL", "https://api.example")
    monkeypatch.setattr(settings, "worker_token", "test-worker")
    claims = {"count": 0}

    def handler(request):
        assert request.url.path == "/v1/worker/engine3/claim"
        assert request.headers["X-Worker-Token"] == "test-worker"
        claims["count"] += 1
        if claims["count"] == 1:
            return httpx.Response(200, json={"id": "batch-1", "niche": "money", "count": 1})
        return httpx.Response(200, content=b"null")

    seen = []

    async def fake_process(api, batch):
        seen.append(batch["id"])
        return True

    monkeypatch.setattr(worker_module, "process_engine3_batch", fake_process)
    worker_module._TRANSPORT = httpx.MockTransport(handler)
    try:
        code = asyncio.run(worker_module.run_engine3_once())
    finally:
        worker_module._TRANSPORT = None
    assert code == 0
    assert seen == ["batch-1"]
    assert claims["count"] == 2


def test_engine3_worker_exits_non_zero_when_a_batch_fails(monkeypatch):
    from app import worker as worker_module

    monkeypatch.setattr(worker_module, "API_URL", "https://api.example")
    monkeypatch.setattr(settings, "worker_token", "test-worker")
    claims = {"count": 0}

    def handler(request):
        claims["count"] += 1
        if claims["count"] == 1:
            return httpx.Response(200, json={"id": "batch-bad", "niche": "money", "count": 1})
        return httpx.Response(200, content=b"null")

    async def fake_process(api, batch):
        return False

    monkeypatch.setattr(worker_module, "process_engine3_batch", fake_process)
    worker_module._TRANSPORT = httpx.MockTransport(handler)
    try:
        code = asyncio.run(worker_module.run_engine3_once())
    finally:
        worker_module._TRANSPORT = None
    assert code == 1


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
