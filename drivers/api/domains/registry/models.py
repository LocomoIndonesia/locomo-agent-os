from __future__ import annotations

from typing import Any, Literal, Optional
from pydantic import BaseModel, Field

ServiceKind = Literal["mcp_server", "http_api", "app_ui", "plugin_pack"]
ServiceOrigin = Literal["first_party", "cloud_catalog", "local_custom"]
AuthMode = Literal["none", "bearer_env_ref", "header_env_ref", "file_0600_ref", "oauth2_pkce"]
ExposeMode = Literal["eager", "on_demand", "disabled"]
ServiceStatus = Literal["PENDING_APPROVAL", "ACTIVE", "DEGRADED", "QUARANTINED", "DISABLED"]


class ServiceRegisterPayload(BaseModel):
    service_id: str = Field(..., min_length=3, max_length=150, pattern=r"^[a-z0-9][a-z0-9._/\-]{2,149}$")
    slug: str = Field(..., min_length=2, max_length=64, pattern=r"^[a-z][a-z0-9_]{1,63}$")
    display_name: str = Field(..., min_length=2, max_length=150)
    service_kind: ServiceKind = "mcp_server"
    origin: ServiceOrigin = "local_custom"
    trust_tier: int = Field(default=0, ge=0, le=3)
    version: str = Field(default="0.0.0", max_length=40)
    transport_protocol: str = Field(default="mcp_streamable_http", max_length=40)
    base_url: str = Field(..., min_length=8, max_length=500)
    mcp_endpoint: Optional[str] = Field(default="/mcp", max_length=200)
    manifest_endpoint: Optional[str] = Field(default="/mcp/manifest", max_length=200)
    health_endpoint: Optional[str] = Field(default="/health", max_length=200)
    timeout_ms: int = Field(default=30000, ge=1000, le=180000)
    auth_mode: AuthMode = "none"
    auth_header: Optional[str] = Field(default="Authorization", max_length=64)
    auth_prefix: Optional[str] = Field(default="Bearer ", max_length=32)
    auth_ref: Optional[str] = Field(default=None, max_length=200)
    namespace_prefix: Optional[str] = Field(default=None, max_length=64, pattern=r"^[a-z][a-z0-9_]{1,63}$")
    deduplicate_prefix: bool = True
    expose_mode: ExposeMode = "on_demand"
    security_policy: dict[str, Any] = Field(default_factory=dict)


class ServiceUpdatePayload(BaseModel):
    display_name: Optional[str] = Field(default=None, max_length=150)
    base_url: Optional[str] = Field(default=None, max_length=500)
    timeout_ms: Optional[int] = Field(default=None, ge=1000, le=180000)
    auth_mode: Optional[AuthMode] = None
    auth_header: Optional[str] = Field(default=None, max_length=64)
    auth_prefix: Optional[str] = Field(default=None, max_length=32)
    auth_ref: Optional[str] = Field(default=None, max_length=200)
    expose_mode: Optional[ExposeMode] = None
    status: Optional[ServiceStatus] = None
    security_policy: Optional[dict[str, Any]] = None


class ServiceApprovePayload(BaseModel):
    approve_pending_schema: bool = True
    activate: bool = True
    expose_mode: Optional[ExposeMode] = None


class BindingUpsertPayload(BaseModel):
    project_code: str = Field(..., min_length=1, max_length=64)
    allowed_tools: list[str] = Field(default_factory=lambda: ["*"])
    denied_tools: list[str] = Field(default_factory=list)
    rate_limit_per_min: int = Field(default=60, ge=1, le=6000)
    is_enabled: bool = True


class ToolDiscoverPayload(BaseModel):
    query: str = Field(..., min_length=1, max_length=300)
    project_code: Optional[str] = Field(default=None, max_length=64)
    service_slug: Optional[str] = Field(default=None, max_length=64)
    top_k: int = Field(default=5, ge=1, le=20)
    agent_name: Optional[str] = None


class ToolInvokePayload(BaseModel):
    qualified_tool: str = Field(..., min_length=3, max_length=200)
    arguments: dict[str, Any] = Field(default_factory=dict)
    project_code: Optional[str] = Field(default=None, max_length=64)
    agent_name: Optional[str] = None
