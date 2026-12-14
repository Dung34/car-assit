"""Một lần xử lý phiên bản tài liệu và các bước của nó (DATA.md §5); flow trên UI đọc từ đây."""

from __future__ import annotations

import secrets
from datetime import UTC, datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

StepStatus = Literal["pending", "running", "succeeded", "failed", "skipped", "reused"]
RunStatus = Literal["queued", "running", "succeeded", "failed"]
Trigger = Literal["ui", "cli", "backfill"]


def new_run_id(now: datetime | None = None) -> str:
    return f"run-{(now or datetime.now(UTC)):%Y%m%d}-{secrets.token_hex(4)}"


class PipelineStep(BaseModel):
    model_config = ConfigDict(extra="forbid")

    stage: str
    status: StepStatus
    started_at: datetime | None = None
    finished_at: datetime | None = None
    stats: dict = Field(default_factory=dict)
    error: str | None = None


class PipelineRun(BaseModel):
    model_config = ConfigDict(extra="forbid")

    run_id: str = Field(default_factory=new_run_id, pattern=r"^run-\d{8}-[0-9a-f]{8}$")
    doc_id: str
    trigger: Trigger
    requested_by: str | None = None
    config: dict = Field(default_factory=dict)
    code_version: str | None = None
    status: RunStatus = "running"
    queued_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    started_at: datetime | None = None
    finished_at: datetime | None = None
    error: str | None = None
    steps: list[PipelineStep] = Field(default_factory=list)
