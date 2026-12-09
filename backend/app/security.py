import hashlib
import secrets
from datetime import datetime, timezone
from fastapi import Depends, Header, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession
from app.config import settings
from app.db import get_session
from app.models import OwnerSession


async def require_app_token(
    x_app_token: str | None = Header(default=None),
    authorization: str | None = Header(default=None),
    session: AsyncSession = Depends(get_session),
):
    # Mobile clients use opaque, server-revocable owner sessions. Only the
    # SHA-256 digest is stored; the bearer secret is returned once at exchange.
    if authorization and authorization.lower().startswith("bearer "):
        token = authorization[7:].strip()
        if not token:
            raise HTTPException(401, "Your session is invalid. Sign in again.")
        token_hash = hashlib.sha256(token.encode()).hexdigest()
        owner_session = await session.get(OwnerSession, token_hash)
        now = datetime.now(timezone.utc)
        if (
            owner_session is None
            or owner_session.revoked_at is not None
            or owner_session.expires_at <= now
            or owner_session.owner_email.lower() != settings.syncral_owner_email.lower()
        ):
            raise HTTPException(401, "Your session has expired. Sign in again.")
        return
    # Retain legacy token support during migration; new APKs never use it.
    if not settings.app_token:
        raise HTTPException(503, "Google sign-in is not configured")
    if not x_app_token or not secrets.compare_digest(x_app_token, settings.app_token):
        raise HTTPException(401, "Invalid app token")


async def require_worker_token(x_worker_token: str | None = Header(default=None)):
    if not settings.worker_token:
        raise HTTPException(503, "WORKER_TOKEN is not configured")
    if not x_worker_token or not secrets.compare_digest(x_worker_token, settings.worker_token):
        raise HTTPException(401, "Invalid worker token")
