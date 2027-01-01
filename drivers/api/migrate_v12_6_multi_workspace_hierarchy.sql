-- migrate_v12_6_multi_workspace_hierarchy.sql
-- Hardens existing multi-workspace / multi-project hierarchy on `os_projects`.
-- Strictly additive, idempotent, zero DROP / TRUNCATE / data loss.
-- PostgreSQL best practices:
--   - Match FK column length to PK (`VARCHAR(50)`) safely with preflight check.
--   - Add constraints as NOT VALID then VALIDATE CONSTRAINT to minimize lock duration.
--   - Partial indexes for nullable hierarchy columns.
--   - Cycle-safe recursive CTE view (`v_workspace_hierarchy`).

-- 1. Ensure hierarchy columns exist (idempotent parity with migrate_v12_5_fixes.sql)
ALTER TABLE os_projects
    ADD COLUMN IF NOT EXISTS parent_project_code VARCHAR(50),
    ADD COLUMN IF NOT EXISTS workspace_root      TEXT,
    ADD COLUMN IF NOT EXISTS project_role        VARCHAR(50) DEFAULT 'standalone',
    ADD COLUMN IF NOT EXISTS context_boundary    JSONB DEFAULT '{}'::jsonb;

-- 2. Align parent_project_code width to os_projects.project_code (VARCHAR(50)) if wider
DO $$
DECLARE
    col_len integer;
    too_long integer;
BEGIN
    SELECT character_maximum_length
      INTO col_len
      FROM information_schema.columns
     WHERE table_schema = 'public'
       AND table_name = 'os_projects'
       AND column_name = 'parent_project_code';

    IF col_len IS NOT NULL AND col_len > 50 THEN
        SELECT COUNT(*)
          INTO too_long
          FROM os_projects
         WHERE parent_project_code IS NOT NULL
           AND char_length(parent_project_code) > 50;

        IF too_long > 0 THEN
            RAISE EXCEPTION 'Cannot narrow os_projects.parent_project_code to VARCHAR(50): % row(s) exceed 50 chars.', too_long;
        END IF;

        ALTER TABLE os_projects
            ALTER COLUMN parent_project_code TYPE VARCHAR(50);
    END IF;
END $$;

-- 3. Self-referencing FK (ON DELETE RESTRICT prevents accidentally orphaning subprojects)
DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM pg_constraint
        WHERE conname = 'fk_os_projects_parent'
          AND conrelid = 'os_projects'::regclass
    ) THEN
        ALTER TABLE os_projects
            ADD CONSTRAINT fk_os_projects_parent
            FOREIGN KEY (parent_project_code)
            REFERENCES os_projects (project_code)
            ON DELETE RESTRICT
            NOT VALID;
    END IF;
END $$;

ALTER TABLE os_projects VALIDATE CONSTRAINT fk_os_projects_parent;

-- 4. Role allowlist CHECK
DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM pg_constraint
        WHERE conname = 'chk_os_projects_role'
          AND conrelid = 'os_projects'::regclass
    ) THEN
        ALTER TABLE os_projects
            ADD CONSTRAINT chk_os_projects_role
            CHECK (project_role IN ('standalone', 'workspace', 'subproject'))
            NOT VALID;
    END IF;
END $$;

ALTER TABLE os_projects VALIDATE CONSTRAINT chk_os_projects_role;

-- 5. No self-parenting CHECK
DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM pg_constraint
        WHERE conname = 'chk_os_projects_no_self_parent'
          AND conrelid = 'os_projects'::regclass
    ) THEN
        ALTER TABLE os_projects
            ADD CONSTRAINT chk_os_projects_no_self_parent
            CHECK (parent_project_code IS NULL OR parent_project_code <> project_code)
            NOT VALID;
    END IF;
END $$;

ALTER TABLE os_projects VALIDATE CONSTRAINT chk_os_projects_no_self_parent;

-- 6. Role <-> parent consistency CHECK
--    workspace  -> parent_project_code IS NULL
--    standalone -> parent_project_code IS NULL
--    subproject -> parent_project_code IS NOT NULL
DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM pg_constraint
        WHERE conname = 'chk_os_projects_role_parent_consistency'
          AND conrelid = 'os_projects'::regclass
    ) THEN
        ALTER TABLE os_projects
            ADD CONSTRAINT chk_os_projects_role_parent_consistency
            CHECK (
                (project_role IN ('standalone', 'workspace') AND parent_project_code IS NULL)
                OR (project_role = 'subproject' AND parent_project_code IS NOT NULL)
            )
            NOT VALID;
    END IF;
END $$;

ALTER TABLE os_projects VALIDATE CONSTRAINT chk_os_projects_role_parent_consistency;

-- 7. Scalable partial / btree indexes for multi-workspace queries
CREATE INDEX IF NOT EXISTS idx_os_projects_parent
    ON os_projects (parent_project_code)
    WHERE parent_project_code IS NOT NULL;

CREATE INDEX IF NOT EXISTS idx_os_projects_workspace_root
    ON os_projects (workspace_root)
    WHERE workspace_root IS NOT NULL;

CREATE INDEX IF NOT EXISTS idx_os_projects_role
    ON os_projects (project_role);

-- 8. Cycle-safe recursive hierarchy view (read-only helper for tree / workspace queries)
CREATE OR REPLACE VIEW v_workspace_hierarchy AS
WITH RECURSIVE tree AS (
    SELECT
        p.project_code,
        p.project_name,
        p.project_role,
        p.parent_project_code,
        p.project_code AS root_workspace_code,
        p.workspace_root,
        p.wsl_path,
        p.windows_path,
        0 AS depth,
        ARRAY[p.project_code]::text[] AS path_codes,
        p.last_agent,
        p.last_agent_at,
        p.updated_at
    FROM os_projects p
    WHERE p.parent_project_code IS NULL

    UNION ALL

    SELECT
        c.project_code,
        c.project_name,
        c.project_role,
        c.parent_project_code,
        t.root_workspace_code,
        COALESCE(c.workspace_root, t.workspace_root) AS workspace_root,
        c.wsl_path,
        c.windows_path,
        t.depth + 1 AS depth,
        t.path_codes || c.project_code::text,
        c.last_agent,
        c.last_agent_at,
        c.updated_at
    FROM os_projects c
    JOIN tree t ON c.parent_project_code = t.project_code
    WHERE NOT (c.project_code::text = ANY(t.path_codes))
      AND t.depth < 8
)
SELECT
    t.project_code,
    t.project_name,
    t.project_role,
    t.parent_project_code,
    t.root_workspace_code,
    t.workspace_root,
    t.wsl_path,
    t.windows_path,
    t.depth,
    t.last_agent,
    t.last_agent_at,
    t.updated_at
FROM tree t;
