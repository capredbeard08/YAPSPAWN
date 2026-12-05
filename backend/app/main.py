import secrets
from datetime import datetime, timedelta, timezone

from fastapi import Depends, FastAPI, Header, HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.db import engine, get_session
from app.models import Base, Creator, JobStatus, VideoJob
from app.schemas import CreatorCreate, CreatorRead, JobCreate, JobRead, WorkerClaim, WorkerJob

app = FastAPI(title=settings.app_name, version="0.1.0")


@app.on_event("startup")
async def create_initial_tables() -> None:
    # Prototype convenience only. Replace with Alembic migrations before production.
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)


@app.get("/health")
async def health() -> dict[str, str]:
    return {"status": "ok", "service": "yapspawn-api"}


@app.get("/ready")
async def ready(session: AsyncSession = Depends(get_session)) -> dict[str, str]:
    await session.execute(select(1))
    return {"status": "ready", "database": "connected"}


@app.post("/v1/creators", response_model=CreatorRead, status_code=status.HTTP_201_CREATED)
async def create_creator(payload: CreatorCreate, session: AsyncSession = Depends(get_session)):
    existing = await session.scalar(
        select(Creator).where(
            Creator.platform == payload.platform,
            Creator.platform_creator_id == payload.platform_creator_id,
        )
    )
    if existing:
        raise HTTPException(status_code=409, detail="Creator already exists")
    creator = Creator(**payload.model_dump())
    session.add(creator)
    await session.commit()
    await session.refresh(creator)
    return creator


@app.get("/v1/creators", response_model=list[CreatorRead])
async def list_creators(session: AsyncSession = Depends(get_session)):
    result = await session.scalars(select(Creator).order_by(Creator.created_at.desc()).limit(200))
    return list(result)


@app.post("/v1/jobs", response_model=JobRead, status_code=status.HTTP_201_CREATED)
async def create_job(payload: JobCreate, session: AsyncSession = Depends(get_session)):
    job = VideoJob(**payload.model_dump(mode="json"))
    session.add(job)
    await session.commit()
    await session.refresh(job)
    return job


@app.get("/v1/jobs", response_model=list[JobRead])
async def list_jobs(session: AsyncSession = Depends(get_session)):
    result = await session.scalars(select(VideoJob).order_by(VideoJob.created_at.desc()).limit(200))
    return list(result)


async def require_worker(x_worker_token: str | None = Header(default=None)) -> None:
    expected = settings.worker_token
    if not expected or not x_worker_token or not secrets.compare_digest(x_worker_token, expected):
        raise HTTPException(status_code=401, detail="Invalid worker credentials")


@app.post("/v1/worker/claim", response_model=WorkerJob | None, dependencies=[Depends(require_worker)])
async def claim_job(payload: WorkerClaim, session: AsyncSession = Depends(get_session)):
    now = datetime.now(timezone.utc)
    # PostgreSQL row locking prevents two workers from claiming the same queued job.
    query = (
        select(VideoJob)
        .where(
            (VideoJob.status == JobStatus.queued)
            | ((VideoJob.status == JobStatus.processing) & (VideoJob.lease_expires_at < now))
        )
        .order_by(VideoJob.created_at.asc())
        .with_for_update(skip_locked=True)
        .limit(1)
    )
    job = await session.scalar(query)
    if job is None:
        return None
    job.status = JobStatus.processing
    job.worker_id = payload.worker_id
    job.lease_expires_at = now + timedelta(seconds=settings.job_lease_seconds)
    job.attempts += 1
    await session.commit()
    return WorkerJob(
        id=job.id,
        source_platform=job.source_platform,
        source_url=job.source_url,
        source_video_id=job.source_video_id,
        attempts=job.attempts,
    )
