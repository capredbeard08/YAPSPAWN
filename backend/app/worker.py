"""Remote yt-dlp + FFmpeg worker for Vercel Daemons or Docker Compose.

All video work runs remotely. Vercel's local filesystem is temporary, so
completed previews are uploaded to Cloudflare R2 before the job is completed.
"""
import asyncio
import os
import signal
import socket
import uuid
from pathlib import Path

import httpx
from app.config import settings
from app.adapters.acquisition import YtDlpAdapter

API_URL=os.getenv("YAPSPAWN_API_URL","http://api:8000").rstrip("/")
WORKER_ID=os.getenv("WORKER_ID",socket.gethostname()+"-"+uuid.uuid4().hex[:8])
HEARTBEAT_INTERVAL=30
STOP=asyncio.Event()


def upload_to_r2(path: Path, key: str) -> str:
    import boto3
    required = {
        "R2_ACCOUNT_ID": settings.r2_account_id,
        "R2_ACCESS_KEY_ID": settings.r2_access_key_id,
        "R2_SECRET_ACCESS_KEY": settings.r2_secret_access_key,
        "R2_BUCKET": settings.r2_bucket,
        "R2_PUBLIC_BASE_URL": settings.r2_public_base_url,
    }
    missing = [name for name, value in required.items() if not value]
    if missing:
        raise RuntimeError("R2 storage is not configured; missing: " + ", ".join(missing))
    client = boto3.client(
        "s3",
        endpoint_url=f"https://{settings.r2_account_id}.r2.cloudflarestorage.com",
        aws_access_key_id=settings.r2_access_key_id,
        aws_secret_access_key=settings.r2_secret_access_key,
        region_name="auto",
    )
    client.upload_file(str(path), settings.r2_bucket, key, ExtraArgs={"ContentType":"video/mp4"})
    return settings.r2_public_base_url.rstrip("/") + "/" + key


async def maintain_lease(api, job_id):
    """Keep the API lease alive while yt-dlp or FFmpeg is doing long work."""
    while True:
        await asyncio.sleep(HEARTBEAT_INTERVAL)
        response=await api.post(f"/v1/worker/{job_id}/heartbeat",json={"worker_id":WORKER_ID})
        response.raise_for_status()


async def process_job(api, job):
    job_id=job["id"]
    lease_task=asyncio.create_task(maintain_lease(api,job_id))
    work_dir=Path("/tmp/yapspawn-media")/job_id
    work_dir.mkdir(parents=True,exist_ok=True)
    try:
        adapter=YtDlpAdapter(work_dir,settings.ytdlp_executable,settings.acquisition_timeout_seconds)
        meta=await adapter.inspect(job["source_url"])
        downloaded=await adapter.download(job["source_url"],job_id)
        source=Path(downloaded["path"])
        output=work_dir/"yapspawn-preview.mp4"
        # First runnable slice: 30-second vertical preview, not AI-ranked gaming highlights.
        proc=await asyncio.create_subprocess_exec(
            "ffmpeg","-y","-ss","0","-i",str(source),"-t","30",
            "-vf","scale=720:1280:force_original_aspect_ratio=increase,crop=720:1280",
            "-c:v","libx264","-preset","veryfast","-crf","24",
            "-c:a","aac","-b:a","128k","-movflags","+faststart",str(output),
            stdout=asyncio.subprocess.DEVNULL,stderr=asyncio.subprocess.PIPE
        )
        _,stderr=await asyncio.wait_for(proc.communicate(),timeout=900)
        if proc.returncode or not output.exists() or output.stat().st_size==0:
            raise RuntimeError("FFmpeg render failed: "+stderr.decode("utf-8","replace")[-1000:])
        object_key=f"previews/{job_id}/yapspawn-preview.mp4"
        output_url=await asyncio.to_thread(upload_to_r2,output,object_key)
        response=await api.post(
            f"/v1/worker/{job_id}/complete",
            json={
                "worker_id":WORKER_ID,
                "result":{
                    "source":meta,"bytes":output.stat().st_size,
                    "pipeline":"yt-dlp+ffmpeg+r2",
                    "selection":"first-30-seconds-preview; not AI-ranked",
                    "storage_key":object_key,
                },
                "output_url":output_url,
            },
        )
        response.raise_for_status()
    finally:
        lease_task.cancel()
        try:
            await lease_task
        except asyncio.CancelledError:
            pass


async def run():
    headers={"X-App-Token":settings.app_token,"X-Worker-Token":settings.worker_token}
    loop=asyncio.get_running_loop()
    for sig in (signal.SIGTERM, signal.SIGINT):
        try:
            loop.add_signal_handler(sig,STOP.set)
        except NotImplementedError:
            pass
    async with httpx.AsyncClient(base_url=API_URL,headers=headers,timeout=40) as api:
        while not STOP.is_set():
            try:
                response=await api.post("/v1/worker/claim",json={"worker_id":WORKER_ID})
                response.raise_for_status()
                job=response.json()
                if not job:
                    try:
                        await asyncio.wait_for(STOP.wait(),timeout=settings.worker_poll_seconds)
                    except asyncio.TimeoutError:
                        pass
                    continue
                try:
                    await process_job(api,job)
                except asyncio.CancelledError:
                    raise
                except Exception as exc:
                    try:
                        failed=await api.post(
                            f"/v1/worker/{job['id']}/fail",
                            json={"worker_id":WORKER_ID,"reason":(type(exc).__name__+": "+str(exc))[:1200]},
                        )
                        failed.raise_for_status()
                    except Exception:
                        # If the daemon is stopping or the API is unavailable, the lease expires
                        # and another worker attempt can reclaim the job.
                        pass
            except asyncio.CancelledError:
                raise
            except Exception:
                try:
                    await asyncio.wait_for(STOP.wait(),timeout=max(5,settings.worker_poll_seconds))
                except asyncio.TimeoutError:
                    pass


if __name__=="__main__":
    asyncio.run(run())
