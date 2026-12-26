from __future__ import annotations

from typing import Any, Literal, Optional
from pydantic import BaseModel, Field

TriggerType = Literal["cron", "interval", "event_rule", "once"]
TargetType = Literal["internal_handler", "service_tool", "agent_task", "webhook_notify"]


class ScheduledJobCreatePayload(BaseModel):
    job_key: str = Field(..., min_length=3, max_length=120, pattern=r"^[a-z0-9][a-z0-9._\-:]{2,119}$")
    project_code: Optional[str] = Field(default=None, max_length=64)
    trigger_type: TriggerType
    cron_expr: Optional[str] = Field(default=None, max_length=64)
    interval_seconds: Optional[int] = Field(default=None, ge=5, le=86400 * 30)
    event_match_rule: Optional[dict[str, Any]] = None
    target_type: TargetType
    target_ref: str = Field(..., min_length=2, max_length=200)
    payload_json: dict[str, Any] = Field(default_factory=dict)
    max_retries: int = Field(default=3, ge=0, le=10)
    timeout_seconds: int = Field(default=120, ge=5, le=1800)
    jitter_seconds: int = Field(default=0, ge=0, le=300)
    is_enabled: bool = True


class ScheduledJobUpdatePayload(BaseModel):
    cron_expr: Optional[str] = Field(default=None, max_length=64)
    interval_seconds: Optional[int] = Field(default=None, ge=5, le=86400 * 30)
    event_match_rule: Optional[dict[str, Any]] = None
    payload_json: Optional[dict[str, Any]] = None
    max_retries: Optional[int] = Field(default=None, ge=0, le=10)
    timeout_seconds: Optional[int] = Field(default=None, ge=5, le=1800)
    jitter_seconds: Optional[int] = Field(default=None, ge=0, le=300)
    is_enabled: Optional[bool] = None


class TriggerEventMatchPayload(BaseModel):
    event_type: str = Field(..., min_length=1, max_length=64)
    action: str = Field(..., min_length=1, max_length=120)
    project_code: Optional[str] = Field(default=None, max_length=64)
    payload: dict[str, Any] = Field(default_factory=dict)
