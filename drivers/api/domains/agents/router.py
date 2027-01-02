"""domains/agents/router.py — Skinny HTTP Router for Agents, Tasks, Locks & Capabilities."""
from __future__ import annotations

from typing import Any, Dict, List, Optional

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field

from core.config import settings
from core.database import db_connection
from core.identity import resolve_agent_name as _resolve_agent_name
from domains.agents.models import *  # noqa: F401, F403
from domains.agents.role_loader import get_role, load_roles
from domains.agents.service import (
    check_agent_health,
    check_all_agents_health,
    execute_agent_delegation,
    get_all_worker_agents,
    register_worker_agent,
)
from domains.agents.tasks_service import (
    acquire_file_locks,
    claim_next_task,
    claim_task,
    complete_task,
    create_task,
    get_agent_capabilities,
    get_task_project_code,
    handoff_task,
    list_file_locks,
    list_projects,
    list_tasks,
    record_project_agent,
    recover_task,
    release_file_locks,
    report_heartbeat,
    run_verifier_gate_packs,
    sync_agent_capabilities,
)
from kernel.policy import PolicyRequest, evaluate_pre_execution

router = APIRouter(tags=["Agents & Tasks"])

# Backward-compatible aliases
_run_verifier_gate_packs = run_verifier_gate_packs
_record_project_agent = record_project_agent


def _policy_check(request: Optional[Request], operation: str, capability: str, project_code: Optional[str]):
    principal = getattr(getattr(request, "state", None), "principal", None) if request else None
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


class AgentDelegatePayload(BaseModel):
    agent_id: str
    prompt: str
    project_code: Optional[str] = None
    complexity_score: Optional[int] = 1
    injected_model: Optional[str] = None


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


class TaskHandoffPayload(BaseModel):
    to_agent: str
    reason: Optional[str] = "Handoff to next stage"
    context_bundle: Optional[Dict[str, Any]] = None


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


class AgentCapabilitiesSyncPayload(BaseModel):
    agent_name: str = Field(..., min_length=1, max_length=64)
    project_code: Optional[str] = Field(default="_global", max_length=50)
    detected_via: str = Field(default="cli", max_length=64)
    skills: List[Dict[str, Any]] = Field(default_factory=list)
    plugins: List[Dict[str, Any]] = Field(default_factory=list)
    mcp_servers: List[Dict[str, Any]] = Field(default_factory=list)
    snapshot_hash: str = Field(default="", max_length=64)


@router.get("/agents")
def api_list_worker_agents():
    with db_connection(register=False) as conn:
        agents = get_all_worker_agents(conn)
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


@router.post("/agents/register")
def api_register_agent(data: AgentRegisterPayload, request: Request = None):
    _policy_check(request, "agents.register", "agents.delegate", None)
    with db_connection(register=False) as conn:
        res = register_worker_agent(conn, data.model_dump(), settings.LOCOMO_HOME)
    return {"status": "success", "agent": res}


@router.post("/agent/delegate")
async def api_delegate_task(data: AgentDelegatePayload, request: Request = None):
    _policy_check(request, "agents.delegate", "agents.delegate", data.project_code)
    with db_connection(register=False) as conn:
        return await execute_agent_delegation(
            conn,
            data.agent_id,
            data.prompt,
            data.project_code,
            locomo_home=settings.LOCOMO_HOME,
            complexity_score=data.complexity_score,
            injected_model=data.injected_model,
        )


@router.post("/tasks/create")
def api_create_task(data: TaskCreatePayload, request: Request = None):
    _policy_check(request, "tasks.create", "tasks.create", data.project_code)
    return create_task(data, settings.LOCOMO_HOME)


@router.post("/tasks/claim-next")
def api_claim_next_task(data: TaskClaimNextPayload, request: Request = None):
    project_code = data.project_code.strip()
    if not project_code:
        raise HTTPException(status_code=422, detail="project_code wajib diisi untuk isolasi proyek.")
    _policy_check(request, "tasks.claim-next", "tasks.claim", project_code)
    return claim_next_task(project_code, data.worker_id, data.worktree_path)


@router.post("/tasks/claim")
def api_claim_task(data: TaskClaimPayload, request: Request = None):
    p_code = get_task_project_code(data.task_id)
    if p_code is None:
        raise HTTPException(status_code=404, detail="Task tidak ditemukan.")
    _policy_check(request, "tasks.claim", "tasks.claim", p_code)
    return claim_task(data.task_id, data.worker_id, data.worktree_path)


@router.post("/tasks/heartbeat")
def api_report_heartbeat(data: TaskHeartbeatPayload, request: Request = None):
    return report_heartbeat(
        data.task_id,
        data.fencing_token,
        lambda p_code: _policy_check(request, "tasks.heartbeat", "tasks.claim", p_code),
    )


@router.post("/tasks/recover")
def api_recover_task(data: TaskRecoverPayload, request: Request = None):
    return recover_task(
        data.task_id,
        data.reason,
        lambda p_code: _policy_check(request, "tasks.recover", "tasks.recover", p_code),
    )


@router.post("/tasks/complete")
def api_complete_task(data: TaskCompletePayload, request: Request = None):
    return complete_task(
        data,
        lambda p_code: _policy_check(request, "tasks.complete", "tasks.complete", p_code),
    )


@router.get("/tasks")
def api_list_tasks(project_code: Optional[str] = None, status: Optional[str] = None):
    return list_tasks(project_code=project_code, status=status)


@router.post("/tasks/{task_id}/handoff")
def api_handoff_task(task_id: str, data: TaskHandoffPayload, request: Request = None):
    p_code = get_task_project_code(task_id)
    if p_code is None:
        raise HTTPException(status_code=404, detail=f"Task {task_id} tidak ditemukan.")
    _policy_check(request, "tasks.handoff", "tasks.claim", p_code)
    return handoff_task(task_id, data.to_agent, data.reason, data.context_bundle)


@router.post("/locks/acquire")
def api_acquire_locks(data: LockAcquirePayload, request: Request = None):
    _policy_check(request, "locks.acquire", "locks.acquire", data.project_code)
    return acquire_file_locks(data.files, data.agent_id, data.project_code, data.task_id, data.ttl_seconds or 300)


@router.post("/locks/release")
def api_release_locks(data: LockReleasePayload, request: Request = None):
    _policy_check(request, "locks.release", "locks.release", data.project_code.strip())
    return release_file_locks(data.files, data.agent_id, data.project_code.strip())


@router.get("/locks/active")
def api_list_active_locks(project_code: Optional[str] = None):
    return list_file_locks(project_code=project_code)


@router.get("/projects")
def api_list_projects():
    return list_projects()


@router.post("/agents/health")
async def api_check_agents_health(agent_id: Optional[str] = None, request: Request = None):
    _policy_check(request, "agents.health", "agents.delegate", None)
    with db_connection(register=False) as conn:
        if agent_id:
            return await check_agent_health(conn, agent_id, settings.LOCOMO_HOME)
        results = await check_all_agents_health(conn, settings.LOCOMO_HOME)
    return {"status": "success", "count": len(results), "health_reports": results}


@router.get("/agents/{agent_id}/health")
async def api_get_agent_health(agent_id: str):
    with db_connection(register=False) as conn:
        return await check_agent_health(conn, agent_id, settings.LOCOMO_HOME)


@router.post("/agents/capabilities/sync")
def api_sync_agent_capabilities(payload: AgentCapabilitiesSyncPayload, request: Request):
    proj = (payload.project_code or "_global").strip() or "_global"
    _policy_check(
        request,
        "agents.capabilities.sync",
        "memory.write",
        None if proj == "_global" else proj,
    )
    return sync_agent_capabilities(payload)


@router.get("/agents/capabilities/{agent_name}")
def api_get_agent_capabilities(agent_name: str, project_code: Optional[str] = None):
    return get_agent_capabilities(agent_name, project_code=project_code)
