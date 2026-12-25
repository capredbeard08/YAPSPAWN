"""Monitor known YouTube channels through public RSS feeds."""
import asyncio
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
import httpx
from sqlalchemy import select
from app.adapters.discovery import discover_many
from app.adapters.twitch import list_twitch_videos
from app.config import settings
from app.db import SessionLocal
from app.models import Creator, VideoJob, SyncralControl
ATOM="{http://www.w3.org/2005/Atom}"

async def _autonomy_is_active():
    try:
        async with SessionLocal() as session:
            control=await session.get(SyncralControl,"default")
            return bool(control and control.activated and not control.paused)
    except Exception:
        # The API may still be creating the control table during cold start.
        # Keep the loops dormant and retry on their next short poll.
        return False

async def queue_latest_creator_upload(creator_id):
    """Queue the latest upload immediately when an owner selects a creator."""
    async with SessionLocal() as session:
        creator = await session.get(Creator, creator_id)
        if creator is None or not creator.monitor_enabled:
            return {"queued": False, "reason": "creator_not_selected"}
        if creator.platform != "youtube" or not creator.platform_creator_id.startswith("UC"):
            return {"queued": False, "reason": "unsupported_platform"}
        async with httpx.AsyncClient(timeout=20, follow_redirects=True) as client:
            response = await client.get("https://www.youtube.com/feeds/videos.xml", params={"channel_id": creator.platform_creator_id})
            response.raise_for_status()
        try:
            root = ET.fromstring(response.text)
        except ET.ParseError:
            return {"queued": False, "reason": "invalid_channel_feed"}
        for entry in root.findall(ATOM + "entry"):
            video_id = entry.findtext(ATOM + "id", "").split(":")[-1]
            url = entry.findtext(ATOM + "link") or ""
            title = entry.findtext(ATOM + "title", "")
            if not video_id or not url:
                continue
            existing = await session.scalar(select(VideoJob.id).where(VideoJob.source_platform == "youtube", VideoJob.source_video_id == video_id))
            if existing:
                return {"queued": False, "reason": "already_queued", "video_id": video_id}
            job = VideoJob(creator_id=creator.id, source_platform="youtube", source_url=url, source_video_id=video_id, metadata_json={"title": title, "discovered_by": "creator-selection"})
            session.add(job)
            await session.commit()
            return {"queued": True, "job_id": str(job.id), "video_id": video_id, "title": title}
        return {"queued": False, "reason": "no_recent_upload"}
async def import_rising_uploads():
    async with SessionLocal() as session:
        creators=list((await session.scalars(select(Creator).where(Creator.monitor_enabled.is_(True),Creator.platform=="youtube"))).all())
        twitch_creators=list((await session.scalars(select(Creator).where(Creator.monitor_enabled.is_(True),Creator.platform=="twitch"))).all())
        imported=checked=0
        async with httpx.AsyncClient(timeout=20,follow_redirects=True) as client:
            for creator in creators:
                cid=creator.platform_creator_id
                if not cid.startswith("UC"): continue
                response=await client.get("https://www.youtube.com/feeds/videos.xml",params={"channel_id":cid})
                if response.status_code!=200: continue
                try: root=ET.fromstring(response.text)
                except ET.ParseError: continue
                for entry in root.findall(ATOM+"entry"):
                    checked+=1; video_id=entry.findtext(ATOM+"id","").split(":")[-1]
                    url=entry.findtext(ATOM+"link") or ""; title=entry.findtext(ATOM+"title","")
                    if not video_id or not url: continue
                    if await session.scalar(select(VideoJob.id).where(VideoJob.source_platform=="youtube",VideoJob.source_video_id==video_id)): continue
                    session.add(VideoJob(creator_id=creator.id,source_platform="youtube",source_url=url,source_video_id=video_id,metadata_json={"title":title,"discovered_by":"youtube-rss"})); imported+=1
        if settings.twitch_client_id and settings.twitch_client_secret:
            for creator in twitch_creators:
                try:
                    videos=await list_twitch_videos(creator.platform_creator_id)
                except Exception:
                    continue
                for video in videos:
                    checked+=1
                    video_id=str(video.get("id") or "")
                    url=str(video.get("url") or "")
                    if not video_id or not url: continue
                    if await session.scalar(select(VideoJob.id).where(VideoJob.source_platform=="twitch",VideoJob.source_video_id==video_id)): continue
                    session.add(VideoJob(creator_id=creator.id,source_platform="twitch",source_url=url,source_video_id=video_id,
                        metadata_json={"title":str(video.get("title") or "")[:500],"discovered_by":"twitch-helix"}))
                    imported+=1
        await session.commit()
    return {"imported":imported,"checked":checked,"checked_at":datetime.now(timezone.utc).isoformat()}

async def expand_creator_pool():
    candidates=await discover_many(); added=0
    async with SessionLocal() as session:
        rows=list((await session.scalars(select(Creator))).all()); existing={(c.platform,c.platform_creator_id.lower()) for c in rows}
        for item in candidates:
            key=(item["platform"],item["platform_creator_id"].lower())
            if key in existing: continue
            session.add(Creator(platform=item["platform"],platform_creator_id=item["platform_creator_id"],display_name=item["display_name"],profile_url=item["profile_url"],channels=item["channels"],metadata_json=item["metadata_json"],status="discovered",monitor_enabled=True)); existing.add(key); added+=1
        await session.commit()
    return {"candidates":len(candidates),"added":added}

async def discovery_loop(stop):
    while not stop.is_set():
        active=await _autonomy_is_active()
        if settings.auto_discover and active:
            try: await expand_creator_pool()
            except Exception: pass
        timeout=max(1800,settings.discovery_interval_seconds) if active else 30
        try: await asyncio.wait_for(stop.wait(),timeout=timeout)
        except asyncio.TimeoutError: pass

async def monitor_loop(stop):
    while not stop.is_set():
        try:
            async with SessionLocal() as session:
                selected = await session.scalar(select(Creator.id).where(Creator.monitor_enabled.is_(True)).limit(1))
            if settings.auto_monitor_rising and selected:
                await import_rising_uploads()
        except Exception:
            pass
        timeout=max(120,settings.rising_monitor_seconds)
        try: await asyncio.wait_for(stop.wait(),timeout=timeout)
        except asyncio.TimeoutError: pass
