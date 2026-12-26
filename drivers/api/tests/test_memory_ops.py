"""Tahap 1 tests for cognitive_memories ops, soft-delete archive/restore,
single-flight backfill, changelog read, cortex rollback, __global__ events & MCP tools."""
import shutil
import unittest
from pathlib import Path
from unittest.mock import patch
import uuid

from fastapi import HTTPException

from core.config import settings
from core.database import db_connection
from domains.cortex.memory_ops import (
    cancel_backfill,
    get_backfill_status,
    get_changelog_entries,
    get_memory_status,
    list_archived_memories,
    resolve_memories,
    restore_archived_memories,
    rollback_cortex_from_backup,
    start_backfill,
)
from domains.cortex.service import list_backups, read_cortex, write_cortex_atomic
from domains.events.service import get_active_event_window
from domains.mcp.manifest import MCP_MANIFEST
from domains.mcp.registry import build_mcp_api_registry
from domains.scheduler.engine import INTERNAL_HANDLERS, get_job_by_key, seed_default_os_jobs


class TestMemoryOpsTahap1(unittest.TestCase):
    def setUp(self):
        self.project_code = f"memops-{uuid.uuid4().hex[:8]}"
        with db_connection(register=False) as conn:
            cur = conn.cursor()
            cur.execute(
                "INSERT INTO os_projects (project_code, project_name) VALUES (%s, 'MemOps Test') ON CONFLICT DO NOTHING;",
                (self.project_code,),
            )
            conn.commit()
            cur.close()

    def tearDown(self):
        with db_connection(register=False) as conn:
            cur = conn.cursor()
            cur.execute("DELETE FROM cognitive_memories_archive WHERE project_code = %s;", (self.project_code,))
            cur.execute("DELETE FROM cognitive_memories WHERE project_code = %s;", (self.project_code,))
            cur.execute("DELETE FROM changelog WHERE project_code = %s;", (self.project_code,))
            cur.execute("DELETE FROM os_projects WHERE project_code = %s;", (self.project_code,))
            conn.commit()
            cur.close()
        docs_dir = Path(settings.LOCOMO_HOME) / "docs" / self.project_code
        if docs_dir.exists():
            shutil.rmtree(docs_dir, ignore_errors=True)

    def _insert_memory(self, content: str, content_hash: str | None = None, memory_type: str = "note") -> str:
        with db_connection(register=False) as conn:
            cur = conn.cursor()
            cur.execute(
                """
                INSERT INTO cognitive_memories (project_code, memory_type, content, metadata, content_hash)
                VALUES (%s, %s, %s, '{}'::jsonb, %s)
                RETURNING id::text;
                """,
                (self.project_code, memory_type, content, content_hash),
            )
            mid = cur.fetchone()[0]
            conn.commit()
            cur.close()
        return mid

    def test_status_dedup_archive_and_lossless_restore(self):
        id1 = self._insert_memory("duplicate content alpha", content_hash="hash-dup-1")
        id2 = self._insert_memory("duplicate content alpha", content_hash="hash-dup-1")
        id3 = self._insert_memory("duplicate content alpha", content_hash="hash-dup-1")
        id_noise = self._insert_memory("noise entry T-TEST-001", content_hash="hash-noise-1")

        st = get_memory_status(project_code=self.project_code)
        self.assertEqual(st["cognitive_memories"]["total_rows"], 4)
        self.assertEqual(st["cognitive_memories"]["duplicate_groups"], 1)
        self.assertEqual(st["cognitive_memories"]["duplicate_extra_rows"], 2)
        self.assertIn("hnsw_v2_ready", st["hnsw"])

        # Deduplicate keeps 1 and soft-deletes 2 into archive
        dedup = resolve_memories(
            action="deduplicate",
            project_code=self.project_code,
            actor="unittest",
        )
        self.assertEqual(dedup["archived_count"], 2)
        batch_id = dedup["restore_batch_id"]

        st_after_dedup = get_memory_status(project_code=self.project_code)
        self.assertEqual(st_after_dedup["cognitive_memories"]["total_rows"], 2)
        self.assertEqual(st_after_dedup["cognitive_memories"]["archive_rows"], 2)

        # Manual soft-delete archive of noise row
        arc = resolve_memories(
            action="archive",
            project_code=self.project_code,
            ids=[id_noise],
            reason="NOISE",
            note="Test cleanup",
            actor="unittest",
        )
        self.assertEqual(arc["archived_count"], 1)

        listed = list_archived_memories(project_code=self.project_code, batch_id=batch_id)
        self.assertEqual(listed["count"], 2)

        # Restore dedup batch losslessly (skip Ollama reembed for deterministic test)
        restored = restore_archived_memories(batch_id=batch_id, reembed=False, actor="unittest")
        self.assertEqual(restored["restored_count"], 2)

        # Restore noise row by original_id and verify original created_at preserved
        with db_connection(register=False) as conn:
            cur = conn.cursor()
            cur.execute("SELECT original_created_at FROM cognitive_memories_archive WHERE original_id = %s::uuid;", (id_noise,))
            archived_orig_ts = cur.fetchone()[0]
            cur.close()
        self.assertIsNotNone(archived_orig_ts)

        restored_noise = restore_archived_memories(original_ids=[id_noise], reembed=False, actor="unittest")
        self.assertEqual(restored_noise["restored_count"], 1)

        with db_connection(register=False) as conn:
            cur = conn.cursor()
            cur.execute("SELECT created_at FROM cognitive_memories WHERE id = %s::uuid;", (id_noise,))
            restored_ts = cur.fetchone()[0]
            cur.close()
        self.assertEqual(restored_ts, archived_orig_ts)

        # Invalid UUID returns HTTP 422 instead of 500
        with self.assertRaises(HTTPException) as bad_uuid_ctx:
            resolve_memories(action="archive", project_code=self.project_code, ids=["not-a-uuid"], actor="unittest")
        self.assertEqual(bad_uuid_ctx.exception.status_code, 422)

        st_final = get_memory_status(project_code=self.project_code)
        self.assertEqual(st_final["cognitive_memories"]["total_rows"], 4)
        self.assertEqual(st_final["cognitive_memories"]["archive_rows"], 0)
        self.assertIn("hnsw_v2_valid", st_final["hnsw"])
        self.assertIn(id1, {id1, id2, id3})

    def test_backfill_sync_and_single_flight_lock(self):
        self._insert_memory("first backfill doc")
        self._insert_memory("second backfill doc")

        fake_vec = [0.001] * int(settings.EMBEDDING_DIM)
        with patch("domains.cortex.memory_ops._embed_batch_ollama", side_effect=lambda texts, timeout=120: [fake_vec for _ in texts]):
            res = start_backfill(
                project_code=self.project_code,
                batch_size=2,
                max_rows=10,
                sleep_ms=0,
                actor="unittest",
                run_async=False,
            )
        self.assertEqual(res["status"], "COMPLETED")
        self.assertEqual(res["processed_rows"], 2)
        self.assertEqual(res["target_rows"], 2)

        st = get_memory_status(project_code=self.project_code)
        self.assertEqual(st["cognitive_memories"]["v2_rows"], 2)
        self.assertEqual(st["cognitive_memories"]["pct_v2"], 100.0)
        self.assertEqual(get_backfill_status()["status"], "COMPLETED")

        # Cancel when idle reports not_running cleanly
        self.assertEqual(cancel_backfill()["status"], "not_running")

        # Simulate active lock -> HTTP 409
        import domains.cortex.memory_ops as mops
        with mops._backfill_lock:
            mops._backfill_state["status"] = "RUNNING"
        try:
            with self.assertRaises(HTTPException) as ctx:
                start_backfill(project_code=self.project_code, run_async=False)
            self.assertEqual(ctx.exception.status_code, 409)
        finally:
            with mops._backfill_lock:
                mops._backfill_state["status"] = "IDLE"

    def test_changelog_read_and_cortex_rollback(self):
        with db_connection(register=False) as conn:
            cur = conn.cursor()
            cur.execute(
                "INSERT INTO changelog (project_code, agent_name, message) VALUES (%s, 'unittest', 'entry-1');",
                (self.project_code,),
            )
            conn.commit()
            cur.close()
        cl = get_changelog_entries(self.project_code, limit=10)
        self.assertEqual(cl["count"], 1)
        self.assertEqual(cl["entries"][0]["message"], "entry-1")

        write_cortex_atomic(
            settings.LOCOMO_HOME,
            self.project_code,
            {"version": "12.5", "current_phase": "TRIAGE", "status": "IDLE", "active_tasks": [{"id": "a"}]},
        )
        write_cortex_atomic(
            settings.LOCOMO_HOME,
            self.project_code,
            {"version": "12.5", "current_phase": "ACT", "status": "RUNNING", "active_tasks": []},
        )
        backups = list_backups(settings.LOCOMO_HOME, self.project_code)
        self.assertGreaterEqual(len(backups), 1)

        rb = rollback_cortex_from_backup(
            settings.LOCOMO_HOME,
            self.project_code,
            backups[0]["filename"],
            actor="unittest",
        )
        self.assertEqual(rb["status"], "rolled_back")
        self.assertEqual(read_cortex(settings.LOCOMO_HOME, self.project_code)["current_phase"], "TRIAGE")

    def test_global_events_mcp_tools_and_scheduler_job(self):
        # Global event window executes safely without touching filesystem
        evs = get_active_event_window("__global__", limit=5)
        self.assertIsInstance(evs, list)

        names = {t["name"] for t in MCP_MANIFEST["tools"]}
        for tool in ("get_memory_status", "run_memory_backfill_batch", "resolve_memory_entries"):
            self.assertIn(tool, names)
        reg = build_mcp_api_registry()
        for key in ("api_memory_status", "api_memory_backfill_start", "api_memory_resolve"):
            self.assertIn(key, reg)

        self.assertIn("internal:backfill_embedding_v2", INTERNAL_HANDLERS)
        with patch(
            "domains.cortex.memory_ops.start_backfill",
            return_value={"status": "FAILED", "last_error": "ollama unreachable"},
        ):
            with self.assertRaises(RuntimeError):
                INTERNAL_HANDLERS["internal:backfill_embedding_v2"]({}, self.project_code)

        seed_default_os_jobs()
        job = get_job_by_key("os.memory.backfill_batch")
        self.assertIsNotNone(job)
        self.assertFalse(job["is_enabled"])


if __name__ == "__main__":
    unittest.main()
