#!/usr/bin/env python3
"""Idempotent backfill of PostgreSQL `cortex_state` from `<LOCOMO_HOME>/docs/*/cortex.json`.

Usage (inside gateway container):
    python3 /workspace/locomo-factory/locomo.agent-project/scripts/backfill_cortex_state.py
    # or with explicit LOCOMO_HOME / DATABASE_URL env vars
"""
import json
import os
from pathlib import Path
import sys

import psycopg2
from psycopg2.extras import Json


def backfill(locomo_home: str, db_url: str) -> dict:
    docs_dir = Path(locomo_home) / "docs"
    if not docs_dir.exists():
        return {"scanned": 0, "synced": 0, "skipped_unregistered": 0, "errors": 0}

    conn = psycopg2.connect(db_url)
    scanned = 0
    synced = 0
    skipped = 0
    errors = 0
    try:
        cur = conn.cursor()
        try:
            cur.execute("SELECT project_code FROM os_projects;")
            known_projects = {r[0] for r in cur.fetchall()}

            for cortex_file in sorted(docs_dir.glob("*/cortex.json")):
                project_code = cortex_file.parent.name
                scanned += 1
                if project_code not in known_projects:
                    skipped += 1
                    continue
                try:
                    with open(cortex_file, "r", encoding="utf-8") as f:
                        state = json.load(f)
                    cur.execute("""
                        INSERT INTO cortex_state (
                            project_code, version, current_phase, status,
                            active_tasks, tech_stack, last_agent, last_agent_at, last_updated
                        )
                        VALUES (%s, %s, %s, %s, %s, %s, %s, COALESCE(%s::timestamptz, NOW()), COALESCE(%s::timestamptz, NOW()))
                        ON CONFLICT (project_code) DO UPDATE SET
                            version       = EXCLUDED.version,
                            current_phase = EXCLUDED.current_phase,
                            status        = EXCLUDED.status,
                            active_tasks  = EXCLUDED.active_tasks,
                            tech_stack    = COALESCE(EXCLUDED.tech_stack, cortex_state.tech_stack),
                            last_agent    = COALESCE(EXCLUDED.last_agent, cortex_state.last_agent),
                            last_agent_at = COALESCE(EXCLUDED.last_agent_at, cortex_state.last_agent_at),
                            last_updated  = EXCLUDED.last_updated;
                    """, (
                        project_code,
                        str(state.get("version", "12.5")),
                        str(state.get("current_phase", "TRIAGE")).upper(),
                        str(state.get("status", "IDLE")).upper(),
                        Json(state.get("active_tasks") or []),
                        Json(state.get("tech_stack") or {}),
                        state.get("last_agent"),
                        state.get("last_agent_at"),
                        state.get("last_updated"),
                    ))
                    synced += 1
                except Exception as exc:
                    conn.rollback()
                    errors += 1
                    print(f"[backfill_cortex_state] WARN {project_code}: {exc}", file=sys.stderr)
            conn.commit()
        finally:
            cur.close()
    finally:
        conn.close()

    return {
        "scanned": scanned,
        "synced": synced,
        "skipped_unregistered": skipped,
        "errors": errors,
    }


if __name__ == "__main__":
    home = os.getenv("LOCOMO_HOME", str(Path.home() / ".locomo.agent"))
    db_url = os.getenv("DATABASE_URL")
    if not db_url:
        print("ERROR: DATABASE_URL environment variable is required.", file=sys.stderr)
        sys.exit(1)
    summary = backfill(home, db_url)
    print(json.dumps(summary, indent=2))
