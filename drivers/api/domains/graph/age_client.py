"""domains/graph/age_client.py — Safe, pooled, parameterized Apache AGE client.

Best practices enforced:
  - Uses `SET LOCAL search_path` & `SET LOCAL statement_timeout` inside a transaction
    so pooled connections returned to `ThreadedConnectionPool` are never polluted.
  - All Cypher parameters are passed via `%s::agtype` (`json.dumps(params)`),
    never via string interpolation (anti-Cypher-injection).
"""
from __future__ import annotations

from contextlib import contextmanager
import json
import logging
import re
from typing import Any, Dict, List, Optional, Sequence, Tuple
import uuid

logger = logging.getLogger(__name__)

GRAPH_NAME = "locomo_kg"
_AGTYPE_SUFFIX_RE = re.compile(r"::(vertex|edge|path|numeric|integer|float|bool)\s*$")
_GRAPH_NAME_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]{0,63}$")


def is_age_available(conn) -> bool:
    """Return True if the `age` extension is installed in the connected database."""
    if conn is None:
        return False
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT EXISTS(SELECT 1 FROM pg_extension WHERE extname = 'age');")
            row = cur.fetchone()
            return bool(row and row[0])
    except Exception as exc:
        logger.debug("is_age_available check failed: %s", exc)
        try:
            conn.rollback()
        except Exception:
            pass
        return False


@contextmanager
def age_session(conn, timeout_ms: int = 3000):
    """Prepare a transaction-local Apache AGE session without polluting pooled connections."""
    safe_timeout = max(250, min(int(timeout_ms), 15000))
    with conn.cursor() as cur:
        cur.execute("LOAD 'age';")
        cur.execute("SET LOCAL search_path = ag_catalog, \"$user\", public;")
        cur.execute(f"SET LOCAL statement_timeout = '{safe_timeout}ms';")
    yield conn


def parse_agtype(raw: Any) -> Any:
    """Convert an Apache AGE `agtype` scalar/vertex/edge/path value to plain Python data."""
    if raw is None or isinstance(raw, (dict, list, int, float, bool)):
        return raw
    text = str(raw).strip()
    if not text:
        return None
    cleaned = _AGTYPE_SUFFIX_RE.sub("", text).strip()
    try:
        return json.loads(cleaned)
    except Exception:
        return cleaned


def execute_cypher(
    conn,
    cypher_query: str,
    params: Optional[Dict[str, Any]] = None,
    columns: Sequence[Tuple[str, str]] = (("v", "agtype"),),
    graph_name: str = GRAPH_NAME,
) -> List[Dict[str, Any]]:
    """Execute a parameterized openCypher query via server-side PREPARE/EXECUTE ($1::agtype).

    Apache AGE requires the 3rd argument of `ag_catalog.cypher(...)` to be a PostgreSQL
    server-side `$1` parameter rather than a client-interpolated literal.
    """
    if not _GRAPH_NAME_RE.fullmatch(graph_name):
        raise ValueError(f"Invalid AGE graph name: {graph_name!r}")
    if "$$" in cypher_query:
        raise ValueError("Cypher query must not contain '$$' delimiter.")

    col_defs = ", ".join(f"{name} {ctype}" for name, ctype in columns)
    col_names = [name for name, _ in columns]
    stmt_name = f"_age_{uuid.uuid4().hex[:12]}"
    param_json = json.dumps(params or {}, ensure_ascii=False)

    prepare_sql = (
        f"PREPARE {stmt_name} (ag_catalog.agtype) AS "
        f"SELECT {', '.join(col_names)} "
        f"FROM ag_catalog.cypher('{graph_name}', $$ {cypher_query} $$, $1) AS ({col_defs});"
    )

    with conn.cursor() as cur:
        cur.execute(prepare_sql)
        try:
            cur.execute(f"EXECUTE {stmt_name} (%s::ag_catalog.agtype);", (param_json,))
            rows = cur.fetchall()
        finally:
            try:
                cur.execute(f"DEALLOCATE {stmt_name};")
            except Exception:
                pass

    results: List[Dict[str, Any]] = []
    for row in rows:
        item = {}
        for idx, name in enumerate(col_names):
            item[name] = parse_agtype(row[idx])
        results.append(item)
    return results
