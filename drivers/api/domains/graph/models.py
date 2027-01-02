"""domains/graph/models.py — Pydantic contracts for Apache AGE Graph DB & Hybrid GraphRAG."""
from __future__ import annotations

from typing import Any, Dict, Literal, Optional
from pydantic import BaseModel, Field


class GraphSyncPayload(BaseModel):
    include_hierarchy: bool = True
    include_ontology: bool = True
    include_memories: bool = True
    force: bool = False
    agent_name: Optional[str] = None


class GraphIngestSymbolsPayload(BaseModel):
    repo_map: str = Field(default="")
    symbols: Dict[str, Any] = Field(default_factory=dict)
    doc_sections: list[Dict[str, Any]] = Field(default_factory=list)
    meta: Dict[str, Any] = Field(default_factory=dict)
    force: bool = False
    agent_name: Optional[str] = None


class GraphQueryPayload(BaseModel):
    query: str = Field(..., min_length=1, max_length=500)
    top_k: int = Field(default=5, ge=1, le=20)
    max_hops: int = Field(default=2, ge=1, le=3)
    scope: Literal["project", "workspace"] = "project"
    include_memories: bool = True
    agent_name: Optional[str] = None
