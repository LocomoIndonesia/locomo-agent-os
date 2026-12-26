"""FastAPI Router for AI FinOps & Execution Ledger (v12.5.0 / AD-018)."""

from __future__ import annotations

from typing import Optional
from fastapi import APIRouter, Query, Request

from domains.finops.models import FinOpsRecordPayload
from domains.finops.service import get_finops_summary, list_finops_ledger, record_finops_usage

router = APIRouter(prefix="/finops", tags=["OS AI FinOps & Budgets"])


@router.get("/summary")
def api_finops_summary(
    project_code: Optional[str] = Query(default=None, pattern=r"^[A-Za-z0-9_][A-Za-z0-9_. -]{0,63}$"),
    days: int = Query(default=1, ge=1, le=365),
):
    return get_finops_summary(project_code=project_code, days=days)


@router.get("/ledger")
def api_finops_ledger(
    project_code: Optional[str] = Query(default=None, pattern=r"^[A-Za-z0-9_][A-Za-z0-9_. -]{0,63}$"),
    provider: Optional[str] = Query(default=None, max_length=40),
    limit: int = Query(default=50, ge=1, le=500),
):
    items = list_finops_ledger(project_code=project_code, provider=provider, limit=limit)
    return {"status": "success", "count": len(items), "entries": items}


@router.post("/record")
def api_finops_record(data: FinOpsRecordPayload, request: Request):
    agent = data.agent_harness or request.headers.get("X-Agent-Name") or "api-client"
    rec = record_finops_usage(
        project_code=data.project_code,
        provider=data.provider,
        model_or_service=data.model_or_service,
        tokens_in=data.tokens_in,
        tokens_out=data.tokens_out,
        estimated_cost_usd=data.estimated_cost_usd,
        latency_ms=data.latency_ms,
        outcome_status=data.outcome_status,
        agent_harness=agent,
        task_id=data.task_id,
        trace_id=data.trace_id,
    )
    return {"status": "success" if rec else "error", "entry": rec}
