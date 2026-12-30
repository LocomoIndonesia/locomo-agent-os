"""Stage 2 (Stage 3 Identity Trust Boundary — Q1 FULL 6 Tables) unit & PG integration tests."""
import asyncio
import os
import sys
import unittest
from types import SimpleNamespace
from unittest.mock import patch

API_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if API_DIR not in sys.path:
    sys.path.insert(0, API_DIR)

from core import auth as core_auth  # noqa: E402
from core import principals as core_principals  # noqa: E402


class TestStage2IdentityUnit(unittest.TestCase):
    def test_generate_token_env_prefix_and_sha256_hash(self):
        with patch.dict(os.environ, {"LOCOMO_ENV": "development"}, clear=False):
            tok, prefix, digest = core_principals.generate_token()
            self.assertTrue(tok.startswith("lcm_dev_"))
            self.assertEqual(prefix, tok[:16])
            self.assertEqual(len(digest), 64)
            self.assertNotEqual(tok, digest)

        with patch.dict(os.environ, {"LOCOMO_ENV": "production"}, clear=False):
            tok_live, _, _ = core_principals.generate_token()
            self.assertTrue(tok_live.startswith("lcm_live_"))

    def test_middleware_rejects_invalid_principal_token_even_in_dev(self):
        async def ok_next(_req):
            return SimpleNamespace(status_code=200)

        with patch.dict(os.environ, {"LOCOMO_ENV": "development", "COGNITIVE_API_KEY": ""}, clear=False):
            with patch.object(core_auth, "resolve_request_principal", return_value=None):
                req = SimpleNamespace(
                    url=SimpleNamespace(path="/tasks/claim-next"),
                    headers={"authorization": "Bearer lcm_dev_invalid_token_xyz"},
                    state=SimpleNamespace(),
                )
                res = asyncio.run(core_auth.optional_api_key_middleware(req, ok_next))
                self.assertEqual(res.status_code, 401)

    def test_middleware_attaches_valid_principal_to_request_state(self):
        async def ok_next(_req):
            return SimpleNamespace(status_code=200)

        fake_principal = {
            "principal_code": "agent:antigravity",
            "principal_type": "agent",
            "trust_level": 3,
            "memberships": {"locomo-factory": "worker"},
        }
        with patch.dict(os.environ, {"LOCOMO_ENV": "production", "COGNITIVE_API_KEY": "unused"}, clear=False):
            with patch.object(core_auth, "resolve_request_principal", return_value=fake_principal):
                req = SimpleNamespace(
                    url=SimpleNamespace(path="/tasks/claim-next"),
                    headers={"authorization": "Bearer lcm_live_valid_token_abc"},
                    state=SimpleNamespace(),
                )
                res = asyncio.run(core_auth.optional_api_key_middleware(req, ok_next))
                self.assertEqual(res.status_code, 200)
                self.assertEqual(req.state.principal["principal_code"], "agent:antigravity")


class TestStage2IdentityPostgresIntegration(unittest.TestCase):
    def test_full_six_table_lifecycle_and_zero_plaintext(self):
        db_url = os.getenv("DATABASE_URL", "")
        if not db_url:
            self.skipTest("DATABASE_URL not set; skipping PG integration test.")
        import psycopg2

        p_code = "_test_stage2_agent:antigravity"
        proj = "_test_stage2_proj"
        conn = psycopg2.connect(db_url)
        try:
            # 1. Create principal
            p = core_principals.create_principal(conn, p_code, principal_type="agent", trust_level=3)
            self.assertEqual(p["principal_code"], p_code)

            # 2. Issue credential -> plaintext token returned once, NEVER stored in DB
            issued = core_principals.issue_credential(conn, p_code, label="stage2-test", expires_in_days=1)
            tok = issued["token"]
            self.assertTrue(core_principals.is_principal_token(tok))
            with conn.cursor() as cur:
                cur.execute("SELECT key_prefix, key_hash FROM credentials WHERE credential_id = %s;", (issued["credential_id"],))
                prefix, stored_hash = cur.fetchone()
            self.assertEqual(prefix, tok[:16])
            self.assertEqual(stored_hash, core_principals.hash_token(tok))
            self.assertNotIn(tok, stored_hash)

            # 3. Grant project membership + bind policy capability
            core_principals.grant_project_membership(conn, p_code, proj, role="worker")
            core_principals.bind_policy(conn, p_code, proj, "tasks.claim", effect="ALLOW")
            core_principals.bind_policy(conn, p_code, proj, "registry.invoke", effect="REQUIRE_HITL")

            # 4. Resolve principal by token
            resolved = core_principals.resolve_principal_by_token(tok, conn=conn)
            self.assertIsNotNone(resolved)
            self.assertEqual(resolved["principal_code"], p_code)
            self.assertEqual(resolved["memberships"].get(proj), "worker")
            effects = {b["capability_code"]: b["effect"] for b in resolved["policy_bindings"] if b["project_code"] == proj}
            self.assertEqual(effects["tasks.claim"], "ALLOW")
            self.assertEqual(effects["registry.invoke"], "REQUIRE_HITL")

            # 5. Revoke credential -> resolve MUST return None
            revoked = core_principals.revoke_credential(conn, issued["key_prefix"])
            self.assertEqual(revoked, 1)
            self.assertIsNone(core_principals.resolve_principal_by_token(tok, conn=conn))
        finally:
            with conn.cursor() as cur:
                cur.execute("DELETE FROM principals WHERE principal_code = %s;", (p_code,))
            conn.commit()
            conn.close()


if __name__ == "__main__":
    unittest.main()
