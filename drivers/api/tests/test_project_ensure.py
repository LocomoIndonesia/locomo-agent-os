"""Tests for Auto-Load (POST /project/ensure + MCP ensure_project_context) & Versioned Pointer/Bootstrap Auto-Update."""
import importlib.util
import json
import os
import sys
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

API_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if API_DIR not in sys.path:
    sys.path.insert(0, API_DIR)

from domains.cortex import router as cortex_router  # noqa: E402
from domains.cortex.models import ProjectEnsurePayload  # noqa: E402
from domains.mcp.manifest import MCP_MANIFEST  # noqa: E402


class TestProjectEnsureAndVersionSync(unittest.TestCase):
    def test_mcp_manifest_matches_project_ensure_payload(self):
        tools = {t["name"]: t for t in MCP_MANIFEST["tools"]}
        self.assertIn("ensure_project_context", tools)
        schema = tools["ensure_project_context"]["inputSchema"]
        mcp_req = set(schema.get("required", []))
        model_req = {k for k, f in ProjectEnsurePayload.model_fields.items() if f.is_required()}
        self.assertEqual(mcp_req, model_req)

    def test_ensure_initializes_when_missing(self):
        mock_conn = MagicMock()
        mock_cur = MagicMock()
        mock_conn.__enter__.return_value = mock_conn
        mock_conn.cursor.return_value.__enter__.return_value = mock_cur
        mock_cur.fetchone.return_value = None

        req = SimpleNamespace(headers={"x-agent-name": "antigravity"})
        with (
            patch.object(cortex_router, "db_connection", return_value=mock_conn),
            patch.object(cortex_router, "init_project", return_value={"status": "initialized"}) as mock_init,
            patch.object(cortex_router, "get_cortex_state", return_value={"current_phase": "THINK", "status": "IDLE", "active_tasks": []}),
        ):
            res = cortex_router.ensure_project_context(
                ProjectEnsurePayload(project_code="new-proj-demo", project_name="New Proj"),
                request=req,
            )
            self.assertEqual(res["action"], "INITIALIZED")
            self.assertTrue(res["pointer_needs_update"])
            self.assertEqual(mock_init.call_count, 1)

    def test_ensure_resyncs_and_flags_version_mismatch(self):
        mock_conn = MagicMock()
        mock_cur = MagicMock()
        mock_conn.__enter__.return_value = mock_conn
        mock_conn.cursor.return_value.__enter__.return_value = mock_cur
        hier_row = ("existing-proj", "Existing Project", "standalone", None, "/ws", "/ws", {}, 0)
        mock_cur.fetchone.side_effect = [
            ("existing-proj", "Existing Project"),
            hier_row,
            ("existing-proj", "Existing Project"),
            hier_row,
        ]
        mock_cur.fetchall.return_value = []

        req = SimpleNamespace(headers={"x-agent-name": "antigravity"})
        with (
            patch.object(cortex_router, "db_connection", return_value=mock_conn),
            patch.object(cortex_router, "get_cortex_state", return_value={"current_phase": "SYNC", "status": "IDLE", "active_tasks": []}),
        ):
            res_old = cortex_router.ensure_project_context(
                ProjectEnsurePayload(project_code="existing-proj", client_version="12.0.0"),
                request=req,
            )
            self.assertEqual(res_old["action"], "RESYNCED")
            self.assertTrue(res_old["pointer_needs_update"])
            self.assertEqual(res_old["identity_source"], "os_projects")
            self.assertEqual(res_old["hierarchy"]["project_role"], "standalone")

            res_same = cortex_router.ensure_project_context(
                ProjectEnsurePayload(project_code="existing-proj", client_version=res_old["gateway_version"]),
                request=req,
            )
            self.assertEqual(res_same["action"], "RESYNCED")
            self.assertFalse(res_same["pointer_needs_update"])

    def test_cli_sync_preserves_custom_keys_and_rules_and_noops_when_current(self):
        cli_path = os.path.abspath(os.path.join(API_DIR, "..", "..", "cli", "locomo.py"))
        if not os.path.exists(cli_path):
            self.skipTest("cli/locomo.py not mounted inside container")
        spec = importlib.util.spec_from_file_location("locomo_cli_mod", cli_path)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)

        with tempfile.TemporaryDirectory() as tmp:
            # Seed legacy .locomo with custom context_boundary
            locomo_file = os.path.join(tmp, ".locomo")
            with open(locomo_file, "w", encoding="utf-8") as f:
                json.dump({"project_code": "demo", "context_boundary": {"cross_project_write": False}}, f)

            # Seed AGENTS.md with custom rule outside markers + legacy unversioned marker
            agents_file = os.path.join(tmp, "AGENTS.md")
            with open(agents_file, "w", encoding="utf-8") as f:
                f.write(
                    "# My Custom Header\n\n"
                    "<!-- locomo-agent-os:bootstrap:start -->\nold block\n<!-- locomo-agent-os:bootstrap:end -->\n\n"
                    "# My Custom Footer\n"
                )

            # First sync -> updates both, preserves custom content
            r1 = mod.sync_project_pointer_and_bootstrap(tmp, "demo", "Demo", tmp, tmp, "12.5.0")
            self.assertTrue(r1["pointer_updated"])
            self.assertIn("AGENTS.md", r1["updated_agent_files"])

            data = json.load(open(locomo_file, encoding="utf-8"))
            self.assertEqual(data["os_version"], "12.5.0")
            self.assertEqual(data["bootstrap_version"], "12.5.0")
            self.assertEqual(data["context_boundary"], {"cross_project_write": False})

            updated_md = open(agents_file, encoding="utf-8").read()
            self.assertIn("# My Custom Header", updated_md)
            self.assertIn("# My Custom Footer", updated_md)
            self.assertIn("version=12.5.0", updated_md)
            self.assertNotIn("old block", updated_md)

            # Second sync with same version -> strictly NO-OP
            r2 = mod.sync_project_pointer_and_bootstrap(tmp, "demo", "Demo", tmp, tmp, "12.5.0")
            self.assertFalse(r2["pointer_updated"])
            self.assertEqual(r2["updated_agent_files"], [])


if __name__ == "__main__":
    unittest.main()
