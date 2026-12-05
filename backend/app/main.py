from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from uuid import UUID
from urllib.parse import urlparse
from fastapi import APIRouter, Body, Depends, FastAPI, HTTPException, status
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from app.adapters.discovery import search_creators
from app.adapters.acquisition import AcquisitionError, YtDlpAdapter
from app.adapters.postiz import PostizClient, PostizUnavailable
from app.adapters.twitch import resolve_twitch_user
from app.storage import create_playback_url
from app.config import settings
from app.db import engine, get_session
from app.intelligence import creator_score, package_clip
from app.models import Base, Creator, JobStatus, VideoJob, WorkerPresence
from app.monitor import expand_creator_pool, import_rising_uploads
from app.schemas import CreatorCreate, DiscoveryCandidate, JobCreate, WorkerClaim, WorkerComplete, WorkerFail, WorkerHeartbeat
from app.security import require_app_token, require_worker_token

@asynccontextmanager
async def lifespan(app: FastAPI):
    # Serverless instances may start independently. Keep startup idempotent;
    # continuous monitoring and discovery run as explicit jobs, not request
    # process background tasks.
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    yield
    await engine.dispose()

app=FastAPI(title=settings.app_name,version="0.3.0",lifespan=lifespan)
api=APIRouter(prefix="/v1",dependencies=[Depends(require_app_token)])
worker=APIRouter(prefix="/v1/worker",dependencies=[Depends(require_worker_token)])

def creator_out(c):
    return {"id":str(c.id),"platform":c.platform,"platform_creator_id":c.platform_creator_id,
        "display_name":c.display_name,"profile_url":c.profile_url,"channels":c.channels or {},
        "metadata_json":c.metadata_json or {},"status":c.status,"monitor_enabled":c.monitor_enabled,
        "created_at":c.created_at.isoformat(),"score":creator_score({"metadata_json":c.metadata_json or {}}),
        "monitor_supported":(c.platform=="youtube" and c.platform_creator_id.startswith("UC")) or (c.platform=="twitch" and c.platform_creator_id.isdigit() and bool(settings.twitch_client_id and settings.twitch_client_secret))}

def job_out(j):
    return {"id":str(j.id),"creator_id":str(j.creator_id) if j.creator_id else None,
        "source_platform":j.source_platform,"source_url":j.source_url,"source_video_id":j.source_video_id,
        "status":j.status.value,"attempts":j.attempts,"failure_reason":j.failure_reason,
        "output_url":j.output_url,"metadata_json":j.metadata_json or {},"result_json":j.result_json or {},
        "created_at":j.created_at.isoformat()}

@app.get("/health")
async def health(): return {"status":"ok","service":"yapspawn"}

@app.get("/ready")
async def ready(session:AsyncSession=Depends(get_session)):
    await session.execute(select(1)); return {"status":"ready","database":"connected"}

@api.get("/capabilities")
async def capabilities():
    return {
        "youtube_discovery": bool(settings.youtube_api_key),
        "youtube_rss_monitoring": True,
        "youtube_cookie_auth": bool(settings.youtube_cookies or settings.youtube_cookies_b64),
        "twitch_discovery_and_monitoring": bool(settings.twitch_client_id and settings.twitch_client_secret),
        "postiz": bool(settings.postiz_api_key),
        "object_storage": bool(settings.aws_endpoint_url_s3 and settings.aws_access_key_id and settings.aws_secret_access_key and settings.aws_s3_bucket),
        "transcription": bool(settings.transcription_base_url and settings.transcription_model),
        "ai_ranking": bool(settings.ai_base_url and settings.ai_model),
        "automated_kick_facebook_monitoring": False,
    }


@api.get("/overview")
async def overview(session:AsyncSession=Depends(get_session)):
    creators=list((await session.scalars(select(Creator))).all()); jobs=list((await session.scalars(select(VideoJob))).all())
    return {"creators":len(creators),"monitored_creators":sum(c.monitor_enabled for c in creators),
        "queued":sum(j.status==JobStatus.queued for j in jobs),"processing":sum(j.status==JobStatus.processing for j in jobs),
        "completed":sum(j.status==JobStatus.completed for j in jobs),"failed":sum(j.status==JobStatus.failed for j in jobs)}

@api.get("/creators")
async def list_creators(session:AsyncSession=Depends(get_session)):
    rows=await session.scalars(select(Creator).order_by(Creator.created_at.desc()).limit(500))
    return [creator_out(c) for c in rows]

@api.post("/creators",status_code=status.HTTP_201_CREATED)
async def create_creator(payload:CreatorCreate,session:AsyncSession=Depends(get_session)):
    existing=await session.scalar(select(Creator).where(Creator.platform==payload.platform,Creator.platform_creator_id==payload.platform_creator_id))
    if existing: raise HTTPException(409,"Creator already exists")
    creator=Creator(platform=payload.platform,platform_creator_id=payload.platform_creator_id,display_name=payload.display_name,
        profile_url=str(payload.profile_url),channels=payload.channels,metadata_json=payload.metadata_json,monitor_enabled=payload.monitor_enabled)
    session.add(creator); await session.commit(); await session.refresh(creator); return creator_out(creator)

@api.post("/creators/manual",status_code=status.HTTP_201_CREATED)
async def create_creator_manual(payload:dict=Body(...),session:AsyncSession=Depends(get_session)):
    name=str(payload.get("display_name") or "").strip()[:250]
    profile_url=str(payload.get("profile_url") or "").strip()
    if not name or not profile_url:
        raise HTTPException(400,"Creator name and profile URL are required")
    parsed=urlparse(profile_url)
    host=(parsed.hostname or "").lower().rstrip(".")
    platform_hosts={"youtube":"youtube.com","twitch":"twitch.tv","kick":"kick.com"}
    platform=next((key for key,domain in platform_hosts.items() if host==domain or host.endswith("."+domain)),None)
    if parsed.scheme not in {"http","https"} or not platform:
        raise HTTPException(400,"Use a YouTube, Twitch or Kick channel URL")
    parts=[part for part in parsed.path.split("/") if part]
    if not parts:
        raise HTTPException(400,"The channel URL does not contain a creator identifier")
    creator_id=parts[-1]
    if platform=="youtube" and len(parts)>=2 and parts[-2]=="channel":
        creator_id=parts[-1]
    if platform=="twitch" and settings.twitch_client_id and settings.twitch_client_secret:
        try:
            twitch_user=await resolve_twitch_user(creator_id)
            if twitch_user:
                creator_id=str(twitch_user.get("id") or creator_id)
                name=str(twitch_user.get("display_name") or name)[:250]
        except Exception as exc:
            raise HTTPException(502,"Could not resolve Twitch channel: "+type(exc).__name__)
    existing=await session.scalar(select(Creator).where(Creator.platform==platform,Creator.platform_creator_id==creator_id))
    if existing:
        raise HTTPException(409,"Creator already exists")
    creator=Creator(platform=platform,platform_creator_id=creator_id,display_name=name,
        profile_url=profile_url,channels={platform:profile_url},metadata_json={"source":"manual"},monitor_enabled=False)
    session.add(creator); await session.commit(); await session.refresh(creator)
    return creator_out(creator)


@api.post("/discovery/search")
async def discovery_search(q:str,session:AsyncSession=Depends(get_session)):
    if len(q.strip())<2: raise HTTPException(400,"Enter at least two characters")
    try: candidates=await search_creators(q.strip()[:80])
    except RuntimeError as exc: raise HTTPException(503,str(exc))
    except Exception as exc: raise HTTPException(502,"Discovery provider failed: "+type(exc).__name__)
    known={(row.platform,row.platform_creator_id) for row in (await session.scalars(select(Creator))).all()}
    return [{"candidate":c,"score":creator_score(c),"already_added":(c["platform"],c["platform_creator_id"]) in known} for c in candidates]

@api.post("/discovery/import")
async def discovery_import(payload:DiscoveryCandidate,session:AsyncSession=Depends(get_session)):
    existing=await session.scalar(select(Creator).where(Creator.platform==payload.platform,Creator.platform_creator_id==payload.platform_creator_id))
    if existing: return creator_out(existing)
    creator=Creator(platform=payload.platform,platform_creator_id=payload.platform_creator_id,display_name=payload.display_name,
        profile_url=str(payload.profile_url),channels=payload.channels,metadata_json=payload.metadata_json,monitor_enabled=True)
    session.add(creator); await session.commit(); await session.refresh(creator); return creator_out(creator)

@api.post("/creators/{creator_id}/follow")
async def follow_creator(creator_id:UUID,record:bool=True,session:AsyncSession=Depends(get_session)):
    creator=await session.get(Creator,creator_id)
    if not creator: raise HTTPException(404,"Creator not found")
    if record and not ((creator.platform=="youtube" and creator.platform_creator_id.startswith("UC")) or (creator.platform=="twitch" and creator.platform_creator_id.isdigit() and settings.twitch_client_id and settings.twitch_client_secret)):
        raise HTTPException(400,"Automated monitoring requires a YouTube channel ID or configured Twitch app credentials")
    creator.monitor_enabled=record
    await session.commit()
    return {"creator":creator_out(creator),"monitoring":creator.monitor_enabled}

@api.post("/jobs",status_code=status.HTTP_202_ACCEPTED)
async def create_job(payload:JobCreate,session:AsyncSession=Depends(get_session)):
    url=str(payload.source_url)
    try:
        YtDlpAdapter.validate_url(url)
    except AcquisitionError as exc:
        raise HTTPException(400,str(exc))
    existing=await session.scalar(select(VideoJob).where(VideoJob.source_url==url,VideoJob.status.in_([JobStatus.queued,JobStatus.processing,JobStatus.completed])))
    if existing: return job_out(existing)
    if payload.creator_id and not await session.get(Creator,payload.creator_id): raise HTTPException(404,"Creator not found")
    job=VideoJob(creator_id=payload.creator_id,source_platform=payload.source_platform.lower()[:40],source_url=url,
        source_video_id=payload.source_video_id,metadata_json={"options":payload.options})
    session.add(job); await session.commit(); await session.refresh(job); return job_out(job)

@api.get("/jobs")
async def list_jobs(session:AsyncSession=Depends(get_session)):
    rows=await session.scalars(select(VideoJob).order_by(VideoJob.created_at.desc()).limit(200)); return [job_out(j) for j in rows]

@api.get("/jobs/{job_id}")
async def get_job(job_id:UUID,session:AsyncSession=Depends(get_session)):
    job=await session.get(VideoJob,job_id)
    if not job: raise HTTPException(404,"Job not found")
    return job_out(job)

@api.post("/jobs/{job_id}/retry")
async def retry_job(job_id:UUID,session:AsyncSession=Depends(get_session)):
    job=await session.get(VideoJob,job_id)
    if not job: raise HTTPException(404,"Job not found")
    if job.status!=JobStatus.failed:
        raise HTTPException(409,"Only failed jobs can be manually retried")
    job.status=JobStatus.queued
    job.attempts=0
    job.worker_id=None
    job.lease_expires_at=None
    job.failure_reason=None
    await session.commit()
    return job_out(job)


@api.get("/jobs/{job_id}/playback")
async def job_playback(job_id:UUID,session:AsyncSession=Depends(get_session)):
    job=await session.get(VideoJob,job_id)
    if not job: raise HTTPException(404,"Job not found")
    key=(job.result_json or {}).get("storage_key")
    if job.status!=JobStatus.completed or not key:
        raise HTTPException(409,"No stored clip is available for playback")
    try:
        return {"url":create_playback_url(key,3600),"expires_in_seconds":3600}
    except Exception as exc:
        raise HTTPException(503,"Could not create playback URL: "+type(exc).__name__)

@api.post("/discovery/expand")
async def discovery_expand():
    try: return await expand_creator_pool()
    except Exception as exc: raise HTTPException(502,"Discovery failed: "+type(exc).__name__)

@api.post("/intelligence/package")
async def intelligence_package(payload:dict=Body(...)):
    return await package_clip(str(payload.get("transcript") or ""),str(payload.get("game") or ""),str(payload.get("context") or ""))

@api.post("/monitor/run")
async def monitor_run():
    try: return await import_rising_uploads()
    except Exception as exc: raise HTTPException(502,"Monitoring failed: "+type(exc).__name__)

@api.get("/integrations")
async def integrations():
    if not settings.postiz_api_key:
        return {"configured":False,"provider":"Postiz","channels":[],"message":"Add POSTIZ_API_KEY to connect Postiz."}
    try:
        channels=await PostizClient().integrations()
        return {"configured":True,"provider":"Postiz","channels":channels}
    except PostizUnavailable as exc:
        raise HTTPException(502,str(exc))


@api.post("/jobs/{job_id}/publish")
async def publish_job(job_id:UUID,payload:dict=Body(...),session:AsyncSession=Depends(get_session)):
    job=await session.get(VideoJob,job_id)
    if not job: raise HTTPException(404,"Job not found")
    if job.status!=JobStatus.completed or not job.output_url:
        raise HTTPException(409,"Only completed jobs with a stored clip can be published")
    integration_ids=payload.get("integration_ids") or []
    caption=str(payload.get("caption") or job.result_json.get("caption") or job.metadata_json.get("title") or "New gaming clip")
    post_type=str(payload.get("type") or "draft")
    try:
        client=PostizClient()
        storage_key=(job.result_json or {}).get("storage_key")
        if not storage_key: raise HTTPException(409,"The stored media key is missing")
        media_url=create_playback_url(storage_key,3600)
        media=await client.upload_from_url(media_url)
        scheduled_at=payload.get("scheduled_at")
        publish_at=datetime.fromisoformat(scheduled_at.replace("Z","+00:00")) if scheduled_at else None
        result=await client.create_post(
            integration_ids=[str(value) for value in integration_ids],
            content=caption,
            media={"id":media["id"],"path":media["path"]},
            post_type=post_type,
            publish_at=publish_at,
            platform_settings=payload.get("settings") or {"__type":"general"},
        )
        job.result_json={**(job.result_json or {}),"postiz":{"media_id":media["id"],"posts":result,"type":post_type}}
        await session.commit()
        return {"ok":True,"media":media,"posts":result,"type":post_type}
    except (PostizUnavailable,ValueError) as exc:
        raise HTTPException(502,str(exc))

@api.get("/worker/status")
async def worker_status(session:AsyncSession=Depends(get_session)):
    now=datetime.now(timezone.utc)
    rows=list((await session.scalars(select(WorkerPresence))).all())
    online=[{"worker_id":row.id,"last_seen_at":row.last_seen_at.isoformat()} for row in rows
            if row.last_seen_at and (now-row.last_seen_at).total_seconds()<90]
    return {"online":bool(online),"count":len(online),"workers":online}


@worker.post("/ping")
async def worker_ping(payload:WorkerHeartbeat,session:AsyncSession=Depends(get_session)):
    now=datetime.now(timezone.utc)
    row=await session.get(WorkerPresence,payload.worker_id)
    if row is None:
        row=WorkerPresence(id=payload.worker_id,last_seen_at=now,metadata_json={"runtime":"media-worker"})
        session.add(row)
    else:
        row.last_seen_at=now
    await session.commit()
    return {"ok":True,"worker_id":payload.worker_id,"last_seen_at":now.isoformat()}


@worker.post("/claim")
async def claim_job(payload:WorkerClaim,session:AsyncSession=Depends(get_session)):
    now=datetime.now(timezone.utc)
    query=select(VideoJob).where((VideoJob.status==JobStatus.queued)|((VideoJob.status==JobStatus.processing)&(VideoJob.lease_expires_at<now))).order_by(VideoJob.created_at.asc()).with_for_update(skip_locked=True).limit(1)
    job=await session.scalar(query)
    if not job: return None
    job.status=JobStatus.processing; job.worker_id=payload.worker_id
    job.lease_expires_at=now+timedelta(seconds=settings.job_lease_seconds); job.attempts+=1
    creator=await session.get(Creator,job.creator_id) if job.creator_id else None
    await session.commit()
    return {"id":str(job.id),"source_url":job.source_url,"source_platform":job.source_platform,
        "source_video_id":job.source_video_id,"metadata_json":job.metadata_json or {},
        "creator":{"id":str(creator.id),"display_name":creator.display_name,"channels":creator.channels or {}} if creator else None}

@worker.post("/{job_id}/heartbeat")
async def heartbeat(job_id:UUID,payload:WorkerHeartbeat,session:AsyncSession=Depends(get_session)):
    job=await session.get(VideoJob,job_id)
    if not job or job.status!=JobStatus.processing or job.worker_id!=payload.worker_id: raise HTTPException(409,"Job is not leased to this worker")
    job.lease_expires_at=datetime.now(timezone.utc)+timedelta(seconds=settings.job_lease_seconds); await session.commit(); return {"ok":True}

@worker.post("/{job_id}/complete")
async def complete_job(job_id:UUID,payload:WorkerComplete,session:AsyncSession=Depends(get_session)):
    job=await session.get(VideoJob,job_id)
    if not job: raise HTTPException(404,"Job not found")
    if job.status!=JobStatus.processing or job.worker_id!=payload.worker_id: raise HTTPException(409,"Job is not leased to this worker")
    job.status=JobStatus.completed; job.result_json=payload.result; job.output_url=str(payload.output_url) if payload.output_url else None
    job.lease_expires_at=None; await session.commit(); return job_out(job)

@worker.post("/{job_id}/fail")
async def fail_job(job_id:UUID,payload:WorkerFail,session:AsyncSession=Depends(get_session)):
    job=await session.get(VideoJob,job_id)
    if not job: raise HTTPException(404,"Job not found")
    if job.status!=JobStatus.processing or job.worker_id!=payload.worker_id: raise HTTPException(409,"Job is not leased to this worker")
    job.failure_reason=payload.reason[:4000]; job.lease_expires_at=None
    if job.attempts<3: job.status=JobStatus.queued; job.worker_id=None
    else: job.status=JobStatus.failed
    await session.commit(); return job_out(job)

app.include_router(api); app.include_router(worker)
WEB_DIR=Path(__file__).resolve().parents[2]/"web"
if not WEB_DIR.is_dir(): WEB_DIR=Path(__file__).resolve().parents[1]/"web"
MEDIA_DIR=Path(settings.media_storage_dir)
try:
    MEDIA_DIR.mkdir(parents=True,exist_ok=True)
except OSError:
    MEDIA_DIR=Path("/tmp/yapspawn-media")
    MEDIA_DIR.mkdir(parents=True,exist_ok=True)
app.mount("/static",StaticFiles(directory=WEB_DIR),name="static")
app.mount("/media",StaticFiles(directory=MEDIA_DIR),name="media")
@app.get("/")
async def index(): return FileResponse(WEB_DIR/"index.html")
@app.get("/manifest.webmanifest")
async def manifest(): return FileResponse(WEB_DIR/"manifest.webmanifest",media_type="application/manifest+json")
@app.get("/sw.js")
async def service_worker(): return FileResponse(WEB_DIR/"sw.js",media_type="application/javascript")
