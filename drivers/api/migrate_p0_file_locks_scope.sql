-- migrate_p0_file_locks_scope.sql — Additive P0 migration: scope file_locks by (project_code, file_path)
-- Prevents cross-project lock collisions when two projects lock the same relative filename.
DO $$
BEGIN
    IF EXISTS (
        SELECT 1 FROM information_schema.tables
        WHERE table_schema = 'public' AND table_name = 'file_locks'
    ) THEN
        -- Fill any legacy NULL project_code safely before making part of PK
        UPDATE file_locks SET project_code = '__global__' WHERE project_code IS NULL;
        ALTER TABLE file_locks ALTER COLUMN project_code SET NOT NULL;

        IF NOT EXISTS (
            SELECT 1 FROM pg_constraint
            WHERE conrelid = 'file_locks'::regclass
              AND contype = 'p'
              AND array_length(conkey, 1) = 2
        ) THEN
            ALTER TABLE file_locks DROP CONSTRAINT IF EXISTS file_locks_pkey;
            ALTER TABLE file_locks ADD PRIMARY KEY (project_code, file_path);
        END IF;
    END IF;
END $$;
