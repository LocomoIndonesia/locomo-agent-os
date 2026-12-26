from __future__ import annotations

from typing import Optional
from pydantic import BaseModel, Field


class FinOpsRecordPayload(BaseModel):
    project_code: str = Field(..., min_length=1, max_length=64, pattern=r"^[A-Za-z0-9_][A-Za-z0-9_. -]{0,63}$")
    provider: str = Field(..., min_length=1, max_length=40)
    model_or_service: str = Field(..., min_length=1, max_length=120)
    tokens_in: int = Field(default=0, ge=0)
    tokens_out: int = Field(default=0, ge=0)
    estimated_cost_usd: Optional[float] = Field(default=None, ge=0.0)
    latency_ms: int = Field(default=0, ge=0)
    outcome_status: str = Field(default="ok", max_length=24)
    agent_harness: Optional[str] = Field(default=None, max_length=64)
    task_id: Optional[str] = None
    trace_id: Optional[str] = None
