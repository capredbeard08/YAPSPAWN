import asyncio
from datetime import datetime, timezone
from sqlalchemy import select
from app.adapters.peakcut import PeakCutClient
from app.config import settings
from app.db import SessionLocal
from app.models import Creator, VideoJob
async def import_rising_uploads():
    data=await PeakCutClient().rising()
    videos=data.get("videos",[]) if isinstance(data,dict) else []
    imported=0
    async with SessionLocal() as session:
        creators=list((await session.scalars(select(Creator).where(Creator.monitor_enabled.is_(True)))).all())
        mapping={str((c.metadata_json or {}).get("peakcut_creator_id")):c for c in creators if (c.metadata_json or {}).get("peakcut_creator_id")}
        for video in videos:
            if not video.get("rising") or video.get("clipped"): continue
            creator=mapping.get(str(video.get("creator") or ""))
            if not creator: continue
            exists=await session.scalar(select(VideoJob.id).where(VideoJob.source_video_id==str(video.get("id"))))
            if exists: continue
            session.add(VideoJob(creator_id=creator.id,source_platform="youtube",source_url=video["url"],source_video_id=str(video["id"]),metadata_json={"title":video.get("title"),"views":video.get("views"),"pace":video.get("pace"),"discovered_by":"peakcut-rising"}))
            imported+=1
        await session.commit()
    return {"imported":imported,"checked":len(videos),"checked_at":datetime.now(timezone.utc).isoformat()}
async def monitor_loop(stop):
    if not settings.auto_monitor_rising: return
    while not stop.is_set():
        try: await import_rising_uploads()
        except Exception: pass
        try: await asyncio.wait_for(stop.wait(),timeout=max(120,settings.rising_monitor_seconds))
        except asyncio.TimeoutError: continue
