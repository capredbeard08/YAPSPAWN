"""One-off Engine 3 voice and per-video artifact check for the GitHub runner.

Not part of the app. It renders one real Engine 3 video with Chatterbox-Nano,
measures the audio, tests exaggeration values, then renders two short videos and
proves that the first video's own artifact can be fetched through the real
/v1/engine3/videos/{id}/video route while the second video is still rendering.
"""
from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import subprocess
import sys
import threading
import time
import uuid
import wave
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))
OUT = ROOT / "spike" / "voice" / "out"
OUT.mkdir(parents=True, exist_ok=True)


class Capture(logging.Handler):
    def __init__(self):
        super().__init__()
        self.lines: list[str] = []

    def emit(self, record):
        self.lines.append(record.getMessage())


capture = Capture()
root_logger = logging.getLogger("syncral")
root_logger.setLevel(logging.INFO)
root_logger.addHandler(capture)
root_logger.addHandler(logging.StreamHandler(sys.stdout))


def _wav_info(path: Path) -> dict:
    with wave.open(str(path)) as wf:
        seconds = wf.getnframes() / wf.getframerate()
        return {"seconds": round(seconds, 2), "rate": wf.getframerate(), "channels": wf.getnchannels(), "bytes": path.stat().st_size}


def _stats(samples) -> dict:
    import numpy as np

    arr = np.asarray(samples, dtype=np.float32).reshape(-1)
    rms = float(np.sqrt(np.mean(arr * arr))) if arr.size else 0.0
    peak = float(np.max(np.abs(arr))) if arr.size else 0.0
    return {"rms": round(rms, 4), "peak": round(peak, 4)}


def _ffprobe(path: Path) -> dict:
    raw = subprocess.run(
        ["ffprobe", "-v", "error", "-print_format", "json", "-show_format", "-show_streams", str(path)],
        capture_output=True, text=True, check=True,
    ).stdout
    data = json.loads(raw)
    audio = next((s for s in data.get("streams", []) if s.get("codec_type") == "audio"), {})
    video = next((s for s in data.get("streams", []) if s.get("codec_type") == "video"), {})
    return {
        "seconds": round(float(data.get("format", {}).get("duration") or 0), 2),
        "audio_codec": audio.get("codec_name"),
        "audio_rate": audio.get("sample_rate"),
        "audio_channels": audio.get("channels"),
        "audio_seconds": round(float(audio.get("duration") or 0), 2),
        "video_codec": video.get("codec_name"),
        "video_size": f"{video.get('width')}x{video.get('height')}",
        "fps": video.get("r_frame_rate"),
        "bytes": path.stat().st_size,
    }


def _read_install_metric(name: str) -> str:
    path = Path(f"/tmp/{name}")
    return path.read_text().strip() if path.exists() else ""


def main() -> int:
    from app import engine3_routes, worker as worker_module
    from app.config import settings
    from app.engine3 import engine, render as engine3_render, rules, voice

    result: dict = {"generated_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "python": sys.version.split()[0]}
    result["install"] = {
        "old_requirements_seconds": _read_install_metric("install_old_seconds.txt"),
        "old_site_packages_mb": _read_install_metric("install_old_size.txt"),
        "new_requirements_seconds": _read_install_metric("install_new_seconds.txt"),
        "new_site_packages_mb": _read_install_metric("install_new_size.txt"),
        "torch_install_seconds": _read_install_metric("install_torch_seconds.txt"),
    }

    os.environ.setdefault("STICK_TTS", "chatterbox")
    os.environ.setdefault("STICK_TTS_MODEL", "nano")
    os.environ.setdefault("STICK_TTS_DEVICE", "cpu")
    result["provider"] = voice.provider()
    result["model_setting"] = voice.chatterbox_model()
    result["device"] = voice.chatterbox_device()

    # 1) Fixed neutral reference clip (made once with the model's built-in voice).
    t0 = time.monotonic()
    ref = voice.ensure_reference()
    result["reference"] = {
        "path": str(ref.relative_to(ROOT)),
        **_wav_info(ref),
        "generated_this_run": time.monotonic() - t0 > 0.05 and "Wrote fixed Chatterbox reference clip" in "\n".join(capture.lines),
        "sha256": hashlib.sha256(ref.read_bytes()).hexdigest(),
        "text": voice.REFERENCE_TEXT,
    }

    # 2) Exaggeration values (test three, keep 0.7).
    probe_text = "Let me tell you a story about money, patience, and the small choices that add up over time."
    variants = []
    for value in ("0.5", "0.7", "1.0"):
        os.environ["STICK_TTS_EXAGGERATION"] = value
        voice._conditioned_key = None  # rebuild conditionals for the new value
        started = time.monotonic()
        samples, sr = voice.chatterbox_tts(probe_text)
        secs = len(samples) / sr
        variants.append({
            "exaggeration": value,
            "seconds": round(secs, 2),
            "words_per_second": round(len(probe_text.split()) / secs, 2) if secs else None,
            "seconds_to_generate": round(time.monotonic() - started, 2),
            **_stats(samples),
        })
    os.environ["STICK_TTS_EXAGGERATION"] = "0.7"
    voice._conditioned_key = None
    result["exaggeration_tests"] = variants
    result["exaggeration_kept"] = voice.chatterbox_exaggeration()

    # 3) Inline emotion tags are accepted by the model and stripped from captions.
    tag_sentences = ["I kept going [chuckle] anyway.", "I kept going anyway."]
    tag_audio = []
    for text in tag_sentences:
        samples, sr = voice.chatterbox_tts(text)
        tag_audio.append({"text": text, "seconds": round(len(samples) / sr, 2), **_stats(samples)})
    result["tag_test"] = {
        "with_tag": tag_audio[0],
        "without_tag": tag_audio[1],
        "strip_check": voice.strip_tags(tag_sentences[0]),
    }

    # 4) One real Engine 3 video render with the committed script.
    script = json.loads((ROOT / "spike" / "voice" / "script.json").read_text())
    video, notes = rules.repair_video(script, index=1, used_slugs=set())
    problems = rules.check_batch([video], [])
    out_mp4 = OUT / "video.mp4"
    capture.lines.clear()
    started = time.monotonic()
    duration = engine3_render.render_video(video, str(out_mp4), seed=1, handle="")
    wall = time.monotonic() - started
    logs = "\n".join(capture.lines)
    fallback = ("falling back to Piper" in logs) or ("Used Piper fallback" in logs)
    used = "piper-fallback" if fallback else ("chatterbox" if "Chatterbox voice:" in logs else "unknown")
    srt_path = out_mp4.with_suffix(".srt")
    srt_text = srt_path.read_text() if srt_path.exists() else ""
    result["render"] = {
        "wall_seconds": round(wall, 1),
        "returned_seconds": round(float(duration), 2),
        "voice_used": used,
        "voice_log": next((line for line in capture.lines if "Chatterbox voice:" in line or "fallback" in line), ""),
        "probe": _ffprobe(out_mp4),
        "in_64_75_window": voice.in_window(float(duration)),
        "word_count_raw": rules.word_count(video["BEATS"]),
        "word_count_spoken": sum(len(voice.strip_tags(b["sentence"]).split()) for b in video["BEATS"]),
        "beat_count": len(video["BEATS"]),
        "check_batch_problems": problems,
        "repair_notes": notes,
        "srt_caption_blocks": len([b for b in srt_text.strip().split("\n\n") if b]),
        "srt_has_brackets": "[" in srt_text,
        "srt_has_tag_words": bool(re.search(r"chuckle|sigh|laugh", srt_text, re.I)),
        "srt_first_last": srt_text.strip().split("\n\n")[0].splitlines()[:2] + srt_text.strip().split("\n\n")[-1].splitlines()[:2] if srt_text.strip() else [],
        "mp4_bytes": out_mp4.stat().st_size,
    }

    # 5) Per-video artifact fetch while the next video is still rendering.
    artifact_dir = Path(os.environ.get("ENGINE3_ARTIFACT_DIR") or (OUT / "artifacts"))
    artifact_dir.mkdir(parents=True, exist_ok=True)
    os.environ["ENGINE3_ARTIFACT_DIR"] = str(artifact_dir)
    run_id = os.environ.get("GITHUB_RUN_ID", "")
    gh_token = os.environ.get("GITHUB_TOKEN", "")
    repo = "capredbeard08/YAPSPAWN"
    result["fetch_test"] = {
        "run_id": run_id,
        "runtime_env_present": bool(os.environ.get("ACTIONS_RESULTS_URL") and os.environ.get("ACTIONS_RUNTIME_TOKEN")),
        "github_token_present": bool(gh_token),
    }

    def render_video_obj(sentences, title):
        return {
            "slug": title.lower().replace(" ", "-"),
            "TYPE": "money truth",
            "TITLE": [title],
            "SUBTITLE": "CHECK",
            "CAPTION": "Check.",
            "TAGS": ["#money", "#mindset", "#psychology", "#habits"],
            "BEATS": [{"sentence": s, "scene": "big", "args": {"main": "SMALL HABITS"}} for s in sentences],
        }

    test = result["fetch_test"]
    if run_id and gh_token:
        batch_id = "check-" + uuid.uuid4().hex[:8]
        short_a = OUT / "short_a.mp4"
        short_b = OUT / "short_b.mp4"
        started = time.monotonic()
        # Short test clips: no 64 s tail padding for these two fetch-test videos.
        engine.TARGET_MIN = 1.0
        dur_a = engine3_render.render_video(
            render_video_obj(["Small habits build quiet wealth over time.", "Start today and let it grow."], "Video A"),
            str(short_a), seed=3,
        )
        stored_a = worker_module.store_engine3_video(short_a, batch_id, "video-a")
        saved_a = artifact_dir / batch_id / "video-a.mp4"
        a_bytes = saved_a.read_bytes()
        (OUT / "short_a.mp4").write_bytes(a_bytes)
        upload_started = time.monotonic()
        test.update({"short_a_seconds": round(dur_a, 2), "stored_a": stored_a, "a_artifact_bytes": len(a_bytes)})

        b_done = threading.Event()
        b_error: list[str] = []
        dur_b: list[float] = []

        def render_b():
            try:
                dur_b.append(engine3_render.render_video(
                    render_video_obj([
                        "Small habits grow into calm and steady wealth.",
                        "Give every dollar a quiet job to do today.",
                        "Then rest well and let your money work for you.",
                        "Keep the plan simple and the fees very low.",
                        "Watch the small choices become your best friend.",
                    ], "Video B"),
                    str(short_b), seed=4,
                ))
            except Exception as exc:  # noqa: BLE001
                b_error.append(type(exc).__name__ + ": " + str(exc))
            finally:
                b_done.set()

        thread = threading.Thread(target=render_b, daemon=True)
        thread.start()

        from fastapi import FastAPI
        from fastapi.testclient import TestClient
        from app.db import get_session
        from app.security import require_app_token, require_worker_token

        fake = type("FakeVideo", (), {})()
        fake.id = uuid.uuid4()
        fake.status = "ready"
        fake.storage_key = None
        fake.output_url = stored_a["output_url"]
        fake.youtube = {}

        class FakeSession:
            async def get(self, _model, _key):
                return fake

            async def commit(self):
                return None

        app = FastAPI()
        app.include_router(engine3_routes.router)

        async def allowed():
            return None

        async def fake_session():
            yield FakeSession()

        app.dependency_overrides[require_app_token] = allowed
        app.dependency_overrides[require_worker_token] = allowed
        app.dependency_overrides[get_session] = fake_session
        settings.github_engine2_token = gh_token
        settings.github_engine2_repo = repo
        settings.engine3_cache_dir = str(OUT / "api-cache")
        engine3_routes._artifact_locks.clear()
        client = TestClient(app)

        attempts = []
        response = None
        fetch_started = time.monotonic()
        while time.monotonic() - fetch_started < 60:
            response = client.get(f"/v1/engine3/videos/{fake.id}/video")
            attempts.append(response.status_code)
            if response.status_code == 200:
                break
            time.sleep(2)
        fetched_at = time.monotonic()
        b_still_rendering = not b_done.is_set()
        import httpx
        headers = {"Authorization": "Bearer " + gh_token, "Accept": "application/vnd.github+json"}
        run_status = httpx.get(f"https://api.github.com/repos/{repo}/actions/runs/{run_id}", headers=headers, timeout=30).json().get("status")
        artifacts = httpx.get(f"https://api.github.com/repos/{repo}/actions/runs/{run_id}/artifacts?per_page=100", headers=headers, timeout=30).json().get("artifacts", [])
        names_at_fetch = [a.get("name") for a in artifacts]
        thread.join(timeout=300)
        engine.TARGET_MIN = 64.0
        stored_b = worker_module.store_engine3_video(short_b, batch_id, "video-b") if short_b.exists() else None
        if (artifact_dir / batch_id / "video-b.mp4").exists():
            (OUT / "short_b.mp4").write_bytes((artifact_dir / batch_id / "video-b.mp4").read_bytes())
        test.update({
            "batch_id": batch_id,
            "fetch_status": response.status_code if response is not None else None,
            "fetch_attempts": attempts,
            "fetch_seconds_after_b_start": round(fetched_at - upload_started, 1),
            "fetch_bytes": len(response.content) if response is not None else 0,
            "fetch_bytes_match": bool(response is not None and response.content == a_bytes),
            "b_still_rendering_when_fetched": b_still_rendering,
            "run_status_when_fetched": run_status,
            "per_video_artifact_name": "engine3-video-" + (batch_id + "-video-a"),
            "per_video_artifact_visible_at_fetch": ("engine3-video-" + batch_id + "-video-a") in names_at_fetch,
            "batch_artifact_visible_at_fetch": "engine3-videos" in names_at_fetch,
            "artifacts_at_fetch": names_at_fetch,
            "short_b_seconds": round(dur_b[0], 2) if dur_b else None,
            "short_b_error": b_error[0] if b_error else None,
            "stored_b": stored_b,
            "total_fetch_test_seconds": round(time.monotonic() - started, 1),
        })
    else:
        test["skipped"] = "GITHUB_RUN_ID or GITHUB_TOKEN missing"

    (OUT / "result.json").write_text(json.dumps(result, indent=2))
    (ROOT / "spike" / "voice" / "result.json").write_text(json.dumps(result, indent=2))
    print("=== RESULT ===")
    print(json.dumps(result, indent=2))
    return 0


if __name__ == "__main__":
    try:
        code = main()
    except Exception:
        import traceback
        text = traceback.format_exc()
        (ROOT / "spike" / "voice" / "last_run.log").write_text(text)
        print(text)
        code = 1
    raise SystemExit(code)
