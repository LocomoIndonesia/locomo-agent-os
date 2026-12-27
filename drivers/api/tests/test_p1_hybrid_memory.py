"""Unit tests for Wave 2 (P1) Hybrid Memory, Validation, Context Bundle, and Alias Audit."""
from datetime import datetime, timedelta
import os
import sys
import tempfile
import unittest
from unittest.mock import MagicMock

from fastapi import HTTPException

API_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
REPO_ROOT = os.path.abspath(os.path.join(API_DIR, "..", ".."))
SCRIPTS_DIR = os.path.join(REPO_ROOT, "scripts")
if API_DIR not in sys.path:
    sys.path.insert(0, API_DIR)
if os.path.isdir(SCRIPTS_DIR) and SCRIPTS_DIR not in sys.path:
    sys.path.insert(0, SCRIPTS_DIR)

from domains.cortex.router import MemoryQuery, MemoryStore, _rank_hybrid_memories, query_memory, store_memory  # noqa: E402
from graphify_daemon import build_unified_context_bundle  # noqa: E402


class TestP1HybridMemory(unittest.TestCase):
    def test_memory_endpoints_reject_invalid_project_code(self):
        fake_req = MagicMock(headers={})
        with self.assertRaises(HTTPException) as ctx1:
            store_memory(
                MemoryStore(project_code="../evil", type="note", content="x", metadata={}),
                fake_req,
            )
        self.assertEqual(ctx1.exception.status_code, 400)

        with self.assertRaises(HTTPException) as ctx2:
            query_memory(MemoryQuery(project_code="../evil", query="hello"), fake_req)
        self.assertEqual(ctx2.exception.status_code, 400)

    def test_hybrid_rrf_boosts_fts_and_recency_and_respects_min_score(self):
        now = datetime.now()
        candidates = [
            {
                "id": "old-vec",
                "content": "generic architecture memo",
                "metadata": {},
                "created_at": now - timedelta(days=365),
                "vector_score": 0.72,
                "fts_score": 0.0,
                "source_embedding": "v2",
            },
            {
                "id": "fresh-fts",
                "content": "exact match for auth token refresh",
                "metadata": {},
                "created_at": now,
                "vector_score": 0.69,
                "fts_score": 0.85,
                "source_embedding": "v2",
            },
            {
                "id": "noise",
                "content": "unrelated low score",
                "metadata": {},
                "created_at": now,
                "vector_score": 0.10,
                "fts_score": 0.0,
                "source_embedding": "v2",
            },
        ]
        ranked = _rank_hybrid_memories(candidates, top_k=2, min_score=0.2, hybrid=True, recency_weight=0.1)
        self.assertEqual(len(ranked), 2)
        self.assertEqual(ranked[0]["id"], "fresh-fts")
        self.assertNotIn("noise", [r["id"] for r in ranked])

        pure_vec = _rank_hybrid_memories(candidates, top_k=2, min_score=0.2, hybrid=False)
        self.assertEqual(pure_vec[0]["id"], "old-vec")

    def test_context_bundle_queries_task_registry_errors_and_focus_memory(self):
        conn = MagicMock()
        cur = MagicMock()
        conn.cursor.return_value = cur
        cur.fetchall.side_effect = [
            [("task-uuid-1", "Fix auth bug", "IN_PROGRESS", 3, "antigravity")],  # task_registry
            [(42, "codex", "Timeout on login", "2026-12-27")],  # error_traces
            [("Auth uses JWT refresh", "decision", 0.5)],  # cognitive_memories
        ]
        with tempfile.TemporaryDirectory() as tmp:
            bundle = build_unified_context_bundle(conn, "demo-app", tmp, task_focus="auth login")
        self.assertEqual(bundle["active_tasks"][0]["title"], "Fix auth bug")
        self.assertEqual(bundle["open_errors"][0]["message"], "Timeout on login")
        self.assertEqual(bundle["relevant_memories"][0]["content"], "Auth uses JWT refresh")

    @unittest.skipUnless(os.path.isdir(SCRIPTS_DIR), "scripts/ directory not mounted inside container")
    def test_alias_auditor_detects_case_and_separator_duplicates(self):
        import audit_project_aliases  # noqa: E402

        counts = [
            ("WEB_OAMS.V3", 31507),
            ("web_oams_v3", 1000),
            ("locomo-id", 506),
            ("locomo.id", 1),
            ("unique_proj", 42),
        ]
        groups = audit_project_aliases.find_alias_groups(counts)
        self.assertEqual(len(groups), 2)
        self.assertEqual(groups[0]["suggested_canonical"], "WEB_OAMS.V3")
        self.assertEqual(groups[0]["total_rows"], 32507)
        self.assertEqual(groups[1]["suggested_canonical"], "locomo-id")
        self.assertEqual(groups[1]["total_rows"], 507)


if __name__ == "__main__":
    unittest.main()
