"""Wave C tests: Lightweight Operational Ontology, Pluggable Packs & Context Compiler enrichment (Q9)."""
import os
import sys
import tempfile
import unittest
from pathlib import Path

API_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if API_DIR not in sys.path:
    sys.path.insert(0, API_DIR)

from domains.cortex.router import _enrich_bundle_with_ontology  # noqa: E402
from kernel.ontology import load_ontology_packs, resolve_entities_in_text, resolve_entity  # noqa: E402
from kernel.packs import check_diff_scope, check_static_rules, load_all_packs  # noqa: E402


class TestWaveCOntologyAndPacks(unittest.TestCase):
    def test_core_packs_load_cleanly_without_conflicts(self):
        packs = load_all_packs(project_code="locomo-factory")
        self.assertGreaterEqual(len(packs["ontology"]), 1)
        self.assertGreaterEqual(len(packs["workflows"]), 1)
        self.assertGreaterEqual(len(packs["verifiers"]), 1)
        ent = resolve_entity(packs["ontology"], "file_lease")
        self.assertIsNotNone(ent)
        self.assertEqual(ent.name, "FileLock")
        self.assertEqual(ent.source_of_truth, "db:file_locks")

    def test_alias_resolution_for_business_domain_pack(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "billing.yaml"
            p.write_text(
                """
apiVersion: locomo.ontology/v1
kind: OntologyPack
metadata:
  name: billing-demo
  project_code: fintech-core
entities:
  - name: BillingEntity
    aliases: ["client", "account"]
    source_of_truth: "service:billing-api"
    invariants:
      - id: billing_single_writer
        rule: "Mutate only via BillingService"
        severity: HARD
    allowed_actions:
      - action: "billing.read"
        capability: "billing.read"
""",
                encoding="utf-8",
            )
            packs = load_ontology_packs([Path(tmp)], project_code="fintech-core")
            hits = resolve_entities_in_text(packs, "Update tax profile for client account")
            self.assertEqual(len(hits), 1)
            self.assertEqual(hits[0]["name"], "BillingEntity")
            self.assertEqual(hits[0]["matched_aliases"], ["account", "client"])
            self.assertEqual(hits[0]["source_of_truth"], "service:billing-api")
            self.assertEqual(hits[0]["hard_invariants"], ["billing_single_writer"])

    def test_alias_conflict_fails_explicitly(self):
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "conflict.yaml").write_text(
                """
apiVersion: locomo.ontology/v1
kind: OntologyPack
metadata:
  name: conflict-demo
entities:
  - name: Customer
    aliases: ["account"]
    source_of_truth: "service:crm"
  - name: BillingEntity
    aliases: ["account"]
    source_of_truth: "service:billing"
""",
                encoding="utf-8",
            )
            with self.assertRaises(ValueError) as ctx:
                load_ontology_packs([Path(tmp)])
            self.assertIn("alias conflict", str(ctx.exception).lower())

    def test_verifier_diff_scope_and_static_rule(self):
        scope_ok = check_diff_scope(["src/auth/service.py"], ["src/auth/**"])
        self.assertTrue(scope_ok["passed"])
        scope_bad = check_diff_scope(["src/auth/service.py", "db/schema.sql"], ["src/auth/**"])
        self.assertFalse(scope_bad["passed"])
        self.assertEqual(scope_bad["violations"], ["db/schema.sql"])

        packs = load_all_packs()
        gates = packs["verifiers"][0].gates
        with tempfile.TemporaryDirectory() as tmp:
            rdir = Path(tmp) / "domains" / "demo"
            rdir.mkdir(parents=True)
            (rdir / "router.py").write_text("cur.execute('SELECT 1')\n", encoding="utf-8")
            findings = check_static_rules(Path(tmp), gates)
            self.assertEqual(len(findings), 1)
            self.assertEqual(findings[0]["gate_id"], "no_sql_in_router")
            self.assertFalse(findings[0]["passed"])
            self.assertEqual(findings[0]["matched_files"], ["domains/demo/router.py"])

    def test_context_compiler_additive_enrichment_preserves_existing_keys(self):
        base = {
            "status": "success",
            "project_code": "locomo-factory",
            "active_phase": "SYNC",
            "active_tasks": [{"label": "Fix file_lease contention on task_id"}],
        }
        out = _enrich_bundle_with_ontology(base, "locomo-factory", "embedding rag check")
        self.assertEqual(out["status"], "success")
        self.assertEqual(out["active_phase"], "SYNC")
        self.assertEqual(out["mcp_profile"], "core")
        self.assertEqual(out["active_workflow"], "feature-sdlc-standard")
        self.assertIn("unit_tests", out["required_gates"])
        names = {e["name"] for e in out["canonical_entities"]}
        self.assertIn("FileLock", names)
        self.assertIn("Task", names)
        self.assertIn("Memory", names)


if __name__ == "__main__":
    unittest.main()
