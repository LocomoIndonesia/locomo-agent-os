"""kernel/policy/permits.py — Execution Permit lifecycle (`execution_permits` table)."""
from __future__ import annotations

import json
import logging
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, Optional

from core.database import get_db_connection

logger = logging.getLogger(__name__)


def issue_permit(
    trace_id: str,
    operation: str,
    decision: str,
    reason: str,
    principal_id: Optional[str] = None,
    project_code: Optional[str] = None,
    constraints: Optional[Dict[str, Any]] = None,
    ttl_seconds: int = 300,
    conn=None,
) -> Optional[str]:
    """Persist a short-lived execution permit and return its UUID string."""
    owns_conn = conn is None
    db = None
    try:
        db = conn or get_db_connection(register=False)
        expires_at = datetime.now(timezone.utc) + timedelta(seconds=max(30, ttl_seconds))
        with db.cursor() as cur:
            cur.execute(
                """
                INSERT INTO execution_permits
                    (trace_id, principal_id, project_code, operation, decision, reason, constraints, status, expires_at)
                VALUES (%s, %s, %s, %s, %s, %s, %s::jsonb, 'issued', %s)
                RETURNING permit_id;
                """,
                (
                    trace_id,
                    principal_id,
                    project_code,
                    operation,
                    decision,
                    reason[:500] if reason else None,
                    json.dumps(constraints or {}),
                    expires_at,
                ),
            )
            permit_id = str(cur.fetchone()[0])
        if owns_conn:
            db.commit()
        return permit_id
    except Exception as exc:
        if owns_conn and db is not None:
            try:
                db.rollback()
            except Exception:
                pass
        logger.warning("Failed to persist execution permit for %s: %s", operation, exc)
        return None
    finally:
        if owns_conn and db is not None:
            db.close()


def finalize_permit(
    permit_id: Optional[str],
    status: str,
    evidence: Optional[Dict[str, Any]] = None,
    conn=None,
) -> bool:
    """Resolve an issued permit to 'committed' | 'rejected' | 'expired' with evidence."""
    if not permit_id:
        return False
    norm_status = status.strip().lower()
    if norm_status not in ("committed", "rejected", "expired"):
        raise ValueError(f"Invalid permit status: {status}")

    owns_conn = conn is None
    db = None
    try:
        db = conn or get_db_connection(register=False)
        with db.cursor() as cur:
            cur.execute(
                """
                UPDATE execution_permits
                SET status = %s,
                    evidence = COALESCE(%s::jsonb, evidence),
                    resolved_at = NOW()
                WHERE permit_id = %s AND status = 'issued';
                """,
                (norm_status, json.dumps(evidence or {}), permit_id),
            )
            updated = cur.rowcount > 0
        if owns_conn:
            db.commit()
        return updated
    except Exception as exc:
        if owns_conn and db is not None:
            try:
                db.rollback()
            except Exception:
                pass
        logger.warning("Failed to finalize execution permit %s: %s", permit_id, exc)
        return False
    finally:
        if owns_conn and db is not None:
            db.close()
