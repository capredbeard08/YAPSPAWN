"""Weekly batch for Engine 2.

Drafts are written one at a time and reviewed. Approved films wait in a queue; a
"tick" renders them one after another (the renderer can only run one film at a
time) and uploads each finished film right away. Films meant for release at a set
time are uploaded as private with YouTube's own scheduled release time, so nothing
has to be running at the moment of release.

A tick runs whenever the app is opened, and can also be triggered by a free
external pinger through /tick-external with a secret token, which lets the queue
keep moving overnight.
"""
from __future__ import annotations

import asyncio
import hmac
import json
import logging
from datetime import datetime, timedelta, timezone
from uuid import uuid4

from fastapi import APIRouter, Body, Depends, Header, HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app import engine2
from app.config import settings
from app.db import SessionLocal, get_session
from app.engine2 import clean_text as _clean
from app.engine2_generate import generate
from app.models import Engine2Job, utcnow
from app.security import require_app_token

router = APIRouter(prefix="/v1/engine2/queue", dependencies=[Depends(require_app_token)])
external = APIRouter(prefix="/v1/engine2/queue")
logger = logging.getLogger(__name__)

RELEASES = {"private", "unlisted", "public", "scheduled"}
MAX_ATTEMPTS = 2
RENDER_TIMEOUT = timedelta(minutes=120)
START_EARLY = timedelta(hours=24)  # start rendering a scheduled film at most a day before release (artifacts expire after 7 days)
MIN_LEAD = timedelta(minutes=10)

_tick_lock = asyncio.Lock()
_tasks: set[asyncio.Task] = set()


def _aware(value: datetime | None) -> datetime | None:
    if value is not None and value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value


def _parse_when(value: object) -> datetime | None:
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        raise HTTPException(422, "Dates must look like 2026-12-21T09:00:00Z.")
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)


def summary(job: Engine2Job) -> dict:
    spec = json.loads(job.spec_json or "{}")
    publish = json.loads(job.publish_json or "{}")
    scenes = (spec.get("scene_plan") or {}).get("scenes") or []
    publish_at = _aware(job.publish_at)
    return {
        "id": job.id,
        "topic": job.topic,
        "status": job.status,
        "title": publish.get("title") or job.topic,
        "narration": spec.get("narration", ""),
        "scenes": [{"title": s.get("title", ""), "text": s.get("narration_excerpt", "")} for s in scenes],
        "privacy": job.privacy,
        "publish_at": publish_at.isoformat() if publish_at else None,
        "run_id": job.run_id,
        "error": job.error,
        "video_url": job.video_url,
        "applied_privacy": job.applied_privacy,
        "attempts": job.attempts,
    }


async def _get(session: AsyncSession, job_id: str) -> Engine2Job:
    job = await session.get(Engine2Job, job_id)
    if job is None:
        raise HTTPException(404, "That film is not in the queue.")
    return job


# --- Drafts and approval -------------------------------------------------------

@router.get("")
async def list_jobs(session: AsyncSession = Depends(get_session)):
    rows = (await session.scalars(select(Engine2Job).order_by(Engine2Job.created_at.desc()).limit(60))).all()
    result = [summary(job) for job in rows]  # read the rows before the rollback expires them
    await session.rollback()
    return result


def _apply_draft(job: Engine2Job, result: dict) -> None:
    job.topic = result["topic"][:255]
    job.spec_json = json.dumps(result["spec"], ensure_ascii=False)
    job.publish_json = json.dumps(result["publish"], ensure_ascii=False)


@router.post("/draft")
async def make_draft(payload: dict = Body(default={}), session: AsyncSession = Depends(get_session)):
    result = await generate(session, _clean(payload.get("topic"), 120) or None)
    job = Engine2Job(id=uuid4().hex, status="draft", topic="", spec_json="{}", publish_json="{}")
    _apply_draft(job, result)
    session.add(job)
    await session.commit()
    return summary(job)


@router.post("/{job_id}/swap")
async def swap_draft(job_id: str, payload: dict = Body(default={}), session: AsyncSession = Depends(get_session)):
    job = await _get(session, job_id)
    if job.status != "draft":
        raise HTTPException(409, "Only a draft can be swapped for a new topic.")
    result = await generate(session, _clean(payload.get("topic"), 120) or None)
    job = await _get(session, job_id)
    _apply_draft(job, result)
    await session.commit()
    return summary(job)


@router.post("/{job_id}/approve")
async def approve(job_id: str, payload: dict = Body(default={}), session: AsyncSession = Depends(get_session)):
    job = await _get(session, job_id)
    if job.status != "draft":
        raise HTTPException(409, "Only a draft can be approved.")
    release = str(payload.get("release") or "private")
    if release not in RELEASES:
        raise HTTPException(422, "release must be private, unlisted, public or scheduled.")
    when = _parse_when(payload.get("publish_at"))
    if release == "scheduled" and when is None:
        raise HTTPException(422, "A scheduled release needs a publish_at time.")
    job.status, job.privacy, job.publish_at = "queued", release, when if release == "scheduled" else None
    job.channel_id = _clean(payload.get("channel_id"), 64) or None
    await session.commit()
    return summary(job)


@router.post("/approve-all")
async def approve_all(payload: dict = Body(default={}), session: AsyncSession = Depends(get_session)):
    release = str(payload.get("release") or "private")
    if release not in RELEASES:
        raise HTTPException(422, "release must be private, unlisted, public or scheduled.")
    per_day = int(payload.get("per_day") or 1)
    if not 1 <= per_day <= 4:
        raise HTTPException(422, "per_day must be between 1 and 4.")
    start = _parse_when(payload.get("start_at")) or (utcnow() + timedelta(hours=1))
    start = max(start, utcnow() + MIN_LEAD)
    channel = _clean(payload.get("channel_id"), 64) or None
    drafts = (await session.scalars(select(Engine2Job).where(Engine2Job.status == "draft").order_by(Engine2Job.created_at))).all()
    interval = timedelta(hours=24 / per_day)
    for index, job in enumerate(drafts):
        job.status, job.privacy, job.channel_id = "queued", release, channel
        job.publish_at = start + interval * index if release == "scheduled" else None
    await session.commit()
    return {"approved": len(drafts)}


@router.post("/{job_id}/skip")
async def skip(job_id: str, session: AsyncSession = Depends(get_session)):
    job = await _get(session, job_id)
    if job.status not in {"draft", "queued", "failed"}:
        raise HTTPException(409, "That film is already in progress or finished.")
    job.status = "skipped"
    await session.commit()
    return summary(job)


@router.post("/{job_id}/retry")
async def retry(job_id: str, session: AsyncSession = Depends(get_session)):
    job = await _get(session, job_id)
    if job.status != "failed":
        raise HTTPException(409, "Only a failed film can be retried.")
    job.status, job.attempts, job.error, job.run_id = "queued", 0, None, None
    await session.commit()
    return summary(job)


# --- The tick: advance renders, upload finished films, start the next render ---------

def _fail_or_requeue(job: Engine2Job, reason: str) -> None:
    job.attempts += 1
    job.error = reason[:500]
    job.run_id = None
    job.status = "queued" if job.attempts < MAX_ATTEMPTS else "failed"


async def _advance_render(client, session: AsyncSession, job: Engine2Job, report: dict) -> None:
    repo = settings.github_engine2_repo
    if job.run_id is None:
        since = (_aware(job.updated_at) or utcnow()) - timedelta(seconds=30)
        for run in await engine2._dispatch_runs(client, per_page=5):
            created = engine2._parse_time(run.get("created_at"))
            if created is not None and created >= since:
                job.run_id = run["id"]
                break
        if job.run_id is None:
            if utcnow() - (_aware(job.updated_at) or utcnow()) > timedelta(minutes=10):
                _fail_or_requeue(job, "The render never appeared on GitHub.")
                report["failed"].append(job.id)
            return
    response = await client.get(f"/repos/{repo}/actions/runs/{job.run_id}")
    engine2._raise_for_github(response, "read the render")
    run = response.json()
    if run.get("status") == "completed":
        if run.get("conclusion") == "success":
            job.status, job.error = "rendered", None
        else:
            _fail_or_requeue(job, f"The render {run.get('conclusion') or 'stopped'}.")
            report["failed"].append(job.id)
    elif utcnow() - (_aware(job.updated_at) or utcnow()) > RENDER_TIMEOUT:
        _fail_or_requeue(job, "The render took too long.")
        report["failed"].append(job.id)


async def _upload(session: AsyncSession, job: Engine2Job, report: dict) -> None:
    publish = json.loads(job.publish_json or "{}")
    if job.run_id in engine2._published:  # never upload the same render twice
        known = engine2._published[job.run_id]
        job.status, job.video_id, job.video_url = "published", known.get("video_id"), known.get("url")
        job.applied_privacy = known.get("privacy_status")
        return
    credentials = await engine2._load_credentials(session, job.channel_id)
    path = await engine2._ensure_video(job.run_id)
    metadata = {
        "title": str(publish.get("title") or job.topic)[:100],
        "description": str(publish.get("description") or ""),
        "tags": [str(t) for t in (publish.get("tags") or [])],
        "category_id": "27",
    }
    if job.privacy == "scheduled":
        when = max(_aware(job.publish_at) or utcnow(), utcnow() + MIN_LEAD)
        metadata["publish_at"] = when.strftime("%Y-%m-%dT%H:%M:%SZ")
    else:
        metadata["privacy_status"] = job.privacy
    try:
        result = await asyncio.to_thread(engine2.upload_video, credentials, str(path), metadata)
    except Exception as exc:
        logger.exception("Engine 2 batch upload failed job=%s (%s)", job.id, type(exc).__name__)
        raise HTTPException(502, "YouTube rejected or interrupted the upload: " + type(exc).__name__)
    engine2._published[job.run_id] = {**result, "run_id": job.run_id}
    job.status, job.error = "published", None
    job.video_id, job.video_url, job.applied_privacy = result.get("video_id"), result.get("url"), result.get("privacy_status")
    report["published"].append(job.id)


async def tick(session: AsyncSession) -> dict:
    report: dict = {"published": [], "failed": [], "started": None, "notes": []}
    async with _tick_lock:
        try:
            client_cm = engine2._github()
        except HTTPException as exc:
            report["notes"].append(str(exc.detail))
            return report
        async with client_cm as client:
            # 1. follow renders that are in progress
            for job in (await session.scalars(select(Engine2Job).where(Engine2Job.status == "rendering"))).all():
                try:
                    await _advance_render(client, session, job, report)
                except HTTPException as exc:
                    report["notes"].append(str(exc.detail))
                await session.commit()
            # 2. upload finished films
            for job in (await session.scalars(select(Engine2Job).where(Engine2Job.status == "rendered").order_by(Engine2Job.created_at))).all():
                try:
                    await _upload(session, job, report)
                except HTTPException as exc:
                    _fail_or_requeue_upload(job, str(exc.detail))
                    report["failed"].append(job.id)
                await session.commit()
            # 3. start the next render when the renderer is free
            busy = (await session.scalars(select(Engine2Job.id).where(Engine2Job.status == "rendering").limit(1))).first()
            if busy:
                return report
            if any(run.get("status") in engine2.ACTIVE for run in await engine2._dispatch_runs(client)):
                report["notes"].append("Waiting: another render is running.")
                return report
            now = utcnow()
            queued = (await session.scalars(select(Engine2Job).where(Engine2Job.status == "queued"))).all()
            eligible = [j for j in queued if j.publish_at is None or _aware(j.publish_at) - START_EARLY <= now]
            eligible.sort(key=lambda j: (_aware(j.publish_at) or _aware(j.created_at), _aware(j.created_at)))
            if not eligible:
                return report
            job = eligible[0]
            try:
                text = engine2.validate_spec(json.loads(job.spec_json))
                job.run_id = await engine2.dispatch_render(client, text)
                job.status, job.error = "rendering", None
                job.updated_at = utcnow()
                report["started"] = job.id
            except HTTPException as exc:
                job.status, job.error = "failed", str(exc.detail)[:500]
                report["failed"].append(job.id)
            await session.commit()
    return report


def _fail_or_requeue_upload(job: Engine2Job, reason: str) -> None:
    job.attempts += 1
    job.error = reason[:500]
    job.status = "rendered" if job.attempts < MAX_ATTEMPTS else "failed"  # keep the rendered video and try the upload again


async def _background_tick() -> None:
    try:
        async with SessionLocal() as session:
            await tick(session)
    except Exception:
        logger.exception("Engine 2 queue tick failed")


def _start_background_tick() -> dict:
    if _tick_lock.locked():
        return {"started": False, "busy": True}
    task = asyncio.create_task(_background_tick())
    _tasks.add(task)
    task.add_done_callback(_tasks.discard)
    return {"started": True, "busy": False}


@router.post("/tick")
async def tick_from_app():
    return _start_background_tick()


@external.post("/tick-external")
async def tick_from_pinger(x_tick_token: str = Header(default="")):
    expected = settings.engine2_tick_token
    if not expected or not hmac.compare_digest(x_tick_token, expected):
        raise HTTPException(401, "Invalid tick token.")
    return _start_background_tick()
