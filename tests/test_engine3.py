import asyncio
import io
import json
import zipfile
from pathlib import Path
from uuid import uuid4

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


def test_missing_writer_keys_are_a_clear_plain_error(client, monkeypatch):
    monkeypatch.setattr(settings, "gemini_api_key", "")
    monkeypatch.setattr(settings, "cerebras_api_key", "")
    response = client.post("/v1/engine3/batches", json={"count": 3})
    assert response.status_code == 424
    assert response.json()["detail"] == "Stick studio writer key is missing (GEMINI_API_KEY or CEREBRAS_API_KEY)"


def test_create_batch_accepts_gemini_key_without_cerebras(client, monkeypatch):
    monkeypatch.setattr(settings, "gemini_api_key", "test-gemini")
    monkeypatch.setattr(settings, "cerebras_api_key", "")
    monkeypatch.setattr(settings, "github_engine2_token", "")
    session = FakeSession()
    batch_tester, engine2_mod = batch_client(session)
    engine2_mod._TRANSPORT = httpx.MockTransport(lambda request: (_ for _ in ()).throw(AssertionError("no call")))
    try:
        response = batch_tester.post("/v1/engine3/batches", json={"count": 1})
    finally:
        engine2_mod._TRANSPORT = None
    assert response.status_code == 202


def test_status_reports_gemini_writer(client, monkeypatch):
    monkeypatch.setattr(settings, "gemini_api_key", "test-gemini")
    monkeypatch.setattr(settings, "cerebras_api_key", "")
    monkeypatch.setattr(settings, "gemini_model", "gemini-helium")
    body = client.get("/v1/engine3/status").json()
    assert body["writer_ready"] is True
    assert body["gemini_writer"] is True
    assert body["writer_model"] == "gemini-helium"


def test_estimate_endpoint(client):
    body = client.get("/v1/engine3/estimate", params={"per_day": 2, "views": "500,5000"}).json()
    assert body["estimate"] is True and body["videos_per_month"] == 60
    assert [r["median_views"] for r in body["rows"]] == [500, 5000]


def test_writer_uses_cerebras_and_falls_back_to_groq_after_429(monkeypatch):
    monkeypatch.setattr(settings, "gemini_api_key", "")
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
    monkeypatch.setattr(settings, "gemini_api_key", "")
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


# --- GitHub artifact path -----------------------------------------------------

class FakeVideo:
    def __init__(self, **over):
        self.id = over.get("id", uuid4())
        self.status = over.get("status", "ready")
        self.storage_key = over.get("storage_key")
        self.output_url = over.get("output_url")
        self.youtube = {}


class VideoSession:
    def __init__(self, video):
        self.video = video

    async def get(self, _model, _key):
        return self.video

    async def commit(self):
        return None


def artifact_client(video, monkeypatch, tmp_path):
    from app import engine2

    monkeypatch.setattr(settings, "github_engine2_token", "test-token")
    monkeypatch.setattr(settings, "github_engine2_repo", "owner/repo")
    monkeypatch.setattr(settings, "engine3_cache_dir", str(tmp_path / "engine3-cache"))
    engine3_routes._artifact_locks.clear()
    app = FastAPI()
    app.include_router(engine3_routes.router)

    async def allowed():
        return None

    async def fake_session():
        yield VideoSession(video)

    app.dependency_overrides[require_app_token] = allowed
    app.dependency_overrides[get_session] = fake_session
    return TestClient(app), engine2


def zip_with_engine3_video(batch_id, slug, payload):
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr(f"engine3-artifacts/{batch_id}/other-video.mp4", b"other")
        archive.writestr(f"engine3-artifacts/{batch_id}/{slug}.mp4", payload)
    return buffer.getvalue()


def artifact_video(url, slug="money-habits", batch_id="batch-1"):
    return FakeVideo(output_url=f"github-artifact://555/{batch_id}/{slug}.mp4")


def test_engine3_video_is_served_from_github_artifact_and_cached(monkeypatch, tmp_path):
    payload = bytes(range(256)) * 40
    video = artifact_video(None)
    client, engine2 = artifact_client(video, monkeypatch, tmp_path)
    archive = zip_with_engine3_video("batch-1", "money-habits", payload)
    seen = []

    def handler(request):
        seen.append(request)
        path = request.url.path
        if request.url.host == "blob.example":
            return httpx.Response(200, content=archive)
        if path.endswith("/zip"):
            return httpx.Response(302, headers={"location": "https://blob.example/artifact.zip"})
        if path.endswith("/artifacts"):
            return httpx.Response(200, json={"artifacts": [{"id": 42, "name": "engine3-videos", "expired": False}]})
        raise AssertionError(f"unexpected request {request.method} {request.url}")

    engine2._TRANSPORT = httpx.MockTransport(handler)
    try:
        first = client.get(f"/v1/engine3/videos/{video.id}/video")
        second = client.get(f"/v1/engine3/videos/{video.id}/video")
    finally:
        engine2._TRANSPORT = None
    assert first.status_code == 200 and first.content == payload
    assert second.status_code == 200 and second.content == payload
    assert [r for r in seen if r.url.path.endswith("/zip")].__len__() == 1  # served from cache
    blob_request = next(r for r in seen if r.url.host == "blob.example")
    assert "authorization" not in blob_request.headers  # the GitHub token must not follow the redirect
    assert any(r.url.path == "/repos/owner/repo/actions/runs/555/artifacts" for r in seen)


def test_engine3_expired_artifact_is_explained(monkeypatch, tmp_path):
    video = artifact_video(None)
    client, engine2 = artifact_client(video, monkeypatch, tmp_path)

    def handler(request):
        if request.url.path.endswith("/artifacts"):
            return httpx.Response(200, json={"artifacts": [{"id": 1, "name": "engine3-videos", "expired": True}]})
        raise AssertionError(f"unexpected request {request.url}")

    engine2._TRANSPORT = httpx.MockTransport(handler)
    try:
        response = client.get(f"/v1/engine3/videos/{video.id}/video")
    finally:
        engine2._TRANSPORT = None
    assert response.status_code == 404 and "90 days" in response.json()["detail"]


def test_engine3_missing_artifact_on_finished_run_is_404(monkeypatch, tmp_path):
    video = artifact_video(None)
    client, engine2 = artifact_client(video, monkeypatch, tmp_path)

    def handler(request):
        if request.url.path.endswith("/artifacts"):
            return httpx.Response(200, json={"artifacts": []})
        if request.url.path.endswith("/runs/555"):
            return httpx.Response(200, json={"id": 555, "status": "completed", "conclusion": "success"})
        raise AssertionError(f"unexpected request {request.url}")

    engine2._TRANSPORT = httpx.MockTransport(handler)
    try:
        response = client.get(f"/v1/engine3/videos/{video.id}/video")
    finally:
        engine2._TRANSPORT = None
    assert response.status_code == 404 and "90 days" in response.json()["detail"]


def test_engine3_missing_artifact_while_run_still_going_is_retryable(monkeypatch, tmp_path):
    video = artifact_video(None)
    client, engine2 = artifact_client(video, monkeypatch, tmp_path)

    def handler(request):
        if request.url.path.endswith("/artifacts"):
            return httpx.Response(200, json={"artifacts": []})
        if request.url.path.endswith("/runs/555"):
            return httpx.Response(200, json={"id": 555, "status": "in_progress", "conclusion": None})
        raise AssertionError(f"unexpected request {request.url}")

    engine2._TRANSPORT = httpx.MockTransport(handler)
    try:
        response = client.get(f"/v1/engine3/videos/{video.id}/video")
    finally:
        engine2._TRANSPORT = None
    assert response.status_code == 409 and "Try again" in response.json()["detail"]


def test_engine3_publish_downloads_from_artifact(monkeypatch, tmp_path):
    from app import engine3_routes as routes

    payload = b"artifact-video"
    video = artifact_video(None)
    client, engine2 = artifact_client(video, monkeypatch, tmp_path)
    archive = zip_with_engine3_video("batch-1", "money-habits", payload)
    uploads = []

    def handler(request):
        if request.url.host == "blob.example":
            return httpx.Response(200, content=archive)
        if request.url.path.endswith("/zip"):
            return httpx.Response(302, headers={"location": "https://blob.example/artifact.zip"})
        if request.url.path.endswith("/artifacts"):
            return httpx.Response(200, json={"artifacts": [{"id": 42, "name": "engine3-videos", "expired": False}]})
        raise AssertionError(f"unexpected request {request.url}")

    async def fake_credentials(_session, _channel_id):
        return "credentials"

    def fake_upload(credentials, file_path, metadata):
        uploads.append((Path(file_path).read_bytes(), metadata))
        return {"video_id": "abc123", "url": "https://www.youtube.com/watch?v=abc123"}

    monkeypatch.setattr(routes, "_load_credentials", fake_credentials)
    monkeypatch.setattr(routes, "upload_video", fake_upload)
    engine2._TRANSPORT = httpx.MockTransport(handler)
    try:
        response = client.post(f"/v1/engine3/videos/{video.id}/publish", json={"title": "A title"})
    finally:
        engine2._TRANSPORT = None
    assert response.status_code == 200 and response.json()["video_id"] == "abc123"
    assert uploads[0][0] == payload


def test_worker_stores_engine3_video_in_artifact_folder(monkeypatch, tmp_path):
    from app import worker as worker_module

    monkeypatch.setenv("ENGINE3_ARTIFACT_DIR", str(tmp_path / "artifacts"))
    monkeypatch.setenv("GITHUB_RUN_ID", "555")
    source = tmp_path / "money-habits.mp4"
    source.write_bytes(b"mp4-bytes")

    def no_s3(_path, _key):
        raise AssertionError("object storage must not be called on GitHub Actions")

    monkeypatch.setattr(worker_module, "upload_to_storage", no_s3)
    stored = worker_module.store_engine3_video(source, "batch-1", "money-habits")
    assert stored == {"storage_key": None, "output_url": "github-artifact://555/batch-1/money-habits.mp4"}
    saved = tmp_path / "artifacts" / "batch-1" / "money-habits.mp4"
    assert saved.read_bytes() == b"mp4-bytes"
    assert not source.exists()
    assert sorted(p.name for p in (tmp_path / "artifacts" / "batch-1").iterdir()) == ["money-habits.mp4"]


def test_worker_uses_object_storage_only_without_github_run(monkeypatch, tmp_path):
    from app import worker as worker_module

    monkeypatch.delenv("ENGINE3_ARTIFACT_DIR", raising=False)
    monkeypatch.delenv("GITHUB_RUN_ID", raising=False)
    source = tmp_path / "clip.mp4"
    source.write_bytes(b"x")
    calls = []

    def fake_s3(path, key):
        calls.append(key)
        return "https://s3.example/" + key

    monkeypatch.setattr(worker_module, "upload_to_storage", fake_s3)
    stored = worker_module.store_engine3_video(source, "batch-1", "clip")
    assert stored == {"storage_key": "engine3/batch-1/clip.mp4", "output_url": "https://s3.example/engine3/batch-1/clip.mp4"}
    assert calls == ["engine3/batch-1/clip.mp4"]


def test_engine3_workflow_uses_environment_and_no_aws_env():
    yaml = pytest.importorskip("yaml")
    root = Path(__file__).resolve().parents[1]
    data = yaml.safe_load((root / ".github" / "workflows" / "engine3-worker.yml").read_text())
    job = data["jobs"]["worker"]
    assert job["environment"] == "feature/syncral-google-device-auth"
    env = job["env"]
    assert env["WORKER_TOKEN"] == "${{ secrets.WORKER_TOKEN }}"
    assert env["GEMINI_API_KEY"] == "${{ secrets.GEMINI_API_KEY }}"
    assert env["CEREBRAS_API_KEY"] == "${{ secrets.CEREBRAS_API_KEY }}"
    assert env["GROQ_API_KEY"] == "${{ secrets.GROQ_API_KEY }}"
    assert env["STICK_TTS"] == "chatterbox" and env["STICK_TTS_MODEL"] == "nano"
    assert not any(key.startswith("AWS_") for key in env)
    assert "engine3-artifacts" in env["ENGINE3_ARTIFACT_DIR"]
    upload = next(s for s in job["steps"] if str(s.get("uses", "")).startswith("actions/upload-artifact"))
    assert upload["with"]["name"] == "engine3-videos"
    assert "engine3-artifacts" in upload["with"]["path"]
    assert upload.get("if") == "always()"
    setup = next(s for s in job["steps"] if str(s.get("uses", "")).startswith("actions/setup-python"))
    assert setup["with"]["python-version"] == "3.11"
    text = (root / ".github" / "workflows" / "engine3-worker.yml").read_text()
    assert "espeak-ng" in text and "chatterbox" in text.lower()
    assert "torch==2.6.0" in text and "download.pytorch.org/whl/cpu" in text
    assert "uses: ./.github/actions/engine3-worker" in text
    requirements = (root / "backend" / "requirements-media.txt").read_text()
    assert "chatterbox-tts @ git+https://github.com/resemble-ai/chatterbox.git@" in requirements
    assert "kokoro" in requirements and "soundfile" in requirements and "piper-tts" in requirements
    dockerfile = (root / "backend" / "Dockerfile").read_text()
    assert "requirements-media.txt" in dockerfile and "torch==2.6.0" in dockerfile
    render = (root / "render.yaml").read_text()
    assert "GEMINI_API_KEY" in render


def test_engine3_video_is_served_from_per_video_artifact_before_batch_exists(monkeypatch, tmp_path):
    payload = bytes(range(256)) * 30
    video = artifact_video(None)
    client, engine2 = artifact_client(video, monkeypatch, tmp_path)
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr("batch-1/money-habits.mp4", payload)
    archive_bytes = buffer.getvalue()
    seen = []

    def handler(request):
        seen.append(request)
        path = request.url.path
        if request.url.host == "blob.example":
            return httpx.Response(200, content=archive_bytes)
        if path == "/repos/owner/repo/actions/artifacts/99/zip":
            return httpx.Response(302, headers={"location": "https://blob.example/artifact.zip"})
        if path == "/repos/owner/repo/actions/runs/555/artifacts":
            return httpx.Response(200, json={"artifacts": [
                {"id": 99, "name": "engine3-video-batch-1-money-habits", "expired": False},
            ]})
        raise AssertionError(f"unexpected request {request.method} {request.url}")

    engine2._TRANSPORT = httpx.MockTransport(handler)
    try:
        response = client.get(f"/v1/engine3/videos/{video.id}/video")
    finally:
        engine2._TRANSPORT = None
    assert response.status_code == 200 and response.content == payload
    assert any(r.url.path == "/repos/owner/repo/actions/artifacts/99/zip" for r in seen)
    assert not any(r.url.path.endswith("/runs/555") for r in seen)


def test_engine3_expired_per_video_artifact_falls_back_to_batch(monkeypatch, tmp_path):
    payload = b"batch-video"
    video = artifact_video(None)
    client, engine2 = artifact_client(video, monkeypatch, tmp_path)
    archive = zip_with_engine3_video("batch-1", "money-habits", payload)
    seen = []

    def handler(request):
        seen.append(request)
        if request.url.host == "blob.example":
            return httpx.Response(200, content=archive)
        if request.url.path.endswith("/zip"):
            return httpx.Response(302, headers={"location": "https://blob.example/artifact.zip"})
        if request.url.path.endswith("/artifacts"):
            return httpx.Response(200, json={"artifacts": [
                {"id": 99, "name": "engine3-video-batch-1-money-habits", "expired": True},
                {"id": 42, "name": "engine3-videos", "expired": False},
            ]})
        raise AssertionError(f"unexpected request {request.method} {request.url}")

    engine2._TRANSPORT = httpx.MockTransport(handler)
    try:
        response = client.get(f"/v1/engine3/videos/{video.id}/video")
    finally:
        engine2._TRANSPORT = None
    assert response.status_code == 200 and response.content == payload
    assert any(r.url.path == "/repos/owner/repo/actions/artifacts/42/zip" for r in seen)


def test_worker_stages_video_for_per_video_artifact_action(monkeypatch, tmp_path):
    from app import worker as worker_module

    monkeypatch.setenv("ENGINE3_ARTIFACT_DIR", str(tmp_path / "artifacts"))
    monkeypatch.setenv("GITHUB_RUN_ID", "555")
    source = tmp_path / "money-habits.mp4"
    source.write_bytes(b"mp4-bytes")
    monkeypatch.setattr(worker_module, "upload_to_storage", lambda *_a: (_ for _ in ()).throw(AssertionError("no s3")))
    stored = worker_module.store_engine3_video(source, "batch-1", "money-habits")
    assert stored == {"storage_key": None, "output_url": "github-artifact://555/batch-1/money-habits.mp4"}
    saved = tmp_path / "artifacts" / "batch-1" / "money-habits.mp4"
    assert saved.read_bytes() == b"mp4-bytes"


def test_engine3_worker_action_uploads_each_video_artifact():
    root = Path(__file__).resolve().parents[1]
    action_dir = root / ".github" / "actions" / "engine3-worker"
    action = pytest.importorskip("yaml").safe_load((action_dir / "action.yml").read_text())
    assert action["runs"]["using"] == "node20"
    assert action["runs"]["main"] == "index.js"
    index = (action_dir / "index.js").read_text()
    assert "DefaultArtifactClient" in index
    assert "engine3-video-" in index
    assert "uploadArtifact(" in index and "retentionDays: 90" in index
    assert "ENGINE3_ARTIFACT_DIR" in index and "setInterval" in index
    pkg = json.loads((action_dir / "package.json").read_text())
    assert pkg["dependencies"]["@actions/artifact"].startswith("2.")
    workflow = (root / ".github" / "workflows" / "engine3-worker.yml").read_text()
    assert "uses: ./.github/actions/engine3-worker" in workflow
    assert "npm install --prefix .github/actions/engine3-worker" in workflow


def test_engine3_workflow_uses_environment_and_no_aws_env():
    yaml = pytest.importorskip("yaml")
    root = Path(__file__).resolve().parents[1]
    data = yaml.safe_load((root / ".github" / "workflows" / "engine3-worker.yml").read_text())
    job = data["jobs"]["worker"]
    assert job["environment"] == "feature/syncral-google-device-auth"
    env = job["env"]
    assert env["WORKER_TOKEN"] == "${{ secrets.WORKER_TOKEN }}"
    assert env["GEMINI_API_KEY"] == "${{ secrets.GEMINI_API_KEY }}"
    assert env["CEREBRAS_API_KEY"] == "${{ secrets.CEREBRAS_API_KEY }}"
    assert env["GROQ_API_KEY"] == "${{ secrets.GROQ_API_KEY }}"
    assert env["STICK_TTS"] == "chatterbox" and env["STICK_TTS_MODEL"] == "nano"
    assert not any(key.startswith("AWS_") for key in env)
    assert "engine3-artifacts" in env["ENGINE3_ARTIFACT_DIR"]
    upload = next(s for s in job["steps"] if str(s.get("uses", "")).startswith("actions/upload-artifact"))
    assert upload["with"]["name"] == "engine3-videos"
    assert "engine3-artifacts" in upload["with"]["path"]
    assert upload.get("if") == "always()"
    setup = next(s for s in job["steps"] if str(s.get("uses", "")).startswith("actions/setup-python"))
    assert setup["with"]["python-version"] == "3.11"
    text = (root / ".github" / "workflows" / "engine3-worker.yml").read_text()
    assert "espeak-ng" in text and "chatterbox" in text.lower()
    assert "torch==2.6.0" in text and "download.pytorch.org/whl/cpu" in text
    assert "uses: ./.github/actions/engine3-worker" in text
    requirements = (root / "backend" / "requirements-media.txt").read_text()
    assert "chatterbox-tts @ git+https://github.com/resemble-ai/chatterbox.git@" in requirements
    assert "kokoro" in requirements and "soundfile" in requirements and "piper-tts" in requirements
    dockerfile = (root / "backend" / "Dockerfile").read_text()
    assert "requirements-media.txt" in dockerfile and "torch==2.6.0" in dockerfile
    render = (root / "render.yaml").read_text()
    assert "GEMINI_API_KEY" in render


def test_engine3_video_is_served_from_per_video_artifact_before_batch_exists(monkeypatch, tmp_path):
    payload = bytes(range(256)) * 30
    video = artifact_video(None)
    client, engine2 = artifact_client(video, monkeypatch, tmp_path)
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr("batch-1/money-habits.mp4", payload)
    archive_bytes = buffer.getvalue()
    seen = []

    def handler(request):
        seen.append(request)
        path = request.url.path
        if request.url.host == "blob.example":
            return httpx.Response(200, content=archive_bytes)
        if path == "/repos/owner/repo/actions/artifacts/99/zip":
            return httpx.Response(302, headers={"location": "https://blob.example/artifact.zip"})
        if path == "/repos/owner/repo/actions/runs/555/artifacts":
            return httpx.Response(200, json={"artifacts": [
                {"id": 99, "name": "engine3-video-batch-1-money-habits", "expired": False},
            ]})
        raise AssertionError(f"unexpected request {request.method} {request.url}")

    engine2._TRANSPORT = httpx.MockTransport(handler)
    try:
        response = client.get(f"/v1/engine3/videos/{video.id}/video")
    finally:
        engine2._TRANSPORT = None
    assert response.status_code == 200 and response.content == payload
    assert any(r.url.path == "/repos/owner/repo/actions/artifacts/99/zip" for r in seen)
    assert not any(r.url.path.endswith("/runs/555") for r in seen)


def test_engine3_expired_per_video_artifact_falls_back_to_batch(monkeypatch, tmp_path):
    payload = b"batch-video"
    video = artifact_video(None)
    client, engine2 = artifact_client(video, monkeypatch, tmp_path)
    archive = zip_with_engine3_video("batch-1", "money-habits", payload)
    seen = []

    def handler(request):
        seen.append(request)
        if request.url.host == "blob.example":
            return httpx.Response(200, content=archive)
        if request.url.path.endswith("/zip"):
            return httpx.Response(302, headers={"location": "https://blob.example/artifact.zip"})
        if request.url.path.endswith("/artifacts"):
            return httpx.Response(200, json={"artifacts": [
                {"id": 99, "name": "engine3-video-batch-1-money-habits", "expired": True},
                {"id": 42, "name": "engine3-videos", "expired": False},
            ]})
        raise AssertionError(f"unexpected request {request.method} {request.url}")

    engine2._TRANSPORT = httpx.MockTransport(handler)
    try:
        response = client.get(f"/v1/engine3/videos/{video.id}/video")
    finally:
        engine2._TRANSPORT = None
    assert response.status_code == 200 and response.content == payload
    assert any(r.url.path == "/repos/owner/repo/actions/artifacts/42/zip" for r in seen)


def gemini_reply(text):
    return httpx.Response(200, json={"candidates": [{"content": {"parts": [{"text": text}]}}]})


def test_writer_uses_gemini_primary_with_configured_model(monkeypatch):
    monkeypatch.setattr(settings, "gemini_api_key", "test-gemini")
    monkeypatch.setattr(settings, "cerebras_api_key", "test-cerebras")
    monkeypatch.setattr(settings, "gemini_model", "gemini-3.8-flash")
    monkeypatch.setattr(settings, "gemini_base_url", "https://generativelanguage.googleapis.com/v1beta")
    calls = []

    def handler(request):
        calls.append(request)
        return gemini_reply("gemini script")

    writer._TRANSPORT = httpx.MockTransport(handler)

    async def no_sleep(_seconds):
        return None

    content = asyncio.run(writer.complete([
        {"role": "system", "content": "system rules"},
        {"role": "user", "content": "write it"},
    ], sleep=no_sleep))
    assert content == "gemini script"
    assert len(calls) == 1
    request = calls[0]
    assert str(request.url) == "https://generativelanguage.googleapis.com/v1beta/models/gemini-3.8-flash:generateContent"
    assert request.headers["x-goog-api-key"] == "test-gemini"
    sent = json.loads(request.content)
    assert sent["systemInstruction"]["parts"][0]["text"] == "system rules"
    assert sent["contents"][0]["parts"][0]["text"] == "write it"
    assert sent["generationConfig"]["responseMimeType"] == "application/json"


def test_writer_falls_back_to_cerebras_model_when_gemini_fails(monkeypatch):
    monkeypatch.setattr(settings, "gemini_api_key", "test-gemini")
    monkeypatch.setattr(settings, "cerebras_api_key", "test-cerebras")
    monkeypatch.setattr(settings, "cerebras_model", "inkling-2-small")
    monkeypatch.setattr(settings, "groq_api_key", "")
    calls = []

    def handler(request):
        calls.append(str(request.url))
        if "generativelanguage" in str(request.url):
            return httpx.Response(503, json={"error": {"message": "busy"}})
        sent = json.loads(request.content)
        assert sent["model"] == "inkling-2-small"
        return httpx.Response(200, json={"choices": [{"message": {"content": "cerebras script"}}]})

    writer._TRANSPORT = httpx.MockTransport(handler)

    async def no_sleep(_seconds):
        return None

    content = asyncio.run(writer.complete([{"role": "user", "content": "hi"}], sleep=no_sleep))
    assert content == "cerebras script"
    assert len(calls) == 4  # initial Gemini call + two 503 retries, then Cerebras
    assert all("generativelanguage" in c for c in calls[:3])
    assert "cerebras" in calls[-1]


def test_gemini_error_without_fallback_is_plain(monkeypatch):
    monkeypatch.setattr(settings, "gemini_api_key", "test-gemini")
    monkeypatch.setattr(settings, "cerebras_api_key", "")
    monkeypatch.setattr(settings, "groq_api_key", "")

    def handler(request):
        return httpx.Response(403, json={"error": {"message": "API key not valid"}})

    writer._TRANSPORT = httpx.MockTransport(handler)

    async def no_sleep(_seconds):
        return None

    with pytest.raises(writer.WriterError) as caught:
        asyncio.run(writer.complete([{"role": "user", "content": "hi"}], sleep=no_sleep))
    assert "Gemini" in str(caught.value) and "API key not valid" in str(caught.value)


def test_write_script_uses_gemini_and_editor_rewrite(monkeypatch):
    monkeypatch.setattr(settings, "gemini_api_key", "test-gemini")
    monkeypatch.setattr(settings, "cerebras_api_key", "")
    draft = make_video()
    improved = make_video(TITLE=["MONEY RULES", "THAT STICK"])
    seen = []

    def handler(request):
        sent = json.loads(request.content)
        seen.append(sent)
        system = sent["systemInstruction"]["parts"][0]["text"]
        if "strict short-form editor" in system:
            return gemini_reply(json.dumps(improved))
        return gemini_reply(json.dumps(draft))

    writer._TRANSPORT = httpx.MockTransport(handler)

    async def no_sleep(_seconds):
        return None

    video, problems = asyncio.run(writer.write_script("money", "money truth", 1, 1, [], [], sleep=no_sleep))
    assert problems == []
    assert video["TITLE"] == ["MONEY RULES", "THAT STICK"]
    assert video["TYPE"] == "money truth"
    assert len(seen) == 2
    draft_system = seen[0]["systemInstruction"]["parts"][0]["text"]
    assert "SCRIPT FORMULA" in draft_system and "First 3 seconds" in draft_system
    editor_system = seen[1]["systemInstruction"]["parts"][0]["text"]
    assert "strict short-form editor" in editor_system
    assert "64-75 seconds" in editor_system and "15-17 beats" in editor_system and "175-200 words" in editor_system


def test_write_script_keeps_draft_when_rewrite_breaks_rules(monkeypatch):
    monkeypatch.setattr(settings, "gemini_api_key", "test-gemini")
    monkeypatch.setattr(settings, "cerebras_api_key", "")
    draft = make_video()
    broken = make_video(TITLE=["TOO SHORT"], BEATS=make_beats(4))

    def handler(request):
        sent = json.loads(request.content)
        system = sent["systemInstruction"]["parts"][0]["text"]
        return gemini_reply(json.dumps(broken if "strict short-form editor" in system else draft))

    writer._TRANSPORT = httpx.MockTransport(handler)

    async def no_sleep(_seconds):
        return None

    video, problems = asyncio.run(writer.write_script("money", "money truth", 1, 1, [], [], sleep=no_sleep))
    assert problems == []
    assert video["TITLE"] == ["MONEY HABITS", "THAT WORK"]


def test_write_script_skips_rewrite_without_gemini_key(monkeypatch):
    monkeypatch.setattr(settings, "gemini_api_key", "")
    monkeypatch.setattr(settings, "cerebras_api_key", "test-cerebras")
    calls = []

    def handler(request):
        calls.append(str(request.url))
        return httpx.Response(200, json={"choices": [{"message": {"content": json.dumps(make_video())}}]})

    writer._TRANSPORT = httpx.MockTransport(handler)

    async def no_sleep(_seconds):
        return None

    video, problems = asyncio.run(writer.write_script("money", "money truth", 1, 1, [], [], sleep=no_sleep))
    assert problems == [] and len(calls) == 1


# --- Voice: Chatterbox primary, Kokoro and Piper fallback ---------------------

def test_voice_provider_model_and_pauses(monkeypatch):
    from app.engine3 import voice

    monkeypatch.delenv("STICK_TTS", raising=False)
    assert voice.provider() == "chatterbox"
    for name in ("chatterbox", "kokoro", "piper"):
        monkeypatch.setenv("STICK_TTS", name)
        assert voice.provider() == name
    monkeypatch.setenv("STICK_TTS", "bogus")
    assert voice.provider() == "chatterbox"
    monkeypatch.delenv("STICK_TTS_MODEL", raising=False)
    assert voice.chatterbox_model() == "nano"
    monkeypatch.setenv("STICK_TTS_MODEL", "turbo")
    assert voice.chatterbox_model() == "turbo"
    monkeypatch.delenv("STICK_TTS_EXAGGERATION", raising=False)
    assert voice.chatterbox_exaggeration() == 0.7
    monkeypatch.setenv("STICK_TTS_EXAGGERATION", "1.1")
    assert voice.chatterbox_exaggeration() == 1.1
    monkeypatch.delenv("STICK_TTS_DEVICE", raising=False)
    assert voice.chatterbox_device() == "cpu"
    assert 0.15 <= voice.pause_after("First,") <= 0.25
    assert 0.35 <= voice.pause_after("Then this happened.", beat_change=False) <= 0.45
    assert voice.pause_after("Then this happened.") > voice.pause_after("Then this happened.", beat_change=False)
    assert voice.pause_after("What happened?") > voice.pause_after("Wait,")
    assert voice.in_window(voice.total_seconds([3.4] * 16, ["Short line."] * 16))
    assert not hasattr(voice, "beat_speed") and not hasattr(voice, "next_speed")
    assert voice.reference_path().name == "chatterbox_reference.wav"


def test_voice_emotion_tags_are_stripped_from_captions():
    from app.engine3 import engine, voice

    assert voice.has_tags("Wait [laugh] for it.")
    assert voice.strip_tags("[sigh] I kept going [chuckle] anyway.") == "I kept going anyway."
    assert not voice.has_tags("No tags here.")
    chunks = engine._caption_chunks([(0.0, 2.0, "[sigh] I kept going [chuckle] anyway.", None)])
    text = " ".join(c[2] for c in chunks)
    assert "[" not in text and "sigh" not in text and "chuckle" not in text
    assert text.replace(" ", "") == "Ikeptgoinganyway."
    assert chunks[0][0] == 0.0 and abs(chunks[-1][1] - 2.0) < 1e-6


def test_chatterbox_beats_natural_order_no_speed_change(monkeypatch):
    import numpy as np
    from app.engine3 import engine, voice

    calls = []

    def fake_chatterbox(text):  # one argument only: no speed parameter is passed
        calls.append(text)
        sr = voice.SAMPLE_RATE
        return np.zeros(int(sr * len(voice.strip_tags(text).split()) / 2.8), dtype=np.float32), sr

    monkeypatch.setattr(voice, "chatterbox_tts", fake_chatterbox)
    monkeypatch.setenv("STICK_TTS", "chatterbox")
    sentences = [f"Money habit number {i} keeps more of your cash, each month." for i in range(16)]
    result = engine._chatterbox_beats(voice, sentences)
    assert result is not None
    arrays, pauses, sr = result
    assert sr == 24000
    assert calls == sentences  # natural order, tags kept for the model
    assert pauses == [voice.pause_after(s, beat_change=True) for s in sentences]
    assert all(p > 0 for p in pauses)
    total = voice.total_seconds([len(a) / sr for a in arrays], sentences)
    assert total > sum(len(a) / sr for a in arrays)


def test_chatterbox_failure_returns_none_for_piper_fallback(monkeypatch):
    from app.engine3 import engine, voice

    def broken_chatterbox(text):
        raise RuntimeError("chatterbox model missing")

    monkeypatch.setattr(voice, "chatterbox_tts", broken_chatterbox)
    assert engine._chatterbox_beats(voice, ["One line.", "Two lines here."]) is None


# --- Colour safety ------------------------------------------------------------

def test_scene_colours_normalise_and_short_unknown_names_are_dropped():
    from app.engine3 import colors

    assert colors.color_rgb("yel") == colors.color_rgb("#FFD640") == (255, 214, 64)
    assert colors.color_rgb("YELLOW") == (255, 214, 64)
    assert colors.color_rgb("white") == (245, 245, 245)
    assert colors.color_rgb("orange") == (255, 165, 0)
    assert colors.color_rgb("ye") == (245, 245, 245)
    assert clean_args("one", {"hcol": "yel"})["hcol"] == "YEL"
    assert clean_args("one", {"hcol": "#fd0"})["hcol"] == "#FFDD00"
    assert clean_args("one", {"hcol": "blue"})["hcol"] == "BLUE"
    assert "hcol" not in clean_args("one", {"hcol": "ye"})


def test_script_with_colour_names_draws_a_frame():
    from PIL import Image, ImageDraw
    from app.engine3 import scenes

    video, _notes = repair_video(make_video(BEATS=[
        {"sentence": "One.", "scene": "one", "args": {"header": "X", "hcol": "yel", "pose": "point"}},
        {"sentence": "Two.", "scene": "big", "args": {"main": "HI", "col": "yellow"}},
        {"sentence": "Three.", "scene": "count", "args": {"header": "N", "v0": 0, "v1": 10, "col": "#ffd640"}},
        {"sentence": "Four.", "scene": "two", "args": {"header": "Y", "hcol": "white", "rtag": "A"}},
        {"sentence": "Five.", "scene": "vs", "args": {"header": "V", "lname": "A", "lval": 1,
                                                    "rname": "B", "rval": 2, "rcol": "orange"}},
        {"sentence": "Six.", "scene": "count", "args": {}},
        {"sentence": "Seven.", "scene": "big", "args": {"main": "X", "col": "notacolour"}},
        {"sentence": "Eight.", "scene": "one", "args": {"header": "Z", "hcol": "#abc"}},
    ]))
    img = Image.new("RGB", (1080, 1920), (0, 0, 0))
    d = ImageDraw.Draw(img)
    for beat in video["BEATS"]:
        fn = scenes.build_scene(beat["scene"], beat["args"])
        for t in (0.2, 0.9, 1.6):
            fn(d, t, 3.0)
    assert img.getbbox() is not None  # at least one frame was drawn without a colour error


# --- Writer robustness --------------------------------------------------------

def _no_sleep(_seconds):
    async def _inner(_s):
        return None
    return _inner(_seconds)


def gemini_empty_reply(finish="MAX_TOKENS"):
    return httpx.Response(200, json={"candidates": [{"content": {"parts": []}, "finishReason": finish}]})


def test_gemini_empty_response_raises_clear_error_with_finish_reason(monkeypatch):
    monkeypatch.setattr(settings, "gemini_api_key", "test-gemini")
    writer._TRANSPORT = httpx.MockTransport(lambda request: gemini_empty_reply("SAFETY"))

    async def no_sleep(_seconds):
        return None

    with pytest.raises(writer.WriterError) as caught:
        asyncio.run(writer._gemini_post([{"role": "user", "content": "hi"}], no_sleep))
    msg = str(caught.value)
    assert "empty script" in msg and "SAFETY" in msg


def test_gemini_no_candidates_mentions_block_reason(monkeypatch):
    monkeypatch.setattr(settings, "gemini_api_key", "test-gemini")
    writer._TRANSPORT = httpx.MockTransport(
        lambda request: httpx.Response(200, json={"promptFeedback": {"blockReason": "PROHIBITED_CONTENT"}})
    )

    async def no_sleep(_seconds):
        return None

    with pytest.raises(writer.WriterError) as caught:
        asyncio.run(writer._gemini_post([{"role": "user", "content": "hi"}], no_sleep))
    msg = str(caught.value)
    assert "no script" in msg and "PROHIBITED_CONTENT" in msg


def test_gemini_empty_falls_back_and_cerebras_repairs_bad_json(monkeypatch):
    monkeypatch.setattr(settings, "gemini_api_key", "test-gemini")
    monkeypatch.setattr(settings, "cerebras_api_key", "test-cerebras")
    monkeypatch.setattr(settings, "groq_api_key", "")
    script = make_video()
    calls = []

    def handler(request):
        url = str(request.url)
        calls.append(url)
        if "generativelanguage" in url:
            return gemini_empty_reply("OTHER")
        if len([c for c in calls if "cerebras" in c]) == 1:
            return httpx.Response(200, json={"choices": [{"message": {"content": "not json at all"}}]})
        return httpx.Response(200, json={"choices": [{"message": {"content": json.dumps(script)}}]})

    writer._TRANSPORT = httpx.MockTransport(handler)

    async def no_sleep(_seconds):
        return None

    data, used = asyncio.run(writer.complete_json([{"role": "user", "content": "write JSON"}], sleep=no_sleep))
    assert used == "Cerebras"
    assert data["TITLE"] == script["TITLE"]
    assert len([c for c in calls if "generativelanguage" in c]) == 1
    assert len([c for c in calls if "cerebras" in c]) == 2  # draft + one repair retry


def test_malformed_json_gets_one_repair_retry_on_same_writer(monkeypatch):
    monkeypatch.setattr(settings, "gemini_api_key", "test-gemini")
    monkeypatch.setattr(settings, "cerebras_api_key", "")
    monkeypatch.setattr(settings, "groq_api_key", "")
    script = make_video()
    replies = ["```json\n{\"TITLE\": [\"BROKEN\"], \"BEATS\": [{\"sentence\": \"Hi.\"", json.dumps(script)]
    calls = []

    def handler(request):
        calls.append(request)
        return gemini_reply(replies[len(calls) - 1])

    writer._TRANSPORT = httpx.MockTransport(handler)

    async def no_sleep(_seconds):
        return None

    data, used = asyncio.run(writer.complete_json([{"role": "user", "content": "write JSON"}], sleep=no_sleep))
    assert used == "Gemini" and data["TITLE"] == script["TITLE"]
    assert len(calls) == 2
    repair_text = json.loads(calls[1].content)["contents"][0]["parts"][0]["text"]
    assert "not a valid script JSON object" in repair_text


def test_fallback_chain_tries_each_writer_once_when_earlier_ones_fail(monkeypatch):
    monkeypatch.setattr(settings, "gemini_api_key", "test-gemini")
    monkeypatch.setattr(settings, "cerebras_api_key", "test-cerebras")
    monkeypatch.setattr(settings, "groq_api_key", "test-groq")
    script = make_video()
    calls = []

    def handler(request):
        url = str(request.url)
        calls.append(url)
        if "generativelanguage" in url:
            return gemini_empty_reply("OTHER")
        if "cerebras" in url:
            return httpx.Response(200, json={"choices": [{"message": {"content": "still not json"}}]})
        return httpx.Response(200, json={"choices": [{"message": {"content": json.dumps(script)}}]})

    writer._TRANSPORT = httpx.MockTransport(handler)

    async def no_sleep(_seconds):
        return None

    data, used = asyncio.run(writer.complete_json([{"role": "user", "content": "write JSON"}], sleep=no_sleep))
    assert used == "Groq" and data["TITLE"] == script["TITLE"]
    assert len([c for c in calls if "generativelanguage" in c]) == 1  # Gemini tried once
    assert len([c for c in calls if "cerebras" in c]) == 2  # draft + one repair retry
    assert len([c for c in calls if "groq" in c]) == 1  # Groq succeeds without repair


def test_groq_failed_generation_retries_without_json_mode(monkeypatch):
    monkeypatch.setattr(settings, "gemini_api_key", "")
    monkeypatch.setattr(settings, "cerebras_api_key", "")
    monkeypatch.setattr(settings, "groq_api_key", "test-groq")
    sent = []

    def handler(request):
        body = json.loads(request.content)
        sent.append(body)
        if "response_format" in body:
            return httpx.Response(400, json={"error": {"message": "Failed to validate JSON. Please adjust your prompt. See 'failed_generation'"}})
        return httpx.Response(200, json={"choices": [{"message": {"content": "{\"ok\": true}"}}]})

    writer._TRANSPORT = httpx.MockTransport(handler)

    async def no_sleep(_seconds):
        return None

    content = asyncio.run(writer.complete([{"role": "user", "content": "write JSON"}], sleep=no_sleep))
    assert content == "{\"ok\": true}"
    assert len(sent) == 2
    assert "response_format" in sent[0] and "response_format" not in sent[1]


def test_write_script_survives_empty_gemini_and_uses_fallback(monkeypatch):
    monkeypatch.setattr(settings, "gemini_api_key", "test-gemini")
    monkeypatch.setattr(settings, "cerebras_api_key", "test-cerebras")
    monkeypatch.setattr(settings, "groq_api_key", "")
    script = make_video()
    calls = []

    def handler(request):
        url = str(request.url)
        calls.append(url)
        if "generativelanguage" in url:
            return gemini_empty_reply("OTHER")
        return httpx.Response(200, json={"choices": [{"message": {"content": json.dumps(script)}}]})

    writer._TRANSPORT = httpx.MockTransport(handler)

    async def no_sleep(_seconds):
        return None

    video, problems = asyncio.run(writer.write_script("money", "money truth", 1, 1, [], [], sleep=no_sleep))
    assert problems == []
    assert video["TITLE"] == script["TITLE"]
    assert len([c for c in calls if "cerebras" in c]) == 1
    assert len([c for c in calls if "generativelanguage" in c]) == 2  # draft + rewrite attempt

