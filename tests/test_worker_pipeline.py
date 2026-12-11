import asyncio
import shutil
import subprocess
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


def test_worker_processes_video_to_uploaded_vertical_clips(tmp_path, monkeypatch):
    if not shutil.which("ffmpeg") or not shutil.which("ffprobe"):
        pytest.skip("ffmpeg and ffprobe are required for media pipeline integration test")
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
        remote_copy = tmp_path / Path(key).name
        shutil.copy2(path, remote_copy)
        uploaded[key] = remote_copy
        return "https://storage.example/" + key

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
    result = complete["result"]
    clips = result["clips"]
    assert result["clip_count"] == len(clips)
    assert 1 <= len(clips) <= 8
    assert result["candidate_count"] >= len(clips)
    assert result["captions_burned_in"] is True
    assert result["selection"].startswith(("AI-ranked", "audio-energy+scene-change"))
    assert len({clip["storage_key"] for clip in clips}) == len(clips)
    assert len({clip["output_url"] for clip in clips}) == len(clips)

    first = clips[0]
    assert complete["output_url"] == first["output_url"]
    assert first["caption_count"] == 1
    assert first["transcript"] == "That was a clutch play"
    assert first["captions_burned_in"] is True
    assert first["storage_key"] == f"clips/{job_id}/clip-01.mp4"
    assert first["storage_key"] in uploaded
    assert all(path.is_file() and path.stat().st_size > 0 for path in uploaded.values())

    probe = subprocess.run(
        ["ffprobe", "-v", "error", "-select_streams", "v:0",
         "-show_entries", "stream=width,height", "-of", "csv=s=x:p=0",
         str(uploaded[first["storage_key"]])],
        check=True, capture_output=True, text=True,
    )
    assert probe.stdout.strip() == "720x1280"
    assert not (Path("/tmp/yapspawn-media") / job_id).exists()
