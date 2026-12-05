import json
from unittest.mock import Mock

import pytest
from google.oauth2.credentials import Credentials

from app.adapters import youtube_publish


def test_credentials_are_encrypted_and_round_trip(monkeypatch):
    from cryptography.fernet import Fernet
    key = Fernet.generate_key().decode()
    monkeypatch.setattr(youtube_publish.settings, "youtube_token_encryption_key", key)
    credentials = Credentials(
        token="access-token",
        refresh_token="refresh-token",
        token_uri="https://oauth2.googleapis.com/token",
        client_id="client-id",
        client_secret="client-secret",
        scopes=[youtube_publish.YOUTUBE_SCOPE],
    )

    encrypted = youtube_publish.encrypt_credentials(credentials)
    assert "refresh-token" not in encrypted
    restored = youtube_publish.decrypt_credentials(encrypted)
    assert restored.token == "access-token"
    assert restored.refresh_token == "refresh-token"
    assert restored.scopes == [youtube_publish.YOUTUBE_SCOPE]


def test_invalid_encryption_key_fails_closed(monkeypatch):
    monkeypatch.setattr(youtube_publish.settings, "youtube_token_encryption_key", "not-a-fernet-key")
    with pytest.raises(youtube_publish.YouTubeConfigurationError):
        youtube_publish.encrypt_credentials(Mock(to_json=Mock(return_value="{}")))


def test_oauth_flow_requires_all_google_configuration(monkeypatch):
    monkeypatch.setattr(youtube_publish.settings, "youtube_oauth_client_id", "")
    monkeypatch.setattr(youtube_publish.settings, "youtube_oauth_client_secret", "secret")
    monkeypatch.setattr(youtube_publish.settings, "youtube_oauth_redirect_uri", "https://example.com/callback")
    with pytest.raises(youtube_publish.YouTubeConfigurationError):
        youtube_publish.oauth_flow()


def test_upload_uses_resumable_youtube_insert(monkeypatch, tmp_path):
    request = Mock()
    request.next_chunk.side_effect = [(None, {"id": "yt-video-1", "status": {"privacyStatus": "private"}})]
    videos = Mock()
    videos.insert.return_value = request
    service = Mock()
    service.videos.return_value = videos
    monkeypatch.setattr(youtube_publish, "build", Mock(return_value=service))
    media_upload = Mock(return_value=object())
    monkeypatch.setattr(youtube_publish, "MediaFileUpload", media_upload)
    clip = tmp_path / "clip.mp4"
    clip.write_bytes(b"fake mp4")

    result = youtube_publish.upload_video(
        Mock(),
        str(clip),
        {
            "title": "Test clip",
            "description": "A test",
            "tags": ["gaming"],
            "privacy_status": "private",
            "publish_at": "2027-01-01T12:00:00Z",
        },
    )

    assert result["video_id"] == "yt-video-1"
    assert result["url"] == "https://www.youtube.com/watch?v=yt-video-1"
    kwargs = videos.insert.call_args.kwargs
    assert kwargs["part"] == "snippet,status"
    assert kwargs["body"]["status"]["privacyStatus"] == "private"
    assert kwargs["body"]["status"]["publishAt"] == "2027-01-01T12:00:00Z"
    assert kwargs["media_body"] is not None
    assert media_upload.call_args.kwargs["resumable"] is True
    request.next_chunk.assert_called_once_with(num_retries=5)
