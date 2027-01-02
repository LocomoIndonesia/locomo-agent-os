from domains.agents.models import *
from fastapi import APIRouter, HTTPException, Request, Header
from pydantic import BaseModel, Field
from typing import List, Optional, Dict, Any
from datetime import datetime
import json
import logging
import psycopg2
from psycopg2.extras import Json
from core.config import settings
from core.database import get_db_connection
from domains.agents.service import (
    init_worker_agents_registry, get_all_worker_agents, register_worker_agent,
    execute_agent_delegation, check_agent_health, check_all_agents_health,
    select_agent_for_task, resolve_model_for_task
)
from domains.agents.role_loader import load_roles, get_role, infer_role, match_wiki_skills_for_task
from domains.agents.file_locks import acquire_locks, release_locks, transfer_locks, list_active_locks, renew_locks_for_task
from core.identity import resolve_agent_name as _resolve_agent_name
from kernel.policy import PolicyRequest, evaluate_pre_execution, finalize_permit

router = APIRouter(tags=["Agents & Tasks"])

@router.get("/agents")
def api_list_worker_agents():
    conn = get_db_connection()
    agents = get_all_worker_agents(conn)
    conn.close()
    return {"status": "success", "count": len(agents), "agents": agents}


@router.get("/roles")
def api_list_roles():
    """Daftar seluruh role terstruktur dari skills/roles/."""
    roles = load_roles(settings.LOCOMO_HOME)
    return {"status": "success", "count": len(roles), "roles": list(roles.values())}


@router.get("/roles/{role_id}")
def api_get_role(role_id: str):
    role = get_role(settings.LOCOMO_HOME, role_id)
    if not role:
        raise HTTPException(status_code=404, detail=f"Role '{role_id}' tidak ditemukan.")
    return {"status": "success", "role": role}


class AgentRegisterPayload(BaseModel):
    agent_id: str
    agent_name: Optional[str] = None
    agent_type: Optional[str] = "cli"
    category: Optional[str] = "worker"
    description: Optional[str] = None
    capabilities: Optional[List[str]] = []
    execution_template: str
    runtime_os: Optional[str] = "wsl"
    timeout_seconds: Optional[int] = 180


@router.post("/agents/register")
def api_register_agent(data: AgentRegisterPayload):
    conn = get_db_connection()
    res = register_worker_agent(conn, data.dict(), settings.LOCOMO_HOME)
    conn.close()
    return {"status": "success", "agent": res}


class AgentDelegatePayload(BaseModel):
    agent_id: str
    prompt: str
    project_code: Optional[str] = None
    complexity_score: Optional[int] = 1
    injected_model: Optional[str] = None


@router.post("/agent/delegate")
async def api_delegate_task(data: AgentDelegatePayload):
    """
    Mendelegasikan tugas penalaran/strategi tingkat tinggi kepada Worker Agent terdaftar
    dengan safe structured subprocess execution dan dynamic model injection.
    """
    conn = get_db_connection()
    res = await execute_agent_delegation(
        conn,
        data.agent_id,
        data.prompt,
        data.project_code,
        locomo_home=settings.LOCOMO_HOME,
        complexity_score=data.complexity_score,
        injected_model=data.injected_model
    )
    conn.close()
    return res


# ── Task Orchestration Lifecycle (Pilar 3) ──────────────────────────────────
class TaskCreatePayload(BaseModel):
    project_code: str
    label: str
    complexity_score: Optional[int] = 1
    required_capabilities: Optional[List[str]] = None
    target_agent: Optional[str] = None
    fallback_chain: Optional[List[str]] = None
    role: Optional[str] = None
    harness: Optional[str] = None
    model: Optional[str] = None
    spec_ref: Optional[str] = None
    acceptance_criteria: Optional[List[str]] = None
    verifier_cmd: Optional[str] = None


class TaskClaimPayload(BaseModel):
    task_id: str
    worker_id: str
    worktree_path: Optional[str] = None


class TaskClaimNextPayload(BaseModel):
    worker_id: str = Field(..., min_length=1)
    project_code: str = Field(..., min_length=1)
    worktree_path: Optional[str] = None


class TaskHeartbeatPayload(BaseModel):
    task_id: str = Field(..., min_length=1)
    fencing_token: int = Field(..., ge=1)


class TaskRecoverPayload(BaseModel):
    task_id: str
    reason: Optional[str] = "worker_crashed_or_timed_out"


class TaskCompletePayload(BaseModel):
    task_id: str = Field(..., min_length=1)
    status: Optional[str] = "COMPLETED"
    result_summary: Optional[str] = None
    fencing_token: int = Field(..., ge=1)
    worker_id: Optional[str] = None
    verifier_exit_code: Optional[int] = None
    verifier_output: Optional[str] = None
    changed_files: Optional[List[str]] = None
    writable_paths: Optional[List[str]] = None


def _run_verifier_gate_packs(
    project_code: str,
    workspace_path: Optional[str],
    changed_files: Optional[List[str]],
    writable_paths: Optional[List[str]],
) -> Dict[str, Any]:
    """Run pure, non-shell VerifierGatePack checks (diff_scope + static_rule)."""
    from pathlib import Path
    from kernel.packs import load_all_packs, check_diff_scope, check_static_rules

    ws = Path(workspace_path) if workspace_path else None
    ws_visible = bool(ws and ws.is_dir())
    packs = load_all_packs(
        project_code=project_code,
        locomo_home=settings.LOCOMO_HOME,
        workspace_path=str(ws) if ws_visible else None,
    )
    gates = [g for vp in packs.get("verifiers") or [] for g in vp.gates]
    blocking_failures: List[Dict[str, Any]] = []
    warnings: List[Dict[str, Any]] = []

    if changed_files and writable_paths:
        scope_res = check_diff_scope(changed_files, writable_paths)
        if not scope_res["passed"]:
            diff_blocking = any(g.blocking for g in gates if g.type == "envelope_check") or True
            item = {
                "gate_id": "diff_scope",
                "passed": False,
                "blocking": diff_blocking,
                "violations": scope_res["violations"],
            }
            (blocking_failures if diff_blocking else warnings).append(item)

    static_status = "skipped_host_only"
    if ws_visible and ws is not None:
        static_status = "executed"
        for finding in check_static_rules(ws, gates):
            if not finding["passed"]:
                (blocking_failures if finding["blocking"] else warnings).append(finding)

    return {
        "passed": len(blocking_failures) == 0,
        "static_rules_status": static_status,
        "blocking_failures": blocking_failures,
        "warnings": warnings,
    }


@router.post("/tasks/create")
def api_create_task(data: TaskCreatePayload, request: Request = None):
    _policy_check(request, "tasks.create", "tasks.create", data.project_code)
    conn = get_db_connection()
    cur = conn.cursor()

    assigned_agent = data.target_agent
    fallback_chain = data.fallback_chain or []
    assigned_model = None

    # Jika target agent tidak ditentukan, gunakan algoritma matching kapabilitas & model tiering
    if not assigned_agent:
        match_res = select_agent_for_task(conn, data.required_capabilities, data.complexity_score or 1)
        if match_res:
            assigned_agent = match_res["agent_id"]
            assigned_model = match_res.get("assigned_model")
            if not fallback_chain:
                fallback_chain = [c for c in match_res.get("candidates", []) if c != assigned_agent]
        else:
            assigned_agent = "agy"

    # Resolusi Role (Harness vs Model vs Role terpisah) + Auto-Match WikiSkill
    resolved_role = data.role or infer_role(settings.LOCOMO_HOME, data.label, data.required_capabilities)
    role_profile = get_role(settings.LOCOMO_HOME, resolved_role)
    suggested_skills = match_wiki_skills_for_task(conn, data.label, resolved_role, limit=3)
    primary_skill = suggested_skills[0]["slug"] if suggested_skills else None
    resolved_model = data.model or assigned_model
    resolved_harness = data.harness or assigned_agent

    resolved_model_str = (
        resolved_model.get("model") if isinstance(resolved_model, dict) else resolved_model
    )
    cur.execute("""
        INSERT INTO task_registry
            (project_code, label, status, worker_id, worker_kind, complexity_score,
             required_capabilities, fallback_chain, skill_used,
             assigned_role, assigned_harness, assigned_model,
             spec_ref, acceptance_criteria, verifier_cmd)
        VALUES (%s, %s, 'PENDING', %s, 'cli', %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
        RETURNING task_id, project_code, label, status, worker_id, complexity_score, required_capabilities, fallback_chain, created_at, skill_used, fencing_token;
    """, (
        data.project_code, data.label, assigned_agent, data.complexity_score or 1,
        Json(data.required_capabilities or []), Json(fallback_chain), primary_skill,
        resolved_role, resolved_harness, resolved_model_str,
        data.spec_ref, Json(data.acceptance_criteria or []), data.verifier_cmd
    ))
    row = cur.fetchone()
    conn.commit()
    cur.close()
    conn.close()


    return {
        "status": "success",
        "task": {
            "task_id": str(row[0]),
            "project_code": row[1],
            "label": row[2],
            "status": row[3],
            "assigned_worker": row[4],
            "assignment": {
                "harness": resolved_harness,
                "model": resolved_model,
                "role": resolved_role,
            },
            "role_profile": role_profile,
            "skill_used": row[9],
            "suggested_skills": suggested_skills,
            "spec_ref": data.spec_ref,
            "acceptance_criteria": data.acceptance_criteria or [],
            "verifier_cmd": data.verifier_cmd,
            "fencing_token": row[10],
            "complexity_score": row[5],
            "required_capabilities": row[6],
            "fallback_chain": row[7],
            "assigned_model": resolved_model,
            "created_at": str(row[8])
        }
    }


def _policy_check(request: Optional[Request], operation: str, capability: str, project_code: Optional[str]):
    principal = getattr(getattr(request, "state", None), "principal", None)
    actor = _resolve_agent_name(request)
    return evaluate_pre_execution(
        PolicyRequest(
            operation=operation,
            capability=capability,
            project_code=project_code,
            principal=principal,
            actor_attribution=actor,
        )
    )


@router.post("/tasks/claim-next")
def api_claim_next_task(data: TaskClaimNextPayload, request: Request = None):
    """Atomic Queue Claim (project-scoped) menggunakan PostgreSQL FOR UPDATE SKIP LOCKED + Fencing Token."""
    project_code = data.project_code.strip()
    if not project_code:
        raise HTTPException(status_code=422, detail="project_code wajib diisi untuk isolasi proyek.")
    _policy_check(request, "tasks.claim-next", "tasks.claim", project_code)
    conn = get_db_connection()
    cur = conn.cursor()
    try:
        cur.execute("""
            SELECT task_id, project_code, label
            FROM task_registry
            WHERE status IN ('PENDING', 'STALE') AND project_code = %s
            ORDER BY created_at ASC
            FOR UPDATE SKIP LOCKED
            LIMIT 1;
        """, (project_code,))
        cand = cur.fetchone()
        if not cand:
            conn.commit()
            return {"status": "empty", "task": None}

        task_id, p_code, label = cand
        cur.execute("""
            UPDATE task_registry
            SET status = 'IN_PROGRESS',
                worker_id = %s,
                fencing_token = COALESCE(fencing_token, 0) + 1,
                worktree_path = COALESCE(%s, worktree_path),
                last_heartbeat = NOW()
            WHERE task_id = %s
            RETURNING task_id, project_code, label, status, worker_id, fencing_token, last_heartbeat, spec_ref, acceptance_criteria, verifier_cmd;
        """, (data.worker_id, data.worktree_path, task_id))
        row = cur.fetchone()

        cur.execute("""
            INSERT INTO worker_attempts (task_id, project_code, worker_id, fencing_token, status, worktree_path)
            VALUES (%s, %s, %s, %s, 'RUNNING', %s)
            RETURNING attempt_id;
        """, (task_id, p_code, data.worker_id, row[5], data.worktree_path))
        attempt_id = cur.fetchone()[0]
        cur.execute("UPDATE task_registry SET attempt_id = %s WHERE task_id = %s;", (attempt_id, task_id))
        conn.commit()
    finally:
        cur.close()
        conn.close()

    return {
        "status": "success",
        "task_id": str(row[0]),
        "attempt_id": str(attempt_id),
        "project_code": row[1],
        "label": row[2],
        "task_status": row[3],
        "worker_id": row[4],
        "fencing_token": int(row[5]),
        "last_heartbeat": str(row[6]),
        "spec_ref": row[7],
        "acceptance_criteria": row[8] or [],
        "verifier_cmd": row[9],
    }


@router.post("/tasks/claim")
def api_claim_task(data: TaskClaimPayload, request: Request = None):
    conn = get_db_connection()
    cur = conn.cursor()
    cur.execute("SELECT project_code FROM task_registry WHERE task_id = %s;", (data.task_id,))
    task_meta = cur.fetchone()
    if not task_meta:
        conn.commit()
        cur.close()
        conn.close()
        raise HTTPException(status_code=404, detail="Task tidak ditemukan.")
    try:
        _policy_check(request, "tasks.claim", "tasks.claim", task_meta[0])
    except Exception:
        conn.rollback()
        cur.close()
        conn.close()
        raise
    cur.execute("""
        UPDATE task_registry
        SET status = 'IN_PROGRESS',
            worker_id = %s,
            fencing_token = COALESCE(fencing_token, 0) + 1,
            worktree_path = COALESCE(%s, worktree_path),
            last_heartbeat = NOW()
        WHERE task_id = %s AND status IN ('PENDING', 'STALE')
        RETURNING task_id, project_code, label, status, worker_id, last_heartbeat, fencing_token;
    """, (data.worker_id, data.worktree_path, data.task_id))
    row = cur.fetchone()
    if not row:
        conn.commit()
        cur.close()
        conn.close()
        raise HTTPException(status_code=409, detail="Task tidak dapat di-claim (mungkin sudah diambil atau selesai).")

    cur.execute("""
        INSERT INTO worker_attempts (task_id, project_code, worker_id, fencing_token, status, worktree_path)
        VALUES (%s, %s, %s, %s, 'RUNNING', %s)
        RETURNING attempt_id;
    """, (row[0], row[1], data.worker_id, row[6], data.worktree_path))
    attempt_id = cur.fetchone()[0]
    cur.execute("UPDATE task_registry SET attempt_id = %s WHERE task_id = %s;", (attempt_id, row[0]))
    conn.commit()
    cur.close()
    conn.close()

    return {
        "status": "success",
        "task_id": str(row[0]),
        "attempt_id": str(attempt_id),
        "project_code": row[1],
        "label": row[2],
        "task_status": row[3],
        "worker_id": row[4],
        "fencing_token": int(row[6]),
        "last_heartbeat": str(row[5])
    }


@router.post("/tasks/heartbeat")
def api_report_heartbeat(data: TaskHeartbeatPayload, request: Request = None):
    conn = get_db_connection()
    cur = conn.cursor()
    try:
        # Resolve task's actual project_code first so scoped principals are evaluated accurately
        cur.execute("SELECT project_code FROM task_registry WHERE task_id = %s;", (data.task_id,))
        task_meta = cur.fetchone()
        if not task_meta:
            conn.commit()
            raise HTTPException(status_code=404, detail="Task tidak ditemukan.")

        _policy_check(request, "tasks.heartbeat", "tasks.claim", task_meta[0])

        cur.execute("""
            UPDATE task_registry
            SET last_heartbeat = NOW()
            WHERE task_id = %s AND status = 'IN_PROGRESS' AND fencing_token = %s
            RETURNING task_id, last_heartbeat, fencing_token;
        """, (data.task_id, data.fencing_token))
        row = cur.fetchone()
        conn.commit()
    except Exception:
        try:
            conn.rollback()
        except Exception:
            pass
        raise
    finally:
        cur.close()

    if not row:
        conn.close()
        raise HTTPException(
            status_code=409,
            detail="Heartbeat ditolak: task tidak IN_PROGRESS atau fencing_token kedaluwarsa (stale worker)."
        )

    # Perbarui masa sewa file locks yang dipegang task ini
    try:
        renewed_locks = renew_locks_for_task(conn, data.task_id)
    finally:
        conn.close()
    return {"status": "success", "task_id": str(row[0]), "fencing_token": int(row[2]), "last_heartbeat": str(row[1]), "renewed_locks": renewed_locks}


@router.post("/tasks/recover")
def api_recover_task(data: TaskRecoverPayload, request: Request = None):
    """Agent Substitution: memindahkan task yang worker-nya crash/hang kembali ke STALE tanpa menghapus state task."""
    conn = get_db_connection()
    cur = conn.cursor()
    cur.execute("""
        SELECT task_id, project_code, fencing_token, retry_count, attempt_id
        FROM task_registry
        WHERE task_id = %s AND status = 'IN_PROGRESS'
        FOR UPDATE;
    """, (data.task_id,))
    t = cur.fetchone()
    if not t:
        conn.commit()
        cur.close()
        conn.close()
        raise HTTPException(status_code=404, detail="Task tidak sedang IN_PROGRESS.")

    task_id, p_code, cur_token, retries, attempt_id = t
    try:
        _policy_check(request, "tasks.recover", "tasks.recover", p_code)
    except Exception:
        conn.rollback()
        cur.close()
        conn.close()
        raise
    new_retries = (retries or 0) + 1
    new_status = "BLOCKED" if new_retries >= 3 else "STALE"

    if attempt_id:
        cur.execute("""
            UPDATE worker_attempts
            SET status = 'INTERRUPTED', error_summary = %s, ended_at = NOW()
            WHERE attempt_id = %s;
        """, (data.reason, attempt_id))

    cur.execute("""
        UPDATE task_registry
        SET status = %s, retry_count = %s, worker_id = NULL
        WHERE task_id = %s
        RETURNING task_id, status, retry_count, fencing_token;
    """, (new_status, new_retries, task_id))
    updated = cur.fetchone()
    conn.commit()
    cur.close()
    conn.close()


    return {
        "status": "success",
        "task_id": str(updated[0]),
        "task_status": updated[1],
        "retry_count": updated[2],
        "last_fencing_token": int(updated[3]),
        "next_action": "ESCALATION_GATE" if new_status == "BLOCKED" else "READY_FOR_SUBSTITUTION",
    }


@router.post("/tasks/complete")
def api_complete_task(data: TaskCompletePayload, request: Request = None):
    conn = get_db_connection()
    cur = conn.cursor()
    cur.execute("""
        SELECT task_id, project_code, label, status, fencing_token, attempt_id, verifier_cmd, worker_id
        FROM task_registry
        WHERE task_id = %s
        FOR UPDATE;
    """, (data.task_id,))
    existing = cur.fetchone()
    if not existing:
        conn.commit()
        cur.close()
        conn.close()
        raise HTTPException(status_code=404, detail="Task tidak ditemukan.")

    _, p_code, label, cur_status, active_token, attempt_id, verifier_cmd, active_worker = existing

    # 0. State Machine Guard (wajib IN_PROGRESS)
    if cur_status != "IN_PROGRESS":
        conn.commit()
        cur.close()
        conn.close()
        raise HTTPException(
            status_code=409,
            detail=f"Task tidak dapat diselesaikan karena berstatus '{cur_status}' (wajib IN_PROGRESS)."
        )

    # 1. Fencing Token Check (Wajib & Anti Split-Brain!)
    if int(data.fencing_token) != int(active_token or 0):
        conn.commit()
        cur.close()
        conn.close()
        raise HTTPException(
            status_code=409,
            detail=f"Stale fencing_token ({data.fencing_token} != aktif {active_token}) ditolak — hasil worker lama dibuang."
        )

    # 1b. Optional worker_id ownership match
    if data.worker_id and active_worker and data.worker_id != active_worker:
        conn.commit()
        cur.close()
        conn.close()
        raise HTTPException(
            status_code=409,
            detail=f"Worker mismatch: task sedang dipegang oleh '{active_worker}', bukan '{data.worker_id}'."
        )

    # 1c. Policy Kernel v1 Pre-Execution Gate (bound to task's actual project_code, leak-safe)
    try:
        _decision = _policy_check(request, "tasks.complete", "tasks.complete", p_code)
    except Exception:
        try:
            conn.rollback()
        except Exception:
            pass
        cur.close()
        conn.close()
        raise

    target_status = (data.status or "COMPLETED").upper()

    # 2. Deterministic Verifier Gate (Anti-False-Completion!)
    if target_status == "COMPLETED" and (verifier_cmd or data.verifier_exit_code is not None):
        if data.verifier_exit_code is None or int(data.verifier_exit_code) != 0:
            cur.execute("""
                UPDATE task_registry
                SET verifier_exit_code = %s,
                    verifier_output = %s
                WHERE task_id = %s;
            """, (data.verifier_exit_code, (data.verifier_output or "")[:2000], data.task_id))
            conn.commit()
            cur.close()
            conn.close()
            if _decision.permit_id:
                finalize_permit(
                    _decision.permit_id,
                    "rejected",
                    evidence={
                        "task_id": str(data.task_id),
                        "verifier_exit_code": data.verifier_exit_code,
                        "reason": "verifier_gate_failed",
                    },
                )
            raise HTTPException(
                status_code=422,
                detail=f"Verifier Gate gagal: status COMPLETED ditolak (verifier_exit_code={data.verifier_exit_code}, wajib 0)."
            )

    # 2b. Declarative VerifierGatePack Check (diff_scope + static_rule, non-shell)
    verifier_pack_report = None
    if target_status == "COMPLETED" and p_code:
        try:
            cur.execute("SELECT wsl_path FROM os_projects WHERE project_code = %s LIMIT 1;", (p_code,))
            proj_row = cur.fetchone()
            ws_path = proj_row[0] if proj_row else None
        except Exception:
            ws_path = None
        verifier_pack_report = _run_verifier_gate_packs(
            project_code=p_code,
            workspace_path=ws_path,
            changed_files=data.changed_files,
            writable_paths=data.writable_paths,
        )
        if not verifier_pack_report["passed"]:
            conn.commit()
            cur.close()
            conn.close()
            if _decision.permit_id:
                finalize_permit(
                    _decision.permit_id,
                    "rejected",
                    evidence={
                        "task_id": str(data.task_id),
                        "reason": "verifier_pack_gate_failed",
                        "blocking_failures": verifier_pack_report["blocking_failures"],
                    },
                )
            raise HTTPException(
                status_code=409,
                detail={
                    "error": "verifier_pack_gate_failed",
                    "blocking_failures": verifier_pack_report["blocking_failures"],
                    "warnings": verifier_pack_report["warnings"],
                },
            )

    cur.execute("""
        UPDATE task_registry
        SET status = %s,
            verifier_exit_code = COALESCE(%s, verifier_exit_code),
            verifier_output = COALESCE(%s, verifier_output),
            completed_at = CASE WHEN %s = 'COMPLETED' THEN NOW() ELSE completed_at END
        WHERE task_id = %s
        RETURNING task_id, project_code, label, status, completed_at, fencing_token;
    """, (target_status, data.verifier_exit_code, (data.verifier_output or "")[:2000] if data.verifier_output else None, target_status, data.task_id))
    row = cur.fetchone()

    if attempt_id:
        cur.execute("""
            UPDATE worker_attempts
            SET status = %s, ended_at = NOW(), error_summary = %s
            WHERE attempt_id = %s;
        """, (target_status, None if target_status == "COMPLETED" else (data.result_summary or "")[:500], attempt_id))

    conn.commit()
    cur.close()
    conn.close()

    # Post-Execution Permit Commit (Policy Kernel v1)
    if _decision.permit_id:
        finalize_permit(
            _decision.permit_id,
            "committed",
            evidence={
                "task_id": str(row[0]),
                "status": target_status,
                "verifier_exit_code": data.verifier_exit_code,
                "verifier_warnings": (verifier_pack_report or {}).get("warnings") or [],
            },
        )

    if data.result_summary and row[1]:
        try:
            from domains.cortex.router import append_changelog, LogPayload
            append_changelog(LogPayload(
                project_code=row[1],
                message=f"[Task Completed: {row[2]}] {data.result_summary}"
            ), request=None)
        except Exception as e:
            print(f"[CompleteTask Changelog Warning] {e}")

    # Auto Episodic Compaction pada setiap penyelesaian task orkestrasi
    if row[1] and (row[3] or "").upper() == "COMPLETED":
        try:
            import threading
            from domains.events.service import emit_event, async_compact_task_events
            emit_event(
                project_code=row[1],
                event_type="TASK_STATE",
                action="TASK_COMPLETED",
                payload={"task_id": str(row[0]), "label": row[2], "summary": (data.result_summary or "")[:300]},
                task_id=str(row[0]),
                source_agent="task_bus",
            )
            threading.Thread(
                target=async_compact_task_events,
                args=(row[1], str(row[0]), 50),
                daemon=True,
            ).start()
        except Exception as e:
            print(f"[CompleteTask Compaction Warning] {e}")

    return {
        "status": "success",
        "task_id": str(row[0]),
        "project_code": row[1],
        "label": row[2],
        "task_status": row[3],
        "completed_at": str(row[4])
    }


@router.get("/tasks")
def api_list_tasks(project_code: Optional[str] = None, status: Optional[str] = None):
    conn = get_db_connection()
    cur = conn.cursor()
    query = """
        SELECT task_id, project_code, label, status, worker_id, complexity_score, required_capabilities, fallback_chain, retry_count, last_heartbeat, created_at, completed_at
        FROM task_registry
        WHERE 1=1
    """
    params = []
    if project_code:
        query += " AND project_code = %s"
        params.append(project_code)
    if status:
        query += " AND status = %s"
        params.append(status)
    query += " ORDER BY created_at DESC LIMIT 50"
    cur.execute(query, tuple(params))
    rows = cur.fetchall()
    cur.close()
    conn.close()

    tasks = []
    for r in rows:
        tasks.append({
            "task_id": str(r[0]),
            "project_code": r[1],
            "label": r[2],
            "status": r[3],
            "worker_id": r[4],
            "complexity_score": r[5],
            "required_capabilities": r[6],
            "fallback_chain": r[7],
            "retry_count": r[8],
            "last_heartbeat": str(r[9]) if r[9] else None,
            "created_at": str(r[10]),
            "completed_at": str(r[11]) if r[11] else None
        })
    return {"status": "success", "count": len(tasks), "tasks": tasks}


class TaskHandoffPayload(BaseModel):
    to_agent: str
    reason: Optional[str] = "Handoff to next stage"
    context_bundle: Optional[Dict[str, Any]] = None


@router.post("/tasks/{task_id}/handoff")
def api_handoff_task(task_id: str, data: TaskHandoffPayload):
    """
    Protokol Handoff Antar-Agen v12 (Context Inheritance):
    1. Memverifikasi status tugas (harus IN_PROGRESS atau PENDING).
    2. Mengalihkan kepemilikan file locks secara atomik ke agen penerima.
    3. Memperbarui worker_id dan kolom handoff_from di task_registry.
    """
    conn = get_db_connection()
    cur = conn.cursor()
    try:
        cur.execute("SELECT task_id, project_code, label, status, worker_id FROM task_registry WHERE task_id = %s;", (task_id,))
        row = cur.fetchone()
        if not row:
            raise HTTPException(status_code=404, detail=f"Task {task_id} tidak ditemukan.")
        if row[3] not in ("IN_PROGRESS", "PENDING"):
            raise HTTPException(status_code=400, detail=f"Task berstatus '{row[3]}', tidak dapat di-handoff.")

        old_worker = row[4] or "unknown"

        # Transfer file locks yang terikat ke task ini ke agen baru (project-scoped)
        transferred_locks = transfer_locks(conn, old_worker, data.to_agent, task_id, project_code=row[1])

        # Update task_registry
        cur.execute("""
            UPDATE task_registry
            SET worker_id = %s,
                handoff_from = %s,
                last_heartbeat = NOW()
            WHERE task_id = %s
            RETURNING task_id, project_code, label, status, worker_id, handoff_from;
        """, (data.to_agent, old_worker, task_id))
        updated = cur.fetchone()
        conn.commit()

        return {
            "status": "success",
            "task_id": str(updated[0]),
            "project_code": updated[1],
            "label": updated[2],
            "from_agent": old_worker,
            "to_agent": data.to_agent,
            "transferred_locks": transferred_locks,
            "reason": data.reason,
            "context_bundle": data.context_bundle or {}
        }
    finally:
        cur.close()
        conn.close()


class LockAcquirePayload(BaseModel):
    files: List[str]
    agent_id: str
    project_code: str
    task_id: Optional[str] = None
    ttl_seconds: Optional[int] = 300


class LockReleasePayload(BaseModel):
    agent_id: str = Field(..., min_length=1)
    project_code: str = Field(..., min_length=1)
    files: Optional[List[str]] = None


@router.post("/locks/acquire")
def api_acquire_locks(data: LockAcquirePayload, request: Request = None):
    """Mengunci berkas untuk mencegah konflik edit simultan antar-agen (Zero Race Condition)."""
    _policy_check(request, "locks.acquire", "locks.acquire", data.project_code)
    conn = get_db_connection()
    try:
        res = acquire_locks(conn, data.files, data.agent_id, data.project_code, data.task_id, data.ttl_seconds or 300)
        if res.get("status") == "conflict":
            raise HTTPException(status_code=409, detail=res)
        return res
    finally:
        conn.close()


@router.post("/locks/release")
def api_release_locks(data: LockReleasePayload, request: Request = None):
    """Melepaskan kunci berkas yang dipegang oleh seorang agen dalam proyek tertentu."""
    _policy_check(request, "locks.release", "locks.release", data.project_code.strip())
    conn = get_db_connection()
    try:
        return release_locks(conn, data.files, data.agent_id, data.project_code.strip())
    finally:
        conn.close()


@router.get("/locks/active")
def api_list_active_locks(project_code: Optional[str] = None):
    """Melihat seluruh berkas yang saat ini sedang dikunci di sistem."""
    conn = get_db_connection()
    try:
        locks = list_active_locks(conn, project_code)
        return {"status": "success", "count": len(locks), "locks": locks}
    finally:
        conn.close()


@router.get("/projects")
def api_list_projects():
    conn = get_db_connection()
    cur = conn.cursor()
    cur.execute("""
        SELECT project_code, project_name, wsl_path, windows_path, description, created_at,
               COALESCE(project_role, 'standalone'), parent_project_code, workspace_root,
               COALESCE(context_boundary, '{}'::jsonb), last_agent_at
        FROM os_projects
        ORDER BY project_code ASC
    """)
    rows = cur.fetchall()
    cur.close()
    conn.close()
    projects = []
    for r in rows:
        projects.append({
            "project_code": r[0],
            "project_name": r[1],
            "wsl_path": r[2] or "",
            "windows_path": r[3] or "",
            "description": r[4] or "",
            "created_at": str(r[5]) if r[5] else "",
            "project_role": r[6] or "standalone",
            "parent_project_code": r[7],
            "workspace_root": r[8],
            "context_boundary": r[9] or {},
            "last_agent_at": str(r[10]) if r[10] else None,
        })
    return {"status": "success", "count": len(projects), "projects": projects}


@router.post("/agents/health")
async def api_check_agents_health(agent_id: Optional[str] = None):
    """
    Menjalankan health check live ke seluruh Worker Agent (atau agent_id spesifik)
    dan mengupdate status kesehatan di database.
    """
    conn = get_db_connection()
    if agent_id:
        res = await check_agent_health(conn, agent_id, settings.LOCOMO_HOME)
        conn.close()
        return res
    else:
        results = await check_all_agents_health(conn, settings.LOCOMO_HOME)
        conn.close()
        return {"status": "success", "count": len(results), "health_reports": results}


@router.get("/agents/{agent_id}/health")
async def api_get_agent_health(agent_id: str):
    conn = get_db_connection()
    res = await check_agent_health(conn, agent_id, settings.LOCOMO_HOME)
    conn.close()
    return res



# ── Agent Attribution Helper ──────────────────────────────────────────────────
def _resolve_agent_name(request: Optional[Request] = None, explicit_name: Optional[str] = None) -> str:
    if explicit_name and explicit_name.strip():
        return explicit_name.strip()
    if request:
        h_name = request.headers.get("X-Agent-Name") or request.headers.get("X-Agent-Id")
        if h_name:
            return h_name.strip()
        ua = request.headers.get("User-Agent", "").lower()
        if "opencode" in ua:
            return "opencode"
        elif "antigravity" in ua:
            return "antigravity"
        elif "cursor" in ua:
            return "cursor"
        elif "aider" in ua:
            return "aider"
        elif "openclaw" in ua:
            return "openclaw"
        elif "hermes" in ua:
            return "hermes"
    return "unknown-agent"


def _record_project_agent(conn, project_code: str, agent_name: str):
    if not project_code or not agent_name:
        return
    try:
        cur = conn.cursor()
        cur.execute("""
            UPDATE os_projects
            SET last_agent = %s, last_agent_at = CURRENT_TIMESTAMP
            WHERE project_code = %s;
        """, (agent_name, project_code))
        conn.commit()
        cur.close()
    except Exception as e:
        try:
            conn.rollback()
        except Exception as rb_err:
            logging.getLogger(__name__).debug("rollback failed in _record_project_agent: %s", rb_err)
        logging.getLogger(__name__).warning("[Record Agent Error] %s: %s", project_code, e)


class AgentCapabilitiesSyncPayload(BaseModel):
    agent_name: str = Field(..., min_length=1, max_length=64)
    project_code: Optional[str] = Field(default="_global", max_length=50)
    detected_via: str = Field(default="cli", max_length=64)
    skills: List[Dict[str, Any]] = Field(default_factory=list)
    plugins: List[Dict[str, Any]] = Field(default_factory=list)
    mcp_servers: List[Dict[str, Any]] = Field(default_factory=list)
    snapshot_hash: str = Field(default="", max_length=64)


@router.post("/agents/capabilities/sync")
def api_sync_agent_capabilities(payload: AgentCapabilitiesSyncPayload, request: Request):
    """Simpan snapshot kapabilitas bawaan (skills, plugins, MCP) untuk satu agent aktif."""
    principal = getattr(getattr(request, "state", None), "principal", None) if request else None
    actor = _resolve_agent_name(request, payload.agent_name)
    proj = (payload.project_code or "_global").strip() or "_global"
    evaluate_pre_execution(
        PolicyRequest(
            operation="agents.capabilities.sync",
            capability="memory.write",
            project_code=None if proj == "_global" else proj,
            principal=principal,
            actor_attribution=actor,
        )
    )
    from core.database import db_connection
    norm_agent = payload.agent_name.strip().lower()[:64]
    with db_connection(register=False) as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO agent_native_capabilities (
                    agent_name, project_code, detected_via, skills, plugins, mcp_servers, snapshot_hash, updated_at
                ) VALUES (%s, %s, %s, %s::jsonb, %s::jsonb, %s::jsonb, %s, CURRENT_TIMESTAMP)
                ON CONFLICT (agent_name, project_code) DO UPDATE SET
                    detected_via  = EXCLUDED.detected_via,
                    skills        = EXCLUDED.skills,
                    plugins       = EXCLUDED.plugins,
                    mcp_servers   = EXCLUDED.mcp_servers,
                    snapshot_hash = EXCLUDED.snapshot_hash,
                    updated_at    = CURRENT_TIMESTAMP
                RETURNING updated_at;
                """,
                (
                    norm_agent,
                    proj,
                    payload.detected_via[:64],
                    json.dumps(payload.skills),
                    json.dumps(payload.plugins),
                    json.dumps(payload.mcp_servers),
                    payload.snapshot_hash[:64],
                ),
            )
            updated_at = cur.fetchone()[0]
        conn.commit()
    return {
        "status": "synced",
        "agent_name": norm_agent,
        "project_code": proj,
        "counts": {
            "skills": len(payload.skills),
            "plugins": len(payload.plugins),
            "mcp_servers": len(payload.mcp_servers),
        },
        "updated_at": str(updated_at),
    }


@router.get("/agents/capabilities/{agent_name}")
def api_get_agent_capabilities(agent_name: str, project_code: Optional[str] = None):
    """Membaca snapshot kapabilitas bawaan untuk satu agent aktif (tanpa lintas agent)."""
    from core.database import db_connection
    norm_agent = agent_name.strip().lower()[:64]
    proj = (project_code or "_global").strip() or "_global"
    with db_connection(register=False) as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT agent_name, project_code, detected_via, skills, plugins, mcp_servers, snapshot_hash, updated_at
                FROM agent_native_capabilities
                WHERE agent_name = %s AND project_code IN (%s, '_global')
                ORDER BY CASE WHEN project_code = %s THEN 0 ELSE 1 END
                LIMIT 1;
                """,
                (norm_agent, proj, proj),
            )
            row = cur.fetchone()
    if not row:
        return {
            "status": "not_synced",
            "agent_name": norm_agent,
            "project_code": proj,
            "skills": [],
            "plugins": [],
            "mcp_servers": [],
        }
    return {
        "status": "success",
        "agent_name": row[0],
        "project_code": row[1],
        "detected_via": row[2],
        "skills": row[3] or [],
        "plugins": row[4] or [],
        "mcp_servers": row[5] or [],
        "snapshot_hash": row[6],
        "updated_at": str(row[7]),
    }
