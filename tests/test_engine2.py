import io
import json
import zipfile
from datetime import datetime, timezone

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app import engine2
from app.config import settings
from app.db import get_session
from app.security import require_app_token

NARRATION = (
    "The river begins in the highlands of Guinea. It turns away from the sea and runs north toward the desert. "
    "Near the old city it makes a great bend, and finally it reaches the ocean through a delta of many channels."
)


def make_spec(**overrides):
    spec = {
        "topic": "A test river",
        "narration": NARRATION,
        "publish": {"title": "App-only title", "description": "App-only", "tags": ["river"]},
        "scene_plan": {
            "duration": 20,
            "scenes": [
                {"narration_excerpt": "The river begins in the highlands of Guinea.", "focus": {"lon": -10.7, "lat": 9.1, "span": 24}},
                {"narration_excerpt": "It turns away from the sea and runs north toward the desert.", "focus": {"lon": -6, "lat": 12, "span": 40}},
                {"narration_excerpt": "finally it reaches the ocean through a delta of many channels", "focus": {"lon": 6.3, "lat": 5, "span": 13}},
            ],
        },
    }
    spec.update(overrides)
    return spec


def now_iso():
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


@pytest.fixture
def api(monkeypatch, tmp_path):
    monkeypatch.setattr(settings, "github_engine2_token", "test-token")
    monkeypatch.setattr(settings, "github_engine2_repo", "owner/repo")
    monkeypatch.setattr(settings, "github_engine2_ref", "engine2-sync-fix")
    monkeypatch.setattr(settings, "github_engine2_workflow", "engine2-render.yml")
    monkeypatch.setattr(settings, "engine2_cache_dir", str(tmp_path / "cache"))

    async def no_sleep(_seconds):
        return None

    monkeypatch.setattr(engine2, "_sleep", no_sleep)
    engine2._published.clear()
    engine2._publishing.clear()
    engine2._locks.clear()

    app = FastAPI()
    app.include_router(engine2.router)

    async def allowed():
        return None

    async def no_session():
        yield None

    app.dependency_overrides[require_app_token] = allowed
    app.dependency_overrides[get_session] = no_session
    yield TestClient(app)
    engine2._TRANSPORT = None


def github(handler):
    engine2._TRANSPORT = httpx.MockTransport(handler)


def test_missing_token_is_reported_clearly(api, monkeypatch):
    monkeypatch.setattr(settings, "github_engine2_token", "")
    response = api.get("/v1/engine2/runs")
    assert response.status_code == 424
    assert "GITHUB_ENGINE2_TOKEN" in response.json()["detail"]


def test_bad_excerpt_is_rejected_before_any_github_call(api):
    def handler(request):
        raise AssertionError("GitHub must not be called for an invalid spec")

    github(handler)
    spec = make_spec()
    spec["scene_plan"]["scenes"][1]["narration_excerpt"] = "It turns toward the mountains"
    response = api.post("/v1/engine2/render", json={"spec": spec})
    assert response.status_code == 422
    assert "Scene 2" in response.json()["detail"]


def test_scenes_must_follow_narration_order(api):
    github(lambda request: (_ for _ in ()).throw(AssertionError("no GitHub call expected")))
    spec = make_spec()
    spec["scene_plan"]["scenes"].reverse()
    response = api.post("/v1/engine2/render", json={"spec": spec})
    assert response.status_code == 422


def test_render_dispatches_compact_spec_without_publish_block(api):
    state = {"dispatched": None}

    def handler(request):
        path = request.url.path
        if request.method == "POST" and path.endswith("/dispatches"):
            state["dispatched"] = json.loads(request.content)
            return httpx.Response(204)
        if request.method == "GET" and path.endswith("/runs"):
            runs = [{"id": 77, "status": "queued", "created_at": now_iso()}] if state["dispatched"] else []
            return httpx.Response(200, json={"workflow_runs": runs})
        raise AssertionError(f"unexpected request {request.method} {request.url}")

    github(handler)
    response = api.post("/v1/engine2/render", json={"spec": make_spec()})
    assert response.status_code == 200
    assert response.json() == {"started": True, "run_id": 77, "ref": "engine2-sync-fix"}
    sent = state["dispatched"]
    assert sent["ref"] == "engine2-sync-fix"
    film_spec = json.loads(sent["inputs"]["film_spec_json"])
    assert "publish" not in film_spec and film_spec["topic"] == "A test river"
    assert ": " not in sent["inputs"]["film_spec_json"]  # compact JSON


def test_running_render_is_not_replaced_without_consent(api):
    posted = []

    def handler(request):
        if request.method == "POST":
            posted.append(request)
            return httpx.Response(204)
        return httpx.Response(200, json={"workflow_runs": [{"id": 5, "status": "in_progress", "created_at": now_iso()}]})

    github(handler)
    first = api.post("/v1/engine2/render", json={"spec": make_spec()}).json()
    assert first["started"] is False and first["active_run_id"] == 5 and not posted
    second = api.post("/v1/engine2/render", json={"spec": make_spec(), "replace": True}).json()
    assert second["started"] is True and len(posted) == 1


def test_github_refusal_becomes_a_clear_error(api):
    def handler(request):
        if request.method == "POST":
            return httpx.Response(403, json={"message": "Resource not accessible"})
        return httpx.Response(200, json={"workflow_runs": []})

    github(handler)
    response = api.post("/v1/engine2/render", json={"spec": make_spec()})
    assert response.status_code == 424
    assert "Actions read and write" in response.json()["detail"]


def test_run_status_reports_progress_and_failed_step(api):
    def handler(request):
        if request.url.path.endswith("/jobs"):
            return httpx.Response(200, json={"jobs": [{"steps": [
                {"name": "Set up job", "status": "completed", "conclusion": "success"},
                {"name": "Install FFmpeg and SoX", "status": "completed", "conclusion": "success"},
                {"name": "Generate documentary narration", "status": "in_progress", "conclusion": None},
                {"name": "Render Engine 2 visuals", "status": "queued", "conclusion": None},
                {"name": "Post Run actions/checkout@v4", "status": "queued", "conclusion": None},
            ]}]})
        return httpx.Response(200, json={"id": 9, "status": "in_progress", "conclusion": None, "created_at": now_iso(), "head_branch": "engine2-sync-fix"})

    github(handler)
    body = api.get("/v1/engine2/runs/9").json()
    assert body["total_steps"] == 3 and body["done_steps"] == 1
    assert body["current_step"] == "Generate documentary narration"
    assert body["failed_step"] is None and body["progress"] == pytest.approx(0.333, abs=0.001)


def zip_with_video(payload: bytes) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr("frame-001.png", b"png")
        archive.writestr("caption-timing.json", "{}")
        archive.writestr("engine2-final.mp4", payload)
    return buffer.getvalue()


def artifact_handler(video: bytes, seen):
    archive = zip_with_video(video)

    def handler(request):
        seen.append(request)
        path = request.url.path
        if request.url.host == "blob.example":
            return httpx.Response(200, content=archive)
        if path.endswith("/zip"):
            return httpx.Response(302, headers={"location": "https://blob.example/artifact.zip"})
        if path.endswith("/artifacts"):
            return httpx.Response(200, json={"artifacts": [{"id": 42, "name": "engine2-final-video", "expired": False}]})
        return httpx.Response(200, json={"id": 9, "status": "completed", "conclusion": "success"})

    return handler


def test_video_is_downloaded_once_cached_and_range_requests_work(api):
    seen = []
    video = bytes(range(256)) * 40
    github(artifact_handler(video, seen))
    assert api.post("/v1/engine2/runs/9/prepare").json()["size_bytes"] == len(video)
    downloads = [r for r in seen if r.url.path.endswith("/zip")]
    assert len(downloads) == 1
    blob_request = next(r for r in seen if r.url.host == "blob.example")
    assert "authorization" not in blob_request.headers  # the GitHub token must not follow the redirect
    full = api.get("/v1/engine2/runs/9/video")
    assert full.status_code == 200 and full.content == video
    partial = api.get("/v1/engine2/runs/9/video", headers={"Range": "bytes=0-99"})
    assert partial.status_code == 206 and partial.content == video[:100]
    assert len([r for r in seen if r.url.path.endswith("/zip")]) == 1  # served from cache


def test_unfinished_render_has_no_video(api):
    github(lambda request: httpx.Response(200, json={"id": 9, "status": "in_progress", "conclusion": None}))
    assert api.post("/v1/engine2/runs/9/prepare").status_code == 409


def test_expired_artifact_is_explained(api):
    def handler(request):
        if request.url.path.endswith("/artifacts"):
            return httpx.Response(200, json={"artifacts": [{"id": 1, "name": "engine2-final-video", "expired": True}]})
        return httpx.Response(200, json={"id": 9, "status": "completed", "conclusion": "success"})

    github(handler)
    response = api.post("/v1/engine2/runs/9/prepare")
    assert response.status_code == 404 and "7 days" in response.json()["detail"]


def test_publish_uploads_once_and_blocks_duplicates(api, monkeypatch, tmp_path):
    video = tmp_path / "engine2-final.mp4"
    video.write_bytes(b"video")
    uploads = []

    async def fake_credentials(session, channel_id):
        return "credentials"

    async def fake_video(run_id):
        return video

    def fake_upload(credentials, file_path, metadata):
        uploads.append((credentials, file_path, metadata))
        return {"video_id": "abc123", "url": "https://www.youtube.com/watch?v=abc123", "privacy_status": "private"}

    monkeypatch.setattr(engine2, "_load_credentials", fake_credentials)
    monkeypatch.setattr(engine2, "_ensure_video", fake_video)
    monkeypatch.setattr(engine2, "upload_video", fake_upload)

    body = {"title": " The River Niger ", "description": "About a river", "tags": ["river", " ", "Africa"]}
    first = api.post("/v1/engine2/runs/9/publish", json=body).json()
    assert first["video_id"] == "abc123" and first["already_published"] is False
    _, path, metadata = uploads[0]
    assert metadata["title"] == "The River Niger" and metadata["tags"] == ["river", "Africa"]
    assert metadata["privacy_status"] == "private"  # safe default
    again = api.post("/v1/engine2/runs/9/publish", json=body).json()
    assert again["already_published"] is True and len(uploads) == 1


def test_publish_validates_input(api):
    assert api.post("/v1/engine2/runs/9/publish", json={"title": "  "}).status_code == 422
    assert api.post("/v1/engine2/runs/9/publish", json={"title": "x", "privacy_status": "everyone"}).status_code == 422
