"""First-party YouTube OAuth and durable publishing queue."""
import asyncio
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo
from urllib.parse import urlsplit, urlunsplit, parse_qsl, urlencode
from uuid import UUID

from fastapi import APIRouter, Body, Depends, HTTPException
from itsdangerous import BadSignature, SignatureExpired, URLSafeTimedSerializer
from sqlalchemy import select, or_
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.db import get_session
from app.models import JobStatus, VideoJob, YouTubeConnection, YouTubePublishTask, SyncralControl, SyncralPublishSlot
from app.security import require_app_token, require_worker_token
from app.storage import create_playback_url
from app.adapters.youtube_publish import YouTubeConfigurationError, channel_identity, decrypt_credentials, encrypt_credentials, oauth_flow, video_status

protected = APIRouter(prefix="/v1", dependencies=[Depends(require_app_token)])
public = APIRouter()
worker = APIRouter(prefix="/v1/worker", dependencies=[Depends(require_worker_token)])


def _signer():
    if not settings.youtube_oauth_state_secret:
        raise HTTPException(503, "YOUTUBE_OAUTH_STATE_SECRET is not configured")
    return URLSafeTimedSerializer(settings.youtube_oauth_state_secret, salt="yapspawn-youtube-oauth")


@protected.get("/youtube/connect")
async def youtube_connect():
    try:
        flow = oauth_flow()
        url, state = flow.authorization_url(access_type="offline", include_granted_scopes="true", prompt="consent")
        parts = urlsplit(url)
        query = dict(parse_qsl(parts.query, keep_blank_values=True))
        query["state"] = _signer().dumps(state)
        return {"authorization_url": urlunsplit((parts.scheme, parts.netloc, parts.path, urlencode(query), parts.fragment))}
    except YouTubeConfigurationError as exc:
        raise HTTPException(503, str(exc))


@public.get("/auth/youtube/callback")
@public.get("/oauth/youtube/callback")
@public.get("/v1/youtube/oauth/callback")
async def youtube_oauth_callback(code: str, state: str, session: AsyncSession = Depends(get_session)):
    try:
        _signer().loads(state, max_age=600)
        flow = oauth_flow(state=state)
        # Pin the token exchange to the exact redirect URI used by the
        # authorization request. Google requires byte-for-byte URI matching.
        flow.fetch_token(code=code, redirect_uri=settings.youtube_oauth_redirect_uri)
        credentials = flow.credentials
        identity = await __import__("asyncio").to_thread(channel_identity, credentials)
        encrypted = encrypt_credentials(credentials)
        row = await session.scalar(select(YouTubeConnection).where(YouTubeConnection.channel_id == identity["channel_id"]))
        if row is None:
            row = YouTubeConnection(channel_id=identity["channel_id"], channel_title=identity["channel_title"], encrypted_credentials=encrypted)
            session.add(row)
        else:
            row.channel_title = identity["channel_title"]
            row.encrypted_credentials = encrypted
        await session.commit()
        return {"connected": True, **identity, "message": "YouTube channel connected. Return to Syncral."}
    except (BadSignature, SignatureExpired):
        raise HTTPException(400, "YouTube authorization state is invalid or expired")
    except YouTubeConfigurationError as exc:
        raise HTTPException(503, str(exc))
    except Exception as exc:
        # Surface Google's non-secret OAuth error code/description so a failed
        # exchange can be diagnosed without logging authorization codes,
        # access tokens, refresh tokens, client secrets, or full callback URLs.
        error_code = getattr(exc, "error", None)
        error_description = getattr(exc, "description", None)
        safe_detail = str(error_description or error_code or type(exc).__name__)[:240]
        raise HTTPException(502, "YouTube authorization failed: " + safe_detail)


@protected.get("/youtube/connections")
async def youtube_connections(session: AsyncSession = Depends(get_session)):
    rows = await session.scalars(select(YouTubeConnection).order_by(YouTubeConnection.connected_at.desc()))
    return [{"channel_id": r.channel_id, "channel_title": r.channel_title, "connected_at": r.connected_at.isoformat()} for r in rows]


@protected.delete("/youtube/connections/{channel_id}")
async def youtube_disconnect(channel_id: str, session: AsyncSession = Depends(get_session)):
    row = await session.scalar(select(YouTubeConnection).where(YouTubeConnection.channel_id == channel_id))
    if row is None:
        raise HTTPException(404, "YouTube channel connection not found")
    await session.delete(row)
    await session.commit()
    return {"disconnected": True, "channel_id": channel_id}


@protected.post("/jobs/{job_id}/publish/youtube", status_code=202)
async def publish_youtube(job_id: UUID, payload: dict = Body(...), session: AsyncSession = Depends(get_session)):
    control = await session.get(SyncralControl, "default")
    if control is None or not control.activated or control.paused:
        raise HTTPException(409, "Activate Syncral before publishing")
    job = await session.get(VideoJob, job_id)
    if job is None:
        raise HTTPException(404, "Job not found")
    if job.status != JobStatus.completed or not (job.result_json or {}).get("storage_key"):
        raise HTTPException(409, "Only completed jobs with a stored clip can be published")
    channel_id = str(payload.get("channel_id") or "")
    connection = await session.scalar(select(YouTubeConnection).where(YouTubeConnection.channel_id == channel_id))
    if connection is None:
        raise HTTPException(400, "Connect a YouTube channel before publishing")

    existing = await session.scalar(select(YouTubePublishTask).where(
        YouTubePublishTask.job_id == job_id,
        YouTubePublishTask.channel_id == channel_id,
        YouTubePublishTask.status.in_(["queued", "processing", "completed"]),
    ).order_by(YouTubePublishTask.created_at.desc()))
    if existing:
        return {"task_id": str(existing.id), "status": existing.status, "video_id": existing.video_id, "already_queued": True}

    publish_at = payload.get("publish_at")
    if publish_at:
        try:
            scheduled = datetime.fromisoformat(str(publish_at).replace("Z", "+00:00"))
            if scheduled.tzinfo is None or scheduled <= datetime.now(timezone.utc):
                raise ValueError()
        except ValueError:
            raise HTTPException(400, "publish_at must be a future ISO-8601 timestamp with timezone")

    privacy = payload.get("privacy_status") or ("private" if publish_at else "public")
    if privacy not in {"private", "unlisted", "public"}:
        raise HTTPException(400, "privacy_status must be private, unlisted or public")
    metadata = {
        "title": str(payload.get("title") or (job.result_json or {}).get("title") or "Syncral entertainment highlight")[:100],
        "description": str(payload.get("description") or (job.result_json or {}).get("caption") or "")[:5000],
        "tags": [str(tag)[:30] for tag in (payload.get("tags") or [])[:500]],
        "privacy_status": privacy,
        "publish_at": publish_at,
        "notify_subscribers": bool(payload.get("notify_subscribers", False)),
    }
    task = YouTubePublishTask(job_id=job_id, channel_id=channel_id, metadata_json=metadata, status="queued")
    session.add(task)
    await session.commit()
    await session.refresh(task)
    return {"task_id": str(task.id), "status": task.status, "message": "YouTube upload queued for the remote media worker."}


@protected.get("/youtube/publish-tasks/{task_id}")
async def youtube_publish_task(task_id: UUID, session: AsyncSession = Depends(get_session)):
    task = await session.get(YouTubePublishTask, task_id)
    if task is None:
        raise HTTPException(404, "YouTube publishing task not found")
    return {
        "task_id": str(task.id), "job_id": str(task.job_id), "channel_id": task.channel_id,
        "status": task.status, "attempts": task.attempts, "video_id": task.video_id,
        "result": task.result_json or {}, "failure_reason": task.failure_reason,
        "created_at": task.created_at.isoformat(),
    }


@protected.get("/youtube/videos/{video_id}/status")
async def youtube_video_status(video_id: str, channel_id: str, session: AsyncSession = Depends(get_session)):
    connection = await session.scalar(select(YouTubeConnection).where(YouTubeConnection.channel_id == channel_id))
    if connection is None:
        raise HTTPException(404, "YouTube channel connection not found")
    try:
        credentials = decrypt_credentials(connection.encrypted_credentials)
        if credentials.expired and credentials.refresh_token:
            from google.auth.transport.requests import Request as GoogleRequest
            await asyncio.to_thread(credentials.refresh, GoogleRequest())
            connection.encrypted_credentials = encrypt_credentials(credentials)
            await session.commit()
        return await asyncio.to_thread(video_status, credentials, video_id)
    except YouTubeConfigurationError as exc:
        raise HTTPException(503, str(exc))
    except Exception as exc:
        raise HTTPException(502, "Could not retrieve YouTube processing status: " + type(exc).__name__)


@worker.post("/youtube/claim")
async def claim_youtube_publish(payload: dict = Body(...), session: AsyncSession = Depends(get_session)):
    control = await session.get(SyncralControl, "default")
    if control is None or not control.activated or control.paused:
        return None
    now = datetime.now(timezone.utc)
    task = await session.scalar(
        select(YouTubePublishTask)
        .where(or_(YouTubePublishTask.status == "queued",
                   (YouTubePublishTask.status == "processing") & (YouTubePublishTask.lease_expires_at < now)))
        .order_by(YouTubePublishTask.created_at.asc())
        .with_for_update(skip_locked=True).limit(1)
    )
    if task is None:
        return None
    metadata = task.metadata_json or {}
    if metadata.get("autonomous"):
        control = await session.get(SyncralControl, "default")
        slot_time = metadata.get("scheduled_slot")
        local_now = datetime.now(ZoneInfo(control.timezone_name or "Africa/Lagos")) if control else None
        scheduled_date = metadata.get("scheduled_date")
        missed = False
        if local_now is not None and scheduled_date == local_now.date().isoformat() and slot_time:
            hour, minute = map(int, slot_time.split(":"))
            due = local_now.replace(hour=hour, minute=minute, second=0, microsecond=0)
            missed = local_now - due > timedelta(minutes=20)
        if control is None or not control.activated or control.paused or slot_time not in (control.schedule_slots or []) or scheduled_date != (local_now.date().isoformat() if local_now else None) or missed:
            task.status = "cancelled"
            task.failure_reason = "Owner paused Syncral, changed the schedule, or the publishing window expired"
            slot = await session.scalar(select(SyncralPublishSlot).where(SyncralPublishSlot.publish_task_id == task.id))
            if slot is not None:
                slot.status = "cancelled"
                slot.reason = task.failure_reason
            await session.commit()
            return None
    connection = await session.scalar(select(YouTubeConnection).where(YouTubeConnection.channel_id == task.channel_id))
    job = await session.get(VideoJob, task.job_id)
    if connection is None or job is None or not (job.result_json or {}).get("storage_key"):
        task.status = "failed"
        task.failure_reason = "YouTube connection or stored clip is no longer available"
        await session.commit()
        return None
    task.status = "processing"
    task.worker_id = str(payload.get("worker_id") or "worker")
    task.attempts += 1
    task.lease_expires_at = now + timedelta(hours=1)
    media_url = create_playback_url(job.result_json["storage_key"], 3600)
    response = {
        "task_id": str(task.id), "worker_id": task.worker_id, "media_url": media_url,
        "encrypted_credentials": connection.encrypted_credentials,
        "metadata": task.metadata_json or {},
    }
    await session.commit()
    return response


@worker.post("/youtube/{task_id}/heartbeat")
async def heartbeat_youtube_publish(task_id: UUID, payload: dict = Body(...), session: AsyncSession = Depends(get_session)):
    task = await session.get(YouTubePublishTask, task_id)
    if task is None or task.status != "processing" or task.worker_id != payload.get("worker_id"):
        raise HTTPException(409, "YouTube publishing task is not leased to this worker")
    task.lease_expires_at = datetime.now(timezone.utc) + timedelta(hours=1)
    await session.commit()
    return {"ok": True}


@worker.post("/youtube/{task_id}/complete")
async def complete_youtube_publish(task_id: UUID, payload: dict = Body(...), session: AsyncSession = Depends(get_session)):
    task = await session.get(YouTubePublishTask, task_id)
    if task is None or task.status != "processing" or task.worker_id != payload.get("worker_id"):
        raise HTTPException(409, "YouTube publishing task is not leased to this worker")
    result = payload.get("result") or {}
    task.status = "completed"
    task.video_id = str(result.get("video_id") or "")
    task.result_json = result
    task.failure_reason = None
    task.lease_expires_at = None
    slot = await session.scalar(select(SyncralPublishSlot).where(SyncralPublishSlot.publish_task_id == task.id))
    if slot is not None:
        slot.status = "published"
    job = await session.get(VideoJob, task.job_id)
    if job is not None:
        job.result_json = {**(job.result_json or {}), "youtube": {**result, "channel_id": task.channel_id, "uploaded_at": datetime.now(timezone.utc).isoformat()}}
    await session.commit()
    return {"ok": True, "task_id": str(task.id), "video_id": task.video_id}


@worker.post("/youtube/{task_id}/fail")
async def fail_youtube_publish(task_id: UUID, payload: dict = Body(...), session: AsyncSession = Depends(get_session)):
    task = await session.get(YouTubePublishTask, task_id)
    if task is None or task.status != "processing" or task.worker_id != payload.get("worker_id"):
        raise HTTPException(409, "YouTube publishing task is not leased to this worker")
    task.failure_reason = str(payload.get("reason") or "Upload failed")[:1200]
    task.lease_expires_at = None
    if task.attempts < 3:
        task.status = "queued"
        task.worker_id = None
    else:
        task.status = "failed"
    slot = await session.scalar(select(SyncralPublishSlot).where(SyncralPublishSlot.publish_task_id == task.id))
    if slot is not None:
        slot.status = "retrying" if task.status == "queued" else "failed"
        slot.reason = task.failure_reason
    await session.commit()
    return {"ok": True, "task_id": str(task.id), "status": task.status}
