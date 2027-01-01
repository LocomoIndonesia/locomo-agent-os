"""Unit tests for scripts/sync_project_agents.py."""
from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parents[3]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from scripts import sync_project_agents as spa  # noqa: E402


class SyncProjectAgentsTestCase(unittest.TestCase):
    def setUp(self) -> None:
        self._orig_gw = spa.locomo_cli.GATEWAY_URL
        spa.locomo_cli.GATEWAY_URL = "http://127.0.0.1:8000"

    def tearDown(self) -> None:
        spa.locomo_cli.GATEWAY_URL = self._orig_gw

    def test_dry_run_detects_missing_and_apply_is_idempotent(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            proj_dir = Path(tmp) / "demo-proj"
            proj_dir.mkdir()
            # Existing CLAUDE.md with custom rule outside markers and old marker
            claude_md = proj_dir / "CLAUDE.md"
            claude_md.write_text(
                "# Custom Team Rule\nKeep tests green.\n\n"
                "<!-- locomo-agent-os:bootstrap:start version=12.4.0 -->\nold content\n"
                "<!-- locomo-agent-os:bootstrap:end -->\n",
                encoding="utf-8",
            )
            proj = {
                "project_code": "demo-proj",
                "project_name": "Demo Project",
                "wsl_path": str(proj_dir),
                "windows_path": "",
            }
            # 1. Dry-run: must detect drift and not modify disk
            r_dry = spa.sync_single_project(
                proj, gateway_url="http://127.0.0.1:8000", gateway_version="12.5.0", apply=False
            )
            self.assertEqual(r_dry["status"], "DRIFT")
            self.assertFalse((proj_dir / ".locomo").exists())
            self.assertFalse((proj_dir / "AGENTS.md").exists())
            self.assertIn("old content", claude_md.read_text(encoding="utf-8"))

            # 2. Apply: creates .locomo & AGENTS.md, updates CLAUDE.md preserving custom rule
            r_apply = spa.sync_single_project(
                proj, gateway_url="http://127.0.0.1:8000", gateway_version="12.5.0", apply=True
            )
            self.assertEqual(r_apply["status"], "UPDATED")
            self.assertTrue((proj_dir / ".locomo").exists())
            self.assertTrue((proj_dir / "AGENTS.md").exists())
            updated_claude = claude_md.read_text(encoding="utf-8")
            self.assertIn("# Custom Team Rule\nKeep tests green.", updated_claude)
            self.assertNotIn("old content", updated_claude)
            self.assertIn("version=12.5.0", updated_claude)

            # 3. Re-run: idempotent OK
            r_second = spa.sync_single_project(
                proj, gateway_url="http://127.0.0.1:8000", gateway_version="12.5.0", apply=True
            )
            self.assertEqual(r_second["status"], "OK")
            self.assertEqual(r_second["updated"], [])

    def test_preserves_custom_pointer_keys_and_detects_template_hash_drift(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            proj_dir = Path(tmp) / "hash-proj"
            proj_dir.mkdir()
            (proj_dir / ".locomo").write_text(
                json.dumps({
                    "project_code": "hash-proj",
                    "os_version": "12.5.0",
                    "bootstrap_version": "12.5.0",
                    "gateway_url": "http://127.0.0.1:8000",
                    "template_hash": "deadbeef0000",
                    "context_boundary": "isolated",
                }),
                encoding="utf-8",
            )
            (proj_dir / "AGENTS.md").write_text(
                "<!-- locomo-agent-os:bootstrap:start version=12.5.0 -->\n"
                "stale instruction within same version\n"
                "<!-- locomo-agent-os:bootstrap:end -->\n",
                encoding="utf-8",
            )
            proj = {
                "project_code": "hash-proj",
                "project_name": "Hash Project",
                "wsl_path": str(proj_dir),
                "windows_path": "",
            }
            r_dry = spa.sync_single_project(
                proj, gateway_url="http://127.0.0.1:8000", gateway_version="12.5.0", apply=False
            )
            self.assertEqual(r_dry["status"], "DRIFT")
            self.assertTrue(any("template_hash_drift" in x for x in r_dry["pointer"]["reasons"]))
            self.assertTrue(any("template_drift" in x for x in r_dry["agent_files"][0]["reasons"]))

            spa.sync_single_project(
                proj, gateway_url="http://127.0.0.1:8000", gateway_version="12.5.0", apply=True
            )
            ptr = json.loads((proj_dir / ".locomo").read_text(encoding="utf-8"))
            self.assertEqual(ptr["context_boundary"], "isolated")
            self.assertNotEqual(ptr["template_hash"], "deadbeef0000")

    def test_syncs_hierarchy_metadata_and_defaults_context_boundary(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            proj_dir = Path(tmp) / "sub-proj"
            proj_dir.mkdir()
            proj = {
                "project_code": "sub-proj",
                "project_name": "Sub Project",
                "wsl_path": str(proj_dir),
                "windows_path": "",
                "project_role": "subproject",
                "parent_project_code": "locomo-factory",
                "workspace_root": "/home/dev360_03/locomo-factory",
            }
            r_dry = spa.sync_single_project(
                proj, gateway_url="http://127.0.0.1:8000", gateway_version="12.5.0", apply=False
            )
            self.assertEqual(r_dry["status"], "DRIFT")

            r_apply = spa.sync_single_project(
                proj, gateway_url="http://127.0.0.1:8000", gateway_version="12.5.0", apply=True
            )
            self.assertEqual(r_apply["status"], "UPDATED")
            ptr = json.loads((proj_dir / ".locomo").read_text(encoding="utf-8"))
            self.assertEqual(ptr["project_role"], "subproject")
            self.assertEqual(ptr["parent_project_code"], "locomo-factory")
            self.assertEqual(ptr["workspace_root"], "/home/dev360_03/locomo-factory")
            self.assertEqual(
                ptr["context_boundary"],
                {"cross_project_read": False, "cross_project_write": False},
            )

            # Second run strictly idempotent OK
            r_ok = spa.sync_single_project(
                proj, gateway_url="http://127.0.0.1:8000", gateway_version="12.5.0", apply=True
            )
            self.assertEqual(r_ok["status"], "OK")
            self.assertEqual(r_ok["updated"], [])

            # Hierarchy drift detected when parent/role changes in os_projects
            proj_moved = dict(proj, project_role="workspace", parent_project_code=None)
            r_drift = spa.sync_single_project(
                proj_moved, gateway_url="http://127.0.0.1:8000", gateway_version="12.5.0", apply=False
            )
            self.assertEqual(r_drift["status"], "DRIFT")
            self.assertTrue(any("hierarchy_drift(project_role" in x for x in r_drift["pointer"]["reasons"]))

            spa.sync_single_project(
                proj_moved, gateway_url="http://127.0.0.1:8000", gateway_version="12.5.0", apply=True
            )
            ptr2 = json.loads((proj_dir / ".locomo").read_text(encoding="utf-8"))
            self.assertEqual(ptr2["project_role"], "workspace")
            self.assertIsNone(ptr2["parent_project_code"])

    def test_missing_path_is_skipped(self) -> None:
        proj = {
            "project_code": "ghost",
            "project_name": "Ghost",
            "wsl_path": "/nonexistent/path/ghost",
            "windows_path": "",
        }
        r = spa.sync_single_project(
            proj, gateway_url="http://127.0.0.1:8000", gateway_version="12.5.0", apply=True
        )
        self.assertEqual(r["status"], "SKIPPED_MISSING_PATH")


if __name__ == "__main__":
    unittest.main()
