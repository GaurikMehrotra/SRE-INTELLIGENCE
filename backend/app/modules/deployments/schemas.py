from __future__ import annotations

import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from app.modules.services.schemas import NAME_PATTERN


class DeploymentIn(BaseModel):
    service: str = Field(pattern=NAME_PATTERN)
    version: str = Field(min_length=1, max_length=64)
    previous_version: str | None = Field(default=None, max_length=64)
    environment: str = Field("production", max_length=64)
    status: Literal["started", "succeeded", "failed", "rolled_back"] = "succeeded"
    deployed_by: str = Field("", max_length=200)
    commit_sha: str | None = Field(default=None, max_length=64, pattern=r"^[0-9a-fA-F]{4,64}$")
    change_summary: str = Field("", max_length=4000)
    started_at: datetime | None = None
    finished_at: datetime | None = None
    external_id: str | None = Field(default=None, max_length=200)


class DeploymentOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    service_id: uuid.UUID
    service_name: str = ""
    version: str
    previous_version: str | None
    environment: str
    status: str
    deployed_by: str
    commit_sha: str | None
    change_summary: str
    source: str
    external_id: str | None
    started_at: datetime
    finished_at: datetime | None
    created_at: datetime
