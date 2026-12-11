"""First-party YouTube OAuth and upload adapter.

Tokens are encrypted before persistence. Never log OAuth codes, access tokens,
refresh tokens, resumable session URLs, or signed media URLs.
"""
from __future__ import annotations

import json
from cryptography.fernet import Fernet, InvalidToken
from google_auth_oauthlib.flow import Flow
from googleapiclient.discovery import build
from googleapiclient.http import MediaFileUpload

from app.config import settings

YOUTUBE_SCOPES = [
    "https://www.googleapis.com/auth/youtube.upload",
    "https://www.googleapis.com/auth/youtube.readonly",
    "openid",
    "https://www.googleapis.com/auth/userinfo.email",
    "https://www.googleapis.com/auth/userinfo.profile",
]


class YouTubeConfigurationError(RuntimeError):
    pass


def _fernet() -> Fernet:
    key = settings.youtube_token_encryption_key
    if not key:
        raise YouTubeConfigurationError("YOUTUBE_TOKEN_ENCRYPTION_KEY is not configured")
    try:
        return Fernet(key.encode())
    except Exception as exc:
        raise YouTubeConfigurationError("YOUTUBE_TOKEN_ENCRYPTION_KEY must be a valid Fernet key") from exc


def encrypt_credentials(credentials) -> str:
    return _fernet().encrypt(credentials.to_json().encode()).decode()


def decrypt_credentials(ciphertext: str):
    from google.oauth2.credentials import Credentials
    try:
        raw = _fernet().decrypt(ciphertext.encode()).decode()
    except (InvalidToken, ValueError) as exc:
        raise YouTubeConfigurationError("Stored YouTube credentials could not be decrypted") from exc
    return Credentials.from_authorized_user_info(json.loads(raw), YOUTUBE_SCOPES)


def oauth_flow(state: str | None = None) -> Flow:
    required = (settings.youtube_oauth_client_id, settings.youtube_oauth_client_secret, settings.youtube_oauth_redirect_uri)
    if not all(required):
        raise YouTubeConfigurationError("YouTube OAuth client ID, secret and redirect URI must be configured")
    config = {
        "web": {
            "client_id": settings.youtube_oauth_client_id,
            "client_secret": settings.youtube_oauth_client_secret,
            "auth_uri": "https://accounts.google.com/o/oauth2/auth",
            "token_uri": "https://oauth2.googleapis.com/token",
            "redirect_uris": [settings.youtube_oauth_redirect_uri],
        }
    }
    flow = Flow.from_client_config(config, scopes=YOUTUBE_SCOPES, state=state)
    flow.redirect_uri = settings.youtube_oauth_redirect_uri
    return flow


def channel_identity(credentials) -> dict:
    service = build("youtube", "v3", credentials=credentials, cache_discovery=False)
    response = service.channels().list(part="snippet", mine=True).execute()
    items = response.get("items") or []
    if not items:
        raise YouTubeConfigurationError("The authorised Google account has no accessible YouTube channel")
    channel = items[0]
    return {
        "channel_id": channel["id"],
        "channel_title": (channel.get("snippet") or {}).get("title") or "YouTube channel",
    }


def upload_video(credentials, file_path: str, metadata: dict) -> dict:
    """Upload a local MP4 using Google's resumable media upload protocol."""
    service = build("youtube", "v3", credentials=credentials, cache_discovery=False)
    snippet = {
        "title": str(metadata.get("title") or "Syncral entertainment highlight")[:100],
        "description": str(metadata.get("description") or "")[:5000],
        "tags": [str(tag)[:30] for tag in (metadata.get("tags") or [])[:500]],
        "categoryId": str(metadata.get("category_id") or "20"),
    }
    status = {"privacyStatus": str(metadata.get("privacy_status") or "private")}
    publish_at = metadata.get("publish_at")
    if publish_at:
        status["privacyStatus"] = "private"
        status["publishAt"] = str(publish_at)
    request = service.videos().insert(
        part="snippet,status",
        body={"snippet": snippet, "status": status},
        media_body=MediaFileUpload(file_path, mimetype="video/mp4", chunksize=1024 * 1024, resumable=True),
        notifySubscribers=bool(metadata.get("notify_subscribers", False)),
    )
    response = None
    while response is None:
        _, response = request.next_chunk(num_retries=5)
    return {
        "video_id": response["id"],
        "url": f"https://www.youtube.com/watch?v={response['id']}",
        "privacy_status": (response.get("status") or {}).get("privacyStatus"),
    }


def video_status(credentials, video_id: str) -> dict:
    service = build("youtube", "v3", credentials=credentials, cache_discovery=False)
    response = service.videos().list(part="status,processingDetails", id=video_id).execute()
    items = response.get("items") or []
    if not items:
        return {"found": False, "video_id": video_id}
    video = items[0]
    return {
        "found": True,
        "video_id": video_id,
        "upload_status": (video.get("status") or {}).get("uploadStatus"),
        "privacy_status": (video.get("status") or {}).get("privacyStatus"),
        "processing_status": (video.get("processingDetails") or {}).get("processingStatus"),
    }
