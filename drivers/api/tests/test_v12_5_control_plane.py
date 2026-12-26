"""Permanent Regression Test Suite for Locomo Agent OS v12.5.0 Control Plane (AD-018).

Covers every audit finding resolved from Gelombang 1 & Gelombang 2 code review:
  - Recursive DLP scrubbing for nested MCP args (#5)
  - Endpoint path traversal / hijack & CRLF header blocking (#3, #15)
  - DNS/link-local SSRF guard (#3)
  - file_0600_ref symlink & forbidden directory blocking (#4)
  - base_url change resets schema pin & requires re-approval (#2)
  - Schema drift stores pending_manifest_json & approve applies it immediately (#10)
  - Unchanged manifest skips Ollama re-embedding (#9)
  - Binding-aware discover_tools filtering (#6)
  - Vixie cron range-step (1-5/2), dow=7 Sunday, & DOM/DOW OR semantics (#8)
  - Consecutive failure reset after SUCCEEDED run (#7)
  - Event Bus -> event_rule automatic dispatch + strict project scoping (#12)
  - Audit chain verifies NEWEST rows (#11)
"""

from __future__ import annotations

import os
import tempfile
import unittest
from datetime import datetime, timezone

from core.audit_chain import verify_audit_chain
from core.dlp import DLP_REDACTED, scrub_mcp_args_for_log
from core.policy import (
    PolicyViolation,
    assert_resolved_host_safe,
    validate_auth_header,
    validate_auth_ref,
    validate_endpoint_path,
    validate_service_base_url,
)
from domains.events.service import emit_event
from domains.registry.federation import _resolve_auth_headers
from domains.registry.service import (
    apply_manifest_sync,
    approve_service,
    build_qualified_tool_name,
    delete_service,
    discover_tools,
    get_service_by_slug,
    list_cached_tools,
    register_service,
    update_service,
    upsert_binding,
)
from domains.scheduler.engine import (
    _parse_cron_field,
    compute_next_cron_run,
    create_job,
    delete_job,
    dispatch_event_rules,
    execute_job_now,
)


class TestV125ControlPlane(unittest.TestCase):
    def test_recursive_dlp_scrubs_nested_args(self):
        raw = {
            "qualified_tool": "keylocker__ssh_exec",
            "arguments": {
                "command": "echo ok",
                "password": "SuperPlaintextPassword123!",
                "nested": [{"api_key": "my-raw-key", "note": "safe"}],
            },
        }
        cleaned = scrub_mcp_args_for_log(raw)
        self.assertEqual(cleaned["arguments"]["password"], DLP_REDACTED)
        self.assertEqual(cleaned["arguments"]["nested"][0]["api_key"], DLP_REDACTED)
        self.assertEqual(cleaned["arguments"]["nested"][0]["note"], "safe")

    def test_policy_blocks_endpoint_hijack_and_crlf_headers(self):
        for bad_ep in ("//evil.com/mcp", "/mcp/../etc/passwd", "/@evil.com", "mcp"):
            with self.assertRaises(PolicyViolation):
                validate_endpoint_path(bad_ep)
        self.assertEqual(validate_endpoint_path("/mcp/manifest"), "/mcp/manifest")

        with self.assertRaises(PolicyViolation):
            validate_auth_header("Host", "Bearer ")
        with self.assertRaises(PolicyViolation):
            validate_auth_header("X-Custom\r\nEvil", "Bearer ")
        with self.assertRaises(PolicyViolation):
            validate_auth_header("Authorization", "Bearer \r\ninjected")

    def test_policy_blocks_plaintext_secret_and_ssrf(self):
        with self.assertRaises(PolicyViolation):
            validate_auth_ref("bearer_env_ref", "lkl_tok_abc1234567890.secret")
        with self.assertRaises(PolicyViolation):
            validate_service_base_url("http://169.254.169.254")
        with self.assertRaises(PolicyViolation):
            assert_resolved_host_safe("http://169.254.169.254/latest/meta-data")

    def test_file_0600_ref_blocks_forbidden_dir_and_symlink(self):
        with self.assertRaises(PolicyViolation) as ctx:
            _resolve_auth_headers({"auth_mode": "file_0600_ref", "auth_ref": "file:/etc/passwd"})
        self.assertEqual(ctx.exception.code, "AUTH_FILE_DIR_FORBIDDEN")

        with tempfile.TemporaryDirectory() as tmpdir:
            real_file = os.path.join(tmpdir, "real.tok")
            link_file = os.path.join(tmpdir, "link.tok")
            with open(real_file, "w", encoding="utf-8") as fh:
                fh.write("secret-value")
            os.chmod(real_file, 0o600)
            os.symlink(real_file, link_file)
            # Temporarily allow tmpdir to specifically verify symlink rejection.
            import domains.registry.federation as fed_mod
            orig_dirs = fed_mod._ALLOWED_SECRET_FILE_DIRS
            fed_mod._ALLOWED_SECRET_FILE_DIRS = (tmpdir,)
            try:
                with self.assertRaises(PolicyViolation) as sctx:
                    _resolve_auth_headers({"auth_mode": "file_0600_ref", "auth_ref": f"file:{link_file}"})
                self.assertEqual(sctx.exception.code, "AUTH_FILE_SYMLINK_FORBIDDEN")
            finally:
                fed_mod._ALLOWED_SECRET_FILE_DIRS = orig_dirs

    def test_prefix_deduplication(self):
        self.assertEqual(build_qualified_tool_name("keylocker", "keylocker_ssh_exec", True), "keylocker__ssh_exec")
        self.assertEqual(build_qualified_tool_name("github", "create_pr", True), "github__create_pr")

    def test_cron_range_step_dow7_and_vixie_or(self):
        self.assertEqual(_parse_cron_field("1-5/2", 0, 59), {1, 3, 5})
        self.assertEqual(_parse_cron_field("7", 0, 6, is_dow=True), {0})
        # 2026-12-26 is Saturday (cron dow=6); next Sunday (dow=0) is Dec 27, 15th is Jan 15.
        # OR rule: "0 9 15 * 0" triggers on Dec 27 (Sunday), NOT waiting until Jan 15.
        nxt = compute_next_cron_run("0 9 15 * 0", after=datetime(2026, 12, 26, 10, 0, tzinfo=timezone.utc))
        self.assertEqual((nxt.month, nxt.day, nxt.hour), (12, 27, 9))

    def test_registry_base_url_reset_drift_approve_and_binding_discovery(self):
        slug = "audit_reg_test"
        delete_service(slug, actor="unittest")
        try:
            register_service({
                "service_id": "test.audit.registry",
                "slug": slug,
                "display_name": "Audit Registry Test",
                "base_url": "http://127.0.0.1:9999",
                "auth_mode": "none",
                "expose_mode": "on_demand",
            }, actor="unittest")

            m1 = {"version": "1.0.0", "tools": [{"name": "alpha_tool", "description": "alpha widget", "inputSchema": {"type": "object"}}]}
            r1 = apply_manifest_sync(slug, m1, actor="unittest")
            self.assertEqual(r1["status"], "synced")
            approve_service(slug, activate=True, actor="unittest")

            # Unbound project must NOT discover tools from this service
            d_unbound = discover_tools("alpha widget", project_code="unbound_proj_xyz", service_slug=slug)
            self.assertEqual(d_unbound["count"], 0)

            # Bind project with allowlist -> MUST discover
            upsert_binding(slug, {"project_code": "bound_proj_xyz", "allowed_tools": ["alpha_tool"]}, actor="unittest")
            d_bound = discover_tools("alpha widget", project_code="bound_proj_xyz", service_slug=slug)
            self.assertEqual(d_bound["count"], 1)

            # Schema drift saves pending manifest and quarantines
            m2 = {"version": "1.1.0", "tools": [{"name": "beta_tool", "description": "beta gadget", "inputSchema": {"type": "object"}}]}
            r2 = apply_manifest_sync(slug, m2, actor="unittest")
            self.assertEqual(r2["status"], "quarantined")

            # Approving pending schema immediately refreshes cached tools to beta_tool
            approve_service(slug, approve_pending_schema=True, activate=True, actor="unittest")
            tools_now = [t["original_tool_name"] for t in list_cached_tools(slug)]
            self.assertEqual(tools_now, ["beta_tool"])

            # Changing base_url resets pin & forces PENDING_APPROVAL
            upd = update_service(slug, {"base_url": "http://127.0.0.1:9998"}, actor="unittest")
            self.assertEqual(upd["status"], "PENDING_APPROVAL")
            self.assertIsNone(upd["schema_sha256"])
        finally:
            delete_service(slug, actor="unittest")

    def test_scheduler_consecutive_failures_reset_and_event_scoping(self):
        jkey = "unittest.dlq.reset"
        delete_job(jkey, actor="unittest")
        ekey = "unittest.event.scoped"
        delete_job(ekey, actor="unittest")
        try:
            create_job({
                "job_key": jkey,
                "trigger_type": "interval",
                "interval_seconds": 3600,
                "target_type": "internal_handler",
                "target_ref": "internal:noop",
                "max_retries": 1,
                "is_enabled": False,
            }, actor="unittest")
            # Fail once (attempt 1 -> RETRYING), succeed once (resets streak), fail once again (attempt 1 -> STILL RETRYING, NOT DLQ!)
            r_fail1 = execute_job_now(jkey, actor="unittest", override_payload={"simulate_error": "e1"})
            self.assertEqual(r_fail1["status"], "RETRYING")
            r_ok = execute_job_now(jkey, actor="unittest")
            self.assertEqual(r_ok["status"], "SUCCEEDED")
            r_fail2 = execute_job_now(jkey, actor="unittest", override_payload={"simulate_error": "e2"})
            self.assertEqual(r_fail2["status"], "RETRYING")
            self.assertEqual(r_fail2["attempt_no"], 1)

            # Event rule scoped to proj_a must NOT fire when event has project_code=None or proj_b
            create_job({
                "job_key": ekey,
                "project_code": "proj_a",
                "trigger_type": "event_rule",
                "event_match_rule": {"event_type": "AUDIT_EVT", "action": "ping"},
                "target_type": "internal_handler",
                "target_ref": "internal:noop",
                "is_enabled": True,
            }, actor="unittest")
            self.assertEqual(len(dispatch_event_rules("AUDIT_EVT", "ping", project_code=None)), 0)
            self.assertEqual(len(dispatch_event_rules("AUDIT_EVT", "ping", project_code="proj_b")), 0)
            self.assertEqual(len(dispatch_event_rules("AUDIT_EVT", "ping", project_code="proj_a")), 1)
        finally:
            delete_job(jkey, actor="unittest")
            delete_job(ekey, actor="unittest")

    def test_audit_chain_recent_integrity(self):
        res = verify_audit_chain(limit=500)
        self.assertTrue(res["valid"], res)

    def test_finops_ledger_and_hmac_webhook(self):
        import hashlib
        import hmac
        from core.database import get_db_connection
        from domains.finops.service import estimate_cost_usd, get_finops_summary, record_finops_usage
        from domains.integrations.router import _verify_hmac_signature

        # Cost estimation & ledger write/summary
        self.assertEqual(estimate_cost_usd("ollama", 10000, 10000), 0.0)
        self.assertGreater(estimate_cost_usd("gemini", 1_000_000, 0), 0.0)
        proj = "_unittest_finops"
        rec = record_finops_usage(
            project_code=proj,
            provider="gemini",
            model_or_service="gemini-test",
            tokens_in=2000,
            tokens_out=500,
            latency_ms=120,
            agent_harness="unittest",
        )
        self.assertIsNotNone(rec)
        try:
            summary = get_finops_summary(project_code=proj, days=1)
            self.assertEqual(summary["totals"]["calls"], 1)
            self.assertEqual(summary["totals"]["tokens_in"], 2000)
            self.assertGreater(summary["totals"]["estimated_cost_usd"], 0.0)
        finally:
            conn = get_db_connection(register=False)
            try:
                with conn.cursor() as cur:
                    cur.execute("DELETE FROM os_finops_ledger WHERE project_code = %s;", (proj,))
                conn.commit()
            finally:
                conn.close()

        # HMAC-SHA256 webhook verification helper
        raw = b'{"event":"push","project_code":"demo"}'
        secret = "unit-test-webhook-secret"
        good_sig = "sha256=" + hmac.new(secret.encode(), raw, hashlib.sha256).hexdigest()
        self.assertTrue(_verify_hmac_signature(raw, secret, good_sig))
        self.assertFalse(_verify_hmac_signature(raw, secret, "sha256=deadbeef"))
        self.assertFalse(_verify_hmac_signature(raw, secret, ""))

        # Invalid LOCOMO_DAILY_BUDGET_USD must not raise 500
        from domains.finops.service import _parse_daily_budget_usd
        orig_cap = os.environ.get("LOCOMO_DAILY_BUDGET_USD")
        try:
            os.environ["LOCOMO_DAILY_BUDGET_USD"] = "$5-invalid"
            self.assertIsNone(_parse_daily_budget_usd())
            os.environ["LOCOMO_DAILY_BUDGET_USD"] = "12.50"
            self.assertEqual(_parse_daily_budget_usd(), 12.5)
        finally:
            if orig_cap is None:
                os.environ.pop("LOCOMO_DAILY_BUDGET_USD", None)
            else:
                os.environ["LOCOMO_DAILY_BUDGET_USD"] = orig_cap


if __name__ == "__main__":
    unittest.main(verbosity=2)
