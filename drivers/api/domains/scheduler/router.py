"""FastAPI Router for Unified Persistent Job Scheduler (v12.5.0 / AD-018)."""

from __future__ import annotations

from typing import Optional
from fastapi import APIRouter, HTTPException, Query, Request

from domains.scheduler.engine import (
    INTERNAL_HANDLERS,
    create_job,
    delete_job,
    dispatch_event_rules,
    execute_job_now,
    get_job_by_key,
    get_scheduler_status,
    list_job_runs,
    list_jobs,
    toggle_job,
)
from domains.scheduler.models import ScheduledJobCreatePayload, TriggerEventMatchPayload
from kernel.policy import PolicyRequest, evaluate_pre_execution

router = APIRouter(prefix="/scheduler", tags=["OS Job Scheduler"])


def _actor(request: Request) -> str:
    return request.headers.get("X-Agent-Name") or "api-client"


def _policy_check(request: Optional[Request], operation: str, capability: str, project_code: Optional[str]):
    principal = getattr(getattr(request, "state", None), "principal", None)
    return evaluate_pre_execution(
        PolicyRequest(
            operation=operation,
            capability=capability,
            project_code=project_code,
            principal=principal,
            actor_attribution=_actor(request) if request is not None else "api-client",
        )
    )


@router.get("/status")
def api_scheduler_status():
    return {
        "status": "success",
        "daemon": get_scheduler_status(),
        "internal_handlers": sorted(INTERNAL_HANDLERS.keys()),
    }


@router.get("/jobs")
def api_list_jobs(
    project_code: Optional[str] = Query(default=None),
    enabled_only: bool = Query(default=False),
):
    items = list_jobs(project_code=project_code, enabled_only=enabled_only)
    return {"status": "success", "count": len(items), "jobs": items}


@router.post("/jobs")
def api_create_job(data: ScheduledJobCreatePayload, request: Request):
    _policy_check(request, "scheduler.create", "scheduler.manage", data.project_code)
    try:
        job = create_job(data.model_dump(), actor=_actor(request))
        return {"status": "success", "job": job}
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        if "unique" in str(exc).lower():
            raise HTTPException(status_code=409, detail="job_key sudah terdaftar.") from exc
        raise HTTPException(status_code=500, detail=f"Gagal membuat job: {type(exc).__name__}") from exc


@router.get("/jobs/{job_key}")
def api_get_job(job_key: str):
    job = get_job_by_key(job_key)
    if not job:
        raise HTTPException(status_code=404, detail="Job tidak ditemukan.")
    return {"status": "success", "job": job, "recent_runs": list_job_runs(job_key=job_key, limit=10)}


@router.post("/jobs/{job_key}/run")
def api_run_job_now(job_key: str, request: Request):
    existing = get_job_by_key(job_key)
    if not existing:
        raise HTTPException(status_code=404, detail=f"Job '{job_key}' tidak ditemukan.")
    _policy_check(request, "scheduler.run", "scheduler.manage", existing.get("project_code"))
    try:
        return execute_job_now(job_key, actor=_actor(request))
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.post("/jobs/{job_key}/toggle")
def api_toggle_job(job_key: str, request: Request):
    existing = get_job_by_key(job_key)
    if not existing:
        raise HTTPException(status_code=404, detail="Job tidak ditemukan.")
    _policy_check(request, "scheduler.toggle", "scheduler.manage", existing.get("project_code"))
    job = toggle_job(job_key, actor=_actor(request))
    if not job:
        raise HTTPException(status_code=404, detail="Job tidak ditemukan.")
    return {"status": "success", "job": job}


@router.delete("/jobs/{job_key}")
def api_delete_job(job_key: str, request: Request):
    existing = get_job_by_key(job_key)
    if not existing:
        raise HTTPException(status_code=404, detail="Job tidak ditemukan.")
    _policy_check(request, "scheduler.delete", "scheduler.manage", existing.get("project_code"))
    if not delete_job(job_key, actor=_actor(request)):
        raise HTTPException(status_code=404, detail="Job tidak ditemukan.")
    return {"status": "success", "deleted": job_key}


@router.get("/runs")
def api_list_runs(job_key: Optional[str] = None, limit: int = Query(default=50, ge=1, le=200)):
    items = list_job_runs(job_key=job_key, limit=limit)
    return {"status": "success", "count": len(items), "runs": items}


@router.post("/trigger-event")
def api_trigger_event_rules(data: TriggerEventMatchPayload):
    results = dispatch_event_rules(
        event_type=data.event_type,
        action=data.action,
        project_code=data.project_code,
        payload=data.payload,
    )
    return {"status": "success", "triggered_count": len(results), "results": results}
