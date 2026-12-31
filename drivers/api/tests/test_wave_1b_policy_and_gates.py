"""Unit tests for Wave 1B: Policy Kernel wiring across routers + VerifierGatePack on tasks.complete."""
from __future__ import annotations

import os
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from fastapi import HTTPException

_API_ROOT = Path(__file__).resolve().parents[1]
if str(_API_ROOT) not in sys.path:
    sys.path.insert(0, str(_API_ROOT))


def _make_principal(code: str, capabilities: list[str], projects: list[str] | None = None) -> dict:
    projs = projects or ["*"]
    return {
        "principal_id": "11111111-1111-1111-1111-111111111111",
        "principal_code": code,
        "principal_type": "agent",
        "trust_level": 2,
        "memberships": {p: "member" for p in projs},
        "policy_bindings": [
            {"capability_code": cap, "project_code": projs[0], "effect": "ALLOW", "constraints": {}}
            for cap in capabilities
        ],
        "auth_method": "principal_token",
    }


def _make_req(principal: dict | None, agent: str = "test-agent") -> SimpleNamespace:
    return SimpleNamespace(headers={"X-Agent-Name": agent}, state=SimpleNamespace(principal=principal))


class Wave1BPolicyAndGatesTestCase(unittest.TestCase):
    def setUp(self) -> None:
        self._old_mode = os.environ.get("LOCOMO_POLICY_MODE")
        os.environ["LOCOMO_POLICY_MODE"] = "enforce"

    def tearDown(self) -> None:
        if self._old_mode is None:
            os.environ.pop("LOCOMO_POLICY_MODE", None)
        else:
            os.environ["LOCOMO_POLICY_MODE"] = self._old_mode

    @patch("kernel.policy.engine.record_audit_event")
    @patch("kernel.policy.engine.issue_permit", return_value="perm_test")
    def test_router_policy_checks_block_unauthorized_principals(self, _mock_permit, _mock_audit) -> None:
        from domains.agents import router as agents_router
        from domains.events import router as events_router
        from domains.registry import router as registry_router
        from domains.scheduler import router as scheduler_router

        readonly_p = _make_principal("agent:readonly", ["memory.read"], ["demo"])

        # agents: tasks.create denied
        with self.assertRaises(HTTPException) as ctx:
            agents_router._policy_check(_make_req(readonly_p), "tasks.create", "tasks.create", "demo")
        self.assertEqual(ctx.exception.status_code, 403)

        # scheduler: scheduler.manage denied
        with self.assertRaises(HTTPException) as ctx:
            scheduler_router._policy_check(_make_req(readonly_p), "scheduler.run", "scheduler.manage", "demo")
        self.assertEqual(ctx.exception.status_code, 403)

        # registry: registry.invoke & system.admin denied
        with self.assertRaises(HTTPException) as ctx:
            registry_router._policy_check(_make_req(readonly_p), "registry.invoke", "registry.invoke", "demo")
        self.assertEqual(ctx.exception.status_code, 403)
        with self.assertRaises(HTTPException) as ctx:
            registry_router._policy_check(_make_req(readonly_p), "registry.register", "system.admin", None)
        self.assertEqual(ctx.exception.status_code, 403)

        # events: events.emit denied
        with self.assertRaises(HTTPException) as ctx:
            events_router._policy_check(_make_req(readonly_p), "events.emit", "events.emit", "demo")
        self.assertEqual(ctx.exception.status_code, 403)

        # Authorized principal passes
        admin_p = _make_principal(
            "human:owner",
            ["tasks.create", "scheduler.manage", "registry.invoke", "system.admin", "events.emit"],
            ["*"],
        )
        self.assertEqual(agents_router._policy_check(_make_req(admin_p), "tasks.create", "tasks.create", "demo").decision, "ALLOW")
        self.assertEqual(scheduler_router._policy_check(_make_req(admin_p), "scheduler.run", "scheduler.manage", None).decision, "ALLOW")
        self.assertEqual(registry_router._policy_check(_make_req(admin_p), "registry.invoke", "registry.invoke", "demo").decision, "ALLOW")
        self.assertEqual(registry_router._policy_check(_make_req(admin_p), "registry.register", "system.admin", None).decision, "ALLOW")
        self.assertEqual(events_router._policy_check(_make_req(admin_p), "events.emit", "events.emit", "demo").decision, "ALLOW")

    def test_verifier_gate_pack_diff_scope_and_static_rules(self) -> None:
        from domains.agents.router import _run_verifier_gate_packs

        # 1. Host-only missing path safely skips static rules
        res_skip = _run_verifier_gate_packs("demo", "/nonexistent/host/path", None, None)
        self.assertTrue(res_skip["passed"])
        self.assertEqual(res_skip["static_rules_status"], "skipped_host_only")

        # 2. Diff scope violation blocks completion
        res_bad_scope = _run_verifier_gate_packs(
            "demo",
            "/nonexistent/host/path",
            changed_files=["src/app.py", "secrets/prod.env"],
            writable_paths=["src/*.py"],
        )
        self.assertFalse(res_bad_scope["passed"])
        self.assertEqual(res_bad_scope["blocking_failures"][0]["gate_id"], "diff_scope")
        self.assertIn("secrets/prod.env", res_bad_scope["blocking_failures"][0]["violations"])

        # 3. Valid diff scope passes
        res_ok_scope = _run_verifier_gate_packs(
            "demo",
            "/nonexistent/host/path",
            changed_files=["src/app.py"],
            writable_paths=["src/*.py"],
        )
        self.assertTrue(res_ok_scope["passed"])

        # 4. Blocking static_rule loaded from .agents/locomo/packs catches forbidden pattern
        with tempfile.TemporaryDirectory() as tmp:
            ws = Path(tmp) / "proj"
            (ws / ".agents" / "locomo" / "packs").mkdir(parents=True)
            (ws / ".agents" / "locomo" / "packs" / "strict.yaml").write_text(
                "apiVersion: locomo.verifier/v1\n"
                "kind: VerifierGatePack\n"
                "metadata:\n"
                "  name: strict-demo\n"
                "  version: '1.0.0'\n"
                "  project_code: demo\n"
                "gates:\n"
                "  - id: no_eval_call\n"
                "    type: static_rule\n"
                "    target_glob: '*.py'\n"
                "    forbid_pattern: '\\beval\\('\n"
                "    message: 'Do not use eval()'\n"
                "    blocking: true\n",
                encoding="utf-8",
            )
            (ws / "bad.py").write_text("x = eval('1+1')\n", encoding="utf-8")
            res_static = _run_verifier_gate_packs("demo", str(ws), None, None)
            self.assertFalse(res_static["passed"])
            self.assertEqual(res_static["static_rules_status"], "executed")
            self.assertTrue(any(f["gate_id"] == "no_eval_call" for f in res_static["blocking_failures"]))

    def test_all_mutation_routes_reference_policy_check(self) -> None:
        checks = {
            "domains/agents/router.py": ["tasks.create", "tasks.claim", "tasks.recover", "tasks.complete", "locks.acquire", "locks.release"],
            "domains/scheduler/router.py": ["scheduler.create", "scheduler.run", "scheduler.toggle", "scheduler.delete"],
            "domains/registry/router.py": ["registry.invoke", "registry.register", "registry.update", "registry.delete", "registry.approve", "registry.binding_upsert"],
            "domains/events/router.py": ["events.emit", "events.compact"],
        }
        for rel, ops in checks.items():
            src = (_API_ROOT / rel).read_text(encoding="utf-8")
            for op in ops:
                self.assertIn(f'"{op}"', src, f"Missing policy check for {op} in {rel}")


if __name__ == "__main__":
    unittest.main()
