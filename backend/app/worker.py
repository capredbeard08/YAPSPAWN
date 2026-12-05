""""Remote yt-dlp + FFmpeg worker. Media processing never runs on the phone."""
import asyncio, os, socket, uuid
from pathlib import Path
import httpx
from app.config import settings
from app.adapters.acquisition import YtDlpAdapter

API_URL=os.getenv("YAPSPAWN_API_URL","http://api:8000").rstrip("/")
WORKER_ID=os.getenv("WORKER_ID",socket.gethostname()+"-"+uuid.uuid4().hex[:8])
HEARTBEAT_INTERVAL=30

async def maintain_lease(api,job_id):
    """Keep the API lease alive while yt-dlp or FFmpeg is doing long work."""
    while True:
        await asyncio.sleep(HEARTBEAT_INTERVAL)
        response=await api.post(f"/v1/worker/{job_id}/heartbeat",json={"worker_id":WORKER_ID})
        response.raise_for_status()

async def process_job(api,job):
    job_id=job["id"]
    lease_task=asyncio.create_task(maintain_lease(api,job_id))
    try:
        adapter=YtDlpAdapter(settings.media_storage_dir,settings.ytdlp_executable,settings.acquisition_timeout_seconds)
        meta=await adapter.inspect(job["source_url"])
        downloaded=await adapter.download(job["source_url"],job_id)
        source=Path(downloaded["path"])
        output=Path(settings.media_storage_dir)/job_id/"yapspawn-preview.mp4"
        # First runnable slice: a verified 30-second vertical preview, not AI-ranked gaming highlights.
        proc=await asyncio.create_subprocess_exec("ffmpeg","-y","-ss","0","-i",str(source),"-t","30","-vf","scale=720:1280:force_original_aspect_ratio=increase,crop=720:1280","-c:v","libx264","-preset","veryfast","-crf","24","-c:a","aac","-b:a","128k","-movflags","+faststart",str(output),stdout=asyncio.subprocess.DEVNULL,stderr=asyncio.subprocess.PIPE)
        _,stderr=await asyncio.wait_for(proc.communicate(),timeout=900)
        if proc.returncode or not output.exists() or output.stat().st_size==0:
            raise RuntimeError("FFmpeg render failed: "+stderr.decode("utf-8","replace")[-1000:])
        await api.post(f"/v1/worker/{job_id}/complete",json={"worker_id":WORKER_ID,"result":{"source":meta,"clip_path":str(output),"bytes":output.stat().st_size,"pipeline":"yt-dlp+ffmpeg","selection":"first-30-seconds-preview; not AI-ranked"},"output_url":f"/media/{job_id}/yapspawn-preview.mp4"})
    finally:
        lease_task.cancel()
        try:
            await lease_task
        except asyncio.CancelledError:
            pass

async def run():
    headers={"X-App-Token":settings.app_token,"X-Worker-Token":settings.worker_token}
    async with httpx.AsyncClient(base_url=API_URL,headers=headers,timeout=40) as api:
        while True:
            try:
                response=await api.post("/v1/worker/claim",json={"worker_id":WORKER_ID})
                response.raise_for_status()
                job=response.json()
                if not job:
                    await asyncio.sleep(settings.worker_poll_seconds)
                    continue
                try:
                    await process_job(api,job)
                except Exception as exc:
                    await api.post(f"/v1/worker/{job['id']}/fail",json={"worker_id":WORKER_ID,"reason":(type(exc).__name__+": "+str(exc))[:1200]})
            except Exception:
                await asyncio.sleep(max(5,settings.worker_poll_seconds))

if __name__=="__main__":
    asyncio.run(run())
