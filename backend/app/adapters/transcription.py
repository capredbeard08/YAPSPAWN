"""Optional OpenAI-compatible speech transcription for short clip candidates."""
from __future__ import annotations

import asyncio
import tempfile
from pathlib import Path

import httpx
from app.config import settings


async def transcribe_candidate(source: Path, start: float, duration: float) -> str:
    if not settings.transcription_base_url or not settings.transcription_model:
        return ""
    with tempfile.TemporaryDirectory(prefix="yapspawn-transcript-") as tmp:
        audio_path = Path(tmp) / "candidate.mp3"
        proc = await asyncio.create_subprocess_exec(
            "ffmpeg", "-v", "error", "-y", "-ss", str(max(0.0, start)),
            "-i", str(source), "-t", str(max(1.0, duration)),
            "-vn", "-ac", "1", "-ar", "16000", "-b:a", "48k", str(audio_path),
            stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.PIPE,
        )
        _, error = await asyncio.wait_for(proc.communicate(), timeout=180)
        if proc.returncode:
            raise RuntimeError("Could not extract candidate audio: " + error.decode("utf-8", "replace")[-300:])
        headers = {"Authorization": "Bearer " + settings.transcription_api_key} if settings.transcription_api_key else {}
        data = {"model": settings.transcription_model, "response_format": "json"}
        async with httpx.AsyncClient(timeout=180) as client:
            with audio_path.open("rb") as audio_file:
                response = await client.post(
                    settings.transcription_base_url.rstrip("/") + "/audio/transcriptions",
                    headers=headers,
                    data=data,
                    files={"file": ("candidate.mp3", audio_file, "audio/mpeg")},
                )
            response.raise_for_status()
            payload = response.json()
            return str(payload.get("text") or "").strip()[:6000]
