import asyncio, os, socket, uuid, httpx
from app.config import settings
from app.adapters.peakcut import PeakCutClient
API_URL=os.getenv("YAPSPAWN_API_URL","http://api:8000").rstrip("/")
WORKER_ID=os.getenv("WORKER_ID",socket.gethostname()+"-"+uuid.uuid4().hex[:8])
async def process_job(api,peakcut,job):
    creator=job.get("creator")
    pc_creator_id=None
    if creator and creator.get("channels"):
        response=await api.post("/v1/creators/"+creator["id"]+"/follow?record=true")
        response.raise_for_status()
        pc_creator_id=(response.json().get("peakcut") or {}).get("creator",{}).get("id")
    pc_job=await peakcut.create_video_job(job["source_url"],pc_creator_id,(job.get("metadata_json") or {}).get("options") or {})
    pc_job_id=str(pc_job.get("id") or "")
    if not pc_job_id: raise RuntimeError("PeakCut did not return a job ID")
    deadline=asyncio.get_running_loop().time()+settings.peakcut_job_timeout_seconds
    while asyncio.get_running_loop().time()<deadline:
        await api.post("/v1/worker/"+job["id"]+"/heartbeat",headers={"X-Worker-Token":settings.worker_token},json={"worker_id":WORKER_ID})
        current=await peakcut.get_job(pc_job_id)
        state=str(current.get("status") or "").lower()
        if state in {"done","completed","complete"}:
            await api.post("/v1/worker/"+job["id"]+"/complete",headers={"X-Worker-Token":settings.worker_token},json={"worker_id":WORKER_ID,"result":{"peakcut_job_id":pc_job_id,"peakcut":current}})
            return
        if state in {"error","failed","cancelled"}: raise RuntimeError(str(current.get("error") or current.get("stage") or "PeakCut job failed")[:1000])
        await asyncio.sleep(settings.peakcut_poll_seconds)
    raise TimeoutError("PeakCut job exceeded configured timeout")
async def run():
    headers={"X-App-Token":settings.app_token,"X-Worker-Token":settings.worker_token}
    async with httpx.AsyncClient(base_url=API_URL,headers=headers,timeout=30) as api:
        while True:
            try:
                if not settings.peakcut_base_url:
                    await asyncio.sleep(30)
                    continue
                peakcut=PeakCutClient()
                response=await api.post("/v1/worker/claim",json={"worker_id":WORKER_ID})
                response.raise_for_status()
                job=response.json()
                if not job: await asyncio.sleep(settings.worker_poll_seconds); continue
                try: await process_job(api,peakcut,job)
                except Exception as exc:
                    await api.post("/v1/worker/"+job["id"]+"/fail",headers={"X-Worker-Token":settings.worker_token},json={"worker_id":WORKER_ID,"reason":(type(exc).__name__+": "+str(exc))[:1000]})
            except Exception: await asyncio.sleep(max(5,settings.worker_poll_seconds))
if __name__=="__main__": asyncio.run(run())
