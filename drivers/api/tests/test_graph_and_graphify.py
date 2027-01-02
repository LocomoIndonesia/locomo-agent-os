"""Tests for Graphify G0+G1 activation and Apache AGE Graph DB domain."""
from __future__ import annotations

import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from fastapi import HTTPException

API_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if API_DIR not in sys.path:
    sys.path.insert(0, API_DIR)

import graphify_daemon  # noqa: E402
import symbol_index  # noqa: E402
from domains.cortex import router as cortex_router  # noqa: E402
from domains.graph import age_client, router as graph_router, service as graph_service  # noqa: E402


class TestGraphifyAndGraphDB(unittest.TestCase):
    def test_symbol_index_extracts_symbols_and_structural_edges(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "auth.py"
            p.write_text(
                "import os\n"
                "from core.policy import PolicyRequest\n\n"
                "class BaseGuard:\n    pass\n\n"
                "class AuthGuard(BaseGuard):\n"
                "    def verify(self):\n        return True\n",
                encoding="utf-8",
            )
            res = symbol_index.build_symbol_index(tmp)
            self.assertGreaterEqual(res["symbol_count"], 3)
            self.assertGreaterEqual(res["edge_count"], 4)
            edge_types = {e["type"] for e in res["edges"]}
            self.assertTrue({"IMPORTS", "DEFINES", "INHERITS"}.issubset(edge_types))
            inherits = [e for e in res["edges"] if e["type"] == "INHERITS"]
            self.assertEqual(inherits[0]["source_symbol"], "AuthGuard")
            self.assertEqual(inherits[0]["target_symbol"], "BaseGuard")

    def test_context_bundle_task_focused_slicing_and_symbols(self):
        with tempfile.TemporaryDirectory() as tmp:
            proj_dir = Path(tmp) / "docs" / "demo-proj"
            proj_dir.mkdir(parents=True)
            (proj_dir / "cortex.json").write_text(
                json.dumps({"version": "12.5", "current_phase": "ACT", "status": "RUNNING"}),
                encoding="utf-8",
            )
            (proj_dir / "symbols.json").write_text(
                json.dumps({
                    "symbols": [
                        {"name": "unrelated_fn", "kind": "function", "file": "aaa.py", "line": 1},
                        {"name": "verify_token", "kind": "function", "file": "zzz_auth.py", "line": 12},
                    ],
                    "edges": [
                        {"type": "IMPORTS", "source_file": "zzz_auth.py", "target_module": "core.jwt", "line": 1},
                    ],
                }),
                encoding="utf-8",
            )
            big_prefix = "FILE: aaa.py\n" + ("  def unrelated_fn(): ...\n" * 220)
            target_block = "FILE: zzz_auth.py\n  def verify_token(token: str): ...\n"
            (proj_dir / "repo-map.txt").write_text(big_prefix + target_block, encoding="utf-8")

            bundle = graphify_daemon.build_unified_context_bundle(
                None, "demo-proj", tmp, task_focus="verify_token jwt"
            )
            self.assertEqual(bundle["matched_symbols"][0]["name"], "verify_token")
            self.assertIn("zzz_auth.py", bundle["structural_skeleton"])
            self.assertEqual(bundle["graph_neighbors"][0]["target_module"], "core.jwt")

    def test_symbol_lookup_reads_symbols_json_first(self):
        with tempfile.TemporaryDirectory() as tmp:
            proj_dir = Path(tmp) / "docs" / "demo-proj"
            proj_dir.mkdir(parents=True)
            (proj_dir / "symbols.json").write_text(
                json.dumps({
                    "symbols": [
                        {"name": "AuthServiceHelper", "kind": "class", "file": "helpers.py", "line": 5},
                        {"name": "AuthService", "kind": "class", "file": "auth.py", "line": 10},
                    ]
                }),
                encoding="utf-8",
            )
            with patch.object(cortex_router.settings, "LOCOMO_HOME", tmp):
                res = cortex_router._do_symbol_lookup("demo-proj", "AuthService")
            self.assertEqual(res["status"], "success")
            self.assertEqual(res["source"], "symbols.json")
            self.assertEqual(res["results"][0]["symbol"], "AuthService")

    def test_age_client_parse_and_parameterized_cypher(self):
        self.assertEqual(
            age_client.parse_agtype('{"id": 1, "label": "Symbol", "properties": {"name": "Foo"}}::vertex'),
            {"id": 1, "label": "Symbol", "properties": {"name": "Foo"}},
        )
        cur = MagicMock()
        cur.__enter__.return_value = cur
        cur.fetchall.return_value = [('{"name": "Foo"}::vertex',)]
        conn = MagicMock()
        conn.cursor.return_value = cur

        rows = age_client.execute_cypher(
            conn,
            "MATCH (s:Symbol {name: $name}) RETURN s",
            {"name": "Foo'; DROP TABLE os_projects;--"},
            columns=(("s", "agtype"),),
        )
        self.assertEqual(rows[0]["s"], {"name": "Foo"})
        prep_sql = cur.execute.call_args_list[0].args[0]
        exec_sql, exec_params = cur.execute.call_args_list[1].args
        self.assertIn("ag_catalog.cypher('locomo_kg', $$", prep_sql)
        self.assertIn("$1", prep_sql)
        self.assertNotIn("DROP TABLE", prep_sql)
        self.assertIn("EXECUTE _age_", exec_sql)
        self.assertIn("DROP TABLE", exec_params[0])

    def test_hybrid_graphrag_zero_bleed_and_fallback(self):
        with tempfile.TemporaryDirectory() as tmp:
            proj_dir = Path(tmp) / "docs" / "locomo-agent"
            proj_dir.mkdir(parents=True)
            (proj_dir / "symbols.json").write_text(
                json.dumps({
                    "symbols": [{"name": "PolicyEngine", "kind": "class", "file": "kernel/policy/engine.py", "line": 1}],
                    "edges": [{"type": "IMPORTS", "source_file": "domains/graph/router.py", "target_module": "kernel.policy", "line": 15}],
                }),
                encoding="utf-8",
            )
            cur = MagicMock()
            cur.__enter__.return_value = cur
            # 1) resolve_project_workspace_context (cross_project_read=False)
            # 2) memory FTS query
            # 3) is_age_available -> False
            cur.fetchall.side_effect = [
                [("locomo-agent", "locomo-factory", "subproject", {"cross_project_read": False}, 0),
                 ("locomo-factory", None, "workspace", {}, 1)],
                [],
            ]
            cur.fetchone.return_value = (False,)
            conn = MagicMock()
            conn.cursor.return_value = cur

            res = graph_service.query_hybrid_graph_rag(
                conn, "locomo-agent", tmp, "PolicyEngine", scope="workspace"
            )
            self.assertEqual(res["scope"], "project")
            self.assertTrue(res["cross_project_blocked"])
            self.assertEqual(res["engine"], "symbols_json_fallback")
            self.assertEqual(res["matched_symbols"][0]["name"], "PolicyEngine")

            impact = graph_service.get_symbol_impact(conn, "locomo-agent", tmp, "PolicyEngine")
            self.assertEqual(impact["engine"], "symbols_json_fallback")
            self.assertEqual(impact["matches"][0]["file"], "kernel/policy/engine.py")

    @patch("kernel.policy.engine.record_audit_event")
    @patch("kernel.policy.engine.issue_permit", return_value="perm_g")
    def test_graph_router_enforces_policy_kernel(self, _mock_permit, _mock_audit):
        old = os.environ.get("LOCOMO_POLICY_MODE")
        os.environ["LOCOMO_POLICY_MODE"] = "enforce"
        try:
            readonly_p = {
                "principal_id": "11111111-1111-1111-1111-111111111111",
                "principal_code": "agent:readonly",
                "principal_type": "agent",
                "trust_level": 1,
                "memberships": {"demo": "member"},
                "policy_bindings": [
                    {"capability_code": "memory.read", "project_code": "demo", "effect": "ALLOW", "constraints": {}}
                ],
                "auth_method": "principal_token",
            }
            req = SimpleNamespace(headers={"X-Agent-Name": "test"}, state=SimpleNamespace(principal=readonly_p))
            with self.assertRaises(HTTPException) as ctx:
                graph_router._policy_check(req, "graph.sync", "memory.write", "demo")
            self.assertEqual(ctx.exception.status_code, 403)
        finally:
            if old is None:
                os.environ.pop("LOCOMO_POLICY_MODE", None)
            else:
                os.environ["LOCOMO_POLICY_MODE"] = old

    def test_mcp_exposes_graph_tools_and_keeps_core_at_10(self):
        from domains.mcp.registry import build_mcp_api_registry
        from domains.mcp.router import get_mcp_manifest

        reg = build_mcp_api_registry()
        for key in ("api_graph_status", "api_graph_sync", "api_graph_query", "api_graph_impact", "GraphQueryPayload", "GraphSyncPayload"):
            self.assertIn(key, reg)

        core = {t["name"] for t in get_mcp_manifest("core")["tools"]}
        orch = {t["name"] for t in get_mcp_manifest("orchestrator")["tools"]}
        full = {t["name"] for t in get_mcp_manifest("full")["tools"]}
        self.assertEqual(len(core), 10)
        self.assertTrue({"query_code_graph", "get_symbol_impact"}.issubset(orch))
        self.assertTrue({"get_graph_status", "sync_code_graph", "query_code_graph", "get_symbol_impact"}.issubset(full))


    def test_ingest_external_symbols_and_sync_writes_files_and_triggers_age(self):
        from domains.graph import service as graph_service

        with tempfile.TemporaryDirectory() as tmp:
            conn = MagicMock()
            with patch.object(
                graph_service,
                "sync_project_full_to_age",
                return_value={"status": "synced", "symbols_synced": 2},
            ) as mock_sync:
                res = graph_service.ingest_external_symbols_and_sync(
                    conn=conn,
                    project_code="win-hub-demo",
                    locomo_home=tmp,
                    repo_map="# app.py\n  class HubService",
                    symbols={
                        "symbols": [{"name": "HubService", "kind": "class", "file": "app.py", "line": 1}],
                        "edges": [{"type": "DEFINES", "source_file": "app.py", "target_symbol": "HubService", "line": 1}],
                    },
                    force=True,
                )
            self.assertEqual(res["status"], "ingested")
            self.assertEqual(res["symbol_count"], 1)
            self.assertEqual(res["edge_count"], 1)
            self.assertTrue((Path(tmp) / "docs" / "win-hub-demo" / "repo-map.txt").is_file())
            self.assertTrue((Path(tmp) / "docs" / "win-hub-demo" / "symbols.json").is_file())
            mock_sync.assert_called_once()

    def test_sync_doc_sections_to_knowledge_dedup_and_age(self):
        from domains.graph import service as graph_service

        cur = MagicMock()
        cur.__enter__.return_value = cur
        cur.__exit__.return_value = False
        cur.fetchall.return_value = [("hash_existing",)]
        conn = MagicMock()
        conn.cursor.return_value = cur

        sections = [
            {
                "file": ".docs/adr/AD-015.md",
                "heading": "Existing Section",
                "line_start": 1,
                "line_end": 10,
                "digest": "Already indexed.",
                "content_hash": "hash_existing",
            },
            {
                "file": ".docs/adr/AD-018.md",
                "heading": "New Federation",
                "line_start": 12,
                "line_end": 28,
                "digest": "Federates external MCP tools safely.",
                "content_hash": "hash_new",
            },
        ]
        with (
            patch.object(graph_service, "is_age_available", return_value=True),
            patch.object(graph_service, "age_session"),
            patch.object(graph_service, "execute_cypher", return_value=[{"d": "ok"}]) as mock_cypher,
            patch("domains.skills.service.fetch_embedding_from_ollama", return_value=[0.01] * 1024),
        ):
            res = graph_service.sync_doc_sections_to_knowledge(conn, "demo-proj", sections, "/tmp")
        self.assertEqual(res["skipped"], 1)
        self.assertEqual(res["indexed"], 1)
        self.assertEqual(res["age_docs_synced"], 2)
        mock_cypher.assert_called_once()


if __name__ == "__main__":
    unittest.main()
