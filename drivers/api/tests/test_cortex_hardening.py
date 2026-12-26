"""Enterprise hardening tests for Cortex, DB pool, Error lifecycle & MCP tools."""
from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import tempfile
import unittest

from fastapi import HTTPException

from core.database import db_connection, get_db_connection, init_db_pool
from domains.cortex.models import (
    CortexTaskResolvePayload,
    CortexTransition,
    ErrorResolvePayload,
    LogPayload,
)
from domains.cortex.router import (
    append_error,
    get_error_traces,
    resolve_cortex_task,
    resolve_error_traces,
    update_cortex_state,
)
from domains.cortex.service import (
    list_backups,
    read_cortex,
    resolve_project_docs_dir,
    update_cortex_atomic,
    validate_project_code,
    write_cortex_atomic,
)
from domains.mcp.manifest import MCP_MANIFEST
from domains.mcp.registry import build_mcp_api_registry


class TestCortexHardening(unittest.TestCase):
    def test_project_code_blocks_path_traversal(self):
        bad_codes = [
            "",
            "../etc",
            "..\\windows",
            "foo/bar",
            "foo\\bar",
            "foo..bar",
            ".hidden",
            "-leading-dash",
            "a" * 101,
            "ok\x00evil",
        ]
        for bad in bad_codes:
            with self.assertRaises(HTTPException) as ctx:
                validate_project_code(bad, allow_global=False)
            self.assertEqual(ctx.exception.status_code, 400, f"Should reject {bad!r}")

        self.assertEqual(validate_project_code("locomo-factory"), "locomo-factory")
        self.assertEqual(validate_project_code("locomo.agent_v12"), "locomo.agent_v12")
        self.assertEqual(validate_project_code("__global__", allow_global=True), "__global__")
        with self.assertRaises(HTTPException):
            validate_project_code("__global__", allow_global=False)

        with tempfile.TemporaryDirectory() as tmp:
            p = resolve_project_docs_dir(tmp, "demo-app")
            self.assertTrue(p.is_relative_to((Path(tmp) / "docs").resolve()))

    def test_concurrent_update_cortex_atomic_zero_lost_updates(self):
        with tempfile.TemporaryDirectory() as tmp:
            write_cortex_atomic(
                tmp,
                "conc-proj",
                {
                    "version": "12.5",
                    "current_phase": "SYNC",
                    "status": "IDLE",
                    "active_tasks": [],
                },
            )

            def worker(idx: int):
                def _mutate(cur):
                    state = dict(cur)
                    tasks = list(state.get("active_tasks") or [])
                    tasks.append({"id": f"t-{idx}", "status": "PENDING"})
                    state["active_tasks"] = tasks
                    return state

                return update_cortex_atomic(tmp, "conc-proj", _mutate)

            with ThreadPoolExecutor(max_workers=8) as ex:
                list(ex.map(worker, range(12)))

            final_state = read_cortex(tmp, "conc-proj")
            ids = {t["id"] for t in final_state["active_tasks"]}
            self.assertEqual(len(ids), 12)
            self.assertEqual(ids, {f"t-{i}" for i in range(12)})

            backups = list_backups(tmp, "conc-proj")
            self.assertEqual(len(backups), 5)
            timestamps = [b["timestamp"] for b in backups]
            self.assertEqual(timestamps, sorted(timestamps, reverse=True))

            # Ensure no leftover .tmp files
            docs_dir = Path(tmp) / "docs" / "conc-proj"
            leftover_tmp = list(docs_dir.glob("*.tmp"))
            self.assertEqual(leftover_tmp, [])

    def test_db_pool_reuse_and_rollback_safety(self):
        init_db_pool()
        seen_raw_ids = set()
        for _ in range(25):
            with db_connection(register=False) as conn:
                seen_raw_ids.add(id(conn._conn))
                cur = conn.cursor()
                try:
                    cur.execute("SELECT 1;")
                    self.assertEqual(cur.fetchone()[0], 1)
                finally:
                    cur.close()
        # Pool should reuse connections instead of creating 25 distinct TCP sockets
        self.assertLessEqual(len(seen_raw_ids), 5)

        # Verify rollback on exception leaves pooled connection healthy
        with self.assertRaises(RuntimeError):
            with db_connection(register=False) as conn:
                cur = conn.cursor()
                cur.execute("SELECT 1;")
                cur.close()
                raise RuntimeError("simulated mid-transaction failure")

        conn = get_db_connection(register=False)
        try:
            cur = conn.cursor()
            cur.execute("SELECT 42;")
            self.assertEqual(cur.fetchone()[0], 42)
            cur.close()
        finally:
            conn.close()

    def test_mcp_manifest_and_registry_expose_cortex_and_error_write_tools(self):
        tool_names = {t["name"] for t in MCP_MANIFEST["tools"]}
        for expected in ("transition_cortex", "resolve_cortex_task", "resolve_error_trace"):
            self.assertIn(expected, tool_names)

        reg = build_mcp_api_registry()
        for key in (
            "update_cortex_state",
            "resolve_cortex_task",
            "resolve_error_traces",
            "CortexTransition",
            "CortexTaskResolvePayload",
            "ErrorResolvePayload",
        ):
            self.assertIn(key, reg)

    def test_e2e_cortex_db_sync_task_resolve_and_error_resolve(self):
        project_code = "audit-e2e-temp"
        with db_connection(register=False) as conn:
            cur = conn.cursor()
            cur.execute(
                """
                INSERT INTO os_projects (project_code, project_name)
                VALUES (%s, 'Audit E2E Temp')
                ON CONFLICT (project_code) DO NOTHING;
                """,
                (project_code,),
            )
            conn.commit()
            cur.close()

        try:
            # 1. Transition cortex -> syncs disk + PostgreSQL cortex_state
            res = update_cortex_state(
                CortexTransition(
                    project_code=project_code,
                    phase="ACT",
                    status="RUNNING",
                    active_tasks=[
                        {"id": "task-a", "title": "First", "status": "PENDING"},
                        {"id": "task-b", "title": "Second", "status": "PENDING"},
                    ],
                    agent_name="audit-test",
                ),
                request=None,
            )
            self.assertEqual(res["status"], "success")
            self.assertEqual(len(res["cortex"]["active_tasks"]), 2)

            with db_connection(register=False) as conn:
                cur = conn.cursor()
                cur.execute(
                    "SELECT current_phase, jsonb_array_length(active_tasks) FROM cortex_state WHERE project_code = %s;",
                    (project_code,),
                )
                row = cur.fetchone()
                cur.close()
            self.assertEqual(row, ("ACT", 2))

            # 2. Resolve task-a (remove) -> disk + DB both drop to 1
            res2 = resolve_cortex_task(
                CortexTaskResolvePayload(
                    project_code=project_code,
                    task_id="task-a",
                    action="remove",
                    agent_name="audit-test",
                ),
                request=None,
            )
            self.assertEqual(res2["matched"], 1)
            self.assertEqual(len(res2["cortex"]["active_tasks"]), 1)
            self.assertEqual(res2["cortex"]["active_tasks"][0]["id"], "task-b")

            # 3. Error lifecycle: append -> OPEN count 1 -> resolve -> OPEN count 0
            append_error(
                LogPayload(
                    project_code=project_code,
                    message="Simulated transient fault",
                    agent_name="audit-test",
                ),
                request=None,
            )
            open_before = get_error_traces(project_code=project_code, status="OPEN")
            self.assertGreaterEqual(open_before["open_count"], 1)

            resolved = resolve_error_traces(
                ErrorResolvePayload(
                    project_code=project_code,
                    resolution_note="Fixed in hardening test",
                    agent_name="audit-test",
                ),
                request=None,
            )
            self.assertGreaterEqual(resolved["resolved_db_count"], 1)

            open_after = get_error_traces(project_code=project_code, status="OPEN")
            self.assertEqual(open_after["open_count"], 0)
            self.assertEqual(open_after["db_count"], 0)
            self.assertTrue(
                any("RESOLVED: Fixed in hardening test" in line for line in open_after["log_tail"])
            )
        finally:
            with db_connection(register=False) as conn:
                cur = conn.cursor()
                cur.execute("DELETE FROM error_traces WHERE project_code = %s;", (project_code,))
                cur.execute("DELETE FROM cortex_state WHERE project_code = %s;", (project_code,))
                cur.execute("DELETE FROM os_projects WHERE project_code = %s;", (project_code,))
                conn.commit()
                cur.close()
            docs_dir = Path(os.getenv("LOCOMO_HOME", "/root/.locomo.agent")) / "docs" / project_code
            if docs_dir.exists():
                import shutil
                shutil.rmtree(docs_dir, ignore_errors=True)


if __name__ == "__main__":
    unittest.main()
