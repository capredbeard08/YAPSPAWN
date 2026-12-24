import asyncio
import io
import json
import zipfile
from datetime import datetime, timedelta, timezone

import httpx
import pytest

pytest.importorskip("aiosqlite")

from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from app import engine2, engine2_generate as gen, engine2_queue as queue, engine2_tools as tools
from app.config import settings
from app.db import get_session
from app.models import Base, Engine2Job, Engine2Topic
from app.security import require_app_token

NARRATION = (
    "The river begins in the highlands of Guinea. It turns away from the sea and runs north toward the desert. "
    "Near the old city it makes a great bend, and finally it reaches the ocean through a delta of many channels."
)


def spec():
    return {
        "topic": "A test river", "narration": NARRATION,
        "scene_plan": {"duration": 20, "scenes": [
            {"narration_excerpt": "The river begins in the highlands of Guinea.", "focus": {"lon": -10.7, "lat": 9.1, "span": 24}, "title": "Born"},
            {"narration_excerpt": "It turns away from the sea and runs north toward the desert.", "focus": {"lon": -6, "lat": 12, "span": 40}, "title": "Away"},
            {"narration_excerpt": "finally it reaches the ocean through a delta of many channels", "focus": {"lon": 6.3, "lat": 5, "span": 13}, "title": "Delta"},
        ]},
    }


def fake_result(topic="A test river"):
    return {"topic": topic, "spec": spec(), "publish": {"title": f"{topic} title", "description": "Described.", "tags": ["river"]},
            "narration": NARRATION, "scenes": [], "warnings": []}


def now():
    return datetime.now(timezone.utc)


def iso(moment):
    return moment.strftime("%Y-%m-%dT%H:%M:%SZ")


@pytest.fixture
def env(monkeypatch, tmp_path):
    monkeypatch.setattr(settings, "github_engine2_token", "test-token")
    monkeypatch.setattr(settings, "github_engine2_repo", "owner/repo")
    monkeypatch.setattr(settings, "github_engine2_ref", "engine2-sync-fix")
    monkeypatch.setattr(settings, "engine2_cache_dir", str(tmp_path / "cache"))
    monkeypatch.setattr(settings, "engine2_tick_token", "pinger-secret")
    monkeypatch.setattr(settings, "engine2_watermark_text", "")

    async def no_sleep(_):
        return None

    monkeypatch.setattr(engine2, "_sleep", no_sleep)
    engine2._published.clear()
    engine2._locks.clear()
    engine2._TRANSPORT = None

    db = create_async_engine(f"sqlite+aiosqlite:///{tmp_path / 'queue.db'}", poolclass=NullPool)  # a fresh connection per event loop
    maker = async_sessionmaker(db, expire_on_commit=False)

    async def create():
        async with db.begin() as conn:
            await conn.run_sync(lambda c: Base.metadata.create_all(c, tables=[Engine2Job.__table__, Engine2Topic.__table__]))

    asyncio.run(create())

    app = FastAPI()
    app.include_router(queue.router)
    app.include_router(queue.external)
    app.include_router(tools.router)

    async def allowed():
        return None

    async def session_dep():
        async with maker() as session:
            yield session

    app.dependency_overrides[require_app_token] = allowed
    app.dependency_overrides[get_session] = session_dep
    yield {"client": TestClient(app), "maker": maker}
    engine2._TRANSPORT = None
    tools._YT_TRANSPORT = None
    gen._GROQ_TRANSPORT = None
    tools._last_visibility_test = None


def run(env, coro_fn):
    async def inner():
        async with env["maker"]() as session:
            return await coro_fn(session)

    return asyncio.run(inner())


def add_job(env, status="queued", **fields):
    async def go(session):
        job = Engine2Job(id=fields.pop("id", "job" + str(abs(hash(str(fields) + status)) % 10**6)), topic="A test river", status=status,
                         spec_json=json.dumps(spec()), publish_json=json.dumps({"title": "Title", "description": "D", "tags": ["a"]}), **fields)
        session.add(job)
        await session.commit()
        return job.id

    return run(env, go)


def job_state(env, job_id):
    async def go(session):
        job = await session.get(Engine2Job, job_id)
        return {c.name: getattr(job, c.name) for c in Engine2Job.__table__.columns}

    return run(env, go)


def github(handler):
    engine2._TRANSPORT = httpx.MockTransport(handler)


# --- drafts, approval and scheduling ---------------------------------------------------

def test_drafts_can_be_listed_swapped_skipped_and_approved(env, monkeypatch):
    topics = iter(["Alpha", "Beta", "Gamma"])

    async def fake_generate(session, requested):
        return fake_result(requested or next(topics))

    monkeypatch.setattr(queue, "generate", fake_generate)
    client = env["client"]
    first = client.post("/v1/engine2/queue/draft", json={}).json()
    assert first["status"] == "draft" and first["topic"] == "Alpha" and first["narration"] == NARRATION
    second = client.post("/v1/engine2/queue/draft", json={"topic": "Typed topic"}).json()
    assert second["topic"] == "Typed topic"
    swapped = client.post(f"/v1/engine2/queue/{first['id']}/swap", json={}).json()
    assert swapped["topic"] == "Beta" and swapped["id"] == first["id"]
    assert client.post(f"/v1/engine2/queue/{second['id']}/skip").json()["status"] == "skipped"
    approved = client.post(f"/v1/engine2/queue/{first['id']}/approve", json={"release": "private"}).json()
    assert approved["status"] == "queued" and approved["privacy"] == "private"
    assert client.post(f"/v1/engine2/queue/{first['id']}/swap", json={}).status_code == 409  # only drafts can be swapped
    listing = client.get("/v1/engine2/queue").json()
    assert {j["status"] for j in listing} == {"queued", "skipped"}


def test_approve_all_spaces_scheduled_releases(env):
    ids = [add_job(env, "draft", id=f"d{i}") for i in range(3)]
    start = now() + timedelta(days=1)
    result = env["client"].post("/v1/engine2/queue/approve-all", json={"release": "scheduled", "per_day": 2, "start_at": iso(start)}).json()
    assert result == {"approved": 3}
    times = sorted(job_state(env, i)["publish_at"] for i in ids)
    times = [t.replace(tzinfo=timezone.utc) if t.tzinfo is None else t for t in times]
    assert times[1] - times[0] == timedelta(hours=12) and times[2] - times[1] == timedelta(hours=12)
    assert all(job_state(env, i)["status"] == "queued" and job_state(env, i)["privacy"] == "scheduled" for i in ids)


def test_scheduled_release_needs_a_time_and_bad_values_are_rejected(env):
    job = add_job(env, "draft", id="x1")
    client = env["client"]
    assert client.post(f"/v1/engine2/queue/{job}/approve", json={"release": "scheduled"}).status_code == 422
    assert client.post(f"/v1/engine2/queue/{job}/approve", json={"release": "everyone"}).status_code == 422
    assert client.post("/v1/engine2/queue/approve-all", json={"per_day": 9}).status_code == 422


# --- the tick ----------------------------------------------------------------------------

def render_handler(state, runs=None, run_conclusion="success", run_status="completed"):
    def handler(request):
        path = request.url.path
        if request.method == "POST" and path.endswith("/dispatches"):
            state["dispatched"] = json.loads(request.content)
            return httpx.Response(204)
        if path.endswith("/workflows/engine2-render.yml/runs"):
            created = state.get("dispatched") and [{"id": 501, "status": "queued", "created_at": iso(now())}]
            return httpx.Response(200, json={"workflow_runs": runs if runs is not None else (created or [])})
        if "/actions/runs/" in path:
            return httpx.Response(200, json={"id": 501, "status": run_status, "conclusion": run_conclusion})
        raise AssertionError(f"unexpected {request.method} {request.url}")

    return handler


def test_tick_starts_the_earliest_eligible_film_and_waits_for_far_future_ones(env):
    far = add_job(env, "queued", id="far", privacy="scheduled", publish_at=now() + timedelta(days=5), created_at=now() - timedelta(hours=3))
    soon = add_job(env, "queued", id="soon", privacy="scheduled", publish_at=now() + timedelta(hours=6), created_at=now() - timedelta(hours=2))
    state = {}
    github(render_handler(state))
    report = run(env, queue.tick)
    assert report["started"] == soon
    assert job_state(env, soon)["status"] == "rendering" and job_state(env, soon)["run_id"] == 501
    assert job_state(env, far)["status"] == "queued"  # more than a day before release
    sent = json.loads(state["dispatched"]["inputs"]["film_spec_json"])
    assert sent["narration"] == NARRATION and state["dispatched"]["ref"] == "engine2-sync-fix"


def test_only_one_render_at_a_time(env):
    add_job(env, "rendering", id="busy", run_id=501, updated_at=now())
    waiting = add_job(env, "queued", id="wait")
    github(render_handler({}, run_status="in_progress", run_conclusion=None))
    report = run(env, queue.tick)
    assert report["started"] is None and job_state(env, waiting)["status"] == "queued"


def test_a_manual_render_blocks_the_queue_instead_of_cancelling_it(env):
    waiting = add_job(env, "queued", id="wait2")
    github(render_handler({}, runs=[{"id": 9, "status": "in_progress", "created_at": iso(now())}]))
    report = run(env, queue.tick)
    assert report["started"] is None and "another render" in " ".join(report["notes"]).lower()
    assert job_state(env, waiting)["status"] == "queued"


def stub_upload(monkeypatch, privacy="private", fail=False):
    calls = []

    async def creds(session, channel_id):
        return "creds"

    async def video(run_id):
        return "/tmp/video.mp4"

    def upload(credentials, path, metadata):
        calls.append(metadata)
        if fail:
            raise RuntimeError("quota")
        return {"video_id": "vid123", "url": "https://www.youtube.com/watch?v=vid123", "privacy_status": privacy}

    monkeypatch.setattr(engine2, "_load_credentials", creds)
    monkeypatch.setattr(engine2, "_ensure_video", video)
    monkeypatch.setattr(engine2, "upload_video", upload)
    return calls


def test_finished_render_is_uploaded_with_youtubes_own_scheduled_release(env, monkeypatch):
    calls = stub_upload(monkeypatch)
    release = now() + timedelta(hours=8)
    job = add_job(env, "rendering", id="r1", run_id=501, privacy="scheduled", publish_at=release, updated_at=now())
    github(render_handler({}))
    report = run(env, queue.tick)
    state = job_state(env, job)
    assert report["published"] == [job] and state["status"] == "published"
    assert state["video_id"] == "vid123" and state["applied_privacy"] == "private"
    assert calls[0]["publish_at"] == iso(release) and "privacy_status" not in calls[0]
    assert calls[0]["title"] == "Title" and calls[0]["category_id"] == "27"


def test_immediate_release_uses_the_chosen_visibility(env, monkeypatch):
    calls = stub_upload(monkeypatch, privacy="unlisted")
    job = add_job(env, "rendered", id="r2", run_id=777, privacy="unlisted")
    github(render_handler({}, runs=[]))
    run(env, queue.tick)
    assert calls[0]["privacy_status"] == "unlisted" and "publish_at" not in calls[0]
    assert job_state(env, job)["status"] == "published"


def test_a_scheduled_time_already_in_the_past_is_pushed_forward(env, monkeypatch):
    calls = stub_upload(monkeypatch)
    add_job(env, "rendered", id="r3", run_id=778, privacy="scheduled", publish_at=now() - timedelta(hours=1))
    github(render_handler({}, runs=[]))
    run(env, queue.tick)
    assert datetime.strptime(calls[0]["publish_at"], "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc) > now()


def test_failed_render_is_retried_once_then_marked_failed(env):
    job = add_job(env, "rendering", id="r4", run_id=501, updated_at=now())
    github(render_handler({}, runs=[{"id": 1, "status": "in_progress", "created_at": iso(now())}], run_conclusion="failure"))
    run(env, queue.tick)
    state = job_state(env, job)
    assert state["status"] == "queued" and state["attempts"] == 1 and "failure" in state["error"]
    async def again(session):
        row = await session.get(Engine2Job, job)
        row.status, row.run_id, row.updated_at = "rendering", 501, now()
        await session.commit()
        return await queue.tick(session)
    run(env, again)
    assert job_state(env, job)["status"] == "failed"


def test_failed_upload_keeps_the_video_and_is_tried_again(env, monkeypatch):
    stub_upload(monkeypatch, fail=True)
    job = add_job(env, "rendered", id="r5", run_id=779)
    github(render_handler({}, runs=[]))
    run(env, queue.tick)
    assert job_state(env, job)["status"] == "rendered" and "YouTube" in job_state(env, job)["error"]
    run(env, queue.tick)
    assert job_state(env, job)["status"] == "failed"


def test_a_render_is_never_uploaded_twice(env, monkeypatch):
    calls = stub_upload(monkeypatch)
    engine2._published[780] = {"video_id": "old", "url": "https://www.youtube.com/watch?v=old", "privacy_status": "private"}
    job = add_job(env, "rendered", id="r6", run_id=780)
    github(render_handler({}, runs=[]))
    run(env, queue.tick)
    assert calls == [] and job_state(env, job)["video_id"] == "old"


def test_external_tick_requires_its_secret_token(env):
    client = env["client"]
    assert client.post("/v1/engine2/queue/tick-external").status_code == 401
    assert client.post("/v1/engine2/queue/tick-external", headers={"X-Tick-Token": "wrong"}).status_code == 401
    github(render_handler({}, runs=[]))
    assert client.post("/v1/engine2/queue/tick-external", headers={"X-Tick-Token": "pinger-secret"}).status_code == 200


# --- subtitles and watermark --------------------------------------------------------------

def test_subtitles_follow_the_measured_word_timing():
    words = [{"word": w, "start": i * 0.4, "end": i * 0.4 + 0.35} for i, w in enumerate("The river begins in the highlands of Guinea and runs away".split())]
    srt = engine2.build_srt({"words": words})
    blocks = srt.strip().split("\n\n")
    assert blocks[0].startswith("1\n00:00:00,000 --> ") and "The river begins in the highlands" in blocks[0]
    assert len(blocks) == 2 and blocks[1].startswith("2\n")
    assert engine2.build_srt({"words": []}) == ""


def test_subtitles_endpoint_reads_the_render_download(env):
    archive = io.BytesIO()
    timing = {"words": [{"word": "Hello", "start": 0.0, "end": 0.4}, {"word": "world", "start": 0.4, "end": 0.9}]}
    with zipfile.ZipFile(archive, "w") as z:
        z.writestr("engine2-final.mp4", b"video")
        z.writestr("caption-timing.json", json.dumps(timing))

    def handler(request):
        path = request.url.path
        if path.endswith("/zip"):
            return httpx.Response(200, content=archive.getvalue())
        if path.endswith("/artifacts"):
            return httpx.Response(200, json={"artifacts": [{"id": 4, "name": "engine2-final-video", "expired": False}]})
        return httpx.Response(200, json={"id": 9, "status": "completed", "conclusion": "success"})

    github(handler)
    app = FastAPI()
    app.include_router(engine2.router)
    app.dependency_overrides[require_app_token] = lambda: None
    response = TestClient(app).get("/v1/engine2/runs/9/subtitles")
    assert response.status_code == 200 and "Hello world" in response.text and "00:00:00,000 --> " in response.text


def test_watermark_is_added_only_when_configured_and_never_overrides(monkeypatch):
    plain = spec()
    engine2.apply_watermark(plain)
    assert "watermark" not in plain["scene_plan"]
    monkeypatch.setattr(settings, "engine2_watermark_text", "@MyChannel")
    monkeypatch.setattr(settings, "engine2_watermark_opacity", 5.0)
    monkeypatch.setattr(settings, "engine2_watermark_position", "nowhere")
    marked = spec()
    engine2.apply_watermark(marked)
    assert marked["scene_plan"]["watermark"] == {"text": "@MyChannel", "opacity": 0.6, "position": "top-left"}
    own = spec()
    own["scene_plan"]["watermark"] = {"text": "mine"}
    engine2.apply_watermark(own)
    assert own["scene_plan"]["watermark"] == {"text": "mine"}
    assert '"watermark"' in engine2.validate_spec(spec())  # sent to the renderer


# --- keyword scout and visibility check --------------------------------------------------------

def yt_handler(quota=False):
    def handler(request):
        if request.url.path.endswith("/search"):
            if quota:
                return httpx.Response(403, json={"error": {"errors": [{"reason": "quotaExceeded"}]}})
            return httpx.Response(200, json={"items": [{"id": {"videoId": "a"}}, {"id": {"videoId": "b"}}]})
        return httpx.Response(200, json={"items": [
            {"snippet": {"title": "Why the Niger turns away", "channelTitle": "X", "tags": ["rivers", "africa", "geography"]}, "statistics": {"viewCount": "90000"}},
            {"snippet": {"title": "The strangest river", "channelTitle": "Y", "tags": ["rivers", "geography"]}, "statistics": {"viewCount": "12000"}},
        ]})

    return handler


def groq_reply(content):
    gen._GROQ_TRANSPORT = httpx.MockTransport(lambda request: httpx.Response(200, json={"choices": [{"message": {"content": json.dumps(content)}}]}))


def test_scout_returns_title_options_grounded_in_popular_videos(env, monkeypatch):
    monkeypatch.setattr(settings, "youtube_api_key", "yt-key")
    monkeypatch.setattr(settings, "groq_api_key", "gsk_test")
    tools._YT_TRANSPORT = httpx.MockTransport(yt_handler())
    groq_reply({"titles": ["The river that runs from the sea", "Why this river turns away", "A river that flows backwards from the coast", "short"],
                "hashtags": ["Rivers", "Geography"], "tags": ["river", "africa"]})
    body = env["client"].post("/v1/engine2/scout", json={"topic": "Niger River", "narration": NARRATION}).json()
    assert body["options"]["titles"][0] == "The river that runs from the sea" and "short" not in body["options"]["titles"]
    assert body["options"]["hashtags"] == ["#Rivers", "#Geography"]
    assert body["reference"]["videos"][0]["views"] == 90000 and body["reference"]["common_tags"] == ["rivers", "geography"]
    assert "not rules" in body["note"]


def test_scout_explains_missing_key_and_used_up_quota(env, monkeypatch):
    monkeypatch.setattr(settings, "youtube_api_key", "")
    assert env["client"].post("/v1/engine2/scout", json={"topic": "x"}).status_code == 424
    monkeypatch.setattr(settings, "youtube_api_key", "yt-key")
    tools._YT_TRANSPORT = httpx.MockTransport(yt_handler(quota=True))
    response = env["client"].post("/v1/engine2/scout", json={"topic": "x"})
    assert response.status_code == 429 and "tomorrow" in response.json()["detail"]


@pytest.mark.parametrize("applied,allowed", [("unlisted", True), ("private", False)])
def test_visibility_check_reports_whether_public_uploads_are_allowed(env, monkeypatch, applied, allowed):
    uploaded = {}

    async def creds(session, channel_id):
        return "creds"

    def upload(credentials, path, metadata):
        uploaded.update(metadata)
        return {"video_id": "t1", "url": "https://www.youtube.com/watch?v=t1", "privacy_status": applied}

    monkeypatch.setattr(engine2, "_load_credentials", creds)
    monkeypatch.setattr(engine2, "upload_video", upload)
    body = env["client"].post("/v1/engine2/upload-test", json={}).json()
    assert body["public_uploads_allowed"] is allowed and body["applied"] == applied
    assert uploaded["privacy_status"] == "unlisted" and "safe to delete" in uploaded["title"]
    assert ("audit" in body["message"]) is (not allowed)
    assert env["client"].post("/v1/engine2/upload-test", json={}).status_code == 429  # throttled


# --- the saved YouTube connection ----------------------------------------------------------

class _Conn:
    encrypted_credentials = "x"


class _Session:
    def __init__(self):
        self.rolled_back = 0

    async def scalar(self, query):
        return _Conn()

    async def commit(self):
        return None

    async def rollback(self):
        self.rolled_back += 1


def test_expired_connection_gets_a_clear_non_retryable_message(monkeypatch):
    from fastapi import HTTPException
    from google.auth.exceptions import RefreshError

    class Expired:
        expired, refresh_token = True, "r"

        def refresh(self, request):
            raise RefreshError("invalid_grant: Token has been expired or revoked.")

    monkeypatch.setattr(engine2, "decrypt_credentials", lambda value: Expired())
    with pytest.raises(HTTPException) as caught:
        asyncio.run(engine2._load_credentials(_Session(), None))
    assert caught.value.status_code == 409 and "expired or been revoked" in caught.value.detail and "Testing" in caught.value.detail


def test_other_connection_problems_are_reported_with_their_type(monkeypatch):
    from fastapi import HTTPException

    def broken(value):
        raise ValueError("bad key")

    monkeypatch.setattr(engine2, "decrypt_credentials", broken)
    with pytest.raises(HTTPException) as caught:
        asyncio.run(engine2._load_credentials(_Session(), None))
    assert caught.value.status_code == 424 and "ValueError" in caught.value.detail
