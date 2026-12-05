"""First-party YouTube OAuth and publishing routes."""
import asyncio
import os
import tempfile
from datetime import datetime, timezone
from urllib.parse import urlsplit, urlunsplit, parse_qsl, urlencode
from uuid import UUID

import httpx
from fastapi import APIRouter, Body, Depends, HTTPException, Request
from itsdangerous import BadSignature, SignatureExpired, URLSafeTimedSerializer
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.db import get_session
from app.models import JobStatus, VideoJob, YouTubeConnection
from app.security import require_app_token
from app.storage import create_playback_url
from app.adapters.youtube_publish import (
    YouTubeConfigurationError, channel_identity, decrypt_credentials,
    encrypt_credentials, oauth_flow, upload_video, video_status,
)

protected = APIRouter(prefix="/v1", dependencies=[Depends(require_app_token)])
public = APIRouter()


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


@public.get("/v1/youtube/oauth/callback")
async def youtube_oauth_callback(code: str, state: str, session: AsyncSession = Depends(get_session)):
    try:
        _signer().loads(state, max_age=600)
        flow = oauth_flow(state=state)
        flow.fetch_token(code=code)
        credentials = flow.credentials
        identity = await asyncio.to_thread(channel_identity, credentials)
        encrypted = encrypt_credentials(credentials)
        row = await session.scalar(select(YouTubeConnection).where(YouTubeConnection.channel_id == identity["channel_id"]))
        if row is None:
            row = YouTubeConnection(channel_id=identity["channel_id"], channel_title=identity["channel_title"], encrypted_credentials=encrypted)
            session.add(row)
        else:
            row.channel_title = identity["channel_title"]
            row.encrypted_credentials = encrypted
        await session.commit()
        return {"connected": True, **identity, "message": "YouTube channel connected. Return to YAPSPAWN."}
    except (BadSignature, SignatureExpired):
        raise HTTPException(400, "YouTube authorization state is invalid or expired")
    except YouTubeConfigurationError as exc:
        raise HTTPException(503, str(exc))
    except Exception as exc:
        raise HTTPException(502, "YouTube authorization failed: " + type(exc).__name__)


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


@protected.post("/jobs/{job_id}/publish/youtube")
async def publish_youtube(job_id: UUID, payload: dict = Body(...), session: AsyncSession = Depends(get_session)):
    job = await session.get(VideoJob, job_id)
    if job is None:
        raise HTTPException(404, "Job not found")
    if job.status != JobStatus.completed or not (job.result_json or {}).get("storage_key"):
        raise HTTPException(409, "Only completed jobs with a stored clip can be published")
    existing = (job.result_json or {}).get("youtube")
    if existing and existing.get("video_id"):
        return {"ok": True, "already_uploaded": True, **existing}

    channel_id = str(payload.get("channel_id") or "")
    connection = await session.scalar(select(YouTubeConnection).where(YouTubeConnection.channel_id == channel_id))
    if connection is None:
        raise HTTPException(400, "Connect a YouTube channel before publishing")

    publish_at = payload.get("publish_at")
    if publish_at:
        try:
            scheduled = datetime.fromisoformat(str(publish_at).replace("Z", "+00:00"))
            if scheduled.tzinfo is None or scheduled <= datetime.now(timezone.utc):
                raise ValueError()
        except ValueError:
            raise HTTPException(400, "publish_at must be a future ISO-8601 timestamp with timezone")

    metadata = {
        "title": payload.get("title") or (job.result_json or {}).get("title") or "YAPSPAWN gaming clip",
        "description": payload.get("description") or (job.result_json or {}).get("caption") or "",
        "tags": payload.get("tags") or [],
        "privacy_status": payload.get("privacy_status") or ("private" if publish_at else "public"),
        "publish_at": publish_at,
        "notify_subscribers": bool(payload.get("notify_subscribers", False)),
    }
    if metadata["privacy_status"] not in {"private", "unlisted", "public"}:
        raise HTTPException(400, "privacy_status must be private, unlisted or public")

    media_path = None
    try:
        media_url = create_playback_url((job.result_json or {})["storage_key"], 3600)
        async with httpx.AsyncClient(timeout=httpx.Timeout(120.0, connect=20.0), follow_redirects=True) as client:
            async with client.stream("GET", media_url) as response:
                response.raise_for_status()
                with tempfile.NamedTemporaryFile(suffix=".mp4", delete=False) as media_file:
                    media_path = media_file.name
                    total = 0
                    async for chunk in response.aiter_bytes(1024 * 1024):
                        total += len(chunk)
                        if total > 512 * 1024 * 1024:
                            raise HTTPException(413, "Clip exceeds the 512 MB upload limit")
                        media_file.write(chunk)
        credentials = decrypt_credentials(connection.encrypted_credentials)
        if credentials.expired and credentials.refresh_token:
            from google.auth.transport.requests import Request as GoogleRequest
            await asyncio.to_thread(credentials.refresh, GoogleRequest())
        result = await asyncio.to_thread(upload_video, credentials, media_path, metadata)
        connection.encrypted_credentials = encrypt_credentials(credentials)
        job.result_json = {**(job.result_json or {}), "youtube": {**result, "channel_id": channel_id, "uploaded_at": datetime.now(timezone.utc).isoformat()}}
        await session.commit()
        return {"ok": True, **job.result_json["youtube"]}
    except HTTPException:
        raise
    except YouTubeConfigurationError as exc:
        raise HTTPException(503, str(exc))
    except Exception as exc:
        raise HTTPException(502, "YouTube upload failed: " + type(exc).__name__)
    finally:
        if media_path and os.path.exists(media_path):
            os.unlink(media_path)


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
        raise HTTPException(502, "Could not retrieve YouTube status: " + type(exc).__name__)
