"""domains/graph/router.py — REST API for Apache AGE Knowledge Graph & Hybrid GraphRAG."""
from __future__ import annotations

from typing import Optional
from fastapi import APIRouter, Request

from core.config import settings
from core.database import db_connection
from core.identity import resolve_agent_name as _resolve_agent_name
from domains.graph.models import GraphIngestSymbolsPayload, GraphQueryPayload, GraphSyncPayload
from domains.graph.service import (
    get_graph_status,
    get_symbol_impact,
    ingest_external_symbols_and_sync,
    query_hybrid_graph_rag,
    sync_project_full_to_age,
)
from kernel.policy import PolicyRequest, evaluate_pre_execution

router = APIRouter(prefix="/graph", tags=["Graph DB (Apache AGE)"])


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


@router.get("/status")
def api_graph_status(request: Request, project_code: Optional[str] = None):
    _policy_check(request, "graph.status", "memory.read", project_code)
    with db_connection(register=False) as conn:
        return get_graph_status(conn, project_code=project_code)


@router.post("/{project_code}/sync")
def api_graph_sync(project_code: str, data: GraphSyncPayload, request: Request):
    agent_name = _resolve_agent_name(request, data.agent_name)
    _policy_check(request, "graph.sync", "memory.write", project_code, agent_name=agent_name)
    with db_connection(register=False) as conn:
        return sync_project_full_to_age(
            conn=conn,
            project_code=project_code,
            locomo_home=settings.LOCOMO_HOME,
            include_hierarchy=data.include_hierarchy,
            include_ontology=data.include_ontology,
            include_memories=data.include_memories,
            force=data.force,
        )


@router.post("/{project_code}/ingest-symbols")
def api_graph_ingest_symbols(project_code: str, data: GraphIngestSymbolsPayload, request: Request):
    """Receive host-scanned repo-map + symbols.json (e.g. from Windows/external host) and sync to AGE."""
    agent_name = _resolve_agent_name(request, data.agent_name)
    _policy_check(request, "graph.sync", "memory.write", project_code, agent_name=agent_name)
    with db_connection(register=False) as conn:
        return ingest_external_symbols_and_sync(
            conn=conn,
            project_code=project_code,
            locomo_home=settings.LOCOMO_HOME,
            repo_map=data.repo_map,
            symbols=data.symbols,
            doc_sections=data.doc_sections,
            force=data.force,
        )


@router.post("/{project_code}/query")
def api_graph_query(project_code: str, data: GraphQueryPayload, request: Request):
    agent_name = _resolve_agent_name(request, data.agent_name)
    _policy_check(request, "graph.query", "memory.read", project_code, agent_name=agent_name)
    with db_connection(register=False) as conn:
        return query_hybrid_graph_rag(
            conn=conn,
            project_code=project_code,
            locomo_home=settings.LOCOMO_HOME,
            query=data.query,
            top_k=data.top_k,
            max_hops=data.max_hops,
            scope=data.scope,
            include_memories=data.include_memories,
        )


@router.get("/{project_code}/impact/{symbol_name}")
def api_graph_impact(project_code: str, symbol_name: str, request: Request, max_hops: int = 2):
    _policy_check(request, "graph.impact", "memory.read", project_code)
    with db_connection(register=False) as conn:
        return get_symbol_impact(
            conn=conn,
            project_code=project_code,
            locomo_home=settings.LOCOMO_HOME,
            symbol_name=symbol_name,
            max_hops=max_hops,
        )
