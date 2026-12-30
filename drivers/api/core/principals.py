"""core/principals.py — Stage 3 Identity & Trust Boundary Service (Q1: FULL 6 Tables).

Memisahkan tegas:
  - Principal Identity (terverifikasi kriptografis dari tabel `credentials` + `principals`)
  - Agent Attribution (`X-Agent-Name` hanya untuk telemetry/log)

Zero plaintext secrets (AD-017):
  - Token dibuat dengan `secrets.token_urlsafe(32)` + prefix dinamis (`lcm_dev_` / `lcm_live_`).
  - Hanya `key_prefix` (non-sensitif, untuk lookup/audit) dan `key_hash` (SHA-256 hex digest) yang disimpan.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import os
import secrets
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional, Tuple

from core.database import get_db_connection

TOKEN_PREFIX_ROOT = "lcm_"


def current_token_env_prefix() -> str:
    env = os.getenv("LOCOMO_ENV", "development").strip().lower()
    tag = "live" if env == "production" else "dev"
    return f"{TOKEN_PREFIX_ROOT}{tag}_"


def hash_token(token: str) -> str:
    return hashlib.sha256(token.strip().encode("utf-8")).hexdigest()


def generate_token(env_prefix: Optional[str] = None) -> Tuple[str, str, str]:
    """Return (plaintext_token_once, key_prefix, sha256_key_hash)."""
    prefix_base = env_prefix or current_token_env_prefix()
    raw = secrets.token_urlsafe(32)
    token = f"{prefix_base}{raw}"
    key_prefix = token[:16]
    return token, key_prefix, hash_token(token)


def is_principal_token(token: Optional[str]) -> bool:
    return bool(token and token.strip().startswith(TOKEN_PREFIX_ROOT))


def create_principal(
    conn,
    principal_code: str,
    principal_type: str = "agent",
    trust_level: int = 2,
    metadata: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    try:
        with conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO principals (principal_code, principal_type, trust_level, metadata)
                VALUES (%s, %s, %s, %s::jsonb)
                ON CONFLICT (principal_code) DO UPDATE SET
                    principal_type = EXCLUDED.principal_type,
                    trust_level = EXCLUDED.trust_level,
                    metadata = principals.metadata || EXCLUDED.metadata,
                    updated_at = NOW()
                RETURNING principal_id, principal_code, principal_type, trust_level, status, created_at;
                """,
                (principal_code.strip(), principal_type, trust_level, json.dumps(metadata or {})),
            )
            row = cur.fetchone()
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    return {
        "principal_id": str(row[0]),
        "principal_code": row[1],
        "principal_type": row[2],
        "trust_level": int(row[3]),
        "status": row[4],
        "created_at": str(row[5]),
    }


def issue_credential(
    conn,
    principal_code: str,
    label: Optional[str] = None,
    expires_in_days: Optional[int] = None,
    env_prefix: Optional[str] = None,
) -> Dict[str, Any]:
    """Issue a new credential; plaintext `token` is returned ONCE and never stored."""
    token, key_prefix, key_hash = generate_token(env_prefix=env_prefix)
    expires_at = (
        datetime.now(timezone.utc) + timedelta(days=expires_in_days)
        if expires_in_days and expires_in_days > 0
        else None
    )
    try:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT principal_id FROM principals WHERE principal_code = %s AND status = 'active';",
                (principal_code.strip(),),
            )
            p_row = cur.fetchone()
            if not p_row:
                raise ValueError(f"Active principal '{principal_code}' not found.")
            cur.execute(
                """
                INSERT INTO credentials (principal_id, key_prefix, key_hash, label, expires_at)
                VALUES (%s, %s, %s, %s, %s)
                RETURNING credential_id, key_prefix, label, expires_at, created_at;
                """,
                (p_row[0], key_prefix, key_hash, label, expires_at),
            )
            c_row = cur.fetchone()
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    return {
        "credential_id": str(c_row[0]),
        "principal_code": principal_code.strip(),
        "key_prefix": c_row[1],
        "label": c_row[2],
        "expires_at": str(c_row[3]) if c_row[3] else None,
        "created_at": str(c_row[4]),
        "token": token,  # Show ONCE to caller; never persisted
    }


def revoke_credential(conn, key_prefix_or_id: str) -> int:
    val = key_prefix_or_id.strip()
    try:
        with conn.cursor() as cur:
            cur.execute(
                """
                UPDATE credentials
                SET revoked_at = NOW()
                WHERE revoked_at IS NULL
                  AND (credential_id::text = %s OR key_prefix = %s);
                """,
                (val, val),
            )
            count = cur.rowcount
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    return count


def grant_project_membership(
    conn,
    principal_code: str,
    project_code: str,
    role: str = "worker",
    granted_by: str = "system",
    expires_in_days: Optional[int] = None,
) -> Dict[str, Any]:
    expires_at = (
        datetime.now(timezone.utc) + timedelta(days=expires_in_days)
        if expires_in_days and expires_in_days > 0
        else None
    )
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT principal_id FROM principals WHERE principal_code = %s;", (principal_code.strip(),))
            p_row = cur.fetchone()
            if not p_row:
                raise ValueError(f"Principal '{principal_code}' not found.")
            cur.execute(
                """
                INSERT INTO project_memberships (principal_id, project_code, role, granted_by, expires_at)
                VALUES (%s, %s, %s, %s, %s)
                ON CONFLICT (principal_id, project_code) DO UPDATE SET
                    role = EXCLUDED.role,
                    granted_by = EXCLUDED.granted_by,
                    expires_at = EXCLUDED.expires_at
                RETURNING membership_id, project_code, role, expires_at;
                """,
                (p_row[0], project_code.strip(), role.strip(), granted_by, expires_at),
            )
            row = cur.fetchone()
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    return {
        "membership_id": str(row[0]),
        "principal_code": principal_code.strip(),
        "project_code": row[1],
        "role": row[2],
        "expires_at": str(row[3]) if row[3] else None,
    }


def bind_policy(
    conn,
    principal_code: str,
    project_code: str,
    capability_code: str,
    effect: str = "ALLOW",
    constraints: Optional[Dict[str, Any]] = None,
    granted_by: str = "system",
) -> Dict[str, Any]:
    eff = effect.strip().upper()
    if eff not in ("ALLOW", "DENY", "REQUIRE_HITL"):
        raise ValueError(f"Invalid effect: {effect}")
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT principal_id FROM principals WHERE principal_code = %s;", (principal_code.strip(),))
            p_row = cur.fetchone()
            if not p_row:
                raise ValueError(f"Principal '{principal_code}' not found.")
            cur.execute(
                """
                INSERT INTO policy_bindings (principal_id, project_code, capability_code, effect, constraints, granted_by)
                VALUES (%s, %s, %s, %s, %s::jsonb, %s)
                ON CONFLICT (principal_id, project_code, capability_code) DO UPDATE SET
                    effect = EXCLUDED.effect,
                    constraints = EXCLUDED.constraints,
                    granted_by = EXCLUDED.granted_by
                RETURNING binding_id, project_code, capability_code, effect;
                """,
                (
                    p_row[0],
                    project_code.strip(),
                    capability_code.strip(),
                    eff,
                    json.dumps(constraints or {}),
                    granted_by,
                ),
            )
            row = cur.fetchone()
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    return {
        "binding_id": str(row[0]),
        "principal_code": principal_code.strip(),
        "project_code": row[1],
        "capability_code": row[2],
        "effect": row[3],
    }


def resolve_principal_by_token(token: str, conn=None) -> Optional[Dict[str, Any]]:
    """Verify an `lcm_*` token and return its active principal context, or None."""
    if not is_principal_token(token):
        return None
    token_clean = token.strip()
    candidate_hash = hash_token(token_clean)
    prefix = token_clean[:16]

    owns_conn = conn is None
    db = conn or get_db_connection(register=False)
    try:
        with db.cursor() as cur:
            cur.execute(
                """
                SELECT
                    c.credential_id,
                    c.key_hash,
                    p.principal_id,
                    p.principal_code,
                    p.principal_type,
                    p.trust_level
                FROM credentials c
                JOIN principals p ON p.principal_id = c.principal_id
                WHERE c.key_prefix = %s
                  AND c.revoked_at IS NULL
                  AND (c.expires_at IS NULL OR c.expires_at > NOW())
                  AND p.status = 'active';
                """,
                (prefix,),
            )
            rows = cur.fetchall()
            matched = None
            for r in rows:
                if hmac.compare_digest(str(r[1]), candidate_hash):
                    matched = r
                    break
            if not matched:
                return None

            cred_id, _, p_id, p_code, p_type, trust_level = matched
            cur.execute("UPDATE credentials SET last_used_at = NOW() WHERE credential_id = %s;", (cred_id,))
            cur.execute(
                """
                SELECT project_code, role
                FROM project_memberships
                WHERE principal_id = %s
                  AND (expires_at IS NULL OR expires_at > NOW());
                """,
                (p_id,),
            )
            memberships = {row[0]: row[1] for row in cur.fetchall()}

            cur.execute(
                """
                SELECT project_code, capability_code, effect, constraints
                FROM policy_bindings
                WHERE principal_id = %s;
                """,
                (p_id,),
            )
            bindings: List[Dict[str, Any]] = [
                {
                    "project_code": row[0],
                    "capability_code": row[1],
                    "effect": row[2],
                    "constraints": row[3] or {},
                }
                for row in cur.fetchall()
            ]
        if owns_conn:
            db.commit()
        return {
            "principal_id": str(p_id),
            "principal_code": p_code,
            "principal_type": p_type,
            "trust_level": int(trust_level),
            "credential_id": str(cred_id),
            "key_prefix": prefix,
            "memberships": memberships,
            "policy_bindings": bindings,
            "auth_method": "principal_token",
        }
    except Exception:
        if owns_conn:
            db.rollback()
        raise
    finally:
        if owns_conn:
            db.close()
