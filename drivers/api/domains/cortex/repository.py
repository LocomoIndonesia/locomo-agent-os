"""domains/cortex/repository.py — SQL & PostgreSQL Repository Layer for Cortex, Projects, Logs & Memories."""
from __future__ import annotations

import logging
from datetime import datetime
from typing import Any, Dict, List, Optional, Tuple

from psycopg2.extras import Json

from core.config import settings

logger = logging.getLogger(__name__)


def sync_cortex_state_db(conn, project_code: str, state: dict, agent_name: str) -> None:
    """Mirror cortex.json state into PostgreSQL cortex_state table (non-fatal)."""
    if not project_code or project_code == "__global__":
        return
    try:
        with conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO cortex_state (
                    project_code, version, current_phase, status, active_tasks,
                    tech_stack, last_agent, last_agent_at, last_updated
                )
                SELECT
                    p.project_code, %s, %s, %s, %s, %s, %s, CURRENT_TIMESTAMP, CURRENT_TIMESTAMP
                FROM os_projects p
                WHERE p.project_code = %s
                ON CONFLICT (project_code) DO UPDATE SET
                    version       = EXCLUDED.version,
                    current_phase = EXCLUDED.current_phase,
                    status        = EXCLUDED.status,
                    active_tasks  = EXCLUDED.active_tasks,
                    tech_stack    = COALESCE(EXCLUDED.tech_stack, cortex_state.tech_stack),
                    last_agent    = EXCLUDED.last_agent,
                    last_agent_at = EXCLUDED.last_agent_at,
                    last_updated  = EXCLUDED.last_updated;
                """,
                (
                    str(state.get("version", settings.OS_VERSION)),
                    str(state.get("current_phase", "TRIAGE")),
                    str(state.get("status", "RUNNING")),
                    Json(state.get("active_tasks") or []),
                    Json(state.get("tech_stack") or {}),
                    agent_name,
                    project_code,
                ),
            )
        conn.commit()
    except Exception as exc:
        try:
            conn.rollback()
        except Exception as rb_err:
            logger.debug("rollback failed in sync_cortex_state_db: %s", rb_err)
        logger.warning("[Cortex DB Sync Error] %s: %s", project_code, exc)


def record_project_agent(conn, project_code: str, agent_name: str) -> None:
    if not project_code or not agent_name:
        return
    try:
        with conn.cursor() as cur:
            cur.execute(
                """
                UPDATE os_projects
                SET last_agent = %s, last_agent_at = CURRENT_TIMESTAMP
                WHERE project_code = %s;
                """,
                (agent_name, project_code),
            )
        conn.commit()
    except Exception as exc:
        try:
            conn.rollback()
        except Exception as rb_err:
            logger.debug("rollback failed in record_project_agent: %s", rb_err)
        logger.warning("[Record Agent Error] %s: %s", project_code, exc)


def get_project_basic(conn, project_code: str):
    with conn.cursor() as cur:
        cur.execute("SELECT project_code, project_name FROM os_projects WHERE project_code = %s;", (project_code,))
        return cur.fetchone()


def update_project_hierarchy_meta(
    conn,
    project_code: str,
    effective_parent: Optional[str],
    effective_workspace_root: Optional[str],
    effective_role: str,
    context_boundary: Optional[dict],
    agent_name: str,
) -> None:
    with conn.cursor() as cur:
        cur.execute(
            """
            UPDATE os_projects
            SET parent_project_code = %s,
                workspace_root      = COALESCE(%s, workspace_root),
                project_role        = %s,
                context_boundary    = COALESCE(%s, context_boundary),
                last_agent          = %s,
                last_agent_at       = CURRENT_TIMESTAMP
            WHERE project_code = %s;
            """,
            (
                effective_parent,
                effective_workspace_root,
                effective_role,
                Json(context_boundary) if context_boundary is not None else None,
                agent_name,
                project_code,
            ),
        )
    conn.commit()


def fetch_recent_ensure_logs(conn, safe_code: str) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT content, metadata, created_at
            FROM cognitive_memories
            WHERE project_code = %s AND memory_type = 'changelog'
            ORDER BY created_at DESC LIMIT 5;
            """,
            (safe_code,),
        )
        recent_changelog = [
            {"content": r[0], "metadata": r[1] or {}, "created_at": str(r[2])}
            for r in cur.fetchall()
        ]
        if not recent_changelog:
            try:
                cur.execute(
                    """
                    SELECT message, agent_name, created_at
                    FROM changelog
                    WHERE project_code = %s
                    ORDER BY created_at DESC LIMIT 5;
                    """,
                    (safe_code,),
                )
                recent_changelog = [
                    {"content": r[0], "metadata": {"agent_name": r[1], "source": "changelog"}, "created_at": str(r[2])}
                    for r in cur.fetchall()
                ]
            except Exception as exc:
                conn.rollback()
                logger.debug("changelog fallback skipped for %s: %s", safe_code, exc)

        cur.execute(
            """
            SELECT content, metadata, created_at
            FROM cognitive_memories
            WHERE project_code = %s AND memory_type = 'error'
            ORDER BY created_at DESC LIMIT 5;
            """,
            (safe_code,),
        )
        recent_errors = [
            {"content": r[0], "metadata": r[1] or {}, "created_at": str(r[2])}
            for r in cur.fetchall()
        ]
        if not recent_errors:
            try:
                cur.execute(
                    """
                    SELECT message, agent_name, status, created_at
                    FROM error_traces
                    WHERE project_code = %s
                    ORDER BY created_at DESC LIMIT 5;
                    """,
                    (safe_code,),
                )
                recent_errors = [
                    {
                        "content": r[0],
                        "metadata": {"agent_name": r[1], "status": r[2], "source": "error_traces"},
                        "created_at": str(r[3]),
                    }
                    for r in cur.fetchall()
                ]
            except Exception as exc:
                conn.rollback()
                logger.debug("error_traces fallback skipped for %s: %s", safe_code, exc)
    return recent_changelog, recent_errors


def upsert_project_init(
    conn,
    safe_code: str,
    data: Any,
    agent_name: str,
    effective_parent: Optional[str],
    effective_workspace_root: Optional[str],
    effective_role: str,
    boundary_param: Any,
):
    with conn.cursor() as cur:
        cur.execute(
            """
            INSERT INTO os_projects
                (project_code, project_name, wsl_path, windows_path, api_key_hash, tech_stack,
                 last_agent, last_agent_at, parent_project_code, workspace_root, project_role, context_boundary)
            VALUES (%s, %s, %s, %s, %s, %s, %s, CURRENT_TIMESTAMP, %s, %s, %s, COALESCE(%s, '{}'::jsonb))
            ON CONFLICT (project_code) DO UPDATE SET
                project_name        = EXCLUDED.project_name,
                wsl_path            = COALESCE(EXCLUDED.wsl_path,     os_projects.wsl_path),
                windows_path        = COALESCE(EXCLUDED.windows_path, os_projects.windows_path),
                api_key_hash        = COALESCE(EXCLUDED.api_key_hash, os_projects.api_key_hash),
                tech_stack          = COALESCE(EXCLUDED.tech_stack,   os_projects.tech_stack),
                last_agent          = EXCLUDED.last_agent,
                last_agent_at       = CURRENT_TIMESTAMP,
                parent_project_code = %s,
                workspace_root      = COALESCE(%s,                    os_projects.workspace_root),
                project_role        = %s,
                context_boundary    = COALESCE(%s,                    os_projects.context_boundary)
            RETURNING parent_project_code, workspace_root, project_role, context_boundary;
            """,
            (
                safe_code, data.project_name, data.wsl_path, data.windows_path,
                data.api_key_hash, Json(data.tech_stack) if data.tech_stack else None, agent_name,
                effective_parent, effective_workspace_root, effective_role, boundary_param,
                effective_parent, effective_workspace_root, effective_role, boundary_param,
            ),
        )
        saved = cur.fetchone()
    conn.commit()
    return saved


def check_memory_hash_exists(conn, project_code: str, content_hash: str) -> Optional[str]:
    with conn.cursor() as cur:
        cur.execute(
            "SELECT id FROM cognitive_memories WHERE project_code = %s AND content_hash = %s LIMIT 1;",
            (project_code, content_hash),
        )
        row = cur.fetchone()
    return str(row[0]) if row else None


def insert_memory_v2(
    conn,
    project_code: str,
    memory_type: str,
    content: str,
    meta: Dict[str, Any],
    embedding: List[float],
    content_hash: str,
) -> None:
    with conn.cursor() as cur:
        try:
            cur.execute(
                "INSERT INTO cognitive_memories (project_code, memory_type, content, metadata, embedding_v2, embedding_v2_model, embedding_version, content_hash) "
                "VALUES (%s, %s, %s, %s, %s, %s, %s, %s)",
                (project_code, memory_type, content, Json(meta), embedding, settings.EMBEDDING_MODEL, 2, content_hash),
            )
        except Exception:
            conn.rollback()
            cur.execute(
                "INSERT INTO cognitive_memories (project_code, memory_type, content, metadata, embedding_v2) VALUES (%s, %s, %s, %s, %s)",
                (project_code, memory_type, content, Json(meta), embedding),
            )
    conn.commit()


def insert_changelog_mirror(conn, safe_code: str, agent_name: str, safe_message: str) -> None:
    try:
        with conn.cursor() as cur:
            cur.execute(
                "INSERT INTO changelog (project_code, agent_name, message) VALUES (%s, %s, %s);",
                (safe_code, agent_name, safe_message),
            )
        conn.commit()
    except Exception as exc:
        try:
            conn.rollback()
        except Exception as rb:
            logger.debug("ignored %s", rb)
        logger.warning("[Changelog DB Mirror Warning] %s: %s", safe_code, exc)
    record_project_agent(conn, safe_code, agent_name)


def fetch_error_traces_db(conn, safe_code: str, limit: int, status_filter: Optional[str]) -> Tuple[List[Dict[str, Any]], int]:
    db_rows: List[Dict[str, Any]] = []
    open_count = 0
    with conn.cursor() as cur:
        try:
            cur.execute(
                "SELECT COUNT(*) FROM error_traces WHERE project_code = %s AND status = 'OPEN';",
                (safe_code,),
            )
            open_count = int(cur.fetchone()[0] or 0)
            if status_filter in {"OPEN", "RESOLVED"}:
                cur.execute(
                    """
                    SELECT id, agent_name, message, created_at, status, resolved_at, resolved_by, resolution_note
                    FROM error_traces
                    WHERE project_code = %s AND status = %s
                    ORDER BY created_at DESC LIMIT %s;
                    """,
                    (safe_code, status_filter, limit),
                )
            else:
                cur.execute(
                    """
                    SELECT id, agent_name, message, created_at, status, resolved_at, resolved_by, resolution_note
                    FROM error_traces
                    WHERE project_code = %s
                    ORDER BY created_at DESC LIMIT %s;
                    """,
                    (safe_code, limit),
                )
            for r in cur.fetchall():
                db_rows.append({
                    "id": str(r[0]),
                    "agent_name": r[1],
                    "message": r[2],
                    "created_at": str(r[3]),
                    "status": r[4] or "OPEN",
                    "resolved_at": str(r[5]) if r[5] else None,
                    "resolved_by": r[6],
                    "resolution_note": r[7],
                })
        except Exception:
            conn.rollback()
            cur.execute(
                """
                SELECT id, agent_name, message, created_at
                FROM error_traces
                WHERE project_code = %s
                ORDER BY created_at DESC LIMIT %s;
                """,
                (safe_code, limit),
            )
            for r in cur.fetchall():
                db_rows.append({
                    "id": str(r[0]),
                    "agent_name": r[1],
                    "message": r[2],
                    "created_at": str(r[3]),
                    "status": "OPEN",
                    "resolved_at": None,
                    "resolved_by": None,
                    "resolution_note": None,
                })
            open_count = len(db_rows)
    return db_rows, open_count


def insert_error_trace_mirror(conn, safe_code: str, agent_name: str, safe_message: str) -> None:
    try:
        with conn.cursor() as cur:
            try:
                cur.execute(
                    "INSERT INTO error_traces (project_code, agent_name, message, status) VALUES (%s, %s, %s, 'OPEN');",
                    (safe_code, agent_name, safe_message),
                )
            except Exception:
                conn.rollback()
                cur.execute(
                    "INSERT INTO error_traces (project_code, agent_name, message) VALUES (%s, %s, %s);",
                    (safe_code, agent_name, safe_message),
                )
        conn.commit()
    except Exception as exc:
        try:
            conn.rollback()
        except Exception as rb:
            logger.debug("ignored %s", rb)
        logger.warning("[Error Trace DB Mirror Warning] %s: %s", safe_code, exc)
    record_project_agent(conn, safe_code, agent_name)


def resolve_error_traces_db(
    conn,
    safe_code: str,
    agent_name: str,
    safe_note: str,
    error_id: Optional[str],
) -> int:
    resolved_count = 0
    try:
        with conn.cursor() as cur:
            if error_id:
                cur.execute(
                    """
                    UPDATE error_traces
                    SET status = 'RESOLVED',
                        resolved_at = CURRENT_TIMESTAMP,
                        resolved_by = %s,
                        resolution_note = %s
                    WHERE project_code = %s AND id::text = %s AND status <> 'RESOLVED';
                    """,
                    (agent_name, safe_note, safe_code, str(error_id)),
                )
            else:
                cur.execute(
                    """
                    UPDATE error_traces
                    SET status = 'RESOLVED',
                        resolved_at = CURRENT_TIMESTAMP,
                        resolved_by = %s,
                        resolution_note = %s
                    WHERE project_code = %s AND status = 'OPEN';
                    """,
                    (agent_name, safe_note, safe_code),
                )
            resolved_count = cur.rowcount or 0
        conn.commit()
    except Exception as exc:
        try:
            conn.rollback()
        except Exception as rb:
            logger.debug("ignored %s", rb)
        logger.warning("[Error Trace Resolve DB Warning] %s: %s", safe_code, exc)
    record_project_agent(conn, safe_code, agent_name)
    return resolved_count


def query_memories_v2(
    conn,
    base_params: Dict[str, Any],
    type_clause: str,
    top_k: int,
) -> Tuple[List[Dict[str, Any]], set, bool]:
    candidates: List[Dict[str, Any]] = []
    seen_ids: set = set()
    needs_legacy_fallback = False

    with conn.cursor() as cur:
        try:
            cur.execute("SELECT 1 FROM cognitive_memories LIMIT 1;")
            cur.execute("SET LOCAL hnsw.iterative_scan = relaxed_order;")
        except Exception:
            conn.rollback()

        cur.execute(
            f"""
            SELECT id, content, metadata, created_at,
                   1 - (embedding_v2 <=> %(emb)s::vector) AS similarity,
                   ts_rank(to_tsvector('simple', coalesce(content, '')), plainto_tsquery('simple', %(qtext)s)) AS fts_score
            FROM cognitive_memories
            WHERE project_code = %(code)s
              AND embedding_v2 IS NOT NULL
              {type_clause}
            ORDER BY embedding_v2 <=> %(emb)s::vector
            LIMIT %(k)s
            """,
            base_params,
        )
        v2_rows = cur.fetchall()
        for r in v2_rows:
            rid = str(r[0])
            seen_ids.add(rid)
            candidates.append({
                "id": rid,
                "content": r[1],
                "metadata": r[2],
                "created_at": r[3],
                "vector_score": float(r[4]) if r[4] is not None else 0.0,
                "fts_score": float(r[5]) if r[5] is not None else 0.0,
                "source_embedding": "v2",
            })

        if len(v2_rows) < top_k:
            cur.execute(
                f"""
                SELECT 1 FROM cognitive_memories
                WHERE project_code = %(code)s
                  AND embedding IS NOT NULL
                  AND embedding_v2 IS NULL
                  {type_clause}
                LIMIT 1;
                """,
                base_params,
            )
            needs_legacy_fallback = bool(cur.fetchone())

    return candidates, seen_ids, needs_legacy_fallback


def query_memories_v1_fallback(
    conn,
    leg_params: Dict[str, Any],
    type_clause: str,
    seen_ids: set,
) -> List[Dict[str, Any]]:
    extra: List[Dict[str, Any]] = []
    with conn.cursor() as cur:
        try:
            cur.execute("SELECT 1 FROM cognitive_memories LIMIT 1;")
            cur.execute("SET LOCAL hnsw.iterative_scan = relaxed_order;")
        except Exception:
            conn.rollback()
        cur.execute(
            f"""
            SELECT id, content, metadata, created_at,
                   1 - (embedding <=> %(emb)s::vector) AS similarity,
                   ts_rank(to_tsvector('simple', coalesce(content, '')), plainto_tsquery('simple', %(qtext)s)) AS fts_score
            FROM cognitive_memories
            WHERE project_code = %(code)s
              AND embedding IS NOT NULL
              AND embedding_v2 IS NULL
              {type_clause}
            ORDER BY embedding <=> %(emb)s::vector
            LIMIT %(k)s
            """,
            leg_params,
        )
        for r in cur.fetchall():
            rid = str(r[0])
            if rid in seen_ids:
                continue
            seen_ids.add(rid)
            extra.append({
                "id": rid,
                "content": r[1],
                "metadata": r[2],
                "created_at": r[3],
                "vector_score": float(r[4]) if r[4] is not None else 0.0,
                "fts_score": float(r[5]) if r[5] is not None else 0.0,
                "source_embedding": "v1_legacy",
            })
    return extra
