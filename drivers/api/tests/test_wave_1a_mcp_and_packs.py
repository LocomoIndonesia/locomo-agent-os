"""Unit tests for Wave 1A fixes: MCP profile manifest filter, MCP principal ContextVar, and .agents/locomo/packs path."""
from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

_API_ROOT = Path(__file__).resolve().parents[1]
if str(_API_ROOT) not in sys.path:
    sys.path.insert(0, str(_API_ROOT))


class Wave1AMcpAndPacksTestCase(unittest.TestCase):
    def test_pack_loader_uses_agents_locomo_packs_path(self) -> None:
        from kernel.packs.loader import default_pack_dirs, load_all_packs

        with tempfile.TemporaryDirectory() as tmp:
            ws = Path(tmp) / "sample-repo"
            ws.mkdir()
            # Simulate real .locomo pointer FILE (must not collide with packs dir)
            (ws / ".locomo").write_text('{"project_code": "sample-repo"}\n', encoding="utf-8")

            dirs = default_pack_dirs(workspace_path=str(ws))
            self.assertIn(ws / ".agents" / "locomo" / "packs", dirs)
            self.assertNotIn(ws / ".locomo" / "packs", dirs)

            packs_dir = ws / ".agents" / "locomo" / "packs"
            packs_dir.mkdir(parents=True)
            (packs_dir / "demo-verifier.yaml").write_text(
                "apiVersion: locomo.verifier/v1\n"
                "kind: VerifierGatePack\n"
                "metadata:\n"
                "  name: demo-repo-verifier\n"
                "  version: '1.0.0'\n"
                "  project_code: sample-repo\n"
                "gates:\n"
                "  - id: custom_lint\n"
                "    type: static_rule\n"
                "    target_glob: '*.py'\n"
                "    forbid_pattern: 'TODO_BLOCKER'\n"
                "    blocking: true\n",
                encoding="utf-8",
            )
            loaded = load_all_packs(project_code="sample-repo", workspace_path=str(ws))
            names = [v.metadata.name for v in loaded["verifiers"]]
            self.assertIn("demo-repo-verifier", names)

    def test_mcp_manifest_respects_profile_query(self) -> None:
        from domains.mcp.router import get_mcp_manifest

        full = get_mcp_manifest("full")
        core = get_mcp_manifest("core")
        orch = get_mcp_manifest("orchestrator")

        self.assertGreater(len(full["tools"]), len(orch["tools"]))
        self.assertGreater(len(orch["tools"]), len(core["tools"]))
        self.assertEqual(len(core["tools"]), 10)
        self.assertEqual(core.get("profile"), "core")
        self.assertEqual(orch.get("profile"), "orchestrator")
        # Unknown profile safely falls back to full
        fallback = get_mcp_manifest("invalid-profile")
        self.assertEqual(len(fallback["tools"]), len(full["tools"]))

    def test_mcp_service_propagates_principal_namespace_not_none(self) -> None:
        svc_path = _API_ROOT / "domains" / "mcp" / "service.py"
        src = svc_path.read_text(encoding="utf-8")
        self.assertIn("_request_principal", src)
        self.assertIn("state=SimpleNamespace(principal=_request_principal.get())", src)
        self.assertNotIn('kwargs["request"] = None', src)
        self.assertIn('logger.warning("tool_usage_log insert failed', src)

    def test_resolve_request_principal_accepts_lcm_prefixed_configured_api_key(self) -> None:
        import os
        from unittest.mock import patch
        from core.auth import resolve_request_principal

        with patch.dict(os.environ, {"COGNITIVE_API_KEY": "lcm_live_configured_test_key"}, clear=False):
            p = resolve_request_principal("lcm_live_configured_test_key")
            self.assertIsNotNone(p)
            self.assertEqual(p["auth_method"], "shared_api_key")
            self.assertEqual(p["memberships"], {"*": "admin"})


if __name__ == "__main__":
    unittest.main()
