"""Unit tests for Wave 3 (P2) WikiSkills Hygiene, AD-015 Fail-Explicit, and Reliability Ranking."""
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import MagicMock, patch

API_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
REPO_ROOT = os.path.abspath(os.path.join(API_DIR, "..", ".."))
if API_DIR not in sys.path:
    sys.path.insert(0, API_DIR)

from domains.skills import service as skills_service  # noqa: E402


class TestP2SkillsHygiene(unittest.TestCase):
    def test_no_zero_vector_placeholder_in_skills_service(self):
        src = Path(skills_service.__file__).read_text(encoding="utf-8")
        self.assertNotIn("array_fill(0::real, ARRAY[1536])", src)

    def test_ingest_records_error_when_embedding_fails(self):
        with tempfile.TemporaryDirectory() as tmp:
            skill_dir = Path(tmp) / "demo-skill"
            skill_dir.mkdir()
            (skill_dir / "SKILL.md").write_text(
                "---\nname: demo-skill\ndescription: Demo\n---\n# Demo Skill\nBody content.\n",
                encoding="utf-8",
            )
            fake_conn = MagicMock()
            fake_cur = MagicMock()
            fake_conn.cursor.return_value = fake_cur
            fake_cur.fetchone.side_effect = [None, ("skill-uuid-1",)]

            with patch.object(skills_service.psycopg2, "connect", return_value=fake_conn):
                with patch.object(skills_service, "fetch_embedding_from_ollama", return_value=None):
                    res = skills_service.ingest_skills_from_library(tmp, db_url="postgresql://mock")

            self.assertEqual(res["status"], "partial_success")
            self.assertEqual(res["ingested"], 0)
            self.assertEqual(len(res["errors"]), 1)
            self.assertIn("embedding_v2", res["errors"][0])
            fake_conn.rollback.assert_called()

    def test_skills_router_uses_embedding_v2_and_reliability_ranking(self):
        router_path = Path(API_DIR) / "domains" / "skills" / "router.py"
        src = router_path.read_text(encoding="utf-8")
        self.assertIn("wse.embedding_v2 IS NOT NULL THEN TRUE ELSE FALSE END as is_embedded", src)
        self.assertIn("rank_score", src)
        self.assertIn("reliability", src)

    @unittest.skipUnless(os.path.exists(os.path.join(REPO_ROOT, "skills.json")), "skills.json not mounted inside container")
    def test_skills_json_bumped_to_v12_5(self):
        manifest = json.loads((Path(REPO_ROOT) / "skills.json").read_text(encoding="utf-8"))
        self.assertEqual(manifest["version"], "12.5.0")


if __name__ == "__main__":
    unittest.main()
