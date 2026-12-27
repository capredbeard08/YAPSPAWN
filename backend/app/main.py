from contextlib import asynccontextmanager
import asyncio
from datetime import datetime, timedelta, timezone
from pathlib import Path
from uuid import UUID
import base64
import hashlib
import secrets
from zoneinfo import ZoneInfo
from urllib.parse import urlparse, urlencode
from fastapi import APIRouter, Body, Depends, FastAPI, Header, HTTPException, status
from fastapi.responses import FileResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy import select
import httpx
from google.auth.transport.requests import Request as GoogleAuthRequest
from google.oauth2 import id_token as google_id_token
from itsdangerous import BadSignature, SignatureExpired, URLSafeTimedSerializer
from sqlalchemy.ext.asyncio import AsyncSession
from app.adapters.discovery import search_creators
from app.adapters.acquisition import AcquisitionError, YtDlpAdapter
from app.adapters.twitch import resolve_twitch_user
from app.storage import create_playback_url
from app.config import settings
from app.db import engine, get_session
from app.intelligence import creator_score, package_clip
from app.models import Base, Creator, JobStatus, VideoJob, WorkerPresence, SyncralControl, SyncralPublishSlot, YouTubeConnection, YouTubePublishTask, GoogleLoginCode, OwnerSession
from app.monitor import expand_creator_pool, import_rising_uploads, queue_latest_creator_upload
from app.schemas import CreatorCreate, DiscoveryCandidate, JobCreate, WorkerClaim, WorkerComplete, WorkerFail, WorkerHeartbeat
from app.security import require_app_token, require_worker_token
from app.youtube_routes import protected as youtube_api, public as youtube_public, worker as youtube_worker
from app.engine2 import router as engine2_api
from app.engine2_generate import router as engine2_generate_api
from app.engine3_routes import router as engine3_api, worker as engine3_worker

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

def normalize_schedule_slots(raw):
    if not isinstance(raw,list) or len(raw)>1440:
        raise ValueError("Provide valid daily publishing times")
    slots=[]
    for value in raw:
        if not isinstance(value,str) or len(value)!=5 or value[2]!=":":
            raise ValueError("Times must use 24-hour HH:MM format")
        try:
            hour,minute=map(int,value.split(":"))
        except ValueError:
            raise ValueError("Times must use 24-hour HH:MM format")
        if not (0<=hour<=23 and 0<=minute<=59):
            raise ValueError("Publishing time is outside the valid daily range")
        if value in slots:
            raise ValueError("Each publishing time must be unique")
        slots.append(value)
    return sorted(slots)


def job_out(j):
    return {"id":str(j.id),"creator_id":str(j.creator_id) if j.creator_id else None,
        "source_platform":j.source_platform,"source_url":j.source_url,"source_video_id":j.source_video_id,
        "status":j.status.value,"attempts":j.attempts,"failure_reason":j.failure_reason,
        "output_url":j.output_url,"metadata_json":j.metadata_json or {},"result_json":j.result_json or {},
        "created_at":j.created_at.isoformat()}


# Google owner sign-in. The mobile app opens /auth/google/start in the system
# browser; Google returns here, then a one-time app session is handed back by
# the Syncral deep link. No app token is embedded in the APK.
def _google_state_serializer():
    secret = settings.youtube_oauth_state_secret
    if not secret:
        raise HTTPException(503, "Google sign-in is not configured")
    return URLSafeTimedSerializer(secret, salt="syncral-google-oauth-state")



@app.get("/auth/google/config")
async def google_signin_config():
    # Public OAuth client ID required by the native Google Credential Manager flow.
    if not settings.youtube_oauth_client_id or not settings.syncral_owner_email:
        raise HTTPException(503, "Google sign-in is not configured")
    return {"server_client_id": settings.youtube_oauth_client_id}


@app.post("/auth/google/native-exchange")
async def google_native_signin_exchange(payload: dict = Body(...), session: AsyncSession = Depends(get_session)):
    id_token = str(payload.get("id_token") or "").strip()
    if not id_token or len(id_token) > 8192:
        raise HTTPException(400, "A valid Google identity token is required")
    if not (settings.youtube_oauth_client_id and settings.syncral_owner_email):
        raise HTTPException(503, "Google sign-in is not configured")

    # Verify signature, issuer, expiry and audience with Google's official
    # auth library before trusting any identity claims.
    try:
        identity = await asyncio.to_thread(
            google_id_token.verify_oauth2_token,
            id_token,
            GoogleAuthRequest(),
            settings.youtube_oauth_client_id,
        )
    except Exception:
        raise HTTPException(401, "Google identity token is invalid or expired")
    email = str(identity.get("email") or "").lower()
    if (email != settings.syncral_owner_email.lower()
            or identity.get("email_verified") not in (True, "true")):
        raise HTTPException(403, "This Google account is not authorised for this Syncral workspace")

    now = datetime.now(timezone.utc)
    bearer = secrets.token_urlsafe(48)
    session.add(OwnerSession(
        token_hash=hashlib.sha256(bearer.encode()).hexdigest(),
        owner_email=email,
        expires_at=now + timedelta(days=30),
    ))
    await session.commit()
    return {"access_token": bearer, "token_type": "Bearer", "expires_in": 2592000}


@app.get("/auth/google/start")
async def google_signin_start(code_challenge: str = "", client: str = "mobile"):
    if not (settings.youtube_oauth_client_id and settings.youtube_oauth_client_secret
            and settings.google_signin_redirect_uri and settings.syncral_owner_email
            and settings.youtube_oauth_state_secret):
        raise HTTPException(503, "Google sign-in configuration is incomplete")
    if len(code_challenge) != 43 or not all(ch in "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789-_" for ch in code_challenge):
        raise HTTPException(400, "A valid PKCE challenge is required")
    if client not in {"mobile", "web"}:
        raise HTTPException(400, "Unsupported sign-in client")
    state = _google_state_serializer().dumps({"purpose": "syncral-login", "code_challenge": code_challenge, "client": client})
    params = {
        "client_id": settings.youtube_oauth_client_id,
        "redirect_uri": settings.google_signin_redirect_uri,
        "response_type": "code",
        "scope": "openid email profile",
        "state": state,
        "prompt": "select_account",
        "access_type": "online",
    }
    return RedirectResponse("https://accounts.google.com/o/oauth2/v2/auth?" + urlencode(params))


@app.get("/auth/google/callback")
async def google_signin_callback(code: str = "", state: str = "", error: str = "", session: AsyncSession = Depends(get_session)):
    if error:
        if state:
            try:
                claims = _google_state_serializer().loads(state, max_age=600)
                if claims.get("client") == "web":
                    return RedirectResponse("/?auth_error=google_signin_cancelled")
            except (BadSignature, SignatureExpired):
                pass
        return RedirectResponse("syncral://auth?error=google_signin_cancelled")
    try:
        state_claims = _google_state_serializer().loads(state, max_age=600)
        if state_claims.get("purpose") != "syncral-login":
            raise BadSignature("invalid purpose")
    except (BadSignature, SignatureExpired):
        return RedirectResponse("syncral://auth?error=signin_state_expired")
    if not code:
        if state_claims.get("client") == "web":
            return RedirectResponse("/?auth_error=missing_authorization_code")
        return RedirectResponse("syncral://auth?error=missing_authorization_code")
    if not (settings.youtube_oauth_client_id and settings.youtube_oauth_client_secret
            and settings.google_signin_redirect_uri and settings.syncral_owner_email):
        return RedirectResponse("syncral://auth?error=signin_not_configured")
    async with httpx.AsyncClient(timeout=20) as client:
        token_response = await client.post(
            "https://oauth2.googleapis.com/token",
            data={
                "code": code,
                "client_id": settings.youtube_oauth_client_id,
                "client_secret": settings.youtube_oauth_client_secret,
                "redirect_uri": settings.google_signin_redirect_uri,
                "grant_type": "authorization_code",
            },
            headers={"Accept": "application/json"},
        )
        if token_response.status_code != 200:
            if state_claims.get("client") == "web":
                return RedirectResponse("/?auth_error=google_token_exchange_failed")
            return RedirectResponse("syncral://auth?error=google_token_exchange_failed")
        token_data = token_response.json()
        id_token = token_data.get("id_token")
        if not id_token:
            if state_claims.get("client") == "web":
                return RedirectResponse("/?auth_error=google_identity_missing")
            return RedirectResponse("syncral://auth?error=google_identity_missing")
        identity_response = await client.get(
            "https://oauth2.googleapis.com/tokeninfo",
            params={"id_token": id_token},
        )
        if identity_response.status_code != 200:
            if state_claims.get("client") == "web":
                return RedirectResponse("/?auth_error=google_identity_invalid")
            return RedirectResponse("syncral://auth?error=google_identity_invalid")
        identity = identity_response.json()
    email = str(identity.get("email") or "").lower()
    audience = identity.get("aud")
    if (email != settings.syncral_owner_email.lower()
            or identity.get("email_verified") not in (True, "true")
            or audience != settings.youtube_oauth_client_id
            or identity.get("iss") not in ("accounts.google.com", "https://accounts.google.com")):
        if state_claims.get("client") == "web":
            return RedirectResponse("/?auth_error=google_account_not_authorised")
        return RedirectResponse("syncral://auth?error=google_account_not_authorised")
    # The app receives only a short-lived, single-use code in the deep link.
    # The actual bearer session is issued later over HTTPS POST.
    login_code = secrets.token_urlsafe(32)
    code_challenge = state_claims.get("code_challenge")
    if not isinstance(code_challenge, str) or len(code_challenge) != 43:
        return RedirectResponse("syncral://auth?error=signin_state_invalid")
    session.add(GoogleLoginCode(
        code_hash=hashlib.sha256(login_code.encode()).hexdigest(),
        owner_email=email,
        code_challenge=code_challenge,
        expires_at=datetime.now(timezone.utc) + timedelta(minutes=2),
    ))
    await session.commit()
    if state_claims.get("client") == "web":
        return RedirectResponse("/?" + urlencode({"code": login_code}))
    return RedirectResponse("syncral://auth?" + urlencode({"code": login_code}))


@app.post("/auth/google/exchange")
async def google_signin_exchange(payload: dict = Body(...), session: AsyncSession = Depends(get_session)):
    code = str(payload.get("code") or "").strip()
    verifier = str(payload.get("code_verifier") or "").strip()
    if not code or len(code) > 256 or not (43 <= len(verifier) <= 128):
        raise HTTPException(400, "A valid sign-in code and PKCE verifier are required")
    code_hash = hashlib.sha256(code.encode()).hexdigest()
    login_code = await session.scalar(select(GoogleLoginCode).where(GoogleLoginCode.code_hash == code_hash).with_for_update())
    now = datetime.now(timezone.utc)
    if (login_code is None or login_code.consumed_at is not None
            or login_code.expires_at <= now
            or login_code.owner_email.lower() != settings.syncral_owner_email.lower()
            or not secrets.compare_digest(login_code.code_challenge, base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip("="))):
        raise HTTPException(401, "Sign-in code is invalid or expired")
    login_code.consumed_at = now
    bearer = secrets.token_urlsafe(48)
    session.add(OwnerSession(
        token_hash=hashlib.sha256(bearer.encode()).hexdigest(),
        owner_email=login_code.owner_email,
        expires_at=now + timedelta(days=30),
    ))
    await session.commit()
    return {"access_token": bearer, "token_type": "Bearer", "expires_in": 2592000}


@api.post("/auth/logout")
async def logout_owner_session(authorization: str | None = Header(default=None), session: AsyncSession = Depends(get_session)):
    if authorization and authorization.lower().startswith("bearer "):
        bearer = authorization[7:].strip()
        owner_session = await session.get(OwnerSession, hashlib.sha256(bearer.encode()).hexdigest())
        if owner_session is not None and owner_session.revoked_at is None:
            owner_session.revoked_at = datetime.now(timezone.utc)
            await session.commit()
    return {"logged_out": True}


@app.get("/health")
async def health(): return {"status":"ok","service":"syncral"}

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
        "youtube_publishing": bool(settings.youtube_oauth_client_id and settings.youtube_oauth_client_secret and settings.youtube_oauth_redirect_uri and settings.youtube_oauth_state_secret and settings.youtube_token_encryption_key),
        "object_storage": bool(settings.aws_endpoint_url_s3 and settings.aws_access_key_id and settings.aws_secret_access_key and settings.aws_s3_bucket),
        "transcription": bool(settings.transcription_base_url and settings.transcription_model),
        "ai_ranking": bool(settings.ai_base_url and settings.ai_model),
        "automated_kick_facebook_monitoring": False,
        "engine3_writer": bool(settings.gemini_api_key or settings.cerebras_api_key),
        "engine3_gemini_writer": bool(settings.gemini_api_key),
        "engine3_cerebras_fallback": bool(settings.cerebras_api_key),
        "engine3_groq_fallback": bool(settings.groq_api_key),
    }


@api.get("/autonomy/status")
async def autonomy_status(session:AsyncSession=Depends(get_session)):
    control=await session.get(SyncralControl,"default")
    if control is None:
        control=SyncralControl(id="default")
        session.add(control); await session.commit(); await session.refresh(control)
    return {"activated":control.activated,"paused":control.paused,"active":control.activated and not control.paused,
        "channel_id":control.channel_id,"timezone":control.timezone_name,"daily_limit":len(control.schedule_slots or []),
        "schedule_slots":control.schedule_slots or [],
        "activated_at":control.activated_at.isoformat() if control.activated_at else None,
        "requires_initial_authorisation":not control.activated}

@api.post("/autonomy/activate")
async def activate_autonomy(payload:dict=Body(...),session:AsyncSession=Depends(get_session)):
    if payload.get("confirm_activation") is not True:
        raise HTTPException(400,"Explicit activation confirmation is required")
    channel_id=str(payload.get("channel_id") or "").strip()
    connection=await session.scalar(select(YouTubeConnection).where(YouTubeConnection.channel_id==channel_id))
    if connection is None:
        raise HTTPException(400,"Connect your YouTube channel before activating Syncral")
    control=await session.get(SyncralControl,"default")
    if control is None:
        control=SyncralControl(id="default"); session.add(control)
    control.activated=True; control.paused=False; control.channel_id=channel_id
    control.timezone_name="Africa/Lagos"; control.daily_limit=0
    control.schedule_slots=[]
    control.activated_at=datetime.now(timezone.utc)
    await session.commit()
    return {"activated":True,"active":True,"channel_id":channel_id,"timezone":"Africa/Lagos",
        "daily_limit":0,"schedule_slots":control.schedule_slots}

@api.post("/autonomy/schedule")
async def update_autonomy_schedule(payload:dict=Body(...),session:AsyncSession=Depends(get_session)):
    control=await session.scalar(select(SyncralControl).where(SyncralControl.id=="default").with_for_update())
    if control is None or not control.activated:
        raise HTTPException(409,"Activate Syncral before configuring its publishing schedule")
    try:
        slots=normalize_schedule_slots(payload.get("schedule_slots",[]))
    except ValueError as exc:
        raise HTTPException(400,str(exc))
    control.schedule_slots=slots
    control.daily_limit=len(slots)
    pending=list((await session.scalars(select(SyncralPublishSlot).where(
        SyncralPublishSlot.channel_id==control.channel_id,
        SyncralPublishSlot.status.in_(["queued","retrying"])))).all())
    for slot in pending:
        if slot.slot_time not in slots and slot.publish_task_id:
            task=await session.get(YouTubePublishTask,slot.publish_task_id)
            if task is not None and task.status=="queued" and (task.metadata_json or {}).get("autonomous"):
                task.status="cancelled"
                task.failure_reason="Owner removed this publishing time from the schedule"
                slot.status="cancelled"
                slot.reason=task.failure_reason
    await session.commit()
    return {"schedule_slots":control.schedule_slots,"daily_limit":len(slots),"active":control.activated and not control.paused}


@api.post("/autonomy/pause")
async def pause_autonomy(payload:dict=Body(...),session:AsyncSession=Depends(get_session)):
    control=await session.get(SyncralControl,"default")
    if control is None or not control.activated:
        raise HTTPException(409,"Syncral has not been activated")
    control.paused=bool(payload.get("paused",True))
    await session.commit()
    return {"active":not control.paused,"paused":control.paused}

@worker.post("/autonomy/tick")
async def autonomy_tick(session:AsyncSession=Depends(get_session)):
    control=await session.scalar(select(SyncralControl).where(SyncralControl.id=="default").with_for_update())
    if control is None or not control.activated or control.paused or not control.channel_id:
        return {"active":False,"queued":0,"reason":"not_activated_or_paused"}
    channel=await session.scalar(select(YouTubeConnection).where(YouTubeConnection.channel_id==control.channel_id))
    if channel is None:
        control.paused=True; await session.commit()
        return {"active":False,"queued":0,"reason":"youtube_connection_missing"}
    selected_creator=await session.scalar(select(Creator).where(Creator.monitor_enabled.is_(True)).limit(1))
    if selected_creator is None:
        return {"active":True,"queued":0,"reason":"no_source_creator_selected"}
    local_now=datetime.now(ZoneInfo(control.timezone_name or "Africa/Lagos"))
    local_date=local_now.date().isoformat()
    slots=control.schedule_slots or []
    if slots == ["09:00","13:00","17:00","21:00"]:
        slots=[]
        control.schedule_slots=[]
    queued=0; processed=[]
    for slot_time in slots:
        hour,minute=map(int,slot_time.split(":"))
        due=local_now.replace(hour=hour,minute=minute,second=0,microsecond=0)
        if local_now < due:
            continue
        exists=await session.scalar(select(SyncralPublishSlot.id).where(
            SyncralPublishSlot.channel_id==control.channel_id,
            SyncralPublishSlot.local_date==local_date,
            SyncralPublishSlot.slot_time==slot_time))
        if exists:
            continue
        slot=SyncralPublishSlot(channel_id=control.channel_id,local_date=local_date,slot_time=slot_time,status="skipped")
        session.add(slot)
        await session.flush()
        if local_now-due > timedelta(minutes=20):
            slot.reason="Publishing window was missed while the worker was offline"
            processed.append({"slot":slot_time,"status":"skipped","reason":"missed_window"})
            continue
        candidates=list((await session.scalars(select(VideoJob).where(
            VideoJob.status==JobStatus.completed,VideoJob.creator_id==selected_creator.id)
            .order_by(VideoJob.created_at.desc()).limit(100))).all())
        selected=None
        for candidate in candidates:
            if not (candidate.result_json or {}).get("storage_key"):
                continue
            result=candidate.result_json or {}
            clips=result.get("clips") or [{"clip_index":0,"storage_key":result.get("storage_key")}]
            available=False
            for clip in clips:
                clip_index=int(clip.get("clip_index",0))
                existing_tasks=list((await session.scalars(select(YouTubePublishTask).where(
                    YouTubePublishTask.job_id==candidate.id,YouTubePublishTask.channel_id==control.channel_id,
                    YouTubePublishTask.status.in_(["queued","processing","completed"])))).all())
                duplicate=any(int((task.metadata_json or {}).get("clip_index",0))==clip_index for task in existing_tasks)
                if not duplicate and clip.get("storage_key"):
                    available=True
                    break
            if available:
                selected=candidate
                break
        if selected is None:
            # Keep this schedule slot open until a clip finishes processing.
            # The scheduler polls every 30 seconds and will retry the same slot.
            await session.delete(slot)
            await session.flush()
            processed.append({"slot":slot_time,"status":"waiting_for_clips"})
            continue
        result=selected.result_json or {}
        clips=result.get("clips") or [{"clip_index":0,"storage_key":result.get("storage_key"),
            "hook":result.get("hook"),"caption":result.get("caption"),"hashtags":result.get("hashtags") or []}]
        chosen=None
        for clip in clips:
            clip_index=int(clip.get("clip_index",0))
            existing_tasks=list((await session.scalars(select(YouTubePublishTask).where(
                YouTubePublishTask.job_id==selected.id,YouTubePublishTask.channel_id==control.channel_id,
                YouTubePublishTask.status.in_(["queued","processing","completed"])))).all())
            duplicate=any(int((task.metadata_json or {}).get("clip_index",0))==clip_index for task in existing_tasks)
            if not duplicate and clip.get("storage_key"):
                chosen=clip
                break
        if chosen is None:
            slot.reason="All clips from the available source videos have already been queued or published"
            processed.append({"slot":slot_time,"status":"skipped","reason":"no_unpublished_clip"})
            continue
        clip_index=int(chosen.get("clip_index",0))
        title=str(chosen.get("hook") or result.get("hook") or (selected.metadata_json or {}).get("title") or "Entertainment highlight")[:100]
        description=str(chosen.get("caption") or result.get("caption") or "")[:5000]
        tags=[str(x).lstrip("#")[:30] for x in (chosen.get("hashtags") or result.get("hashtags") or [])[:30]]
        task=YouTubePublishTask(job_id=selected.id,channel_id=control.channel_id,status="queued",
            metadata_json={"clip_index":clip_index,"title":title,"description":description,"tags":tags,
                "privacy_status":"public","notify_subscribers":False,"autonomous":True,
                "scheduled_slot":slot_time,"scheduled_date":local_date,"timezone":control.timezone_name})
        session.add(task); await session.flush()
        slot.status="queued"; slot.job_id=selected.id; slot.publish_task_id=task.id
        slot.reason=None; queued+=1; processed.append({"slot":slot_time,"status":"queued","job_id":str(selected.id),"clip_index":clip_index})
    await session.commit()
    recent_slots=list((await session.scalars(select(SyncralPublishSlot).where(
        SyncralPublishSlot.channel_id==control.channel_id,
        SyncralPublishSlot.local_date==local_date).order_by(SyncralPublishSlot.slot_time.asc()))).all())
    return {"active":True,"queued":queued,"date":local_date,"timezone":control.timezone_name,"slots":processed,
        "configured_times":len(slots),"daily_published_or_queued":len(recent_slots)}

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
    if record:
        # Exactly one source creator is active at a time; selecting another switches the feed.
        others=list((await session.scalars(select(Creator).where(Creator.monitor_enabled.is_(True), Creator.id != creator.id))).all())
        old_creator_ids=[other.id for other in others]
        for other in others:
            other.monitor_enabled=False
        if old_creator_ids:
            old_jobs=list((await session.scalars(select(VideoJob.id).where(VideoJob.creator_id.in_(old_creator_ids)))).all())
            if old_jobs:
                pending=list((await session.scalars(select(YouTubePublishTask).where(
                    YouTubePublishTask.job_id.in_(old_jobs),YouTubePublishTask.status=="queued"))).all())
                pending_ids=[task.id for task in pending if (task.metadata_json or {}).get("autonomous")]
                for task in pending:
                    if task.id in pending_ids:
                        task.status="cancelled"
                        task.failure_reason="Source creator changed before scheduled publishing"
                if pending_ids:
                    old_slots=list((await session.scalars(select(SyncralPublishSlot).where(
                        SyncralPublishSlot.publish_task_id.in_(pending_ids)))).all())
                    for old_slot in old_slots:
                        await session.delete(old_slot)
    creator.monitor_enabled=record
    await session.commit()
    immediate=None
    if record and creator.platform=="youtube":
        try:
            immediate=await queue_latest_creator_upload(creator.id)
        except Exception as exc:
            immediate={"queued":False,"reason":"initial_queue_failed","detail":type(exc).__name__}
    return {"creator":creator_out(creator),"monitoring":creator.monitor_enabled,
        "selected":creator.monitor_enabled,"initial_video":immediate}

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
    # Media processing is independent of publishing autonomy and its schedule.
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

app.include_router(api); app.include_router(worker); app.include_router(youtube_api); app.include_router(youtube_public); app.include_router(youtube_worker); app.include_router(engine2_api); app.include_router(engine2_generate_api); app.include_router(engine3_api); app.include_router(engine3_worker)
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
