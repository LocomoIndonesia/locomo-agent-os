"""Stage 3 Policy Kernel v1 unit & real-PostgreSQL integration tests."""
import os
import sys
import unittest

from fastapi import HTTPException

API_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if API_DIR not in sys.path:
    sys.path.insert(0, API_DIR)

from core import principals as core_principals  # noqa: E402
from kernel.policy import (  # noqa: E402
    PolicyRequest,
    evaluate_pre_execution,
    finalize_permit,
)


def _scoped_principal(project_code="proj-a", bindings=None, p_code="agent:antigravity"):
    return {
        "principal_id": None,
        "principal_code": p_code,
        "principal_type": "agent",
        "trust_level": 3,
        "auth_method": "principal_token",
        "memberships": {project_code: "worker"},
        "policy_bindings": bindings or [],
    }


class TestStage3PolicyKernelUnit(unittest.TestCase):
    def test_enforce_allows_matching_binding(self):
        p = _scoped_principal("proj-a", [{"project_code": "proj-a", "capability_code": "tasks.claim", "effect": "ALLOW"}])
        d = evaluate_pre_execution(
            PolicyRequest(operation="tasks.claim-next", capability="tasks.claim", project_code="proj-a", principal=p),
            mode="enforce",
            persist_permit=False,
            record_audit=False,
        )
        self.assertEqual(d.decision, "ALLOW")
        self.assertFalse(d.enforced_block)

    def test_enforce_blocks_wrong_project_with_403(self):
        p = _scoped_principal("proj-a", [{"project_code": "proj-a", "capability_code": "tasks.claim", "effect": "ALLOW"}])
        with self.assertRaises(HTTPException) as ctx:
            evaluate_pre_execution(
                PolicyRequest(operation="tasks.claim-next", capability="tasks.claim", project_code="proj-b", principal=p),
                mode="enforce",
                persist_permit=False,
                record_audit=False,
            )
        self.assertEqual(ctx.exception.status_code, 403)
        self.assertIn("lacks membership", ctx.exception.detail["reason"])

    def test_deny_overrides_allow_and_hitl_blocks_in_enforce(self):
        p_deny = _scoped_principal(
            "proj-a",
            [
                {"project_code": "*", "capability_code": "memory.write", "effect": "ALLOW"},
                {"project_code": "proj-a", "capability_code": "memory.write", "effect": "DENY"},
            ],
        )
        with self.assertRaises(HTTPException) as ctx:
            evaluate_pre_execution(
                PolicyRequest(operation="memory.store", capability="memory.write", project_code="proj-a", principal=p_deny),
                mode="enforce",
                persist_permit=False,
                record_audit=False,
            )
        self.assertEqual(ctx.exception.status_code, 403)
        self.assertEqual(ctx.exception.detail["decision"], "DENY")

        p_hitl = _scoped_principal(
            "proj-a",
            [{"project_code": "proj-a", "capability_code": "registry.invoke", "effect": "REQUIRE_HITL"}],
        )
        with self.assertRaises(HTTPException) as ctx_h:
            evaluate_pre_execution(
                PolicyRequest(operation="registry.invoke", capability="registry.invoke", project_code="proj-a", principal=p_hitl),
                mode="enforce",
                persist_permit=False,
                record_audit=False,
            )
        self.assertEqual(ctx_h.exception.status_code, 403)
        self.assertEqual(ctx_h.exception.detail["decision"], "REQUIRE_HITL")

    def test_shadow_and_warn_modes_do_not_block(self):
        for mode in ("shadow", "warn"):
            d = evaluate_pre_execution(
                PolicyRequest(operation="locks.acquire", capability="locks.acquire", project_code="proj-a", principal=None),
                mode=mode,
                persist_permit=False,
                record_audit=False,
            )
            self.assertEqual(d.decision, "DENY")
            self.assertFalse(d.enforced_block)
            self.assertIsNotNone(d.warning)

    def test_heartbeat_resolves_project_code_and_complete_closes_conn_and_rejects_permit(self):
        from types import SimpleNamespace
        from unittest.mock import MagicMock, patch
        from domains.agents import router as agents_router

        # 1. heartbeat looks up task's project_code before policy check
        conn = MagicMock()
        cur = MagicMock()
        conn.cursor.return_value = cur
        cur.fetchone.side_effect = [("proj-alpha",), ("t-1", "now", 2)]
        with (
            patch.object(agents_router, "get_db_connection", return_value=conn),
            patch.object(agents_router, "renew_locks_for_task", return_value=0),
            patch.object(agents_router, "_policy_check") as mock_pol,
        ):
            res = agents_router.api_report_heartbeat(
                agents_router.TaskHeartbeatPayload(task_id="t-1", fencing_token=2)
            )
            self.assertEqual(res["status"], "success")
            self.assertEqual(mock_pol.call_args.args[3], "proj-alpha")

        # 2. complete closes conn/cur when policy check raises 403
        conn2 = MagicMock()
        cur2 = MagicMock()
        conn2.cursor.return_value = cur2
        cur2.fetchone.return_value = ("t-1", "proj-alpha", "lbl", "IN_PROGRESS", 2, None, "pytest", "w1")
        with (
            patch.object(agents_router, "get_db_connection", return_value=conn2),
            patch.object(agents_router, "_policy_check", side_effect=HTTPException(status_code=403, detail="denied")),
        ):
            with self.assertRaises(HTTPException) as ctx:
                agents_router.api_complete_task(
                    agents_router.TaskCompletePayload(task_id="t-1", fencing_token=2)
                )
            self.assertEqual(ctx.exception.status_code, 403)
            self.assertTrue(cur2.close.called)
            self.assertTrue(conn2.close.called)

        # 3. complete rejects permit when verifier gate fails (422)
        conn3 = MagicMock()
        cur3 = MagicMock()
        conn3.cursor.return_value = cur3
        cur3.fetchone.return_value = ("t-1", "proj-alpha", "lbl", "IN_PROGRESS", 2, None, "pytest", "w1")
        with (
            patch.object(agents_router, "get_db_connection", return_value=conn3),
            patch.object(agents_router, "_policy_check", return_value=SimpleNamespace(permit_id="prm-123")),
            patch.object(agents_router, "finalize_permit") as mock_fin,
        ):
            with self.assertRaises(HTTPException) as ctx3:
                agents_router.api_complete_task(
                    agents_router.TaskCompletePayload(task_id="t-1", fencing_token=2, verifier_exit_code=1)
                )
            self.assertEqual(ctx3.exception.status_code, 422)
            mock_fin.assert_called_once()
            self.assertEqual(mock_fin.call_args.args[:2], ("prm-123", "rejected"))


class TestStage3PolicyKernelPostgres(unittest.TestCase):
    def test_permit_issue_and_commit_and_expired_suspended_principal(self):
        db_url = os.getenv("DATABASE_URL", "")
        if not db_url:
            self.skipTest("DATABASE_URL not set; skipping PG integration test.")
        import psycopg2

        p_code = "_test_stage3_agent:policy"
        proj = "_test_stage3_proj"
        conn = psycopg2.connect(db_url)
        try:
            p = core_principals.create_principal(conn, p_code, principal_type="agent", trust_level=3)
            issued = core_principals.issue_credential(conn, p_code, label="s3-test", expires_in_days=1)
            core_principals.grant_project_membership(conn, p_code, proj, role="worker")
            core_principals.bind_policy(conn, p_code, proj, "tasks.complete", effect="ALLOW")

            resolved = core_principals.resolve_principal_by_token(issued["token"], conn=conn)
            self.assertIsNotNone(resolved)

            decision = evaluate_pre_execution(
                PolicyRequest(
                    operation="tasks.complete",
                    capability="tasks.complete",
                    project_code=proj,
                    principal=resolved,
                    actor_attribution="antigravity",
                ),
                mode="enforce",
                persist_permit=True,
                record_audit=False,
                conn=conn,
            )
            conn.commit()
            self.assertEqual(decision.decision, "ALLOW")
            self.assertIsNotNone(decision.permit_id)

            ok = finalize_permit(decision.permit_id, "committed", evidence={"verifier_exit_code": 0}, conn=conn)
            conn.commit()
            self.assertTrue(ok)

            with conn.cursor() as cur:
                cur.execute("SELECT status, evidence FROM execution_permits WHERE permit_id = %s;", (decision.permit_id,))
                st, ev = cur.fetchone()
            self.assertEqual(st, "committed")
            self.assertEqual(ev["verifier_exit_code"], 0)

            # Suspended principal MUST fail resolve_principal_by_token
            with conn.cursor() as cur:
                cur.execute("UPDATE principals SET status = 'suspended' WHERE principal_id = %s;", (p["principal_id"],))
            conn.commit()
            self.assertIsNone(core_principals.resolve_principal_by_token(issued["token"], conn=conn))
        finally:
            with conn.cursor() as cur:
                cur.execute("DELETE FROM execution_permits WHERE project_code = %s;", (proj,))
                cur.execute("DELETE FROM principals WHERE principal_code = %s;", (p_code,))
            conn.commit()
            conn.close()


if __name__ == "__main__":
    unittest.main()
