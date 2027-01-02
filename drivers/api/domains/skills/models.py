"""domains/skills/models.py — Pydantic contracts for WikiSkill CRUD & Proactive Smart Brain."""
from __future__ import annotations

import os
from typing import Any, Dict, List, Literal, Optional
from pydantic import BaseModel, Field

from core.config import settings

SkillType = Literal["script", "api_call", "prompt_template", "composite", "instructional"]
SkillRuntime = Literal["wsl", "docker", "windows", "python", "sql", "any"]


class IngestPayload(BaseModel):
    library_path: Optional[str] = Field(
        default_factory=lambda: os.path.join(settings.LOCOMO_HOME, "skills", "library"),
        description="Path ke direktori library skills",
    )
    force_reindex: bool = Field(default=False, description="Paksa re-embed seluruh skill")
    prune_missing: bool = Field(default=False, description="Hapus skill di DB yang sudah tidak ada di library_path")


class SkillCreatePayload(BaseModel):
    slug: str = Field(..., min_length=2, max_length=100, pattern=r"^[a-z0-9][a-z0-9._-]{1,99}$")
    title: str = Field(..., min_length=2, max_length=200)
    description: str = Field(default="", max_length=1000)
    category: str = Field(default="general", max_length=50)
    skill_type: SkillType = "instructional"
    runtime: SkillRuntime = "any"
    tags: List[str] = Field(default_factory=list)
    content: str = Field(..., min_length=1)
    input_schema: Dict[str, Any] = Field(default_factory=dict)
    output_schema: Dict[str, Any] = Field(default_factory=dict)
    code: Optional[str] = None
    test_cases: List[Dict[str, Any]] = Field(default_factory=list)
    is_global: Optional[bool] = None
    project_code: Optional[str] = Field(default=None, max_length=50)
    sync_to_library: bool = False
    agent_name: Optional[str] = None


class SkillUpdatePayload(BaseModel):
    title: Optional[str] = Field(default=None, min_length=2, max_length=200)
    description: Optional[str] = Field(default=None, max_length=1000)
    category: Optional[str] = Field(default=None, max_length=50)
    skill_type: Optional[SkillType] = None
    runtime: Optional[SkillRuntime] = None
    tags: Optional[List[str]] = None
    content: Optional[str] = Field(default=None, min_length=1)
    input_schema: Optional[Dict[str, Any]] = None
    output_schema: Optional[Dict[str, Any]] = None
    code: Optional[str] = None
    test_cases: Optional[List[Dict[str, Any]]] = None
    is_global: Optional[bool] = None
    is_active: Optional[bool] = None
    project_code: Optional[str] = Field(default=None, max_length=50)
    sync_to_library: bool = False
    agent_name: Optional[str] = None


class SkillRatePayload(BaseModel):
    success: bool
    duration_ms: Optional[int] = 0
    executed_by: Optional[str] = "unknown"
    project_code: Optional[str] = None
    output_summary: Optional[str] = None
    error_message: Optional[str] = None
    agent_name: Optional[str] = None


class ProactiveRecommendPayload(BaseModel):
    project_code: str = Field(..., min_length=1, max_length=50)
    intent: str = Field(..., min_length=1, max_length=1000)
    top_skills: int = Field(default=3, ge=1, le=10)
    threshold: float = Field(default=0.38, ge=0.0, le=1.0)
    include_ontology: bool = True
    include_excerpt: bool = True
    tech_stack: Optional[Dict[str, Any]] = None
    active_agent: Optional[str] = None
    agent_name: Optional[str] = None


class SkillExecutePayload(BaseModel):
    project_code: str = Field(..., min_length=1, max_length=50)
    input_params: Dict[str, Any] = Field(default_factory=dict)
    model: Optional[str] = None
    provider: Optional[str] = None
    temperature: float = Field(default=0.3, ge=0.0, le=2.0)
    max_tokens: int = Field(default=1200, ge=64, le=8192)
    agent_name: Optional[str] = None
