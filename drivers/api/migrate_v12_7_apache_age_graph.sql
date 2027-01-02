-- migrate_v12_7_apache_age_graph.sql
-- Multi-Project Knowledge Graph Layer (Apache AGE on PostgreSQL 15 + pgvector)
-- Design: Single canonical graph `locomo_kg` (anti-catalog-bloat for 100s-1000s of projects)
--         scoped by `project_code` and `workspace_code` + relational delta cache `graph_sync_state`.
-- Safe & idempotent: relational metadata always applies; AGE graph DDL runs when `age` extension is available.

-- 1. Relational delta-sync cache (O(1) hash skip on repeated host-watcher pushes)
CREATE TABLE IF NOT EXISTS graph_sync_state (
    project_code    VARCHAR(50) NOT NULL REFERENCES os_projects(project_code) ON DELETE CASCADE,
    source_type     VARCHAR(32) NOT NULL CHECK (source_type IN ('code_graph', 'hierarchy', 'memory', 'ontology')),
    workspace_code  VARCHAR(50) NOT NULL,
    content_sha256  VARCHAR(64) NOT NULL,
    node_count      INTEGER NOT NULL DEFAULT 0,
    edge_count      INTEGER NOT NULL DEFAULT 0,
    commit_sha      VARCHAR(64),
    synced_at       TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    PRIMARY KEY (project_code, source_type)
);

CREATE INDEX IF NOT EXISTS idx_graph_sync_workspace
    ON graph_sync_state (workspace_code, source_type);

-- 2. Apache AGE Graph + Explicit Labels + Expression Indexes (only when extension is available)
DO $$
DECLARE
    age_avail boolean;
    vlabel text;
    elabel text;
    vlabels text[] := ARRAY['Workspace', 'Project', 'File', 'Symbol', 'Memory', 'Task', 'OntologyEntity', 'OSService'];
    elabels text[] := ARRAY['OWNS_PROJECT', 'CONTAINS_FILE', 'DEFINES', 'IMPORTS', 'INHERITS', 'RELATES_TO', 'AFFECTS_FILE', 'USES_SERVICE'];
BEGIN
    SELECT EXISTS(SELECT 1 FROM pg_available_extensions WHERE name = 'age') INTO age_avail;
    IF NOT age_avail THEN
        RAISE NOTICE 'Apache AGE extension not installed in this PostgreSQL image; skipping locomo_kg graph DDL (relational fallback active).';
        RETURN;
    END IF;

    CREATE EXTENSION IF NOT EXISTS age;
    LOAD 'age';
    PERFORM set_config('search_path', 'ag_catalog, "$user", public', true);

    IF NOT EXISTS (SELECT 1 FROM ag_catalog.ag_graph WHERE name = 'locomo_kg') THEN
        PERFORM ag_catalog.create_graph('locomo_kg');
    END IF;

    FOREACH vlabel IN ARRAY vlabels LOOP
        IF NOT EXISTS (
            SELECT 1
            FROM ag_catalog.ag_label l
            JOIN ag_catalog.ag_graph g ON g.graphid = l.graph
            WHERE g.name = 'locomo_kg' AND l.name = vlabel
        ) THEN
            EXECUTE format('SELECT ag_catalog.create_vlabel(%L, %L)', 'locomo_kg', vlabel);
        END IF;
    END LOOP;

    FOREACH elabel IN ARRAY elabels LOOP
        IF NOT EXISTS (
            SELECT 1
            FROM ag_catalog.ag_label l
            JOIN ag_catalog.ag_graph g ON g.graphid = l.graph
            WHERE g.name = 'locomo_kg' AND l.name = elabel
        ) THEN
            EXECUTE format('SELECT ag_catalog.create_elabel(%L, %L)', 'locomo_kg', elabel);
        END IF;
    END LOOP;

    -- High-selectivity BTREE expression indexes on canonical_key, project_code, workspace_code
    FOREACH vlabel IN ARRAY ARRAY['Workspace', 'Project', 'File', 'Symbol', 'Memory', 'Task', 'OntologyEntity', 'OSService'] LOOP
        EXECUTE format(
            'CREATE INDEX IF NOT EXISTS %I ON locomo_kg.%I ((ag_catalog.agtype_access_operator(properties, ''"canonical_key"''::agtype)))',
            'idx_kg_' || lower(vlabel) || '_ckey', vlabel
        );
        EXECUTE format(
            'CREATE INDEX IF NOT EXISTS %I ON locomo_kg.%I ((ag_catalog.agtype_access_operator(properties, ''"project_code"''::agtype)))',
            'idx_kg_' || lower(vlabel) || '_proj', vlabel
        );
        EXECUTE format(
            'CREATE INDEX IF NOT EXISTS %I ON locomo_kg.%I ((ag_catalog.agtype_access_operator(properties, ''"workspace_code"''::agtype)))',
            'idx_kg_' || lower(vlabel) || '_ws', vlabel
        );
    END LOOP;

    -- GIN indexes on heavy code/memory labels for flexible property filtering
    FOREACH vlabel IN ARRAY ARRAY['File', 'Symbol', 'Memory'] LOOP
        EXECUTE format(
            'CREATE INDEX IF NOT EXISTS %I ON locomo_kg.%I USING GIN (properties)',
            'idx_kg_' || lower(vlabel) || '_props_gin', vlabel
        );
    END LOOP;
END $$;
