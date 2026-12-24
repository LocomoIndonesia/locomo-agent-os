from pydantic import BaseModel
from typing import Optional

class ToolRegisterPayload(BaseModel):
    tool_name: str
    category: Optional[str] = "general"
    description: Optional[str] = None
    tier_preference: Optional[int] = 1
    docker_cmd: Optional[str] = None
    wsl_cmd: Optional[str] = None
    windows_cmd: Optional[str] = None

class ToolResolvePayload(BaseModel):
    tool_name: str
    args: Optional[str] = ""
    runtime_os: Optional[str] = "wsl"
    service_name: Optional[str] = None

class ToolLogPayload(BaseModel):
    project_code: str
    tool_name: str
    agent_id: Optional[str] = None
    session_id: Optional[str] = None
    command_used: Optional[str] = None
    args_summary: Optional[str] = None
    exit_code: Optional[int] = 0
    duration_ms: Optional[int] = 0
    success: Optional[bool] = True
    env_target: Optional[str] = "dev"
