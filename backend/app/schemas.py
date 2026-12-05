import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict, HttpUrl

from app.models import JobStatus


class CreatorCreate(BaseModel):
    platform: str
    platform_creator_id: str
    display_name: str
    profile_url: HttpUrl


class CreatorRead(BaseModel):
    id: uuid.UUID
    platform: str
    platform_creator_id: str
    display_name: str
    profile_url: str
    status: str
    created_at: datetime
    model_config = ConfigDict(from_attributes=True)


class JobCreate(BaseModel):
    creator_id: uuid.UUID | None = None
    source_platform: str
    source_url: HttpUrl
    source_video_id: str | None = None


class JobRead(BaseModel):
    id: uuid.UUID
    creator_id: uuid.UUID | None
    source_platform: str
    source_url: str
    source_video_id: str | None
    status: JobStatus
    attempts: int
    failure_reason: str | None
    output_url: str | None
    created_at: datetime
    model_config = ConfigDict(from_attributes=True)


class WorkerClaim(BaseModel):
    worker_id: str


class WorkerJob(BaseModel):
    id: uuid.UUID
    source_platform: str
    source_url: str
    source_video_id: str | None
    attempts: int


class WorkerComplete(BaseModel):
    output_url: HttpUrl


class WorkerFail(BaseModel):
    reason: str
