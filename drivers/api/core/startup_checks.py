"""core/startup_checks.py — Startup Schema Invariant Verification (AD-015) & Opt-In Legacy DDL."""
from __future__ import annotations

import logging
import os

from core.config import settings

logger = logging.getLogger(__name__)


def verify_embedding_v2_dimension(conn) -> None:
    """Read-only guard asserting canonical embedding_v2 VECTOR(1024) dimension (AD-015)."""
    emb_col = settings.EMBEDDING_COLUMN
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT a.atttypmod
            FROM pg_attribute a
            JOIN pg_class c ON c.oid = a.attrelid
            JOIN pg_namespace n ON n.oid = c.relnamespace
            WHERE n.nspname = 'public'
              AND c.relname = 'cognitive_memories'
              AND c.relkind = 'r'
              AND a.attname = %s;
            """,
            (emb_col,),
        )
        row = cur.fetchone()
    if row and row[0] > 0 and row[0] != settings.EMBEDDING_DIM:
        raise RuntimeError(
            f"Kolom {emb_col} berdimensi {row[0]}, standar {settings.EMBEDDING_DIM}. Migrasi diperlukan."
        )


def run_legacy_startup_ddl_if_enabled(conn, api_dir: str) -> None:
    """Run legacy idempotent DDL only when explicitly opted in (disabled by default in production)."""
    default_flag = "0" if settings.LOCOMO_ENV == "production" else "1"
    enabled = os.getenv("LOCOMO_AUTO_MIGRATE_ON_STARTUP", default_flag).strip().lower() in {
        "1", "true", "yes", "on"
    }
    if not enabled:
        return

    with conn.cursor() as cur:
        for col_def in (
            "ADD COLUMN IF NOT EXISTS wsl_path      TEXT",
            "ADD COLUMN IF NOT EXISTS windows_path  TEXT",
            "ADD COLUMN IF NOT EXISTS api_key_hash  TEXT",
            "ADD COLUMN IF NOT EXISTS tech_stack    JSONB",
            "ADD COLUMN IF NOT EXISTS last_agent    VARCHAR(100)",
            "ADD COLUMN IF NOT EXISTS last_agent_at TIMESTAMP",
            "DROP COLUMN IF EXISTS project_path",
        ):
            try:
                cur.execute(f"ALTER TABLE os_projects {col_def};")
            except Exception as exc:
                logger.debug("startup ALTER os_projects skipped: %s", exc)
    conn.commit()

    task_sql_path = os.path.join(api_dir, "task_registry.sql")
    if os.path.exists(task_sql_path):
        with open(task_sql_path, encoding="utf-8") as migration:
            with conn.cursor() as migration_cursor:
                migration_cursor.execute(migration.read())
        conn.commit()
