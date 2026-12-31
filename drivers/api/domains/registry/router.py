"""FastAPI Router for Universal Service & MCP Registry + Federation (v12.5.0 / AD-018)."""

from __future__ import annotations

from typing import Optional
from fastapi import APIRouter, HTTPException, Query, Request

from core.audit_chain import list_audit_events, verify_audit_chain
from core.policy import PolicyViolation
from kernel.policy import PolicyRequest, evaluate_pre_execution
from domains.registry.federation import invoke_federated_tool
from domains.registry.models import (
    BindingUpsertPayload,
    ServiceApprovePayload,
    ServiceRegisterPayload,
    ServiceUpdatePayload,
    ToolDiscoverPayload,
    ToolInvokePayload,
)
from domains.registry.service import (
    approve_service,
    delete_service,
    discover_tools,
    fetch_and_sync_manifest,
    get_service_by_slug,
    list_bindings,
    list_cached_tools,
    list_services,
    probe_and_record_health,
    register_service,
    update_service,
    upsert_binding,
)

router = APIRouter(prefix="/registry", tags=["OS Service & MCP Registry"])


def _actor(request: Optional[Request], explicit: Optional[str] = None) -> str:
    if explicit:
        return explicit
    if request is not None:
        return request.headers.get("X-Agent-Name") or "api-client"
    return "mcp-client"


def _policy_check(request: Optional[Request], operation: str, capability: str, project_code: Optional[str], explicit_actor: Optional[str] = None):
    principal = getattr(getattr(request, "state", None), "principal", None)
    return evaluate_pre_execution(
        PolicyRequest(
            operation=operation,
            capability=capability,
            project_code=project_code,
            principal=principal,
            actor_attribution=_actor(request, explicit_actor),
        )
    )


@router.get("/services")
def api_list_services(
    service_kind: Optional[str] = Query(default=None),
    status: Optional[str] = Query(default=None),
):
    items = list_services(service_kind=service_kind, status=status)
    return {"status": "success", "count": len(items), "services": items}


@router.post("/services")
def api_register_service(data: ServiceRegisterPayload, request: Request):
    _policy_check(request, "registry.register", "system.admin", None)
    try:
        svc = register_service(data.model_dump(), actor=_actor(request))
        return {"status": "success", "service": svc}
    except PolicyViolation as pv:
        raise HTTPException(status_code=400, detail={"code": pv.code, "message": pv.message}) from pv
    except Exception as exc:
        if "unique" in str(exc).lower():
            raise HTTPException(status_code=409, detail="service_id atau slug sudah terdaftar.") from exc
        raise HTTPException(status_code=500, detail=f"Gagal mendaftarkan service: {type(exc).__name__}") from exc


@router.get("/services/{slug}")
def api_get_service(slug: str):
    svc = get_service_by_slug(slug)
    if not svc:
        raise HTTPException(status_code=404, detail="Service tidak ditemukan.")
    svc["tools"] = list_cached_tools(slug)
    svc["bindings"] = list_bindings(slug=slug)
    return {"status": "success", "service": svc}


@router.put("/services/{slug}")
def api_update_service(slug: str, data: ServiceUpdatePayload, request: Request):
    _policy_check(request, "registry.update", "system.admin", None)
    try:
        updated = update_service(slug, data.model_dump(exclude_unset=True), actor=_actor(request))
    except PolicyViolation as pv:
        raise HTTPException(status_code=400, detail={"code": pv.code, "message": pv.message}) from pv
    if not updated:
        raise HTTPException(status_code=404, detail="Service tidak ditemukan.")
    return {"status": "success", "service": updated}


@router.delete("/services/{slug}")
def api_delete_service(slug: str, request: Request):
    _policy_check(request, "registry.delete", "system.admin", None)
    if not delete_service(slug, actor=_actor(request)):
        raise HTTPException(status_code=404, detail="Service tidak ditemukan.")
    return {"status": "success", "deleted": slug}


@router.post("/services/{slug}/sync")
def api_sync_service(slug: str, request: Request):
    try:
        res = fetch_and_sync_manifest(slug, actor=_actor(request))
        return res
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except PolicyViolation as pv:
        raise HTTPException(status_code=400, detail={"code": pv.code, "message": pv.message}) from pv
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"Gagal sync manifest dari '{slug}': {type(exc).__name__}") from exc


@router.post("/services/{slug}/approve")
def api_approve_service(slug: str, data: ServiceApprovePayload, request: Request):
    _policy_check(request, "registry.approve", "system.admin", None)
    updated = approve_service(
        slug,
        approve_pending_schema=data.approve_pending_schema,
        activate=data.activate,
        expose_mode=data.expose_mode,
        actor=_actor(request),
    )
    if not updated:
        raise HTTPException(status_code=404, detail="Service tidak ditemukan.")
    return {"status": "success", "service": updated}


@router.post("/services/{slug}/health")
def api_probe_service_health(slug: str):
    try:
        return probe_and_record_health(slug)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.post("/services/{slug}/bindings")
def api_upsert_binding(slug: str, data: BindingUpsertPayload, request: Request):
    _policy_check(request, "registry.binding_upsert", "system.admin", None)
    try:
        binding = upsert_binding(slug, data.model_dump(), actor=_actor(request))
        return {"status": "success", "binding": binding}
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.get("/bindings")
def api_list_bindings(slug: Optional[str] = None, project_code: Optional[str] = None):
    items = list_bindings(slug=slug, project_code=project_code)
    return {"status": "success", "count": len(items), "bindings": items}


@router.get("/tools")
def api_list_cached_tools(slug: Optional[str] = None):
    items = list_cached_tools(slug=slug)
    return {"status": "success", "count": len(items), "tools": items}


@router.post("/tools/discover")
def api_discover_tools(data: ToolDiscoverPayload):
    return discover_tools(
        query=data.query,
        project_code=data.project_code,
        service_slug=data.service_slug,
        top_k=data.top_k,
    )


@router.post("/tools/invoke")
def api_invoke_tool(data: ToolInvokePayload, request: Request):
    _policy_check(request, "registry.invoke", "registry.invoke", data.project_code, data.agent_name)
    return invoke_federated_tool(
        qualified_tool=data.qualified_tool,
        arguments=data.arguments,
        project_code=data.project_code,
        actor_harness=_actor(request, data.agent_name),
    )


@router.get("/audit")
def api_list_audit(
    limit: int = Query(default=50, ge=1, le=500),
    project_code: Optional[str] = None,
    action_prefix: Optional[str] = None,
):
    items = list_audit_events(limit=limit, project_code=project_code, action_prefix=action_prefix)
    return {"status": "success", "count": len(items), "events": items}


@router.get("/audit/verify")
def api_verify_audit(limit: int = Query(default=1000, ge=1, le=10000)):
    return verify_audit_chain(limit=limit)
