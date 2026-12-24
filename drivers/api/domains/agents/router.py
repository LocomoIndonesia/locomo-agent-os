from domains.agents.models import *
from fastapi import APIRouter, HTTPException, Request, Header
from pydantic import BaseModel
from typing import List, Optional, Dict, Any
from datetime import datetime
import json
import psycopg2
from core.config import settings
from core.database import get_db_connection
from domains.agents.service import (
    init_worker_agents_registry, get_all_worker_agents, register_worker_agent,
    execute_agent_delegation, check_agent_health, check_all_agents_health,
    select_agent_for_task, resolve_model_for_task
)
from domains.agents.file_locks import acquire_locks, release_locks, transfer_locks, list_active_locks, renew_locks_for_task

router = APIRouter(tags=["Agents & Tasks"])

@router.get("/agents")
def api_list_worker_agents():
    conn = get_db_connection()
    agents = get_all_worker_agents(conn)
    conn.close()
    return {"status": "success", "count": len(agents), "agents": agents}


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


class TaskClaimPayload(BaseModel):
    task_id: str
    worker_id: str


class TaskHeartbeatPayload(BaseModel):
    task_id: str


class TaskCompletePayload(BaseModel):
    task_id: str
    status: Optional[str] = "COMPLETED"
    result_summary: Optional[str] = None


@router.post("/tasks/create")
def api_create_task(data: TaskCreatePayload):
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

    cur.execute("""
        INSERT INTO task_registry
            (project_code, label, status, worker_id, worker_kind, complexity_score, required_capabilities, fallback_chain)
        VALUES (%s, %s, 'PENDING', %s, 'cli', %s, %s, %s)
        RETURNING task_id, project_code, label, status, worker_id, complexity_score, required_capabilities, fallback_chain, created_at;
    """, (
        data.project_code, data.label, assigned_agent, data.complexity_score or 1,
        Json(data.required_capabilities or []), Json(fallback_chain)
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
            "complexity_score": row[5],
            "required_capabilities": row[6],
            "fallback_chain": row[7],
            "assigned_model": assigned_model,
            "created_at": str(row[8])
        }
    }


@router.post("/tasks/claim")
def api_claim_task(data: TaskClaimPayload):
    conn = get_db_connection()
    cur = conn.cursor()
    cur.execute("""
        UPDATE task_registry
        SET status = 'IN_PROGRESS',
            worker_id = %s,
            last_heartbeat = NOW()
        WHERE task_id = %s AND status IN ('PENDING', 'STALE')
        RETURNING task_id, project_code, label, status, worker_id, last_heartbeat;
    """, (data.worker_id, data.task_id))
    row = cur.fetchone()
    conn.commit()
    cur.close()
    conn.close()
    if not row:
        raise HTTPException(status_code=409, detail="Task tidak dapat di-claim (mungkin sudah diambil atau selesai).")
    return {
        "status": "success",
        "task_id": str(row[0]),
        "project_code": row[1],
        "label": row[2],
        "status": row[3],
        "worker_id": row[4],
        "last_heartbeat": str(row[5])
    }


@router.post("/tasks/heartbeat")
def api_report_heartbeat(data: TaskHeartbeatPayload):
    conn = get_db_connection()
    cur = conn.cursor()
    cur.execute("""
        UPDATE task_registry
        SET last_heartbeat = NOW()
        WHERE task_id = %s AND status = 'IN_PROGRESS'
        RETURNING task_id, last_heartbeat;
    """, (data.task_id,))
    row = cur.fetchone()
    conn.commit()
    cur.close()

    # Perbarui masa sewa file locks yang dipegang task ini
    renewed_locks = renew_locks_for_task(conn, data.task_id)

    conn.close()
    if not row:
        raise HTTPException(status_code=404, detail="Task tidak ditemukan atau tidak sedang IN_PROGRESS.")
    return {"status": "success", "task_id": str(row[0]), "last_heartbeat": str(row[1]), "renewed_locks": renewed_locks}


@router.post("/tasks/complete")
def api_complete_task(data: TaskCompletePayload):
    conn = get_db_connection()
    cur = conn.cursor()
    cur.execute("""
        UPDATE task_registry
        SET status = %s,
            completed_at = NOW()
        WHERE task_id = %s
        RETURNING task_id, project_code, label, status, completed_at;
    """, (data.status or "COMPLETED", data.task_id))
    row = cur.fetchone()
    conn.commit()
    cur.close()
    conn.close()
    if not row:
        raise HTTPException(status_code=404, detail="Task tidak ditemukan.")

    if data.result_summary and row[1]:
        try:
            append_changelog(LogPayload(
                project_code=row[1],
                message=f"[Task Completed: {row[2]}] {data.result_summary}"
            ))
        except Exception:
            pass

    return {
        "status": "success",
        "task_id": str(row[0]),
        "project_code": row[1],
        "label": row[2],
        "status": row[3],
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

        # Transfer file locks yang terikat ke task ini ke agen baru
        transferred_locks = transfer_locks(conn, old_worker, data.to_agent, task_id)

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
    agent_id: str
    files: Optional[List[str]] = None


@router.post("/locks/acquire")
def api_acquire_locks(data: LockAcquirePayload):
    """Mengunci berkas untuk mencegah konflik edit simultan antar-agen (Zero Race Condition)."""
    conn = get_db_connection()
    try:
        res = acquire_locks(conn, data.files, data.agent_id, data.project_code, data.task_id, data.ttl_seconds or 300)
        if res.get("status") == "conflict":
            raise HTTPException(status_code=409, detail=res)
        return res
    finally:
        conn.close()


@router.post("/locks/release")
def api_release_locks(data: LockReleasePayload):
    """Melepaskan kunci berkas yang dipegang oleh seorang agen."""
    conn = get_db_connection()
    try:
        return release_locks(conn, data.files, data.agent_id)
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
    cur.execute("SELECT project_code, project_name, wsl_path, windows_path, description, created_at FROM os_projects ORDER BY project_code ASC")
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
            "created_at": str(r[5]) if r[5] else ""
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
        print(f"[Record Agent Error] {e}")


# ── Pilar 1: Project Init & Auto-Folder Generation ─────────────────────────────
class ProjectInit(BaseModel):
    project_code:  str
