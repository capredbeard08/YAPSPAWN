import uuid
from datetime import datetime
from typing import Any
from pydantic import BaseModel, ConfigDict, HttpUrl

class CreatorCreate(BaseModel):
    platform: str
    platform_creator_id: str
    display_name: str
    profile_url: HttpUrl
    channels: dict[str, str] = {}
    metadata_json: dict[str, Any] = {}
    monitor_enabled: bool = True

class CreatorRead(BaseModel):
    id: uuid.UUID
    platform: str
    platform_creator_id: str
    display_name: str
    profile_url: str
    channels: dict
    metadata_json: dict
    status: str
    monitor_enabled: bool
    created_at: datetime
    model_config = ConfigDict(from_attributes=True)

class DiscoveryCandidate(BaseModel):
    platform: str
    platform_creator_id: str
    display_name: str
    profile_url: HttpUrl
    channels: dict[str, str] = {}
    metadata_json: dict[str, Any] = {}

class JobCreate(BaseModel):
    creator_id: uuid.UUID | None = None
    source_platform: str
    source_url: HttpUrl
    source_video_id: str | None = None
    options: dict[str, Any] = {}

class WorkerClaim(BaseModel):
    worker_id: str
class WorkerHeartbeat(BaseModel):
    worker_id: str
class WorkerComplete(BaseModel):
    worker_id: str
    result: dict[str, Any] = {}
    output_url: HttpUrl | None = None
class WorkerFail(BaseModel):
    worker_id: str
    reason: str
