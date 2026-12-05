import asyncio
import shutil
import subprocess
import shutil
import uuid
from pathlib import Path

import pytest

from app import worker


class FakeResponse:
    def raise_for_status(self):
        return None


class FakeAPI:
    def __init__(self):
        self.calls = []

    async def post(self, path, json):
        self.calls.append((path, json))
        return FakeResponse()


def test_worker_processes_video_to_uploaded_vertical_clip(tmp_path, monkeypatch):
    if not shutil.which("ffmpeg"):
        pytest.skip("ffmpeg is required for media pipeline integration test")
    source = tmp_path / "source.mp4"
    subprocess.run([
        "ffmpeg", "-v", "error", "-y",
        "-f", "lavfi", "-i", "testsrc2=size=640x360:rate=24",
        "-f", "lavfi", "-i", "sine=frequency=900:sample_rate=16000",
        "-t", "5", "-c:v", "libx264", "-pix_fmt", "yuv420p",
        "-c:a", "aac", str(source),
    ], check=True)

    class FakeAcquisition:
        def __init__(self, *args, **kwargs):
            pass

        async def inspect(self, url):
            return {"id": "fixture", "title": "Test gaming clip", "duration": 5}

        async def download(self, url, job_id):
            return {"path": str(source), "bytes": source.stat().st_size}

    uploaded = {}
    def fake_upload(path, key):
        remote_copy = tmp_path / "uploaded-clip.mp4"
        shutil.copy2(path, remote_copy)
        uploaded["path"] = remote_copy
        uploaded["key"] = key
        return "https://storage.example/signed.mp4"

    async def fake_transcription(source_path, start, duration):
        return {"text": "That was a clutch play", "segments": [{"start": 0.2, "end": 1.4, "text": "That was a clutch play"}]}

    monkeypatch.setattr(worker, "YtDlpAdapter", FakeAcquisition)
    monkeypatch.setattr(worker, "transcribe_candidate_result", fake_transcription)
    monkeypatch.setattr(worker, "upload_to_storage", fake_upload)

    api = FakeAPI()
    job_id = str(uuid.uuid4())
    asyncio.run(worker.process_job(api, {
        "id": job_id,
        "source_url": "https://www.youtube.com/watch?v=fixture",
    }))

    complete = next((payload for path, payload in api.calls if path.endswith("/complete")), None)
    assert complete is not None
    assert complete["output_url"] == "https://storage.example/signed.mp4"
    assert complete["result"]["candidate_count"] >= 1
    assert complete["result"]["captions_burned_in"] is True
    assert complete["result"]["caption_count"] == 1
    assert complete["result"]["transcript"] == "That was a clutch play"
    assert complete["result"]["selection"].startswith("audio-energy+scene-change")
    assert uploaded["key"] == f"clips/{job_id}/yapspawn-clip.mp4"
    assert uploaded["path"].is_file()
    assert uploaded["path"].stat().st_size > 0
    probe = subprocess.run(
        ["ffprobe", "-v", "error", "-select_streams", "v:0",
         "-show_entries", "stream=width,height", "-of", "csv=s=x:p=0",
         str(uploaded["path"])],
        check=True, capture_output=True, text=True,
    )
    assert probe.stdout.strip() == "720x1280"
    assert not (Path("/tmp/yapspawn-media") / job_id).exists()
