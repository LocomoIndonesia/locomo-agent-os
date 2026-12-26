"""Cognitive Memory Operations Service (AD-015 / locomo.vision Tahap 1).

Provides:
- Coverage & HNSW index diagnostics (`get_memory_status`)
- Resumable, single-flight `embedding_v2` (1024-dim) backfill worker directly via
  `db_connection()` + Ollama `/api/embed` (zero `docker exec` / zero pseudo-hashing)
- Transactional soft-delete resolution (`deduplicate`, `archive`, `reembed`) backed
  by `cognitive_memories_archive` with 1-click restore (`restore_archived_memories`)
- Guarded `CREATE INDEX CONCURRENTLY` builder for `embedding_v2` HNSW index
- Structured `changelog` reader & `cortex.json` backup rollback helper
"""
from __future__ import annotations

from datetime import datetime, timezone
import hashlib
import json
import logging
from pathlib import Path
import threading
import time
from typing import Any, Optional
import uuid

from fastapi import HTTPException
import psycopg2
from psycopg2.extras import Json
import requests

from core.config import settings
from core.database import db_connection
from domains.cortex.service import list_backups, validate_project_code, write_cortex_atomic

logger = logging.getLogger(__name__)

_MAX_EMBED_CHARS = 2000
_HNSW_V2_INDEX_NAME = "cognitive_memories_hnsw_v2_idx"

_backfill_lock = threading.Lock()
_backfill_cancel_event = threading.Event()
_backfill_thread: Optional[threading.Thread] = None
_backfill_state: dict[str, Any] = {
    "status": "IDLE",  # IDLE | RUNNING | COMPLETED | CANCELLED | FAILED
    "project_code": None,
    "batch_size": 16,
    "max_rows": 0,
    "target_rows": 0,
    "processed_rows": 0,
    "batches_completed": 0,
    "rate_rows_s": 0.0,
    "eta_s": None,
    "started_at": None,
    "finished_at": None,
    "last_error": None,
    "triggered_by": None,
}


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _content_hash(text: str) -> str:
    norm = " ".join((text or "").split())
    return hashlib.sha256(norm.encode("utf-8")).hexdigest()


def _parse_uuids(ids: list[str]) -> list[str]:
    parsed: list[str] = []
    for raw in ids:
        try:
            parsed.append(str(uuid.UUID(str(raw))))
        except (ValueError, TypeError, AttributeError) as exc:
            raise HTTPException(status_code=422, detail=f"UUID tidak valid: {raw!r}") from exc
    return parsed


def _embed_batch_ollama(texts: list[str], timeout: int = 120) -> list[list[float]]:
    """Call Ollama `/api/embed` in batch; recursively halve on transient batch errors.

    Zero pseudo-hashing: raises explicitly if a single item cannot be embedded or
    the returned vector dimension does not match `settings.EMBEDDING_DIM`.
    """
    clean = [(t or " ")[:_MAX_EMBED_CHARS] for t in texts]
    try:
        resp = requests.post(
            f"{settings.OLLAMA_URL}/api/embed",
            json={"model": settings.EMBEDDING_MODEL, "input": clean},
            timeout=timeout,
        )
        if resp.status_code != 200:
            raise RuntimeError(f"Ollama HTTP {resp.status_code}: {resp.text[:300]}")
        data = resp.json()
        embs = data.get("embeddings") or []
    except Exception:
        if len(clean) == 1:
            raise
        mid = len(clean) // 2
        return _embed_batch_ollama(clean[:mid], timeout=timeout) + _embed_batch_ollama(clean[mid:], timeout=timeout)

    if len(embs) != len(texts):
        raise RuntimeError(f"Ollama returned {len(embs)} embeddings for {len(texts)} inputs")
    expected_dim = int(settings.EMBEDDING_DIM)
    for vec in embs:
        if len(vec) != expected_dim:
            raise RuntimeError(f"Embedding dimension mismatch: got {len(vec)}, expected {expected_dim}")
    return embs


def _get_hnsw_index_info(cur: Any) -> dict[str, Any]:
    cur.execute("""
        SELECT i.indexname,
               i.indexdef,
               COALESCE(pg_relation_size(c.oid), 0) AS size_bytes,
               COALESCE(idx.indisvalid, TRUE) AS is_valid
        FROM pg_indexes i
        LEFT JOIN pg_namespace n ON n.nspname = i.schemaname
        LEFT JOIN pg_class c ON c.relname = i.indexname AND c.relnamespace = n.oid
        LEFT JOIN pg_index idx ON idx.indexrelid = c.oid
        WHERE i.schemaname = 'public' AND i.tablename = 'cognitive_memories'
        ORDER BY i.indexname;
    """)
    indexes = [
        {
            "name": r[0],
            "definition": r[1],
            "size_bytes": int(r[2] or 0),
            "is_valid": bool(r[3]),
        }
        for r in cur.fetchall()
    ]
    v2_idx = next(
        (x for x in indexes if "hnsw" in x["definition"].lower() and "embedding_v2" in x["definition"].lower()),
        None,
    )
    return {
        "hnsw_v2_ready": bool(v2_idx is not None and v2_idx["is_valid"]),
        "hnsw_v2_index_name": v2_idx["name"] if v2_idx else None,
        "hnsw_v2_valid": v2_idx["is_valid"] if v2_idx else None,
        "hnsw_v2_size_bytes": v2_idx["size_bytes"] if v2_idx else 0,
        "indexes": indexes,
    }


def get_memory_status(project_code: Optional[str] = None, top_projects: int = 50) -> dict[str, Any]:
    safe_proj = validate_project_code(project_code, allow_global=False) if project_code else None
    top_projects = min(max(int(top_projects), 1), 200)

    with db_connection(register=False) as conn:
        cur = conn.cursor()
        try:
            if safe_proj:
                cur.execute("""
                    SELECT
                        COUNT(*),
                        COUNT(*) FILTER (WHERE embedding_v2 IS NOT NULL),
                        COUNT(*) FILTER (WHERE embedding IS NOT NULL AND embedding_v2 IS NULL),
                        COUNT(*) FILTER (WHERE embedding IS NULL AND embedding_v2 IS NULL)
                    FROM cognitive_memories
                    WHERE project_code = %s;
                """, (safe_proj,))
            else:
                cur.execute("""
                    SELECT
                        COUNT(*),
                        COUNT(*) FILTER (WHERE embedding_v2 IS NOT NULL),
                        COUNT(*) FILTER (WHERE embedding IS NOT NULL AND embedding_v2 IS NULL),
                        COUNT(*) FILTER (WHERE embedding IS NULL AND embedding_v2 IS NULL)
                    FROM cognitive_memories;
                """)
            total, v2_rows, legacy_only, unembedded = [int(x or 0) for x in cur.fetchone()]

            # Per-project breakdown (ordered by legacy_only DESC)
            if safe_proj:
                cur.execute("""
                    SELECT
                        project_code,
                        COUNT(*) AS total,
                        COUNT(*) FILTER (WHERE embedding_v2 IS NOT NULL) AS v2_rows,
                        COUNT(*) FILTER (WHERE embedding IS NOT NULL AND embedding_v2 IS NULL) AS legacy_only,
                        COUNT(*) FILTER (WHERE embedding IS NULL AND embedding_v2 IS NULL) AS unembedded
                    FROM cognitive_memories
                    WHERE project_code = %s
                    GROUP BY project_code;
                """, (safe_proj,))
            else:
                cur.execute("""
                    SELECT
                        project_code,
                        COUNT(*) AS total,
                        COUNT(*) FILTER (WHERE embedding_v2 IS NOT NULL) AS v2_rows,
                        COUNT(*) FILTER (WHERE embedding IS NOT NULL AND embedding_v2 IS NULL) AS legacy_only,
                        COUNT(*) FILTER (WHERE embedding IS NULL AND embedding_v2 IS NULL) AS unembedded
                    FROM cognitive_memories
                    GROUP BY project_code
                    ORDER BY legacy_only DESC, total DESC
                    LIMIT %s;
                """, (top_projects,))
            projects_breakdown = []
            for r in cur.fetchall():
                p_tot, p_v2, p_leg, p_un = int(r[1]), int(r[2]), int(r[3]), int(r[4])
                projects_breakdown.append({
                    "project_code": r[0] or "_unknown",
                    "total_rows": p_tot,
                    "v2_rows": p_v2,
                    "legacy_only_rows": p_leg,
                    "unembedded_rows": p_un,
                    "pct_v2": round((p_v2 / p_tot) * 100.0, 2) if p_tot else 100.0,
                    "query_mode": "v2" if p_v2 > 0 else ("v1_fallback" if p_leg > 0 else "empty"),
                })

            # Duplicate estimate based on content_hash (scoped when project_code provided)
            dup_groups = 0
            dup_extra = 0
            try:
                if safe_proj:
                    cur.execute("""
                        SELECT COUNT(*), COALESCE(SUM(cnt - 1), 0)
                        FROM (
                            SELECT COUNT(*) AS cnt
                            FROM cognitive_memories
                            WHERE project_code = %s AND content_hash IS NOT NULL
                            GROUP BY project_code, content_hash
                            HAVING COUNT(*) > 1
                        ) d;
                    """, (safe_proj,))
                else:
                    cur.execute("""
                        SELECT COUNT(*), COALESCE(SUM(cnt - 1), 0)
                        FROM (
                            SELECT COUNT(*) AS cnt
                            FROM cognitive_memories
                            WHERE content_hash IS NOT NULL
                            GROUP BY project_code, content_hash
                            HAVING COUNT(*) > 1
                        ) d;
                    """)
                dr = cur.fetchone()
                dup_groups, dup_extra = int(dr[0] or 0), int(dr[1] or 0)
            except Exception:
                conn.rollback()

            # Archive count (if table exists)
            archive_rows = 0
            try:
                if safe_proj:
                    cur.execute("SELECT COUNT(*) FROM cognitive_memories_archive WHERE project_code = %s;", (safe_proj,))
                else:
                    cur.execute("SELECT COUNT(*) FROM cognitive_memories_archive;")
                archive_rows = int(cur.fetchone()[0] or 0)
            except Exception:
                conn.rollback()

            # WikiSkill embeddings summary
            wiki_total, wiki_v2 = 0, 0
            try:
                cur.execute("SELECT COUNT(*), COUNT(*) FILTER (WHERE embedding_v2 IS NOT NULL) FROM wiki_skill_embeddings;")
                wr = cur.fetchone()
                wiki_total, wiki_v2 = int(wr[0] or 0), int(wr[1] or 0)
            except Exception:
                conn.rollback()

            hnsw_info = _get_hnsw_index_info(cur)
        finally:
            cur.close()

    return {
        "status": "ok",
        "scope_project": safe_proj or "ALL",
        "embedding_spec": {
            "model": settings.EMBEDDING_MODEL,
            "dim": int(settings.EMBEDDING_DIM),
            "column": "embedding_v2",
        },
        "cognitive_memories": {
            "total_rows": total,
            "v2_rows": v2_rows,
            "legacy_only_rows": legacy_only,
            "unembedded_rows": unembedded,
            "pct_v2": round((v2_rows / total) * 100.0, 2) if total else 100.0,
            "duplicate_groups": dup_groups,
            "duplicate_extra_rows": dup_extra,
            "archive_rows": archive_rows,
        },
        "wiki_skill_embeddings": {
            "total_rows": wiki_total,
            "v2_rows": wiki_v2,
            "pct_v2": round((wiki_v2 / wiki_total) * 100.0, 2) if wiki_total else 100.0,
        },
        "hnsw": hnsw_info,
        "backfill": get_backfill_status(),
        "projects": projects_breakdown,
    }


def get_backfill_status() -> dict[str, Any]:
    with _backfill_lock:
        return dict(_backfill_state)


def cancel_backfill() -> dict[str, Any]:
    with _backfill_lock:
        if _backfill_state["status"] != "RUNNING":
            return {"status": "not_running", "backfill": dict(_backfill_state)}
        _backfill_cancel_event.set()
        return {"status": "cancel_requested", "backfill": dict(_backfill_state)}


def _run_backfill_loop(
    project_code: Optional[str],
    batch_size: int,
    max_rows: int,
    sleep_ms: int,
    actor: str,
) -> dict[str, Any]:
    t0 = time.perf_counter()
    processed = 0
    batches = 0
    last_err: Optional[str] = None
    final_status = "COMPLETED"
    advisory_conn = None

    try:
        # Cross-process single-flight guard via PostgreSQL session advisory lock
        advisory_conn = psycopg2.connect(settings.DB_URL)
        with advisory_conn.cursor() as acur:
            acur.execute("SELECT pg_try_advisory_lock(hashtext('locomo_memory_backfill_v2'));")
            if not bool(acur.fetchone()[0]):
                raise RuntimeError("Backfill advisory lock sedang dipegang proses lain.")

        with db_connection(register=False) as conn:
            cur = conn.cursor()
            try:
                if project_code:
                    cur.execute(
                        "SELECT COUNT(*) FROM cognitive_memories WHERE embedding_v2 IS NULL AND project_code = %s;",
                        (project_code,),
                    )
                else:
                    cur.execute("SELECT COUNT(*) FROM cognitive_memories WHERE embedding_v2 IS NULL;")
                remaining = int(cur.fetchone()[0] or 0)
            finally:
                cur.close()

        target = min(remaining, max_rows) if max_rows > 0 else remaining
        with _backfill_lock:
            _backfill_state["target_rows"] = target

        while processed < target:
            if _backfill_cancel_event.is_set():
                final_status = "CANCELLED"
                break

            lim = min(batch_size, target - processed)
            with db_connection(register=False) as conn:
                cur = conn.cursor()
                try:
                    if project_code:
                        cur.execute("""
                            SELECT id::text, content
                            FROM cognitive_memories
                            WHERE embedding_v2 IS NULL AND project_code = %s
                            ORDER BY created_at DESC NULLS LAST, id ASC
                            LIMIT %s;
                        """, (project_code, lim))
                    else:
                        cur.execute("""
                            SELECT id::text, content
                            FROM cognitive_memories
                            WHERE embedding_v2 IS NULL
                            ORDER BY created_at DESC NULLS LAST, id ASC
                            LIMIT %s;
                        """, (lim,))
                    rows = cur.fetchall()
                finally:
                    cur.close()

            if not rows:
                break

            embs = _embed_batch_ollama([r[1] or "" for r in rows])

            with db_connection() as conn:
                cur = conn.cursor()
                try:
                    for (row_id, content), vec in zip(rows, embs):
                        chash = _content_hash(content or "")
                        cur.execute("""
                            UPDATE cognitive_memories
                            SET embedding_v2 = %s,
                                embedding_v2_model = %s,
                                content_hash = COALESCE(content_hash, %s)
                            WHERE id = %s::uuid;
                        """, (vec, settings.EMBEDDING_MODEL, chash, row_id))
                    conn.commit()
                except Exception:
                    conn.rollback()
                    raise
                finally:
                    cur.close()

            processed += len(rows)
            batches += 1
            elapsed = max(time.perf_counter() - t0, 0.001)
            rate = processed / elapsed
            eta = int((target - processed) / rate) if rate > 0 and processed < target else 0
            with _backfill_lock:
                _backfill_state["processed_rows"] = processed
                _backfill_state["batches_completed"] = batches
                _backfill_state["rate_rows_s"] = round(rate, 2)
                _backfill_state["eta_s"] = eta

            if sleep_ms > 0 and processed < target:
                if _backfill_cancel_event.wait(sleep_ms / 1000.0):
                    final_status = "CANCELLED"
                    break

    except Exception as exc:
        final_status = "FAILED"
        last_err = str(exc)
        logger.warning("[Memory Backfill FAILED] project=%s actor=%s err=%s", project_code, actor, exc)
    finally:
        if advisory_conn is not None:
            try:
                with advisory_conn.cursor() as acur:
                    acur.execute("SELECT pg_advisory_unlock(hashtext('locomo_memory_backfill_v2'));")
            except Exception:
                pass
            try:
                advisory_conn.close()
            except Exception:
                pass

    with _backfill_lock:
        _backfill_state["status"] = final_status
        _backfill_state["finished_at"] = _now_iso()
        _backfill_state["last_error"] = last_err
        _backfill_state["eta_s"] = 0 if final_status == "COMPLETED" else _backfill_state["eta_s"]
        result = dict(_backfill_state)
    return result


def start_backfill(
    project_code: Optional[str] = None,
    batch_size: int = 16,
    max_rows: int = 100,
    sleep_ms: int = 50,
    actor: str = "api",
    run_async: bool = True,
) -> dict[str, Any]:
    global _backfill_thread
    safe_proj = validate_project_code(project_code, allow_global=False) if project_code else None
    batch_size = min(max(int(batch_size), 1), 64)
    max_rows = max(int(max_rows), 0)
    sleep_ms = min(max(int(sleep_ms), 0), 5000)

    with _backfill_lock:
        if _backfill_state["status"] == "RUNNING":
            raise HTTPException(
                status_code=409,
                detail="Worker backfill cognitive_memories sedang berjalan (single-flight lock aktif).",
            )
        _backfill_cancel_event.clear()
        _backfill_state.update({
            "status": "RUNNING",
            "project_code": safe_proj,
            "batch_size": batch_size,
            "max_rows": max_rows,
            "target_rows": 0,
            "processed_rows": 0,
            "batches_completed": 0,
            "rate_rows_s": 0.0,
            "eta_s": None,
            "started_at": _now_iso(),
            "finished_at": None,
            "last_error": None,
            "triggered_by": actor,
        })

    if not run_async:
        return _run_backfill_loop(safe_proj, batch_size, max_rows, sleep_ms, actor)

    _backfill_thread = threading.Thread(
        target=_run_backfill_loop,
        args=(safe_proj, batch_size, max_rows, sleep_ms, actor),
        daemon=True,
        name="locomo-memory-backfill",
    )
    _backfill_thread.start()
    return get_backfill_status()


def resolve_memories(
    action: str,
    project_code: Optional[str] = None,
    ids: Optional[list[str]] = None,
    reason: str = "MANUAL",
    note: Optional[str] = None,
    max_rows: int = 200,
    actor: str = "api",
) -> dict[str, Any]:
    """Soft-delete (`deduplicate` / `archive`) into `cognitive_memories_archive` or `reembed`."""
    act = (action or "").strip().lower()
    if act not in {"deduplicate", "archive", "reembed"}:
        raise HTTPException(status_code=422, detail="action harus 'deduplicate', 'archive', atau 'reembed'.")

    safe_proj = validate_project_code(project_code, allow_global=False) if project_code else None
    max_rows = min(max(int(max_rows), 1), 5000)
    batch_id = f"mb-{datetime.now(timezone.utc).strftime('%Y%m%d%H%M%S')}-{uuid.uuid4().hex[:8]}"

    if act == "archive":
        if not ids:
            raise HTTPException(status_code=422, detail="ids wajib diisi untuk action='archive'.")
        clean_ids = _parse_uuids(ids)
        arc_reason = reason.upper() if reason.upper() in {"DEDUP", "NOISE", "MANUAL"} else "MANUAL"
        with db_connection(register=False) as conn:
            cur = conn.cursor()
            try:
                if safe_proj:
                    cur.execute("""
                        WITH moved AS (
                            DELETE FROM cognitive_memories
                            WHERE id = ANY(%s::uuid[]) AND project_code = %s
                            RETURNING id, project_code, memory_type, content, metadata,
                                      content_hash, embedding_model, embedding_v2_model,
                                      embedding_version, created_at
                        )
                        INSERT INTO cognitive_memories_archive (
                            original_id, project_code, memory_type, content, metadata,
                            content_hash, embedding_model, embedding_v2_model,
                            embedding_version, original_created_at,
                            archive_reason, archive_note, archived_by, restore_batch_id
                        )
                        SELECT id, project_code, memory_type, content, metadata,
                               content_hash, embedding_model, embedding_v2_model,
                               embedding_version, created_at,
                               %s, %s, %s, %s
                        FROM moved;
                    """, (clean_ids, safe_proj, arc_reason, note, actor, batch_id))
                else:
                    cur.execute("""
                        WITH moved AS (
                            DELETE FROM cognitive_memories
                            WHERE id = ANY(%s::uuid[])
                            RETURNING id, project_code, memory_type, content, metadata,
                                      content_hash, embedding_model, embedding_v2_model,
                                      embedding_version, created_at
                        )
                        INSERT INTO cognitive_memories_archive (
                            original_id, project_code, memory_type, content, metadata,
                            content_hash, embedding_model, embedding_v2_model,
                            embedding_version, original_created_at,
                            archive_reason, archive_note, archived_by, restore_batch_id
                        )
                        SELECT id, project_code, memory_type, content, metadata,
                               content_hash, embedding_model, embedding_v2_model,
                               embedding_version, created_at,
                               %s, %s, %s, %s
                        FROM moved;
                    """, (clean_ids, arc_reason, note, actor, batch_id))
                archived_count = int(cur.rowcount or 0)
                conn.commit()
            except Exception:
                conn.rollback()
                raise
            finally:
                cur.close()
        return {
            "status": "success",
            "action": "archive",
            "archived_count": archived_count,
            "restore_batch_id": batch_id,
            "project_code": safe_proj,
        }

    if act == "deduplicate":
        if not safe_proj:
            raise HTTPException(status_code=422, detail="project_code wajib diisi untuk action='deduplicate'.")
        with db_connection(register=False) as conn:
            cur = conn.cursor()
            try:
                cur.execute("""
                    WITH ranked AS (
                        SELECT id,
                               ROW_NUMBER() OVER (
                                   PARTITION BY project_code, COALESCE(content_hash, md5(content))
                                   ORDER BY (embedding_v2 IS NOT NULL) DESC, created_at DESC NULLS LAST, id DESC
                               ) AS rn
                        FROM cognitive_memories
                        WHERE project_code = %s
                    ),
                    to_archive AS (
                        SELECT id FROM ranked WHERE rn > 1 LIMIT %s
                    ),
                    moved AS (
                        DELETE FROM cognitive_memories
                        WHERE id IN (SELECT id FROM to_archive)
                        RETURNING id, project_code, memory_type, content, metadata,
                                  content_hash, embedding_model, embedding_v2_model,
                                  embedding_version, created_at
                    )
                    INSERT INTO cognitive_memories_archive (
                        original_id, project_code, memory_type, content, metadata,
                        content_hash, embedding_model, embedding_v2_model,
                        embedding_version, original_created_at,
                        archive_reason, archive_note, archived_by, restore_batch_id
                    )
                    SELECT id, project_code, memory_type, content, metadata,
                           content_hash, embedding_model, embedding_v2_model,
                           embedding_version, created_at,
                           'DEDUP', %s, %s, %s
                    FROM moved;
                """, (safe_proj, max_rows, note or "Deduplicated by content_hash/md5", actor, batch_id))
                archived_count = int(cur.rowcount or 0)
                conn.commit()
            except Exception:
                conn.rollback()
                raise
            finally:
                cur.close()
        return {
            "status": "success",
            "action": "deduplicate",
            "archived_count": archived_count,
            "restore_batch_id": batch_id,
            "project_code": safe_proj,
        }

    # act == "reembed"
    with db_connection(register=False) as conn:
        cur = conn.cursor()
        try:
            if ids:
                clean_ids = _parse_uuids(ids)
                cur.execute(
                    "SELECT id::text, content FROM cognitive_memories WHERE id = ANY(%s::uuid[]) LIMIT %s;",
                    (clean_ids, max_rows),
                )
            elif safe_proj:
                cur.execute(
                    "SELECT id::text, content FROM cognitive_memories WHERE project_code = %s ORDER BY created_at DESC NULLS LAST LIMIT %s;",
                    (safe_proj, max_rows),
                )
            else:
                raise HTTPException(status_code=422, detail="Isi ids atau project_code untuk action='reembed'.")
            rows = cur.fetchall()
        finally:
            cur.close()

    if not rows:
        return {"status": "success", "action": "reembed", "reembedded_count": 0, "project_code": safe_proj}

    reembedded = 0
    for i in range(0, len(rows), 16):
        chunk = rows[i:i + 16]
        embs = _embed_batch_ollama([r[1] or "" for r in chunk])
        with db_connection() as conn:
            cur = conn.cursor()
            try:
                for (row_id, content), vec in zip(chunk, embs):
                    cur.execute("""
                        UPDATE cognitive_memories
                        SET embedding_v2 = %s,
                            embedding_v2_model = %s,
                            content_hash = %s
                        WHERE id = %s::uuid;
                    """, (vec, settings.EMBEDDING_MODEL, _content_hash(content or ""), row_id))
                conn.commit()
                reembedded += len(chunk)
            except Exception:
                conn.rollback()
                raise
            finally:
                cur.close()

    return {
        "status": "success",
        "action": "reembed",
        "reembedded_count": reembedded,
        "embedding_model": settings.EMBEDDING_MODEL,
        "dim": int(settings.EMBEDDING_DIM),
        "project_code": safe_proj,
    }


def list_archived_memories(
    project_code: Optional[str] = None,
    batch_id: Optional[str] = None,
    limit: int = 50,
) -> dict[str, Any]:
    safe_proj = validate_project_code(project_code, allow_global=False) if project_code else None
    limit = min(max(int(limit), 1), 200)
    clauses: list[str] = []
    params: list[Any] = []
    if safe_proj:
        clauses.append("project_code = %s")
        params.append(safe_proj)
    if batch_id:
        clauses.append("restore_batch_id = %s")
        params.append(batch_id)
    where_sql = ("WHERE " + " AND ".join(clauses)) if clauses else ""
    params.append(limit)

    with db_connection(register=False) as conn:
        cur = conn.cursor()
        try:
            cur.execute(f"""
                SELECT archive_id, original_id::text, project_code, memory_type,
                       LEFT(content, 240), content_hash, archive_reason, archive_note,
                       archived_by, restore_batch_id, archived_at
                FROM cognitive_memories_archive
                {where_sql}
                ORDER BY archived_at DESC
                LIMIT %s;
            """, tuple(params))
            items = [
                {
                    "archive_id": int(r[0]),
                    "original_id": r[1],
                    "project_code": r[2],
                    "memory_type": r[3],
                    "content_preview": r[4],
                    "content_hash": r[5],
                    "archive_reason": r[6],
                    "archive_note": r[7],
                    "archived_by": r[8],
                    "restore_batch_id": r[9],
                    "archived_at": str(r[10]),
                }
                for r in cur.fetchall()
            ]
        finally:
            cur.close()
    return {"status": "success", "count": len(items), "items": items}


def restore_archived_memories(
    original_ids: Optional[list[str]] = None,
    batch_id: Optional[str] = None,
    reembed: bool = True,
    actor: str = "api",
) -> dict[str, Any]:
    if not original_ids and not batch_id:
        raise HTTPException(status_code=422, detail="Isi original_ids atau batch_id untuk restore.")

    with db_connection(register=False) as conn:
        cur = conn.cursor()
        try:
            if batch_id:
                cur.execute("""
                    SELECT archive_id, original_id::text, project_code, memory_type,
                           content, metadata, content_hash, embedding_model,
                           embedding_version, original_created_at
                    FROM cognitive_memories_archive
                    WHERE restore_batch_id = %s
                    ORDER BY archive_id ASC;
                """, (batch_id,))
            else:
                clean_ids = _parse_uuids(original_ids or [])
                cur.execute("""
                    SELECT archive_id, original_id::text, project_code, memory_type,
                           content, metadata, content_hash, embedding_model,
                           embedding_version, original_created_at
                    FROM cognitive_memories_archive
                    WHERE original_id = ANY(%s::uuid[])
                    ORDER BY archive_id ASC;
                """, (clean_ids,))
            rows = cur.fetchall()
            if not rows:
                return {"status": "success", "restored_count": 0, "reembedded_count": 0, "actor": actor}

            restored_ids: list[str] = []
            archive_ids_to_drop: list[int] = []
            for r in rows:
                arc_id, orig_id, p_code, m_type, content, meta, chash, emb_model, emb_ver, orig_created = r
                cur.execute("""
                    INSERT INTO cognitive_memories (
                        id, project_code, memory_type, content, metadata,
                        content_hash, embedding_model, embedding_version, created_at
                    )
                    VALUES (%s::uuid, %s, %s, %s, %s, %s, COALESCE(%s, 'qwen2.5:1.5b-legacy'), %s, COALESCE(%s, NOW()))
                    ON CONFLICT (id) DO NOTHING
                    RETURNING id::text;
                """, (orig_id, p_code, m_type or "note", content or "", Json(meta or {}), chash or _content_hash(content or ""), emb_model, emb_ver or 2, orig_created))
                if cur.fetchone():
                    restored_ids.append(orig_id)
                archive_ids_to_drop.append(int(arc_id))

            cur.execute("DELETE FROM cognitive_memories_archive WHERE archive_id = ANY(%s);", (archive_ids_to_drop,))
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            cur.close()

    reembedded = 0
    if reembed and restored_ids:
        res_re = resolve_memories(action="reembed", ids=restored_ids, max_rows=len(restored_ids), actor=actor)
        reembedded = int(res_re.get("reembedded_count", 0))

    return {
        "status": "success",
        "restored_count": len(restored_ids),
        "reembedded_count": reembedded,
        "restored_ids": restored_ids,
        "actor": actor,
    }


def build_hnsw_v2_index(m: int = 16, ef_construction: int = 64) -> dict[str, Any]:
    """Create HNSW index on `cognitive_memories.embedding_v2` using CONCURRENTLY (autocommit)."""
    m = min(max(int(m), 4), 64)
    ef_construction = min(max(int(ef_construction), 16), 256)

    with db_connection(register=False) as conn:
        cur = conn.cursor()
        try:
            info = _get_hnsw_index_info(cur)
            if info["hnsw_v2_ready"]:
                return {"status": "already_exists", "hnsw": info}
        finally:
            cur.close()

    # CREATE INDEX CONCURRENTLY must run outside a transaction block
    raw_conn = psycopg2.connect(settings.DB_URL)
    raw_conn.autocommit = True
    try:
        with raw_conn.cursor() as cur:
            # Drop stale INVALID index if a previous CONCURRENTLY build failed
            cur.execute("""
                SELECT 1
                FROM pg_class c
                JOIN pg_namespace n ON n.oid = c.relnamespace
                JOIN pg_index idx ON idx.indexrelid = c.oid
                WHERE n.nspname = 'public' AND c.relname = %s AND NOT idx.indisvalid;
            """, (_HNSW_V2_INDEX_NAME,))
            if cur.fetchone():
                cur.execute(f"DROP INDEX CONCURRENTLY IF EXISTS public.{_HNSW_V2_INDEX_NAME};")

            cur.execute(f"""
                CREATE INDEX CONCURRENTLY IF NOT EXISTS {_HNSW_V2_INDEX_NAME}
                ON cognitive_memories
                USING hnsw (embedding_v2 vector_cosine_ops)
                WITH (m = {m}, ef_construction = {ef_construction});
            """)
            info = _get_hnsw_index_info(cur)
    finally:
        raw_conn.close()

    return {"status": "created", "hnsw": info}


def get_changelog_entries(project_code: str, limit: int = 50) -> dict[str, Any]:
    safe_code = validate_project_code(project_code, allow_global=False)
    limit = min(max(int(limit), 1), 200)
    with db_connection(register=False) as conn:
        cur = conn.cursor()
        try:
            cur.execute("""
                SELECT id, agent_name, message, created_at
                FROM changelog
                WHERE project_code = %s
                ORDER BY created_at DESC, id DESC
                LIMIT %s;
            """, (safe_code, limit))
            rows = [
                {"id": str(r[0]), "agent_name": r[1], "message": r[2], "created_at": str(r[3])}
                for r in cur.fetchall()
            ]
        finally:
            cur.close()
    return {"status": "success", "project_code": safe_code, "count": len(rows), "entries": rows}


def rollback_cortex_from_backup(
    locomo_home: str,
    project_code: str,
    filename: str,
    actor: str,
) -> dict[str, Any]:
    safe_code = validate_project_code(project_code, allow_global=True)
    backups = list_backups(locomo_home, safe_code)
    match = next((b for b in backups if b["filename"] == filename), None)
    if not match:
        raise HTTPException(status_code=404, detail=f"Backup '{filename}' tidak ditemukan untuk '{safe_code}'.")
    backup_path = Path(match["path"]).resolve()
    if not backup_path.is_file():
        raise HTTPException(status_code=404, detail="File backup tidak tersedia di disk.")
    try:
        with open(backup_path, "r", encoding="utf-8") as f:
            state = json.load(f)
    except json.JSONDecodeError as exc:
        raise HTTPException(status_code=500, detail=f"File backup '{filename}' korup (JSON error): {exc}") from exc
    state["last_agent"] = actor
    state["last_agent_at"] = datetime.now().isoformat()
    state["last_updated"] = datetime.now().isoformat()
    write_cortex_atomic(locomo_home, safe_code, state)
    return {"status": "rolled_back", "project_code": safe_code, "restored_from": filename, "cortex": state}
