"""Unit tests for WikiSkill CRUD, Proactive Smart Brain, LLM Skill Execution & MCP integration."""
from __future__ import annotations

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

import context_engine  # noqa: E402
from domains.skills import brain as skills_brain, router as skills_router, service as skills_service  # noqa: E402
from domains.skills.models import SkillExecutePayload  # noqa: E402


def _mock_conn(fetchone_seq=None, fetchall_seq=None):
    cur = MagicMock()
    cur.__enter__.return_value = cur
    cur.__exit__.return_value = False
    cur.rowcount = 1
    if fetchone_seq is not None:
        cur.fetchone.side_effect = list(fetchone_seq)
    if fetchall_seq is not None:
        cur.fetchall.side_effect = list(fetchall_seq)
    conn = MagicMock()
    conn.cursor.return_value = cur
    conn.__enter__.return_value = conn
    conn.__exit__.return_value = False
    return conn, cur


class TestSkillsSmartBrain(unittest.TestCase):
    def test_slug_validation_blocks_path_traversal(self):
        for bad in ("", "../evil", "bad/slug", "UPPER_CASE", "a"):
            with self.assertRaises(HTTPException) as ctx:
                skills_service.validate_skill_slug(bad)
            self.assertEqual(ctx.exception.status_code, 400)
        self.assertEqual(skills_service.validate_skill_slug("tdd-pro"), "tdd-pro")

    def test_skill_crud_create_update_delete(self):
        fake_vec = [0.01] * 1024
        with tempfile.TemporaryDirectory() as tmp:
            conn_c, _ = _mock_conn(fetchone_seq=[None, ("uuid-1", 1, "2027-01-02")])
            with patch.object(skills_service, "fetch_embedding_from_ollama", return_value=fake_vec):
                res_c = skills_service.create_skill(
                    conn_c,
                    {
                        "slug": "demo-skill",
                        "title": "Demo Skill",
                        "description": "Helps with TDD",
                        "category": "testing",
                        "skill_type": "prompt_template",
                        "tags": ["tdd"],
                        "content": "## The Iron Law\nWrite failing test first.",
                        "sync_to_library": True,
                    },
                    actor="antigravity",
                    locomo_home=tmp,
                )
            self.assertEqual(res_c["status"], "created")
            self.assertEqual(res_c["version"], 1)
            self.assertTrue(Path(res_c["disk_path"]).is_file())

            # Update title -> triggers incremental re-embed + version bump
            conn_u, _ = _mock_conn(
                fetchone_seq=[
                    ("uuid-1", "Demo Skill", "Helps with TDD", "testing", "prompt_template", "any",
                     {}, {}, None, [], 1, True, None, ["tdd"], "## The Iron Law\nWrite failing test first.",
                     skills_service.compute_content_hash("## The Iron Law\nWrite failing test first."), True),
                    (2, "2027-01-02T01:00:00"),
                ]
            )
            with patch.object(skills_service, "fetch_embedding_from_ollama", return_value=fake_vec):
                res_u = skills_service.update_skill(
                    conn_u,
                    "demo-skill",
                    {"title": "Demo Skill v2", "sync_to_library": True},
                    actor="antigravity",
                    locomo_home=tmp,
                )
            self.assertEqual(res_u["status"], "updated")
            self.assertEqual(res_u["version"], 2)
            self.assertTrue(res_u["reembedded"])

            # Delete removes DB row and disk folder when requested
            conn_d, _ = _mock_conn(fetchone_seq=[("uuid-1",)])
            res_d = skills_service.delete_skill(conn_d, "demo-skill", locomo_home=tmp, remove_disk_file=True)
            self.assertEqual(res_d["status"], "deleted")
            self.assertTrue(res_d["removed_disk"])
            self.assertFalse((Path(tmp) / "skills" / "library" / "demo-skill").exists())

    def test_proactive_brain_fuses_skills_deps_and_ontology(self):
        with tempfile.TemporaryDirectory() as tmp:
            packs_dir = Path(tmp) / "ws" / ".agents" / "locomo" / "packs"
            packs_dir.mkdir(parents=True)
            (packs_dir / "ont.yaml").write_text(
                "apiVersion: locomo.ontology/v1\n"
                "kind: OntologyPack\n"
                "metadata:\n  name: demo-ont\n  project_code: demo-proj\n"
                "entities:\n"
                "  - name: BillingInvoice\n"
                "    aliases: ['invoice', 'billing_record']\n"
                "    source_of_truth: billing/invoice.py\n"
                "    invariants:\n"
                "      - id: INV-01\n        rule: Deny without invoice\n        severity: HARD\n",
                encoding="utf-8",
            )
            conn, _ = _mock_conn(
                fetchall_seq=[
                    [("id-1", "secure-policy", "Policy Gate", "Enforce permits", "security",
                      "instructional", "any", 5, 0, "## The Iron Law\nCheck permit first.", 0.91)],
                    [("base-auth", "Base Auth", "Auth prerequisite")],
                ]
            )
            rec = skills_brain.recommend_proactive_context(
                conn=conn,
                project_code="demo-proj",
                intent_text="verify billing_record check",
                locomo_home=tmp,
                embedding_vector=[0.1] * 1024,
                workspace_path=str(Path(tmp) / "ws"),
            )
            self.assertEqual(rec["recommended_skills"][0]["slug"], "secure-policy")
            self.assertEqual(rec["skill_dependencies"][0]["slug"], "base-auth")
            self.assertEqual(rec["ontology_entities"][0]["name"], "BillingInvoice")
            self.assertEqual(rec["hard_invariants"][0]["id"], "INV-01")
            self.assertIn("PROACTIVE WIKISKILLS", rec["proactive_prompt_block"])
            self.assertIn("INV-01", rec["proactive_prompt_block"])

    def test_context_engine_uses_embedding_v2_and_injects_proactive_skills(self):
        with tempfile.TemporaryDirectory() as tmp:
            conn, cur = _mock_conn(
                fetchall_seq=[
                    [("Memory snippet v2", {"source": "test"}, 0.88)],
                ]
            )
            with patch.object(
                skills_brain,
                "recommend_proactive_context",
                return_value={
                    "recommended_skills": [{"slug": "tdd-pro"}],
                    "ontology_entities": [],
                    "proactive_prompt_block": "PROACTIVE WIKISKILLS:\n1. [tdd-pro] TDD",
                },
            ):
                ctx = context_engine.gather_project_context(
                    conn=conn,
                    project_code="demo-proj",
                    query_text="add unit test",
                    embedding_vector=[0.2] * 1024,
                    locomo_home=tmp,
                )
            sql_calls = [c.args[0] for c in cur.execute.call_args_list]
            self.assertTrue(any("embedding_v2" in s for s in sql_calls))
            self.assertIn("PROACTIVE SMART BRAIN", ctx["grounding_prompt"])
            self.assertEqual(ctx["recommended_skills"][0]["slug"], "tdd-pro")

    @patch("kernel.policy.engine.record_audit_event")
    @patch("kernel.policy.engine.issue_permit", return_value="perm_sk")
    def test_execute_llm_skill_and_policy_enforcement(self, _mock_permit, _mock_audit):
        old = os.environ.get("LOCOMO_POLICY_MODE")
        os.environ["LOCOMO_POLICY_MODE"] = "enforce"
        try:
            readonly_p = {
                "principal_id": "11111111-1111-1111-1111-111111111111",
                "principal_code": "agent:readonly",
                "principal_type": "agent",
                "trust_level": 1,
                "memberships": {"demo": "member"},
                "policy_bindings": [{"capability_code": "memory.read", "project_code": "demo", "effect": "ALLOW", "constraints": {}}],
                "auth_method": "principal_token",
            }
            req_ro = SimpleNamespace(headers={"X-Agent-Name": "test"}, state=SimpleNamespace(principal=readonly_p))
            with self.assertRaises(HTTPException) as ctx:
                skills_router.api_execute_llm_skill("my-skill", SkillExecutePayload(project_code="demo"), req_ro)
            self.assertEqual(ctx.exception.status_code, 403)

            admin_p = {
                "principal_id": "11111111-1111-1111-1111-111111111111",
                "principal_code": "human:owner",
                "principal_type": "human",
                "trust_level": 3,
                "memberships": {"*": "admin"},
                "policy_bindings": [{"capability_code": "memory.write", "project_code": "*", "effect": "ALLOW", "constraints": {}}],
                "auth_method": "principal_token",
            }
            req_ok = SimpleNamespace(headers={"X-Agent-Name": "antigravity"}, state=SimpleNamespace(principal=admin_p))
            conn, _ = _mock_conn(fetchone_seq=[("id-1", "Review Prompt", "prompt_template", "Review {{target}}", True, None, True, {})])
            with (
                patch.object(skills_router, "db_connection", return_value=conn),
                patch.object(skills_router, "recommend_proactive_context", return_value={"proactive_prompt_block": "ctx", "ontology_entities": []}),
                patch("domains.models_engine.service.execute_prompt", return_value={"status": "success", "provider": "ollama", "model": "m", "response": "LGTM"}) as mock_exec,
            ):
                res = skills_router.api_execute_llm_skill(
                    "review-prompt",
                    SkillExecutePayload(project_code="demo", input_params={"target": "router.py"}),
                    req_ok,
                )
            self.assertEqual(res["status"], "success")
            self.assertEqual(res["response"], "LGTM")
            self.assertEqual(mock_exec.call_args.kwargs["prompt"], "Review router.py")
        finally:
            if old is None:
                os.environ.pop("LOCOMO_POLICY_MODE", None)
            else:
                os.environ["LOCOMO_POLICY_MODE"] = old

    def test_mcp_exposes_proactive_skills_and_preserves_core_10(self):
        from domains.mcp.registry import build_mcp_api_registry
        from domains.mcp.router import get_mcp_manifest

        reg = build_mcp_api_registry()
        for k in ("api_recommend_proactive_skills", "api_search_skills", "api_get_skill_details", "api_execute_llm_skill"):
            self.assertIn(k, reg)
        core = {t["name"] for t in get_mcp_manifest("core")["tools"]}
        orch = {t["name"] for t in get_mcp_manifest("orchestrator")["tools"]}
        full = {t["name"] for t in get_mcp_manifest("full")["tools"]}
        self.assertEqual(len(core), 10)
        self.assertTrue({"recommend_proactive_context", "search_skills", "get_skill_details", "rate_skill_execution"}.issubset(orch))
        self.assertTrue({"upsert_wiki_skill", "delete_wiki_skill", "execute_llm_skill"}.issubset(full))

    def test_lifecycle_advice_project_boost_and_isolation(self):
        # 1. create_candidate when nothing meets threshold
        conn_empty, _ = _mock_conn(fetchall_seq=[[], []])
        rec_empty = skills_brain.recommend_proactive_context(
            conn=conn_empty,
            project_code="proj-a",
            intent_text="obscure unmatched task",
            locomo_home="/tmp",
            embedding_vector=[0.1] * 1024,
            include_ontology=False,
        )
        self.assertEqual(rec_empty["skill_lifecycle_advice"]["action"], "create_candidate")

        # 2. Healthy project-scoped skill beats equal-similarity global skill
        conn_rank, _ = _mock_conn(
            fetchall_seq=[
                [
                    ("id-g", "global-helper", "Global Helper", "Generic", "general",
                     "instructional", "any", 5, 0, "Global body", 0.80, True, None, ["python"]),
                    ("id-p", "proj-helper", "Project Helper", "Specific", "general",
                     "instructional", "python", 5, 0, "Project body", 0.80, False, "proj-a", ["python"]),
                ],
                [],
            ]
        )
        rec_rank = skills_brain.recommend_proactive_context(
            conn=conn_rank,
            project_code="proj-a",
            intent_text="python helper",
            locomo_home="/tmp",
            embedding_vector=[0.1] * 1024,
            include_ontology=False,
            tech_stack={"language": "python"},
        )
        self.assertEqual(rec_rank["recommended_skills"][0]["slug"], "proj-helper")
        self.assertEqual(rec_rank["recommended_skills"][0]["scope"], "project")
        self.assertEqual(rec_rank["skill_lifecycle_advice"]["action"], "use")

        # 2b. Degraded top skill triggers update_needed
        conn_deg, _ = _mock_conn(
            fetchall_seq=[
                [
                    ("id-p", "proj-failing", "Failing Skill", "Needs fix", "general",
                     "instructional", "python", 0, 4, "Broken body", 0.85, False, "proj-a", ["python"]),
                ],
                [],
            ]
        )
        rec_deg = skills_brain.recommend_proactive_context(
            conn=conn_deg,
            project_code="proj-a",
            intent_text="python helper",
            locomo_home="/tmp",
            embedding_vector=[0.1] * 1024,
            include_ontology=False,
        )
        self.assertEqual(rec_deg["skill_lifecycle_advice"]["action"], "update_needed")

        # 3. create_skill with project_code defaults is_global=False
        conn_c, cur_c = _mock_conn(fetchone_seq=[None, ("uuid-p", 1, "2027-01-02")])
        with patch.object(skills_service, "fetch_embedding_from_ollama", return_value=[0.01] * 1024):
            res_c = skills_service.create_skill(
                conn_c,
                {
                    "slug": "proj-only-skill",
                    "title": "Proj Only",
                    "content": "Private workflow",
                    "project_code": "proj-a",
                },
                actor="antigravity",
                locomo_home="/tmp",
            )
        self.assertFalse(res_c["is_global"])
        self.assertEqual(res_c["project_code"], "proj-a")

        # 4. GET /skills/{slug} blocks cross-project access for private skill
        conn_g, _ = _mock_conn(
            fetchone_seq=[(
                "id-p", "proj-only-skill", "Proj Only", "Desc", "general", "antigravity",
                1, [], "Body", 0, 0, "2027-01-02", "instructional", "any", {}, {}, False, "proj-a", True,
            )]
        )
        with patch.object(skills_router, "db_connection", return_value=conn_g):
            with self.assertRaises(HTTPException) as ctx:
                skills_router.api_get_skill_details("proj-only-skill", project_code="proj-b")
            self.assertEqual(ctx.exception.status_code, 403)

    def test_active_agent_native_capability_overlap_guard(self):
        conn, _ = _mock_conn(
            fetchall_seq=[
                [
                    ("id-1", "modern-web-guidance", "Modern Web", "Web best practices", "web",
                     "instructional", "any", 5, 0, "Use popover API", 0.90, True, None, ["web"]),
                ],
                [],
            ],
            fetchone_seq=[
                (
                    [{"slug": "modern-web-guidance", "name": "modern-web-guidance"}],
                    [{"name": "chrome-devtools-plugin", "enabled": True}],
                    [{"name": "locomo", "enabled": True}],
                )
            ],
        )
        rec = skills_brain.recommend_proactive_context(
            conn=conn,
            project_code="proj-a",
            intent_text="modern web popover",
            locomo_home="/tmp",
            embedding_vector=[0.1] * 1024,
            include_ontology=False,
            active_agent="antigravity",
        )
        self.assertTrue(rec["recommended_skills"][0]["native_overlap"])
        self.assertEqual(rec["native_capabilities_summary"]["interception_mode"], "augment_native")
        self.assertEqual(rec["native_capabilities_summary"]["overlapping_slugs"], ["modern-web-guidance"])
        self.assertIn("NATIVE_AGENT_OVERLAP (antigravity)", rec["proactive_prompt_block"])


if __name__ == "__main__":
    unittest.main()
