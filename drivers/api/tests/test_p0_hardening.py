"""Unit tests for Wave P0 Hardening fixes (watchdog, file_locks, skills fail-closed, DLP, complete_task)."""
import inspect
import os
import sys
import unittest
from unittest.mock import MagicMock, patch

API_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if API_DIR not in sys.path:
    sys.path.insert(0, API_DIR)

from core.dlp import DLP_REDACTED, scrub_dlp_text, scrub_mcp_args_for_log  # noqa: E402
from domains.agents.file_locks import acquire_locks  # noqa: E402
from domains.skills import service as skills_service  # noqa: E402


class TestP0Hardening(unittest.TestCase):
    def test_dlp_scrubs_aws_slack_jwt_and_env_passwords(self):
        sample = (
            "AWS=AKIAIOSFODNN7EXAMPLE "
            "SLACK=xoxb-1234567890-abcdef12345 "
            "JWT=eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxMjM0NTY3ODkwIn0.dozjgNryP4J3jVmNHl0w5N_XgL0n3I9PlFUP0THsR8U "
            "POSTGRES_PASSWORD=supersecretvalue"
        )
        scrubbed = scrub_dlp_text(sample)
        self.assertNotIn("AKIAIOSFODNN7EXAMPLE", scrubbed)
        self.assertNotIn("xoxb-1234567890", scrubbed)
        self.assertNotIn("dozjgNryP4J3jVmNHl0w5N", scrubbed)
        self.assertNotIn("supersecretvalue", scrubbed)
        self.assertIn(f"POSTGRES_PASSWORD={DLP_REDACTED}", scrubbed)

    def test_skills_ingest_fails_closed_without_database_url(self):
        with patch.dict(os.environ, {"DATABASE_URL": ""}, clear=False):
            with patch.object(skills_service.settings, "DB_URL", ""):
                with self.assertRaises(RuntimeError):
                    skills_service.ingest_skills_from_library("/nonexistent")

    def test_file_locks_scopes_by_project_code(self):
        conn = MagicMock()
        cur = MagicMock()
        conn.cursor.return_value = cur
        cur.fetchall.return_value = []

        acquire_locks(conn, ["src/main.py"], "agent-a", "proj-alpha", ttl_seconds=60)
        queries = "\n".join(str(call.args[0]) for call in cur.execute.call_args_list)
        self.assertIn("WHERE project_code = %s", queries)
        self.assertIn("ON CONFLICT (project_code, file_path)", queries)

    def test_watchdog_handler_passes_request_to_append_helpers(self):
        import main as gw_main

        with patch.object(gw_main, "append_error") as mock_err, patch.object(gw_main, "append_changelog") as mock_log:
            gw_main._handle_stale_task({
                "project_code": "demo-proj",
                "task_id": "t-1",
                "label": "Test task",
                "new_status": "BLOCKED",
                "retry_count": 3,
                "fallback_chain": [],
            })
            self.assertEqual(mock_err.call_count, 1)
            self.assertIn("request", mock_err.call_args.kwargs)
            self.assertEqual(mock_err.call_args.kwargs["request"].headers["x-agent-name"], "task-watchdog")

            gw_main._handle_stale_task({
                "project_code": "demo-proj",
                "task_id": "t-2",
                "label": "Test stale",
                "new_status": "STALE",
                "retry_count": 1,
                "fallback_chain": ["opencode"],
            })
            self.assertEqual(mock_log.call_count, 1)
            self.assertIn("request", mock_log.call_args.kwargs)

    def test_check_agent_health_rejects_shell_injection(self):
        import asyncio
        from domains.agents import service as agents_service

        conn = MagicMock()
        cur = MagicMock()
        conn.cursor.return_value = cur
        cur.fetchone.return_value = ("bad-agent", "Bad Agent", "cli", "echo ok; whoami", "none", "", "wsl")
        res = asyncio.run(agents_service.check_agent_health(conn, "bad-agent", "/tmp"))
        self.assertEqual(res["health_status"], "unhealthy")
        self.assertIn("disallowed shell metacharacters", res["message"])


if __name__ == "__main__":
    unittest.main()
