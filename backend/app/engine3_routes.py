"""Engine 3 API and worker routes: the faceless stick-figure video studio.

The web request only creates a batch row. The media worker writes the scripts
with Gemini (Cerebras and Groq fallback), renders the videos with the ported
engine and the Chatterbox voice (Kokoro/Piper fallback), and reports progress
back here. On GitHub Actions each finished mp4 is uploaded right away as its own
artifact (engine3-video-<batch>-<slug>), and the whole run is also uploaded at
the end as engine3-videos. This API downloads from GitHub, the same way Engine 2
does. Object storage stays as a fallback for workers that do not run on GitHub.
"""
from __future__ import annotations

import asyncio
import logging
import shutil
import tempfile
import zipfile
from datetime import datetime, timedelta, timezone
from pathlib import Path
from uuid import UUID

import httpx
from fastapi import APIRouter, Body, Depends, HTTPException
from fastapi.responses import FileResponse, PlainTextResponse, RedirectResponse
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app import engine2
from app.adapters.youtube_publish import YouTubeConfigurationError, upload_video
from app.config import settings
from app.db import get_session
from app.engine2 import _load_credentials
from app.engine3.artifacts import ARTIFACT_NAME, ARTIFACT_SCHEME, video_artifact_name
from app.engine3.estimate import estimate
from app.engine3.rules import DEFAULT_NICHE
from app.models import Engine3Batch, Engine3Video
from app.security import require_app_token, require_worker_token
from app.storage import create_playback_url

router = APIRouter(prefix="/v1/engine3", dependencies=[Depends(require_app_token)])
worker = APIRouter(prefix="/v1/worker/engine3", dependencies=[Depends(require_worker_token)])
logger = logging.getLogger(__name__)

PRIVACY = {"private", "unlisted", "public"}
STALE_AFTER = timedelta(minutes=45)
WRITER_KEY_ERROR = "Stick studio writer key is missing (GEMINI_API_KEY or CEREBRAS_API_KEY)"
ARTIFACT_EXPIRED = "The finished video is no longer available from GitHub (worker files expire after 90 days)."
_artifact_locks: dict[str, asyncio.Lock] = {}


def video_out(v: Engine3Video) -> dict:
    return {
        "id": str(v.id),
        "batch_id": str(v.batch_id),
        "position": v.position,
        "slug": v.slug,
        "type": v.type,
        "title": v.title or [],
        "subtitle": v.subtitle or "",
        "caption": v.caption or "",
        "tags": v.tags or [],
        "beats": v.beats or [],
        "status": v.status,
        "seconds": v.seconds,
        "error": v.error,
        "youtube": v.youtube or {},
        "created_at": v.created_at.isoformat() if v.created_at else None,
    }


def batch_out(b: Engine3Batch, videos: list[Engine3Video] | None = None) -> dict:
    items = sorted(videos or [], key=lambda v: v.position)
    return {
        "id": str(b.id),
        "niche": b.niche,
        "count": b.count,
        "status": b.status,
        "stage": b.stage,
        "progress": round(float(b.progress or 0.0), 3),
        "detail": b.detail,
        "error": b.error,
        "videos": [video_out(v) for v in items],
        "has_posting_sheet": bool(b.posting_sheet),
        "created_at": b.created_at.isoformat() if b.created_at else None,
        "updated_at": b.updated_at.isoformat() if b.updated_at else None,
    }


async def _batch_videos(session: AsyncSession, batch_id: UUID) -> list[Engine3Video]:
    rows = await session.scalars(select(Engine3Video).where(Engine3Video.batch_id == batch_id).order_by(Engine3Video.position.asc()))
    return list(rows.all())


# --- Worker wake-up -----------------------------------------------------------

async def _wake_worker(batch_id: str) -> dict:
    """Ask GitHub Actions to start the Engine 3 worker for a new batch.

    Never raises: the batch is already saved as queued, so it can still be picked
    up by a manual worker run or the fallback schedule when GitHub cannot start.
    """
    if not settings.github_engine2_token:
        logger.warning("Engine 3 worker wake skipped: GITHUB_ENGINE2_TOKEN is missing")
        return {
            "started": False,
            "detail": "GITHUB_ENGINE2_TOKEN is missing on the API server, so the worker was not started. "
                      "The batch stays queued until a worker run or the fallback schedule picks it up.",
        }
    workflow = settings.github_engine3_workflow
    ref = settings.github_engine3_ref
    try:
        async with engine2._github() as client:
            response = await client.post(
                f"/repos/{settings.github_engine2_repo}/actions/workflows/{workflow}/dispatches",
                json={"ref": ref, "inputs": {"batch_id": batch_id}},
            )
    except HTTPException as exc:
        return {"started": False, "detail": str(exc.detail)}
    except Exception as exc:
        logger.warning("Engine 3 worker wake failed (%s)", type(exc).__name__)
        return {
            "started": False,
            "detail": "Could not reach GitHub to start the Engine 3 worker (" + type(exc).__name__ + "). "
                      "The batch stays queued until a worker run picks it up.",
        }
    if response.is_success:
        return {"started": True, "ref": ref}
    code = response.status_code
    if code in (401, 403):
        detail = "GitHub refused to start the Engine 3 worker. Check that GITHUB_ENGINE2_TOKEN has Actions read and write access to the repository."
    elif code == 404:
        detail = f"GitHub could not find the Engine 3 workflow {workflow} on branch {ref}."
    else:
        detail = f"GitHub returned HTTP {code} while trying to start the Engine 3 worker."
    logger.warning("Engine 3 worker wake failed: %s", detail)
    return {"started": False, "detail": detail}


# --- App routes ---------------------------------------------------------------

@router.get("/status")
async def engine3_status():
    gemini_ready = bool(getattr(settings, "gemini_api_key", ""))
    return {
        "writer_ready": bool(gemini_ready or getattr(settings, "cerebras_api_key", "")),
        "gemini_writer": gemini_ready,
        "cerebras_fallback": bool(getattr(settings, "cerebras_api_key", "")),
        "groq_fallback": bool(getattr(settings, "groq_api_key", "")),
        "writer_model": (getattr(settings, "gemini_model", "") or "gemini-helium") if gemini_ready
        else (getattr(settings, "cerebras_model", "") or "gpt-oss-120b"),
        "default_niche": DEFAULT_NICHE,
        "estimate_only": True,
    }


@router.post("/batches", status_code=202)
async def create_batch(payload: dict = Body(...), session: AsyncSession = Depends(get_session)):
    if not (getattr(settings, "gemini_api_key", "") or getattr(settings, "cerebras_api_key", "")):
        raise HTTPException(424, WRITER_KEY_ERROR)
    niche = str(payload.get("niche") or "").strip()[:120] or DEFAULT_NICHE
    try:
        count = int(payload.get("count") or 3)
    except (TypeError, ValueError):
        raise HTTPException(422, "count must be a number from 1 to 10.")
    if count < 1 or count > 10:
        raise HTTPException(422, "count must be from 1 to 10.")
    batch = Engine3Batch(niche=niche, count=count, status="queued", stage="queued", progress=0.0, detail="Waiting for the worker.")
    session.add(batch)
    await session.commit()
    await session.refresh(batch)
    out = batch_out(batch, [])
    out["dispatch"] = await _wake_worker(str(batch.id))
    return out


@router.get("/batches")
async def list_batches(session: AsyncSession = Depends(get_session)):
    batches = list((await session.scalars(select(Engine3Batch).order_by(Engine3Batch.created_at.desc()).limit(15))).all())
    result = []
    for b in batches:
        result.append(batch_out(b, await _batch_videos(session, b.id)))
    return result


@router.get("/batches/{batch_id}")
async def get_batch(batch_id: UUID, session: AsyncSession = Depends(get_session)):
    batch = await session.get(Engine3Batch, batch_id)
    if batch is None:
        raise HTTPException(404, "Stick studio batch not found.")
    return batch_out(batch, await _batch_videos(session, batch_id))


@router.get("/batches/{batch_id}/posting-sheet.csv", response_class=PlainTextResponse)
async def posting_sheet(batch_id: UUID, session: AsyncSession = Depends(get_session)):
    batch = await session.get(Engine3Batch, batch_id)
    if batch is None or not batch.posting_sheet:
        raise HTTPException(404, "No posting sheet for this batch yet.")
    return PlainTextResponse(batch.posting_sheet, media_type="text/csv", headers={
        "Content-Disposition": f'attachment; filename="engine3-posting-sheet-{batch_id}.csv"'})


@router.get("/batches/{batch_id}/captions.md", response_class=PlainTextResponse)
async def captions_md(batch_id: UUID, session: AsyncSession = Depends(get_session)):
    batch = await session.get(Engine3Batch, batch_id)
    if batch is None or not batch.captions_md:
        raise HTTPException(404, "No captions file for this batch yet.")
    return PlainTextResponse(batch.captions_md, media_type="text/markdown")


# --- GitHub artifact videos ---------------------------------------------------

def _artifact_target(video: Engine3Video) -> tuple[int, str] | None:
    """Return (run_id, path inside the artifact) for a GitHub artifact video."""
    value = video.output_url or ""
    if not value.startswith(ARTIFACT_SCHEME):
        return None
    run_part, _, rel = value[len(ARTIFACT_SCHEME):].partition("/")
    parts = [p for p in rel.split("/") if p not in ("", ".", "..")]
    if not run_part.isdigit() or not parts:
        return None
    return int(run_part), "/".join(parts)


def _artifact_error(response: httpx.Response, action: str) -> None:
    if response.is_success:
        return
    code = response.status_code
    if code in (401, 403):
        raise HTTPException(424, f"GitHub refused to {action}. Check that GITHUB_ENGINE2_TOKEN is valid and has Actions read access to the repository.")
    if code == 404:
        raise HTTPException(404, f"GitHub could not find the Engine 3 worker run or its artifact while trying to {action}.")
    raise HTTPException(502, f"GitHub returned HTTP {code} while trying to {action}.")


def _extract_artifact(zip_path: Path, target: Path, rel: str) -> None:
    with zipfile.ZipFile(zip_path) as archive:
        member = next((name for name in archive.namelist() if name == rel or name.endswith("/" + rel)), None)
        if member is None:
            raise HTTPException(404, "The GitHub artifact does not contain this video file.")
        partial = target.with_suffix(".part")
        with archive.open(member) as source, partial.open("wb") as destination:
            shutil.copyfileobj(source, destination, 1024 * 1024)
        partial.replace(target)


async def _ensure_artifact_video(video: Engine3Video) -> Path:
    """Download one Engine 3 mp4 from the GitHub run artifact and cache it."""
    info = _artifact_target(video)
    if info is None:
        raise HTTPException(409, "This video has no stored file.")
    run_id, rel = info
    root = Path(settings.engine3_cache_dir)
    root.mkdir(parents=True, exist_ok=True)
    target = root / str(run_id) / rel
    if target.is_file() and target.stat().st_size > 0:
        return target
    lock = _artifact_locks.setdefault(f"{run_id}:{rel}", asyncio.Lock())
    async with lock:
        if target.is_file() and target.stat().st_size > 0:
            return target
        if not settings.github_engine2_token:
            raise HTTPException(424, "Engine 3 videos are not set up on the server yet: GITHUB_ENGINE2_TOKEN is missing.")
        repo = settings.github_engine2_repo
        async with engine2._github() as client:
            listing = await client.get(f"/repos/{repo}/actions/runs/{run_id}/artifacts")
            _artifact_error(listing, "list the worker files")
            artifacts = listing.json().get("artifacts", [])
            # Look for this video's own artifact first (it appears as soon as the
            # video is rendered), then fall back to the batch artifact at run end.
            artifact = None
            expired = False
            for name in (video_artifact_name(rel), ARTIFACT_NAME):
                matches = [a for a in artifacts if a.get("name") == name]
                live = next((a for a in matches if not a.get("expired")), None)
                if live is not None:
                    artifact = live
                    break
                if matches:
                    expired = True
            if artifact is None:
                if expired:
                    raise HTTPException(404, ARTIFACT_EXPIRED)
                run_response = await client.get(f"/repos/{repo}/actions/runs/{run_id}")
                _artifact_error(run_response, "read the worker run")
                if run_response.json().get("status") != "completed":
                    raise HTTPException(409, "This video is still being saved by the GitHub run. Try again in a minute.")
                raise HTTPException(404, ARTIFACT_EXPIRED)
            target.parent.mkdir(parents=True, exist_ok=True)
            with tempfile.NamedTemporaryFile(dir=target.parent, suffix=".zip", delete=False) as handle:
                zip_path = Path(handle.name)
            try:
                # httpx drops the Authorization header when GitHub redirects to its storage host.
                async with client.stream("GET", f"/repos/{repo}/actions/artifacts/{artifact['id']}/zip", follow_redirects=True) as download:
                    _artifact_error(download, "download the finished video")
                    with zip_path.open("wb") as out:
                        async for chunk in download.aiter_bytes(256 * 1024):
                            out.write(chunk)
                await asyncio.to_thread(_extract_artifact, zip_path, target, rel)
            finally:
                zip_path.unlink(missing_ok=True)
    return target


@router.get("/videos/{video_id}/video")
async def video_file(video_id: UUID, session: AsyncSession = Depends(get_session)):
    video = await session.get(Engine3Video, video_id)
    if video is None:
        raise HTTPException(404, "Video not found.")
    if video.status != "ready":
        raise HTTPException(409, "This video is not ready yet.")
    if _artifact_target(video) is not None:
        return FileResponse(await _ensure_artifact_video(video), media_type="video/mp4")
    if video.storage_key:
        try:
            return RedirectResponse(create_playback_url(video.storage_key, 3600))
        except Exception as exc:
            if not video.output_url:
                raise HTTPException(503, "Could not create a playback URL: " + type(exc).__name__)
    if video.output_url:
        return RedirectResponse(video.output_url)
    raise HTTPException(409, "This video has no stored file.")


async def _download_video(video: Engine3Video) -> Path:
    if _artifact_target(video) is not None:
        return await _ensure_artifact_video(video)
    if video.storage_key:
        url = create_playback_url(video.storage_key, 3600)
    elif video.output_url:
        url = video.output_url
    else:
        raise HTTPException(409, "This video has no stored file.")
    handle = tempfile.NamedTemporaryFile(suffix=".mp4", delete=False)
    path = Path(handle.name)
    handle.close()
    try:
        async with httpx.AsyncClient(timeout=httpx.Timeout(180.0, connect=30.0), follow_redirects=True) as client:
            async with client.stream("GET", url) as response:
                if response.status_code != 200:
                    raise HTTPException(502, f"Could not download the video file (HTTP {response.status_code}).")
                with path.open("wb") as out:
                    async for chunk in response.aiter_bytes(1024 * 256):
                        out.write(chunk)
    except HTTPException:
        path.unlink(missing_ok=True)
        raise
    except Exception as exc:
        path.unlink(missing_ok=True)
        raise HTTPException(502, "Could not download the video file: " + type(exc).__name__)
    return path


@router.post("/videos/{video_id}/publish")
async def publish_video(video_id: UUID, payload: dict = Body(...), session: AsyncSession = Depends(get_session)):
    video = await session.get(Engine3Video, video_id)
    if video is None:
        raise HTTPException(404, "Video not found.")
    if video.status != "ready":
        raise HTTPException(409, "Only finished videos can be uploaded.")
    existing = (video.youtube or {}).get("video_id")
    if existing:
        return {**(video.youtube or {}), "already_published": True}
    title = str(payload.get("title") or "").strip()
    if not title:
        raise HTTPException(422, "A YouTube title is required.")
    privacy = str(payload.get("privacy_status") or "private")
    if privacy not in PRIVACY:
        raise HTTPException(422, "privacy_status must be private, unlisted or public.")
    metadata = {
        "title": title[:100],
        "description": str(payload.get("description") or "")[:5000],
        "tags": [str(tag).strip().lstrip("#")[:30] for tag in (payload.get("tags") or []) if str(tag).strip()][:30],
        "privacy_status": privacy,
        "category_id": "27",  # Education
    }
    credentials = await _load_credentials(session, payload.get("channel_id"))
    path = await _download_video(video)
    try:
        try:
            result = await asyncio.to_thread(upload_video, credentials, str(path), metadata)
        except YouTubeConfigurationError as exc:
            raise HTTPException(503, str(exc))
        except Exception as exc:
            logger.exception("Engine 3 upload failed video=%s (%s)", video_id, type(exc).__name__)
            raise HTTPException(502, "YouTube rejected or interrupted the upload: " + type(exc).__name__)
    finally:
        path.unlink(missing_ok=True)
    stored = {**result, "requested_privacy": privacy, "channel_id": payload.get("channel_id"), "uploaded_at": datetime.now(timezone.utc).isoformat()}
    video.youtube = stored
    await session.commit()
    return {**stored, "already_published": False}


@router.get("/estimate")
async def earnings_estimate(per_day: int = 3, views: str = ""):
    parsed: list[int] = []
    for part in views.split(","):
        part = part.strip()
        if part.isdigit():
            parsed.append(int(part))
    data = estimate(per_day=per_day, views=parsed or None)
    return data


# --- Worker routes ------------------------------------------------------------

def _to_float(value) -> float | None:
    try:
        return round(float(value), 1)
    except (TypeError, ValueError):
        return None


async def _upsert_videos(session: AsyncSession, batch: Engine3Batch, items: list[dict]) -> None:
    existing = {v.position: v for v in await _batch_videos(session, batch.id)}
    for item in items or []:
        if not isinstance(item, dict):
            continue
        try:
            position = int(item.get("position") or 0)
        except (TypeError, ValueError):
            continue
        if position < 1:
            continue
        row = existing.get(position)
        if row is None:
            row = Engine3Video(batch_id=batch.id, position=position)
            session.add(row)
            existing[position] = row
        data = item.get("video")
        if isinstance(data, dict):
            row.slug = str(data.get("slug") or row.slug or f"video-{position}")[:120]
            row.type = str(data.get("TYPE") or data.get("type") or "")[:120]
            row.title = list(data.get("TITLE") or data.get("title") or [])[:2]
            row.subtitle = str(data.get("SUBTITLE") or data.get("subtitle") or "")[:80]
            row.caption = str(data.get("CAPTION") or data.get("caption") or "")
            row.tags = list(data.get("TAGS") or data.get("tags") or [])
            row.beats = list(data.get("BEATS") or data.get("beats") or [])
        status = item.get("status")
        if isinstance(status, str) and status:
            row.status = status[:20]
        seconds = _to_float(item.get("seconds"))
        if seconds is not None:
            row.seconds = seconds
        if item.get("storage_key"):
            row.storage_key = str(item["storage_key"])[:500]
        if item.get("output_url"):
            row.output_url = str(item["output_url"])
        if "error" in item:
            row.error = str(item.get("error"))[:2000] if item.get("error") else None
        if isinstance(item.get("youtube"), dict) and item["youtube"]:
            row.youtube = item["youtube"]


@worker.post("/claim")
async def claim_batch(payload: dict = Body(...), session: AsyncSession = Depends(get_session)):
    now = datetime.now(timezone.utc)
    stale = now - STALE_AFTER
    batch = await session.scalar(
        select(Engine3Batch)
        .where((Engine3Batch.status == "queued")
               | ((Engine3Batch.status == "processing") & (Engine3Batch.updated_at < stale)))
        .order_by(Engine3Batch.created_at.asc())
        .with_for_update(skip_locked=True)
        .limit(1)
    )
    if batch is None:
        return None
    batch.status = "processing"
    batch.stage = "writing"
    batch.worker_id = str(payload.get("worker_id") or "worker")
    batch.detail = "Writing scripts."
    batch.error = None
    batch.updated_at = now
    history_rows = await session.scalars(
        select(Engine3Video)
        .where(Engine3Video.batch_id != batch.id, Engine3Video.title.is_not(None))
        .order_by(Engine3Video.created_at.desc())
        .limit(300)
    )
    history = [" ".join(v.title or []) for v in history_rows.all() if v.title]
    await session.commit()
    return {
        "id": str(batch.id),
        "niche": batch.niche,
        "count": batch.count,
        "history": history,
        "handle": getattr(settings, "engine3_handle", "") or "",
    }


async def _worker_batch(session: AsyncSession, batch_id: UUID, worker_id: str) -> Engine3Batch:
    batch = await session.get(Engine3Batch, batch_id)
    if batch is None:
        raise HTTPException(404, "Batch not found.")
    if batch.worker_id != str(worker_id):
        raise HTTPException(409, "This batch is not leased to this worker.")
    return batch


@worker.post("/{batch_id}/progress")
async def batch_progress(batch_id: UUID, payload: dict = Body(...), session: AsyncSession = Depends(get_session)):
    batch = await _worker_batch(session, batch_id, payload.get("worker_id") or "")
    if payload.get("stage"):
        batch.stage = str(payload["stage"])[:40]
    if payload.get("detail"):
        batch.detail = str(payload["detail"])[:500]
    if payload.get("progress") is not None:
        try:
            batch.progress = max(0.0, min(1.0, float(payload["progress"])))
        except (TypeError, ValueError):
            pass
    batch.updated_at = datetime.now(timezone.utc)
    await _upsert_videos(session, batch, payload.get("videos") or [])
    await session.commit()
    return {"ok": True, "progress": batch.progress}


@worker.post("/{batch_id}/complete")
async def complete_batch(batch_id: UUID, payload: dict = Body(...), session: AsyncSession = Depends(get_session)):
    batch = await _worker_batch(session, batch_id, payload.get("worker_id") or "")
    await _upsert_videos(session, batch, payload.get("videos") or [])
    batch.status = "completed"
    batch.stage = "done"
    batch.progress = 1.0
    batch.detail = "Batch ready. Nothing was posted."
    batch.posting_sheet = str(payload.get("posting_sheet") or "") or None
    batch.captions_md = str(payload.get("captions_md") or "") or None
    batch.error = None
    batch.updated_at = datetime.now(timezone.utc)
    await session.commit()
    return {"ok": True, "batch_id": str(batch.id)}


@worker.post("/{batch_id}/fail")
async def fail_batch(batch_id: UUID, payload: dict = Body(...), session: AsyncSession = Depends(get_session)):
    batch = await _worker_batch(session, batch_id, payload.get("worker_id") or "")
    await _upsert_videos(session, batch, payload.get("videos") or [])
    batch.status = "failed"
    batch.stage = "failed"
    batch.error = str(payload.get("reason") or "Batch failed")[:2000]
    batch.detail = batch.error
    batch.updated_at = datetime.now(timezone.utc)
    await session.commit()
    return {"ok": True, "batch_id": str(batch.id)}
