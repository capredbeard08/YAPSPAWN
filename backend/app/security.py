import secrets
from datetime import timedelta
from fastapi import Header, HTTPException
from itsdangerous import BadSignature, SignatureExpired, URLSafeTimedSerializer
from app.config import settings


def _session_serializer():
    secret = settings.youtube_oauth_state_secret
    if not secret:
        raise HTTPException(503, "Google sign-in is not configured")
    return URLSafeTimedSerializer(secret, salt="syncral-owner-session")


async def require_app_token(
    x_app_token: str | None = Header(default=None),
    authorization: str | None = Header(default=None),
):
    # New mobile clients use short-lived, signed owner sessions. The legacy
    # X-App-Token remains supported for existing trusted clients during migration.
    if authorization and authorization.lower().startswith("bearer "):
        token = authorization[7:].strip()
        try:
            claims = _session_serializer().loads(token, max_age=int(timedelta(days=30).total_seconds()))
            if claims.get("sub") != settings.syncral_owner_email.lower():
                raise BadSignature("wrong owner")
            return
        except (BadSignature, SignatureExpired, AttributeError, TypeError):
            raise HTTPException(401, "Your session has expired. Sign in again.")
    if not settings.app_token:
        raise HTTPException(503, "APP_TOKEN is not configured")
    if not x_app_token or not secrets.compare_digest(x_app_token, settings.app_token):
        raise HTTPException(401, "Invalid app token")


async def require_worker_token(x_worker_token: str | None = Header(default=None)):
    if not settings.worker_token:
        raise HTTPException(503, "WORKER_TOKEN is not configured")
    if not x_worker_token or not secrets.compare_digest(x_worker_token, settings.worker_token):
        raise HTTPException(401, "Invalid worker token")
