"""Zero-Trust MCP Federation Proxy (Locomo Agent OS v12.5.0 / AD-018).

Pipeline for every federated call:
  1. Resolve tool & parent service (must be ACTIVE, never QUARANTINED/DISABLED)
  2. Enforce project-to-service binding & tool allowlist/denylist
  3. Enforce service-level security_policy & sliding-window rate limit
  4. Resolve runtime auth header from `env:` or `file:` (0600) — zero DB secrets
  5. Forward JSON-RPC 2.0 `tools/call` to upstream `/mcp`
  6. Scrub remote response with fail-closed DLP (`core.dlp.scrub_dlp_text`)
  7. Record hash-chained audit event (`os_audit_chain`)
"""

from __future__ import annotations

import json
import logging
import os
import stat
import time
import uuid
from typing import Any, Optional

import httpx

from core.audit_chain import record_audit_event
from core.database import get_db_connection
from core.dlp import scrub_dlp_text
from kernel.policy import (
    PolicyViolation,
    assert_resolved_host_safe,
    check_service_security_policy,
    check_tool_permission,
    rate_limiter,
    validate_auth_header,
    validate_endpoint_path,
)

logger = logging.getLogger(__name__)
MAX_UPSTREAM_RESPONSE_BYTES = 2 * 1024 * 1024  # 2 MiB safety cap
_ALLOWED_SECRET_FILE_DIRS = tuple(
    p.strip().rstrip("/")
    for p in os.getenv("LOCOMO_SECRET_FILE_DIRS", "/run/secrets,/etc/locomo").split(",")
    if p.strip()
)


def _resolve_auth_headers(service: dict[str, Any]) -> dict[str, str]:
    """Resolve auth header strictly at runtime from env var or 0600 non-symlink file."""
    mode = service.get("auth_mode") or "none"
    if mode == "none":
        return {}
    ref = (service.get("auth_ref") or "").strip()
    header_name, prefix = validate_auth_header(service.get("auth_header"), service.get("auth_prefix"))

    secret_val = ""
    if mode in ("bearer_env_ref", "header_env_ref"):
        if not ref.startswith("env:"):
            raise PolicyViolation("INVALID_ENV_REF", "auth_ref harus diawali 'env:'.")
        var_name = ref[4:]
        secret_val = os.getenv(var_name, "").strip()
        if not secret_val:
            raise PolicyViolation(
                "AUTH_ENV_MISSING",
                f"Environment variable '{var_name}' belum diset di runtime Gateway.",
            )
    elif mode == "file_0600_ref":
        if not ref.startswith("file:"):
            raise PolicyViolation("INVALID_FILE_REF", "auth_ref harus diawali 'file:'.")
        fpath = os.path.normpath(ref[5:])
        if not any(fpath.startswith(d + "/") for d in _ALLOWED_SECRET_FILE_DIRS):
            raise PolicyViolation(
                "AUTH_FILE_DIR_FORBIDDEN",
                f"File auth harus berada di direktori aman yang diizinkan: {_ALLOWED_SECRET_FILE_DIRS}",
            )
        try:
            lst = os.lstat(fpath)
        except OSError as exc:
            raise PolicyViolation("AUTH_FILE_MISSING", f"File auth '{fpath}' tidak ditemukan.") from exc
        if stat.S_ISLNK(lst.st_mode) or not stat.S_ISREG(lst.st_mode):
            raise PolicyViolation("AUTH_FILE_SYMLINK_FORBIDDEN", "Symlink atau file non-reguler ditolak untuk file_0600_ref.")
        if lst.st_mode & (stat.S_IRWXG | stat.S_IRWXO):
            raise PolicyViolation(
                "AUTH_FILE_PERMISSIONS_TOO_OPEN",
                f"File auth '{fpath}' wajib memiliki permission ketat 0600.",
            )
        flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0)
        fd = os.open(fpath, flags)
        try:
            with os.fdopen(fd, "r", encoding="utf-8") as fh:
                secret_val = fh.read(4096).strip()
        except Exception:
            raise
        if not secret_val:
            raise PolicyViolation("AUTH_FILE_EMPTY", f"File auth '{fpath}' kosong.")
    else:
        raise PolicyViolation("AUTH_MODE_NOT_IMPLEMENTED", f"auth_mode '{mode}' belum didukung untuk eksekusi.")

    return {header_name: f"{prefix}{secret_val}"}


def _lookup_federated_target(qualified_tool: str) -> Optional[tuple[dict[str, Any], str]]:
    """Find (service_dict, original_tool_name) for a qualified tool name."""
    conn = get_db_connection(register=False)
    try:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT s.id, s.service_id, s.slug, s.status, s.base_url, s.mcp_endpoint,
                       s.timeout_ms, s.auth_mode, s.auth_header, s.auth_prefix, s.auth_ref,
                       s.security_policy, s.expose_mode, t.original_tool_name, t.is_enabled, t.input_schema
                FROM os_service_tools_cache t
                JOIN os_service_registry s ON s.id = t.service_id
                WHERE t.qualified_tool_name = %s;
                """,
                (qualified_tool,),
            )
            r = cur.fetchone()
            if not r:
                return None
            svc = {
                "id": str(r[0]),
                "service_id": r[1],
                "slug": r[2],
                "status": r[3],
                "base_url": r[4],
                "mcp_endpoint": r[5] or "/mcp",
                "timeout_ms": int(r[6] or 30000),
                "auth_mode": r[7],
                "auth_header": r[8],
                "auth_prefix": r[9],
                "auth_ref": r[10],
                "security_policy": r[11] if isinstance(r[11], dict) else {},
                "expose_mode": r[12],
                "tool_enabled": bool(r[14]),
                "input_schema": r[15] if isinstance(r[15], dict) else {},
            }
            return svc, str(r[13])
    finally:
        conn.close()


def _resolve_project_binding(service_uuid: str, project_code: Optional[str]) -> Optional[dict[str, Any]]:
    """Return project-specific binding if present, else global '*' binding."""
    conn = get_db_connection(register=False)
    try:
        with conn.cursor() as cur:
            if project_code:
                cur.execute(
                    """
                    SELECT project_code, allowed_tools, denied_tools, rate_limit_per_min, is_enabled
                    FROM os_project_service_bindings
                    WHERE service_id = %s AND project_code IN (%s, '*')
                    ORDER BY CASE WHEN project_code = %s THEN 0 ELSE 1 END
                    LIMIT 1;
                    """,
                    (service_uuid, project_code, project_code),
                )
            else:
                cur.execute(
                    """
                    SELECT project_code, allowed_tools, denied_tools, rate_limit_per_min, is_enabled
                    FROM os_project_service_bindings
                    WHERE service_id = %s AND project_code = '*'
                    LIMIT 1;
                    """,
                    (service_uuid,),
                )
            r = cur.fetchone()
            if not r:
                return None
            return {
                "project_code": r[0],
                "allowed_tools": r[1] if isinstance(r[1], list) else [],
                "denied_tools": r[2] if isinstance(r[2], list) else [],
                "rate_limit_per_min": int(r[3] or 60),
                "is_enabled": bool(r[4]),
            }
    finally:
        conn.close()


def invoke_federated_tool(
    qualified_tool: str,
    arguments: dict[str, Any],
    project_code: Optional[str] = None,
    actor_harness: str = "unknown-agent",
    trace_id: Optional[str] = None,
) -> dict[str, Any]:
    """Invoke a registered federated MCP tool synchronously with full policy & DLP gates."""
    tid = trace_id or uuid.uuid4().hex
    t0 = time.perf_counter()

    found = _lookup_federated_target(qualified_tool)
    if not found:
        record_audit_event(
            action="registry.invoke",
            decision="deny",
            actor_harness=actor_harness,
            project_code=project_code,
            target_ref=qualified_tool,
            metadata={"reason": "tool_not_found"},
            trace_id=tid,
        )
        return {"status": "error", "code": "TOOL_NOT_FOUND", "detail": f"Federated tool '{qualified_tool}' tidak ditemukan."}

    svc, orig_tool = found
    try:
        if svc["status"] != "ACTIVE":
            raise PolicyViolation(
                f"SERVICE_{svc['status']}",
                f"Service '{svc['slug']}' berstatus '{svc['status']}' (harus ACTIVE).",
            )
        if not svc["tool_enabled"] or svc["expose_mode"] == "disabled":
            raise PolicyViolation("TOOL_DISABLED", f"Tool '{qualified_tool}' sedang dinonaktifkan.")

        check_service_security_policy(svc["security_policy"], orig_tool, qualified_tool)

        binding = _resolve_project_binding(svc["id"], project_code)
        if not binding or not binding["is_enabled"]:
            raise PolicyViolation(
                "BINDING_REQUIRED",
                f"Project '{project_code or '*'}' belum memiliki binding aktif ke service '{svc['slug']}'.",
            )
        check_tool_permission(orig_tool, qualified_tool, binding["allowed_tools"], binding["denied_tools"])

        rl_key = f"{project_code or '*'}:{svc['slug']}"
        if not rate_limiter.allow(rl_key, binding["rate_limit_per_min"]):
            raise PolicyViolation(
                "RATE_LIMIT_EXCEEDED",
                f"Rate limit ({binding['rate_limit_per_min']}/menit) tercapai untuk '{rl_key}'.",
            )

        headers = {"Content-Type": "application/json", "Accept": "application/json"}
        headers.update(_resolve_auth_headers(svc))

        ep = validate_endpoint_path(svc["mcp_endpoint"], "mcp_endpoint")
        upstream_url = f"{svc['base_url'].rstrip('/')}{ep}"
        assert_resolved_host_safe(upstream_url)

        # Strip kernel routing meta-keys (`project_code`, `agent_name`) if not declared in upstream schema.
        declared_props = set((svc.get("input_schema") or {}).get("properties", {}).keys())
        upstream_args = dict(arguments or {})
        for meta_key in ("project_code", "agent_name"):
            if meta_key in upstream_args and meta_key not in declared_props:
                upstream_args.pop(meta_key, None)

        rpc_body = {
            "jsonrpc": "2.0",
            "id": tid,
            "method": "tools/call",
            "params": {"name": orig_tool, "arguments": upstream_args},
        }
        with httpx.Client(timeout=svc["timeout_ms"] / 1000.0, follow_redirects=False) as client:
            resp = client.post(upstream_url, headers=headers, json=rpc_body)

        dur_ms = int((time.perf_counter() - t0) * 1000)
        if 300 <= resp.status_code < 400:
            raise PolicyViolation("REDIRECT_BLOCKED", f"Upstream redirect HTTP {resp.status_code} diblokir.")
        if len(resp.content) > MAX_UPSTREAM_RESPONSE_BYTES:
            raise PolicyViolation("UPSTREAM_RESPONSE_TOO_LARGE", "Response upstream melebihi batas 2 MiB.")
        if resp.status_code >= 400:
            safe_err = scrub_dlp_text(resp.text)[:500]
            record_audit_event(
                action="registry.invoke",
                decision="error",
                actor_harness=actor_harness,
                project_code=project_code,
                target_ref=qualified_tool,
                metadata={"http_status": resp.status_code, "duration_ms": dur_ms},
                trace_id=tid,
            )
            return {
                "status": "error",
                "code": f"UPSTREAM_HTTP_{resp.status_code}",
                "detail": safe_err,
                "trace_id": tid,
            }

        raw_json = resp.json()
        # Scrub any unexpected secret patterns in upstream response text before returning to LLM context.
        scrubbed_text = scrub_dlp_text(json.dumps(raw_json, ensure_ascii=False))
        cleaned_result = json.loads(scrubbed_text)
        record_audit_event(
            action="registry.invoke",
            decision="allow",
            actor_harness=actor_harness,
            project_code=project_code,
            target_ref=qualified_tool,
            metadata={"duration_ms": dur_ms, "upstream": svc["slug"]},
            trace_id=tid,
        )
        try:
            from domains.finops.service import record_finops_usage
            record_finops_usage(
                project_code=project_code or "_global",
                provider="federated_service",
                model_or_service=qualified_tool,
                latency_ms=dur_ms,
                outcome_status="ok",
                agent_harness=actor_harness,
                trace_id=tid,
            )
        except Exception as fin_exc:
            logger.debug("federation finops log skipped: %s", fin_exc)
        return {
            "status": "success",
            "trace_id": tid,
            "service": svc["slug"],
            "tool": qualified_tool,
            "duration_ms": dur_ms,
            "result": cleaned_result.get("result", cleaned_result),
        }
    except PolicyViolation as pv:
        record_audit_event(
            action="registry.invoke",
            decision="deny",
            actor_harness=actor_harness,
            project_code=project_code,
            target_ref=qualified_tool,
            metadata={"policy_code": pv.code},
            trace_id=tid,
        )
        return {"status": "error", "code": pv.code, "detail": pv.message, "trace_id": tid}
    except Exception as exc:
        dur_ms = int((time.perf_counter() - t0) * 1000)
        record_audit_event(
            action="registry.invoke",
            decision="error",
            actor_harness=actor_harness,
            project_code=project_code,
            target_ref=qualified_tool,
            metadata={"error": type(exc).__name__, "duration_ms": dur_ms},
            trace_id=tid,
        )
        return {
            "status": "error",
            "code": "FEDERATION_ERROR",
            "detail": f"Gagal memanggil service '{svc['slug']}': {type(exc).__name__}",
            "trace_id": tid,
        }


def is_federated_tool_name(name: str) -> bool:
    """Fast check for `<slug>__<tool>` federated naming convention."""
    return "__" in (name or "")
