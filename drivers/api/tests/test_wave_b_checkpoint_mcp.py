"""Wave B tests: Q5 External Audit Checkpoint & Q6 MCP ?profile=core + 4 standard Prompts."""
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

API_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if API_DIR not in sys.path:
    sys.path.insert(0, API_DIR)

from core import audit_chain  # noqa: E402
from domains.mcp.manifest import MCP_MANIFEST  # noqa: E402
from domains.mcp.service import filter_tools_for_profile  # noqa: E402


class TestWaveBCheckpointAndMCP(unittest.TestCase):
    def test_audit_checkpoint_standalone_append_only(self):
        fake_verify = {"valid": True, "checked": 42, "head_hash": "a" * 64}
        with tempfile.TemporaryDirectory() as tmp:
            with patch.object(audit_chain, "verify_audit_chain", return_value=fake_verify):
                rec1 = audit_chain.write_audit_checkpoint(checkpoint_dir=tmp)
                rec2 = audit_chain.write_audit_checkpoint(checkpoint_dir=tmp)
            self.assertEqual(rec1["mode"], "standalone")
            self.assertEqual(rec1["head_hash"], "a" * 64)
            lines = Path(rec1["checkpoint_file"]).read_text(encoding="utf-8").strip().splitlines()
            self.assertEqual(len(lines), 2)
            self.assertEqual(json.loads(lines[0])["checked"], 42)
            self.assertEqual(rec1["checkpoint_file"], rec2["checkpoint_file"])

    def test_audit_checkpoint_conditional_keylocker_signer(self):
        fake_verify = {"valid": True, "checked": 10, "head_hash": "b" * 64}
        called = []

        def fake_signer(canonical: str):
            called.append(canonical)
            return {"signature": "sig_demo_123", "signer_ref": "lkl://audit/signer"}

        with tempfile.TemporaryDirectory() as tmp:
            with patch.object(audit_chain, "verify_audit_chain", return_value=fake_verify):
                rec = audit_chain.write_audit_checkpoint(checkpoint_dir=tmp, signer=fake_signer)
            self.assertEqual(len(called), 1)
            self.assertEqual(rec["mode"], "keylocker_signed")
            self.assertEqual(rec["signature"], "sig_demo_123")
            self.assertEqual(rec["signer_ref"], "lkl://audit/signer")

    def test_mcp_prompts_and_profile_filtering(self):
        prompts = [p["name"] for p in MCP_MANIFEST.get("prompts", [])]
        for expected in (
            "locomo_boot_and_sync",
            "locomo_plan_task",
            "locomo_verify_and_complete",
            "locomo_record_decision",
        ):
            self.assertIn(expected, prompts)

        all_tools = MCP_MANIFEST["tools"]
        core_tools = filter_tools_for_profile(all_tools, "core")
        orch_tools = filter_tools_for_profile(all_tools, "orchestrator")
        full_tools = filter_tools_for_profile(all_tools, "full")

        self.assertEqual(len(core_tools), 10)
        self.assertTrue(len(core_tools) < len(orch_tools) < len(full_tools))
        self.assertEqual(len(full_tools), len(all_tools))


if __name__ == "__main__":
    unittest.main()
