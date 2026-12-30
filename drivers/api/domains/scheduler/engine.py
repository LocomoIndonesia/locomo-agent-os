"""Unified Persistent Job Scheduler Engine (PostgreSQL 15 SKIP LOCKED) — v12.5.0 / AD-018.

Supports:
  - trigger_type: `cron` (5-field std), `interval` (seconds), `event_rule`, `once`
  - target_type:  `internal_handler`, `service_tool`, `agent_task`, `webhook_notify`
  - Reliability:  `idempotency_key`, `FOR UPDATE SKIP LOCKED`, retries + exponential backoff,
                  `DEAD_LETTER` escalation to `os_audit_chain` & Event Bus, configurable jitter.
"""

from __future__ import annotations

import asyncio
import concurrent.futures
import json
import logging
import random
import time
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any, Callable, Optional

from core.audit_chain import record_audit_event
from core.database import get_db_connection
from core.dlp import scrub_dlp_text

logger = logging.getLogger(__name__)


# ── Lightweight Zero-Dependency 5-Field Cron Next-Run Calculator ──────────────

def _parse_cron_field(expr: str, min_val: int, max_val: int, is_dow: bool = False) -> set[int]:
    vals: set[int] = set()
    for part in expr.split(","):
        part = part.strip()
        if not part:
            continue
        if part == "*":
            vals.update(range(min_val, max_val + 1))
        elif part.startswith("*/"):
            step = int(part[2:])
            if step <= 0:
                raise ValueError(f"Invalid cron step: {part}")
            vals.update(range(min_val, max_val + 1, step))
        elif "-" in part:
            step_i = 1
            range_part = part
            if "/" in part:
                range_part, step_s = part.split("/", 1)
                step_i = int(step_s)
                if step_i <= 0:
                    raise ValueError(f"Invalid cron step: {part}")
            start_s, end_s = range_part.split("-", 1)
            start_i, end_i = int(start_s), int(end_s)
            upper = max_val + (1 if is_dow else 0)
            for v in range(max(min_val, start_i), min(upper, end_i) + 1, step_i):
                vals.add(0 if (is_dow and v == 7) else v)
        else:
            v = int(part)
            if is_dow and v == 7:
                v = 0
            if min_val <= v <= max_val:
                vals.add(v)
    if not vals:
        raise ValueError(f"Cron field produced empty set: {expr}")
    return vals


def compute_next_cron_run(cron_expr: str, after: Optional[datetime] = None) -> datetime:
    """Compute next UTC run timestamp matching a standard 5-field Vixie cron expression."""
    parts = cron_expr.strip().split()
    if len(parts) != 5:
        raise ValueError("cron_expr wajib 5 field: 'min hour dom month dow' (mis. '*/5 * * * *').")
    minutes = _parse_cron_field(parts[0], 0, 59)
    hours = _parse_cron_field(parts[1], 0, 23)
    doms = _parse_cron_field(parts[2], 1, 31)
    months = _parse_cron_field(parts[3], 1, 12)
    dows = _parse_cron_field(parts[4], 0, 6, is_dow=True)  # 0 or 7 = Sun

    dom_restricted = parts[2].strip() != "*"
    dow_restricted = parts[4].strip() != "*"

    base = (after or datetime.now(timezone.utc)).astimezone(timezone.utc).replace(second=0, microsecond=0)
    candidate = base + timedelta(minutes=1)
    # Bounded scan up to 366 days ahead
    for _ in range(366 * 24 * 60):
        cron_dow = (candidate.weekday() + 1) % 7  # Python Mon=0..Sun=6 -> Cron Sun=0..Sat=6
        dom_match = candidate.day in doms
        dow_match = cron_dow in dows
        # Standard Vixie cron rule: OR when both DOM and DOW are restricted; AND otherwise.
        day_ok = (dom_match or dow_match) if (dom_restricted and dow_restricted) else (dom_match and dow_match)
        if candidate.month in months and day_ok and candidate.hour in hours and candidate.minute in minutes:
            return candidate
        candidate += timedelta(minutes=1)
    raise ValueError(f"Could not compute next run for cron_expr '{cron_expr}'.")


def compute_next_run_at(
    trigger_type: str,
    cron_expr: Optional[str] = None,
    interval_seconds: Optional[int] = None,
    jitter_seconds: int = 0,
    now: Optional[datetime] = None,
) -> Optional[datetime]:
    ref = now or datetime.now(timezone.utc)
    jitter = random.randint(0, max(0, jitter_seconds)) if jitter_seconds > 0 else 0
    if trigger_type == "interval":
        if not interval_seconds or interval_seconds < 5:
            raise ValueError("interval_seconds wajib >= 5 untuk trigger_type='interval'.")
        return ref + timedelta(seconds=interval_seconds + jitter)
    if trigger_type == "cron":
        if not cron_expr:
            raise ValueError("cron_expr wajib diisi untuk trigger_type='cron'.")
        return compute_next_cron_run(cron_expr, after=ref) + timedelta(seconds=jitter)
    if trigger_type == "once":
        return ref + timedelta(seconds=jitter)
    return None  # event_rule does not schedule by wall clock


# ── Built-in Kernel Internal Handlers ─────────────────────────────────────────

def _handler_probe_registry_health(payload: dict[str, Any], project_code: Optional[str]) -> str:
    from domains.registry.service import list_services, probe_and_record_health

    svcs = list_services()
    results = []
    for svc in svcs:
        if svc["status"] == "DISABLED":
            continue
        try:
            res = probe_and_record_health(svc["slug"])
            results.append(f"{svc['slug']}={res['health_status']}")
        except Exception as exc:
            results.append(f"{svc['slug']}=ERROR({type(exc).__name__})")
    return f"Probed {len(results)} services: {', '.join(results) or 'none'}"


def _handler_check_registry_drift(payload: dict[str, Any], project_code: Optional[str]) -> str:
    from domains.registry.service import fetch_and_sync_manifest, list_services

    svcs = list_services(service_kind="mcp_server")
    checked = []
    for svc in svcs:
        if svc["status"] in ("DISABLED",):
            continue
        try:
            res = fetch_and_sync_manifest(svc["slug"], actor="scheduler")
            checked.append(f"{svc['slug']}={res['status']}")
        except Exception as exc:
            checked.append(f"{svc['slug']}=ERROR({type(exc).__name__})")
    return f"Checked {len(checked)} mcp servers: {', '.join(checked) or 'none'}"


def _handler_compact_events(payload: dict[str, Any], project_code: Optional[str]) -> str:
    from domains.events.service import async_compact_task_events

    target_proj = project_code or payload.get("project_code")
    if not target_proj:
        return "Skipped compact_events: no project_code provided"
    async_compact_task_events(
        project_code=target_proj,
        task_id=payload.get("task_id"),
        max_events=int(payload.get("max_events", 50)),
    )
    return f"Compacted events for project={target_proj}"


def _handler_noop(payload: dict[str, Any], project_code: Optional[str]) -> str:
    if payload.get("simulate_error"):
        raise RuntimeError(str(payload["simulate_error"]))
    return f"noop ok (project={project_code or '_global'})"


def _handler_backfill_embedding_v2(payload: dict[str, Any], project_code: Optional[str]) -> str:
    from domains.cortex.memory_ops import start_backfill
    res = start_backfill(
        project_code=payload.get("project_code") or project_code,
        batch_size=int(payload.get("batch_size", 16)),
        max_rows=int(payload.get("max_rows", 64)),
        sleep_ms=int(payload.get("sleep_ms", 100)),
        actor="scheduler:os.memory.backfill_batch",
        run_async=False,
    )
    if res.get("status") == "FAILED":
        raise RuntimeError(res.get("last_error") or "backfill failed")
    return f"backfill status={res['status']} processed={res['processed_rows']}/{res['target_rows']}"


def _handler_audit_checkpoint(payload: dict[str, Any], project_code: Optional[str]) -> str:
    from core.audit_chain import write_audit_checkpoint

    limit = max(100, min(int(payload.get("limit", 1000)), 10000))
    rec = write_audit_checkpoint(limit=limit)
    if not rec.get("valid"):
        raise RuntimeError(f"audit chain invalid at seq_id={rec.get('broken_seq_id')}: {rec.get('reason')}")
    return f"checkpoint ok mode={rec['mode']} checked={rec['checked']} file={rec['checkpoint_file']}"


INTERNAL_HANDLERS: dict[str, Callable[[dict[str, Any], Optional[str]], str]] = {
    "internal:probe_registry_health": _handler_probe_registry_health,
    "internal:check_registry_drift": _handler_check_registry_drift,
    "internal:compact_events": _handler_compact_events,
    "internal:backfill_embedding_v2": _handler_backfill_embedding_v2,
    "internal:audit_checkpoint": _handler_audit_checkpoint,
    "internal:noop": _handler_noop,
}


# ── CRUD Helpers ──────────────────────────────────────────────────────────────

_JOB_COLS = """
    id, job_key, project_code, trigger_type, cron_expr, interval_seconds,
    event_match_rule, target_type, target_ref, payload_json, max_retries,
    timeout_seconds, jitter_seconds, is_enabled, next_run_at, locked_until,
    last_run_status, last_run_at, created_at, updated_at
"""


def _row_to_job(r: tuple[Any, ...]) -> dict[str, Any]:
    return {
        "id": str(r[0]),
        "job_key": r[1],
        "project_code": r[2],
        "trigger_type": r[3],
        "cron_expr": r[4],
        "interval_seconds": r[5],
        "event_match_rule": r[6] if isinstance(r[6], dict) else None,
        "target_type": r[7],
        "target_ref": r[8],
        "payload_json": r[9] if isinstance(r[9], dict) else {},
        "max_retries": r[10],
        "timeout_seconds": r[11],
        "jitter_seconds": r[12],
        "is_enabled": r[13],
        "next_run_at": r[14].isoformat() if r[14] else None,
        "locked_until": r[15].isoformat() if r[15] else None,
        "last_run_status": r[16],
        "last_run_at": r[17].isoformat() if r[17] else None,
        "created_at": r[18].isoformat() if r[18] else None,
        "updated_at": r[19].isoformat() if r[19] else None,
    }


def create_job(data: dict[str, Any], actor: str = "api") -> dict[str, Any]:
    ttype = data["trigger_type"]
    if data["target_type"] == "internal_handler" and data["target_ref"] not in INTERNAL_HANDLERS:
        raise ValueError(f"Unknown internal handler '{data['target_ref']}'. Available: {sorted(INTERNAL_HANDLERS)}")
    if ttype == "event_rule" and not data.get("event_match_rule"):
        raise ValueError("event_match_rule wajib diisi untuk trigger_type='event_rule'.")
    next_run = compute_next_run_at(
        trigger_type=ttype,
        cron_expr=data.get("cron_expr"),
        interval_seconds=data.get("interval_seconds"),
        jitter_seconds=int(data.get("jitter_seconds", 0)),
    )

    conn = get_db_connection(register=False)
    try:
        with conn.cursor() as cur:
            cur.execute(
                f"""
                INSERT INTO os_scheduled_jobs (
                    job_key, project_code, trigger_type, cron_expr, interval_seconds,
                    event_match_rule, target_type, target_ref, payload_json,
                    max_retries, timeout_seconds, jitter_seconds, is_enabled, next_run_at
                )
                VALUES (%s, %s, %s, %s, %s, %s::jsonb, %s, %s, %s::jsonb, %s, %s, %s, %s, %s)
                RETURNING {_JOB_COLS};
                """,
                (
                    data["job_key"],
                    data.get("project_code"),
                    ttype,
                    data.get("cron_expr"),
                    data.get("interval_seconds"),
                    json.dumps(data["event_match_rule"]) if data.get("event_match_rule") else None,
                    data["target_type"],
                    data["target_ref"],
                    json.dumps(data.get("payload_json") or {}),
                    int(data.get("max_retries", 3)),
                    int(data.get("timeout_seconds", 120)),
                    int(data.get("jitter_seconds", 0)),
                    bool(data.get("is_enabled", True)),
                    next_run,
                ),
            )
            job = _row_to_job(cur.fetchone())
        conn.commit()
    finally:
        conn.close()

    record_audit_event(
        action="scheduler.job_create",
        decision="allow",
        actor_harness=actor,
        project_code=job["project_code"],
        target_ref=job["job_key"],
        metadata={"trigger_type": job["trigger_type"], "target_ref": job["target_ref"]},
    )
    return job


def list_jobs(project_code: Optional[str] = None, enabled_only: bool = False) -> list[dict[str, Any]]:
    clauses: list[str] = []
    params: list[Any] = []
    if project_code:
        clauses.append("project_code = %s")
        params.append(project_code)
    if enabled_only:
        clauses.append("is_enabled = TRUE")
    where = f"WHERE {' AND '.join(clauses)}" if clauses else ""

    conn = get_db_connection(register=False)
    try:
        with conn.cursor() as cur:
            cur.execute(f"SELECT {_JOB_COLS} FROM os_scheduled_jobs {where} ORDER BY created_at DESC;", tuple(params))
            return [_row_to_job(r) for r in cur.fetchall()]
    finally:
        conn.close()


def get_job_by_key(job_key: str) -> Optional[dict[str, Any]]:
    conn = get_db_connection(register=False)
    try:
        with conn.cursor() as cur:
            cur.execute(f"SELECT {_JOB_COLS} FROM os_scheduled_jobs WHERE job_key = %s;", (job_key,))
            row = cur.fetchone()
            return _row_to_job(row) if row else None
    finally:
        conn.close()


def toggle_job(job_key: str, actor: str = "api") -> Optional[dict[str, Any]]:
    conn = get_db_connection(register=False)
    try:
        with conn.cursor() as cur:
            cur.execute(
                f"""
                UPDATE os_scheduled_jobs
                SET is_enabled = NOT is_enabled, updated_at = NOW()
                WHERE job_key = %s
                RETURNING {_JOB_COLS};
                """,
                (job_key,),
            )
            row = cur.fetchone()
        conn.commit()
        job = _row_to_job(row) if row else None
    finally:
        conn.close()
    if job:
        record_audit_event(
            action="scheduler.job_toggle",
            decision="allow",
            actor_harness=actor,
            project_code=job["project_code"],
            target_ref=job_key,
            metadata={"is_enabled": job["is_enabled"]},
        )
    return job


def delete_job(job_key: str, actor: str = "api") -> bool:
    conn = get_db_connection(register=False)
    try:
        with conn.cursor() as cur:
            cur.execute("DELETE FROM os_scheduled_jobs WHERE job_key = %s RETURNING id;", (job_key,))
            row = cur.fetchone()
        conn.commit()
    finally:
        conn.close()
    if row:
        record_audit_event(action="scheduler.job_delete", decision="allow", actor_harness=actor, target_ref=job_key)
        return True
    return False


def list_job_runs(job_key: Optional[str] = None, limit: int = 50) -> list[dict[str, Any]]:
    safe_limit = max(1, min(limit, 200))
    clauses: list[str] = []
    params: list[Any] = []
    if job_key:
        clauses.append("j.job_key = %s")
        params.append(job_key)
    where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    params.append(safe_limit)

    conn = get_db_connection(register=False)
    try:
        with conn.cursor() as cur:
            cur.execute(
                f"""
                SELECT r.id, j.job_key, r.idempotency_key, r.status, r.attempt_no,
                       r.started_at, r.finished_at, r.duration_ms, r.output_summary, r.error_message
                FROM os_job_runs r
                JOIN os_scheduled_jobs j ON j.id = r.job_id
                {where}
                ORDER BY r.started_at DESC
                LIMIT %s;
                """,
                tuple(params),
            )
            return [
                {
                    "id": str(r[0]),
                    "job_key": r[1],
                    "idempotency_key": r[2],
                    "status": r[3],
                    "attempt_no": r[4],
                    "started_at": r[5].isoformat() if r[5] else None,
                    "finished_at": r[6].isoformat() if r[6] else None,
                    "duration_ms": r[7],
                    "output_summary": r[8],
                    "error_message": r[9],
                }
                for r in cur.fetchall()
            ]
    finally:
        conn.close()


# ── Execution Engine (PG15 FOR UPDATE SKIP LOCKED) ────────────────────────────

def _execute_target(job: dict[str, Any], override_payload: Optional[dict[str, Any]] = None) -> str:
    payload = dict(job.get("payload_json") or {})
    if override_payload:
        payload.update(override_payload)
    ttype = job["target_type"]
    tref = job["target_ref"]

    if ttype == "internal_handler":
        fn = INTERNAL_HANDLERS.get(tref)
        if not fn:
            raise ValueError(f"Unknown internal handler: {tref}")
        return fn(payload, job.get("project_code"))

    if ttype == "service_tool":
        from domains.registry.federation import invoke_federated_tool

        res = invoke_federated_tool(
            qualified_tool=tref,
            arguments=payload,
            project_code=job.get("project_code"),
            actor_harness="scheduler",
        )
        if res.get("status") != "success":
            raise RuntimeError(f"{res.get('code')}: {res.get('detail')}")
        return scrub_dlp_text(json.dumps(res.get("result", {}), ensure_ascii=False))[:500]

    if ttype == "agent_task":
        from domains.agents.models import TaskCreatePayload
        from domains.agents.router import api_create_task

        proj = job.get("project_code") or payload.get("project_code")
        if not proj:
            raise ValueError(f"Scheduled agent_task '{job.get('job_key')}' requires an explicit project_code.")
        task_res = api_create_task(
            TaskCreatePayload(
                project_code=proj,
                label=str(payload.get("label") or f"Scheduled task from {job['job_key']}"),
                complexity_score=int(payload.get("complexity_score", 2)),
                required_capabilities=payload.get("required_capabilities") or [],
                target_agent=payload.get("target_agent"),
            )
        )
        return f"Created task: {json.dumps(task_res, ensure_ascii=False, default=str)[:300]}"

    if ttype == "webhook_notify":
        from domains.events.service import emit_event

        proj = job.get("project_code") or "_global"
        emit_event(
            project_code=proj,
            event_type="SCHEDULER_NOTIFY",
            action=tref,
            payload=payload,
            source_agent="scheduler",
        )
        return f"Emitted notification event '{tref}' to project '{proj}'"

    raise ValueError(f"Unsupported target_type: {ttype}")


def execute_job_now(
    job_key: str,
    actor: str = "manual",
    idempotency_key: Optional[str] = None,
    override_payload: Optional[dict[str, Any]] = None,
) -> dict[str, Any]:
    job = get_job_by_key(job_key)
    if not job:
        raise KeyError(f"Job '{job_key}' not found")

    idem = idempotency_key or f"{job_key}:{uuid.uuid4().hex[:12]}"
    t0 = time.perf_counter()

    # Record RUNNING (idempotent guard)
    conn = get_db_connection(register=False)
    try:
        with conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO os_job_runs (job_id, idempotency_key, status, attempt_no)
                VALUES (%s, %s, 'RUNNING', 1)
                ON CONFLICT (idempotency_key) DO NOTHING
                RETURNING id;
                """,
                (job["id"], idem),
            )
            row = cur.fetchone()
            if not row:
                conn.rollback()
                return {"status": "duplicate_skipped", "job_key": job_key, "idempotency_key": idem}
            run_id = str(row[0])
        conn.commit()
    finally:
        conn.close()

    try:
        timeout_sec = max(5, int(job.get("timeout_seconds") or 120))
        with concurrent.futures.ThreadPoolExecutor(max_workers=1) as pool:
            fut = pool.submit(_execute_target, job, override_payload)
            try:
                raw_summary = fut.result(timeout=timeout_sec)
            except concurrent.futures.TimeoutError as te:
                raise TimeoutError(f"Job '{job_key}' melebihi batas timeout {timeout_sec}s") from te
        summary = scrub_dlp_text(raw_summary)[:800]
        dur_ms = int((time.perf_counter() - t0) * 1000)
        next_run = None
        if job["trigger_type"] in ("cron", "interval") and job["is_enabled"]:
            next_run = compute_next_run_at(
                trigger_type=job["trigger_type"],
                cron_expr=job.get("cron_expr"),
                interval_seconds=job.get("interval_seconds"),
                jitter_seconds=int(job.get("jitter_seconds", 0)),
            )

        conn = get_db_connection(register=False)
        try:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    UPDATE os_job_runs
                    SET status = 'SUCCEEDED', finished_at = NOW(), duration_ms = %s, output_summary = %s
                    WHERE id = %s;
                    """,
                    (dur_ms, summary, run_id),
                )
                cur.execute(
                    """
                    UPDATE os_scheduled_jobs
                    SET last_run_status = 'SUCCEEDED',
                        last_run_at = NOW(),
                        locked_until = NULL,
                        next_run_at = CASE WHEN trigger_type = 'once' THEN NULL ELSE %s::timestamptz END,
                        is_enabled = CASE WHEN trigger_type = 'once' THEN FALSE ELSE is_enabled END,
                        updated_at = NOW()
                    WHERE id = %s;
                    """,
                    (next_run, job["id"]),
                )
            conn.commit()
        finally:
            conn.close()

        record_audit_event(
            action="scheduler.run",
            decision="allow",
            actor_harness=actor,
            project_code=job["project_code"],
            target_ref=job_key,
            metadata={"status": "SUCCEEDED", "duration_ms": dur_ms},
        )
        return {"status": "SUCCEEDED", "run_id": run_id, "job_key": job_key, "duration_ms": dur_ms, "output_summary": summary}

    except Exception as exc:
        dur_ms = int((time.perf_counter() - t0) * 1000)
        err_msg = scrub_dlp_text(str(exc))[:500]
        # Count prior consecutive failures for DLQ transition
        conn = get_db_connection(register=False)
        try:
            with conn.cursor() as cur:
                # Count CONSECUTIVE failures since the most recent SUCCEEDED run (not lifetime total).
                cur.execute(
                    """
                    SELECT COUNT(*) FROM os_job_runs
                    WHERE job_id = %s
                      AND status IN ('FAILED', 'RETRYING')
                      AND started_at > COALESCE(
                          (SELECT MAX(started_at) FROM os_job_runs WHERE job_id = %s AND status = 'SUCCEEDED'),
                          'epoch'::timestamptz
                      );
                    """,
                    (job["id"], job["id"]),
                )
                prior_fails = int(cur.fetchone()[0])
                attempt_no = prior_fails + 1
                is_dlq = attempt_no > int(job["max_retries"])
                final_status = "DEAD_LETTER" if is_dlq else "RETRYING"
                backoff_sec = min(300, 10 * (2 ** min(prior_fails, 5)))
                retry_at = None if is_dlq else (datetime.now(timezone.utc) + timedelta(seconds=backoff_sec))

                cur.execute(
                    """
                    UPDATE os_job_runs
                    SET status = %s, attempt_no = %s, finished_at = NOW(), duration_ms = %s, error_message = %s
                    WHERE id = %s;
                    """,
                    (final_status, attempt_no, dur_ms, err_msg, run_id),
                )
                cur.execute(
                    """
                    UPDATE os_scheduled_jobs
                    SET last_run_status = %s,
                        last_run_at = NOW(),
                        locked_until = NULL,
                        next_run_at = %s,
                        is_enabled = CASE WHEN %s THEN FALSE ELSE is_enabled END,
                        updated_at = NOW()
                    WHERE id = %s;
                    """,
                    (final_status, retry_at, is_dlq, job["id"]),
                )
            conn.commit()
        finally:
            conn.close()

        record_audit_event(
            action="scheduler.run",
            decision="error",
            actor_harness=actor,
            project_code=job["project_code"],
            target_ref=job_key,
            metadata={"status": final_status, "attempt_no": attempt_no, "error": err_msg[:200]},
        )
        return {
            "status": final_status,
            "run_id": run_id,
            "job_key": job_key,
            "attempt_no": attempt_no,
            "duration_ms": dur_ms,
            "error": err_msg,
        }


def dispatch_event_rules(
    event_type: str,
    action: str,
    project_code: Optional[str] = None,
    payload: Optional[dict[str, Any]] = None,
) -> list[dict[str, Any]]:
    """Find and trigger any enabled `event_rule` jobs matching the given event."""
    conn = get_db_connection(register=False)
    try:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT job_key, project_code, event_match_rule
                FROM os_scheduled_jobs
                WHERE trigger_type = 'event_rule' AND is_enabled = TRUE;
                """
            )
            candidates = cur.fetchall()
    finally:
        conn.close()

    triggered = []
    for job_key, job_proj, rule in candidates:
        if not isinstance(rule, dict):
            continue
        if rule.get("event_type") and rule["event_type"] != event_type:
            continue
        if rule.get("action") and rule["action"] != action:
            continue
        if job_proj and job_proj != project_code:
            continue
        res = execute_job_now(job_key, actor="event_rule", override_payload={"_event": payload or {}, "event_type": event_type, "action": action})
        triggered.append(res)
    return triggered


def run_due_jobs_once(batch_size: int = 5) -> list[dict[str, Any]]:
    """Atomically claim due jobs using PostgreSQL 15 `FOR UPDATE SKIP LOCKED`."""
    claimed: list[str] = []
    conn = get_db_connection(register=False)
    try:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT job_key, timeout_seconds
                FROM os_scheduled_jobs
                WHERE is_enabled = TRUE
                  AND trigger_type IN ('cron', 'interval', 'once')
                  AND next_run_at IS NOT NULL
                  AND next_run_at <= NOW()
                  AND (locked_until IS NULL OR locked_until < NOW())
                ORDER BY next_run_at ASC
                FOR UPDATE SKIP LOCKED
                LIMIT %s;
                """,
                (max(1, min(batch_size, 20)),),
            )
            rows = cur.fetchall()
            for job_key, timeout_sec in rows:
                cur.execute(
                    """
                    UPDATE os_scheduled_jobs
                    SET locked_until = NOW() + make_interval(secs => %s)
                    WHERE job_key = %s;
                    """,
                    (int(timeout_sec or 120), job_key),
                )
                claimed.append(job_key)
        conn.commit()
    finally:
        conn.close()

    results = []
    for jk in claimed:
        try:
            results.append(execute_job_now(jk, actor="scheduler_daemon"))
        except Exception as exc:
            logger.warning("Scheduler failed executing '%s': %s", jk, exc)
    return results


def seed_default_os_jobs() -> None:
    """Idempotently register default OS daemon jobs for the Service Registry."""
    defaults = [
        {
            "job_key": "os.registry.health_probe",
            "trigger_type": "interval",
            "interval_seconds": 120,
            "jitter_seconds": 10,
            "target_type": "internal_handler",
            "target_ref": "internal:probe_registry_health",
            "max_retries": 3,
            "is_enabled": True,
        },
        {
            "job_key": "os.registry.schema_drift_check",
            "trigger_type": "cron",
            "cron_expr": "*/15 * * * *",
            "jitter_seconds": 15,
            "target_type": "internal_handler",
            "target_ref": "internal:check_registry_drift",
            "max_retries": 3,
            "is_enabled": True,
        },
        {
            "job_key": "os.memory.backfill_batch",
            "trigger_type": "interval",
            "interval_seconds": 1800,
            "jitter_seconds": 30,
            "target_type": "internal_handler",
            "target_ref": "internal:backfill_embedding_v2",
            "payload_json": {"batch_size": 16, "max_rows": 64, "sleep_ms": 100},
            "max_retries": 2,
            "is_enabled": False,
        },
        {
            "job_key": "os.audit.checkpoint",
            "trigger_type": "cron",
            "cron_expr": "0 * * * *",
            "jitter_seconds": 20,
            "target_type": "internal_handler",
            "target_ref": "internal:audit_checkpoint",
            "payload_json": {"limit": 1000},
            "max_retries": 3,
            "is_enabled": True,
        },
    ]
    for d in defaults:
        try:
            if not get_job_by_key(d["job_key"]):
                create_job(d, actor="system_seed")
        except Exception as exc:
            logger.debug("seed_default_os_jobs skipped '%s': %s", d["job_key"], exc)


_scheduler_state: dict[str, Any] = {"running": False, "ticks": 0, "last_tick_at": None}


def get_scheduler_status() -> dict[str, Any]:
    return dict(_scheduler_state)


async def scheduler_loop(poll_seconds: int = 10) -> None:
    """Background daemon loop executing due jobs safely off the event loop."""
    _scheduler_state["running"] = True
    seed_default_os_jobs()
    logger.info("Unified Job Scheduler started (poll=%ss)", poll_seconds)
    try:
        while True:
            try:
                await asyncio.to_thread(run_due_jobs_once, 5)
                _scheduler_state["ticks"] += 1
                _scheduler_state["last_tick_at"] = datetime.now(timezone.utc).isoformat()
            except Exception as exc:
                logger.warning("Scheduler tick error: %s", exc)
            await asyncio.sleep(poll_seconds)
    except asyncio.CancelledError:
        _scheduler_state["running"] = False
        raise
