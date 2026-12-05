import secrets
from fastapi import Header, HTTPException
from app.config import settings
async def require_app_token(x_app_token: str | None = Header(default=None)):
    if not settings.app_token:
        raise HTTPException(503, "APP_TOKEN is not configured")
    if not x_app_token or not secrets.compare_digest(x_app_token, settings.app_token):
        raise HTTPException(401, "Invalid app token")
async def require_worker_token(x_worker_token: str | None = Header(default=None)):
    if not settings.worker_token:
        raise HTTPException(503, "WORKER_TOKEN is not configured")
    if not x_worker_token or not secrets.compare_digest(x_worker_token, settings.worker_token):
        raise HTTPException(401, "Invalid worker token")
