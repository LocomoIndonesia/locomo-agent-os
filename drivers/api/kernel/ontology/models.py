"""kernel/ontology/models.py — 5 lightweight meta-model primitives (no OWL/RDF bloat)."""
from __future__ import annotations

from typing import List, Literal, Optional

from pydantic import BaseModel, Field


class InvariantRule(BaseModel):
    id: str = Field(..., min_length=1)
    rule: str = Field(..., min_length=1)
    severity: Literal["HARD", "ADVISORY"] = "HARD"


class ActionSpec(BaseModel):
    action: str = Field(..., min_length=1)
    capability: str = Field(..., min_length=1)
    risk: Literal["LOW", "MEDIUM", "HIGH"] = "MEDIUM"
    requires_hitl: bool = False


class EntityType(BaseModel):
    name: str = Field(..., min_length=1)
    description: str = ""
    aliases: List[str] = Field(default_factory=list)
    source_of_truth: str = Field(..., min_length=1)
    key_fields: List[str] = Field(default_factory=list)
    invariants: List[InvariantRule] = Field(default_factory=list)
    allowed_actions: List[ActionSpec] = Field(default_factory=list)


class Relation(BaseModel):
    from_entity: str = Field(..., alias="from", min_length=1)
    type: str = Field(..., min_length=1)
    to_entity: str = Field(..., alias="to", min_length=1)
    meaning: str = ""

    model_config = {"populate_by_name": True}


class PackMetadata(BaseModel):
    name: str = Field(..., min_length=1)
    version: str = "1.0.0"
    project_code: Optional[str] = None
    description: str = ""


class OntologyPack(BaseModel):
    apiVersion: Literal["locomo.ontology/v1"] = "locomo.ontology/v1"
    kind: Literal["OntologyPack"] = "OntologyPack"
    metadata: PackMetadata
    entities: List[EntityType] = Field(default_factory=list)
    relations: List[Relation] = Field(default_factory=list)
