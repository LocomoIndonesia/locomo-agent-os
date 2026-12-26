"""Unified OS System Overview endpoint (Contract Foundation for `locomo.vision` GUI — v12.5.0)."""

from __future__ import annotations

import logging
from typing import Any
from fastapi import APIRouter

from core.audit_chain import verify_audit_chain
from core.config import settings
from core.database import get_db_connection
from domains.scheduler.engine import get_scheduler_status

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/system", tags=["OS System Overview"])


def _safe_scalar(cur: Any, sql: str, default: Any = 0) -> Any:
    try:
        cur.execute(sql)
        row = cur.fetchone()
        return row[0] if row and row[0] is not None else default
    except Exception as exc:
        logger.debug("overview scalar query fallback (%s): %s", sql[:40], exc)
        return default


@router.get("/overview", summary="Unified OS Control Plane Snapshot (locomo.vision contract)")
def api_system_overview() -> dict[str, Any]:
    conn = get_db_connection(register=False)
    try:
        with conn.cursor() as cur:
            projects_count = _safe_scalar(cur, "SELECT COUNT(*) FROM os_projects;")
            active_tasks = _safe_scalar(cur, "SELECT COUNT(*) FROM task_registry WHERE status IN ('PENDING', 'IN_PROGRESS', 'STALE');")
            blocked_tasks = _safe_scalar(cur, "SELECT COUNT(*) FROM task_registry WHERE status = 'BLOCKED';")

            svc_total = _safe_scalar(cur, "SELECT COUNT(*) FROM os_service_registry;")
            svc_active = _safe_scalar(cur, "SELECT COUNT(*) FROM os_service_registry WHERE status = 'ACTIVE';")
            svc_quarantined = _safe_scalar(cur, "SELECT COUNT(*) FROM os_service_registry WHERE status = 'QUARANTINED';")
            svc_tools = _safe_scalar(cur, "SELECT COUNT(*) FROM os_service_tools_cache WHERE is_enabled = TRUE;")

            jobs_enabled = _safe_scalar(cur, "SELECT COUNT(*) FROM os_scheduled_jobs WHERE is_enabled = TRUE;")
            jobs_dlq = _safe_scalar(cur, "SELECT COUNT(*) FROM os_scheduled_jobs WHERE last_run_status = 'DEAD_LETTER';")
            runs_24h = _safe_scalar(cur, "SELECT COUNT(*) FROM os_job_runs WHERE started_at >= NOW() - INTERVAL '24 hours';")

            finops_cost_today = float(
                _safe_scalar(
                    cur,
                    "SELECT COALESCE(SUM(estimated_cost_usd), 0) FROM os_finops_ledger WHERE created_at >= CURRENT_DATE;",
                    0.0,
                )
            )
    finally:
        conn.close()

    audit_check = verify_audit_chain(limit=500)
    return {
        "status": "ok",
        "kernel": {
            "os_version": settings.OS_VERSION,
            "gateway_version": f"{settings.GATEWAY_VERSION}-dev" if settings.LOCOMO_ENV == "development" else settings.GATEWAY_VERSION,
            "env": settings.LOCOMO_ENV,
            "embedding_model": settings.EMBEDDING_MODEL,
            "embedding_dim": settings.EMBEDDING_DIM,
        },
        "projects": {"total": projects_count},
        "tasks": {"active": active_tasks, "blocked": blocked_tasks},
        "registry": {
            "services_total": svc_total,
            "services_active": svc_active,
            "services_quarantined": svc_quarantined,
            "federated_tools": svc_tools,
        },
        "scheduler": {
            "daemon": get_scheduler_status(),
            "jobs_enabled": jobs_enabled,
            "jobs_dead_letter": jobs_dlq,
            "runs_24h": runs_24h,
        },
        "finops": {"estimated_cost_today_usd": round(finops_cost_today, 6)},
        "audit": audit_check,
    }
