"""In-app Engine 2: start the GitHub render workflow, follow it, fetch and publish the video.

The GitHub token never leaves the server. Finished videos are cached on local
disk only as a convenience. GitHub's artifact (kept for 7 days) stays the source
of truth, so a restarted or cold-started instance simply downloads it again.
"""
from __future__ import annotations

import asyncio
import json
import logging
import re
import shutil
import tempfile
import zipfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

import httpx
from fastapi import APIRouter, Body, Depends, HTTPException
from fastapi.responses import FileResponse
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.adapters.youtube_publish import (
    YouTubeConfigurationError,
    decrypt_credentials,
    encrypt_credentials,
    upload_video,
)
from app.config import settings
from app.db import get_session
from app.models import YouTubeConnection
from app.security import require_app_token

router = APIRouter(prefix="/v1/engine2", dependencies=[Depends(require_app_token)])
logger = logging.getLogger(__name__)

GITHUB_API = "https://api.github.com"
ARTIFACT_NAME = "engine2-final-video"
VIDEO_NAME = "engine2-final.mp4"
MAX_INPUT_CHARS = 60000  # GitHub caps a single workflow input at 65,535 characters
ACTIVE = {"queued", "in_progress", "waiting", "requested", "pending"}
PRIVACY = {"private", "unlisted", "public"}
_WORD = re.compile(r"[\w'-]+", re.UNICODE)

_TRANSPORT: httpx.AsyncBaseTransport | None = None  # tests inject a mock transport
_sleep = asyncio.sleep
_locks: dict[int, asyncio.Lock] = {}
_published: dict[int, dict] = {}
_publishing: set[int] = set()


# --- GitHub plumbing -------------------------------------------------------

def _github() -> httpx.AsyncClient:
    if not settings.github_engine2_token:
        raise HTTPException(424, "Engine 2 rendering is not set up on the server yet: GITHUB_ENGINE2_TOKEN is missing.")
    return httpx.AsyncClient(
        base_url=GITHUB_API,
        headers={
            "Authorization": f"Bearer {settings.github_engine2_token}",
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
        },
        timeout=httpx.Timeout(30.0, read=120.0),
        transport=_TRANSPORT,
    )


def _raise_for_github(response: httpx.Response, action: str) -> None:
    if response.is_success:
        return
    code = response.status_code
    if code in (401, 403):
        raise HTTPException(424, f"GitHub refused to {action}. Check that GITHUB_ENGINE2_TOKEN is valid and has Actions read and write access to the repository.")
    if code == 404:
        raise HTTPException(424, f"GitHub could not find the Engine 2 workflow or run while trying to {action}.")
    if code == 422:
        raise HTTPException(422, f"GitHub rejected the request to {action}. The branch {settings.github_engine2_ref} may not have the film_spec_json input.")
    raise HTTPException(502, f"GitHub returned HTTP {code} while trying to {action}.")


def _workflow_path() -> str:
    return f"/repos/{settings.github_engine2_repo}/actions/workflows/{settings.github_engine2_workflow}"


def _summary(run: dict) -> dict:
    return {
        "id": run["id"],
        "status": run.get("status"),
        "conclusion": run.get("conclusion"),
        "created_at": run.get("created_at"),
        "updated_at": run.get("updated_at"),
        "branch": run.get("head_branch"),
    }


def _parse_time(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None


async def _dispatch_runs(client: httpx.AsyncClient, per_page: int = 10) -> list[dict]:
    response = await client.get(_workflow_path() + "/runs", params={"event": "workflow_dispatch", "per_page": per_page})
    _raise_for_github(response, "list Engine 2 renders")
    return response.json().get("workflow_runs", [])


# --- Spec validation (same matching rules as the renderer's scene planner) ---

def _fail(message: str) -> HTTPException:
    return HTTPException(422, message)


def _check_scene_plan(narration: str, plan: object) -> None:
    if not isinstance(plan, dict) or not isinstance(plan.get("scenes"), list) or not plan["scenes"]:
        raise _fail("scene_plan.scenes must be a non-empty list.")
    spoken = [m.group(0).casefold() for m in _WORD.finditer(narration)]
    cursor = 0
    for index, scene in enumerate(plan["scenes"], start=1):
        if not isinstance(scene, dict):
            raise _fail(f"Scene {index} must be an object.")
        excerpt = str(scene.get("narration_excerpt", ""))
        phrase = [m.group(0).casefold() for m in _WORD.finditer(excerpt)]
        if not phrase:
            raise _fail(f"Scene {index} needs a narration_excerpt.")
        found = next(
            (start for start in range(cursor, len(spoken) - len(phrase) + 1) if spoken[start:start + len(phrase)] == phrase),
            None,
        )
        if found is None:
            raise _fail(f'Scene {index}: the narration_excerpt was not found, in order, in the narration: "{excerpt[:80]}"')
        cursor = found + len(phrase)
        focus = scene.get("focus")
        if not isinstance(focus, dict) or not all(isinstance(focus.get(k), (int, float)) for k in ("lon", "lat", "span")):
            raise _fail(f"Scene {index} focus needs numeric lon, lat and span.")
        if not (-180 <= focus["lon"] <= 180 and -90 <= focus["lat"] <= 90 and focus["span"] > 0):
            raise _fail(f"Scene {index} has an out-of-range focus (lon -180..180, lat -90..90, span above 0).")


def validate_spec(spec: object) -> str:
    """Return the compact JSON text to send to the workflow, or raise a 422."""
    if not isinstance(spec, dict):
        raise _fail("The film specification must be a JSON object.")
    topic, narration = spec.get("topic"), spec.get("narration")
    if not isinstance(topic, str) or not topic.strip():
        raise _fail("topic must be a non-empty string.")
    if not isinstance(narration, str) or len(narration.split()) < 20:
        raise _fail("narration must contain at least 20 words.")
    if spec.get("scene_plan") is None and spec.get("film") is None:
        raise _fail("Provide scene_plan (recommended) or film.")
    if spec.get("scene_plan") is not None:
        _check_scene_plan(narration, spec["scene_plan"])
    clean = {key: value for key, value in spec.items() if key != "publish"}  # publish details are for the app only
    text = json.dumps(clean, ensure_ascii=False, separators=(",", ":"))
    if len(text) > MAX_INPUT_CHARS:
        raise _fail("The film specification is too large for a single render request.")
    return text


# --- Render control ----------------------------------------------------------

@router.post("/render")
async def start_render(payload: dict = Body(...)):
    text = validate_spec(payload.get("spec"))
    replace = bool(payload.get("replace", False))
    async with _github() as client:
        for run in await _dispatch_runs(client):
            if run.get("status") in ACTIVE and not replace:
                return {
                    "started": False,
                    "active_run_id": run["id"],
                    "detail": "A render is already running. Starting another cancels it.",
                }
        since = datetime.now(timezone.utc) - timedelta(seconds=15)
        response = await client.post(
            _workflow_path() + "/dispatches",
            json={"ref": settings.github_engine2_ref, "inputs": {"film_spec_json": text}},
        )
        _raise_for_github(response, "start the render")
        run_id = None
        for _ in range(6):  # GitHub needs a moment before the new run appears
            await _sleep(2)
            for run in await _dispatch_runs(client, per_page=5):
                created = _parse_time(run.get("created_at"))
                if created is not None and created >= since:
                    run_id = run["id"]
                    break
            if run_id is not None:
                break
    return {"started": True, "run_id": run_id, "ref": settings.github_engine2_ref}


@router.get("/runs")
async def list_runs():
    async with _github() as client:
        return [_summary(run) for run in await _dispatch_runs(client)]


@router.get("/runs/{run_id}")
async def run_status(run_id: int):
    repo = settings.github_engine2_repo
    async with _github() as client:
        run_response = await client.get(f"/repos/{repo}/actions/runs/{run_id}")
        _raise_for_github(run_response, "read the render")
        jobs_response = await client.get(f"/repos/{repo}/actions/runs/{run_id}/jobs", params={"per_page": 5})
        _raise_for_github(jobs_response, "read the render steps")
    steps = []
    for job in jobs_response.json().get("jobs", []):
        for step in job.get("steps", []):
            name = step.get("name", "")
            if name.startswith("Post ") or name in {"Set up job", "Complete job"}:
                continue
            steps.append({"name": name, "status": step.get("status"), "conclusion": step.get("conclusion")})
    done = sum(1 for step in steps if step["status"] == "completed")
    return {
        **_summary(run_response.json()),
        "steps": steps,
        "total_steps": len(steps),
        "done_steps": done,
        "progress": round(done / len(steps), 3) if steps else 0.0,
        "current_step": next((s["name"] for s in steps if s["status"] == "in_progress"), None),
        "failed_step": next((s["name"] for s in steps if s["conclusion"] == "failure"), None),
    }


# --- Finished video ----------------------------------------------------------

def _cache_root() -> Path:
    root = Path(settings.engine2_cache_dir)
    root.mkdir(parents=True, exist_ok=True)
    return root


def _prune_cache(keep: Path, limit: int = 3) -> None:
    folders = [p for p in _cache_root().iterdir() if p.is_dir()]
    folders.sort(key=lambda p: p.stat().st_mtime, reverse=True)
    for folder in folders[limit:]:
        if folder != keep:
            shutil.rmtree(folder, ignore_errors=True)


def _extract(zip_path: Path, target: Path) -> None:
    with zipfile.ZipFile(zip_path) as archive:
        member = next((name for name in archive.namelist() if name.endswith(VIDEO_NAME)), None)
        if member is None:
            raise HTTPException(404, "The render finished but its download contained no video file.")
        partial = target.with_suffix(".part")
        with archive.open(member) as source, partial.open("wb") as destination:
            shutil.copyfileobj(source, destination, 1024 * 1024)
        partial.replace(target)


async def _ensure_video(run_id: int) -> Path:
    target = _cache_root() / str(run_id) / VIDEO_NAME
    if target.is_file() and target.stat().st_size > 0:
        return target
    lock = _locks.setdefault(run_id, asyncio.Lock())
    async with lock:
        if target.is_file() and target.stat().st_size > 0:
            return target
        repo = settings.github_engine2_repo
        async with _github() as client:
            run_response = await client.get(f"/repos/{repo}/actions/runs/{run_id}")
            _raise_for_github(run_response, "read the render")
            run = run_response.json()
            if run.get("status") != "completed" or run.get("conclusion") != "success":
                raise HTTPException(409, "This render has not finished successfully.")
            listing = await client.get(f"/repos/{repo}/actions/runs/{run_id}/artifacts")
            _raise_for_github(listing, "list the render files")
            artifact = next((a for a in listing.json().get("artifacts", []) if a.get("name") == ARTIFACT_NAME), None)
            if artifact is None or artifact.get("expired"):
                raise HTTPException(404, "The finished video is no longer available from GitHub (render files expire after 7 days).")
            target.parent.mkdir(parents=True, exist_ok=True)
            with tempfile.NamedTemporaryFile(dir=target.parent, suffix=".zip", delete=False) as handle:
                zip_path = Path(handle.name)
            try:
                # httpx drops the Authorization header when GitHub redirects to its storage host.
                async with client.stream("GET", f"/repos/{repo}/actions/artifacts/{artifact['id']}/zip", follow_redirects=True) as download:
                    _raise_for_github(download, "download the finished video")
                    with zip_path.open("wb") as out:
                        async for chunk in download.aiter_bytes(256 * 1024):
                            out.write(chunk)
                await asyncio.to_thread(_extract, zip_path, target)
            finally:
                zip_path.unlink(missing_ok=True)
        _prune_cache(keep=target.parent)
    return target


@router.post("/runs/{run_id}/prepare")
async def prepare_video(run_id: int):
    path = await _ensure_video(run_id)
    return {"ready": True, "size_bytes": path.stat().st_size}


@router.get("/runs/{run_id}/video")
async def get_video(run_id: int):
    path = await _ensure_video(run_id)
    return FileResponse(path, media_type="video/mp4")


# --- Publish -----------------------------------------------------------------

async def _load_credentials(session: AsyncSession, channel_id: str | None):
    query = select(YouTubeConnection).order_by(YouTubeConnection.connected_at.desc())
    if channel_id:
        query = query.where(YouTubeConnection.channel_id == str(channel_id))
    connection = await session.scalar(query.limit(1))
    if connection is None:
        raise HTTPException(409, "Connect a YouTube channel first.")
    try:
        credentials = decrypt_credentials(connection.encrypted_credentials)
        if credentials.expired and credentials.refresh_token:
            from google.auth.transport.requests import Request as GoogleRequest

            await asyncio.to_thread(credentials.refresh, GoogleRequest())
            connection.encrypted_credentials = encrypt_credentials(credentials)
            await session.commit()
        else:
            await session.rollback()  # free the pooled connection before the long upload
    except YouTubeConfigurationError as exc:
        raise HTTPException(503, str(exc))
    except Exception as exc:
        raise HTTPException(502, "Could not use the stored YouTube connection (" + type(exc).__name__ + "). Reconnect YouTube and try again.")
    return credentials


@router.post("/runs/{run_id}/publish")
async def publish_video(run_id: int, payload: dict = Body(...), session: AsyncSession = Depends(get_session)):
    if run_id in _published:
        return {**_published[run_id], "already_published": True}
    if run_id in _publishing:
        raise HTTPException(409, "An upload for this render is already in progress.")
    title = str(payload.get("title") or "").strip()
    if not title:
        raise HTTPException(422, "A YouTube title is required.")
    privacy = str(payload.get("privacy_status") or "private")
    if privacy not in PRIVACY:
        raise HTTPException(422, "privacy_status must be private, unlisted or public.")
    metadata = {
        "title": title,
        "description": str(payload.get("description") or ""),
        "tags": [str(tag).strip() for tag in (payload.get("tags") or []) if str(tag).strip()],
        "privacy_status": privacy,
        "category_id": "27",  # Education
    }
    _publishing.add(run_id)
    try:
        credentials = await _load_credentials(session, payload.get("channel_id"))
        path = await _ensure_video(run_id)
        try:
            result = await asyncio.to_thread(upload_video, credentials, str(path), metadata)
        except Exception as exc:
            logger.exception("Engine 2 upload failed run=%s (%s)", run_id, type(exc).__name__)
            raise HTTPException(502, "YouTube rejected or interrupted the upload: " + type(exc).__name__)
        _published[run_id] = {**result, "run_id": run_id, "requested_privacy": privacy}
        return {**_published[run_id], "already_published": False}
    finally:
        _publishing.discard(run_id)
