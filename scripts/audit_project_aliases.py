#!/usr/bin/env python3
"""Read-only auditor for fragmented project_code aliases (case / separator variants).

Usage:
    DATABASE_URL=postgresql://... python3 scripts/audit_project_aliases.py
"""
from collections import defaultdict
import json
import os
import re
import sys


def canonical_alias_key(code: str) -> str:
    """Normalize case and separators (., _, -, spaces) to spot duplicate project namespaces."""
    return re.sub(r"[^a-z0-9]+", "", (code or "").lower())


def find_alias_groups(counts: list[tuple[str, int]]) -> list[dict]:
    """Group (project_code, row_count) pairs that normalize to the same canonical key."""
    buckets: dict[str, list[dict]] = defaultdict(list)
    for code, row_count in counts:
        key = canonical_alias_key(code)
        if not key:
            continue
        buckets[key].append({"project_code": code, "rows": int(row_count)})

    groups = []
    for key, members in sorted(buckets.items()):
        if len(members) < 2:
            continue
        members.sort(key=lambda m: (-m["rows"], m["project_code"]))
        groups.append({
            "canonical_key": key,
            "suggested_canonical": members[0]["project_code"],
            "total_rows": sum(m["rows"] for m in members),
            "members": members,
        })
    groups.sort(key=lambda g: -g["total_rows"])
    return groups


def main() -> int:
    db_url = os.getenv("DATABASE_URL")
    if not db_url:
        print("ERROR: DATABASE_URL is required (read-only audit).", file=sys.stderr)
        return 1
    import psycopg2

    conn = psycopg2.connect(db_url)
    try:
        cur = conn.cursor()
        try:
            cur.execute("""
                SELECT project_code, COUNT(*)
                FROM cognitive_memories
                GROUP BY project_code;
            """)
            counts = [(r[0], r[1]) for r in cur.fetchall() if r[0]]
        finally:
            cur.close()
    finally:
        conn.close()

    groups = find_alias_groups(counts)
    print(json.dumps({"alias_groups_count": len(groups), "groups": groups}, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
