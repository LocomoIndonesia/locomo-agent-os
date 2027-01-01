"""domains/cortex/hierarchy.py — Multi-workspace & multi-project hierarchy service.

Follows established `locomo.agent` `os_projects` model without introducing parallel tables:
  - `project_role`: 'standalone' | 'workspace' | 'subproject'
  - `parent_project_code`: parent workspace code for subprojects (FK -> os_projects.project_code)
  - `workspace_root`: normalized absolute root path shared by workspace & subprojects
  - `context_boundary`: zero-bleed boundary JSONB (cross_project_read / cross_project_write = False default)
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Dict, List, Optional

from fastapi import HTTPException

from domains.cortex.service import validate_project_code

VALID_PROJECT_ROLES = frozenset({"standalone", "workspace", "subproject"})
MAX_DB_PROJECT_CODE_LEN = 50
MAX_HIERARCHY_DEPTH = 8
DEFAULT_CONTEXT_BOUNDARY: Dict[str, Any] = {
    "cross_project_read": False,
    "cross_project_write": False,
}


@dataclass(frozen=True)
class HierarchySpec:
    project_code: str
    parent_project_code: Optional[str]
    project_role: Optional[str]  # None means "preserve existing role on UPDATE, infer on INSERT"
    workspace_root: Optional[str]

    def insert_role(self) -> str:
        """Role value used ONLY when inserting a brand-new `os_projects` row."""
        if self.project_role is not None:
            return self.project_role
        return "subproject" if self.parent_project_code else "standalone"


@dataclass(frozen=True)
class ResolvedHierarchyUpdate:
    exists: bool
    effective_role: str
    effective_parent: Optional[str]
    role_changed_or_explicit: bool


def resolve_role_parent_update(conn, spec: HierarchySpec) -> ResolvedHierarchyUpdate:
    """Resolve the post-update `(role, parent)` pair against the existing DB row.

    Prevents PostgreSQL `chk_os_projects_role_parent_consistency` violations (500)
    when callers pass only one of `project_role` or `parent_project_code`.
    """
    with conn.cursor() as cur:
        cur.execute(
            "SELECT COALESCE(project_role, 'standalone'), parent_project_code FROM os_projects WHERE project_code = %s;",
            (spec.project_code,),
        )
        row = cur.fetchone()

    if not row:
        return ResolvedHierarchyUpdate(
            exists=False,
            effective_role=spec.insert_role(),
            effective_parent=spec.parent_project_code,
            role_changed_or_explicit=True,
        )

    existing_role = str(row[0] or "standalone").strip().lower()
    existing_parent = row[1]

    if spec.project_role in ("workspace", "standalone"):
        return ResolvedHierarchyUpdate(
            exists=True,
            effective_role=spec.project_role,
            effective_parent=None,
            role_changed_or_explicit=True,
        )
    if spec.project_role == "subproject":
        return ResolvedHierarchyUpdate(
            exists=True,
            effective_role="subproject",
            effective_parent=spec.parent_project_code,
            role_changed_or_explicit=True,
        )

    # spec.project_role is None (omitted)
    if spec.parent_project_code is not None:
        if existing_role == "workspace":
            raise HTTPException(
                status_code=422,
                detail=(
                    f"'{spec.project_code}' saat ini berstatus 'workspace'; "
                    "kirim project_role='subproject' secara eksplisit jika ingin mengubahnya."
                ),
            )
        return ResolvedHierarchyUpdate(
            exists=True,
            effective_role="subproject",
            effective_parent=spec.parent_project_code,
            role_changed_or_explicit=True,
        )

    return ResolvedHierarchyUpdate(
        exists=True,
        effective_role=existing_role,
        effective_parent=existing_parent,
        role_changed_or_explicit=False,
    )


def normalize_workspace_root(path: Optional[str]) -> Optional[str]:
    """Trim whitespace and trailing slashes while preserving drive roots like `C:\\` or `/`."""
    if path is None:
        return None
    cleaned = path.strip()
    if not cleaned:
        return None
    if cleaned in ("/", "\\"):
        return cleaned
    if len(cleaned) == 3 and cleaned[1] == ":" and cleaned[2] in ("/", "\\"):
        return cleaned
    return cleaned.rstrip("/\\") or cleaned


def validate_db_project_code(project_code: str) -> str:
    """Validate project_code against both path-safety allowlist and DB VARCHAR(50) limit."""
    safe = validate_project_code(project_code, allow_global=False)
    if len(safe) > MAX_DB_PROJECT_CODE_LEN:
        raise HTTPException(
            status_code=400,
            detail=f"project_code melebihi batas kolom database ({MAX_DB_PROJECT_CODE_LEN} karakter).",
        )
    return safe


def validate_hierarchy_fields(
    project_code: str,
    parent_project_code: Optional[str],
    project_role: Optional[str],
    workspace_root: Optional[str],
) -> HierarchySpec:
    """Validate role, parent, and workspace_root consistency without mutating omitted roles."""
    safe_code = validate_db_project_code(project_code)

    safe_parent: Optional[str] = None
    if parent_project_code is not None and parent_project_code.strip():
        safe_parent = validate_db_project_code(parent_project_code.strip())
        if safe_parent == safe_code:
            raise HTTPException(
                status_code=422,
                detail="parent_project_code tidak boleh merujuk ke project_code itu sendiri.",
            )

    safe_role: Optional[str] = None
    if project_role is not None and project_role.strip():
        candidate = project_role.strip().lower()
        if candidate not in VALID_PROJECT_ROLES:
            raise HTTPException(
                status_code=422,
                detail=(
                    f"project_role tidak valid: '{project_role}'. "
                    f"Harus salah satu dari: {sorted(VALID_PROJECT_ROLES)}"
                ),
            )
        safe_role = candidate

    if safe_role == "workspace" and safe_parent is not None:
        raise HTTPException(
            status_code=422,
            detail="project_role='workspace' tidak boleh memiliki parent_project_code.",
        )
    if safe_role == "standalone" and safe_parent is not None:
        raise HTTPException(
            status_code=422,
            detail="project_role='standalone' tidak boleh memiliki parent_project_code (gunakan 'subproject').",
        )
    if safe_role == "subproject" and safe_parent is None:
        raise HTTPException(
            status_code=422,
            detail="project_role='subproject' wajib menyertakan parent_project_code.",
        )

    return HierarchySpec(
        project_code=safe_code,
        parent_project_code=safe_parent,
        project_role=safe_role,
        workspace_root=normalize_workspace_root(workspace_root),
    )


def ensure_valid_parent_and_no_cycle(
    conn,
    project_code: str,
    parent_project_code: Optional[str],
) -> Optional[Dict[str, Any]]:
    """Verify parent exists, is a valid workspace anchor, and introduces no cycle.

    Uses a cycle-safe PostgreSQL recursive CTE to detect ancestry loops even if
    existing data had deeper chains.
    """
    if not parent_project_code:
        return None

    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT project_code, project_role, parent_project_code, workspace_root
            FROM os_projects
            WHERE project_code = %s;
            """,
            (parent_project_code,),
        )
        parent = cur.fetchone()
        if not parent:
            raise HTTPException(
                status_code=404,
                detail=f"parent_project_code '{parent_project_code}' tidak ditemukan di os_projects.",
            )
        parent_role = (parent[1] or "standalone").strip().lower()
        if parent_role == "standalone":
            raise HTTPException(
                status_code=422,
                detail=(
                    f"parent_project_code '{parent_project_code}' berstatus 'standalone'; "
                    "ubah menjadi 'workspace' terlebih dahulu."
                ),
            )

        # Cycle & depth check walking upwards from parent_project_code
        cur.execute(
            """
            WITH RECURSIVE ancestors AS (
                SELECT project_code, parent_project_code, 1 AS depth,
                       ARRAY[project_code]::text[] AS visited
                FROM os_projects
                WHERE project_code = %s

                UNION ALL

                SELECT p.project_code, p.parent_project_code, a.depth + 1,
                       a.visited || p.project_code::text
                FROM os_projects p
                JOIN ancestors a ON p.project_code = a.parent_project_code
                WHERE NOT (p.project_code::text = ANY(a.visited))
                  AND a.depth < %s
            )
            SELECT project_code, depth FROM ancestors WHERE project_code = %s LIMIT 1;
            """,
            (parent_project_code, MAX_HIERARCHY_DEPTH, project_code),
        )
        cycle = cur.fetchone()
        if cycle:
            raise HTTPException(
                status_code=409,
                detail=(
                    f"Relasi hierarchy ditolak: '{project_code}' -> '{parent_project_code}' "
                    "menciptakan siklus parent-child."
                ),
            )

    return {
        "project_code": parent[0],
        "project_role": parent[1],
        "parent_project_code": parent[2],
        "workspace_root": parent[3],
    }


def ensure_can_change_role(
    conn,
    project_code: str,
    target_role: Optional[str],
) -> None:
    """Prevent demoting a workspace that still owns subprojects (orphan prevention)."""
    if not target_role or target_role == "workspace":
        return
    with conn.cursor() as cur:
        cur.execute(
            "SELECT COUNT(*) FROM os_projects WHERE parent_project_code = %s;",
            (project_code,),
        )
        row = cur.fetchone()
        child_count = int((row[0] if row else 0) or 0)
    if child_count > 0:
        raise HTTPException(
            status_code=409,
            detail=(
                f"Tidak dapat mengubah project_role '{project_code}' menjadi '{target_role}' "
                f"karena masih memiliki {child_count} subproject aktif."
            ),
        )


def fetch_hierarchy_summary(conn, project_code: str) -> Optional[Dict[str, Any]]:
    """Return normalized hierarchy metadata + subproject/sibling counts for one project."""
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT
                p.project_code,
                p.project_name,
                COALESCE(p.project_role, 'standalone') AS project_role,
                p.parent_project_code,
                COALESCE(p.workspace_root, parent.workspace_root) AS effective_workspace_root,
                p.workspace_root,
                COALESCE(p.context_boundary, '{}'::jsonb) AS context_boundary,
                (
                    SELECT COUNT(*)
                    FROM os_projects c
                    WHERE c.parent_project_code = p.project_code
                ) AS subproject_count
            FROM os_projects p
            LEFT JOIN os_projects parent ON parent.project_code = p.parent_project_code
            WHERE p.project_code = %s;
            """,
            (project_code,),
        )
        row = cur.fetchone()
    if not row:
        return None
    return {
        "project_code": row[0],
        "project_name": row[1],
        "project_role": row[2],
        "parent_project_code": row[3],
        "workspace_root": row[5] or row[4],
        "effective_workspace_root": row[4],
        "context_boundary": row[6] or {},
        "subproject_count": int(row[7] or 0),
        "identity_source": "os_projects",
    }


def list_workspaces(conn) -> Dict[str, Any]:
    """List all registered workspaces with subproject counts plus standalone summary."""
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT
                w.project_code,
                w.project_name,
                w.workspace_root,
                w.wsl_path,
                w.windows_path,
                w.last_agent,
                w.last_agent_at,
                COALESCE(cnt.subproject_count, 0) AS subproject_count
            FROM os_projects w
            LEFT JOIN (
                SELECT parent_project_code, COUNT(*) AS subproject_count
                FROM os_projects
                WHERE parent_project_code IS NOT NULL
                GROUP BY parent_project_code
            ) cnt ON cnt.parent_project_code = w.project_code
            WHERE w.project_role = 'workspace'
            ORDER BY w.project_code;
            """
        )
        ws_rows = cur.fetchall()

        cur.execute(
            "SELECT COUNT(*) FROM os_projects WHERE COALESCE(project_role, 'standalone') = 'standalone';"
        )
        standalone_count = int((cur.fetchone() or [0])[0] or 0)

    workspaces: List[Dict[str, Any]] = [
        {
            "project_code": r[0],
            "project_name": r[1],
            "workspace_root": r[2],
            "wsl_path": r[3],
            "windows_path": r[4],
            "last_agent": r[5],
            "last_agent_at": str(r[6]) if r[6] else None,
            "subproject_count": int(r[7] or 0),
        }
        for r in ws_rows
    ]
    return {
        "status": "success",
        "workspace_count": len(workspaces),
        "standalone_count": standalone_count,
        "workspaces": workspaces,
    }


def get_workspace_tree(conn, workspace_code: str) -> Dict[str, Any]:
    """Return cycle-safe hierarchy tree starting at `workspace_code` (or its root workspace)."""
    safe_code = validate_db_project_code(workspace_code)
    with conn.cursor() as cur:
        cur.execute(
            """
            WITH RECURSIVE to_root AS (
                SELECT project_code, parent_project_code, 0 AS up_depth,
                       ARRAY[project_code]::text[] AS visited
                FROM os_projects
                WHERE project_code = %s

                UNION ALL

                SELECT p.project_code, p.parent_project_code, r.up_depth + 1,
                       r.visited || p.project_code::text
                FROM os_projects p
                JOIN to_root r ON p.project_code = r.parent_project_code
                WHERE NOT (p.project_code::text = ANY(r.visited))
                  AND r.up_depth < %s
            ),
            root_node AS (
                SELECT project_code FROM to_root
                WHERE parent_project_code IS NULL
                ORDER BY up_depth DESC
                LIMIT 1
            ),
            tree AS (
                SELECT
                    p.project_code, p.project_name, p.wsl_path, p.windows_path,
                    p.parent_project_code, p.workspace_root,
                    COALESCE(p.project_role, 'standalone') AS project_role,
                    COALESCE(p.context_boundary, '{}'::jsonb) AS context_boundary,
                    p.last_agent, p.last_agent_at,
                    0 AS depth,
                    ARRAY[p.project_code]::text[] AS visited
                FROM os_projects p
                JOIN root_node rn ON p.project_code = rn.project_code

                UNION ALL

                SELECT
                    c.project_code, c.project_name, c.wsl_path, c.windows_path,
                    c.parent_project_code,
                    COALESCE(c.workspace_root, t.workspace_root) AS workspace_root,
                    COALESCE(c.project_role, 'subproject') AS project_role,
                    COALESCE(c.context_boundary, '{}'::jsonb) AS context_boundary,
                    c.last_agent, c.last_agent_at,
                    t.depth + 1,
                    t.visited || c.project_code::text
                FROM os_projects c
                JOIN tree t ON c.parent_project_code = t.project_code
                WHERE NOT (c.project_code::text = ANY(t.visited))
                  AND t.depth < %s
            )
            SELECT
                project_code, project_name, wsl_path, windows_path,
                parent_project_code, workspace_root, project_role,
                context_boundary, last_agent, last_agent_at, depth
            FROM tree
            ORDER BY depth ASC, project_code ASC;
            """,
            (safe_code, MAX_HIERARCHY_DEPTH, MAX_HIERARCHY_DEPTH),
        )
        rows = cur.fetchall()

    if not rows:
        raise HTTPException(
            status_code=404,
            detail=f"Workspace atau project '{safe_code}' tidak ditemukan.",
        )

    items = [
        {
            "project_code": r[0],
            "project_name": r[1],
            "wsl_path": r[2],
            "windows_path": r[3],
            "parent_project_code": r[4],
            "workspace_root": r[5],
            "project_role": r[6],
            "context_boundary": r[7] or {},
            "last_agent": r[8],
            "last_agent_at": str(r[9]) if r[9] else None,
            "depth": int(r[10] or 0),
        }
        for r in rows
    ]
    return {
        "status": "success",
        "workspace_code": items[0]["project_code"],
        "requested_code": safe_code,
        "count": len(items),
        "projects": items,
    }
