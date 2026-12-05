"""Remote video acquisition adapter backed by yt-dlp.

The phone never downloads or processes source media. This module runs only in
the remote worker container and writes into its configured persistent volume.
"""
from __future__ import annotations

import asyncio
import json
import re
from pathlib import Path
from urllib.parse import urlparse


class AcquisitionError(RuntimeError):
    pass


class YtDlpAdapter:
    def __init__(self, output_dir: str | Path, executable: str = "yt-dlp", timeout: int = 1800):
        self.output_dir = Path(output_dir).resolve()
        self.executable = executable
        self.timeout = timeout

    @staticmethod
    def validate_url(url: str) -> str:
        parsed = urlparse(url)
        if parsed.scheme not in {"http", "https"} or not parsed.netloc:
            raise AcquisitionError("Source URL must be an absolute HTTP(S) URL")
        if parsed.username or parsed.password:
            raise AcquisitionError("Credentials embedded in source URLs are not accepted")
        host = (parsed.hostname or "").lower().rstrip(".")
        allowed = ("youtube.com", "youtu.be", "twitch.tv", "kick.com", "facebook.com", "fb.watch")
        if not any(host == domain or host.endswith("." + domain) for domain in allowed):
            raise AcquisitionError("Only YouTube, Twitch, Kick and Facebook video URLs are supported")
        return url

    async def _run(self, *args: str) -> str:
        try:
            process = await asyncio.create_subprocess_exec(
                self.executable, *args,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
            )
        except FileNotFoundError as exc:
            raise AcquisitionError("yt-dlp is not installed in the worker image") from exc
        try:
            stdout, stderr = await asyncio.wait_for(process.communicate(), timeout=self.timeout)
        except asyncio.TimeoutError:
            process.kill()
            await process.communicate()
            raise AcquisitionError("yt-dlp exceeded the configured acquisition timeout")
        if process.returncode:
            detail = stderr.decode("utf-8", "replace")[-1200:]
            raise AcquisitionError("yt-dlp failed: " + detail)
        return stdout.decode("utf-8", "replace")

    async def inspect(self, url: str) -> dict:
        url = self.validate_url(url)
        raw = await self._run("--no-warnings", "--skip-download", "--dump-single-json", url)
        try:
            data = json.loads(raw)
        except json.JSONDecodeError as exc:
            raise AcquisitionError("yt-dlp returned invalid metadata") from exc
        return {
            "id": str(data.get("id") or ""),
            "title": str(data.get("title") or "")[:500],
            "duration": data.get("duration"),
            "uploader": str(data.get("uploader") or "")[:250],
            "webpage_url": str(data.get("webpage_url") or url),
            "extractor": str(data.get("extractor_key") or data.get("extractor") or "")[:80],
        }

    async def download(self, url: str, job_id: str) -> dict:
        url = self.validate_url(url)
        if not re.fullmatch(r"[a-fA-F0-9-]{8,64}", job_id):
            raise AcquisitionError("Invalid job identifier for media path")
        self.output_dir.mkdir(parents=True, exist_ok=True)
        target = self.output_dir / job_id
        target.mkdir(parents=True, exist_ok=True)
        template = str(target / "source.%(ext)s")
        await self._run(
            "--no-warnings", "--no-playlist", "--restrict-filenames",
            "-f", "bv*+ba/b", "--merge-output-format", "mp4",
            "-o", template, url,
        )
        files = [p for p in target.iterdir() if p.is_file() and p.name.startswith("source.")]
        if not files:
            raise AcquisitionError("yt-dlp completed without producing a source file")
        source = max(files, key=lambda p: p.stat().st_size)
        if source.stat().st_size <= 0:
            raise AcquisitionError("Downloaded source file is empty")
        return {"path": str(source), "bytes": source.stat().st_size, "directory": str(target)}
