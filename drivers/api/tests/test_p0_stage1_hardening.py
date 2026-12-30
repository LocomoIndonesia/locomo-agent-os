"""Comprehensive Stage 1 P0 Hardening tests (Auth fail-closed, WS auth, Task Bus fencing/scope, atomic PG file_locks)."""
import asyncio
import os
import sys
import threading
import unittest
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from fastapi import HTTPException
from pydantic import ValidationError

API_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if API_DIR not in sys.path:
    sys.path.insert(0, API_DIR)

from core import auth as core_auth  # noqa: E402
from domains.agents import router as agents_router  # noqa: E402
from domains.agents.file_locks import acquire_locks, release_locks  # noqa: E402


class TestStage1AuthHardening(unittest.TestCase):
    def test_startup_auth_fails_closed_in_production_without_key(self):
        with patch.dict(os.environ, {"LOCOMO_ENV": "production", "COGNITIVE_API_KEY": ""}, clear=False):
            with self.assertRaises(RuntimeError):
                core_auth.assert_startup_auth_config()

    def test_startup_auth_fails_closed_in_strict_mode_without_key(self):
        with patch.dict(os.environ, {"LOCOMO_ENV": "development", "LOCOMO_AUTH_STRICT": "1", "COGNITIVE_API_KEY": ""}, clear=False):
            with self.assertRaises(RuntimeError):
                core_auth.assert_startup_auth_config()

    def test_startup_auth_passes_with_key_in_production(self):
        with patch.dict(os.environ, {"LOCOMO_ENV": "production", "COGNITIVE_API_KEY": "lcm_test_secret"}, clear=False):
            core_auth.assert_startup_auth_config()

    def test_middleware_rejects_missing_and_invalid_key(self):
        async def ok_next(_req):
            return SimpleNamespace(status_code=200)

        with patch.dict(os.environ, {"LOCOMO_ENV": "production", "COGNITIVE_API_KEY": "lcm_secret_123"}, clear=False):
            req_missing = SimpleNamespace(url=SimpleNamespace(path="/memory/query"), headers={})
            res_missing = asyncio.run(core_auth.optional_api_key_middleware(req_missing, ok_next))
            self.assertEqual(res_missing.status_code, 401)

            req_wrong = SimpleNamespace(url=SimpleNamespace(path="/memory/query"), headers={"x-api-key": "wrong"})
            res_wrong = asyncio.run(core_auth.optional_api_key_middleware(req_wrong, ok_next))
            self.assertEqual(res_wrong.status_code, 401)

            req_bearer = SimpleNamespace(
                url=SimpleNamespace(path="/memory/query"),
                headers={"authorization": "Bearer lcm_secret_123"},
            )
            res_bearer = asyncio.run(core_auth.optional_api_key_middleware(req_bearer, ok_next))
            self.assertEqual(res_bearer.status_code, 200)

            req_public = SimpleNamespace(url=SimpleNamespace(path="/health"), headers={})
            res_public = asyncio.run(core_auth.optional_api_key_middleware(req_public, ok_next))
            self.assertEqual(res_public.status_code, 200)

    def test_websocket_auth_accepts_valid_and_rejects_missing(self):
        with patch.dict(os.environ, {"LOCOMO_ENV": "production", "COGNITIVE_API_KEY": "lcm_ws_key"}, clear=False):
            ws_no_auth = SimpleNamespace(headers={}, query_params={})
            ok, reason = core_auth.verify_websocket_auth(ws_no_auth)
            self.assertFalse(ok)
            self.assertIn("Unauthorized", reason)

            ws_query = SimpleNamespace(headers={}, query_params={"token": "lcm_ws_key"})
            ok_q, _ = core_auth.verify_websocket_auth(ws_query)
            self.assertTrue(ok_q)

            ws_header = SimpleNamespace(headers={"X-API-Key": "lcm_ws_key"}, query_params={})
            ok_h, _ = core_auth.verify_websocket_auth(ws_header)
            self.assertTrue(ok_h)


class TestStage1TaskBusAndLockGuards(unittest.TestCase):
    def test_claim_next_requires_project_code(self):
        with self.assertRaises(ValidationError):
            agents_router.TaskClaimNextPayload(worker_id="worker-1")
        with self.assertRaises(ValidationError):
            agents_router.TaskClaimNextPayload(worker_id="worker-1", project_code="")

    def test_heartbeat_and_complete_require_fencing_token(self):
        with self.assertRaises(ValidationError):
            agents_router.TaskHeartbeatPayload(task_id="task-1")
        with self.assertRaises(ValidationError):
            agents_router.TaskHeartbeatPayload(task_id="task-1", fencing_token=0)
        with self.assertRaises(ValidationError):
            agents_router.TaskCompletePayload(task_id="task-1")
        with self.assertRaises(ValidationError):
            agents_router.TaskCompletePayload(task_id="task-1", fencing_token=0)

    def test_lock_release_requires_project_code(self):
        with self.assertRaises(ValidationError):
            agents_router.LockReleasePayload(agent_id="agent-1")
        with self.assertRaises(ValidationError):
            agents_router.LockReleasePayload(agent_id="agent-1", project_code="")

    def test_complete_rejects_non_in_progress_and_stale_token_and_worker_mismatch(self):
        # 1. non-IN_PROGRESS -> 409
        conn = MagicMock()
        cur = MagicMock()
        conn.cursor.return_value = cur
        cur.fetchone.return_value = ("t-1", "proj-a", "lbl", "PENDING", 2, None, None, "worker-a")
        with patch.object(agents_router, "get_db_connection", return_value=conn):
            with self.assertRaises(HTTPException) as ctx:
                agents_router.api_complete_task(
                    agents_router.TaskCompletePayload(task_id="t-1", fencing_token=2)
                )
            self.assertEqual(ctx.exception.status_code, 409)

        # 2. stale fencing_token -> 409
        cur.fetchone.return_value = ("t-1", "proj-a", "lbl", "IN_PROGRESS", 3, None, None, "worker-a")
        with patch.object(agents_router, "get_db_connection", return_value=conn):
            with self.assertRaises(HTTPException) as ctx:
                agents_router.api_complete_task(
                    agents_router.TaskCompletePayload(task_id="t-1", fencing_token=2)
                )
            self.assertEqual(ctx.exception.status_code, 409)

        # 3. worker mismatch -> 409
        cur.fetchone.return_value = ("t-1", "proj-a", "lbl", "IN_PROGRESS", 3, None, None, "worker-a")
        with patch.object(agents_router, "get_db_connection", return_value=conn):
            with self.assertRaises(HTTPException) as ctx:
                agents_router.api_complete_task(
                    agents_router.TaskCompletePayload(task_id="t-1", fencing_token=3, worker_id="worker-b")
                )
            self.assertEqual(ctx.exception.status_code, 409)

    def test_file_locks_advisory_lock_and_project_scope_in_sql(self):
        conn = MagicMock()
        cur = MagicMock()
        conn.cursor.return_value = cur
        cur.fetchall.return_value = []
        acquire_locks(conn, ["a.py"], "agent-a", "proj-a", ttl_seconds=60)
        sqls = "\n".join(str(c.args[0]) for c in cur.execute.call_args_list)
        self.assertIn("pg_advisory_xact_lock", sqls)
        self.assertIn("ON CONFLICT (project_code, file_path)", sqls)

        cur.reset_mock()
        release_locks(conn, ["a.py"], "agent-a", "proj-a")
        rel_sqls = "\n".join(str(c.args[0]) for c in cur.execute.call_args_list)
        self.assertIn("WHERE project_code = %s AND agent_id = %s", rel_sqls)

    def test_mcp_manifest_matches_required_task_fields(self):
        """Prevent MCP schema drift vs Pydantic payloads (Tahap 1 sync guard)."""
        from domains.mcp.manifest import MCP_MANIFEST

        tools_by_name = {t["name"]: t for t in MCP_MANIFEST["tools"]}
        for tool_name, model_cls in (
            ("report_task_heartbeat", agents_router.TaskHeartbeatPayload),
            ("complete_task", agents_router.TaskCompletePayload),
        ):
            schema = tools_by_name[tool_name]["inputSchema"]
            mcp_required = set(schema.get("required", []))
            model_required = {name for name, field in model_cls.model_fields.items() if field.is_required()}
            self.assertEqual(
                mcp_required,
                model_required,
                f"MCP tool '{tool_name}' required fields {mcp_required} != model required {model_required}",
            )
            self.assertIn("fencing_token", schema["properties"])

    def test_real_pg_file_locks_concurrency_and_isolation(self):
        """Real PostgreSQL concurrency test against locomo_memory_dev when DATABASE_URL is available."""
        db_url = os.getenv("DATABASE_URL", "")
        if not db_url:
            self.skipTest("DATABASE_URL not set; skipping real PG concurrency test.")
        import psycopg2

        proj_a = "_test_stage1_proj_a"
        proj_b = "_test_stage1_proj_b"
        shared_file = "__stage1_race_test__.py"

        admin = psycopg2.connect(db_url)
        try:
            with admin.cursor() as cur:
                for p in (proj_a, proj_b):
                    cur.execute(
                        "INSERT INTO os_projects (project_code, project_name) VALUES (%s, %s) ON CONFLICT DO NOTHING;",
                        (p, p),
                    )
            admin.commit()

            barrier = threading.Barrier(4)
            results = []
            lock = threading.Lock()

            def racer(idx: int):
                c = psycopg2.connect(db_url)
                try:
                    barrier.wait()
                    res = acquire_locks(c, [shared_file], f"agent-{idx}", proj_a, ttl_seconds=30)
                    with lock:
                        results.append(res["status"])
                finally:
                    c.close()

            threads = [threading.Thread(target=racer, args=(i,)) for i in range(4)]
            for t in threads:
                t.start()
            for t in threads:
                t.join()

            self.assertEqual(results.count("success"), 1, f"Expected exactly 1 winner, got {results}")
            self.assertEqual(results.count("conflict"), 3, f"Expected 3 conflicts, got {results}")

            # Same relative file locked in proj_b must succeed (composite PK)
            c2 = psycopg2.connect(db_url)
            try:
                res_b = acquire_locks(c2, [shared_file], "agent-b", proj_b, ttl_seconds=30)
                self.assertEqual(res_b["status"], "success")
                # Releasing proj_a must NOT delete proj_b's lock
                release_locks(c2, [shared_file], "agent-b", proj_a)
                with c2.cursor() as cur:
                    cur.execute(
                        "SELECT count(*) FROM file_locks WHERE project_code = %s AND file_path = %s;",
                        (proj_b, shared_file),
                    )
                    self.assertEqual(cur.fetchone()[0], 1)
            finally:
                c2.close()
        finally:
            with admin.cursor() as cur:
                cur.execute("DELETE FROM file_locks WHERE project_code IN (%s, %s);", (proj_a, proj_b))
                cur.execute("DELETE FROM os_projects WHERE project_code IN (%s, %s);", (proj_a, proj_b))
            admin.commit()
            admin.close()


if __name__ == "__main__":
    unittest.main()
