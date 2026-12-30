"""Priority 2 cleanup & hardening tests: core/secrets.py, core/http_client.py, models_engine, scheduler."""
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

API_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if API_DIR not in sys.path:
    sys.path.insert(0, API_DIR)

from core.http_client import create_safe_httpx_client, validate_and_resolve_url  # noqa: E402
from core.secrets import resolve_secret_ref  # noqa: E402
from domains.models_engine import service as models_service  # noqa: E402
from domains.scheduler import engine as scheduler_engine  # noqa: E402


class TestPriority2CleanupAndHardening(unittest.TestCase):
    def test_secrets_env_and_file_0600_and_blocks_insecure_or_lkl(self):
        with patch.dict(os.environ, {"LOCOMO_TEST_SECRET": "ok_val"}, clear=False):
            self.assertEqual(resolve_secret_ref("env:LOCOMO_TEST_SECRET"), "ok_val")

        with self.assertRaises(PermissionError):
            resolve_secret_ref("lkl://vps/prod/ssh")

        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "secret.txt"
            p.write_text("s3cr3t\n", encoding="utf-8")
            os.chmod(p, 0o600)
            self.assertEqual(resolve_secret_ref(f"file_0600:{p}"), "s3cr3t")

            os.chmod(p, 0o644)
            with self.assertRaises(PermissionError):
                resolve_secret_ref(f"file_0600:{p}")

            link = Path(tmp) / "link.txt"
            link.symlink_to(p)
            with self.assertRaises(PermissionError):
                resolve_secret_ref(f"file_0600:{link}")

    def test_models_engine_reads_env_only_no_legacy_keyfile(self):
        self.assertFalse(hasattr(models_service, "parse_key_file"))
        self.assertFalse(hasattr(models_service, "resolve_fast_voice_model"))
        with patch.dict(os.environ, {"GEMINI_API_KEY": "env_gem_key", "OPENROUTER_API_KEY": ""}, clear=False):
            keys = models_service.get_api_keys()
            self.assertEqual(keys["gemini_api_key"], "env_gem_key")
            self.assertEqual(keys["openrouter_api_key"], "")

    def test_http_client_blocks_metadata_and_loopback_by_default(self):
        with self.assertRaises(PermissionError):
            validate_and_resolve_url("http://169.254.169.254/latest/meta-data/", allow_private=True)
        with self.assertRaises(PermissionError):
            validate_and_resolve_url("http://127.0.0.1:8000/health", allow_private=False)
        self.assertEqual(validate_and_resolve_url("http://127.0.0.1:8000/health", allow_private=True), "127.0.0.1")
        with self.assertRaises(ValueError):
            validate_and_resolve_url("file:///etc/passwd")
        client = create_safe_httpx_client()
        try:
            self.assertFalse(client.follow_redirects)
        finally:
            client.close()

    def test_scheduler_agent_task_rejects_missing_project_code(self):
        with self.assertRaises(ValueError):
            scheduler_engine._execute_target(
                {"job_key": "test.no_proj", "target_type": "agent_task", "target_ref": "task", "payload_json": {}, "project_code": None}
            )


if __name__ == "__main__":
    unittest.main()
