"""domains/graph/service.py — Multi-Project Apache AGE Graph & Hybrid GraphRAG Service.

Architecture principles:
  - Single canonical graph `locomo_kg` (anti-catalog-bloat for 100s-1000s of projects).
  - Every vertex & edge carries `project_code` + `workspace_code` + `canonical_key`.
  - Zero-bleed isolation by default: `scope="workspace"` expands across siblings ONLY
    when `os_projects.context_boundary.cross_project_read` is True.
  - O(1) incremental delta sync via `graph_sync_state` content_sha256.
  - Graceful fallback to `symbols.json` + SQL/pgvector when `age` is not installed.
"""
from __future__ import annotations

import hashlib
import json
import logging
import os
import re
from typing import Any, Dict, List, Optional, Tuple

from fastapi import HTTPException

from domains.cortex.hierarchy import validate_db_project_code
from domains.graph.age_client import age_session, execute_cypher, is_age_available

logger = logging.getLogger(__name__)

_BATCH_SIZE = 200


def _tokenize(text: Optional[str]) -> List[str]:
    if not text:
        return []
    return [t for t in re.findall(r"[A-Za-z0-9_]{2,}", text.lower()) if len(t) >= 2]


def _chunked(items: List[Dict[str, Any]], size: int = _BATCH_SIZE):
    for i in range(0, len(items), size):
        yield items[i : i + size]


def resolve_project_workspace_context(conn, project_code: str) -> Dict[str, Any]:
    """Resolve root `workspace_code`, `project_role`, and `context_boundary` for a project."""
    safe_code = validate_db_project_code(project_code)
    with conn.cursor() as cur:
        cur.execute(
            """
            WITH RECURSIVE to_root AS (
                SELECT project_code, parent_project_code,
                       COALESCE(project_role, 'standalone') AS project_role,
                       COALESCE(context_boundary, '{}'::jsonb) AS context_boundary,
                       0 AS depth,
                       ARRAY[project_code]::text[] AS visited
                FROM os_projects
                WHERE project_code = %s

                UNION ALL

                SELECT p.project_code, p.parent_project_code,
                       COALESCE(p.project_role, 'standalone'),
                       COALESCE(p.context_boundary, '{}'::jsonb),
                       r.depth + 1,
                       r.visited || p.project_code::text
                FROM os_projects p
                JOIN to_root r ON p.project_code = r.parent_project_code
                WHERE NOT (p.project_code::text = ANY(r.visited))
                  AND r.depth < 8
            )
            SELECT project_code, parent_project_code, project_role, context_boundary, depth
            FROM to_root
            ORDER BY depth ASC;
            """,
            (safe_code,),
        )
        rows = cur.fetchall()

    if not rows:
        return {
            "exists": False,
            "project_code": safe_code,
            "workspace_code": safe_code,
            "project_role": "standalone",
            "cross_project_read": False,
        }

    self_row = rows[0]
    root_row = rows[-1]
    boundary = self_row[3] if isinstance(self_row[3], dict) else {}
    return {
        "exists": True,
        "project_code": safe_code,
        "workspace_code": root_row[0],
        "project_role": self_row[2],
        "parent_project_code": self_row[1],
        "cross_project_read": bool(boundary.get("cross_project_read", False)),
    }


def _compute_payload_sha256(payload: Any) -> str:
    raw = json.dumps(payload, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def _upsert_sync_state(
    conn,
    project_code: str,
    source_type: str,
    workspace_code: str,
    content_sha256: str,
    node_count: int,
    edge_count: int,
    commit_sha: Optional[str] = None,
) -> None:
    try:
        with conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO graph_sync_state (
                    project_code, source_type, workspace_code, content_sha256,
                    node_count, edge_count, commit_sha, synced_at
                )
                VALUES (%s, %s, %s, %s, %s, %s, %s, NOW())
                ON CONFLICT (project_code, source_type) DO UPDATE SET
                    workspace_code = EXCLUDED.workspace_code,
                    content_sha256 = EXCLUDED.content_sha256,
                    node_count     = EXCLUDED.node_count,
                    edge_count     = EXCLUDED.edge_count,
                    commit_sha     = COALESCE(EXCLUDED.commit_sha, graph_sync_state.commit_sha),
                    synced_at      = NOW();
                """,
                (project_code, source_type, workspace_code, content_sha256, node_count, edge_count, commit_sha),
            )
    except Exception as exc:
        logger.debug("graph_sync_state upsert skipped: %s", exc)
        try:
            conn.rollback()
        except Exception:
            pass


def _is_unchanged_sync(conn, project_code: str, source_type: str, content_sha256: str) -> bool:
    try:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT content_sha256 FROM graph_sync_state WHERE project_code = %s AND source_type = %s;",
                (project_code, source_type),
            )
            row = cur.fetchone()
            return bool(row and row[0] == content_sha256)
    except Exception:
        try:
            conn.rollback()
        except Exception:
            pass
        return False


def sync_code_graph_to_age(
    conn,
    project_code: str,
    symbols_data: Dict[str, Any],
    commit_sha: Optional[str] = None,
    force: bool = False,
) -> Dict[str, Any]:
    """Incrementally project `symbols.json` nodes + edges into Apache AGE `locomo_kg`."""
    safe_code = validate_db_project_code(project_code)
    symbols = list((symbols_data or {}).get("symbols") or [])
    edges = list((symbols_data or {}).get("edges") or [])

    if not symbols and not edges:
        return {"status": "skipped_empty", "project_code": safe_code}

    ctx = resolve_project_workspace_context(conn, safe_code)
    if not ctx["exists"]:
        return {"status": "skipped_unregistered_project", "project_code": safe_code}

    ws_code = ctx["workspace_code"]
    digest = _compute_payload_sha256({"symbols": symbols, "edges": edges})
    if not force and _is_unchanged_sync(conn, safe_code, "code_graph", digest):
        return {
            "status": "unchanged_skipped",
            "project_code": safe_code,
            "workspace_code": ws_code,
            "content_sha256": digest,
        }

    if not is_age_available(conn):
        return {
            "status": "skipped_age_unavailable",
            "project_code": safe_code,
            "workspace_code": ws_code,
            "symbol_count": len(symbols),
            "edge_count": len(edges),
        }

    # Prepare deduplicated File and Symbol batches
    files_map: Dict[str, Dict[str, Any]] = {}
    sym_rows: List[Dict[str, Any]] = []
    sym_by_file_name: Dict[tuple[str, str], str] = {}
    sym_by_name: Dict[str, List[str]] = {}
    sym_by_short: Dict[str, List[str]] = {}
    for s in symbols:
        fpath = str(s.get("file") or "").strip()
        name = str(s.get("name") or "").strip()
        kind = str(s.get("kind") or "symbol").strip()
        if not fpath or not name:
            continue
        f_key = f"file:{safe_code}:{fpath}"
        files_map.setdefault(f_key, {
            "ckey": f_key,
            "path": fpath,
            "project_code": safe_code,
            "workspace_code": ws_code,
        })
        ckey = f"sym:{safe_code}:{fpath}:{kind}:{name}"
        sym_rows.append({
            "ckey": ckey,
            "fkey": f_key,
            "name": name,
            "kind": kind,
            "file": fpath,
            "line": int(s.get("line") or 0),
            "project_code": safe_code,
            "workspace_code": ws_code,
        })
        sym_by_file_name[(fpath, name)] = ckey
        sym_by_name.setdefault(name, []).append(ckey)
        sym_by_short.setdefault(name.rsplit(".", 1)[-1], []).append(ckey)

    def _resolve_target_sym(src_file: str, target_name: str) -> Optional[str]:
        if (src_file, target_name) in sym_by_file_name:
            return sym_by_file_name[(src_file, target_name)]
        exact = sym_by_name.get(target_name)
        if exact and len(exact) == 1:
            return exact[0]
        short = sym_by_short.get(target_name)
        if short and len(short) == 1:
            return short[0]
        return None

    import_rows: List[Dict[str, Any]] = []
    inherit_rows: List[Dict[str, Any]] = []
    call_rows: List[Dict[str, Any]] = []
    asset_rows: List[Dict[str, Any]] = []
    route_rows: List[Dict[str, Any]] = []
    seen_calls: set[tuple[str, str]] = set()
    seen_assets: set[tuple[str, str]] = set()
    seen_routes: set[tuple[str, str, str]] = set()
    for e in edges:
        etype = str(e.get("type") or "").upper()
        src_file = str(e.get("source_file") or "").strip()
        if not src_file:
            continue
        src_fkey = f"file:{safe_code}:{src_file}"
        if etype == "IMPORTS":
            mod = str(e.get("target_module") or "").strip()
            if mod:
                import_rows.append({
                    "src_fkey": src_fkey,
                    "dst_fkey": f"mod:{safe_code}:{mod}",
                    "module": mod,
                    "line": int(e.get("line") or 0),
                    "project_code": safe_code,
                    "workspace_code": ws_code,
                })
        elif etype == "USES_ASSET":
            asset = str(e.get("target_module") or "").strip()
            if asset:
                dst_fkey = f"asset:{safe_code}:{asset}"
                key = (src_fkey, dst_fkey)
                if key not in seen_assets:
                    seen_assets.add(key)
                    asset_rows.append({
                        "src_fkey": src_fkey,
                        "dst_fkey": dst_fkey,
                        "asset": asset,
                        "asset_kind": str(e.get("asset_kind") or "asset"),
                        "line": int(e.get("line") or 0),
                        "project_code": safe_code,
                        "workspace_code": ws_code,
                    })
        elif etype == "INHERITS":
            src_sym = str(e.get("source_symbol") or "").strip()
            dst_sym = str(e.get("target_symbol") or "").strip()
            if src_sym and dst_sym:
                inherit_rows.append({
                    "src_ckey": sym_by_file_name.get((src_file, src_sym), f"sym:{safe_code}:{src_file}:class:{src_sym}"),
                    "dst_name": dst_sym,
                    "project_code": safe_code,
                    "workspace_code": ws_code,
                })
        elif etype == "CALLS":
            src_sym = str(e.get("source_symbol") or "").strip()
            dst_sym = str(e.get("target_symbol") or "").strip()
            if src_sym and dst_sym:
                src_ckey = sym_by_file_name.get((src_file, src_sym))
                dst_ckey = _resolve_target_sym(src_file, dst_sym)
                if src_ckey and dst_ckey and src_ckey != dst_ckey:
                    pair = (src_ckey, dst_ckey)
                    if pair not in seen_calls:
                        seen_calls.add(pair)
                        call_rows.append({
                            "src_ckey": src_ckey,
                            "dst_ckey": dst_ckey,
                            "line": int(e.get("line") or 0),
                            "project_code": safe_code,
                            "workspace_code": ws_code,
                        })
        elif etype == "ROUTES_TO":
            target_sym = str(e.get("target_symbol") or "").strip()
            http_method = str(e.get("http_method") or "").upper().strip()
            route_path = str(e.get("route_path") or "").strip()
            if target_sym and http_method:
                dst_ckey = _resolve_target_sym(src_file, target_sym)
                if dst_ckey:
                    rkey = (http_method, route_path, dst_ckey)
                    if rkey not in seen_routes:
                        seen_routes.add(rkey)
                        route_rows.append({
                            "src_fkey": src_fkey,
                            "dst_ckey": dst_ckey,
                            "http_method": http_method,
                            "route_path": route_path,
                            "line": int(e.get("line") or 0),
                            "project_code": safe_code,
                            "workspace_code": ws_code,
                        })

    with age_session(conn, timeout_ms=10000):
        # 1. Project node
        execute_cypher(
            conn,
            """
            MERGE (p:Project {canonical_key: $ckey})
            SET p.project_code = $project_code,
                p.workspace_code = $workspace_code,
                p.project_role = $project_role
            """,
            {
                "ckey": f"proj:{safe_code}",
                "project_code": safe_code,
                "workspace_code": ws_code,
                "project_role": ctx["project_role"],
            },
            columns=(("p", "agtype"),),
        )

        # 2. Files + CONTAINS_FILE
        file_list = list(files_map.values())
        for batch in _chunked(file_list):
            execute_cypher(
                conn,
                """
                MATCH (p:Project {canonical_key: $p_ckey})
                UNWIND $batch AS row
                MERGE (f:File {canonical_key: row.ckey})
                SET f.path = row.path,
                    f.is_external = false,
                    f.sync_gen = $digest,
                    f.project_code = row.project_code,
                    f.workspace_code = row.workspace_code
                MERGE (p)-[:CONTAINS_FILE]->(f)
                """,
                {"p_ckey": f"proj:{safe_code}", "digest": digest, "batch": batch},
                columns=(("f", "agtype"),),
            )

        # 3. Symbols + DEFINES
        for batch in _chunked(sym_rows):
            execute_cypher(
                conn,
                """
                UNWIND $batch AS row
                MATCH (f:File {canonical_key: row.fkey})
                MERGE (s:Symbol {canonical_key: row.ckey})
                SET s.name = row.name,
                    s.kind = row.kind,
                    s.file = row.file,
                    s.line = row.line,
                    s.sync_gen = $digest,
                    s.project_code = row.project_code,
                    s.workspace_code = row.workspace_code
                MERGE (f)-[:DEFINES]->(s)
                """,
                {"digest": digest, "batch": batch},
                columns=(("s", "agtype"),),
            )

        # 4. IMPORTS edges (File -> File/Module placeholder)
        for batch in _chunked(import_rows):
            execute_cypher(
                conn,
                """
                UNWIND $batch AS row
                MATCH (src:File {canonical_key: row.src_fkey})
                MERGE (dst:File {canonical_key: row.dst_fkey})
                SET dst.path = coalesce(dst.path, row.module),
                    dst.is_external = coalesce(dst.is_external, true),
                    dst.sync_gen = $digest,
                    dst.project_code = row.project_code,
                    dst.workspace_code = row.workspace_code
                MERGE (src)-[r:IMPORTS]->(dst)
                SET r.line = row.line,
                    r.project_code = row.project_code
                """,
                {"digest": digest, "batch": batch},
                columns=(("r", "agtype"),),
            )

        # 5. INHERITS edges (best-effort match by target symbol name within project)
        for batch in _chunked(inherit_rows):
            execute_cypher(
                conn,
                """
                UNWIND $batch AS row
                MATCH (src:Symbol {canonical_key: row.src_ckey})
                MATCH (dst:Symbol {project_code: row.project_code, name: row.dst_name})
                MERGE (src)-[:INHERITS]->(dst)
                """,
                {"batch": batch},
                columns=(("src", "agtype"),),
            )

        # 5b. CALLS edges (pre-resolved canonical_key -> canonical_key within project)
        for batch in _chunked(call_rows):
            execute_cypher(
                conn,
                """
                UNWIND $batch AS row
                MATCH (src:Symbol {canonical_key: row.src_ckey})
                MATCH (dst:Symbol {canonical_key: row.dst_ckey})
                MERGE (src)-[r:CALLS]->(dst)
                SET r.line = row.line,
                    r.project_code = row.project_code
                """,
                {"batch": batch},
                columns=(("r", "agtype"),),
            )

        # 5c. USES_ASSET edges (File -> Asset placeholder)
        for batch in _chunked(asset_rows):
            execute_cypher(
                conn,
                """
                UNWIND $batch AS row
                MATCH (src:File {canonical_key: row.src_fkey})
                MERGE (dst:File {canonical_key: row.dst_fkey})
                SET dst.path = coalesce(dst.path, row.asset),
                    dst.is_external = true,
                    dst.asset_kind = row.asset_kind,
                    dst.sync_gen = $digest,
                    dst.project_code = row.project_code,
                    dst.workspace_code = row.workspace_code
                MERGE (src)-[r:USES_ASSET]->(dst)
                SET r.line = row.line,
                    r.project_code = row.project_code
                """,
                {"digest": digest, "batch": batch},
                columns=(("r", "agtype"),),
            )

        # 5d. ROUTES_TO edges (File -> handler Symbol with HTTP method & route path)
        for batch in _chunked(route_rows):
            execute_cypher(
                conn,
                """
                UNWIND $batch AS row
                MATCH (src:File {canonical_key: row.src_fkey})
                MATCH (dst:Symbol {canonical_key: row.dst_ckey})
                MERGE (src)-[r:ROUTES_TO {http_method: row.http_method, route_path: row.route_path}]->(dst)
                SET r.line = row.line,
                    r.project_code = row.project_code
                """,
                {"batch": batch},
                columns=(("r", "agtype"),),
            )

        # 6. Prune stale Symbol/File vertices deleted since previous sync
        execute_cypher(
            conn,
            """
            MATCH (s:Symbol {project_code: $project_code})
            WHERE coalesce(s.sync_gen, '') <> $digest
            DETACH DELETE s
            """,
            {"project_code": safe_code, "digest": digest},
            columns=(("s", "agtype"),),
        )
        execute_cypher(
            conn,
            """
            MATCH (f:File {project_code: $project_code})
            WHERE coalesce(f.sync_gen, '') <> $digest
            DETACH DELETE f
            """,
            {"project_code": safe_code, "digest": digest},
            columns=(("f", "agtype"),),
        )

    _upsert_sync_state(
        conn,
        project_code=safe_code,
        source_type="code_graph",
        workspace_code=ws_code,
        content_sha256=digest,
        node_count=len(file_list) + len(sym_rows),
        edge_count=len(sym_rows) + len(import_rows) + len(inherit_rows),
        commit_sha=commit_sha,
    )
    conn.commit()
    return {
        "status": "synced",
        "project_code": safe_code,
        "workspace_code": ws_code,
        "files_synced": len(file_list),
        "symbols_synced": len(sym_rows),
        "edges_synced": len(sym_rows) + len(import_rows) + len(inherit_rows),
        "content_sha256": digest,
    }


def sync_project_full_to_age(
    conn,
    project_code: str,
    locomo_home: str,
    *,
    include_hierarchy: bool = True,
    include_ontology: bool = True,
    include_memories: bool = True,
    force: bool = False,
) -> Dict[str, Any]:
    """Sync hierarchy, symbols.json, ontology entities, and top memories into `locomo_kg`."""
    safe_code = validate_db_project_code(project_code)
    ctx = resolve_project_workspace_context(conn, safe_code)
    if not ctx["exists"]:
        raise HTTPException(status_code=404, detail=f"Project '{safe_code}' tidak ditemukan di os_projects.")

    age_ok = is_age_available(conn)
    report: Dict[str, Any] = {
        "status": "success",
        "project_code": safe_code,
        "workspace_code": ctx["workspace_code"],
        "age_available": age_ok,
    }

    sym_path = os.path.join(locomo_home, "docs", safe_code, "symbols.json")
    if os.path.exists(sym_path):
        try:
            with open(sym_path, "r", encoding="utf-8", errors="ignore") as f:
                symbols_data = json.load(f) or {}
            report["code_graph"] = sync_code_graph_to_age(conn, safe_code, symbols_data, force=force)
        except Exception as exc:
            report["code_graph"] = {"status": "error", "detail": str(exc)}
    else:
        report["code_graph"] = {"status": "skipped_no_symbols_json"}

    if not age_ok:
        report["note"] = "Apache AGE extension belum terpasang di PostgreSQL; fallback relasional & symbols.json aktif."
        return report

    with age_session(conn, timeout_ms=8000):
        if include_hierarchy:
            ws_code = ctx["workspace_code"]
            if ctx["project_role"] == "subproject" and ws_code != safe_code:
                execute_cypher(
                    conn,
                    """
                    MERGE (w:Workspace {canonical_key: $w_ckey})
                    SET w.project_code = $ws_code, w.workspace_code = $ws_code
                    MERGE (p:Project {canonical_key: $p_ckey})
                    SET p.project_code = $proj_code, p.workspace_code = $ws_code, p.project_role = $role
                    MERGE (w)-[:OWNS_PROJECT]->(p)
                    """,
                    {
                        "w_ckey": f"ws:{ws_code}",
                        "p_ckey": f"proj:{safe_code}",
                        "ws_code": ws_code,
                        "proj_code": safe_code,
                        "role": ctx["project_role"],
                    },
                    columns=(("p", "agtype"),),
                )
            else:
                label = "Workspace" if ctx["project_role"] == "workspace" else "Project"
                pfx = "ws" if ctx["project_role"] == "workspace" else "proj"
                execute_cypher(
                    conn,
                    f"""
                    MERGE (n:{label} {{canonical_key: $ckey}})
                    SET n.project_code = $proj_code, n.workspace_code = $ws_code, n.project_role = $role
                    """,
                    {
                        "ckey": f"{pfx}:{safe_code}",
                        "proj_code": safe_code,
                        "ws_code": ws_code,
                        "role": ctx["project_role"],
                    },
                    columns=(("n", "agtype"),),
                )
            report["hierarchy_synced"] = True

        if include_ontology:
            try:
                from kernel.packs import load_all_packs
                packs = load_all_packs(project_code=safe_code, locomo_home=locomo_home)
                ent_rows = []
                for pack in packs.get("ontology") or []:
                    for ent in pack.entities:
                        ent_rows.append({
                            "ckey": f"ent:{safe_code}:{ent.name}",
                            "name": ent.name,
                            "source_of_truth": ent.source_of_truth,
                            "project_code": safe_code,
                            "workspace_code": ctx["workspace_code"],
                        })
                if ent_rows:
                    execute_cypher(
                        conn,
                        """
                        MATCH (p:Project {canonical_key: $p_ckey})
                        UNWIND $batch AS row
                        MERGE (e:OntologyEntity {canonical_key: row.ckey})
                        SET e.name = row.name,
                            e.source_of_truth = row.source_of_truth,
                            e.project_code = row.project_code,
                            e.workspace_code = row.workspace_code
                        MERGE (p)-[:RELATES_TO]->(e)
                        """,
                        {"p_ckey": f"proj:{safe_code}", "batch": ent_rows},
                        columns=(("e", "agtype"),),
                    )
                report["ontology_entities_synced"] = len(ent_rows)
            except Exception as exc:
                report["ontology_entities_synced"] = 0
                logger.debug("ontology graph sync skipped: %s", exc)

        if include_memories:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT id::text, memory_type, left(content, 240)
                    FROM cognitive_memories
                    WHERE project_code = %s
                    ORDER BY created_at DESC
                    LIMIT 50;
                    """,
                    (safe_code,),
                )
                mem_rows = [
                    {
                        "ckey": f"mem:{r[0]}",
                        "memory_id": r[0],
                        "memory_type": r[1] or "episodic",
                        "summary": r[2] or "",
                        "project_code": safe_code,
                        "workspace_code": ctx["workspace_code"],
                    }
                    for r in cur.fetchall()
                ]
            if mem_rows:
                execute_cypher(
                    conn,
                    """
                    MATCH (p:Project {canonical_key: $p_ckey})
                    UNWIND $batch AS row
                    MERGE (m:Memory {canonical_key: row.ckey})
                    SET m.memory_id = row.memory_id,
                        m.memory_type = row.memory_type,
                        m.summary = row.summary,
                        m.project_code = row.project_code,
                        m.workspace_code = row.workspace_code
                    MERGE (p)-[:RELATES_TO]->(m)
                    """,
                    {"p_ckey": f"proj:{safe_code}", "batch": mem_rows},
                    columns=(("m", "agtype"),),
                )
            report["memories_synced"] = len(mem_rows)

    conn.commit()
    return report


def sync_doc_sections_to_knowledge(
    conn,
    project_code: str,
    doc_sections: List[Dict[str, Any]],
    locomo_home: str,
) -> Dict[str, Any]:
    """Index .docs section digests (hash-deduplicated) to cognitive_memories + :DocSection in AGE."""
    if not doc_sections or conn is None:
        return {"indexed": 0, "skipped": 0, "age_docs_synced": 0}
    safe_code = validate_db_project_code(project_code)
    hashes = [str(s.get("content_hash") or "") for s in doc_sections if s.get("content_hash")]
    existing_hashes: set = set()
    if hashes:
        try:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT content_hash FROM cognitive_memories
                    WHERE project_code = %s AND memory_type = 'doc_section' AND content_hash = ANY(%s);
                    """,
                    (safe_code, hashes),
                )
                existing_hashes = {r[0] for r in cur.fetchall() if r[0]}
        except Exception:
            try:
                conn.rollback()
            except Exception:
                pass

    indexed = 0
    skipped = 0
    age_rows: List[Dict[str, Any]] = []
    try:
        from domains.skills.service import EMBEDDING_MODEL, fetch_embedding_from_ollama
    except Exception:
        EMBEDDING_MODEL = "qwen3-embedding:0.6b"
        fetch_embedding_from_ollama = None

    for sec in doc_sections[:120]:
        f_path = str(sec.get("file") or "")
        heading = str(sec.get("heading") or "")[:160]
        digest = str(sec.get("digest") or "")[:450]
        c_hash = str(sec.get("content_hash") or "")
        l_start = int(sec.get("line_start") or 1)
        l_end = int(sec.get("line_end") or l_start)
        if not f_path or not digest:
            continue

        age_rows.append({
            "ckey": f"doc:{safe_code}:{f_path}:{l_start}",
            "heading": heading,
            "file": f_path,
            "line_start": l_start,
            "line_end": l_end,
            "project_code": safe_code,
        })

        if c_hash and c_hash in existing_hashes:
            skipped += 1
            continue
        if indexed >= 40:
            continue

        content = f"[{f_path}#L{l_start}-L{l_end}] {heading}: {digest}"
        meta = json.dumps({
            "file": f_path,
            "heading": heading,
            "line_start": l_start,
            "line_end": l_end,
            "source": "docs_indexer",
        })
        emb = None
        if fetch_embedding_from_ollama is not None:
            try:
                emb = fetch_embedding_from_ollama(f"{heading} {digest}")
            except Exception:
                emb = None
        try:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    INSERT INTO cognitive_memories (
                        project_code, memory_type, content, metadata,
                        embedding_v2, embedding_v2_model, content_hash
                    ) VALUES (%s, 'doc_section', %s, %s::jsonb, %s, %s, %s);
                    """,
                    (safe_code, content, meta, emb, EMBEDDING_MODEL if emb else None, c_hash or None),
                )
            indexed += 1
        except Exception as exc:
            logger.debug("doc_section insert skipped: %s", exc)
            try:
                conn.rollback()
            except Exception:
                pass

    age_docs_synced = 0
    if age_rows and is_age_available(conn):
        try:
            with age_session(conn, timeout_ms=3000):
                for batch in _chunked(age_rows, 50):
                    execute_cypher(
                        conn,
                        """
                        MATCH (p:Project {canonical_key: $p_ckey})
                        UNWIND $batch AS row
                        MERGE (d:DocSection {canonical_key: row.ckey})
                        SET d.title = row.heading,
                            d.file = row.file,
                            d.line_start = row.line_start,
                            d.line_end = row.line_end,
                            d.project_code = row.project_code
                        MERGE (p)-[:HAS_DOC]->(d)
                        """,
                        {"p_ckey": f"proj:{safe_code}", "batch": batch},
                        columns=(("d", "agtype"),),
                    )
                    age_docs_synced += len(batch)
        except Exception as exc:
            logger.debug("AGE DocSection sync skipped: %s", exc)
            try:
                conn.rollback()
            except Exception:
                pass

    conn.commit()
    return {"indexed": indexed, "skipped": skipped, "age_docs_synced": age_docs_synced}


def ingest_external_symbols_and_sync(
    conn,
    project_code: str,
    locomo_home: str,
    repo_map: str,
    symbols: Dict[str, Any],
    force: bool = False,
    doc_sections: Optional[List[Dict[str, Any]]] = None,
) -> Dict[str, Any]:
    """Persist host-scanned repo-map.txt & symbols.json atomically and sync to Apache AGE."""
    safe_code = validate_db_project_code(project_code)
    docs_dir = os.path.join(locomo_home, "docs", safe_code)
    os.makedirs(docs_dir, exist_ok=True)

    if repo_map is not None:
        rm_path = os.path.join(docs_dir, "repo-map.txt")
        tmp_rm = rm_path + ".tmp"
        with open(tmp_rm, "w", encoding="utf-8") as f:
            f.write(repo_map)
        os.replace(tmp_rm, rm_path)

    sym_path = os.path.join(docs_dir, "symbols.json")
    tmp_sym = sym_path + ".tmp"
    with open(tmp_sym, "w", encoding="utf-8") as f:
        json.dump(symbols or {}, f, ensure_ascii=False)
    os.replace(tmp_sym, sym_path)

    sync_res = sync_project_full_to_age(
        conn=conn,
        project_code=safe_code,
        locomo_home=locomo_home,
        force=force,
    )
    docs_res = sync_doc_sections_to_knowledge(
        conn=conn,
        project_code=safe_code,
        doc_sections=doc_sections or [],
        locomo_home=locomo_home,
    )
    return {
        "status": "ingested",
        "project_code": safe_code,
        "symbol_count": len((symbols or {}).get("symbols") or []),
        "edge_count": len((symbols or {}).get("edges") or []),
        "docs_sync": docs_res,
        "graph_sync": sync_res,
    }


def _load_symbols_json(locomo_home: str, project_code: str) -> Dict[str, Any]:
    sym_path = os.path.join(locomo_home, "docs", project_code, "symbols.json")
    if not os.path.exists(sym_path):
        return {}
    try:
        with open(sym_path, "r", encoding="utf-8", errors="ignore") as f:
            return json.load(f) or {}
    except Exception:
        return {}


def get_symbol_impact(
    conn,
    project_code: str,
    locomo_home: str,
    symbol_name: str,
    max_hops: int = 2,
) -> Dict[str, Any]:
    """Deterministic blast-radius lookup for refactoring safety (AGE first, symbols.json fallback)."""
    safe_code = validate_db_project_code(project_code)
    q = (symbol_name or "").strip()
    if not q:
        raise HTTPException(status_code=400, detail="symbol_name tidak boleh kosong.")
    hops = max(1, min(int(max_hops), 3))

    if conn is not None and is_age_available(conn):
        try:
            with age_session(conn, timeout_ms=3000):
                rows = execute_cypher(
                    conn,
                    f"""
                    MATCH (s:Symbol {{project_code: $project_code}})
                    WHERE s.name = $name
                    OPTIONAL MATCH (f:File)-[:DEFINES]->(s)
                    OPTIONAL MATCH (caller:File)-[:IMPORTS*1..{hops}]->(f)
                    OPTIONAL MATCH (sub:Symbol)-[:INHERITS*1..{hops}]->(s)
                    OPTIONAL MATCH (caller_sym:Symbol)-[:CALLS]->(s)
                    OPTIONAL MATCH (s)-[:CALLS]->(callee_sym:Symbol)
                    RETURN s.name AS symbol, s.kind AS kind, s.file AS file, s.line AS line,
                           collect(DISTINCT caller.path) AS dependent_files,
                           collect(DISTINCT sub.name) AS subclasses,
                           collect(DISTINCT caller_sym.name) AS callers,
                           collect(DISTINCT callee_sym.name) AS callees
                    LIMIT 20
                    """,
                    {"project_code": safe_code, "name": q},
                    columns=(
                        ("symbol", "agtype"),
                        ("kind", "agtype"),
                        ("file", "agtype"),
                        ("line", "agtype"),
                        ("dependent_files", "agtype"),
                        ("subclasses", "agtype"),
                        ("callers", "agtype"),
                        ("callees", "agtype"),
                    ),
                )
                return {
                    "status": "success",
                    "engine": "apache_age",
                    "project_code": safe_code,
                    "symbol": q,
                    "max_hops": hops,
                    "matches": rows,
                }
        except Exception as exc:
            logger.debug("AGE impact fallback to symbols.json for %s: %s", safe_code, exc)
            try:
                conn.rollback()
            except Exception:
                pass

    # Fallback: deterministic lookup via symbols.json symbols + edges
    sym_data = _load_symbols_json(locomo_home, safe_code)
    q_low = q.lower()
    syms = [s for s in (sym_data.get("symbols") or []) if str(s.get("name", "")).lower() == q_low]
    edges = sym_data.get("edges") or []
    target_files = {s.get("file") for s in syms if s.get("file")}
    dependent_files = sorted({
        e.get("source_file")
        for e in edges
        if e.get("type") == "IMPORTS"
        and e.get("source_file")
        and any(
            tf and (os.path.splitext(os.path.basename(str(tf)))[0].lower() in str(e.get("target_module", "")).lower())
            for tf in target_files
        )
    })
    subclasses = sorted({
        e.get("source_symbol")
        for e in edges
        if e.get("type") == "INHERITS" and str(e.get("target_symbol", "")).lower() == q_low and e.get("source_symbol")
    })
    callers = sorted({
        e.get("source_symbol")
        for e in edges
        if e.get("type") == "CALLS"
        and e.get("source_symbol")
        and str(e.get("target_symbol", "")).lower() in (q_low, q_low.rsplit(".", 1)[-1])
    })
    callees = sorted({
        e.get("target_symbol")
        for e in edges
        if e.get("type") == "CALLS"
        and e.get("target_symbol")
        and str(e.get("source_symbol", "")).lower() == q_low
    })
    return {
        "status": "success",
        "engine": "symbols_json_fallback",
        "project_code": safe_code,
        "symbol": q,
        "max_hops": hops,
        "matches": [
            {
                "symbol": s.get("name"),
                "kind": s.get("kind"),
                "file": s.get("file"),
                "line": s.get("line"),
                "dependent_files": dependent_files,
                "subclasses": subclasses,
                "callers": callers,
                "callees": callees,
            }
            for s in syms[:20]
        ],
    }


def query_hybrid_graph_rag(
    conn,
    project_code: str,
    locomo_home: str,
    query: str,
    top_k: int = 5,
    max_hops: int = 2,
    scope: str = "project",
    include_memories: bool = True,
) -> Dict[str, Any]:
    """Hybrid GraphRAG: pgvector/FTS memories + symbols.json + Apache AGE traversal."""
    safe_code = validate_db_project_code(project_code)
    ctx = resolve_project_workspace_context(conn, safe_code)
    effective_scope = scope
    cross_project_blocked = False
    if scope == "workspace" and not ctx["cross_project_read"]:
        effective_scope = "project"
        cross_project_blocked = True

    tokens = _tokenize(query)
    sym_data = _load_symbols_json(locomo_home, safe_code)
    matched_symbols: List[Dict[str, Any]] = []
    for s in sym_data.get("symbols") or []:
        hay = f"{s.get('name', '')} {s.get('file', '')}".lower()
        score = sum(1 for t in tokens if t in hay)
        if score > 0:
            matched_symbols.append((score, s))
    matched_symbols.sort(key=lambda x: (-x[0], str(x[1].get("file", ""))))
    top_symbols = [x[1] for x in matched_symbols[:top_k]]

    memories: List[Dict[str, Any]] = []
    if include_memories and conn is not None:
        query_vec: Optional[List[float]] = None
        try:
            from domains.cortex.router import generate_embedding
            query_vec = generate_embedding(query)
        except Exception:
            query_vec = None

        try:
            with conn.cursor() as cur:
                if query_vec is not None:
                    vec_str = "[" + ",".join(f"{float(v):.8f}" for v in query_vec) + "]"
                    if effective_scope == "workspace":
                        cur.execute(
                            """
                            SELECT m.id::text, m.project_code, m.memory_type, left(m.content, 300),
                                   (1.0 - (m.embedding_v2 <=> %s::vector)) AS vec_sim,
                                   ts_rank(to_tsvector('simple', coalesce(m.content, '')), plainto_tsquery('simple', %s)) AS fts_rank
                            FROM cognitive_memories m
                            JOIN os_projects p ON p.project_code = m.project_code
                            WHERE (m.project_code = %s OR p.parent_project_code = %s)
                              AND m.embedding_v2 IS NOT NULL
                            ORDER BY (1.0 - (m.embedding_v2 <=> %s::vector)) + (0.2 * ts_rank(to_tsvector('simple', coalesce(m.content, '')), plainto_tsquery('simple', %s))) DESC,
                                     m.created_at DESC
                            LIMIT %s;
                            """,
                            (vec_str, query, ctx["workspace_code"], ctx["workspace_code"], vec_str, query, top_k),
                        )
                    else:
                        cur.execute(
                            """
                            SELECT id::text, project_code, memory_type, left(content, 300),
                                   (1.0 - (embedding_v2 <=> %s::vector)) AS vec_sim,
                                   ts_rank(to_tsvector('simple', coalesce(content, '')), plainto_tsquery('simple', %s)) AS fts_rank
                            FROM cognitive_memories
                            WHERE project_code = %s AND embedding_v2 IS NOT NULL
                            ORDER BY (1.0 - (embedding_v2 <=> %s::vector)) + (0.2 * ts_rank(to_tsvector('simple', coalesce(content, '')), plainto_tsquery('simple', %s))) DESC,
                                     created_at DESC
                            LIMIT %s;
                            """,
                            (vec_str, query, safe_code, vec_str, query, top_k),
                        )
                    memories = [
                        {
                            "id": r[0],
                            "project_code": r[1],
                            "memory_type": r[2],
                            "content": r[3],
                            "vec_similarity": round(float(r[4] or 0.0), 4),
                            "fts_rank": float(r[5] or 0.0),
                        }
                        for r in cur.fetchall()
                    ]

                if not memories:
                    if effective_scope == "workspace":
                        cur.execute(
                            """
                            SELECT m.id::text, m.project_code, m.memory_type, left(m.content, 300),
                                   ts_rank(to_tsvector('simple', coalesce(m.content, '')), plainto_tsquery('simple', %s)) AS rank
                            FROM cognitive_memories m
                            JOIN os_projects p ON p.project_code = m.project_code
                            WHERE (m.project_code = %s OR p.parent_project_code = %s)
                            ORDER BY rank DESC, m.created_at DESC
                            LIMIT %s;
                            """,
                            (query, ctx["workspace_code"], ctx["workspace_code"], top_k),
                        )
                    else:
                        cur.execute(
                            """
                            SELECT id::text, project_code, memory_type, left(content, 300),
                                   ts_rank(to_tsvector('simple', coalesce(content, '')), plainto_tsquery('simple', %s)) AS rank
                            FROM cognitive_memories
                            WHERE project_code = %s
                            ORDER BY rank DESC, created_at DESC
                            LIMIT %s;
                            """,
                            (query, safe_code, top_k),
                        )
                    memories = [
                        {
                            "id": r[0],
                            "project_code": r[1],
                            "memory_type": r[2],
                            "content": r[3],
                            "fts_rank": float(r[4] or 0.0),
                        }
                        for r in cur.fetchall()
                    ]
        except Exception as exc:
            logger.debug("hybrid graphrag memory query skipped: %s", exc)
            try:
                conn.rollback()
            except Exception:
                pass

    graph_relations: List[Dict[str, Any]] = []
    engine = "symbols_json_fallback"
    if conn is not None and is_age_available(conn) and top_symbols:
        engine = "apache_age"
        seed_names = [str(s.get("name")) for s in top_symbols if s.get("name")]
        safe_limit = max(1, min(int(top_k), 20))
        try:
            with age_session(conn, timeout_ms=3000):
                def_rows = execute_cypher(
                    conn,
                    f"""
                    MATCH (f:File)-[:DEFINES]->(s:Symbol)
                    WHERE s.project_code = $project_code AND s.name IN $names
                    RETURN s.name AS symbol, f.path AS file
                    LIMIT {safe_limit}
                    """,
                    {"project_code": safe_code, "names": seed_names},
                    columns=(("symbol", "agtype"), ("file", "agtype")),
                )
                call_rows = execute_cypher(
                    conn,
                    f"""
                    MATCH (s:Symbol)-[:CALLS]->(t:Symbol)
                    WHERE s.project_code = $project_code AND s.name IN $names
                    RETURN s.name AS symbol, t.name AS target
                    LIMIT {safe_limit * 2}
                    """,
                    {"project_code": safe_code, "names": seed_names},
                    columns=(("symbol", "agtype"), ("target", "agtype")),
                )
                calls_by_sym: Dict[str, List[str]] = {}
                for cr in call_rows:
                    sn = str(cr.get("symbol") or "")
                    tn = str(cr.get("target") or "")
                    if sn and tn:
                        calls_by_sym.setdefault(sn, [])
                        if tn not in calls_by_sym[sn]:
                            calls_by_sym[sn].append(tn)
                graph_relations = [
                    {
                        "symbol": r.get("symbol"),
                        "file": r.get("file"),
                        "calls": calls_by_sym.get(str(r.get("symbol") or ""), []),
                    }
                    for r in def_rows
                ]
        except Exception as exc:
            logger.debug("AGE hybrid expansion fallback: %s", exc)
            try:
                conn.rollback()
            except Exception:
                pass
            engine = "symbols_json_fallback"

    if engine == "symbols_json_fallback" and top_symbols:
        edges = sym_data.get("edges") or []
        seed_files = {s.get("file") for s in top_symbols if s.get("file")}
        related = []
        for e in edges:
            if e.get("source_file") in seed_files and e.get("type") in ("IMPORTS", "INHERITS"):
                related.append(e)
            if len(related) >= top_k * 2:
                break
        graph_relations = related

    return {
        "status": "success",
        "engine": engine,
        "project_code": safe_code,
        "workspace_code": ctx["workspace_code"],
        "scope": effective_scope,
        "cross_project_blocked": cross_project_blocked,
        "query": query,
        "matched_symbols": top_symbols,
        "graph_relations": graph_relations,
        "memories": memories,
    }


def get_focus_neighbors(
    conn,
    project_code: str,
    task_focus: Optional[str],
    symbols_data: Optional[Dict[str, Any]] = None,
    limit: int = 8,
) -> List[Dict[str, Any]]:
    """Lightweight helper for Context Bundle: queries Apache AGE when active, else symbols.json edges."""
    tokens = _tokenize(task_focus)
    if not tokens:
        return []
    safe_limit = max(1, min(int(limit), 20))
    if conn is not None and is_age_available(conn):
        try:
            safe_code = validate_db_project_code(project_code)
            with age_session(conn, timeout_ms=1500):
                age_hits = execute_cypher(
                    conn,
                    f"""
                    MATCH (f:File)-[:DEFINES]->(s:Symbol)
                    WHERE s.project_code = $project_code AND toLower(s.name) CONTAINS $tok
                    RETURN s.name AS symbol, f.path AS file
                    LIMIT {safe_limit}
                    """,
                    {"project_code": safe_code, "tok": tokens[0]},
                    columns=(("symbol", "agtype"), ("file", "agtype")),
                )
            if age_hits:
                return age_hits
        except Exception as exc:
            logger.debug("get_focus_neighbors AGE fallback: %s", exc)
            try:
                conn.rollback()
            except Exception:
                pass

    data = symbols_data or {}
    edges = data.get("edges") or []
    hits: List[Dict[str, Any]] = []
    for e in edges:
        if e.get("type") not in ("IMPORTS", "INHERITS"):
            continue
        hay = f"{e.get('source_file', '')} {e.get('target_module', '')} {e.get('source_symbol', '')} {e.get('target_symbol', '')}".lower()
        if any(t in hay for t in tokens):
            hits.append(e)
            if len(hits) >= safe_limit:
                break
    return hits


def get_graph_status(conn, project_code: Optional[str] = None) -> Dict[str, Any]:
    """Return Apache AGE availability and per-project graph_sync_state summary."""
    age_ok = is_age_available(conn)
    sync_rows: List[Dict[str, Any]] = []
    try:
        with conn.cursor() as cur:
            if project_code:
                safe_code = validate_db_project_code(project_code)
                cur.execute(
                    """
                    SELECT project_code, source_type, workspace_code, node_count, edge_count, commit_sha, synced_at
                    FROM graph_sync_state
                    WHERE project_code = %s
                    ORDER BY synced_at DESC;
                    """,
                    (safe_code,),
                )
            else:
                cur.execute(
                    """
                    SELECT project_code, source_type, workspace_code, node_count, edge_count, commit_sha, synced_at
                    FROM graph_sync_state
                    ORDER BY synced_at DESC
                    LIMIT 50;
                    """
                )
            for r in cur.fetchall():
                sync_rows.append({
                    "project_code": r[0],
                    "source_type": r[1],
                    "workspace_code": r[2],
                    "node_count": int(r[3] or 0),
                    "edge_count": int(r[4] or 0),
                    "commit_sha": r[5],
                    "synced_at": str(r[6]),
                })
    except Exception as exc:
        logger.debug("graph_sync_state status skipped: %s", exc)
        try:
            conn.rollback()
        except Exception:
            pass

    return {
        "status": "success",
        "age_available": age_ok,
        "graph_name": "locomo_kg",
        "synced_count": len(sync_rows),
        "sync_states": sync_rows,
    }
