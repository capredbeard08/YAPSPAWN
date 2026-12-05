import asyncio

import pytest

from app.adapters.acquisition import AcquisitionError, YtDlpAdapter


def test_ytdlp_rejects_non_http_urls(tmp_path):
    adapter = YtDlpAdapter(tmp_path)
    with pytest.raises(AcquisitionError, match="HTTP"):
        adapter.validate_url("file:///etc/passwd")


def test_ytdlp_rejects_embedded_credentials(tmp_path):
    adapter = YtDlpAdapter(tmp_path)
    with pytest.raises(AcquisitionError, match="Credentials"):
        adapter.validate_url("https://user:pass@example.com/video")


def test_ytdlp_download_uses_safe_job_directory(tmp_path):
    adapter = YtDlpAdapter(tmp_path)
    with pytest.raises(AcquisitionError, match="identifier"):
        asyncio.run(adapter.download("https://example.com/video", "../../escape"))
