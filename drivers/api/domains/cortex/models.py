from pydantic import BaseModel
from typing import List, Literal, Optional, Dict, Any

ProjectRole = Literal["standalone", "workspace", "subproject"]


class RepoMapPayload(BaseModel):
    project_code: str
    project_dir: Optional[str] = None
    force_refresh: Optional[bool] = False

class SymbolLookupPayload(BaseModel):
    project_code: str
    query: str
    project_dir: Optional[str] = None
    max_results: Optional[int] = 10

class ContextBundlePayload(BaseModel):
    project_code: str
    task_focus: Optional[str] = None

class ProjectInit(BaseModel):
    project_code:        str
    project_name:        str
    wsl_path:            Optional[str] = None
    windows_path:        Optional[str] = None
    api_key_hash:        Optional[str] = None
    tech_stack:          Optional[Dict[str, str]] = None
    agent_name:          Optional[str] = None
    parent_project_code: Optional[str] = None
    workspace_root:      Optional[str] = None
    project_role:        Optional[ProjectRole] = None
    context_boundary:    Optional[Dict[str, Any]] = None

class ProjectEnsurePayload(BaseModel):
    project_code:        str
    project_name:        Optional[str] = None
    wsl_path:            Optional[str] = None
    windows_path:        Optional[str] = None
    client_version:      Optional[str] = None
    agent_name:          Optional[str] = None
    tech_stack:          Optional[Dict[str, str]] = None
    parent_project_code: Optional[str] = None
    workspace_root:      Optional[str] = None
    project_role:        Optional[ProjectRole] = None
    context_boundary:    Optional[Dict[str, Any]] = None

class CortexTransition(BaseModel):
    project_code: str
    phase: str
    status: Optional[str] = "RUNNING"
    active_tasks: Optional[List[dict]] = None
    agent_name: Optional[str] = None

class CortexTaskResolvePayload(BaseModel):
    project_code: str
    task_id: str
    action: Optional[str] = "remove"  # "remove" or "complete"
    note: Optional[str] = None
    agent_name: Optional[str] = None

class LogPayload(BaseModel):
    project_code: str
    message: str
    agent_name: Optional[str] = None

class ErrorResolvePayload(BaseModel):
    project_code: str
    resolution_note: str
    error_id: Optional[str] = None
    agent_name: Optional[str] = None

class MemoryStore(BaseModel):
    project_code: str
    type:         str
    content:      str
    metadata:     dict
    agent_name:   Optional[str] = None

class MemoryQuery(BaseModel):
    project_code:   str
    query:          str
    top_k:          int = 3
    hybrid:         bool = True
    memory_type:    Optional[str] = None
    min_score:      float = 0.0
    recency_weight: float = 0.1
    agent_name:     Optional[str] = None

class MemoryBackfillStartPayload(BaseModel):
    project_code: Optional[str] = None
    batch_size:   int = 16
    max_rows:     int = 100
    sleep_ms:     int = 50
    run_async:    bool = True
    agent_name:   Optional[str] = None

class MemoryResolvePayload(BaseModel):
    action:       str  # deduplicate | archive | reembed
    project_code: Optional[str] = None
    ids:          Optional[List[str]] = None
    reason:       str = "MANUAL"
    note:         Optional[str] = None
    max_rows:     int = 200
    agent_name:   Optional[str] = None

class MemoryArchiveRestorePayload(BaseModel):
    original_ids: Optional[List[str]] = None
    batch_id:     Optional[str] = None
    reembed:      bool = True
    agent_name:   Optional[str] = None

class CortexRollbackPayload(BaseModel):
    project_code: str
    filename:     str
    agent_name:   Optional[str] = None

class MemoryHnswBuildPayload(BaseModel):
    m:               int = 16
    ef_construction: int = 64
