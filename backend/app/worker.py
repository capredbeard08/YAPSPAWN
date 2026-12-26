"""Remote yt-dlp + FFmpeg worker for Vercel Daemons or Docker Compose.

All video work runs remotely. Vercel's local filesystem is temporary, so
completed previews are uploaded to the configured S3-compatible object store.
"""
import asyncio
import base64
import hashlib
import io
import json
import logging
import os
import shutil
import signal
import socket
import sys
import tempfile
import urllib.parse
import uuid
import zipfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

import boto3
import httpx
from botocore.config import Config
from app.config import settings
from app.adapters.acquisition import YtDlpAdapter
from app.adapters.clipping import ActivityClipAnalyzer
from app.intelligence import package_clip, rank_clip_candidates
from app.adapters.transcription import transcribe_candidate_result
from app.captions import write_srt
from app.monitor import discovery_loop, monitor_loop
from app.adapters.youtube_publish import decrypt_credentials, upload_video

logging.basicConfig(level=os.getenv("LOG_LEVEL", "INFO").upper(), format="%(asctime)s %(levelname)s %(name)s %(message)s")
logger = logging.getLogger("syncral.worker")

API_URL = os.getenv("SYNCRAL_API_URL", os.getenv("YAPSPAWN_API_URL", "")).rstrip("/")
WORKER_ID = os.getenv("WORKER_ID", socket.gethostname() + "-" + uuid.uuid4().hex[:8])
HEARTBEAT_INTERVAL = 30
STOP = asyncio.Event()


def upload_to_storage(path: Path, key: str) -> str:
    required = {
        "AWS_ENDPOINT_URL_S3": settings.aws_endpoint_url_s3,
        "AWS_ACCESS_KEY_ID": settings.aws_access_key_id,
        "AWS_SECRET_ACCESS_KEY": settings.aws_secret_access_key,
        "AWS_S3_BUCKET": settings.aws_s3_bucket,
    }
    missing = [name for name, value in required.items() if not value]
    if missing:
        raise RuntimeError("S3-compatible storage is not configured; missing: " + ", ".join(missing))

    client = boto3.client(
        "s3",
        endpoint_url=settings.aws_endpoint_url_s3,
        aws_access_key_id=settings.aws_access_key_id,
        aws_secret_access_key=settings.aws_secret_access_key,
        region_name=settings.aws_region,
        config=Config(signature_version="s3v4", s3={"addressing_style": "path"}),
    )
    client.upload_file(
        str(path),
        settings.aws_s3_bucket,
        key,
        ExtraArgs={"ContentType": "video/mp4"},
    )
    # Private-bucket preview URL for the pilot. Refreshing previews after expiry
    # will be handled by a signed-URL endpoint in the next storage iteration.
    return client.generate_presigned_url(
        "get_object",
        Params={"Bucket": settings.aws_s3_bucket, "Key": key},
        ExpiresIn=604800,
    )


async def maintain_lease(api, job_id):
    """Keep the API lease alive while yt-dlp or FFmpeg is doing long work."""
    while True:
        await asyncio.sleep(HEARTBEAT_INTERVAL)
        try:
            response = await api.post(
                f"/v1/worker/{job_id}/heartbeat",
                json={"worker_id": WORKER_ID},
            )
            response.raise_for_status()
            presence = await api.post("/v1/worker/ping", json={"worker_id": WORKER_ID})
            presence.raise_for_status()
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            logger.warning("Lease heartbeat failed for job %s (%s)", job_id, type(exc).__name__)


async def process_job(api, job):
    """Turn one source upload into up to eight distinct, captioned vertical clips."""
    job_id = job["id"]
    lease_task = asyncio.create_task(maintain_lease(api, job_id))
    adapter = None
    work_dir = Path("/tmp/yapspawn-media") / job_id
    work_dir.mkdir(parents=True, exist_ok=True)
    try:
        adapter = YtDlpAdapter(
            work_dir, settings.ytdlp_executable, settings.acquisition_timeout_seconds,
            youtube_cookies=settings.youtube_cookies,
            youtube_cookies_b64=settings.youtube_cookies_b64,
        )
        meta = await adapter.inspect(job["source_url"])
        downloaded = await adapter.download(job["source_url"], job_id)
        source = Path(downloaded["path"])
        candidates = await ActivityClipAnalyzer(clip_seconds=35, max_candidates=8).analyze(
            source, float(meta.get("duration") or 0)
        )
        if not candidates:
            raise RuntimeError("No usable clip candidates were found")

        transcripts, transcript_segments = [], []
        for candidate in candidates:
            try:
                result = await transcribe_candidate_result(
                    source, candidate.start_seconds, candidate.end_seconds-candidate.start_seconds
                )
                transcripts.append(result["text"])
                transcript_segments.append(result["segments"])
            except Exception:
                transcripts.append("")
                transcript_segments.append([])

        # Rank all candidate moments, then render every distinct candidate (up to eight).
        ranked = await rank_clip_candidates(candidates, transcripts, game=str(meta.get("title") or ""))
        order = list(range(len(candidates)))
        if ranked and isinstance(ranked.get("index"), int):
            best = ranked["index"]
            order = [best] + [i for i in order if i != best]
        clips = []
        for clip_index, candidate_index in enumerate(order[:8]):
            candidate = candidates[candidate_index]
            clip_start = max(0.0, candidate.start_seconds)
            clip_length = max(1.0, candidate.end_seconds-candidate.start_seconds)
            output = work_dir / ("clip-%02d.mp4" % (clip_index + 1))
            caption_file = work_dir / ("captions-%02d.srt" % (clip_index + 1))
            segments = transcript_segments[candidate_index]
            caption_count = write_srt(segments, caption_file, clip_length) if segments else 0
            video_chain = "[bg][fg]overlay=(W-w)/2:(H-h)/2,setsar=1"
            if caption_count:
                video_chain += ",subtitles=filename='%s':force_style='FontName=Arial,FontSize=18,Outline=2,Shadow=1,Alignment=2,MarginV=120'" % str(caption_file).replace(":", "\\:")
            vertical_filter = (
                "[0:v]split=2[bg][fg];"
                "[bg]scale=720:1280:force_original_aspect_ratio=increase,crop=720:1280,boxblur=20:10[bg];"
                "[fg]scale=720:1280:force_original_aspect_ratio=decrease[fg];"
                + video_chain + "[v]"
            )
            proc = await asyncio.create_subprocess_exec(
                "ffmpeg", "-y", "-ss", str(clip_start), "-i", str(source), "-t", str(clip_length),
                "-filter_complex", vertical_filter, "-map", "[v]", "-map", "0:a?",
                "-c:v", "libx264", "-preset", "veryfast", "-crf", "24",
                "-c:a", "aac", "-b:a", "128k", "-movflags", "+faststart", str(output),
                stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.PIPE,
            )
            _, stderr = await asyncio.wait_for(proc.communicate(), timeout=900)
            if proc.returncode or not output.exists() or output.stat().st_size == 0:
                raise RuntimeError("FFmpeg render failed for clip %d: " % (clip_index+1) + stderr.decode("utf-8", "replace")[-800:])
            transcript = transcripts[candidate_index]
            packaging = await package_clip(transcript, game=str(meta.get("title") or ""), context=str(meta.get("title") or ""))
            object_key = "clips/%s/clip-%02d.mp4" % (job_id, clip_index+1)
            output_url = await asyncio.to_thread(upload_to_storage, output, object_key)
            clips.append({
                "clip_index": clip_index, "storage_key": object_key, "output_url": output_url,
                "bytes": output.stat().st_size, "start_seconds": clip_start,
                "end_seconds": candidate.end_seconds, "score": candidate.score,
                "transcript": transcript, "transcript_segments": segments,
                "captions_burned_in": bool(caption_count), "caption_count": caption_count,
                "hook": packaging["hook"], "caption": packaging["caption"],
                "hashtags": packaging["hashtags"],
            })

        if not clips:
            raise RuntimeError("No clips could be rendered")
        first = clips[0]
        response = await api.post(
            "/v1/worker/%s/complete" % job_id,
            json={"worker_id": WORKER_ID, "result": {
                "source": meta, "pipeline": "yt-dlp+ffmpeg+multi-clip-object-storage",
                "selection": "AI-ranked candidates" if ranked else "audio-energy+scene-change activity heuristic",
                "selection_reason": ranked.get("reason") if ranked else "Distinct activity windows",
                "candidate_count": len(candidates), "clips": clips, "clip_count": len(clips),
                "storage_key": first["storage_key"], "hook": first["hook"],
                "caption": first["caption"], "hashtags": first["hashtags"],
                "captions_burned_in": first["captions_burned_in"],
            }, "output_url": first["output_url"]},
        )
        response.raise_for_status()
    finally:
        if adapter is not None:
            close = getattr(adapter, "close", None)
            if callable(close):
                close()
        lease_task.cancel()
        try:
            await lease_task
        except asyncio.CancelledError:
            pass
        shutil.rmtree(work_dir, ignore_errors=True)


async def maintain_youtube_lease(api, task_id):
    while True:
        await asyncio.sleep(HEARTBEAT_INTERVAL)
        try:
            response = await api.post(
                f"/v1/worker/youtube/{task_id}/heartbeat",
                json={"worker_id": WORKER_ID},
            )
            response.raise_for_status()
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            logger.warning("YouTube upload lease heartbeat failed task=%s (%s)", task_id, type(exc).__name__)


async def process_youtube_publish(api, task):
    """Upload a queued finished clip from the remote worker, not the API server."""
    task_id = task["task_id"]
    media_path = None
    lease_task = asyncio.create_task(maintain_youtube_lease(api, task_id))
    try:
        async with httpx.AsyncClient(timeout=httpx.Timeout(180.0, connect=30.0), follow_redirects=True) as client:
            async with client.stream("GET", task["media_url"]) as response:
                response.raise_for_status()
                with tempfile.NamedTemporaryFile(suffix=".mp4", delete=False) as media_file:
                    media_path = media_file.name
                    total = 0
                    async for chunk in response.aiter_bytes(1024 * 1024):
                        total += len(chunk)
                        if total > 512 * 1024 * 1024:
                            raise RuntimeError("Clip exceeds the 512 MB YouTube upload limit")
                        media_file.write(chunk)
        credentials = decrypt_credentials(task["encrypted_credentials"])
        if credentials.expired and credentials.refresh_token:
            from google.auth.transport.requests import Request as GoogleRequest
            await asyncio.to_thread(credentials.refresh, GoogleRequest())
        result = await asyncio.to_thread(upload_video, credentials, media_path, task.get("metadata") or {})
        completed = await api.post(
            f"/v1/worker/youtube/{task_id}/complete",
            json={"worker_id": WORKER_ID, "result": result},
        )
        completed.raise_for_status()
        logger.info("YouTube upload completed task=%s video_id=%s", task_id, result.get("video_id"))
    except asyncio.CancelledError:
        raise
    except Exception as exc:
        logger.exception("YouTube upload task %s failed (%s)", task_id, type(exc).__name__)
        try:
            failed = await api.post(
                f"/v1/worker/youtube/{task_id}/fail",
                json={"worker_id": WORKER_ID, "reason": type(exc).__name__ + ": " + str(exc)[:1000]},
            )
            failed.raise_for_status()
        except Exception as report_exc:
            logger.error("Could not report YouTube upload failure task=%s (%s)", task_id, type(report_exc).__name__)
    finally:
        lease_task.cancel()
        try:
            await lease_task
        except asyncio.CancelledError:
            pass
        if media_path and os.path.exists(media_path):
            os.unlink(media_path)



# tests inject an httpx mock transport for artifact uploads
_ARTIFACT_TRANSPORT: httpx.BaseTransport | None = None
ARTIFACT_SERVICE = "github.actions.results.api.v1.ArtifactService"


def _runtime_backend_ids(token: str) -> tuple[str, str]:
    """Read the workflow and job backend ids from the runner's ACTIONS_RUNTIME_TOKEN JWT."""
    payload = token.split(".")[1]
    padded = payload + "=" * (-len(payload) % 4)
    claims = json.loads(base64.urlsafe_b64decode(padded.encode()).decode())
    for part in str(claims.get("scp") or "").split(" "):
        if part.startswith("Actions.Results:"):
            pieces = part.split(":")
            if len(pieces) == 3 and pieces[1] and pieces[2]:
                return pieces[1], pieces[2]
    raise RuntimeError("ACTIONS_RUNTIME_TOKEN has no Actions.Results scope")


def upload_engine3_artifact(path: Path, artifact_name: str, rel: str, retention_days: int = 90) -> bool:
    """Upload one mp4 as its own GitHub Actions artifact, right after it is written.

    Uses the runner's own ACTIONS_RESULTS_URL and ACTIONS_RUNTIME_TOKEN, so no new
    secret is needed. Returns False when not on GitHub Actions or when the upload
    fails; the batch artifact at the end of the run stays as the fallback.
    """
    results_url = os.getenv("ACTIONS_RESULTS_URL", "").strip()
    token = os.getenv("ACTIONS_RUNTIME_TOKEN", "").strip()
    if not results_url or not token:
        return False
    try:
        run_backend_id, job_backend_id = _runtime_backend_ids(token)
        parts = urllib.parse.urlsplit(results_url)
        origin = f"{parts.scheme}://{parts.netloc}"
        twirp = f"{origin}/twirp/{ARTIFACT_SERVICE}/"
        # Zip with no compression: the mp4 is already compressed and this is fast.
        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, "w", zipfile.ZIP_STORED) as archive:
            archive.write(path, arcname=rel)
        payload = buffer.getvalue()
        expires = (datetime.now(timezone.utc) + timedelta(days=retention_days)).strftime("%Y-%m-%dT%H:%M:%SZ")
        headers = {"Authorization": "Bearer " + token}
        with httpx.Client(timeout=180.0, transport=_ARTIFACT_TRANSPORT) as client:
            created = client.post(twirp + "CreateArtifact", headers=headers, json={
                "workflowRunBackendId": run_backend_id,
                "workflowJobRunBackendId": job_backend_id,
                "name": artifact_name,
                "version": 7,
                "mimeType": "application/zip",
                "expiresAt": expires,
            })
            created.raise_for_status()
            body = created.json()
            signed = body.get("signedUploadUrl") or body.get("signed_upload_url")
            if not body.get("ok") or not signed:
                raise RuntimeError("CreateArtifact returned no signed upload URL")
            uploaded = client.put(signed, content=payload, headers={
                "Content-Type": "application/zip",
                "x-ms-blob-type": "BlockBlob",
                "Content-Length": str(len(payload)),
            })
            uploaded.raise_for_status()
            digest = hashlib.sha256(payload).hexdigest()
            finalized = client.post(twirp + "FinalizeArtifact", headers=headers, json={
                "workflowRunBackendId": run_backend_id,
                "workflowJobRunBackendId": job_backend_id,
                "name": artifact_name,
                "size": str(len(payload)),
                "hash": "sha256:" + digest,
            })
            finalized.raise_for_status()
            if not finalized.json().get("ok"):
                raise RuntimeError("FinalizeArtifact did not confirm the upload")
        logger.info("Uploaded per-video artifact %s (%d bytes, %s)", artifact_name, len(payload), rel)
        return True
    except Exception as exc:
        logger.warning(
            "Per-video artifact upload failed for %s (%s: %s); the batch artifact stays as fallback",
            artifact_name, type(exc).__name__, exc,
        )
        return False


def store_engine3_video(path: Path, batch_id: str, slug: str) -> dict:
    """Keep one finished Engine 3 mp4 so the API can serve it.

    On GitHub Actions the mp4 goes into ENGINE3_ARTIFACT_DIR (uploaded as the
    batch artifact at the end) and is also uploaded right now as its own small
    artifact, so Play and Share work as soon as this video is ready. The API
    fetches with output_url set to github-artifact://<run>/<file>.
    Without those variables (a local worker) it falls back to object storage.
    """
    from app.engine3.artifacts import video_artifact_name

    artifact_dir = os.getenv("ENGINE3_ARTIFACT_DIR", "").strip()
    run_id = os.getenv("GITHUB_RUN_ID", "").strip()
    if artifact_dir and run_id:
        rel = f"{batch_id}/{slug}.mp4"
        dest = Path(artifact_dir) / rel
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(path), str(dest))
        upload_engine3_artifact(dest, video_artifact_name(rel), rel)
        return {"storage_key": None, "output_url": f"github-artifact://{run_id}/{rel}"}
    key = f"engine3/{batch_id}/{slug}.mp4"
    url = upload_to_storage(path, key)
    return {"storage_key": key, "output_url": url}


async def process_engine3_batch(api, batch):
    """Write, validate and render a day's stick-figure batch inside the worker."""
    import time

    from app.engine3 import render as engine3_render
    from app.engine3 import writer
    from app.engine3.rules import (
        MIN_SECONDS,
        build_captions_md,
        build_posting_sheet,
        estimate_seconds,
        mix_for_count,
    )

    batch_id = batch["id"]
    niche = batch.get("niche") or "money, mindset and psychology"
    count = max(1, min(10, int(batch.get("count") or 1)))
    handle = batch.get("handle") or ""
    history = list(batch.get("history") or [])
    plan = mix_for_count(count)
    work_dir = Path("/tmp/yapspawn-engine3") / batch_id
    work_dir.mkdir(parents=True, exist_ok=True)
    states = []
    used_titles = list(history)
    used_hooks = []

    def payload():
        return [{
            "position": s["position"],
            "video": s.get("video"),
            "status": s["status"],
            "seconds": s.get("seconds"),
            "storage_key": s.get("storage_key"),
            "output_url": s.get("output_url"),
            "error": s.get("error"),
        } for s in states]

    async def report(stage, detail, progress):
        try:
            response = await api.post(
                f"/v1/worker/engine3/{batch_id}/progress",
                json={"worker_id": WORKER_ID, "stage": stage, "detail": detail[:480],
                      "progress": round(max(0.0, min(1.0, progress)), 3), "videos": payload()},
            )
            response.raise_for_status()
        except Exception as exc:
            logger.warning("Engine 3 progress report failed batch=%s (%s)", batch_id, type(exc).__name__)

    async def fail(reason):
        try:
            response = await api.post(
                f"/v1/worker/engine3/{batch_id}/fail",
                json={"worker_id": WORKER_ID, "reason": reason[:1800], "videos": payload()},
            )
            response.raise_for_status()
        except Exception as exc:
            logger.warning("Engine 3 fail report failed batch=%s (%s)", batch_id, type(exc).__name__)

    last_model_call = 0.0
    try:
        for i in range(count):
            position = i + 1
            video_type = plan[i] if i < len(plan) else "money truth"
            state = {"position": position, "video": None, "status": "writing"}
            states.append(state)
            await report("writing", f"Writing script {position} of {count} ({video_type}).", (i + 0.1) / count)
            if last_model_call:
                wait = 15.0 - (time.monotonic() - last_model_call)
                if wait > 0:
                    await asyncio.sleep(wait)
            try:
                video, problems = await writer.write_script(
                    niche, video_type, position, count, used_titles, used_hooks,
                )
                last_model_call = time.monotonic()
            except writer.WriterConfigError as exc:
                state.update(status="failed", error=str(exc))
                await fail(str(exc))
                return False
            except Exception as exc:
                logger.exception("Engine 3 script failed batch=%s position=%s", batch_id, position)
                state.update(status="failed", error=(type(exc).__name__ + ": " + str(exc))[:600])
                continue
            state["video"] = video
            used_titles.append(" ".join(video.get("TITLE") or []))
            beats = video.get("BEATS") or []
            if beats:
                used_hooks.append(str(beats[0].get("sentence") or "")[:80])
            est = estimate_seconds(beats)
            if est < MIN_SECONDS:
                state.update(status="failed", error=f"Script is about {est:.0f}s, under the 1 minute minimum.")
                await report("rendering", f"Script {position} was too short and skipped.", (i + 1) / count)
                continue
            state["status"] = "rendering"
            await report("rendering", f"Rendering video {position} of {count}: {' '.join(video.get('TITLE') or [])}", (i + 0.4) / count)
            try:
                slug = str(video.get("slug") or f"video-{position}")
                out = work_dir / (slug + ".mp4")
                duration = await asyncio.to_thread(engine3_render.render_video, video, str(out), position, handle)
                state["seconds"] = round(float(duration), 1)
                if duration < MIN_SECONDS:
                    state.update(status="failed", error=f"Rendered video was {duration:.1f}s, under the 1 minute minimum.")
                else:
                    stored = await asyncio.to_thread(store_engine3_video, out, batch_id, slug)
                    state.update(status="ready", **stored)
                try:
                    out.unlink(missing_ok=True)
                    Path(str(out) + ".srt").unlink(missing_ok=True)
                    Path(str(out) + ".voiceover.txt").unlink(missing_ok=True)
                except OSError:
                    pass
            except Exception as exc:
                logger.exception("Engine 3 render failed batch=%s position=%s", batch_id, position)
                state.update(status="failed", error=("Render failed: " + type(exc).__name__ + ": " + str(exc))[:600])
            await report("rendering", f"Finished {position} of {count}.", (i + 1) / count)
        ready = [s for s in states if s.get("status") == "ready" and s.get("video")]
        if not ready:
            errors = [s.get("error") for s in states if s.get("error")]
            await fail("No video finished. " + (errors[0] if errors else "Check the worker log."))
            return False
        rendered = [{**s["video"], "seconds": s.get("seconds")} for s in ready]
        sheet = build_posting_sheet(rendered)
        captions = build_captions_md(rendered)
        response = await api.post(
            f"/v1/worker/engine3/{batch_id}/complete",
            json={"worker_id": WORKER_ID, "videos": payload(), "posting_sheet": sheet, "captions_md": captions},
        )
        response.raise_for_status()
        logger.info("Engine 3 batch %s completed: %s of %s videos ready", batch_id, len(ready), count)
        return True
    except asyncio.CancelledError:
        raise
    except Exception as exc:
        logger.exception("Engine 3 batch %s failed (%s)", batch_id, type(exc).__name__)
        await fail(type(exc).__name__ + ": " + str(exc))
        return False
    finally:
        shutil.rmtree(work_dir, ignore_errors=True)


async def run():
    if not API_URL:
        raise RuntimeError("YAPSPAWN_API_URL must be configured for the remote worker")
    if not settings.worker_token:
        raise RuntimeError("WORKER_TOKEN must be configured for the remote worker")
    if settings.engine3_voice_dir and not os.environ.get("STICK_VOICE_DIR"):
        os.environ["STICK_VOICE_DIR"] = settings.engine3_voice_dir
    if settings.engine3_tts and not os.environ.get("STICK_TTS"):
        os.environ["STICK_TTS"] = settings.engine3_tts
    if settings.engine3_tts_model and not os.environ.get("STICK_TTS_MODEL"):
        os.environ["STICK_TTS_MODEL"] = settings.engine3_tts_model
    if settings.engine3_tts_reference and not os.environ.get("STICK_TTS_REFERENCE"):
        os.environ["STICK_TTS_REFERENCE"] = settings.engine3_tts_reference
    if settings.engine3_kokoro_voice and not os.environ.get("STICK_KOKORO_VOICE"):
        os.environ["STICK_KOKORO_VOICE"] = settings.engine3_kokoro_voice

    # Worker routes authenticate exclusively with the dedicated worker token.
    # Owner sessions protect user routes; the removed legacy app token is not
    # required and must not be sent by background workers.
    headers = {"X-Worker-Token": settings.worker_token}
    from urllib.parse import urlparse
    logger.info("Starting worker id=%s api_host=%s poll_seconds=%s", WORKER_ID, urlparse(API_URL).hostname, settings.worker_poll_seconds)
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGTERM, signal.SIGINT):
        try:
            loop.add_signal_handler(sig, STOP.set)
        except NotImplementedError:
            pass

    scheduled_tasks = [
        asyncio.create_task(monitor_loop(STOP), name="creator-monitor"),
        asyncio.create_task(discovery_loop(STOP), name="creator-discovery"),
    ]
    try:
      async with httpx.AsyncClient(base_url=API_URL, headers=headers, timeout=40) as api:
        last_presence_ping = 0.0
        last_autonomy_tick = 0.0
        while not STOP.is_set():
            if loop.time() - last_presence_ping >= 30:
                last_presence_ping = loop.time()
                try:
                    presence = await api.post("/v1/worker/ping", json={"worker_id": WORKER_ID})
                    presence.raise_for_status()
                    logger.info("Worker heartbeat registered")
                except Exception as exc:
                    logger.warning("Worker presence ping failed (%s)", type(exc).__name__)
            if loop.time() - last_autonomy_tick >= 30:
                last_autonomy_tick = loop.time()
                try:
                    tick = await api.post("/v1/worker/autonomy/tick", json={})
                    tick.raise_for_status()
                    tick_data = tick.json()
                    if tick_data.get("queued"):
                        logger.info("Autonomy queued %s scheduled post(s)", tick_data["queued"])
                except Exception as exc:
                    logger.warning("Autonomy scheduler tick failed (%s)", type(exc).__name__)
            try:
                youtube_response = await api.post("/v1/worker/youtube/claim", json={"worker_id": WORKER_ID})
                youtube_response.raise_for_status()
                youtube_task = youtube_response.json()
                if youtube_task:
                    await process_youtube_publish(api, youtube_task)
                    continue

                try:
                    engine3_response = await api.post("/v1/worker/engine3/claim", json={"worker_id": WORKER_ID})
                    engine3_response.raise_for_status()
                    engine3_batch = engine3_response.json()
                except Exception as exc:
                    logger.warning("Engine 3 claim failed (%s)", type(exc).__name__)
                    engine3_batch = None
                if engine3_batch:
                    logger.info("Claimed Engine 3 batch %s", engine3_batch.get("id"))
                    await process_engine3_batch(api, engine3_batch)
                    continue

                response = await api.post("/v1/worker/claim", json={"worker_id": WORKER_ID})
                response.raise_for_status()
                job = response.json()
                if not job:
                    try:
                        await asyncio.wait_for(STOP.wait(), timeout=settings.worker_poll_seconds)
                    except asyncio.TimeoutError:
                        pass
                    continue
                logger.info("Claimed video job %s", job.get("id"))
                try:
                    await process_job(api, job)
                    logger.info("Completed video job %s", job.get("id"))
                except asyncio.CancelledError:
                    raise
                except Exception as exc:
                    logger.exception("Video job %s failed (%s)", job.get("id"), type(exc).__name__)
                    try:
                        failed = await api.post(
                            f"/v1/worker/{job['id']}/fail",
                            json={
                                "worker_id": WORKER_ID,
                                "reason": (type(exc).__name__ + ": " + str(exc))[:1200],
                            },
                        )
                        failed.raise_for_status()
                    except Exception as fail_exc:
                        # If stopping or API is unavailable, lease expiry permits retry.
                        logger.error("Could not report failure for job %s (%s)", job.get("id"), type(fail_exc).__name__)
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                logger.warning("Worker queue poll failed (%s)", type(exc).__name__)
                try:
                    await asyncio.wait_for(
                        STOP.wait(), timeout=max(5, settings.worker_poll_seconds)
                    )
                except asyncio.TimeoutError:
                    pass
    finally:
        for task in scheduled_tasks:
            task.cancel()
        await asyncio.gather(*scheduled_tasks, return_exceptions=True)


# --- Engine 3 only mode (GitHub Actions worker) -----------------------------

_TRANSPORT: httpx.AsyncBaseTransport | None = None  # tests inject a mock transport


async def run_engine3_once() -> int:
    """Claim queued Engine 3 batches until none are left, then exit.

    Used by the GitHub Actions worker: one run drains the queue and stops, so the
    workflow finishes instead of polling forever. Returns a process exit code.
    """
    if not API_URL:
        raise RuntimeError("YAPSPAWN_API_URL must be configured for the remote worker")
    if not settings.worker_token:
        raise RuntimeError("WORKER_TOKEN must be configured for the remote worker")
    if settings.engine3_voice_dir and not os.environ.get("STICK_VOICE_DIR"):
        os.environ["STICK_VOICE_DIR"] = settings.engine3_voice_dir
    if settings.engine3_tts and not os.environ.get("STICK_TTS"):
        os.environ["STICK_TTS"] = settings.engine3_tts
    if settings.engine3_tts_model and not os.environ.get("STICK_TTS_MODEL"):
        os.environ["STICK_TTS_MODEL"] = settings.engine3_tts_model
    if settings.engine3_tts_reference and not os.environ.get("STICK_TTS_REFERENCE"):
        os.environ["STICK_TTS_REFERENCE"] = settings.engine3_tts_reference
    if settings.engine3_kokoro_voice and not os.environ.get("STICK_KOKORO_VOICE"):
        os.environ["STICK_KOKORO_VOICE"] = settings.engine3_kokoro_voice
    headers = {"X-Worker-Token": settings.worker_token}
    from urllib.parse import urlparse
    logger.info(
        "Starting Engine 3 worker id=%s api_host=%s batch_hint=%s",
        WORKER_ID, urlparse(API_URL).hostname, os.getenv("ENGINE3_BATCH_ID", "") or "(none)",
    )
    failed = False
    async with httpx.AsyncClient(base_url=API_URL, headers=headers, timeout=40, transport=_TRANSPORT) as api:
        while True:
            try:
                response = await api.post("/v1/worker/engine3/claim", json={"worker_id": WORKER_ID})
                response.raise_for_status()
                batch = response.json()
            except Exception as exc:
                logger.error("Engine 3 claim failed (%s: %s)", type(exc).__name__, exc)
                return 1
            if not batch:
                break
            logger.info("Claimed Engine 3 batch %s", batch.get("id"))
            try:
                ok = await process_engine3_batch(api, batch)
            except Exception as exc:
                logger.exception("Engine 3 batch %s stopped with an error (%s)", batch.get("id"), type(exc).__name__)
                ok = False
            if not ok:
                failed = True
    logger.info("Engine 3 queue is empty; worker exiting (failed=%s)", failed)
    return 1 if failed else 0


if __name__ == "__main__":
    if "--engine3" in sys.argv[1:]:
        raise SystemExit(asyncio.run(run_engine3_once()))
    asyncio.run(run())
