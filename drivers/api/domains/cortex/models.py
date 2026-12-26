from pydantic import BaseModel
from typing import List, Optional, Dict, Any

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
    project_code:  str
    project_name:  str
    wsl_path:      Optional[str] = None
    windows_path:  Optional[str] = None
    api_key_hash:  Optional[str] = None
    tech_stack:    Optional[Dict[str, str]] = None
    agent_name:    Optional[str] = None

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
    project_code: str
    query:        str
    top_k:        int = 3
    agent_name:   Optional[str] = None
