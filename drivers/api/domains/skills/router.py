"""domains/skills/router.py — Skinny HTTP Router for WikiSkills, Proactive Smart Brain & LLM Execution."""
from __future__ import annotations

from typing import Optional
from fastapi import APIRouter, Query, Request

from core.config import settings
from core.database import db_connection
from core.identity import resolve_agent_name as _resolve_agent_name
from domains.skills.brain import recommend_proactive_context
from domains.skills.models import (
    IngestPayload,
    ProactiveRecommendPayload,
    SkillCreatePayload,
    SkillExecutePayload,
    SkillRatePayload,
    SkillUpdatePayload,
)
from domains.skills.service import (
    create_skill,
    delete_skill,
    execute_llm_skill,
    get_skill_details,
    get_skill_project_scope,
    ingest_skills_from_library,
    list_skill_catalog,
    prune_missing_skills,
    rate_skill_execution,
    search_skills,
    update_skill,
    validate_skill_slug,
)
from kernel.policy import PolicyRequest, evaluate_pre_execution

router = APIRouter(prefix="/skills", tags=["WikiSkills"])


def _policy_check(
    request: Optional[Request],
    operation: str,
    capability: str,
    project_code: Optional[str],
    agent_name: Optional[str] = None,
):
    principal = getattr(getattr(request, "state", None), "principal", None) if request else None
    actor = _resolve_agent_name(request, agent_name) if request else (agent_name or "unknown-agent")
    return evaluate_pre_execution(
        PolicyRequest(
            operation=operation,
            capability=capability,
            project_code=project_code,
            principal=principal,
            actor_attribution=actor,
        )
    )


@router.post("")
def api_create_skill(payload: SkillCreatePayload, request: Request):
    actor = _resolve_agent_name(request, payload.agent_name)
    _policy_check(request, "skills.create", "memory.write", payload.project_code, agent_name=actor)
    with db_connection() as conn:
        return create_skill(conn, payload.model_dump(), actor=actor, locomo_home=settings.LOCOMO_HOME)


@router.post("/ingest")
def api_ingest_skills(payload: IngestPayload, request: Request):
    _policy_check(request, "skills.ingest", "memory.write", None)
    res = ingest_skills_from_library(
        library_path=payload.library_path,
        db_url=settings.DB_URL,
        force_reindex=payload.force_reindex,
    )
    if payload.prune_missing and payload.library_path:
        with db_connection(register=False) as conn:
            res["pruned"] = prune_missing_skills(conn, payload.library_path)
    return res


@router.get("/search")
def api_search_skills(
    q: str = Query(..., description="Query pencarian semantik (niat developer / error)"),
    limit: int = Query(3, ge=1, le=10),
    category: Optional[str] = None,
    project_code: Optional[str] = None,
    skill_type: Optional[str] = None,
    threshold: float = Query(0.38, description="Batas minimum cosine similarity"),
):
    with db_connection() as conn:
        return search_skills(
            conn=conn,
            q=q,
            limit=limit,
            category=category,
            project_code=project_code,
            skill_type=skill_type,
            threshold=threshold,
        )


@router.post("/recommend")
def api_recommend_proactive_skills(payload: ProactiveRecommendPayload, request: Request):
    actor = _resolve_agent_name(request, payload.agent_name)
    _policy_check(request, "skills.recommend", "memory.read", payload.project_code, agent_name=actor)
    with db_connection() as conn:
        return recommend_proactive_context(
            conn=conn,
            project_code=payload.project_code,
            intent_text=payload.intent,
            locomo_home=settings.LOCOMO_HOME,
            top_skills=payload.top_skills,
            threshold=payload.threshold,
            include_ontology=payload.include_ontology,
            include_excerpt=payload.include_excerpt,
            tech_stack=payload.tech_stack,
            active_agent=payload.active_agent or (actor if actor != "unknown-agent" else None),
        )


@router.get("/catalog/all")
def api_list_skill_catalog(
    category: Optional[str] = None,
    project_code: Optional[str] = None,
    include_inactive: bool = False,
):
    with db_connection(register=False) as conn:
        return list_skill_catalog(
            conn=conn,
            category=category,
            project_code=project_code,
            include_inactive=include_inactive,
        )


@router.get("/{slug}")
def api_get_skill_details(slug: str, project_code: Optional[str] = None):
    with db_connection(register=False) as conn:
        return get_skill_details(conn, slug, project_code=project_code)


@router.put("/{slug}")
def api_update_skill(slug: str, payload: SkillUpdatePayload, request: Request):
    actor = _resolve_agent_name(request, payload.agent_name)
    safe_slug = validate_skill_slug(slug)
    patch = payload.model_dump(exclude_unset=True)
    with db_connection() as conn:
        scope_proj = payload.project_code if payload.project_code is not None else get_skill_project_scope(conn, safe_slug)
        _policy_check(request, "skills.update", "memory.write", scope_proj, agent_name=actor)
        return update_skill(conn, safe_slug, patch, actor=actor, locomo_home=settings.LOCOMO_HOME)


@router.delete("/{slug}")
def api_delete_skill(
    slug: str,
    request: Request,
    remove_disk_file: bool = Query(default=False, description="Hapus juga folder skills/library/<slug>"),
):
    safe_slug = validate_skill_slug(slug)
    with db_connection(register=False) as conn:
        scope_proj = get_skill_project_scope(conn, safe_slug)
        _policy_check(request, "skills.delete", "memory.write", scope_proj)
        return delete_skill(conn, safe_slug, locomo_home=settings.LOCOMO_HOME, remove_disk_file=remove_disk_file)


@router.post("/{slug}/rate")
def api_rate_skill_execution(slug: str, payload: SkillRatePayload, request: Request):
    actor = _resolve_agent_name(request, payload.agent_name or payload.executed_by)
    _policy_check(request, "skills.rate", "memory.write", payload.project_code, agent_name=actor)
    with db_connection(register=False) as conn:
        return rate_skill_execution(conn, slug, payload, actor=actor)


@router.post("/{slug}/execute")
def api_execute_llm_skill(slug: str, payload: SkillExecutePayload, request: Request):
    actor = _resolve_agent_name(request, payload.agent_name)
    _policy_check(request, "skills.execute", "memory.write", payload.project_code, agent_name=actor)
    with db_connection() as conn:
        return execute_llm_skill(
            conn=conn,
            slug=slug,
            payload=payload,
            actor=actor,
            locomo_home=settings.LOCOMO_HOME,
            recommend_fn=recommend_proactive_context,
        )
