"""Unit and integration-style simulation tests for scripts/setup_os.py."""
import json
from pathlib import Path
import sys
import tempfile
import unittest

REPO_ROOT = Path(__file__).resolve().parents[3]
SCRIPTS_DIR = REPO_ROOT / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import setup_os  # noqa: E402


class SetupOSTestCase(unittest.TestCase):
    def test_new_install_is_clean_of_legacy_cortex(self):
        with tempfile.TemporaryDirectory() as tmp:
            target_home = Path(tmp) / ".locomo.agent"
            det = setup_os.detect_install_mode(target_home, check_docker=False)
            self.assertEqual(det["mode"], "NEW_INSTALL")

            setup_os.sync_source_files(REPO_ROOT, target_home, "NEW_INSTALL", dry_run=False)
            env_map = setup_os.prepare_env_file(target_home, "NEW_INSTALL", dry_run=False, check_docker=False)
            setup_os.write_version_marker(REPO_ROOT, target_home, "NEW_INSTALL")

            self.assertTrue((target_home / "drivers" / ".env").exists())
            self.assertNotEqual(env_map["POSTGRES_PASSWORD"], "CHANGE_ME_STRONG_PASSWORD")
            self.assertNotEqual(env_map["POSTGRES_PASSWORD"], "locomo_pass")
            self.assertGreaterEqual(len(env_map["POSTGRES_PASSWORD"]), 32)
            self.assertEqual(env_map["EMBEDDING_MODEL"], "qwen3-embedding:0.6b")
            self.assertEqual(env_map["EMBEDDING_DIM"], "1024")

            # Must have zero user project cortex folders on fresh install
            self.assertEqual(setup_os.discover_project_cortex_files(target_home), [])

            # Starter docs must be clean of legacy internal project names
            proj_ctx = json.loads((target_home / "docs" / "project-context.json").read_text(encoding="utf-8"))
            self.assertEqual(proj_ctx["known_projects"], [])
            raw_docs = (target_home / "docs" / "domain-knowledge.json").read_text(encoding="utf-8")
            for legacy_term in ("Mandeh", "HakCampus", "Tapak Pandeka", "locomo-factory"):
                self.assertNotIn(legacy_term, raw_docs)

            marker = json.loads((target_home / ".os_version").read_text(encoding="utf-8"))
            self.assertEqual(marker["os_version"], setup_os.OS_VERSION)
            self.assertEqual(marker["last_mode"], "NEW_INSTALL")

    def test_update_preserves_secrets_prunes_stale_api_and_upserts_cortex(self):
        with tempfile.TemporaryDirectory() as tmp:
            target_home = Path(tmp) / ".locomo.agent"
            (target_home / "drivers" / "api").mkdir(parents=True)
            (target_home / "secrets").mkdir(parents=True)
            (target_home / "docs" / "my-client-app").mkdir(parents=True)
            (target_home / "cortex").mkdir(parents=True)

            # Existing v11 state
            (target_home / "drivers" / ".env").write_text(
                "POSTGRES_USER=locomo\nPOSTGRES_PASSWORD=super_secret_existing\n"
                "POSTGRES_DB=locomo_memory\nGEMINI_API_KEY=existing_gemini_val\n",
                encoding="utf-8",
            )
            (target_home / "secrets" / "vault.key").write_text("do-not-touch", encoding="utf-8")
            (target_home / "drivers" / "api" / "obsolete_v11_file.py").write_text("# stale", encoding="utf-8")
            (target_home / "cortex" / "cortex-core.json").write_text('{"version": "11.0"}', encoding="utf-8")

            legacy_cortex = {
                "version": "11.0",
                "current_phase": "ACT",
                "active_tasks": [{"id": "t-1", "title": "Preserve me", "status": "IN_PROGRESS"}],
            }
            cortex_file = target_home / "docs" / "my-client-app" / "cortex.json"
            cortex_file.write_text(json.dumps(legacy_cortex), encoding="utf-8")

            det = setup_os.detect_install_mode(target_home, check_docker=False)
            self.assertEqual(det["mode"], "UPDATE")
            self.assertEqual(det["previous_version"], "11.0")

            # Guard: --mode new without --force must fail
            with self.assertRaises(RuntimeError):
                setup_os.detect_install_mode(target_home, requested_mode="new", force=False, check_docker=False)

            sync_res = setup_os.sync_source_files(REPO_ROOT, target_home, "UPDATE", dry_run=False)
            env_map = setup_os.prepare_env_file(target_home, "UPDATE", dry_run=False, check_docker=False)
            cortex_res = setup_os.upsert_cortex_states(target_home, dry_run=False, sync_db=False)

            # Backup created
            self.assertIsNotNone(sync_res["backup_dir"])
            self.assertTrue(Path(sync_res["backup_dir"]).exists())

            # Secrets and existing password preserved
            self.assertEqual((target_home / "secrets" / "vault.key").read_text(encoding="utf-8"), "do-not-touch")
            self.assertEqual(env_map["POSTGRES_PASSWORD"], "super_secret_existing")
            self.assertEqual(env_map["GEMINI_API_KEY"], "existing_gemini_val")

            # Stale API code pruned
            self.assertFalse((target_home / "drivers" / "api" / "obsolete_v11_file.py").exists())

            # User cortex upgraded non-destructively
            self.assertEqual(cortex_res["discovered"], 1)
            self.assertEqual(cortex_res["normalized_files"], 1)
            upgraded = json.loads(cortex_file.read_text(encoding="utf-8"))
            self.assertEqual(upgraded["version"], setup_os.OS_VERSION)
            self.assertEqual(upgraded["current_phase"], "ACT")
            self.assertEqual(upgraded["active_tasks"][0]["title"], "Preserve me")

    def test_multi_host_topology_wsl2_ssot_rule(self):
        # Dual host from WSL2 -> WSL2 is SSoT, sync Windows mirror
        topo_wsl = setup_os.resolve_host_topology({
            "current_os": "wsl",
            "has_windows": True,
            "has_wsl2": True,
            "windows_mirror_home": "/mnt/c/Users/alice/.locomo.agent",
        })
        self.assertEqual(topo_wsl["topology"], "dual_wsl2_ssot_win_mirror")
        self.assertEqual(topo_wsl["ssot_host"], "wsl2")
        self.assertEqual(topo_wsl["role_here"], "ssot")
        self.assertTrue(topo_wsl["sync_windows_mirror"])

        # Dual host from Windows -> Windows is mirror bridge only
        topo_win = setup_os.resolve_host_topology({
            "current_os": "windows",
            "has_windows": True,
            "has_wsl2": True,
            "windows_mirror_home": "C:\\Users\\alice\\.locomo.agent",
        })
        self.assertEqual(topo_win["topology"], "dual_wsl2_ssot_win_mirror")
        self.assertEqual(topo_win["ssot_host"], "wsl2")
        self.assertEqual(topo_win["role_here"], "mirror_bridge")
        self.assertFalse(topo_win["sync_windows_mirror"])

        # Linux-only -> standalone SSoT
        topo_linux = setup_os.resolve_host_topology({
            "current_os": "linux",
            "has_windows": False,
            "has_wsl2": False,
            "windows_mirror_home": None,
        })
        self.assertEqual(topo_linux["topology"], "standalone_linux")
        self.assertEqual(topo_linux["ssot_host"], "linux")
        self.assertEqual(topo_linux["role_here"], "ssot")
        self.assertFalse(topo_linux["sync_windows_mirror"])

    def test_sync_windows_mirror_bridge_preserves_and_flags_split_brain(self):
        with tempfile.TemporaryDirectory() as tmp:
            wsl_home = Path(tmp) / "wsl_home" / ".locomo.agent"
            win_home = Path(tmp) / "mnt" / "c" / "Users" / "alice" / ".locomo.agent"
            (win_home / "docs" / "legacy-proj").mkdir(parents=True)
            (win_home / "docs" / "legacy-proj" / "cortex.json").write_text('{"version": "12.0"}', encoding="utf-8")

            res = setup_os.sync_windows_mirror_bridge(
                REPO_ROOT, wsl_home, win_home, wsl_distro="Ubuntu", dry_run=False
            )
            self.assertEqual(res["split_brain_docs_detected"], ["legacy-proj"])
            # Split-brain user data MUST NOT be deleted automatically
            self.assertTrue((win_home / "docs" / "legacy-proj" / "cortex.json").exists())
            # Bridge files must be synced
            for fname in ("locomo.py", "locomo.cmd", "locomo.ps1"):
                self.assertTrue((win_home / "cli" / fname).exists())
            bridge = json.loads((win_home / "mirror-bridge.json").read_text(encoding="utf-8"))
            self.assertEqual(bridge["os_version"], setup_os.OS_VERSION)
            self.assertEqual(bridge["ssot_host"], "wsl2")
            self.assertEqual(bridge["wsl_distro"], "Ubuntu")

    def test_mcp_snippet_and_idempotent_universal_bootstrap(self):
        cli_dir = REPO_ROOT / "cli"
        if str(cli_dir) not in sys.path:
            sys.path.insert(0, str(cli_dir))
        import locomo as locomo_cli  # noqa: E402

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            snippet_path = setup_os.write_mcp_client_snippet(root, dry_run=False)
            snippet = json.loads(snippet_path.read_text(encoding="utf-8"))
            self.assertEqual(snippet["mcpServers"]["locomo"]["url"], "http://127.0.0.1:8000/mcp")

            # Existing custom rule must be preserved across repeated bootstrap injections
            claude_md = root / "CLAUDE.md"
            claude_md.write_text("# My Custom Team Rule\nAlways run pytest.\n", encoding="utf-8")
            block = locomo_cli.generate_agents_md_content("demo-app", "Demo App", "/home/u/demo", r"\\wsl.localhost\Ubuntu\home\u\demo")
            written_1 = locomo_cli.inject_agent_bootstrap_files(str(root), block)
            written_2 = locomo_cli.inject_agent_bootstrap_files(str(root), block)
            self.assertEqual(written_1, ["AGENTS.md", "CLAUDE.md", "GEMINI.md", ".cursorrules"])
            self.assertEqual(written_2, ["AGENTS.md", "CLAUDE.md", "GEMINI.md", ".cursorrules"])
            content = claude_md.read_text(encoding="utf-8")
            self.assertIn("# My Custom Team Rule", content)
            self.assertEqual(content.count(locomo_cli.BOOTSTRAP_START), 1)
            self.assertEqual(content.count(locomo_cli.BOOTSTRAP_END), 1)

    def test_gateway_build_hash_skips_unchanged_rebuild(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            api = root / "drivers" / "api"
            api.mkdir(parents=True)
            (api / "Dockerfile").write_text("FROM python:3.12-slim\n", encoding="utf-8")
            (api / "requirements.txt").write_text("fastapi==0.100.0\n", encoding="utf-8")

            # Missing image -> must build
            needs, h1 = setup_os.should_rebuild_gateway(root, image_exists=False)
            self.assertTrue(needs)

            # Save build hash -> unchanged image must skip rebuild
            (root / "drivers" / ".build_hash").write_text(h1 + "\n", encoding="utf-8")
            needs, h2 = setup_os.should_rebuild_gateway(root, image_exists=True)
            self.assertFalse(needs)
            self.assertEqual(h1, h2)

            # force_build overrides cache
            needs, _ = setup_os.should_rebuild_gateway(root, image_exists=True, force_build=True)
            self.assertTrue(needs)

            # Changing requirements.txt invalidates cache -> must rebuild
            (api / "requirements.txt").write_text("fastapi==0.101.0\n", encoding="utf-8")
            needs, h3 = setup_os.should_rebuild_gateway(root, image_exists=True)
            self.assertTrue(needs)
            self.assertNotEqual(h1, h3)


if __name__ == "__main__":
    unittest.main()
