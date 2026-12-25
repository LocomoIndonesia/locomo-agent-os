"""Pydantic payloads for Locomo KeyLocker MCP & REST bridge tools."""

from __future__ import annotations

from typing import Any, Dict, List, Literal, Optional
from pydantic import BaseModel, Field


class KeyLockerListRefsPayload(BaseModel):
    project_code: Optional[str] = None
    keylocker_token: Optional[str] = None
    agent_name: Optional[str] = None


class KeyLockerSSHSessionPayload(BaseModel):
    target_handle: str
    policy_profile: Literal["readonly_diag", "guarded_prod", "free_dev"] = "guarded_prod"
    ttl_minutes: int = Field(default=60, ge=5, le=240)
    reason: str = ""
    project_code: Optional[str] = None
    keylocker_token: Optional[str] = None
    agent_name: Optional[str] = None


class KeyLockerSSHExecPayload(BaseModel):
    session_id: str
    command: str
    timeout_seconds: int = Field(default=30, ge=3, le=180)
    project_code: Optional[str] = None
    keylocker_token: Optional[str] = None
    agent_name: Optional[str] = None


class KeyLockerSSHCertPayload(BaseModel):
    target_handle: str
    principal: str
    ca_name: str = "locomo-vps-ca"
    ttl_seconds: int = Field(default=3600, ge=60, le=14400)
    project_code: Optional[str] = None
    keylocker_token: Optional[str] = None
    agent_name: Optional[str] = None


class KeyLockerDeployPayload(BaseModel):
    artifact_id: str
    target_handle: str
    remote_target_dir: str
    strategy: Literal["remote_ssh_extract", "atomic_ssh", "remote_panel_extract", "stream_direct_ftp"] = "remote_ssh_extract"
    inject_secret_files: List[Dict[str, str]] = Field(default_factory=list)
    post_deploy_commands: List[str] = Field(default_factory=list)
    dry_run: bool = False
    project_code: Optional[str] = None
    keylocker_token: Optional[str] = None
    agent_name: Optional[str] = None


class KeyLockerHttpProxyPayload(BaseModel):
    secret_handle: str
    url: str
    method: Literal["GET", "POST", "PUT", "PATCH", "DELETE"] = "GET"
    secret_field: str = "api_key"
    auth_scheme: Literal["bearer", "header", "basic"] = "bearer"
    auth_header_name: str = "Authorization"
    headers: Dict[str, str] = Field(default_factory=dict)
    json_body: Any = None
    project_code: Optional[str] = None
    keylocker_token: Optional[str] = None
    agent_name: Optional[str] = None


class KeyLockerGitRemotePayload(BaseModel):
    secret_handle: str
    repo_url: str
    action: Literal["ls-remote"] = "ls-remote"
    ref: Optional[str] = None
    project_code: Optional[str] = None
    keylocker_token: Optional[str] = None
    agent_name: Optional[str] = None


class KeyLockerManageLeasePayload(BaseModel):
    action: Literal["create", "revoke"]
    handle: Optional[str] = None
    filename: str = ".env"
    ttl_seconds: int = Field(default=120, ge=10, le=900)
    lease_id: Optional[str] = None
    project_code: Optional[str] = None
    keylocker_token: Optional[str] = None
    agent_name: Optional[str] = None
