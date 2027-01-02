"""tests/test_pack_registry_and_age_calls.py — Tests for dynamic pack discovery & AGE CALLS/USES_ASSET."""
from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

API_DIR = Path(__file__).resolve().parents[1]
REPO_DIR = API_DIR.parents[1] if len(API_DIR.parents) >= 2 else API_DIR
if str(API_DIR) not in sys.path:
    sys.path.insert(0, str(API_DIR))
CLI_DIR = REPO_DIR / "cli"
if CLI_DIR.is_dir() and str(CLI_DIR) not in sys.path:
    sys.path.insert(0, str(CLI_DIR))

try:
    from domains.graph import service as graph_service
except ImportError:
    graph_service = None  # type: ignore[assignment]


@unittest.skipUnless(CLI_DIR.is_dir(), "cli/ directory not mounted inside container")
class TestDynamicPackRegistry(unittest.TestCase):
    def _write_pack(self, root: Path, folder: str, manifest: dict, module_code: str = "") -> Path:
        pdir = root / folder
        pdir.mkdir(parents=True, exist_ok=True)
        (pdir / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
        if module_code:
            src_dir = pdir / "src"
            src_dir.mkdir(exist_ok=True)
            (src_dir / f"{folder.replace('-', '_')}.py").write_text(module_code, encoding="utf-8")
        return pdir

    def test_discovers_arbitrary_pack_by_capability_and_priority(self) -> None:
        import pack_registry

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self._write_pack(
                root,
                "alpha-parser",
                {
                    "manifest_version": "1.0",
                    "pack_id": "alpha-parser",
                    "pack_version": "1.0.0",
                    "layer": "L4",
                    "enabled": True,
                    "priority": 10,
                    "capabilities": ["graph.ast_parse"],
                    "entrypoint": "alpha_parser:scan",
                    "healthcheck": "alpha_parser:ok",
                },
                "def ok(_d): return {'ok': True}\ndef scan(**kw): return {'repo_map': 'alpha', 'symbols': {}}\n",
            )
            self._write_pack(
                root,
                "beta-custom",
                {
                    "manifest_version": "1.0",
                    "pack_id": "beta-custom",
                    "pack_version": "2.0.0",
                    "layer": "L4",
                    "enabled": True,
                    "priority": 50,
                    "capabilities": ["graph.ast_parse", "ui.present"],
                    "entrypoint": "beta_custom:scan",
                    "healthcheck": "beta_custom:ok",
                    "supported_extensions": [".ts"],
                },
                "def ok(_d): return {'ok': True}\ndef scan(**kw): return {'repo_map': 'beta', 'symbols': {}}\n",
            )
            self._write_pack(
                root,
                "gamma-disabled",
                {
                    "manifest_version": "1.0",
                    "pack_id": "gamma-disabled",
                    "pack_version": "1.0.0",
                    "layer": "L4",
                    "enabled": False,
                    "priority": 999,
                    "capabilities": ["graph.ast_parse"],
                    "entrypoint": "gamma:scan",
                },
            )
            resolved_ts = pack_registry.resolve_capability("graph.ast_parse", ext=".ts", packs_dir=root)
            self.assertIsNotNone(resolved_ts)
            assert resolved_ts is not None
            self.assertEqual(resolved_ts.pack_id, "beta-custom")

            resolved_py = pack_registry.resolve_capability("graph.ast_parse", ext=".py", packs_dir=root)
            self.assertIsNotNone(resolved_py)
            assert resolved_py is not None
            self.assertEqual(resolved_py.pack_id, "alpha-parser")

            resolved_ui = pack_registry.resolve_capability("ui.present", packs_dir=root)
            self.assertIsNotNone(resolved_ui)
            assert resolved_ui is not None
            self.assertEqual(resolved_ui.pack_id, "beta-custom")

    def test_verify_pack_lockfile_rejects_bad_sha_and_traversal(self) -> None:
        import pack_registry

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            pdir = self._write_pack(
                root,
                "bad-lock-pack",
                {
                    "manifest_version": "1.0",
                    "pack_id": "bad-lock-pack",
                    "pack_version": "1.0.0",
                    "layer": "L4",
                    "capabilities": ["db.inspect"],
                    "entrypoint": "x:y",
                    "lockfile": "../escape.json",
                },
            )
            packs = pack_registry.discover_packs(packs_dir=root)
            self.assertEqual(len(packs), 1)
            res = pack_registry.verify_pack_lockfile(packs[0])
            self.assertFalse(res["ok"])
            self.assertIn("Unsafe lockfile path", res["error"])

            # Valid manifest lockfile with invalid sha256
            pdir2 = self._write_pack(
                root,
                "bad-sha-pack",
                {
                    "manifest_version": "1.0",
                    "pack_id": "bad-sha-pack",
                    "pack_version": "1.0.0",
                    "layer": "L4",
                    "capabilities": ["db.inspect"],
                    "entrypoint": "x:y",
                    "lockfile": "wheels.lock.json",
                },
            )
            plat = pack_registry._detect_platform_tag()
            (pdir2 / "wheels.lock.json").write_text(
                json.dumps({
                    "pack_id": "bad-sha-pack",
                    "platforms": {plat: {"pkg": {"sha256": "not-hex"}}},
                }),
                encoding="utf-8",
            )
            bad_pack = [p for p in pack_registry.discover_packs(packs_dir=root) if p.pack_id == "bad-sha-pack"][0]
            res2 = pack_registry.verify_pack_lockfile(bad_pack)
            self.assertFalse(res2["ok"])
            self.assertIn("Invalid SHA-256 format", res2["error"])


@unittest.skipUnless(graph_service is not None, "fastapi/domain deps only installed in container")
class TestAgeCallsAndAssetsProjection(unittest.TestCase):
    def test_sync_emits_calls_and_uses_asset_cypher(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            proj_dir = Path(tmp) / "docs" / "demo"
            proj_dir.mkdir(parents=True)
            (proj_dir / "symbols.json").write_text(
                json.dumps({
                    "symbols": [
                        {"name": "handle_login", "kind": "function", "file": "app.py", "line": 1},
                        {"name": "verify_token", "kind": "function", "file": "auth.py", "line": 5},
                    ],
                    "edges": [
                        {
                            "type": "CALLS",
                            "source_file": "app.py",
                            "source_symbol": "handle_login",
                            "target_symbol": "verify_token",
                            "line": 2,
                        },
                        {
                            "type": "CALLS",
                            "source_file": "app.py",
                            "source_symbol": "handle_login",
                            "target_symbol": "verify_token",
                            "line": 3,
                        },
                        {
                            "type": "USES_ASSET",
                            "source_file": "index.html",
                            "target_module": "/assets/app.js",
                            "asset_kind": "script",
                            "line": 4,
                        },
                    ],
                }),
                encoding="utf-8",
            )
            captured: list[tuple[str, dict]] = []

            def fake_cypher(_conn, query, params, columns=()):
                captured.append((query, params))
                return []

            mock_conn = MagicMock()
            with patch.object(graph_service, "is_age_available", return_value=True), \
                 patch.object(graph_service, "age_session"), \
                 patch.object(graph_service, "execute_cypher", side_effect=fake_cypher), \
                 patch.object(graph_service, "resolve_project_workspace_context", return_value={
                     "exists": True,
                     "project_code": "demo",
                     "workspace_code": "ws",
                     "project_role": "standalone",
                     "parent_project_code": None,
                 }):
                graph_service.sync_project_full_to_age(
                    conn=mock_conn,
                    project_code="demo",
                    locomo_home=tmp,
                    include_hierarchy=False,
                    include_ontology=False,
                    include_memories=False,
                    force=True,
                )

            calls_q = [(q, p) for q, p in captured if "MERGE (src)-[r:CALLS]->(dst)" in q]
            assets_q = [(q, p) for q, p in captured if "MERGE (src)-[r:USES_ASSET]->(dst)" in q]
            self.assertEqual(len(calls_q), 1)
            self.assertEqual(len(calls_q[0][1]["batch"]), 1)  # deduplicated
            self.assertEqual(len(assets_q), 1)
            self.assertEqual(assets_q[0][1]["batch"][0]["asset"], "/assets/app.js")

    def test_get_symbol_impact_fallback_includes_callers_and_callees(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            proj_dir = Path(tmp) / "docs" / "demo"
            proj_dir.mkdir(parents=True)
            (proj_dir / "symbols.json").write_text(
                json.dumps({
                    "symbols": [
                        {"name": "AuthService.verify", "kind": "method", "file": "auth.py", "line": 10},
                    ],
                    "edges": [
                        {
                            "type": "CALLS",
                            "source_file": "app.py",
                            "source_symbol": "login_handler",
                            "target_symbol": "verify",
                            "line": 20,
                        },
                        {
                            "type": "CALLS",
                            "source_file": "auth.py",
                            "source_symbol": "AuthService.verify",
                            "target_symbol": "decode_jwt",
                            "line": 12,
                        },
                    ],
                }),
                encoding="utf-8",
            )
            res = graph_service.get_symbol_impact(
                conn=None,
                project_code="demo",
                locomo_home=tmp,
                symbol_name="AuthService.verify",
            )
            self.assertEqual(res["engine"], "symbols_json_fallback")
            self.assertEqual(res["matches"][0]["callers"], ["login_handler"])
            self.assertEqual(res["matches"][0]["callees"], ["decode_jwt"])


if __name__ == "__main__":
    unittest.main()
