"""Tamper-Evident SHA-256 Hash-Chained Audit Logger (OWASP MCP08 / AD-018).

Stores governance, registry, federation, and policy decisions in `os_audit_chain`.
All metadata is scrubbed with `core.dlp` before persistence so plaintext secrets
never enter the audit ledger.
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

try:
    import fcntl
except ImportError:  # Windows fallback
    fcntl = None  # type: ignore[assignment]

from core.database import get_db_connection
from core.dlp import scrub_dlp_text

logger = logging.getLogger(__name__)

GENESIS_HASH = "0" * 64


def _canonical_json(data: dict[str, Any]) -> str:
    return json.dumps(data, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def _sanitize_metadata(metadata: Optional[dict[str, Any]]) -> dict[str, Any]:
    if not metadata:
        return {}
    safe: dict[str, Any] = {}
    for k, v in metadata.items():
        kl = str(k).lower()
        if any(bad in kl for bad in ("token", "password", "passphrase", "secret", "api_key", "private_key", "authorization")):
            safe[str(k)] = "[REDACTED:DLP]"
        elif isinstance(v, str):
            safe[str(k)] = scrub_dlp_text(v)[:500]
        elif isinstance(v, (int, float, bool)) or v is None:
            safe[str(k)] = v
        else:
            safe[str(k)] = scrub_dlp_text(json.dumps(v, ensure_ascii=False, default=str))[:500]
    return safe


def _compute_entry_hash(
    prev_hash: str,
    trace_id: str,
    actor_harness: str,
    project_code: Optional[str],
    action: str,
    target_ref: Optional[str],
    decision: str,
    metadata_safe: dict[str, Any],
    created_at_iso: str,
) -> str:
    payload = _canonical_json(
        {
            "prev_hash": prev_hash,
            "trace_id": trace_id,
            "actor_harness": actor_harness,
            "project_code": project_code,
            "action": action,
            "target_ref": target_ref,
            "decision": decision,
            "metadata_safe": metadata_safe,
            "created_at": created_at_iso,
        }
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def record_audit_event(
    action: str,
    decision: str,
    actor_harness: str = "system",
    project_code: Optional[str] = None,
    target_ref: Optional[str] = None,
    metadata: Optional[dict[str, Any]] = None,
    trace_id: Optional[str] = None,
) -> Optional[dict[str, Any]]:
    """Append a hash-chained event to `os_audit_chain`. Uses advisory lock for ordering."""
    tid = trace_id or uuid.uuid4().hex
    meta_safe = _sanitize_metadata(metadata)
    now_dt = datetime.now(timezone.utc)
    now_iso = now_dt.isoformat()

    conn = None
    try:
        conn = get_db_connection(register=False)
        with conn.cursor() as cur:
            # Serialize hash-chain appends across threads/workers in the same DB.
            cur.execute("SELECT pg_advisory_xact_lock(hashtext('locomo_os_audit_chain'));")
            cur.execute("SELECT entry_hash FROM os_audit_chain ORDER BY seq_id DESC LIMIT 1;")
            row = cur.fetchone()
            prev_hash = row[0] if row else GENESIS_HASH

            entry_hash = _compute_entry_hash(
                prev_hash=prev_hash,
                trace_id=tid,
                actor_harness=actor_harness or "unknown-agent",
                project_code=project_code,
                action=action,
                target_ref=target_ref,
                decision=decision,
                metadata_safe=meta_safe,
                created_at_iso=now_iso,
            )

            cur.execute(
                """
                INSERT INTO os_audit_chain
                    (trace_id, actor_harness, project_code, action, target_ref,
                     decision, metadata_safe, prev_hash, entry_hash, created_at)
                VALUES (%s, %s, %s, %s, %s, %s, %s::jsonb, %s, %s, %s)
                RETURNING seq_id;
                """,
                (
                    tid,
                    actor_harness or "unknown-agent",
                    project_code,
                    action,
                    target_ref,
                    decision,
                    _canonical_json(meta_safe),
                    prev_hash,
                    entry_hash,
                    now_dt,
                ),
            )
            seq_id = cur.fetchone()[0]
        conn.commit()
        return {
            "seq_id": seq_id,
            "trace_id": tid,
            "action": action,
            "decision": decision,
            "entry_hash": entry_hash,
            "prev_hash": prev_hash,
        }
    except Exception as exc:
        if conn is not None:
            try:
                conn.rollback()
            except Exception as rb_exc:
                logger.debug("audit rollback ignored: %s", rb_exc)
        logger.warning("Failed to append os_audit_chain event '%s': %s", action, exc)
        return None
    finally:
        if conn is not None:
            try:
                conn.close()
            except Exception as cl_exc:
                logger.debug("audit close ignored: %s", cl_exc)


def list_audit_events(
    limit: int = 50,
    project_code: Optional[str] = None,
    action_prefix: Optional[str] = None,
) -> list[dict[str, Any]]:
    safe_limit = max(1, min(limit, 500))
    clauses: list[str] = []
    params: list[Any] = []
    if project_code:
        clauses.append("project_code = %s")
        params.append(project_code)
    if action_prefix:
        clauses.append("action LIKE %s")
        params.append(f"{action_prefix}%")
    where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    params.append(safe_limit)

    conn = get_db_connection(register=False)
    try:
        with conn.cursor() as cur:
            cur.execute(
                f"""
                SELECT seq_id, trace_id, actor_harness, project_code, action,
                       target_ref, decision, metadata_safe, prev_hash, entry_hash, created_at
                FROM os_audit_chain
                {where}
                ORDER BY seq_id DESC
                LIMIT %s;
                """,
                tuple(params),
            )
            rows = cur.fetchall()
        return [
            {
                "seq_id": r[0],
                "trace_id": r[1],
                "actor_harness": r[2],
                "project_code": r[3],
                "action": r[4],
                "target_ref": r[5],
                "decision": r[6],
                "metadata_safe": r[7] if isinstance(r[7], dict) else {},
                "prev_hash": r[8],
                "entry_hash": r[9],
                "created_at": r[10].isoformat() if r[10] else None,
            }
            for r in rows
        ]
    finally:
        conn.close()


def verify_audit_chain(limit: int = 1000) -> dict[str, Any]:
    """Verify hash-chain linkage and digest integrity for the NEWEST `limit` entries."""
    safe_limit = max(1, min(limit, 10000))
    conn = get_db_connection(register=False)
    try:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT seq_id, trace_id, actor_harness, project_code, action,
                       target_ref, decision, metadata_safe, prev_hash, entry_hash, created_at
                FROM (
                    SELECT seq_id, trace_id, actor_harness, project_code, action,
                           target_ref, decision, metadata_safe, prev_hash, entry_hash, created_at
                    FROM os_audit_chain
                    ORDER BY seq_id DESC
                    LIMIT %s
                ) recent
                ORDER BY seq_id ASC;
                """,
                (safe_limit,),
            )
            rows = cur.fetchall()
    finally:
        conn.close()

    expected_prev = GENESIS_HASH
    checked = 0
    for r in rows:
        seq_id, trace_id, actor_harness, project_code, action, target_ref, decision, meta, prev_hash, entry_hash, created_at = r
        if checked == 0 and prev_hash != GENESIS_HASH:
            # Chain may start after limit truncation; allow anchoring if seq_id > 1.
            if seq_id == 1:
                return {"valid": False, "checked": checked, "broken_seq_id": seq_id, "reason": "genesis_prev_hash_mismatch"}
            expected_prev = prev_hash
        elif prev_hash != expected_prev:
            return {"valid": False, "checked": checked, "broken_seq_id": seq_id, "reason": "prev_hash_mismatch"}

        meta_dict = meta if isinstance(meta, dict) else {}
        recomputed = _compute_entry_hash(
            prev_hash=prev_hash,
            trace_id=trace_id,
            actor_harness=actor_harness,
            project_code=project_code,
            action=action,
            target_ref=target_ref,
            decision=decision,
            metadata_safe=meta_dict,
            created_at_iso=created_at.isoformat(),
        )
        if recomputed != entry_hash:
            return {"valid": False, "checked": checked, "broken_seq_id": seq_id, "reason": "entry_hash_mismatch"}
        expected_prev = entry_hash
        checked += 1

    return {"valid": True, "checked": checked, "head_hash": expected_prev}


def write_audit_checkpoint(
    checkpoint_dir: Optional[str] = None,
    signer=None,
    limit: int = 1000,
) -> dict[str, Any]:
    """Append an external tamper-evident checkpoint of `os_audit_chain` (Q5 LOCKED).

    - Standalone `core` mode (no keylocker): appends JSONL to
      `<LOCOMO_HOME>/audit-checkpoints/audit-YYYY-MM.jsonl`.
    - When `locomo.keylocker` is active & permitted, callers pass `signer(payload_str)`
      returning `{"signature": ..., "signer_ref": ...}`.
    """
    from core.config import settings

    result = verify_audit_chain(limit=limit)
    now = datetime.now(timezone.utc)
    base_dir = Path(checkpoint_dir or os.path.join(settings.LOCOMO_HOME, "audit-checkpoints"))
    base_dir.mkdir(parents=True, exist_ok=True)
    target = base_dir / f"audit-{now.strftime('%Y-%m')}.jsonl"

    record: dict[str, Any] = {
        "timestamp": now.isoformat(),
        "gateway_version": settings.GATEWAY_VERSION,
        "valid": bool(result.get("valid")),
        "checked": int(result.get("checked", 0)),
        "head_hash": result.get("head_hash"),
        "mode": "standalone",
    }
    if not result.get("valid"):
        record["broken_seq_id"] = result.get("broken_seq_id")
        record["reason"] = result.get("reason")

    if signer is not None:
        canonical = _canonical_json(record)
        sig_info = signer(canonical) or {}
        record["mode"] = "keylocker_signed"
        record["signature"] = sig_info.get("signature")
        record["signer_ref"] = sig_info.get("signer_ref")

    with target.open("a", encoding="utf-8") as fh:
        if fcntl is not None:
            fcntl.flock(fh.fileno(), fcntl.LOCK_EX)
        try:
            fh.write(_canonical_json(record) + "\n")
            fh.flush()
        finally:
            if fcntl is not None:
                fcntl.flock(fh.fileno(), fcntl.LOCK_UN)
    try:
        os.chmod(target, 0o600)
    except OSError:
        pass

    record["checkpoint_file"] = str(target)
    return record
