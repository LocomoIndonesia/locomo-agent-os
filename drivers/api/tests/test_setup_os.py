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


if __name__ == "__main__":
    unittest.main()
