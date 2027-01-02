"""Universal Service & MCP Registry service layer (Locomo Agent OS v12.5.0 / AD-018)."""

from __future__ import annotations

import hashlib
import json
import logging
import re
from datetime import datetime, timezone
from typing import Any, Optional

import httpx

from core.audit_chain import record_audit_event
from core.config import settings
from core.database import get_db_connection
from kernel.policy import (
    PolicyViolation,
    assert_resolved_host_safe,
    check_tool_permission,
    validate_auth_header,
    validate_auth_ref,
    validate_endpoint_path,
    validate_service_base_url,
)

logger = logging.getLogger(__name__)
MAX_UPSTREAM_RESPONSE_BYTES = 2 * 1024 * 1024  # 2 MiB safety cap


def _emit_registry_event(action: str, payload: dict[str, Any], actor: str = "registry") -> None:
    try:
        from domains.events.service import emit_event
        emit_event(
            project_code="_global",
            event_type="REGISTRY",
            action=action,
            payload=payload,
            source_agent=actor,
        )
    except Exception as exc:
        logger.debug("registry event emit ignored: %s", exc)


def build_qualified_tool_name(prefix: str, original_name: str, deduplicate_prefix: bool = True) -> str:
    """Canonical federated tool name: `<slug>__<tool>` with optional prefix deduplication.

    Example: prefix='keylocker', original_name='keylocker_ssh_exec' -> 'keylocker__ssh_exec'.
    """
    clean_prefix = prefix.strip().lower()
    clean_name = original_name.strip()
    if deduplicate_prefix and clean_name.lower().startswith(f"{clean_prefix}_"):
        stripped = clean_name[len(clean_prefix) + 1 :]
        if stripped:
            clean_name = stripped
    return f"{clean_prefix}__{clean_name}"


def compute_manifest_schema_hash(tools: list[dict[str, Any]]) -> str:
    """Compute canonical SHA-256 hash over tool names, descriptions, and inputSchema (OWASP MCP03)."""
    normalized = []
    for t in tools:
        normalized.append(
            {
                "name": str(t.get("name", "")),
                "description": str(t.get("description", "")),
                "inputSchema": t.get("inputSchema") or t.get("input_schema") or {},
            }
        )
    normalized.sort(key=lambda x: x["name"])
    canonical = json.dumps(normalized, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _try_embed_texts(texts: list[str]) -> Optional[list[list[float]]]:
    """Call canonical local Ollama embedding model (AD-015: qwen3-embedding:0.6b, 1024-dim).

    Zero pseudo-hashing: returns None if unavailable or dimension mismatches so
    caller stores NULL and logs explicitly rather than fabricating fake vectors.
    """
    if not texts:
        return []
    url = f"{settings.OLLAMA_URL.rstrip('/')}/api/embed"
    try:
        with httpx.Client(timeout=45.0) as client:
            resp = client.post(
                url,
                json={"model": settings.EMBEDDING_MODEL, "input": texts},
            )
            resp.raise_for_status()
            data = resp.json()
        embeddings = data.get("embeddings")
        if not isinstance(embeddings, list) or len(embeddings) != len(texts):
            logger.warning("Ollama embed returned unexpected count for tool cache.")
            return None
        for vec in embeddings:
            if not isinstance(vec, list) or len(vec) != settings.EMBEDDING_DIM:
                logger.warning(
                    "Ollama embed dim mismatch: expected %d, got %s (AD-015).",
                    settings.EMBEDDING_DIM,
                    len(vec) if isinstance(vec, list) else type(vec).__name__,
                )
                return None
        return embeddings
    except Exception as exc:
        logger.warning("Tool cache embedding skipped (Ollama unavailable): %s", exc)
        return None


def _row_to_service(r: tuple[Any, ...]) -> dict[str, Any]:
    return {
        "id": str(r[0]),
        "service_id": r[1],
        "slug": r[2],
        "display_name": r[3],
        "service_kind": r[4],
        "origin": r[5],
        "trust_tier": r[6],
        "version": r[7],
        "transport_protocol": r[8],
        "base_url": r[9],
        "mcp_endpoint": r[10],
        "manifest_endpoint": r[11],
        "health_endpoint": r[12],
        "timeout_ms": r[13],
        "auth_mode": r[14],
        "auth_header": r[15],
        "auth_prefix": r[16],
        "auth_ref": r[17],
        "namespace_prefix": r[18],
        "deduplicate_prefix": r[19],
        "expose_mode": r[20],
        "status": r[21],
        "schema_sha256": r[22],
        "pending_schema_sha256": r[23],
        "security_policy": r[24] if isinstance(r[24], dict) else {},
        "last_health_status": r[25],
        "last_health_at": r[26].isoformat() if r[26] else None,
        "last_synced_at": r[27].isoformat() if r[27] else None,
        "created_at": r[28].isoformat() if r[28] else None,
        "updated_at": r[29].isoformat() if r[29] else None,
    }


_SERVICE_COLS = """
    id, service_id, slug, display_name, service_kind, origin, trust_tier, version,
    transport_protocol, base_url, mcp_endpoint, manifest_endpoint, health_endpoint,
    timeout_ms, auth_mode, auth_header, auth_prefix, auth_ref,
    namespace_prefix, deduplicate_prefix, expose_mode, status,
    schema_sha256, pending_schema_sha256, security_policy,
    last_health_status, last_health_at, last_synced_at, created_at, updated_at
"""


def register_service(data: dict[str, Any], actor: str = "api") -> dict[str, Any]:
    base_url = validate_service_base_url(data["base_url"])
    mcp_ep = validate_endpoint_path(data.get("mcp_endpoint") or "/mcp", "mcp_endpoint")
    manifest_ep = validate_endpoint_path(data.get("manifest_endpoint") or "/mcp/manifest", "manifest_endpoint")
    health_ep = validate_endpoint_path(data.get("health_endpoint") or "/health", "health_endpoint")
    auth_mode = data.get("auth_mode", "none")
    auth_ref = validate_auth_ref(auth_mode, data.get("auth_ref"))
    auth_header, auth_prefix = validate_auth_header(data.get("auth_header"), data.get("auth_prefix"))
    ns_prefix = (data.get("namespace_prefix") or data["slug"]).strip().lower()

    conn = get_db_connection(register=False)
    try:
        with conn.cursor() as cur:
            cur.execute(
                f"""
                INSERT INTO os_service_registry (
                    service_id, slug, display_name, service_kind, origin, trust_tier, version,
                    transport_protocol, base_url, mcp_endpoint, manifest_endpoint, health_endpoint,
                    timeout_ms, auth_mode, auth_header, auth_prefix, auth_ref,
                    namespace_prefix, deduplicate_prefix, expose_mode, status, security_policy
                )
                VALUES (
                    %s, %s, %s, %s, %s, %s, %s,
                    %s, %s, %s, %s, %s,
                    %s, %s, %s, %s, %s,
                    %s, %s, %s, 'PENDING_APPROVAL', %s::jsonb
                )
                RETURNING {_SERVICE_COLS};
                """,
                (
                    data["service_id"],
                    data["slug"],
                    data["display_name"],
                    data.get("service_kind", "mcp_server"),
                    data.get("origin", "local_custom"),
                    int(data.get("trust_tier", 0)),
                    data.get("version", "0.0.0"),
                    data.get("transport_protocol", "mcp_streamable_http"),
                    base_url,
                    mcp_ep,
                    manifest_ep,
                    health_ep,
                    int(data.get("timeout_ms", 30000)),
                    auth_mode,
                    auth_header,
                    auth_prefix,
                    auth_ref,
                    ns_prefix,
                    bool(data.get("deduplicate_prefix", True)),
                    data.get("expose_mode", "on_demand"),
                    json.dumps(data.get("security_policy") or {}),
                ),
            )
            svc = _row_to_service(cur.fetchone())
        conn.commit()
    finally:
        conn.close()

    record_audit_event(
        action="registry.register",
        decision="allow",
        actor_harness=actor,
        target_ref=svc["service_id"],
        metadata={"slug": svc["slug"], "service_kind": svc["service_kind"], "base_url": svc["base_url"]},
    )
    _emit_registry_event("SERVICE_REGISTERED", {"slug": svc["slug"], "service_id": svc["service_id"]}, actor)
    return svc


def list_services(
    service_kind: Optional[str] = None,
    status: Optional[str] = None,
) -> list[dict[str, Any]]:
    clauses: list[str] = []
    params: list[Any] = []
    if service_kind:
        clauses.append("service_kind = %s")
        params.append(service_kind)
    if status:
        clauses.append("status = %s")
        params.append(status)
    where = f"WHERE {' AND '.join(clauses)}" if clauses else ""

    conn = get_db_connection(register=False)
    try:
        with conn.cursor() as cur:
            cur.execute(
                f"""
                SELECT {_SERVICE_COLS},
                       (SELECT COUNT(*) FROM os_service_tools_cache t WHERE t.service_id = os_service_registry.id AND t.is_enabled = TRUE) AS tool_count
                FROM os_service_registry
                {where}
                ORDER BY created_at DESC;
                """,
                tuple(params),
            )
            rows = cur.fetchall()
        out = []
        for r in rows:
            svc = _row_to_service(r[:30])
            svc["tool_count"] = r[30]
            out.append(svc)
        return out
    finally:
        conn.close()


def get_service_by_slug(slug: str) -> Optional[dict[str, Any]]:
    conn = get_db_connection(register=False)
    try:
        with conn.cursor() as cur:
            cur.execute(f"SELECT {_SERVICE_COLS} FROM os_service_registry WHERE slug = %s;", (slug,))
            row = cur.fetchone()
            return _row_to_service(row) if row else None
    finally:
        conn.close()


def update_service(slug: str, updates: dict[str, Any], actor: str = "api") -> Optional[dict[str, Any]]:
    svc = get_service_by_slug(slug)
    if not svc:
        return None
    fields: list[str] = []
    params: list[Any] = []

    base_url_changed = False
    if updates.get("base_url") is not None:
        new_base_url = validate_service_base_url(updates["base_url"])
        fields.append("base_url = %s")
        params.append(new_base_url)
        if new_base_url != svc["base_url"]:
            base_url_changed = True
            # Security invariant (OWASP MCP03): changing upstream URL requires re-pin & re-approval.
            fields.extend(
                [
                    "schema_sha256 = NULL",
                    "pending_schema_sha256 = NULL",
                    "pending_manifest_json = NULL",
                    "status = 'PENDING_APPROVAL'",
                ]
            )

    next_auth_mode = updates.get("auth_mode") or svc["auth_mode"]
    if updates.get("auth_mode") is not None or "auth_ref" in updates:
        next_auth_ref = updates.get("auth_ref") if "auth_ref" in updates else svc["auth_ref"]
        validated_ref = validate_auth_ref(next_auth_mode, next_auth_ref)
        fields.append("auth_mode = %s")
        params.append(next_auth_mode)
        fields.append("auth_ref = %s")
        params.append(validated_ref)

    if updates.get("auth_header") is not None or updates.get("auth_prefix") is not None:
        hdr, pfx = validate_auth_header(
            updates.get("auth_header") if updates.get("auth_header") is not None else svc["auth_header"],
            updates.get("auth_prefix") if updates.get("auth_prefix") is not None else svc["auth_prefix"],
        )
        fields.append("auth_header = %s")
        params.append(hdr)
        fields.append("auth_prefix = %s")
        params.append(pfx)

    for col in ("display_name", "timeout_ms", "expose_mode"):
        if updates.get(col) is not None:
            fields.append(f"{col} = %s")
            params.append(updates[col])

    if updates.get("status") is not None and not base_url_changed:
        fields.append("status = %s")
        params.append(updates["status"])

    if updates.get("security_policy") is not None:
        fields.append("security_policy = %s::jsonb")
        params.append(json.dumps(updates["security_policy"]))

    if not fields:
        return svc

    fields.append("updated_at = NOW()")
    params.append(slug)

    conn = get_db_connection(register=False)
    try:
        with conn.cursor() as cur:
            cur.execute(
                f"UPDATE os_service_registry SET {', '.join(fields)} WHERE slug = %s RETURNING {_SERVICE_COLS};",
                tuple(params),
            )
            row = cur.fetchone()
        conn.commit()
        updated = _row_to_service(row) if row else None
    finally:
        conn.close()

    if updated:
        record_audit_event(
            action="registry.update",
            decision="allow",
            actor_harness=actor,
            target_ref=updated["service_id"],
            metadata={"fields": list(updates.keys()), "status": updated["status"]},
        )
    return updated


def delete_service(slug: str, actor: str = "api") -> bool:
    conn = get_db_connection(register=False)
    try:
        with conn.cursor() as cur:
            cur.execute("DELETE FROM os_service_registry WHERE slug = %s RETURNING service_id;", (slug,))
            row = cur.fetchone()
        conn.commit()
    finally:
        conn.close()
    if row:
        record_audit_event(
            action="registry.delete",
            decision="allow",
            actor_harness=actor,
            target_ref=row[0],
            metadata={"slug": slug},
        )
        return True
    return False


def approve_service(
    slug: str,
    approve_pending_schema: bool = True,
    activate: bool = True,
    expose_mode: Optional[str] = None,
    actor: str = "human",
) -> Optional[dict[str, Any]]:
    svc = get_service_by_slug(slug)
    if not svc:
        return None
    next_hash = svc["pending_schema_sha256"] if (approve_pending_schema and svc["pending_schema_sha256"]) else svc["schema_sha256"]
    next_pending = None if approve_pending_schema else svc["pending_schema_sha256"]
    next_status = "ACTIVE" if activate else svc["status"]
    next_expose = expose_mode or svc["expose_mode"]
    pending_manifest: Optional[dict[str, Any]] = None

    conn = get_db_connection(register=False)
    try:
        with conn.cursor() as cur:
            if approve_pending_schema:
                cur.execute("SELECT pending_manifest_json FROM os_service_registry WHERE slug = %s;", (slug,))
                pm_row = cur.fetchone()
                if pm_row and isinstance(pm_row[0], dict):
                    pending_manifest = pm_row[0]
            cur.execute(
                f"""
                UPDATE os_service_registry
                SET schema_sha256 = %s,
                    pending_schema_sha256 = %s,
                    pending_manifest_json = CASE WHEN %s THEN NULL ELSE pending_manifest_json END,
                    status = %s,
                    expose_mode = %s,
                    updated_at = NOW()
                WHERE slug = %s
                RETURNING {_SERVICE_COLS};
                """,
                (next_hash, next_pending, approve_pending_schema, next_status, next_expose, slug),
            )
            row = cur.fetchone()
        conn.commit()
        updated = _row_to_service(row) if row else None
    finally:
        conn.close()

    # Apply queued pending manifest snapshot straight into tool cache so approved schema takes effect immediately.
    if updated and approve_pending_schema and pending_manifest:
        apply_manifest_sync(slug, pending_manifest, actor=actor, force_reembed=True)
        updated = get_service_by_slug(slug)

    if updated:
        record_audit_event(
            action="registry.approve",
            decision="allow",
            actor_harness=actor,
            target_ref=updated["service_id"],
            metadata={"status": next_status, "schema_sha256": next_hash, "expose_mode": next_expose},
        )
        _emit_registry_event("SERVICE_APPROVED", {"slug": slug, "status": next_status}, actor)
    return updated


def apply_manifest_sync(
    slug: str,
    manifest: dict[str, Any],
    actor: str = "registry",
    force_reembed: bool = False,
) -> dict[str, Any]:
    """Pin manifest schema_sha256, detect drift (quarantine on mismatch), and cache tools.

    Skips Ollama re-embedding when schema_sha256 is unchanged (saves CPU on periodic drift checks).
    """
    svc = get_service_by_slug(slug)
    if not svc:
        raise KeyError(f"Service '{slug}' not found")

    tools = manifest.get("tools") or []
    if not isinstance(tools, list):
        raise PolicyViolation("INVALID_MANIFEST", "Manifest 'tools' wajib berupa array.")

    new_hash = compute_manifest_schema_hash(tools)
    old_hash = svc["schema_sha256"]
    version = str(manifest.get("version") or svc["version"])
    drifted = bool(old_hash and old_hash != new_hash)
    unchanged = bool(old_hash and old_hash == new_hash and not force_reembed)

    conn = get_db_connection(register=False)
    try:
        with conn.cursor() as cur:
            if drifted:
                # OWASP MCP03: Freeze service into QUARANTINED and retain pending manifest for approval.
                cur.execute(
                    """
                    UPDATE os_service_registry
                    SET pending_schema_sha256 = %s,
                        pending_manifest_json = %s::jsonb,
                        status = 'QUARANTINED',
                        last_synced_at = NOW(),
                        updated_at = NOW()
                    WHERE id = %s;
                    """,
                    (new_hash, json.dumps(manifest, ensure_ascii=False), svc["id"]),
                )
                conn.commit()
                record_audit_event(
                    action="registry.schema_drift",
                    decision="quarantine",
                    actor_harness=actor,
                    target_ref=svc["service_id"],
                    metadata={"old_sha256": old_hash, "new_sha256": new_hash, "tool_count": len(tools)},
                )
                _emit_registry_event(
                    "SERVICE_QUARANTINED",
                    {"slug": slug, "reason": "schema_drift", "old_sha256": old_hash, "new_sha256": new_hash},
                    actor,
                )
                return {
                    "status": "quarantined",
                    "slug": slug,
                    "reason": "schema_sha256_mismatch",
                    "pinned_sha256": old_hash,
                    "pending_sha256": new_hash,
                    "tool_count": len(tools),
                }

            if unchanged:
                cur.execute(
                    "SELECT COUNT(*) FROM os_service_tools_cache WHERE service_id = %s AND embedding_v2 IS NOT NULL;",
                    (svc["id"],),
                )
                emb_existing = int(cur.fetchone()[0])
                if emb_existing == len(tools) and len(tools) > 0:
                    cur.execute(
                        "UPDATE os_service_registry SET last_synced_at = NOW(), updated_at = NOW() WHERE id = %s;",
                        (svc["id"],),
                    )
                    conn.commit()
                    return {
                        "status": "unchanged",
                        "slug": slug,
                        "version": version,
                        "schema_sha256": new_hash,
                        "tool_count": len(tools),
                        "embedded_count": emb_existing,
                    }

            # Initial sync / force_reembed / missing embeddings: update manifest & cache tools
            cur.execute(
                """
                UPDATE os_service_registry
                SET schema_sha256 = %s,
                    pending_schema_sha256 = NULL,
                    pending_manifest_json = NULL,
                    version = %s,
                    manifest_json = %s::jsonb,
                    last_synced_at = NOW(),
                    updated_at = NOW()
                WHERE id = %s;
                """,
                (new_hash, version, json.dumps(manifest, ensure_ascii=False), svc["id"]),
            )

            texts_to_embed = [
                f"{build_qualified_tool_name(svc['namespace_prefix'], str(t.get('name', '')), svc['deduplicate_prefix'])}: {t.get('description', '')}"
                for t in tools
            ]
            embeddings = _try_embed_texts(texts_to_embed)

            # Remove obsolete tools no longer in manifest
            keep_names = [str(t.get("name", "")) for t in tools]
            if keep_names:
                cur.execute(
                    "DELETE FROM os_service_tools_cache WHERE service_id = %s AND NOT (original_tool_name = ANY(%s));",
                    (svc["id"], keep_names),
                )
            else:
                cur.execute("DELETE FROM os_service_tools_cache WHERE service_id = %s;", (svc["id"],))

            embedded_count = 0
            for idx, t in enumerate(tools):
                orig = str(t.get("name", "")).strip()
                if not orig:
                    continue
                qual = build_qualified_tool_name(svc["namespace_prefix"], orig, svc["deduplicate_prefix"])
                desc = str(t.get("description") or "")
                schema = t.get("inputSchema") or t.get("input_schema") or {}
                annotations = t.get("annotations") or {}
                read_only = bool(annotations.get("readOnlyHint", False))
                req_hitl = orig in ((svc.get("security_policy") or {}).get("requires_hitl_for") or [])
                vec = embeddings[idx] if embeddings else None
                if vec is not None:
                    embedded_count += 1
                    vec_literal = "[" + ",".join(f"{float(x):.6f}" for x in vec) + "]"
                    cur.execute(
                        """
                        INSERT INTO os_service_tools_cache (
                            service_id, original_tool_name, qualified_tool_name,
                            description, input_schema, read_only_hint, requires_hitl,
                            is_enabled, embedding_v2, updated_at
                        )
                        VALUES (%s, %s, %s, %s, %s::jsonb, %s, %s, TRUE, %s::vector, NOW())
                        ON CONFLICT (service_id, original_tool_name) DO UPDATE SET
                            qualified_tool_name = EXCLUDED.qualified_tool_name,
                            description = EXCLUDED.description,
                            input_schema = EXCLUDED.input_schema,
                            read_only_hint = EXCLUDED.read_only_hint,
                            requires_hitl = EXCLUDED.requires_hitl,
                            embedding_v2 = EXCLUDED.embedding_v2,
                            is_enabled = TRUE,
                            updated_at = NOW();
                        """,
                        (svc["id"], orig, qual, desc, json.dumps(schema), read_only, req_hitl, vec_literal),
                    )
                else:
                    cur.execute(
                        """
                        INSERT INTO os_service_tools_cache (
                            service_id, original_tool_name, qualified_tool_name,
                            description, input_schema, read_only_hint, requires_hitl,
                            is_enabled, updated_at
                        )
                        VALUES (%s, %s, %s, %s, %s::jsonb, %s, %s, TRUE, NOW())
                        ON CONFLICT (service_id, original_tool_name) DO UPDATE SET
                            qualified_tool_name = EXCLUDED.qualified_tool_name,
                            description = EXCLUDED.description,
                            input_schema = EXCLUDED.input_schema,
                            read_only_hint = EXCLUDED.read_only_hint,
                            requires_hitl = EXCLUDED.requires_hitl,
                            is_enabled = TRUE,
                            updated_at = NOW();
                        """,
                        (svc["id"], orig, qual, desc, json.dumps(schema), read_only, req_hitl),
                    )
        conn.commit()
    finally:
        conn.close()

    record_audit_event(
        action="registry.sync",
        decision="allow",
        actor_harness=actor,
        target_ref=svc["service_id"],
        metadata={"schema_sha256": new_hash, "tool_count": len(tools), "embedded_count": embedded_count},
    )
    return {
        "status": "synced",
        "slug": slug,
        "version": version,
        "schema_sha256": new_hash,
        "tool_count": len(tools),
        "embedded_count": embedded_count,
    }


def probe_and_record_health(slug: str) -> dict[str, Any]:
    svc = get_service_by_slug(slug)
    if not svc:
        raise KeyError(f"Service '{slug}' not found")
    ep = validate_endpoint_path(svc["health_endpoint"] or "/health", "health_endpoint")
    url = f"{svc['base_url'].rstrip('/')}{ep}"
    assert_resolved_host_safe(url)
    health_status = "UNREACHABLE"
    detail: dict[str, Any] = {}
    try:
        with httpx.Client(timeout=min(10.0, svc["timeout_ms"] / 1000.0), follow_redirects=False) as client:
            resp = client.get(url)
            if 300 <= resp.status_code < 400:
                health_status = f"REDIRECT_BLOCKED_{resp.status_code}"
            elif resp.status_code < 400:
                health_status = "HEALTHY"
                if len(resp.content) <= MAX_UPSTREAM_RESPONSE_BYTES:
                    try:
                        detail = resp.json()
                    except Exception:
                        detail = {"status_code": resp.status_code}
                else:
                    detail = {"status_code": resp.status_code, "truncated": True}
            else:
                health_status = f"HTTP_{resp.status_code}"
    except Exception as exc:
        detail = {"error": type(exc).__name__}

    conn = get_db_connection(register=False)
    try:
        with conn.cursor() as cur:
            cur.execute(
                """
                UPDATE os_service_registry
                SET last_health_status = %s,
                    last_health_at = NOW(),
                    updated_at = NOW()
                WHERE id = %s;
                """,
                (health_status, svc["id"]),
            )
        conn.commit()
    finally:
        conn.close()
    return {"slug": slug, "health_status": health_status, "detail": detail}


def fetch_and_sync_manifest(slug: str, actor: str = "registry", force_reembed: bool = False) -> dict[str, Any]:
    svc = get_service_by_slug(slug)
    if not svc:
        raise KeyError(f"Service '{slug}' not found")
    ep = validate_endpoint_path(svc["manifest_endpoint"] or "/mcp/manifest", "manifest_endpoint")
    url = f"{svc['base_url'].rstrip('/')}{ep}"
    assert_resolved_host_safe(url)
    with httpx.Client(timeout=svc["timeout_ms"] / 1000.0, follow_redirects=False) as client:
        resp = client.get(url)
        if 300 <= resp.status_code < 400:
            raise PolicyViolation("REDIRECT_BLOCKED", f"Redirect HTTP {resp.status_code} diblokir saat sync manifest.")
        resp.raise_for_status()
        if len(resp.content) > MAX_UPSTREAM_RESPONSE_BYTES:
            raise PolicyViolation("MANIFEST_TOO_LARGE", "Ukuran manifest melebihi batas maksimum 2 MiB.")
        manifest = resp.json()
    return apply_manifest_sync(slug, manifest, actor=actor, force_reembed=force_reembed)


def upsert_binding(slug: str, data: dict[str, Any], actor: str = "api") -> dict[str, Any]:
    svc = get_service_by_slug(slug)
    if not svc:
        raise KeyError(f"Service '{slug}' not found")
    conn = get_db_connection(register=False)
    try:
        with conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO os_project_service_bindings (
                    project_code, service_id, allowed_tools, denied_tools, rate_limit_per_min, is_enabled
                )
                VALUES (%s, %s, %s::jsonb, %s::jsonb, %s, %s)
                ON CONFLICT (project_code, service_id) DO UPDATE SET
                    allowed_tools = EXCLUDED.allowed_tools,
                    denied_tools = EXCLUDED.denied_tools,
                    rate_limit_per_min = EXCLUDED.rate_limit_per_min,
                    is_enabled = EXCLUDED.is_enabled,
                    updated_at = NOW()
                RETURNING id, project_code, allowed_tools, denied_tools, rate_limit_per_min, is_enabled;
                """,
                (
                    data["project_code"],
                    svc["id"],
                    json.dumps(data.get("allowed_tools") or ["*"]),
                    json.dumps(data.get("denied_tools") or []),
                    int(data.get("rate_limit_per_min", 60)),
                    bool(data.get("is_enabled", True)),
                ),
            )
            r = cur.fetchone()
        conn.commit()
    finally:
        conn.close()

    record_audit_event(
        action="registry.binding_upsert",
        decision="allow",
        actor_harness=actor,
        project_code=data["project_code"],
        target_ref=svc["service_id"],
        metadata={"allowed_tools": r[2], "denied_tools": r[3], "rate_limit_per_min": r[4], "is_enabled": r[5]},
    )
    return {
        "id": str(r[0]),
        "slug": slug,
        "project_code": r[1],
        "allowed_tools": r[2],
        "denied_tools": r[3],
        "rate_limit_per_min": r[4],
        "is_enabled": r[5],
    }


def list_bindings(slug: Optional[str] = None, project_code: Optional[str] = None) -> list[dict[str, Any]]:
    clauses: list[str] = []
    params: list[Any] = []
    if slug:
        clauses.append("s.slug = %s")
        params.append(slug)
    if project_code:
        clauses.append("b.project_code = %s")
        params.append(project_code)
    where = f"WHERE {' AND '.join(clauses)}" if clauses else ""

    conn = get_db_connection(register=False)
    try:
        with conn.cursor() as cur:
            cur.execute(
                f"""
                SELECT b.id, s.slug, b.project_code, b.allowed_tools, b.denied_tools,
                       b.rate_limit_per_min, b.is_enabled, b.updated_at
                FROM os_project_service_bindings b
                JOIN os_service_registry s ON s.id = b.service_id
                {where}
                ORDER BY b.updated_at DESC;
                """,
                tuple(params),
            )
            rows = cur.fetchall()
        return [
            {
                "id": str(r[0]),
                "slug": r[1],
                "project_code": r[2],
                "allowed_tools": r[3],
                "denied_tools": r[4],
                "rate_limit_per_min": r[5],
                "is_enabled": r[6],
                "updated_at": r[7].isoformat() if r[7] else None,
            }
            for r in rows
        ]
    finally:
        conn.close()


def list_eager_mcp_tools() -> list[dict[str, Any]]:
    """Return cached tools from ACTIVE services configured with expose_mode='eager'."""
    conn = get_db_connection(register=False)
    try:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT t.qualified_tool_name, t.description, t.input_schema,
                       t.read_only_hint, s.slug
                FROM os_service_tools_cache t
                JOIN os_service_registry s ON s.id = t.service_id
                WHERE s.status = 'ACTIVE'
                  AND s.expose_mode = 'eager'
                  AND t.is_enabled = TRUE
                ORDER BY s.slug, t.qualified_tool_name;
                """
            )
            rows = cur.fetchall()
        return [
            {
                "name": r[0],
                "description": f"[{r[4]}] {r[1]}",
                "inputSchema": r[2] if isinstance(r[2], dict) else {"type": "object", "properties": {}},
                "read_only_hint": bool(r[3]),
            }
            for r in rows
        ]
    except Exception as exc:
        logger.debug("list_eager_mcp_tools fallback empty: %s", exc)
        return []
    finally:
        conn.close()


def list_cached_tools(slug: Optional[str] = None) -> list[dict[str, Any]]:
    clauses: list[str] = []
    params: list[Any] = []
    if slug:
        clauses.append("s.slug = %s")
        params.append(slug)
    where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    conn = get_db_connection(register=False)
    try:
        with conn.cursor() as cur:
            cur.execute(
                f"""
                SELECT s.slug, s.status, s.expose_mode,
                       t.original_tool_name, t.qualified_tool_name, t.description,
                       t.input_schema, t.read_only_hint, t.requires_hitl,
                       (t.embedding_v2 IS NOT NULL) AS has_embedding
                FROM os_service_tools_cache t
                JOIN os_service_registry s ON s.id = t.service_id
                {where}
                ORDER BY s.slug, t.qualified_tool_name;
                """,
                tuple(params),
            )
            rows = cur.fetchall()
        return [
            {
                "service_slug": r[0],
                "service_status": r[1],
                "expose_mode": r[2],
                "original_tool_name": r[3],
                "qualified_tool_name": r[4],
                "description": r[5],
                "input_schema": r[6],
                "read_only_hint": r[7],
                "requires_hitl": r[8],
                "has_embedding": r[9],
            }
            for r in rows
        ]
    finally:
        conn.close()


def discover_tools(
    query: str,
    project_code: Optional[str] = None,
    service_slug: Optional[str] = None,
    top_k: int = 5,
) -> dict[str, Any]:
    """Progressive tool discovery: hybrid lexical + semantic (AD-015 1024-dim when available)."""
    q = (query or "").strip().lower()
    tokens = [tok for tok in re.split(r"[^a-z0-9_]+", q) if len(tok) >= 2]
    safe_k = max(1, min(top_k, 20))

    clauses = ["s.status = 'ACTIVE'", "s.expose_mode != 'disabled'", "t.is_enabled = TRUE"]
    params: list[Any] = []
    if service_slug:
        clauses.append("s.slug = %s")
        params.append(service_slug)
    where = " AND ".join(clauses)

    conn = get_db_connection(register=False)
    try:
        with conn.cursor() as cur:
            # Vector similarity query only if Ollama returns a valid 1024-dim query vector
            q_vecs = _try_embed_texts([query])
            q_vec_literal = None
            if q_vecs and len(q_vecs) == 1:
                q_vec_literal = "[" + ",".join(f"{float(x):.6f}" for x in q_vecs[0]) + "]"

            if q_vec_literal:
                cur.execute(
                    f"""
                    SELECT s.id, s.slug, t.qualified_tool_name, t.original_tool_name, t.description,
                           t.input_schema, t.read_only_hint,
                           CASE WHEN t.embedding_v2 IS NOT NULL
                                THEN (1.0 - (t.embedding_v2 <=> %s::vector))
                                ELSE 0.0
                           END AS sem_score
                    FROM os_service_tools_cache t
                    JOIN os_service_registry s ON s.id = t.service_id
                    WHERE {where};
                    """,
                    tuple([q_vec_literal] + params),
                )
            else:
                cur.execute(
                    f"""
                    SELECT s.id, s.slug, t.qualified_tool_name, t.original_tool_name, t.description,
                           t.input_schema, t.read_only_hint, 0.0 AS sem_score
                    FROM os_service_tools_cache t
                    JOIN os_service_registry s ON s.id = t.service_id
                    WHERE {where};
                    """,
                    tuple(params),
                )
            rows = cur.fetchall()

            # Zero-bleed binding enforcement during discovery when project_code is given.
            binding_map: Optional[dict[str, tuple[list[str], list[str], bool]]] = None
            if project_code:
                cur.execute(
                    """
                    SELECT service_id, project_code, allowed_tools, denied_tools, is_enabled
                    FROM os_project_service_bindings
                    WHERE project_code IN (%s, '*')
                    ORDER BY CASE WHEN project_code = %s THEN 0 ELSE 1 END;
                    """,
                    (project_code, project_code),
                )
                binding_map = {}
                for b_svc_id, _bp, b_allow, b_deny, b_en in cur.fetchall():
                    key = str(b_svc_id)
                    if key not in binding_map:
                        binding_map[key] = (
                            b_allow if isinstance(b_allow, list) else [],
                            b_deny if isinstance(b_deny, list) else [],
                            bool(b_en),
                        )
    finally:
        conn.close()

    scored: list[tuple[float, dict[str, Any]]] = []
    for r in rows:
        svc_uuid, slug, qual, orig, desc, schema, ro, sem_score = r
        if binding_map is not None:
            b = binding_map.get(str(svc_uuid))
            if not b or not b[2]:
                continue
            try:
                check_tool_permission(orig, qual, b[0], b[1])
            except PolicyViolation:
                continue
        haystack = f"{slug} {qual} {orig} {desc}".lower()
        lex_hits = sum(1 for tok in tokens if tok in haystack)
        lex_score = (lex_hits / len(tokens)) if tokens else 0.0
        combined = float(sem_score) * 0.65 + lex_score * 0.35
        if combined > 0 or not tokens:
            scored.append(
                (
                    combined,
                    {
                        "service_slug": slug,
                        "qualified_tool": qual,
                        "description": desc,
                        "inputSchema": schema if isinstance(schema, dict) else {},
                        "read_only_hint": bool(ro),
                        "score": round(combined, 4),
                    },
                )
            )
    scored.sort(key=lambda x: x[0], reverse=True)
    return {
        "status": "success",
        "query": query,
        "search_mode": "hybrid_vector_lexical" if q_vec_literal else "lexical_only",
        "count": min(len(scored), safe_k),
        "tools": [item for _, item in scored[:safe_k]],
    }
