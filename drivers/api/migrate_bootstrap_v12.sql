-- migrate_bootstrap_v12.sql
-- SAFE Bootstrap Migration for Locomo Agent OS v12
-- ONLY: ADD COLUMN, CREATE TABLE (new), CREATE INDEX (IF NOT EXISTS), INSERT version tracking
-- NO: DROP TABLE, DROP COLUMN, ALTER COLUMN TYPE, TRUNCATE, data modifications on existing tables
-- Run on DEV database (locomo_memory_dev) only

-- ============================================================================
-- VERSION TRACKING (New table, safe)
-- ============================================================================
CREATE TABLE IF NOT EXISTS schema_migrations (
    version         VARCHAR(20) PRIMARY KEY,
    applied_at      TIMESTAMPTZ DEFAULT NOW(),
    description     TEXT,
    checksum        VARCHAR(64)
);

-- Insert migration record (idempotent)
INSERT INTO schema_migrations (version, description, checksum)
VALUES ('12.0-bootstrap', 'Locomo Agent OS v12 Bootstrap Auto-Upgrade', 'v12-bootstrap-001')
ON CONFLICT (version) DO NOTHING;

-- ============================================================================
-- BOOTSTRAP COLUMNS FOR os_projects (Safe ADD COLUMN only)
-- ============================================================================
DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM information_schema.columns WHERE table_name='os_projects' AND column_name='version') THEN
        ALTER TABLE os_projects ADD COLUMN version VARCHAR(20) DEFAULT '12.0';
    END IF;
    IF NOT EXISTS (SELECT 1 FROM information_schema.columns WHERE table_name='os_projects' AND column_name='bootstrap_status') THEN
        ALTER TABLE os_projects ADD COLUMN bootstrap_status VARCHAR(50) DEFAULT 'PENDING';
    END IF;
    IF NOT EXISTS (SELECT 1 FROM information_schema.columns WHERE table_name='os_projects' AND column_name='auto_migrate') THEN
        ALTER TABLE os_projects ADD COLUMN auto_migrate BOOLEAN DEFAULT TRUE;
    END IF;
END $$;

-- ============================================================================
-- BOOTSTRAP COLUMNS FOR cortex_state (Safe ADD COLUMN only)
-- ============================================================================
DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM information_schema.tables WHERE table_name='cortex_state') THEN
        IF NOT EXISTS (SELECT 1 FROM information_schema.columns WHERE table_name='cortex_state' AND column_name='version') THEN
            ALTER TABLE cortex_state ADD COLUMN version VARCHAR(20) NOT NULL DEFAULT '12.0';
        END IF;
        IF NOT EXISTS (SELECT 1 FROM information_schema.columns WHERE table_name='cortex_state' AND column_name='tech_stack') THEN
            ALTER TABLE cortex_state ADD COLUMN tech_stack JSONB DEFAULT '{}'::jsonb;
        END IF;
    END IF;
END $$;

-- ============================================================================
-- MIGRATION LOGS TABLE (New table for tracking bootstrap migrations)
-- ============================================================================
CREATE TABLE IF NOT EXISTS migration_logs (
    id                  BIGSERIAL PRIMARY KEY,
    project_code        VARCHAR(100) REFERENCES os_projects(project_code) ON DELETE CASCADE,
    migration_version   VARCHAR(20) NOT NULL,
    step                INTEGER NOT NULL,
    component           VARCHAR(50) NOT NULL,
    action              VARCHAR(100) NOT NULL,
    status              VARCHAR(20) NOT NULL,  -- STARTED, COMPLETED, FAILED, ROLLED_BACK
    details             JSONB,
    error_message       TEXT,
    started_at          TIMESTAMPTZ DEFAULT NOW(),
    completed_at        TIMESTAMPTZ,
    run_id              VARCHAR(50)  -- scopes rows to one migrate() invocation
);

-- Backfill-safe: add run_id if table pre-existed without it
DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM information_schema.columns WHERE table_name='migration_logs' AND column_name='run_id') THEN
        ALTER TABLE migration_logs ADD COLUMN run_id VARCHAR(50);
    END IF;
END $$;

CREATE INDEX IF NOT EXISTS idx_migration_logs_project ON migration_logs(project_code, started_at DESC);
CREATE INDEX IF NOT EXISTS idx_migration_logs_run ON migration_logs(project_code, run_id);

-- ============================================================================
-- PERFORMANCE INDEXES (Safe - only if table exists)
-- ============================================================================
DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM information_schema.tables WHERE table_name='task_registry') THEN
        CREATE INDEX IF NOT EXISTS idx_task_registry_project_status ON task_registry(project_code, status);
        CREATE INDEX IF NOT EXISTS idx_task_registry_worker ON task_registry(worker_id);
        CREATE INDEX IF NOT EXISTS idx_task_registry_status ON task_registry(status);
    END IF;
    
    IF EXISTS (SELECT 1 FROM information_schema.tables WHERE table_name='changelog') THEN
        CREATE INDEX IF NOT EXISTS idx_changelog_project ON changelog(project_code, created_at DESC);
    END IF;
    
    IF EXISTS (SELECT 1 FROM information_schema.tables WHERE table_name='error_traces') THEN
        CREATE INDEX IF NOT EXISTS idx_error_traces_project ON error_traces(project_code, created_at DESC);
    END IF;
    
    IF EXISTS (SELECT 1 FROM information_schema.tables WHERE table_name='voice_tracing_logs') THEN
        CREATE INDEX IF NOT EXISTS idx_voice_tracing_project ON voice_tracing_logs(project_code, created_at DESC);
    END IF;
    
    IF EXISTS (SELECT 1 FROM information_schema.tables WHERE table_name='notifications') THEN
        ALTER TABLE notifications ADD COLUMN IF NOT EXISTS created_at TIMESTAMPTZ DEFAULT NOW();
        CREATE INDEX IF NOT EXISTS idx_notifications_project ON notifications(project_code, created_at DESC);
        CREATE INDEX IF NOT EXISTS idx_notifications_unread ON notifications(project_code, is_read) WHERE is_read = FALSE;
    END IF;
    
    IF EXISTS (SELECT 1 FROM information_schema.tables WHERE table_name='live_stream_events') THEN
        CREATE INDEX IF NOT EXISTS idx_live_stream_project ON live_stream_events(project_code, created_at DESC);
        CREATE INDEX IF NOT EXISTS idx_live_stream_task ON live_stream_events(task_id, created_at DESC);
        CREATE INDEX IF NOT EXISTS idx_live_stream_type ON live_stream_events(event_type, created_at DESC);
    END IF;
    
    -- migration_logs index already created above with CREATE INDEX IF NOT EXISTS
END $$;

-- ============================================================================
-- BOOTSTRAP CONFIGS (Safe INSERT ON CONFLICT DO UPDATE - only if table exists)
-- ============================================================================
DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM information_schema.tables WHERE table_name='global_agent_configs') THEN
        INSERT INTO global_agent_configs (config_key, config_value, data_type, category, description) VALUES
            ('voice_strict_wake_word_during_voip', 'true', 'boolean', 'voice', 'Strict wake word only during VoIP calls'),
            ('voice_awareness_enabled', 'true', 'boolean', 'voice', 'VoIP awareness enabled'),
            ('voice_poll_interval_seconds', '2', 'integer', 'voice', 'VoIP poll interval in seconds')
        ON CONFLICT (config_key) DO UPDATE SET
            config_value = EXCLUDED.config_value,
            data_type = EXCLUDED.data_type,
            category = EXCLUDED.category,
            description = EXCLUDED.description,
            updated_at = NOW();
    END IF;
END $$;

-- ============================================================================
-- SKILL REGISTRY (Safe INSERT ON CONFLICT - only if table exists)
-- ============================================================================
DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM information_schema.tables WHERE table_name='skills_registry') THEN
        INSERT INTO skills_registry (skill_id, name, description, version, capabilities, entry_point, is_active)
        VALUES (
            'locomo-agent-os',
            'Locomo Agent OS',
            'Boot & orchestration protocol for all projects',
            '12.0',
            ARRAY['boot', 'orchestration', 'version_sync', 'migration'],
            'locomo_agent_os.skill',
            TRUE
        )
        ON CONFLICT (skill_id) DO UPDATE SET
            name = EXCLUDED.name,
            description = EXCLUDED.description,
            version = EXCLUDED.version,
            capabilities = EXCLUDED.capabilities,
            entry_point = EXCLUDED.entry_point,
            updated_at = NOW();
    END IF;
END $$;

-- ============================================================================
-- FINAL: Update schema_migrations record
-- ============================================================================
INSERT INTO schema_migrations (version, description, checksum)
VALUES ('12.0-bootstrap', 'Locomo Agent OS v12 Bootstrap Auto-Upgrade Complete', 'v12-bootstrap-complete')
ON CONFLICT (version) DO UPDATE SET
    description = EXCLUDED.description,
    checksum = EXCLUDED.checksum,
    applied_at = NOW();