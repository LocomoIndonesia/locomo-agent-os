from domains.cortex.models import *
from fastapi import APIRouter, HTTPException, Request, Header, WebSocket, WebSocketDisconnect
from pydantic import BaseModel
from typing import List, Optional, Dict, Any
from datetime import datetime
import json
import os
import requests
from psycopg2.extras import Json
import psycopg2
from core.database import get_db_connection, db_connection
from domains.cortex.service import (
    VALID_PHASES,
    read_cortex,
    write_cortex_atomic,
    update_cortex_atomic,
    validate_project_code,
    resolve_project_docs_dir,
    list_backups,
)
from domains.cortex.hierarchy import (
    ensure_can_change_role,
    ensure_valid_parent_and_no_cycle,
    fetch_hierarchy_summary,
    get_workspace_tree as query_workspace_tree,
    list_workspaces as query_workspaces,
    resolve_role_parent_update,
    validate_hierarchy_fields,
)
from domains.cortex.memory_ops import (
    get_memory_status,
    start_backfill,
    get_backfill_status,
    cancel_backfill,
    resolve_memories,
    list_archived_memories,
    restore_archived_memories,
    build_hnsw_v2_index,
    get_changelog_entries,
    rollback_cortex_from_backup,
)
from utils.path_resolver import lookup_project_metadata, resolve_runtime_path
from symbol_lookup import lookup_symbol_in_project
from generate_repo_map import generate_repo_map
from graphify_daemon import build_unified_context_bundle
from core.config import settings
from core.dlp import scrub_dlp_text
from core.identity import resolve_agent_name as _resolve_agent_name
from kernel.policy import PolicyRequest, evaluate_pre_execution
import hashlib
import logging

logger = logging.getLogger(__name__)


def _sync_cortex_state_db(conn, project_code: str, state: dict, agent_name: str):
    """Mirror cortex.json state into PostgreSQL cortex_state table (non-fatal)."""
    if not project_code or project_code == "__global__":
        return
    try:
        cur = conn.cursor()
        cur.execute("""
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
        """, (
            str(state.get("version", settings.OS_VERSION)),
            str(state.get("current_phase", "TRIAGE")),
            str(state.get("status", "RUNNING")),
            Json(state.get("active_tasks") or []),
            Json(state.get("tech_stack") or {}),
            agent_name,
            project_code,
        ))
        conn.commit()
        cur.close()
    except Exception as e:
        try:
            conn.rollback()
        except Exception as rb_err:
            logger.debug("rollback failed in _sync_cortex_state_db: %s", rb_err)
        logger.warning("[Cortex DB Sync Error] %s: %s", project_code, e)


def _record_project_agent(conn, project_code: str, agent_name: str):
    if not project_code or not agent_name:
        return
    try:
        cur = conn.cursor()
        cur.execute("""
            UPDATE os_projects
            SET last_agent = %s, last_agent_at = CURRENT_TIMESTAMP
            WHERE project_code = %s;
        """, (agent_name, project_code))
        conn.commit()
        cur.close()
    except Exception as e:
        try:
            conn.rollback()
        except Exception as rb_err:
            logger.debug("rollback failed in _record_project_agent: %s", rb_err)
        logger.warning("[Record Agent Error] %s: %s", project_code, e)


router = APIRouter(tags=["Cortex"])


@router.post("/project/ensure")
def ensure_project_context(data: ProjectEnsurePayload, request: Request):
    """Idempotent auto-init / auto-bootcheck / resync endpoint (multi-workspace aware).

    - Jika project belum ada di `os_projects` -> auto-init (`INITIALIZED`).
    - Jika project sudah ada -> resync state terbaru (`RESYNCED`), mempertahankan
      `project_role`, `parent_project_code`, `workspace_root`, dan `context_boundary`
      kecuali caller secara eksplisit mengirim pembaruan.
    - Membandingkan `client_version` terhadap `settings.GATEWAY_VERSION` untuk memicu
      auto-update `.locomo` pointer & marker `AGENTS.md` bila berbeda.
    """
    spec = validate_hierarchy_fields(
        data.project_code,
        data.parent_project_code,
        data.project_role,
        data.workspace_root,
    )
    safe_code = spec.project_code
    agent_name = _resolve_agent_name(request, data.agent_name)
    gw_version = settings.GATEWAY_VERSION
    os_version = settings.OS_VERSION
    needs_update = (data.client_version or "").strip() != gw_version

    with db_connection() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT project_code, project_name FROM os_projects WHERE project_code = %s;", (safe_code,))
            existing = cur.fetchone()

    if not existing:
        init_res = init_project(
            ProjectInit(
                project_code=safe_code,
                project_name=data.project_name or safe_code,
                wsl_path=data.wsl_path,
                windows_path=data.windows_path,
                tech_stack=data.tech_stack,
                agent_name=agent_name,
                parent_project_code=spec.parent_project_code,
                workspace_root=spec.workspace_root,
                project_role=spec.project_role,
                context_boundary=data.context_boundary,
            ),
            request=request,
        )
        cortex = get_cortex_state(safe_code)
        return {
            "status": "ok",
            "action": "INITIALIZED",
            "project_code": safe_code,
            "project_name": data.project_name or safe_code,
            "gateway_version": gw_version,
            "os_version": os_version,
            "pointer_needs_update": True,
            "identity_source": "os_projects",
            "hierarchy": {
                "project_code": safe_code,
                "project_role": init_res.get("project_role"),
                "parent_project_code": init_res.get("parent_project_code"),
                "workspace_root": init_res.get("workspace_root"),
                "context_boundary": init_res.get("context_boundary") or {},
                "subproject_count": 0,
                "identity_source": "os_projects",
            },
            "cortex": cortex,
            "init_result": init_res,
            "recent_changelog": [],
            "recent_errors": [],
        }

    # Optional explicit hierarchy/metadata sync on RESYNCED (never clobbers omitted fields)
    has_meta_update = any(
        val is not None
        for val in (spec.parent_project_code, spec.project_role, spec.workspace_root, data.context_boundary)
    )
    hierarchy = None
    recent_changelog = []
    recent_errors = []
    with db_connection() as conn:
        if has_meta_update:
            resolved = resolve_role_parent_update(conn, spec)
            ensure_can_change_role(conn, safe_code, resolved.effective_role)
            parent_meta = ensure_valid_parent_and_no_cycle(conn, safe_code, resolved.effective_parent)
            eff_workspace_root = spec.workspace_root or (parent_meta.get("workspace_root") if parent_meta else None)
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
                        resolved.effective_parent,
                        eff_workspace_root,
                        resolved.effective_role,
                        Json(data.context_boundary) if data.context_boundary is not None else None,
                        agent_name,
                        safe_code,
                    ),
                )
            conn.commit()

        hierarchy = fetch_hierarchy_summary(conn, safe_code)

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
                except Exception as _exc:
                    conn.rollback()
                    logger.debug("changelog fallback skipped for %s: %s", safe_code, _exc)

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
                except Exception as _exc:
                    conn.rollback()
                    logger.debug("error_traces fallback skipped for %s: %s", safe_code, _exc)

    cortex = get_cortex_state(safe_code)
    return {
        "status": "ok",
        "action": "RESYNCED",
        "project_code": safe_code,
        "project_name": existing[1] or safe_code,
        "gateway_version": gw_version,
        "os_version": os_version,
        "pointer_needs_update": needs_update,
        "identity_source": "os_projects",
        "hierarchy": hierarchy,
        "cortex": cortex,
        "recent_changelog": recent_changelog,
        "recent_errors": recent_errors,
    }


@router.post("/project/init")
def init_project(data: ProjectInit, request: Request):
    agent_name = _resolve_agent_name(request, data.agent_name)
    spec = validate_hierarchy_fields(
        data.project_code,
        data.parent_project_code,
        data.project_role,
        data.workspace_root,
    )
    safe_code = spec.project_code
    project_docs_path = resolve_project_docs_dir(settings.LOCOMO_HOME, safe_code)
    project_docs_dir = str(project_docs_path)
    boundary_param = Json(data.context_boundary) if data.context_boundary is not None else None

    with db_connection() as conn:
        resolved = resolve_role_parent_update(conn, spec)
        ensure_can_change_role(conn, safe_code, resolved.effective_role)
        parent_meta = ensure_valid_parent_and_no_cycle(conn, safe_code, resolved.effective_parent)
        effective_workspace_root = spec.workspace_root or (
            parent_meta.get("workspace_root") if parent_meta else None
        )
        cur = conn.cursor()
        try:
            # Uses resolved (role, parent) pair validated against existing row so
            # omitted fields never downgrade role and explicit role changes never
            # violate PostgreSQL `chk_os_projects_role_parent_consistency`.
            cur.execute("""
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
            """, (
                safe_code, data.project_name, data.wsl_path, data.windows_path,
                data.api_key_hash, Json(data.tech_stack) if data.tech_stack else None, agent_name,
                resolved.effective_parent, effective_workspace_root, resolved.effective_role, boundary_param,
                resolved.effective_parent, effective_workspace_root, resolved.effective_role, boundary_param,
            ))
            saved = cur.fetchone()
            conn.commit()
        finally:
            cur.close()

        saved_parent = saved[0] if saved else resolved.effective_parent
        saved_ws_root = saved[1] if saved else effective_workspace_root
        saved_role = saved[2] if saved else resolved.effective_role
        saved_boundary = (saved[3] or {}) if saved else (data.context_boundary or {})

        # Pillar 1: Scaffolding docs/{project_code}/
        wiki_dir = os.path.join(project_docs_dir, "wiki")
        os.makedirs(wiki_dir, exist_ok=True)

        cortex_path = os.path.join(project_docs_dir, "cortex.json")
        if not os.path.exists(cortex_path):
            initial_cortex = {
                "version": settings.OS_VERSION,
                "current_phase": "TRIAGE",
                "active_tasks": [],
                "status": "IDLE",
                "tech_stack": data.tech_stack or {},
                "last_agent": agent_name,
                "last_agent_at": datetime.now().isoformat(),
                "last_updated": datetime.now().isoformat()
            }
            write_cortex_atomic(settings.LOCOMO_HOME, safe_code, initial_cortex)
            _sync_cortex_state_db(conn, safe_code, initial_cortex, agent_name)

    changelog_path = os.path.join(project_docs_dir, "changelog.md")
    if not os.path.exists(changelog_path):
        with open(changelog_path, "w", encoding="utf-8") as f:
            f.write(f"# Changelog Project: {data.project_name}\n\n*Diinisiasi pada: {datetime.now().isoformat()} oleh [{agent_name}]*\n\n")

    error_path = os.path.join(project_docs_dir, "error-traces.log")
    if not os.path.exists(error_path):
        with open(error_path, "w", encoding="utf-8") as f:
            f.write(f"=== Error Traces Log: {safe_code} ===\n")

    # Tier 1 Context: Generate Structural Repo-Map Skeleton
    repo_map_path = os.path.join(project_docs_dir, "repo-map.txt")
    target_scan_dir = data.wsl_path or data.windows_path
    if target_scan_dir and os.path.exists(target_scan_dir):
        try:
            repo_map_content = generate_repo_map(target_scan_dir)
            with open(repo_map_path, "w", encoding="utf-8") as f:
                f.write(repo_map_content)
        except Exception as e:
            print(f"[Project Init] Failed to generate initial repo-map: {e}")

    # Tier 2 Context: Auto-index lightweight project bootstrap summary into locomo_memory (non-fatal)
    memory_indexed = False
    try:
        stack_str = json.dumps(data.tech_stack, ensure_ascii=False) if data.tech_stack else "{}"
        summary_text = scrub_dlp_text(
            f"Project initialized: {data.project_name} ({safe_code}). "
            f"Role: {data.project_role or 'standalone'}. "
            f"WSL path: {data.wsl_path or 'n/a'}. Windows path: {data.windows_path or 'n/a'}. "
            f"Tech stack: {stack_str}."
        )
        norm_summary = " ".join(summary_text.split())
        content_hash = hashlib.sha256(norm_summary.encode("utf-8")).hexdigest()
        with db_connection() as conn:
            cur = conn.cursor()
            try:
                cur.execute(
                    "SELECT id FROM cognitive_memories WHERE project_code = %s AND content_hash = %s LIMIT 1;",
                    (safe_code, content_hash),
                )
                if cur.fetchone():
                    memory_indexed = True
                else:
                    emb = validate_embedding_dim(generate_embedding(summary_text), "init_project")
                    meta = {
                        "source": "project_init",
                        "agent_name": agent_name,
                        "stored_at": datetime.now().isoformat(),
                    }
                    cur.execute(
                        "INSERT INTO cognitive_memories (project_code, memory_type, content, metadata, embedding_v2, embedding_v2_model, embedding_version, content_hash) "
                        "VALUES (%s, %s, %s, %s, %s, %s, %s, %s)",
                        (safe_code, "project_bootstrap", summary_text, Json(meta), emb, settings.EMBEDDING_MODEL, 2, content_hash),
                    )
                    conn.commit()
                    memory_indexed = True
            finally:
                cur.close()
    except Exception as exc:
        logger.warning("[Project Init] Skipped initial memory indexing for %s: %s", safe_code, exc)

    return {
        "status": "success",
        "project": safe_code,
        "docs_path": project_docs_dir,
        "wsl_path": data.wsl_path,
        "windows_path": data.windows_path,
        "parent_project_code": saved_parent,
        "workspace_root": saved_ws_root,
        "project_role": saved_role,
        "context_boundary": saved_boundary,
        "identity_source": "os_projects",
        "memory_indexed": memory_indexed,
        "last_agent": agent_name
    }


@router.get("/project/workspaces")
def get_workspaces():
    """Mengembalikan daftar seluruh workspace terdaftar beserta jumlah subproject dan standalone."""
    with db_connection(register=False) as conn:
        return query_workspaces(conn)


@router.get("/project/tree/{workspace_code}")
def get_project_tree(workspace_code: str):
    """Mengembalikan hierarki multi-project cycle-safe (root workspace + seluruh sub-proyek)."""
    with db_connection(register=False) as conn:
        return query_workspace_tree(conn, workspace_code)


# ── Pilar 2: Smart Environment Project Metadata ───────────────────────────────
@router.get("/project/metadata")
def get_project_metadata(project_code: str, x_runtime_os: Optional[str] = Header(default="wsl")):
    safe_code = validate_project_code(project_code, allow_global=False)
    with db_connection() as conn:
        meta = lookup_project_metadata(conn, safe_code)
    resolved_path = resolve_runtime_path(meta, x_runtime_os)
    meta["resolved_cwd"] = resolved_path
    meta["detected_os"] = x_runtime_os
    return meta


# ── Pilar 3: Zero-Amnesia Protocol Endpoints ─────────────────────────────────
@router.get("/memory/cortex")
def get_cortex_state(project_code: str):
    return read_cortex(settings.LOCOMO_HOME, project_code)


class CortexTransition(BaseModel):
    project_code: str
    phase: str
    status: Optional[str] = "RUNNING"
    active_tasks: Optional[List[dict]] = None
    agent_name: Optional[str] = None


def validate_embedding_dim(embedding, source):
    dim = settings.EMBEDDING_DIM
    if embedding is None or len(embedding) != dim:
        got = len(embedding) if embedding is not None else 0
        raise HTTPException(
            status_code=500,
            detail=f"Dimensi embedding {got} dari {source} tidak cocok dengan standar {dim}."
        )
    return embedding


def is_model_loaded(model_name: str) -> bool:
    """Memeriksa apakah model saat ini sedang aktif di RAM via Ollama /api/ps."""
    try:
        res = requests.get(f"{settings.OLLAMA_URL}/api/ps", timeout=5)
        if res.status_code == 200:
            models = res.json().get("models", [])
            for m in models:
                if m.get("name") == model_name or m.get("model") == model_name:
                    return True
        return False
    except Exception:
        return False


def ensure_embedding_model_loaded():
    """On-Demand Loader untuk model embedding aktif (AD-015: qwen3-embedding:0.6b)."""
    if not is_model_loaded(settings.EMBEDDING_MODEL):
        print(f"[Ollama On-Demand] Model '{settings.EMBEDDING_MODEL}' tidak aktif di RAM. Memuat ke memori...")
        try:
            res = requests.post(
                f"{settings.OLLAMA_URL}/api/embed",
                json={"model": settings.EMBEDDING_MODEL, "input": "init"},
                timeout=60
            )
            if res.status_code == 200:
                print(f"[Ollama On-Demand] Model '{settings.EMBEDDING_MODEL}' berhasil dimuat ke RAM.")
        except Exception as e:
            print(f"[Ollama On-Demand Warning] Gagal pre-load model: {e}")


def generate_embedding(text: str, model: Optional[str] = None, expected_dim: Optional[int] = None) -> List[float]:
    """
    Menghasilkan embedding murni menggunakan model Ollama lokal (AD-015: qwen3-embedding:0.6b, 1024-dim).
    Menggunakan endpoint /api/embed (fallback ke /api/embeddings hanya untuk model legacy).
    Zero pseudo-hashing: kegagalan model wajib me-raise HTTP 503.
    """
    target_model = model or settings.EMBEDDING_MODEL
    target_dim = expected_dim or settings.EMBEDDING_DIM
    if target_model == settings.EMBEDDING_MODEL:
        ensure_embedding_model_loaded()
    try:
        res = requests.post(
            f"{settings.OLLAMA_URL}/api/embed",
            json={"model": target_model, "input": text},
            timeout=60
        )
        emb = None
        if res.status_code == 200:
            embs = res.json().get("embeddings") or []
            emb = embs[0] if embs else None
        elif res.status_code == 404:
            # Fallback endpoint hanya untuk model/Ollama lama
            res_old = requests.post(
                f"{settings.OLLAMA_URL}/api/embeddings",
                json={"model": target_model, "prompt": text},
                timeout=60
            )
            if res_old.status_code == 200:
                emb = res_old.json().get("embedding")
            else:
                raise RuntimeError(f"Ollama embedding error HTTP {res_old.status_code}: {res_old.text}")
        else:
            raise RuntimeError(f"Ollama embed error HTTP {res.status_code}: {res.text}")

        if emb and len(emb) == target_dim:
            return emb
        got = len(emb) if emb else 0
        raise RuntimeError(f"Model {target_model} mengembalikan dimensi {got}, diharapkan {target_dim}.")
    except Exception as e:
        print(f"[FATAL EMBEDDING ERROR] Gagal menghasilkan embedding lokal dari {target_model}: {e}")
        raise HTTPException(
            status_code=503,
            detail=f"Layanan embedding lokal ({target_model}) tidak tersedia atau gagal: {str(e)}"
        )


@router.post("/memory/cortex/transition")
def update_cortex_state(data: CortexTransition, request: Request):
    agent_name = _resolve_agent_name(request, data.agent_name)
    safe_code = validate_project_code(data.project_code, allow_global=True)
    phase = data.phase.upper()
    now_iso = datetime.now().isoformat()

    def _mutate(current: Optional[dict]) -> dict:
        state = dict(current) if current else {
            "version": settings.OS_VERSION,
            "current_phase": "TRIAGE",
            "status": "IDLE",
            "active_tasks": [],
        }
        state["version"] = settings.OS_VERSION
        state["current_phase"] = phase
        state["status"] = data.status or state.get("status", "RUNNING")
        if data.active_tasks is not None:
            state["active_tasks"] = data.active_tasks
        state["last_agent"] = agent_name
        state["last_agent_at"] = now_iso
        state["last_updated"] = now_iso
        return state

    state = update_cortex_atomic(settings.LOCOMO_HOME, safe_code, _mutate)

    with db_connection(register=False) as conn:
        _sync_cortex_state_db(conn, safe_code, state, agent_name)
        _record_project_agent(conn, safe_code, agent_name)

    return {"status": "success", "cortex": state}


@router.post("/memory/cortex/tasks/resolve")
def resolve_cortex_task(data: CortexTaskResolvePayload, request: Request):
    """Selesaikan atau hapus satu task dari active_tasks di cortex.json secara atomic + sinkron ke DB cortex_state."""
    agent_name = _resolve_agent_name(request, data.agent_name)
    safe_code = validate_project_code(data.project_code, allow_global=True)
    action = (data.action or "remove").strip().lower()
    if action not in {"remove", "complete"}:
        raise HTTPException(status_code=422, detail="action harus 'remove' atau 'complete'.")
    now_iso = datetime.now().isoformat()
    safe_note = scrub_dlp_text(data.note) if data.note else None
    matched = {"count": 0}

    def _mutate(current: Optional[dict]) -> dict:
        if current is None:
            raise HTTPException(status_code=404, detail=f"cortex.json tidak ditemukan untuk project '{safe_code}'.")
        state = dict(current)
        tasks = list(state.get("active_tasks") or [])
        new_tasks = []
        for task in tasks:
            if isinstance(task, dict) and str(task.get("id")) == str(data.task_id):
                matched["count"] += 1
                if action == "complete":
                    updated_task = dict(task)
                    updated_task["status"] = "COMPLETED"
                    updated_task["resolved_at"] = now_iso
                    updated_task["resolved_by"] = agent_name
                    if safe_note:
                        updated_task["resolution_note"] = safe_note
                    new_tasks.append(updated_task)
                # action == "remove": omit task
            else:
                new_tasks.append(task)
        state["version"] = settings.OS_VERSION
        state["active_tasks"] = new_tasks
        state["last_agent"] = agent_name
        state["last_agent_at"] = now_iso
        state["last_updated"] = now_iso
        return state

    state = update_cortex_atomic(settings.LOCOMO_HOME, safe_code, _mutate)

    with db_connection(register=False) as conn:
        _sync_cortex_state_db(conn, safe_code, state, agent_name)
        _record_project_agent(conn, safe_code, agent_name)

    return {
        "status": "success",
        "project_code": safe_code,
        "task_id": data.task_id,
        "action": action,
        "matched": matched["count"],
        "cortex": state,
    }


@router.post("/memory/changelog")
def append_changelog(data: LogPayload, request: Request):
    agent_name = _resolve_agent_name(request, data.agent_name)
    safe_code = validate_project_code(data.project_code, allow_global=False)
    safe_message = scrub_dlp_text(data.message)
    project_docs_dir = resolve_project_docs_dir(settings.LOCOMO_HOME, safe_code)
    project_docs_dir.mkdir(parents=True, exist_ok=True)
    changelog_path = project_docs_dir / "changelog.md"
    timestamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    with open(changelog_path, "a", encoding="utf-8") as f:
        f.write(f"- **[{timestamp}] [{agent_name}]** {safe_message}\n")

    with db_connection(register=False) as conn:
        try:
            cur = conn.cursor()
            try:
                cur.execute(
                    "INSERT INTO changelog (project_code, agent_name, message) VALUES (%s, %s, %s);",
                    (safe_code, agent_name, safe_message),
                )
                conn.commit()
            finally:
                cur.close()
        except Exception as e:
            try:
                conn.rollback()
            except Exception as _rb:
                logger.debug("ignored %s", _rb)
            logger.warning("[Changelog DB Mirror Warning] %s: %s", safe_code, e)
        _record_project_agent(conn, safe_code, agent_name)

    return {"status": "logged", "agent": agent_name}


@router.get("/memory/error")
def get_error_traces(project_code: str, limit: int = 50, status: Optional[str] = None):
    """Membaca error traces terbaru proyek (DB error_traces terstruktur + mirror error-traces.log)."""
    safe_code = validate_project_code(project_code, allow_global=False)
    project_docs_dir = resolve_project_docs_dir(settings.LOCOMO_HOME, safe_code)
    limit = min(max(limit, 1), 200)
    status_filter = status.strip().upper() if status else None
    if status_filter and status_filter not in {"OPEN", "RESOLVED", "ALL"}:
        raise HTTPException(status_code=422, detail="status harus 'OPEN', 'RESOLVED', atau 'ALL'.")

    db_rows = []
    open_count = 0
    try:
        with db_connection(register=False) as conn:
            cur = conn.cursor()
            try:
                try:
                    cur.execute(
                        "SELECT COUNT(*) FROM error_traces WHERE project_code = %s AND status = 'OPEN';",
                        (safe_code,),
                    )
                    open_count = int(cur.fetchone()[0] or 0)
                    if status_filter in {"OPEN", "RESOLVED"}:
                        cur.execute("""
                            SELECT id, agent_name, message, created_at, status, resolved_at, resolved_by, resolution_note
                            FROM error_traces
                            WHERE project_code = %s AND status = %s
                            ORDER BY created_at DESC LIMIT %s;
                        """, (safe_code, status_filter, limit))
                    else:
                        cur.execute("""
                            SELECT id, agent_name, message, created_at, status, resolved_at, resolved_by, resolution_note
                            FROM error_traces
                            WHERE project_code = %s
                            ORDER BY created_at DESC LIMIT %s;
                        """, (safe_code, limit))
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
                    cur.execute("""
                        SELECT id, agent_name, message, created_at
                        FROM error_traces
                        WHERE project_code = %s
                        ORDER BY created_at DESC LIMIT %s;
                    """, (safe_code, limit))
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
            finally:
                cur.close()
    except Exception as _exc:
        logger.debug("ignored %s", _exc)

    log_lines = []
    error_path = project_docs_dir / "error-traces.log"
    if error_path.exists():
        try:
            with open(error_path, "r", encoding="utf-8", errors="ignore") as f:
                log_lines = [line.rstrip("\n") for line in f.readlines()[-limit:]]
        except Exception as _exc:
            logger.debug("ignored %s", _exc)

    return {
        "status": "success",
        "project_code": safe_code,
        "db_count": len(db_rows),
        "open_count": open_count,
        "errors": db_rows,
        "log_tail": log_lines,
    }


@router.post("/memory/error")
def append_error(data: LogPayload, request: Request):
    agent_name = _resolve_agent_name(request, data.agent_name)
    safe_code = validate_project_code(data.project_code, allow_global=False)
    safe_message = scrub_dlp_text(data.message)
    project_docs_dir = resolve_project_docs_dir(settings.LOCOMO_HOME, safe_code)
    project_docs_dir.mkdir(parents=True, exist_ok=True)
    error_path = project_docs_dir / "error-traces.log"
    timestamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    with open(error_path, "a", encoding="utf-8") as f:
        f.write(f"[{timestamp}] [{agent_name}] ERROR: {safe_message}\n")

    with db_connection(register=False) as conn:
        try:
            cur = conn.cursor()
            try:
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
            finally:
                cur.close()
        except Exception as e:
            try:
                conn.rollback()
            except Exception as _rb:
                logger.debug("ignored %s", _rb)
            logger.warning("[Error Trace DB Mirror Warning] %s: %s", safe_code, e)
        _record_project_agent(conn, safe_code, agent_name)

    return {"status": "logged", "agent": agent_name}


@router.post("/memory/error/resolve")
def resolve_error_traces(data: ErrorResolvePayload, request: Request):
    """Tandai error trace sebagai RESOLVED di DB error_traces dan catat penutup di error-traces.log."""
    agent_name = _resolve_agent_name(request, data.agent_name)
    safe_code = validate_project_code(data.project_code, allow_global=False)
    safe_note = scrub_dlp_text(data.resolution_note)
    project_docs_dir = resolve_project_docs_dir(settings.LOCOMO_HOME, safe_code)
    project_docs_dir.mkdir(parents=True, exist_ok=True)
    error_path = project_docs_dir / "error-traces.log"
    timestamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    scope_label = f" (id={data.error_id})" if data.error_id else ""
    with open(error_path, "a", encoding="utf-8") as f:
        f.write(f"[{timestamp}] [{agent_name}] RESOLVED{scope_label}: {safe_note}\n")

    resolved_count = 0
    with db_connection(register=False) as conn:
        try:
            cur = conn.cursor()
            try:
                if data.error_id:
                    cur.execute("""
                        UPDATE error_traces
                        SET status = 'RESOLVED',
                            resolved_at = CURRENT_TIMESTAMP,
                            resolved_by = %s,
                            resolution_note = %s
                        WHERE project_code = %s AND id::text = %s AND status <> 'RESOLVED';
                    """, (agent_name, safe_note, safe_code, str(data.error_id)))
                else:
                    cur.execute("""
                        UPDATE error_traces
                        SET status = 'RESOLVED',
                            resolved_at = CURRENT_TIMESTAMP,
                            resolved_by = %s,
                            resolution_note = %s
                        WHERE project_code = %s AND status = 'OPEN';
                    """, (agent_name, safe_note, safe_code))
                resolved_count = cur.rowcount or 0
                conn.commit()
            finally:
                cur.close()
        except Exception as e:
            try:
                conn.rollback()
            except Exception as _rb:
                logger.debug("ignored %s", _rb)
            logger.warning("[Error Trace Resolve DB Warning] %s: %s", safe_code, e)
        _record_project_agent(conn, safe_code, agent_name)

    return {
        "status": "resolved",
        "project_code": safe_code,
        "error_id": data.error_id,
        "resolved_db_count": resolved_count,
        "agent": agent_name,
    }


class GraphPushPayload(BaseModel):
    repo_map: str
    symbols: Optional[Dict[str, Any]] = None
    commit_sha: Optional[str] = None
    scanned_at: Optional[str] = None
    agent_name: Optional[str] = None


@router.post("/context/{project_code}/graph")
def push_project_graph(project_code: str, data: GraphPushPayload, request: Request):
    """Menerima hasil AST repo-map.txt + symbols.json dari Host Watcher atau CLI `locomo scan` (Zero Docker Mount)."""
    agent_name = _resolve_agent_name(request, data.agent_name)
    safe_code = validate_project_code(project_code, allow_global=False)
    project_docs_dir = str(resolve_project_docs_dir(settings.LOCOMO_HOME, safe_code))
    os.makedirs(project_docs_dir, exist_ok=True)

    # Atomic write repo-map.txt
    repo_map_path = os.path.join(project_docs_dir, "repo-map.txt")
    tmp_rm = repo_map_path + ".tmp"
    with open(tmp_rm, "w", encoding="utf-8") as f:
        f.write(data.repo_map)
    os.replace(tmp_rm, repo_map_path)

    symbol_count = 0
    if data.symbols is not None:
        sym_path = os.path.join(project_docs_dir, "symbols.json")
        tmp_sym = sym_path + ".tmp"
        with open(tmp_sym, "w", encoding="utf-8") as f:
            json.dump(data.symbols, f, ensure_ascii=False)
        os.replace(tmp_sym, sym_path)
        symbol_count = int(data.symbols.get("symbol_count", len(data.symbols.get("symbols", []))))

    graph_sync: Optional[Dict[str, Any]] = None
    try:
        from domains.graph.service import sync_code_graph_to_age
        with db_connection(register=False) as conn:
            graph_sync = sync_code_graph_to_age(
                conn=conn,
                project_code=safe_code,
                symbols_data=data.symbols or {},
                commit_sha=data.commit_sha,
            )
    except Exception as _exc:
        logger.debug("graph sync skipped for %s: %s", safe_code, _exc)

    try:
        from domains.events.service import emit_event
        emit_event(
            project_code=project_code,
            event_type="GRAPH_UPDATED",
            action="HYBRID_GRAPH_PUSH",
            payload={"commit_sha": data.commit_sha, "symbol_count": symbol_count, "repo_map_bytes": len(data.repo_map.encode("utf-8"))},
            source_agent=agent_name,
        )
    except Exception as _exc:
        logger.debug("ignored %s", _exc)

    return {
        "status": "success",
        "project_code": project_code,
        "repo_map_bytes": len(data.repo_map.encode("utf-8")),
        "symbol_count": symbol_count,
        "commit_sha": data.commit_sha,
        "graph_sync": graph_sync,
    }


# ── Long-Term Memory (pgvector) ────────────────────────────────────────────────
class MemoryStore(BaseModel):
    project_code: str
    type:         str
    content:      str
    metadata:     dict
    agent_name:   Optional[str] = None


@router.post("/memory/store")
def store_memory(data: MemoryStore, request: Request):
    agent_name = _resolve_agent_name(request, data.agent_name)
    safe_code = validate_project_code(data.project_code, allow_global=False)
    evaluate_pre_execution(
        PolicyRequest(
            operation="memory.store",
            capability="memory.write",
            project_code=safe_code,
            principal=getattr(getattr(request, "state", None), "principal", None),
            actor_attribution=agent_name,
        )
    )
    data.project_code = safe_code
    data.content = scrub_dlp_text(data.content or "")
    meta = data.metadata.copy() if data.metadata else {}
    meta["agent_name"] = agent_name
    meta["stored_at"] = datetime.now().isoformat()

    norm_content = " ".join((data.content or "").split())
    content_hash = hashlib.sha256(norm_content.encode("utf-8")).hexdigest()

    # Deduplikasi ringan berbasis content_hash sebelum memanggil Ollama
    with db_connection() as conn:
        cur = conn.cursor()
        try:
            cur.execute("""
                SELECT id FROM cognitive_memories
                WHERE project_code = %s AND content_hash = %s
                LIMIT 1;
            """, (data.project_code, content_hash))
            dup = cur.fetchone()
            if dup:
                return {"status": "duplicate_skipped", "id": str(dup[0]), "agent": agent_name, "content_hash": content_hash}
        except Exception:
            conn.rollback()
        finally:
            cur.close()

    embedding = generate_embedding(data.content)
    embedding = validate_embedding_dim(embedding, "generate_embedding")

    with db_connection() as conn:
        cur = conn.cursor()
        try:
            try:
                cur.execute(
                    "INSERT INTO cognitive_memories (project_code, memory_type, content, metadata, embedding_v2, embedding_v2_model, embedding_version, content_hash) VALUES (%s, %s, %s, %s, %s, %s, %s, %s)",
                    (data.project_code, data.type, data.content, Json(meta), embedding, settings.EMBEDDING_MODEL, 2, content_hash)
                )
            except Exception:
                conn.rollback()
                cur.execute(
                    "INSERT INTO cognitive_memories (project_code, memory_type, content, metadata, embedding_v2) VALUES (%s, %s, %s, %s, %s)",
                    (data.project_code, data.type, data.content, Json(meta), embedding)
                )
            conn.commit()
        finally:
            cur.close()
        _record_project_agent(conn, data.project_code, agent_name)
    return {"status": "stored", "agent": agent_name, "content_hash": content_hash, "embedding_model": settings.EMBEDDING_MODEL, "dim": settings.EMBEDDING_DIM}


class MemoryQuery(BaseModel):
    project_code:   str
    query:          str
    top_k:          int = 3
    agent_name:     Optional[str] = None
    memory_type:    Optional[str] = None
    min_score:      float = 0.0
    hybrid:         bool = True
    recency_weight: float = 0.1


def _rank_hybrid_memories(
    candidates: list[dict],
    *,
    top_k: int,
    min_score: float = 0.0,
    hybrid: bool = True,
    recency_weight: float = 0.1,
    rrf_k: int = 60,
) -> list[dict]:
    """Rank candidate memories using RRF over vector similarity + FTS rank + recency decay."""
    import math
    if not candidates:
        return []

    now_dt = datetime.now()
    vec_order = sorted(candidates, key=lambda c: c.get("vector_score", 0.0), reverse=True)
    vec_rank = {c["id"]: idx + 1 for idx, c in enumerate(vec_order)}

    fts_order = sorted(candidates, key=lambda c: c.get("fts_score", 0.0), reverse=True)
    fts_rank = {
        c["id"]: idx + 1
        for idx, c in enumerate(fts_order)
        if c.get("fts_score", 0.0) > 0.0
    }

    scored = []
    for c in candidates:
        v_score = float(c.get("vector_score", 0.0))
        if v_score < min_score:
            continue
        f_score = float(c.get("fts_score", 0.0))
        created = c.get("created_at")
        age_days = 0.0
        if created is not None:
            try:
                created_naive = created.replace(tzinfo=None) if getattr(created, "tzinfo", None) else created
                age_days = max(0.0, (now_dt - created_naive).total_seconds() / 86400.0)
            except Exception:
                age_days = 0.0
        recency = math.exp(-age_days / 90.0)

        if hybrid:
            rrf = 1.0 / (rrf_k + vec_rank[c["id"]])
            if c["id"] in fts_rank:
                rrf += 1.0 / (rrf_k + fts_rank[c["id"]])
            final_score = round(v_score * (1.0 - recency_weight) + recency * recency_weight + rrf, 6)
        else:
            final_score = round(v_score, 6)

        scored.append({
            "id": str(c["id"]),
            "content": c["content"],
            "metadata": c["metadata"],
            "score": final_score,
            "vector_score": round(v_score, 6),
            "fts_score": round(f_score, 6),
            "source_embedding": c.get("source_embedding", "v2"),
        })

    scored.sort(key=lambda r: r["score"], reverse=True)
    return scored[:top_k]


@router.post("/memory/query")
def query_memory(data: MemoryQuery, request: Request):
    agent_name = _resolve_agent_name(request, data.agent_name)
    safe_code = validate_project_code(data.project_code, allow_global=False)
    evaluate_pre_execution(
        PolicyRequest(
            operation="memory.query",
            capability="memory.read",
            project_code=safe_code,
            principal=getattr(getattr(request, "state", None), "principal", None),
            actor_attribution=agent_name,
        )
    )
    embedding = generate_embedding(data.query)
    embedding = validate_embedding_dim(embedding, "generate_embedding")

    mode = f"v2_{settings.EMBEDDING_MODEL}_{settings.EMBEDDING_DIM}"
    fetch_k = max(data.top_k * 3, 15) if data.hybrid else data.top_k
    candidates: list[dict] = []
    seen_ids: set[str] = set()
    needs_legacy_fallback = False

    type_clause = "AND memory_type = %(mtype)s" if data.memory_type else ""
    base_params = {
        "emb": embedding,
        "code": safe_code,
        "qtext": data.query,
        "k": fetch_k,
        "mtype": data.memory_type,
    }

    with db_connection() as conn:
        cur = conn.cursor()
        try:
            try:
                cur.execute("SELECT 1 FROM cognitive_memories LIMIT 1;")
                cur.execute("SET LOCAL hnsw.iterative_scan = relaxed_order;")
            except Exception:
                conn.rollback()

            cur.execute(f"""
                SELECT id, content, metadata, created_at,
                       1 - (embedding_v2 <=> %(emb)s::vector) AS similarity,
                       ts_rank(to_tsvector('simple', coalesce(content, '')), plainto_tsquery('simple', %(qtext)s)) AS fts_score
                FROM cognitive_memories
                WHERE project_code = %(code)s
                  AND embedding_v2 IS NOT NULL
                  {type_clause}
                ORDER BY embedding_v2 <=> %(emb)s::vector
                LIMIT %(k)s
            """, base_params)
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

            # Fill remaining slots from legacy v1 embeddings when project has mixed v2/v1 rows
            if len(v2_rows) < data.top_k:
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
        finally:
            cur.close()

        if not needs_legacy_fallback:
            _record_project_agent(conn, safe_code, agent_name)

    # Fallback aman ke kolom legacy 1536-dim bila proyek arsip belum sepenuhnya di-backfill
    if needs_legacy_fallback:
        leg_emb = generate_embedding(
            data.query,
            model=settings.LEGACY_EMBEDDING_MODEL,
            expected_dim=settings.LEGACY_EMBEDDING_DIM,
        )
        leg_params = {
            "emb": leg_emb,
            "code": safe_code,
            "qtext": data.query,
            "k": fetch_k,
            "mtype": data.memory_type,
        }
        with db_connection() as conn:
            cur = conn.cursor()
            try:
                try:
                    cur.execute("SELECT 1 FROM cognitive_memories LIMIT 1;")
                    cur.execute("SET LOCAL hnsw.iterative_scan = relaxed_order;")
                except Exception:
                    conn.rollback()
                cur.execute(f"""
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
                """, leg_params)
                for r in cur.fetchall():
                    rid = str(r[0])
                    if rid in seen_ids:
                        continue
                    seen_ids.add(rid)
                    candidates.append({
                        "id": rid,
                        "content": r[1],
                        "metadata": r[2],
                        "created_at": r[3],
                        "vector_score": float(r[4]) if r[4] is not None else 0.0,
                        "fts_score": float(r[5]) if r[5] is not None else 0.0,
                        "source_embedding": "v1_legacy",
                    })
                mode = (
                    "hybrid_v2_v1_fallback"
                    if any(c["source_embedding"] == "v2" for c in candidates)
                    else f"v1_fallback_{settings.LEGACY_EMBEDDING_MODEL}_{settings.LEGACY_EMBEDDING_DIM}"
                )
            finally:
                cur.close()
            _record_project_agent(conn, safe_code, agent_name)

    results = _rank_hybrid_memories(
        candidates,
        top_k=data.top_k,
        min_score=data.min_score,
        hybrid=data.hybrid,
        recency_weight=data.recency_weight,
    )
    return {
        "status": "success",
        "data": results,
        "agent": agent_name,
        "embedding_mode": mode,
        "hybrid": data.hybrid,
    }


# ── Cognitive Memory Operations & Backfill Control (Tahap 1 locomo.vision) ────
@router.get("/memory/status", summary="Cognitive Memory Coverage, Duplicates & HNSW v2 Diagnostics")
def api_memory_status(project_code: Optional[str] = None, top_projects: int = 50):
    return get_memory_status(project_code=project_code, top_projects=top_projects)


@router.post("/memory/backfill/start", summary="Start Resumable Single-Flight embedding_v2 Backfill Batch")
def api_memory_backfill_start(data: MemoryBackfillStartPayload, request: Request):
    agent_name = _resolve_agent_name(request, data.agent_name)
    return start_backfill(
        project_code=data.project_code,
        batch_size=data.batch_size,
        max_rows=data.max_rows,
        sleep_ms=data.sleep_ms,
        actor=agent_name,
        run_async=data.run_async,
    )


@router.get("/memory/backfill/status", summary="Get Live embedding_v2 Backfill Worker Status")
def api_memory_backfill_status():
    return {"status": "ok", "backfill": get_backfill_status()}


@router.post("/memory/backfill/cancel", summary="Gracefully Cancel Running embedding_v2 Backfill Worker")
def api_memory_backfill_cancel():
    return cancel_backfill()


@router.post("/memory/resolve", summary="Soft-Delete (deduplicate/archive) or Re-Embed Cognitive Memories")
def api_memory_resolve(data: MemoryResolvePayload, request: Request):
    agent_name = _resolve_agent_name(request, data.agent_name)
    return resolve_memories(
        action=data.action,
        project_code=data.project_code,
        ids=data.ids,
        reason=data.reason,
        note=data.note,
        max_rows=data.max_rows,
        actor=agent_name,
    )


@router.get("/memory/archive", summary="List Soft-Deleted Rows in cognitive_memories_archive")
def api_memory_archive_list(
    project_code: Optional[str] = None,
    batch_id: Optional[str] = None,
    limit: int = 50,
):
    return list_archived_memories(project_code=project_code, batch_id=batch_id, limit=limit)


@router.post("/memory/archive/restore", summary="Restore Archived Memories Back to cognitive_memories")
def api_memory_archive_restore(data: MemoryArchiveRestorePayload, request: Request):
    agent_name = _resolve_agent_name(request, data.agent_name)
    return restore_archived_memories(
        original_ids=data.original_ids,
        batch_id=data.batch_id,
        reembed=data.reembed,
        actor=agent_name,
    )


@router.post("/memory/index/build-hnsw-v2", summary="Build HNSW Index on embedding_v2 (CONCURRENTLY)")
def api_memory_build_hnsw_v2(data: Optional[MemoryHnswBuildPayload] = None):
    payload = data or MemoryHnswBuildPayload()
    return build_hnsw_v2_index(m=payload.m, ef_construction=payload.ef_construction)


@router.get("/memory/changelog", summary="Read Structured Changelog Entries for a Project")
def api_get_changelog(project_code: str, limit: int = 50):
    return get_changelog_entries(project_code=project_code, limit=limit)


@router.get("/memory/cortex/backups", summary="List Available cortex.json Backup Snapshots")
def api_list_cortex_backups(project_code: str):
    safe_code = validate_project_code(project_code, allow_global=True)
    backups = list_backups(settings.LOCOMO_HOME, safe_code)
    return {"status": "success", "project_code": safe_code, "count": len(backups), "backups": backups}


@router.post("/memory/cortex/rollback", summary="Rollback cortex.json from a Backup Snapshot & Sync DB")
def api_rollback_cortex(data: CortexRollbackPayload, request: Request):
    agent_name = _resolve_agent_name(request, data.agent_name)
    res = rollback_cortex_from_backup(
        locomo_home=settings.LOCOMO_HOME,
        project_code=data.project_code,
        filename=data.filename,
        actor=agent_name,
    )
    with db_connection(register=False) as conn:
        _sync_cortex_state_db(conn, res["project_code"], res["cortex"], agent_name)
        _record_project_agent(conn, res["project_code"], agent_name)
    return res


def _enrich_bundle_with_ontology(bundle: Dict[str, Any], project_code: str, task_focus: Optional[str]) -> Dict[str, Any]:
    """Additively enrich Context Compiler bundle with ontology entities, workflow & gates (Q9)."""
    try:
        from kernel.ontology import resolve_entities_in_text
        from kernel.packs import load_all_packs

        packs = load_all_packs(project_code=project_code, locomo_home=settings.LOCOMO_HOME)
        focus_text = " ".join(
            [
                task_focus or "",
                " ".join(str(t.get("label", "")) for t in (bundle.get("active_tasks") or [])[:5]),
            ]
        ).strip()
        bundle["canonical_entities"] = resolve_entities_in_text(packs["ontology"], focus_text)
        wf = packs["workflows"][0] if packs["workflows"] else None
        bundle["active_workflow"] = wf.metadata.name if wf else None
        bundle["required_gates"] = [
            g.id
            for vp in packs["verifiers"]
            for g in vp.gates
        ]
        bundle["mcp_profile"] = "core"
    except Exception as exc:
        logger.warning("Ontology enrichment skipped for %s: %s", project_code, exc)
    return bundle


# ── Context Optimizer v2 & Precision Symbol Endpoints (Fase 3) ────────────────
@router.get("/context/{project_code}/bundle")
def api_get_context_bundle(project_code: str, task_focus: Optional[str] = None):
    """
    Menyajikan Unified Context Bundle (~600 token) untuk konsumsi instan para Worker Agents.
    Merangkum Cortex state, Active Tasks, Tech Stack & Allowed Tools, Structural AST Skeleton, dan 3 Changelog terakhir.
    Diperkaya secara aditif dengan canonical_entities, active_workflow, required_gates & mcp_profile (Q9).
    """
    conn = get_db_connection(register=False)
    bundle = build_unified_context_bundle(conn, project_code, settings.LOCOMO_HOME, task_focus)
    conn.close()
    return _enrich_bundle_with_ontology(bundle, project_code, task_focus)


@router.post("/context/bundle")
def api_post_context_bundle(data: ContextBundlePayload):
    conn = get_db_connection(register=False)
    bundle = build_unified_context_bundle(conn, data.project_code, settings.LOCOMO_HOME, data.task_focus)
    conn.close()
    return _enrich_bundle_with_ontology(bundle, data.project_code, data.task_focus)


def _do_symbol_lookup(project_code: str, query: str, x_runtime_os: str = "wsl") -> Dict[str, Any]:
    safe_code = validate_project_code(project_code, allow_global=False)
    project_docs_dir = str(resolve_project_docs_dir(settings.LOCOMO_HOME, safe_code))
    q_clean = (query or "").strip()
    q_lower = q_clean.lower()

    # 1. Fast deterministic lookup via symbols.json (<2ms, Zero-Docker-Mount safe)
    sym_path = os.path.join(project_docs_dir, "symbols.json")
    if q_lower and os.path.exists(sym_path):
        try:
            with open(sym_path, "r", encoding="utf-8", errors="ignore") as f:
                sym_data = json.load(f) or {}
            scored = []
            for sym in sym_data.get("symbols") or []:
                name = str(sym.get("name") or "")
                name_low = name.lower()
                if name_low == q_lower:
                    rank = 3
                elif name_low.startswith(q_lower):
                    rank = 2
                elif q_lower in name_low:
                    rank = 1
                else:
                    continue
                scored.append((rank, {
                    "symbol": name,
                    "kind": sym.get("kind", "symbol"),
                    "file": sym.get("file", ""),
                    "line": sym.get("line", 0),
                    "signature": f"{sym.get('kind', 'symbol')} {name}",
                    "snippet": f"{sym.get('file', '')}:L{sym.get('line', 0)} ({sym.get('kind', 'symbol')} {name})",
                }))
            if scored:
                scored.sort(key=lambda x: (-x[0], len(x[1]["symbol"]), x[1]["file"]))
                results = [item[1] for item in scored[:10]]
                return {
                    "status": "success",
                    "project_code": safe_code,
                    "symbol": q_clean,
                    "source": "symbols.json",
                    "count": len(results),
                    "results": results,
                }
        except Exception as _exc:
            logger.debug("symbols.json lookup fallback for %s: %s", safe_code, _exc)

    # 2. Live filesystem lookup if project directory is mounted
    conn = get_db_connection(register=False)
    meta = lookup_project_metadata(conn, safe_code)
    conn.close()
    if not meta:
        return {"status": "error", "message": f"Proyek '{safe_code}' tidak ditemukan."}

    project_dir = resolve_runtime_path(meta, x_runtime_os)
    if not os.path.exists(project_dir):
        project_dir = meta.get("wsl_path") or meta.get("windows_path") or ""

    if os.path.exists(project_dir):
        matches = lookup_symbol_in_project(project_dir, q_clean)
        return {
            "status": "success",
            "project_code": safe_code,
            "symbol": q_clean,
            "source": "filesystem",
            "count": len(matches),
            "results": matches
        }

    # 3. Fallback: scan repo-map.txt in docs/{project_code}/
    repo_map_path = os.path.join(project_docs_dir, "repo-map.txt")
    if os.path.exists(repo_map_path):
        matches = []
        try:
            with open(repo_map_path, "r", encoding="utf-8", errors="ignore") as f:
                lines = f.readlines()
            current_file = ""
            for idx, line in enumerate(lines, 1):
                l_str = line.strip()
                if l_str.startswith("FILE: "):
                    current_file = l_str[6:].split(" ")[0].strip()
                elif q_lower and q_lower in l_str.lower():
                    matches.append({
                        "symbol": q_clean,
                        "kind": "signature",
                        "file": current_file,
                        "line": idx,
                        "signature": l_str,
                        "snippet": l_str
                    })
                    if len(matches) >= 10:
                        break
            return {
                "status": "success",
                "project_code": safe_code,
                "symbol": q_clean,
                "source": "repo-map.txt",
                "count": len(matches),
                "results": matches
            }
        except Exception as e:
            return {"status": "error", "message": f"Gagal membaca repo-map: {e}"}

    return {"status": "error", "message": f"Direktori proyek '{safe_code}' ({project_dir}) tidak dapat diakses dan symbols.json/repo-map.txt belum ada."}


@router.get("/context/{project_code}/symbol/{symbol_name}")
def api_lookup_symbol_get(project_code: str, symbol_name: str, x_runtime_os: Optional[str] = Header(default="wsl")):
    """
    Precision Symbol Lookup API:
    Menemukan lokasi file, nomor baris, kind, dan signature cuplikan dari simbol kode dalam <5ms.
    """
    res = _do_symbol_lookup(project_code, symbol_name, x_runtime_os or "wsl")
    if res.get("status") == "error":
        raise HTTPException(status_code=404, detail=res.get("message"))
    return res


@router.post("/context/symbol/lookup")
def api_lookup_symbols(data: SymbolLookupPayload, x_runtime_os: Optional[str] = Header(default="wsl")):
    """
    Pencarian simbol via payload POST (kompatibel MCP dan REST).
    """
    res = _do_symbol_lookup(data.project_code, data.query, x_runtime_os or "wsl")
    if res.get("status") == "error":
        raise HTTPException(status_code=404, detail=res.get("message"))
    return res


@router.get("/context/{project_code}/repo-map")
def api_get_repo_map_get(project_code: str, force_refresh: Optional[bool] = False, x_runtime_os: Optional[str] = Header(default="wsl")):
    return api_get_repo_map(RepoMapPayload(project_code=project_code, force_refresh=force_refresh), x_runtime_os=x_runtime_os or "wsl")


@router.post("/context/repo-map")
def api_get_repo_map(data: RepoMapPayload, x_runtime_os: Optional[str] = Header(default="wsl")):
    """
    Mengembalikan Zero-Body AST Skeleton (repo-map.txt) proyek aktif.
    """
    project_docs_dir = os.path.join(settings.LOCOMO_HOME, "docs", data.project_code)
    repo_map_path = os.path.join(project_docs_dir, "repo-map.txt")

    if os.path.exists(repo_map_path) and not data.force_refresh:
        try:
            with open(repo_map_path, "r", encoding="utf-8", errors="ignore") as f:
                content = f.read()
            return {"status": "success", "project_code": data.project_code, "repo_map": content}
        except Exception as _exc:
            logger.debug("ignored %s", _exc)

    # Generate on-the-fly jika belum ada atau di-force
    conn = get_db_connection(register=False)
    meta = lookup_project_metadata(conn, data.project_code)
    conn.close()

    if meta:
        project_dir = resolve_runtime_path(meta, x_runtime_os) or meta.get("wsl_path") or meta.get("windows_path") or ""
        if os.path.exists(project_dir):
            content = generate_repo_map(project_dir)
            os.makedirs(project_docs_dir, exist_ok=True)
            with open(repo_map_path, "w", encoding="utf-8") as f:
                f.write(content)
            return {"status": "success", "project_code": data.project_code, "repo_map": content}

    raise HTTPException(status_code=404, detail=f"repo-map.txt untuk proyek '{data.project_code}' belum tersedia dan path tidak ditemukan.")


# ── Smart Tool Adapter Endpoints (Fase 3) ────────────────────────────────────
