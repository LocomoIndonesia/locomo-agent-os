from pydantic import BaseModel, Field
from typing import List, Optional, Dict, Any

class AgentRegisterPayload(BaseModel):
    agent_id: str
    agent_name: Optional[str] = None
    agent_type: Optional[str] = "cli"
    category: Optional[str] = "worker"
    description: Optional[str] = None

class AgentDelegatePayload(BaseModel):
    agent_id: str
    prompt: str
    project_code: Optional[str] = None
    complexity_score: Optional[int] = 1
    injected_model: Optional[str] = None

class TaskCreatePayload(BaseModel):
    project_code: str
    label: str
    complexity_score: Optional[int] = 1
    required_capabilities: Optional[List[str]] = None
    target_agent: Optional[str] = None

class TaskClaimPayload(BaseModel):
    task_id: str
    worker_id: str

class TaskHeartbeatPayload(BaseModel):
    task_id: str
    fencing_token: int = Field(..., ge=1)

class TaskCompletePayload(BaseModel):
    task_id: str
    fencing_token: int = Field(..., ge=1)
    worker_id: Optional[str] = None
    status: Optional[str] = "COMPLETED"
    result_summary: Optional[str] = None

class TaskHandoffPayload(BaseModel):
    to_agent: str
    reason: Optional[str] = "Handoff to next stage"
    context_bundle: Optional[Dict[str, Any]] = None

class LockAcquirePayload(BaseModel):
    files: List[str]
    agent_id: str
    project_code: str
    task_id: Optional[str] = None
    ttl_seconds: Optional[int] = 300

class LockReleasePayload(BaseModel):
    agent_id: str
    project_code: str = Field(..., min_length=1)
    files: Optional[List[str]] = None
