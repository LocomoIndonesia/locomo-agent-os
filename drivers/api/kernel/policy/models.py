"""kernel/policy/models.py — Typed contracts for Policy Kernel v1."""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from typing import Any, Dict, Literal, Optional

PolicyMode = Literal["shadow", "warn", "enforce"]
DecisionKind = Literal["ALLOW", "DENY", "REQUIRE_HITL"]

POLICY_VERSION = "1.0.0"


def get_policy_mode() -> PolicyMode:
    """Resolve current policy enforcement mode dynamically from env."""
    raw = os.getenv("LOCOMO_POLICY_MODE", "warn").strip().lower()
    if raw in ("shadow", "warn", "enforce"):
        return raw  # type: ignore[return-value]
    return "warn"


@dataclass
class PolicyRequest:
    operation: str
    capability: str
    project_code: Optional[str]
    principal: Optional[Dict[str, Any]] = None
    actor_attribution: str = "unknown-agent"
    trace_id: Optional[str] = None
    metadata: Dict[str, Any] = field(default_factory=dict)


@dataclass
class PolicyDecision:
    decision_id: str
    trace_id: str
    decision: DecisionKind
    reason: str
    mode: PolicyMode
    policy_version: str = POLICY_VERSION
    principal_code: str = "anonymous"
    principal_id: Optional[str] = None
    project_code: Optional[str] = None
    operation: str = ""
    capability: str = ""
    permit_id: Optional[str] = None
    constraints: Dict[str, Any] = field(default_factory=dict)
    enforced_block: bool = False
    warning: Optional[str] = None

    def to_dict(self) -> Dict[str, Any]:
        return {
            "decision_id": self.decision_id,
            "trace_id": self.trace_id,
            "decision": self.decision,
            "reason": self.reason,
            "mode": self.mode,
            "policy_version": self.policy_version,
            "principal_code": self.principal_code,
            "project_code": self.project_code,
            "operation": self.operation,
            "capability": self.capability,
            "permit_id": self.permit_id,
            "constraints": self.constraints,
            "enforced_block": self.enforced_block,
            "warning": self.warning,
        }
