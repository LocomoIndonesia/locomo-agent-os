"""Unit tests for Multi-Workspace & Multi-Project Hierarchy (domains/cortex/hierarchy.py)."""
from __future__ import annotations

import os
import sys
import unittest
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from fastapi import HTTPException

API_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if API_DIR not in sys.path:
    sys.path.insert(0, API_DIR)

from domains.cortex import hierarchy, router as cortex_router  # noqa: E402
from domains.cortex.models import ProjectEnsurePayload, ProjectInit  # noqa: E402


class _FakeConn:
    def __init__(self, cursor: MagicMock):
        self._cursor = cursor

    def cursor(self):
        return self._cursor

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        return False

    def commit(self):
        return None

    def rollback(self):
        return None


def _mock_cursor(fetchone_seq=None, fetchall_seq=None):
    cur = MagicMock()
    cur.__enter__.return_value = cur
    cur.__exit__.return_value = False
    if fetchone_seq is not None:
        cur.fetchone.side_effect = list(fetchone_seq)
    if fetchall_seq is not None:
        cur.fetchall.side_effect = list(fetchall_seq)
    return cur


class TestMultiWorkspaceHierarchy(unittest.TestCase):
    def test_validate_hierarchy_fields_invariants(self):
        # Standalone default when omitted (role=None preserves existing DB role on UPDATE)
        spec = hierarchy.validate_hierarchy_fields("demo-app", None, None, "/home/u/ws/")
        self.assertEqual(spec.project_code, "demo-app")
        self.assertIsNone(spec.project_role)
        self.assertEqual(spec.insert_role(), "standalone")
        self.assertEqual(spec.workspace_root, "/home/u/ws")

        # Subproject inferred on INSERT when parent is supplied
        spec_sub = hierarchy.validate_hierarchy_fields("sub-a", "ws-main", None, None)
        self.assertIsNone(spec_sub.project_role)
        self.assertEqual(spec_sub.insert_role(), "subproject")
        self.assertEqual(spec_sub.parent_project_code, "ws-main")

        # Explicit workspace
        spec_ws = hierarchy.validate_hierarchy_fields("ws-main", None, "workspace", "C:\\ws\\")
        self.assertEqual(spec_ws.project_role, "workspace")
        self.assertEqual(spec_ws.insert_role(), "workspace")
        self.assertEqual(spec_ws.workspace_root, "C:\\ws")

        # Invalid cases
        with self.assertRaises(HTTPException) as ctx:
            hierarchy.validate_hierarchy_fields("ws-main", "ws-main", "subproject", None)
        self.assertEqual(ctx.exception.status_code, 422)

        with self.assertRaises(HTTPException) as ctx:
            hierarchy.validate_hierarchy_fields("ws-main", "other-ws", "workspace", None)
        self.assertEqual(ctx.exception.status_code, 422)

        with self.assertRaises(HTTPException) as ctx:
            hierarchy.validate_hierarchy_fields("app", "other-ws", "standalone", None)
        self.assertEqual(ctx.exception.status_code, 422)

        with self.assertRaises(HTTPException) as ctx:
            hierarchy.validate_hierarchy_fields("sub", None, "subproject", None)
        self.assertEqual(ctx.exception.status_code, 422)

        with self.assertRaises(HTTPException) as ctx:
            hierarchy.validate_hierarchy_fields("a" * 51, None, "standalone", None)
        self.assertEqual(ctx.exception.status_code, 400)

    def test_ensure_valid_parent_rejects_missing_standalone_and_cycle(self):
        # Missing parent -> 404
        cur = _mock_cursor(fetchone_seq=[None])
        with self.assertRaises(HTTPException) as ctx:
            hierarchy.ensure_valid_parent_and_no_cycle(_FakeConn(cur), "sub-a", "missing-ws")
        self.assertEqual(ctx.exception.status_code, 404)

        # Standalone parent -> 422
        cur = _mock_cursor(fetchone_seq=[("plain-app", "standalone", None, None)])
        with self.assertRaises(HTTPException) as ctx:
            hierarchy.ensure_valid_parent_and_no_cycle(_FakeConn(cur), "sub-a", "plain-app")
        self.assertEqual(ctx.exception.status_code, 422)

        # Cycle detected -> 409
        cur = _mock_cursor(
            fetchone_seq=[
                ("ws-b", "subproject", "ws-a", "/ws"),
                ("ws-a", 2),
            ]
        )
        with self.assertRaises(HTTPException) as ctx:
            hierarchy.ensure_valid_parent_and_no_cycle(_FakeConn(cur), "ws-a", "ws-b")
        self.assertEqual(ctx.exception.status_code, 409)

        # Valid workspace parent -> returns metadata
        cur = _mock_cursor(
            fetchone_seq=[
                ("ws-main", "workspace", None, "/home/dev/ws"),
                None,
            ]
        )
        meta = hierarchy.ensure_valid_parent_and_no_cycle(_FakeConn(cur), "sub-a", "ws-main")
        self.assertEqual(meta["workspace_root"], "/home/dev/ws")

    def test_ensure_can_change_role_blocks_demoting_workspace_with_children(self):
        cur = _mock_cursor(fetchone_seq=[(3,)])
        with self.assertRaises(HTTPException) as ctx:
            hierarchy.ensure_can_change_role(_FakeConn(cur), "locomo-factory", "standalone")
        self.assertEqual(ctx.exception.status_code, 409)

        # Promoting / keeping workspace is always allowed without blocking
        hierarchy.ensure_can_change_role(_FakeConn(_mock_cursor()), "locomo-factory", "workspace")
        hierarchy.ensure_can_change_role(_FakeConn(_mock_cursor()), "locomo-factory", None)

    def test_resolve_role_parent_update_prevents_check_violation(self):
        # Missing row -> insert defaults
        spec_new = hierarchy.validate_hierarchy_fields("new-sub", "locomo-factory", None, None)
        res_new = hierarchy.resolve_role_parent_update(_FakeConn(_mock_cursor(fetchone_seq=[None])), spec_new)
        self.assertFalse(res_new.exists)
        self.assertEqual(res_new.effective_role, "subproject")
        self.assertEqual(res_new.effective_parent, "locomo-factory")

        # Existing standalone + parent (role omitted) -> promotes to subproject cleanly
        spec_attach = hierarchy.validate_hierarchy_fields("demo", "locomo-factory", None, None)
        res_attach = hierarchy.resolve_role_parent_update(
            _FakeConn(_mock_cursor(fetchone_seq=[("standalone", None)])), spec_attach
        )
        self.assertEqual(res_attach.effective_role, "subproject")
        self.assertEqual(res_attach.effective_parent, "locomo-factory")

        # Existing workspace + parent (role omitted) -> 422 (no silent demotion)
        spec_ws_demote = hierarchy.validate_hierarchy_fields("ws-a", "ws-b", None, None)
        with self.assertRaises(HTTPException) as ctx:
            hierarchy.resolve_role_parent_update(
                _FakeConn(_mock_cursor(fetchone_seq=[("workspace", None)])), spec_ws_demote
            )
        self.assertEqual(ctx.exception.status_code, 422)

        # Existing subproject + explicit role='workspace' -> clears parent
        spec_promote = hierarchy.validate_hierarchy_fields("sub-a", None, "workspace", "/ws")
        res_promote = hierarchy.resolve_role_parent_update(
            _FakeConn(_mock_cursor(fetchone_seq=[("subproject", "locomo-factory")])), spec_promote
        )
        self.assertEqual(res_promote.effective_role, "workspace")
        self.assertIsNone(res_promote.effective_parent)

        # Existing subproject + omitted role/parent -> preserves both
        spec_keep = hierarchy.validate_hierarchy_fields("sub-a", None, None, None)
        res_keep = hierarchy.resolve_role_parent_update(
            _FakeConn(_mock_cursor(fetchone_seq=[("subproject", "locomo-factory")])), spec_keep
        )
        self.assertEqual(res_keep.effective_role, "subproject")
        self.assertEqual(res_keep.effective_parent, "locomo-factory")

    def test_project_init_preserves_existing_role_when_omitted(self):
        captured = {}

        cur = _mock_cursor(
            fetchone_seq=[
                ("workspace", None),  # resolve_role_parent_update
                (None, "/home/dev/locomo-factory", "workspace", {"cross_project_read": False}),  # RETURNING
            ]
        )

        def fake_execute(sql, params=None):
            if "INSERT INTO os_projects" in sql:
                captured["sql"] = sql
                captured["params"] = params

        cur.execute.side_effect = fake_execute
        conn = _FakeConn(cur)
        req = SimpleNamespace(headers={"x-agent-name": "antigravity"})

        with (
            patch.object(cortex_router, "db_connection", return_value=conn),
            patch.object(cortex_router, "resolve_project_docs_dir") as mock_docs,
            patch.object(cortex_router, "write_cortex_atomic"),
            patch.object(cortex_router, "generate_repo_map", return_value=""),
            patch.object(cortex_router, "generate_embedding", side_effect=RuntimeError("skip")),
            patch.object(cortex_router, "os") as mock_os,
        ):
            mock_docs.return_value = "/tmp/nonexistent-locomo-test-docs"
            mock_os.path.join.side_effect = os.path.join
            mock_os.path.exists.return_value = True
            mock_os.makedirs.return_value = None

            res = cortex_router.init_project(
                ProjectInit(project_code="locomo-factory", project_name="Factory"),
                request=req,
            )

        self.assertEqual(captured["params"][9], "workspace")
        self.assertEqual(captured["params"][13], "workspace")
        self.assertEqual(res["project_role"], "workspace")
        self.assertEqual(res["workspace_root"], "/home/dev/locomo-factory")
        self.assertEqual(res["context_boundary"], {"cross_project_read": False})

    def test_ensure_passes_hierarchy_fields_on_init(self):
        cur = _mock_cursor(fetchone_seq=[None])
        req = SimpleNamespace(headers={"x-agent-name": "antigravity"})
        with (
            patch.object(cortex_router, "db_connection", return_value=_FakeConn(cur)),
            patch.object(
                cortex_router,
                "init_project",
                return_value={
                    "status": "success",
                    "project_role": "subproject",
                    "parent_project_code": "locomo-factory",
                    "workspace_root": "/home/dev360_03/locomo-factory",
                    "context_boundary": {"cross_project_read": False, "cross_project_write": False},
                },
            ) as mock_init,
            patch.object(
                cortex_router,
                "get_cortex_state",
                return_value={"current_phase": "TRIAGE", "status": "IDLE", "active_tasks": []},
            ),
        ):
            res = cortex_router.ensure_project_context(
                ProjectEnsurePayload(
                    project_code="new-sub",
                    project_name="New Sub",
                    parent_project_code="locomo-factory",
                    workspace_root="/home/dev360_03/locomo-factory",
                    project_role="subproject",
                ),
                request=req,
            )
        self.assertEqual(res["action"], "INITIALIZED")
        self.assertEqual(res["identity_source"], "os_projects")
        self.assertEqual(res["hierarchy"]["parent_project_code"], "locomo-factory")
        called_payload = mock_init.call_args.args[0]
        self.assertEqual(called_payload.project_role, "subproject")
        self.assertEqual(called_payload.parent_project_code, "locomo-factory")

    def test_list_workspaces_and_tree(self):
        cur_ws = _mock_cursor(
            fetchone_seq=[(30,)],
            fetchall_seq=[[("locomo-factory", "Factory", "/home/dev/locomo-factory", "/home/dev/locomo-factory", None, "antigravity", None, 8)]],
        )
        res_ws = hierarchy.list_workspaces(_FakeConn(cur_ws))
        self.assertEqual(res_ws["workspace_count"], 1)
        self.assertEqual(res_ws["standalone_count"], 30)
        self.assertEqual(res_ws["workspaces"][0]["subproject_count"], 8)

        cur_tree = _mock_cursor(
            fetchall_seq=[[
                ("locomo-factory", "Factory", "/ws", None, None, "/ws", "workspace", {}, "antigravity", None, 0),
                ("locomo-agent", "Kernel", "/ws/agent", None, "locomo-factory", "/ws", "subproject", {}, "antigravity", None, 1),
            ]]
        )
        res_tree = hierarchy.get_workspace_tree(_FakeConn(cur_tree), "locomo-agent")
        self.assertEqual(res_tree["workspace_code"], "locomo-factory")
        self.assertEqual(res_tree["requested_code"], "locomo-agent")
        self.assertEqual(res_tree["count"], 2)


if __name__ == "__main__":
    unittest.main()
