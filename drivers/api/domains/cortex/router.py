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
from core.database import get_db_connection
from domains.cortex.service import VALID_PHASES, read_cortex, write_cortex_atomic
from utils.path_resolver import lookup_project_metadata, resolve_runtime_path
from symbol_lookup import lookup_symbol_in_project
from generate_repo_map import generate_repo_map
from graphify_daemon import build_unified_context_bundle
from core.config import settings


def _resolve_agent_name(request: Optional[Request] = None, explicit_name: Optional[str] = None) -> str:
    if explicit_name and explicit_name.strip():
        return explicit_name.strip()
    if request:
        h_name = request.headers.get("X-Agent-Name") or request.headers.get("X-Agent-Id")
        if h_name:
            return h_name.strip()
        ua = request.headers.get("User-Agent", "").lower()
        if "opencode" in ua:
            return "opencode"
        elif "antigravity" in ua:
            return "antigravity"
        elif "cursor" in ua:
            return "cursor"
        elif "aider" in ua:
            return "aider"
        elif "openclaw" in ua:
            return "openclaw"
        elif "hermes" in ua:
            return "hermes"
    return "unknown-agent"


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
        print(f"[Record Agent Error] {e}")


router = APIRouter(tags=["Cortex"])

class ProjectInit(BaseModel):
    project_code:  str
    project_name:  str
    wsl_path:      Optional[str] = None
    windows_path:  Optional[str] = None
    api_key_hash:  Optional[str] = None
    tech_stack:    Optional[Dict[str, str]] = None
    agent_name:    Optional[str] = None

class ContextBundlePayload(BaseModel):
    project_code: str
    task_focus: Optional[str] = None



@router.post("/project/init")
def init_project(data: ProjectInit, request: Request):
    agent_name = _resolve_agent_name(request, data.agent_name)
    conn = get_db_connection()
    cur = conn.cursor()
    cur.execute("""
        INSERT INTO os_projects
            (project_code, project_name, wsl_path, windows_path, api_key_hash, tech_stack, last_agent, last_agent_at)
        VALUES (%s, %s, %s, %s, %s, %s, %s, CURRENT_TIMESTAMP)
        ON CONFLICT (project_code) DO UPDATE SET
            project_name  = EXCLUDED.project_name,
            wsl_path      = COALESCE(EXCLUDED.wsl_path,     os_projects.wsl_path),
            windows_path  = COALESCE(EXCLUDED.windows_path, os_projects.windows_path),
            api_key_hash  = COALESCE(EXCLUDED.api_key_hash, os_projects.api_key_hash),
            tech_stack    = COALESCE(EXCLUDED.tech_stack,   os_projects.tech_stack),
            last_agent    = EXCLUDED.last_agent,
            last_agent_at = CURRENT_TIMESTAMP
    """, (data.project_code, data.project_name, data.wsl_path, data.windows_path, data.api_key_hash, Json(data.tech_stack) if data.tech_stack else None, agent_name))
    conn.commit()
    cur.close()
    conn.close()

    # Pillar 1: Scaffolding docs/{project_code}/
    project_docs_dir = os.path.join(settings.LOCOMO_HOME, "docs", data.project_code)
    wiki_dir = os.path.join(project_docs_dir, "wiki")
    os.makedirs(wiki_dir, exist_ok=True)

    cortex_path = os.path.join(project_docs_dir, "cortex.json")
    if not os.path.exists(cortex_path):
        initial_cortex = {
            "version": "12.0",
            "current_phase": "TRIAGE",
            "active_tasks": [],
            "status": "IDLE",
            "tech_stack": data.tech_stack or {},
            "last_agent": agent_name,
            "last_agent_at": datetime.now().isoformat(),
            "last_updated": datetime.now().isoformat()
        }
        with open(cortex_path, "w") as f:
            json.dump(initial_cortex, f, indent=2)

    changelog_path = os.path.join(project_docs_dir, "changelog.md")
    if not os.path.exists(changelog_path):
        with open(changelog_path, "w") as f:
            f.write(f"# Changelog Project: {data.project_name}\n\n*Diinisiasi pada: {datetime.now().isoformat()} oleh [{agent_name}]*\n\n")

    error_path = os.path.join(project_docs_dir, "error-traces.log")
    if not os.path.exists(error_path):
        with open(error_path, "w") as f:
            f.write(f"=== Error Traces Log: {data.project_code} ===\n")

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

    return {
        "status": "success",
        "project": data.project_code,
        "docs_path": project_docs_dir,
        "wsl_path": data.wsl_path,
        "windows_path": data.windows_path,
        "last_agent": agent_name
    }


# ── Pilar 2: Smart Environment Project Metadata ───────────────────────────────
@router.get("/project/metadata")
def get_project_metadata(project_code: str, x_runtime_os: Optional[str] = Header(default="wsl")):
    conn = get_db_connection()
    meta = lookup_project_metadata(conn, project_code)
    conn.close()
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
    """
    On-Demand Loader:
    Memeriksa status aktif model di RAM. Jika sedang tidak aktif (unloaded),
    jalankan inisiasi pemuatan ke RAM dengan timeout yang aman (60s).
    Setelah selesai, model mengikuti siklus unload alami bawaan Ollama (5 menit idle).
    """
    if not is_model_loaded(settings.EMBEDDING_MODEL):
        print(f"[Ollama On-Demand] Model '{settings.EMBEDDING_MODEL}' tidak aktif di RAM. Memuat ke memori...")
        try:
            res = requests.post(
                f"{settings.OLLAMA_URL}/api/embeddings",
                json={"model": settings.EMBEDDING_MODEL, "prompt": "init"},
                timeout=60
            )
            if res.status_code == 200:
                print(f"[Ollama On-Demand] Model '{settings.EMBEDDING_MODEL}' berhasil dimuat ke RAM.")
        except Exception as e:
            print(f"[Ollama On-Demand Warning] Gagal pre-load model: {e}")


def generate_embedding(text: str) -> List[float]:
    """
    Menghasilkan embedding 1536-dimensi murni menggunakan model Ollama lokal (qwen2.5:1.5b).
    Memeriksa status aktif model di RAM sebelum eksekusi.
    """
    ensure_embedding_model_loaded()
    try:
        res = requests.post(
            f"{settings.OLLAMA_URL}/api/embeddings",
            json={"model": settings.EMBEDDING_MODEL, "prompt": text},
            timeout=60
        )
        if res.status_code == 200:
            emb = res.json().get("embedding")
            if emb and len(emb) == settings.EMBEDDING_DIM:
                return emb
            else:
                got = len(emb) if emb else 0
                raise RuntimeError(f"Model {settings.EMBEDDING_MODEL} mengembalikan dimensi {got}, diharapkan {settings.EMBEDDING_DIM}.")
        else:
            raise RuntimeError(f"Ollama embedding error HTTP {res.status_code}: {res.text}")
    except Exception as e:
        print(f"[FATAL EMBEDDING ERROR] Gagal menghasilkan embedding lokal dari {settings.EMBEDDING_MODEL}: {e}")
        raise HTTPException(
            status_code=503,
            detail=f"Layanan embedding lokal ({settings.EMBEDDING_MODEL}) tidak tersedia atau gagal: {str(e)}"
        )


@router.post("/memory/cortex/transition")
def update_cortex_state(data: CortexTransition, request: Request):
    agent_name = _resolve_agent_name(request, data.agent_name)
    phase = data.phase.upper()
    try:
        state = read_cortex(settings.LOCOMO_HOME, data.project_code)
    except HTTPException as he:
        if he.status_code == 404:
            state = {"version": "12.0", "current_phase": "TRIAGE", "status": "IDLE", "active_tasks": []}
        else:
            raise he

    state["version"] = "12.0"
    state["current_phase"] = phase
    state["status"] = data.status or state.get("status", "RUNNING")
    if data.active_tasks is not None:
        state["active_tasks"] = data.active_tasks
    state["last_agent"] = agent_name
    state["last_agent_at"] = datetime.now().isoformat()
    state["last_updated"] = datetime.now().isoformat()

    write_cortex_atomic(settings.LOCOMO_HOME, data.project_code, state)

    conn = get_db_connection(register=False)
    _record_project_agent(conn, data.project_code, agent_name)
    conn.close()

    return {"status": "success", "cortex": state}


class LogPayload(BaseModel):
    project_code: str
    message: str
    agent_name: Optional[str] = None


@router.post("/memory/changelog")
def append_changelog(data: LogPayload, request: Request):
    agent_name = _resolve_agent_name(request, data.agent_name)
    project_docs_dir = os.path.join(settings.LOCOMO_HOME, "docs", data.project_code)
    os.makedirs(project_docs_dir, exist_ok=True)
    changelog_path = os.path.join(project_docs_dir, "changelog.md")
    timestamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    with open(changelog_path, "a") as f:
        f.write(f"- **[{timestamp}] [{agent_name}]** {data.message}\n")

    conn = get_db_connection(register=False)
    _record_project_agent(conn, data.project_code, agent_name)
    conn.close()

    return {"status": "logged", "agent": agent_name}


@router.post("/memory/error")
def append_error(data: LogPayload, request: Request):
    agent_name = _resolve_agent_name(request, data.agent_name)
    project_docs_dir = os.path.join(settings.LOCOMO_HOME, "docs", data.project_code)
    os.makedirs(project_docs_dir, exist_ok=True)
    error_path = os.path.join(project_docs_dir, "error-traces.log")
    timestamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    with open(error_path, "a") as f:
        f.write(f"[{timestamp}] [{agent_name}] ERROR: {data.message}\n")

    conn = get_db_connection(register=False)
    _record_project_agent(conn, data.project_code, agent_name)
    conn.close()

    return {"status": "logged", "agent": agent_name}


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
    meta = data.metadata.copy() if data.metadata else {}
    meta["agent_name"] = agent_name
    meta["stored_at"] = datetime.now().isoformat()

    embedding = generate_embedding(data.content)
    embedding = validate_embedding_dim(embedding, "generate_embedding")

    conn = get_db_connection()
    cur = conn.cursor()
    cur.execute(
        "INSERT INTO cognitive_memories (project_code, memory_type, content, metadata, embedding) VALUES (%s, %s, %s, %s, %s)",
        (data.project_code, data.type, data.content, Json(meta), embedding)
    )
    conn.commit()
    cur.close()
    _record_project_agent(conn, data.project_code, agent_name)
    conn.close()
    return {"status": "stored", "agent": agent_name}


class MemoryQuery(BaseModel):
    project_code: str
    query:        str
    top_k:        int = 3
    agent_name:   Optional[str] = None


@router.post("/memory/query")
def query_memory(data: MemoryQuery, request: Request):
    agent_name = _resolve_agent_name(request, data.agent_name)
    embedding = generate_embedding(data.query)
    embedding = validate_embedding_dim(embedding, "generate_embedding")

    conn = get_db_connection()
    cur = conn.cursor()
    cur.execute("""
        SELECT content, metadata, 1 - (embedding <=> %(emb)s::vector) AS similarity
        FROM cognitive_memories
        WHERE project_code = %(code)s
        ORDER BY embedding <=> %(emb)s::vector LIMIT %(k)s
    """, {"emb": embedding, "code": data.project_code, "k": data.top_k})
    results = [{"content": r[0], "metadata": r[1], "score": r[2]} for r in cur.fetchall()]
    cur.close()
    _record_project_agent(conn, data.project_code, agent_name)
    conn.close()
    return {"status": "success", "data": results, "agent": agent_name}


# ── WebSocket Bridge ────────────────────────────────────────────────────────────
class ConnectionManager:
    def __init__(self):
        self.active_extensions: List[WebSocket] = []
        self.pending_tasks: Dict[str, asyncio.Future] = {}

    async def connect(self, websocket: WebSocket):
        await websocket.accept()
        self.active_extensions.append(websocket)
        print(f"[Locomo Gateway] Chrome Extension connected via WebSocket. Total: {len(self.active_extensions)}")

    def disconnect(self, websocket: WebSocket):
        if websocket in self.active_extensions:
            self.active_extensions.remove(websocket)
            print(f"[Locomo Gateway] Chrome Extension disconnected. Remaining: {len(self.active_extensions)}")

    async def send_task(self, task: dict):
        if not self.active_extensions:
            return None
        
        ws = self.active_extensions[0]
        task_id = task.get("task_id")
        loop = asyncio.get_running_loop()
        future = loop.create_future()
        self.pending_tasks[task_id] = future
        
        try:
            await ws.send_json(task)
            # Menunggu balasan dari ekstensi Chrome (dinaikkan ke 90s untuk inferensi on-device)
            res = await asyncio.wait_for(future, timeout=90.0)
            return res
        except Exception as e:
            print(f"[Locomo Gateway] WS Task {task_id} failed / timed out: {e}")
            return None
        finally:
            self.pending_tasks.pop(task_id, None)

    def handle_incoming_message(self, data: dict):
        if data.get("type") in ["result", "error"] and "task_id" in data:
            task_id = data["task_id"]
            if task_id in self.pending_tasks and not self.pending_tasks[task_id].done():
                self.pending_tasks[task_id].set_result(data)

ws_manager = ConnectionManager()

@router.websocket("/ws/nano")
async def websocket_nano_endpoint(websocket: WebSocket):
    await ws_manager.connect(websocket)
    try:
        while True:
            data = await websocket.receive_json()
            ws_manager.handle_incoming_message(data)
    except WebSocketDisconnect:
        ws_manager.disconnect(websocket)
    except Exception as err:
        print(f"[Locomo Gateway] WebSocket connection error: {err}")
        ws_manager.disconnect(websocket)


class EdgeExecutePayload(BaseModel):
    action: str  # "triage" or "search"
    payload: str

@router.post("/edge/execute")
async def api_edge_execute(data: EdgeExecutePayload):
    """
    Endpoint khusus untuk mendelegasikan task murni ke Chrome Extension (Gemini Nano & Browser).
    Tidak melakukan fallback ke provider berbayar (OpenRouter/Gemini Cloud).
    """
    start_time = datetime.now()
    if not ws_manager.active_extensions:
        return {
            "status": "error",
            "message": "Chrome Extension tidak terhubung (Offline).",
            "latency_seconds": 0.0
        }

    ws_res = await ws_manager.send_task({
        "action": data.action,
        "task_id": f"edge-{datetime.now().timestamp()}",
        "payload": data.payload,
        "query": data.payload
    })

    latency = round((datetime.now() - start_time).total_seconds(), 2)

    if ws_res:
        if ws_res.get("type") == "error":
            return {
                "status": "error",
                "message": ws_res.get("message", "Unknown extension error"),
                "latency_seconds": latency
            }
        if "result" in ws_res:
            return {
                "status": "success",
                "action": data.action,
                "latency_seconds": latency,
                "response": ws_res["result"]
            }

    return {
        "status": "error",
        "message": "Timeout menunggu respons dari Chrome Extension.",
        "latency_seconds": latency
    }


# ── Context Optimizer v2 & Precision Symbol Endpoints (Fase 3) ────────────────
@router.get("/context/{project_code}/bundle")
def api_get_context_bundle(project_code: str, task_focus: Optional[str] = None):
    """
    Menyajikan Unified Context Bundle (~600 token) untuk konsumsi instan para Worker Agents.
    Merangkum Cortex state, Active Tasks, Tech Stack & Allowed Tools, Structural AST Skeleton, dan 3 Changelog terakhir.
    """
    conn = get_db_connection(register=False)
    bundle = build_unified_context_bundle(conn, project_code, settings.LOCOMO_HOME, task_focus)
    conn.close()
    return bundle


@router.post("/context/bundle")
def api_post_context_bundle(data: ContextBundlePayload):
    conn = get_db_connection(register=False)
    bundle = build_unified_context_bundle(conn, data.project_code, settings.LOCOMO_HOME, data.task_focus)
    conn.close()
    return bundle


def _do_symbol_lookup(project_code: str, query: str, x_runtime_os: str = "wsl") -> Dict[str, Any]:
    conn = get_db_connection(register=False)
    meta = lookup_project_metadata(conn, project_code)
    conn.close()
    if not meta:
        return {"status": "error", "message": f"Proyek '{project_code}' tidak ditemukan."}

    project_dir = resolve_runtime_path(meta, x_runtime_os)
    if not os.path.exists(project_dir):
        project_dir = meta.get("wsl_path") or meta.get("windows_path") or ""

    if os.path.exists(project_dir):
        matches = lookup_symbol_in_project(project_dir, query)
        return {
            "status": "success",
            "project_code": project_code,
            "symbol": query,
            "count": len(matches),
            "results": matches
        }

    # Fallback: scan repo-map.txt in docs/{project_code}/
    project_docs_dir = os.path.join(settings.LOCOMO_HOME, "docs", project_code)
    repo_map_path = os.path.join(project_docs_dir, "repo-map.txt")
    if os.path.exists(repo_map_path):
        matches = []
        try:
            with open(repo_map_path, "r", encoding="utf-8", errors="ignore") as f:
                lines = f.readlines()
            current_file = ""
            q_lower = query.lower()
            for idx, line in enumerate(lines, 1):
                l_str = line.strip()
                if l_str.startswith("FILE: "):
                    current_file = l_str[6:].split(" ")[0].strip()
                elif q_lower in l_str.lower():
                    matches.append({
                        "symbol": query,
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
                "project_code": project_code,
                "symbol": query,
                "count": len(matches),
                "results": matches
            }
        except Exception as e:
            return {"status": "error", "message": f"Gagal membaca repo-map: {e}"}

    return {"status": "error", "message": f"Direktori proyek '{project_code}' ({project_dir}) tidak dapat diakses dan repo-map.txt belum ada."}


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
        except Exception:
            pass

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
