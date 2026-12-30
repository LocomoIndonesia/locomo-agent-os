#!/usr/bin/env python3
"""scripts/manage_principals.py — Portable CLI for Stage 3 Identity Management (Q1: FULL 6 Tables).

Reads DATABASE_URL and LOCOMO_ENV from environment (zero hardcoded paths/users/keys).
Examples:
  python3 scripts/manage_principals.py create --code agent:antigravity --type agent --trust 3
  python3 scripts/manage_principals.py issue-token --code agent:antigravity --label "local-dev"
  python3 scripts/manage_principals.py grant-project --code agent:antigravity --project locomo-factory --role worker
  python3 scripts/manage_principals.py bind --code agent:antigravity --project locomo-factory --cap tasks.claim --effect ALLOW
  python3 scripts/manage_principals.py revoke --ref lcm_dev_xxxx
  python3 scripts/manage_principals.py list
"""
from __future__ import annotations

import argparse
import json
import os
import sys

import psycopg2

API_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if API_DIR not in sys.path:
    sys.path.insert(0, API_DIR)

from core.principals import (  # noqa: E402
    bind_policy,
    create_principal,
    grant_project_membership,
    issue_credential,
    revoke_credential,
)


def _connect():
    db_url = os.getenv("DATABASE_URL", "").strip()
    if not db_url:
        raise SystemExit("ERROR: DATABASE_URL environment variable is required.")
    return psycopg2.connect(db_url)


def main():
    parser = argparse.ArgumentParser(description="Locomo Agent OS Stage 3 Identity CLI")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_create = sub.add_parser("create", help="Create or update a principal")
    p_create.add_argument("--code", required=True)
    p_create.add_argument("--type", dest="ptype", choices=["human", "agent", "service", "system"], default="agent")
    p_create.add_argument("--trust", type=int, choices=[1, 2, 3], default=2)

    p_issue = sub.add_parser("issue-token", help="Issue a new hashed credential (plaintext printed once)")
    p_issue.add_argument("--code", required=True)
    p_issue.add_argument("--label", default=None)
    p_issue.add_argument("--days", type=int, default=None)

    p_grant = sub.add_parser("grant-project", help="Grant project membership")
    p_grant.add_argument("--code", required=True)
    p_grant.add_argument("--project", required=True)
    p_grant.add_argument("--role", default="worker")
    p_grant.add_argument("--days", type=int, default=None)

    p_bind = sub.add_parser("bind", help="Bind capability policy to principal & project")
    p_bind.add_argument("--code", required=True)
    p_bind.add_argument("--project", required=True)
    p_bind.add_argument("--cap", required=True)
    p_bind.add_argument("--effect", choices=["ALLOW", "DENY", "REQUIRE_HITL"], default="ALLOW")

    p_rev = sub.add_parser("revoke", help="Revoke credential by credential_id or key_prefix")
    p_rev.add_argument("--ref", required=True)

    sub.add_parser("list", help="List principals and active credential prefixes")

    args = parser.parse_args()
    conn = _connect()
    try:
        if args.cmd == "create":
            print(json.dumps(create_principal(conn, args.code, args.ptype, args.trust), indent=2))
        elif args.cmd == "issue-token":
            print(json.dumps(issue_credential(conn, args.code, args.label, args.days), indent=2))
        elif args.cmd == "grant-project":
            print(json.dumps(grant_project_membership(conn, args.code, args.project, args.role, expires_in_days=args.days), indent=2))
        elif args.cmd == "bind":
            print(json.dumps(bind_policy(conn, args.code, args.project, args.cap, args.effect), indent=2))
        elif args.cmd == "revoke":
            print(json.dumps({"revoked_count": revoke_credential(conn, args.ref)}, indent=2))
        elif args.cmd == "list":
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT p.principal_code, p.principal_type, p.trust_level, p.status,
                           COALESCE(array_agg(c.key_prefix) FILTER (WHERE c.revoked_at IS NULL), '{}')
                    FROM principals p
                    LEFT JOIN credentials c ON c.principal_id = p.principal_id
                    GROUP BY p.principal_id
                    ORDER BY p.principal_code;
                    """
                )
                rows = [
                    {
                        "principal_code": r[0],
                        "principal_type": r[1],
                        "trust_level": r[2],
                        "status": r[3],
                        "active_key_prefixes": list(r[4] or []),
                    }
                    for r in cur.fetchall()
                ]
            print(json.dumps({"principals": rows}, indent=2))
    finally:
        conn.close()


if __name__ == "__main__":
    main()
