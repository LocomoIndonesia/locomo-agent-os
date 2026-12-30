"""kernel/policy/engine.py — In-process Policy Kernel v1 evaluator.

Evaluates:
  1. Principal identity (server-verified `request.state.principal`, NOT `X-Agent-Name`)
  2. Project membership boundary (`project_memberships`, '*' wildcard for admin/system)
  3. Capability policy bindings (`policy_bindings`: DENY > REQUIRE_HITL > ALLOW)
  4. Rollout mode (`LOCOMO_POLICY_MODE`: shadow | warn | enforce)
  5. Records decision to `os_audit_chain` and issues `execution_permits` when allowed.
"""
from __future__ import annotations

import logging
import uuid
from typing import Any, Dict, Optional, Tuple

from fastapi import HTTPException

from core.audit_chain import record_audit_event
from kernel.policy.models import DecisionKind, PolicyDecision, PolicyMode, PolicyRequest, get_policy_mode
from kernel.policy.permits import issue_permit

logger = logging.getLogger(__name__)


def _evaluate_principal_access(
    principal: Optional[Dict[str, Any]],
    project_code: Optional[str],
    capability: str,
) -> Tuple[DecisionKind, str, Dict[str, Any]]:
    # 1. No authenticated principal (only reachable in non-strict DEV mode)
    if not principal:
        return "DENY", "Unauthenticated caller (no verified principal)", {}

    auth_method = principal.get("auth_method")
    # 2. Legacy shared service key (backward-compatible full scope)
    if auth_method == "shared_api_key":
        return "ALLOW", "Authorized via configured service API key", {}

    # 3. Scoped Stage 3 principal token (`lcm_*`)
    memberships = principal.get("memberships") or {}
    if project_code:
        if project_code not in memberships and "*" not in memberships:
            return "DENY", f"Principal '{principal.get('principal_code')}' lacks membership for project '{project_code}'", {}
    elif "*" not in memberships:
        return "DENY", "project_code is required for scoped principal", {}

    bindings = principal.get("policy_bindings") or []
    matched = [
        b for b in bindings
        if b.get("capability_code") == capability
        and (b.get("project_code") == project_code or b.get("project_code") == "*")
    ]

    if not matched:
        return "DENY", f"Missing policy binding for capability '{capability}' on project '{project_code}'", {}

    # Strict precedence: DENY > REQUIRE_HITL > ALLOW
    for b in matched:
        if b.get("effect") == "DENY":
            return "DENY", f"Explicit DENY policy binding for '{capability}' on '{project_code}'", b.get("constraints") or {}
    for b in matched:
        if b.get("effect") == "REQUIRE_HITL":
            return "REQUIRE_HITL", f"Human approval required (REQUIRE_HITL) for '{capability}' on '{project_code}'", b.get("constraints") or {}
    for b in matched:
        if b.get("effect") == "ALLOW":
            return "ALLOW", f"Authorized by policy binding for '{capability}' on '{project_code}'", b.get("constraints") or {}

    return "DENY", f"No matching ALLOW policy binding for '{capability}'", {}


def evaluate_pre_execution(
    req: PolicyRequest,
    mode: Optional[PolicyMode] = None,
    persist_permit: bool = True,
    record_audit: bool = True,
    raise_on_deny: bool = True,
    conn=None,
) -> PolicyDecision:
    active_mode = mode or get_policy_mode()
    trace_id = req.trace_id or uuid.uuid4().hex
    decision_id = f"pdr_{uuid.uuid4().hex[:16]}"
    principal_code = (req.principal or {}).get("principal_code") or "anonymous"
    principal_id = (req.principal or {}).get("principal_id")

    decision, reason, constraints = _evaluate_principal_access(
        principal=req.principal,
        project_code=req.project_code,
        capability=req.capability,
    )

    enforced_block = active_mode == "enforce" and decision != "ALLOW"
    warning = None
    if decision != "ALLOW" and active_mode in ("shadow", "warn"):
        warning = f"[POLICY:{active_mode.upper()}] {decision} {req.operation}: {reason}"
        if active_mode == "warn":
            logger.warning(warning)

    permit_id = None
    if persist_permit and decision == "ALLOW":
        permit_id = issue_permit(
            trace_id=trace_id,
            operation=req.operation,
            decision=decision,
            reason=reason,
            principal_id=principal_id,
            project_code=req.project_code,
            constraints=constraints,
            conn=conn,
        )

    if record_audit:
        record_audit_event(
            action=f"policy.{req.operation}",
            decision=decision.lower(),
            actor_harness=req.actor_attribution or "unknown-agent",
            project_code=req.project_code,
            target_ref=permit_id or decision_id,
            trace_id=trace_id,
            metadata={
                "principal_code": principal_code,
                "capability": req.capability,
                "mode": active_mode,
                "enforced_block": enforced_block,
                "reason": reason[:200],
            },
        )

    result = PolicyDecision(
        decision_id=decision_id,
        trace_id=trace_id,
        decision=decision,
        reason=reason,
        mode=active_mode,
        principal_code=principal_code,
        principal_id=principal_id,
        project_code=req.project_code,
        operation=req.operation,
        capability=req.capability,
        permit_id=permit_id,
        constraints=constraints,
        enforced_block=enforced_block,
        warning=warning,
    )

    if enforced_block and raise_on_deny:
        raise HTTPException(status_code=403, detail=result.to_dict())

    return result
