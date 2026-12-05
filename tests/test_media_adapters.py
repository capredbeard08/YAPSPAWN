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
        asyncio.run(adapter.download("https://www.youtube.com/watch?v=abc", "../../escape"))


def test_ytdlp_rejects_unlisted_domains(tmp_path):
    adapter = YtDlpAdapter(tmp_path)
    with pytest.raises(AcquisitionError, match="Only YouTube"):
        adapter.validate_url("https://attacker.example/video")


@pytest.mark.parametrize("url", [
    "https://www.youtube.com/watch?v=abc",
    "https://youtu.be/abc",
    "https://www.twitch.tv/videos/123",
    "https://kick.com/example",
    "https://www.facebook.com/share/r/19j9CpyN86/",
    "https://fb.watch/abc123/",
])
def test_ytdlp_accepts_supported_platforms(tmp_path, url):
    adapter = YtDlpAdapter(tmp_path)
    assert adapter.validate_url(url) == url


def test_youtube_cookie_file_is_loaded_only_for_youtube(tmp_path, monkeypatch):
    monkeypatch.setenv("YOUTUBE_COOKIES", "# Netscape HTTP Cookie File\\n.youtube.com\\tTRUE\\t/\\tTRUE\\t0\\tSID\\ttest-value\\n")
    adapter = YtDlpAdapter(tmp_path)
    try:
        args = adapter._cookie_args("https://www.youtube.com/watch?v=abc")
        assert args[0] == "--cookies"
        cookie_path = __import__("pathlib").Path(args[1])
        assert cookie_path.exists()
        assert cookie_path.stat().st_mode & 0o777 == 0o600
        assert adapter._cookie_args("https://www.twitch.tv/videos/123") == ()
    finally:
        adapter.close()


def test_invalid_youtube_cookie_format_is_rejected(tmp_path, monkeypatch):
    monkeypatch.setenv("YOUTUBE_COOKIES", "not a Netscape cookie file")
    with pytest.raises(AcquisitionError, match="Netscape"):
        YtDlpAdapter(tmp_path)
