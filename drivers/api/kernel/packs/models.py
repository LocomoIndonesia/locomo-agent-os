"""kernel/packs/models.py — Declarative WorkflowPack & VerifierGatePack schemas."""
from __future__ import annotations

from typing import List, Literal, Optional

from pydantic import BaseModel, Field

from kernel.ontology.models import PackMetadata


class WorkflowState(BaseModel):
    name: str = Field(..., min_length=1)
    allowed_roles: List[str] = Field(default_factory=list)
    requires_lock: bool = False
    required_gates: List[str] = Field(default_factory=list)
    terminal: bool = False


class WorkflowTransition(BaseModel):
    from_state: str = Field(..., alias="from", min_length=1)
    to_state: str = Field(..., alias="to", min_length=1)
    requires_permit: bool = False
    requires_evidence: List[str] = Field(default_factory=list)
    requires_all_gates_pass: bool = False
    on_gate_failure: bool = False
    max_retries: Optional[int] = None

    model_config = {"populate_by_name": True}


class WorkflowPack(BaseModel):
    apiVersion: Literal["locomo.workflow/v1"] = "locomo.workflow/v1"
    kind: Literal["WorkflowPack"] = "WorkflowPack"
    metadata: PackMetadata
    states: List[WorkflowState] = Field(default_factory=list)
    transitions: List[WorkflowTransition] = Field(default_factory=list)


class VerifierGate(BaseModel):
    id: str = Field(..., min_length=1)
    type: Literal["command", "envelope_check", "static_rule"]
    run: Optional[str] = None
    expect_exit_code: int = 0
    timeout_seconds: int = 120
    assert_expr: Optional[str] = Field(default=None, alias="assert")
    target_glob: Optional[str] = None
    forbid_pattern: Optional[str] = None
    message: str = ""
    blocking: bool = True

    model_config = {"populate_by_name": True}


class VerifierGatePack(BaseModel):
    apiVersion: Literal["locomo.verifier/v1"] = "locomo.verifier/v1"
    kind: Literal["VerifierGatePack"] = "VerifierGatePack"
    metadata: PackMetadata
    gates: List[VerifierGate] = Field(default_factory=list)
