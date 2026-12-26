"""AI FinOps & Execution Ledger service layer (Locomo Agent OS v12.5.0 / AD-018).

Tracks token consumption, latency, and estimated USD cost across local models,
cloud LLM providers, and federated MCP services using `os_finops_ledger`.
"""

from __future__ import annotations

import logging
import os
import uuid
from typing import Any, Optional

from core.database import get_db_connection

logger = logging.getLogger(__name__)

# Conservative reference pricing (USD per 1M tokens) — local/federated default to $0.
_RATE_PER_1M: dict[str, tuple[float, float]] = {
    "ollama": (0.0, 0.0),
    "federated_service": (0.0, 0.0),
    "gemini": (0.15, 0.60),
    "openrouter": (0.30, 1.20),
    "opencode": (0.30, 1.20),
    "nvidia": (0.20, 0.80),
}


def estimate_cost_usd(provider: str, tokens_in: int, tokens_out: int) -> float:
    p = (provider or "").strip().lower()
    in_rate, out_rate = _RATE_PER_1M.get(p, (0.0, 0.0))
    return round((max(0, tokens_in) * in_rate + max(0, tokens_out) * out_rate) / 1_000_000.0, 6)


def estimate_tokens_from_text(text: str) -> int:
    """Rough heuristic (~4 chars/token) used only when provider omits exact usage metadata."""
    if not text:
        return 0
    return max(1, len(text) // 4)


def record_finops_usage(
    project_code: str,
    provider: str,
    model_or_service: str,
    tokens_in: int = 0,
    tokens_out: int = 0,
    estimated_cost_usd: Optional[float] = None,
    latency_ms: int = 0,
    outcome_status: str = "ok",
    agent_harness: Optional[str] = None,
    task_id: Optional[str] = None,
    trace_id: Optional[str] = None,
) -> Optional[dict[str, Any]]:
    tid = trace_id or uuid.uuid4().hex
    cost = estimated_cost_usd if estimated_cost_usd is not None else estimate_cost_usd(provider, tokens_in, tokens_out)
    conn = None
    try:
        conn = get_db_connection(register=False)
        with conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO os_finops_ledger (
                    trace_id, project_code, task_id, agent_harness, provider,
                    model_or_service, tokens_in, tokens_out, estimated_cost_usd,
                    latency_ms, outcome_status
                )
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                RETURNING id;
                """,
                (
                    tid,
                    project_code or "_global",
                    task_id,
                    agent_harness or "system",
                    provider.lower(),
                    model_or_service,
                    max(0, int(tokens_in)),
                    max(0, int(tokens_out)),
                    float(cost),
                    max(0, int(latency_ms)),
                    outcome_status,
                ),
            )
            row_id = cur.fetchone()[0]
        conn.commit()
        return {"id": row_id, "trace_id": tid, "estimated_cost_usd": float(cost)}
    except Exception as exc:
        if conn is not None:
            try:
                conn.rollback()
            except Exception as rb_exc:
                logger.debug("finops rollback ignored: %s", rb_exc)
        logger.debug("record_finops_usage skipped: %s", exc)
        return None
    finally:
        if conn is not None:
            try:
                conn.close()
            except Exception as cl_exc:
                logger.debug("finops close ignored: %s", cl_exc)


def list_finops_ledger(
    project_code: Optional[str] = None,
    provider: Optional[str] = None,
    limit: int = 50,
) -> list[dict[str, Any]]:
    clauses: list[str] = []
    params: list[Any] = []
    if project_code:
        clauses.append("project_code = %s")
        params.append(project_code)
    if provider:
        clauses.append("provider = %s")
        params.append(provider.lower())
    where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    params.append(max(1, min(limit, 500)))

    conn = get_db_connection(register=False)
    try:
        with conn.cursor() as cur:
            cur.execute(
                f"""
                SELECT id, trace_id, project_code, task_id, agent_harness, provider,
                       model_or_service, tokens_in, tokens_out, estimated_cost_usd,
                       latency_ms, outcome_status, created_at
                FROM os_finops_ledger
                {where}
                ORDER BY id DESC
                LIMIT %s;
                """,
                tuple(params),
            )
            rows = cur.fetchall()
        return [
            {
                "id": r[0],
                "trace_id": r[1],
                "project_code": r[2],
                "task_id": str(r[3]) if r[3] else None,
                "agent_harness": r[4],
                "provider": r[5],
                "model_or_service": r[6],
                "tokens_in": r[7],
                "tokens_out": r[8],
                "estimated_cost_usd": float(r[9]),
                "latency_ms": r[10],
                "outcome_status": r[11],
                "created_at": r[12].isoformat() if r[12] else None,
            }
            for r in rows
        ]
    finally:
        conn.close()


def _parse_daily_budget_usd() -> Optional[float]:
    raw = os.getenv("LOCOMO_DAILY_BUDGET_USD", "").strip()
    if not raw:
        return None
    try:
        val = float(raw)
        return val if val >= 0 else None
    except ValueError:
        logger.warning("Invalid LOCOMO_DAILY_BUDGET_USD='%s'; ignoring cap.", raw)
        return None


def is_daily_budget_exceeded(project_code: Optional[str] = None) -> tuple[bool, Optional[float], float]:
    cap = _parse_daily_budget_usd()
    if cap is None:
        return False, None, 0.0
    summary = get_finops_summary(project_code=project_code, days=1)
    spent = float(summary["totals"]["estimated_cost_usd"])
    return spent >= cap, cap, spent


def get_finops_summary(project_code: Optional[str] = None, days: int = 1) -> dict[str, Any]:
    safe_days = max(1, min(days, 365))
    clauses = ["created_at >= NOW() - make_interval(days => %s)"]
    params: list[Any] = [safe_days]
    if project_code:
        clauses.append("project_code = %s")
        params.append(project_code)
    where = f"WHERE {' AND '.join(clauses)}"

    conn = get_db_connection(register=False)
    try:
        with conn.cursor() as cur:
            cur.execute(
                f"""
                SELECT COUNT(*),
                       COALESCE(SUM(tokens_in), 0),
                       COALESCE(SUM(tokens_out), 0),
                       COALESCE(SUM(estimated_cost_usd), 0),
                       COALESCE(AVG(latency_ms), 0)
                FROM os_finops_ledger
                {where};
                """,
                tuple(params),
            )
            totals = cur.fetchone()

            cur.execute(
                f"""
                SELECT provider, COUNT(*), COALESCE(SUM(tokens_in), 0),
                       COALESCE(SUM(tokens_out), 0), COALESCE(SUM(estimated_cost_usd), 0)
                FROM os_finops_ledger
                {where}
                GROUP BY provider
                ORDER BY SUM(estimated_cost_usd) DESC, COUNT(*) DESC;
                """,
                tuple(params),
            )
            by_provider = [
                {
                    "provider": r[0],
                    "calls": r[1],
                    "tokens_in": int(r[2]),
                    "tokens_out": int(r[3]),
                    "estimated_cost_usd": float(r[4]),
                }
                for r in cur.fetchall()
            ]
    finally:
        conn.close()

    daily_cap = _parse_daily_budget_usd()
    total_cost = float(totals[3])
    return {
        "status": "success",
        "window_days": safe_days,
        "project_code": project_code,
        "totals": {
            "calls": int(totals[0]),
            "tokens_in": int(totals[1]),
            "tokens_out": int(totals[2]),
            "estimated_cost_usd": round(total_cost, 6),
            "avg_latency_ms": round(float(totals[4]), 1),
        },
        "budget": {
            "daily_cap_usd": daily_cap,
            "exceeded": bool(daily_cap is not None and safe_days == 1 and total_cost >= daily_cap),
        },
        "by_provider": by_provider,
    }
