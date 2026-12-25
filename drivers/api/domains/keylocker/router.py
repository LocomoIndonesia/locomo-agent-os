"""Internal Zero-Exposure Bridge from locomo.agent to locomo.keylocker (AD-017)."""

from __future__ import annotations

import os
from typing import Any, Dict, Optional

import requests
from fastapi import APIRouter, HTTPException

from core.config import settings
from core.dlp import scrub_dlp_text
from domains.keylocker.models import (
    KeyLockerDeployPayload,
    KeyLockerGitRemotePayload,
    KeyLockerHttpProxyPayload,
    KeyLockerListRefsPayload,
    KeyLockerManageLeasePayload,
    KeyLockerSSHCertPayload,
    KeyLockerSSHExecPayload,
    KeyLockerSSHSessionPayload,
)

router = APIRouter(prefix="/keylocker", tags=["KeyLocker Security Plane"])


def _resolve_token(explicit_token: Optional[str]) -> str:
    tok = (explicit_token or os.getenv("KEYLOCKER_TOKEN") or "").strip()
    if not tok:
        raise HTTPException(
            status_code=401,
            detail="Missing keylocker_token (provide a scoped Agent Capability Token issued in http://locomo-keylocker.localhost).",
        )
    return tok


def _forward(
    method: str,
    path: str,
    token: str,
    json_body: Optional[Dict[str, Any]] = None,
    params: Optional[Dict[str, Any]] = None,
    timeout: int = 60,
) -> Dict[str, Any]:
    url = f"{settings.KEYLOCKER_URL.rstrip('/')}{path}"
    try:
        resp = requests.request(
            method=method,
            url=url,
            headers={"Authorization": f"Bearer {token}", "Accept": "application/json"},
            json=json_body,
            params=params,
            timeout=timeout,
        )
    except requests.RequestException as exc:
        return {
            "status": "error",
            "error": f"locomo.keylocker unreachable at {settings.KEYLOCKER_URL}: {type(exc).__name__}",
        }

    try:
        data = resp.json()
    except Exception:
        data = {"detail": scrub_dlp_text(resp.text[:500])}

    if resp.status_code >= 400:
        return {
            "status": "error",
            "http_status": resp.status_code,
            "detail": scrub_dlp_text(str(data.get("detail", data))),
        }
    return data if isinstance(data, dict) else {"status": "ok", "data": data}


@router.get("/health")
def api_keylocker_health() -> Dict[str, Any]:
    """Check connectivity & lock status of the sibling locomo.keylocker security plane."""
    url = f"{settings.KEYLOCKER_URL.rstrip('/')}/health"
    try:
        resp = requests.get(url, timeout=5)
        return {"bridge": "ok", "keylocker_url": settings.KEYLOCKER_URL, "keylocker": resp.json()}
    except Exception as exc:
        return {
            "bridge": "degraded",
            "keylocker_url": settings.KEYLOCKER_URL,
            "error": type(exc).__name__,
        }


@router.post("/refs")
def api_keylocker_list_refs(data: KeyLockerListRefsPayload) -> Dict[str, Any]:
    tok = _resolve_token(data.keylocker_token)
    params = {"project_code": data.project_code} if data.project_code else None
    return _forward("GET", "/v1/secrets/metadata", tok, params=params, timeout=15)


@router.post("/ssh/session")
def api_keylocker_ssh_session(data: KeyLockerSSHSessionPayload) -> Dict[str, Any]:
    tok = _resolve_token(data.keylocker_token)
    return _forward(
        "POST",
        "/v1/ssh/sessions/request",
        tok,
        json_body={
            "target_handle": data.target_handle,
            "policy_profile": data.policy_profile,
            "ttl_minutes": data.ttl_minutes,
            "reason": data.reason,
        },
        timeout=20,
    )


@router.post("/ssh/exec")
def api_keylocker_ssh_exec(data: KeyLockerSSHExecPayload) -> Dict[str, Any]:
    tok = _resolve_token(data.keylocker_token)
    return _forward(
        "POST",
        "/v1/ssh/exec",
        tok,
        json_body={
            "session_id": data.session_id,
            "command": data.command,
            "timeout_seconds": data.timeout_seconds,
        },
        timeout=min(190, data.timeout_seconds + 15),
    )


@router.post("/ssh/cert")
def api_keylocker_request_ssh_cert(data: KeyLockerSSHCertPayload) -> Dict[str, Any]:
    tok = _resolve_token(data.keylocker_token)
    res = _forward(
        "POST",
        "/v1/ssh/certificates/issue",
        tok,
        json_body={
            "ca_name": data.ca_name,
            "target_handle": data.target_handle,
            "principal": data.principal,
            "ttl_seconds": data.ttl_seconds,
        },
        timeout=20,
    )
    # Zero-Exposure Guard: NEVER leak an ephemeral SSH private key into LLM context via MCP!
    if isinstance(res, dict) and "ephemeral_private_key" in res:
        res.pop("ephemeral_private_key", None)
        res["private_key_redacted"] = True
        res["note"] = (
            "Ephemeral private key omitted from MCP response to protect LLM context. "
            "Use host CLI `lkl cert` to materialize OpenSSH certs directly to local 0600 storage."
        )
    return res


@router.post("/deploy")
def api_keylocker_deploy_artifact(data: KeyLockerDeployPayload) -> Dict[str, Any]:
    tok = _resolve_token(data.keylocker_token)
    return _forward(
        "POST",
        "/v1/deployments/execute",
        tok,
        json_body={
            "artifact_id": data.artifact_id,
            "target_handle": data.target_handle,
            "remote_target_dir": data.remote_target_dir,
            "strategy": data.strategy,
            "inject_secret_files": data.inject_secret_files,
            "post_deploy_commands": data.post_deploy_commands,
            "dry_run": data.dry_run,
        },
        timeout=180,
    )


@router.post("/http")
def api_keylocker_http_proxy(data: KeyLockerHttpProxyPayload) -> Dict[str, Any]:
    tok = _resolve_token(data.keylocker_token)
    return _forward(
        "POST",
        "/v1/gateways/http",
        tok,
        json_body={
            "secret_handle": data.secret_handle,
            "url": data.url,
            "method": data.method,
            "secret_field": data.secret_field,
            "auth_scheme": data.auth_scheme,
            "auth_header_name": data.auth_header_name,
            "headers": data.headers,
            "json_body": data.json_body,
        },
        timeout=60,
    )


@router.post("/git")
def api_keylocker_git_remote(data: KeyLockerGitRemotePayload) -> Dict[str, Any]:
    tok = _resolve_token(data.keylocker_token)
    return _forward(
        "POST",
        "/v1/gateways/git",
        tok,
        json_body={
            "secret_handle": data.secret_handle,
            "repo_url": data.repo_url,
            "action": data.action,
            "ref": data.ref,
        },
        timeout=45,
    )


@router.post("/lease")
def api_keylocker_manage_lease(data: KeyLockerManageLeasePayload) -> Dict[str, Any]:
    tok = _resolve_token(data.keylocker_token)
    if data.action == "revoke":
        if not data.lease_id:
            raise HTTPException(status_code=400, detail="lease_id is required for action='revoke'.")
        return _forward("POST", f"/v1/leases/{data.lease_id}/revoke", tok, timeout=15)
    if not data.handle:
        raise HTTPException(status_code=400, detail="handle is required for action='create'.")
    return _forward(
        "POST",
        "/v1/leases/file",
        tok,
        json_body={
            "handle": data.handle,
            "filename": data.filename,
            "ttl_seconds": data.ttl_seconds,
        },
        timeout=20,
    )
