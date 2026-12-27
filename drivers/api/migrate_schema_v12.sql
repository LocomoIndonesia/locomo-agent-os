-- migrate_schema_v12.sql
-- Idempotent Database Migration Script for Locomo Agent OS v12
-- Run via: psql -d locomo -f migrate_schema_v12.sql
-- Or via gateway migration API

-- ============================================================================
-- VERSION TRACKING
-- ============================================================================
CREATE TABLE IF NOT EXISTS schema_migrations (
    version         VARCHAR(20) PRIMARY KEY,
    applied_at      TIMESTAMPTZ DEFAULT NOW(),
    description     TEXT,
    checksum        VARCHAR(64)
);

-- Insert migration record (idempotent)
INSERT INTO schema_migrations (version, description, checksum)
VALUES ('12.0', 'Locomo Agent OS v12 Schema Migration', 'v12-baseline')
ON CONFLICT (version) DO NOTHING;

-- ============================================================================
-- CORE TABLES (Create if not exists)
-- ============================================================================

-- Projects table (Central registry)
CREATE TABLE IF NOT EXISTS os_projects (
    project_code        VARCHAR(100) PRIMARY KEY,
    project_name        VARCHAR(200) NOT NULL,
    wsl_path            TEXT,
    windows_path        TEXT,
    api_key_hash        TEXT,
    tech_stack          JSONB,
    last_agent          VARCHAR(100),
    last_agent_at       TIMESTAMPTZ,
    created_at          TIMESTAMPTZ DEFAULT NOW(),
    updated_at          TIMESTAMPTZ DEFAULT NOW(),
    -- v12 fields
    version             VARCHAR(20) DEFAULT '12.0',
    bootstrap_status    VARCHAR(50) DEFAULT 'PENDING',  -- PENDING, MIGRATING, COMPLETED, FAILED
    auto_migrate        BOOLEAN DEFAULT TRUE
);

-- Add missing columns if table exists (idempotent)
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
    IF NOT EXISTS (SELECT 1 FROM information_schema.columns WHERE table_name='os_projects' AND column_name='tech_stack') THEN
        ALTER TABLE os_projects ADD COLUMN tech_stack JSONB;
    END IF;
    IF NOT EXISTS (SELECT 1 FROM information_schema.columns WHERE table_name='os_projects' AND column_name='last_agent') THEN
        ALTER TABLE os_projects ADD COLUMN last_agent VARCHAR(100);
    END IF;
    IF NOT EXISTS (SELECT 1 FROM information_schema.columns WHERE table_name='os_projects' AND column_name='last_agent_at') THEN
        ALTER TABLE os_projects ADD COLUMN last_agent_at TIMESTAMPTZ;
    END IF;
    IF NOT EXISTS (SELECT 1 FROM information_schema.columns WHERE table_name='os_projects' AND column_name='updated_at') THEN
        ALTER TABLE os_projects ADD COLUMN updated_at TIMESTAMPTZ DEFAULT NOW();
    END IF;
END $$;

-- ============================================================================
-- CORTEX STATE TABLE (Persistent, mirrors file-based cortex.json)
-- ============================================================================
CREATE TABLE IF NOT EXISTS cortex_state (
    project_code        VARCHAR(100) PRIMARY KEY REFERENCES os_projects(project_code) ON DELETE CASCADE,
    version             VARCHAR(20) NOT NULL DEFAULT '12.0',
    current_phase       VARCHAR(20) NOT NULL DEFAULT 'TRIAGE',
    status              VARCHAR(20) NOT NULL DEFAULT 'RUNNING',
    active_tasks        JSONB DEFAULT '[]'::jsonb,
    tech_stack          JSONB DEFAULT '{}'::jsonb,
    last_agent          VARCHAR(100),
    last_agent_at       TIMESTAMPTZ,
    last_updated        TIMESTAMPTZ DEFAULT NOW()
);

-- Add missing columns
DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM information_schema.columns WHERE table_name='cortex_state' AND column_name='version') THEN
        ALTER TABLE cortex_state ADD COLUMN version VARCHAR(20) NOT NULL DEFAULT '12.0';
    END IF;
    IF NOT EXISTS (SELECT 1 FROM information_schema.columns WHERE table_name='cortex_state' AND column_name='tech_stack') THEN
        ALTER TABLE cortex_state ADD COLUMN tech_stack JSONB DEFAULT '{}'::jsonb;
    END IF;
END $$;

-- ============================================================================
-- AGENT PERSONAS TABLE
-- ============================================================================
CREATE TABLE IF NOT EXISTS agent_personas (
    persona_code        VARCHAR(50) PRIMARY KEY,
    agent_name          VARCHAR(100),
    user_salutation     VARCHAR(50),
    tone_style          VARCHAR(50),
    formality_level     VARCHAR(50),
    persona_prompt_template TEXT,
    is_active           BOOLEAN DEFAULT FALSE,
    created_at          TIMESTAMPTZ DEFAULT NOW(),
    updated_at          TIMESTAMPTZ DEFAULT NOW()
);

-- Default persona (idempotent insert)
INSERT INTO agent_personas (persona_code, agent_name, user_salutation, tone_style, formality_level, persona_prompt_template, is_active)
VALUES (
    'ibot_default',
    'iBot',
    'Bos',
    'santai, lugas namun profesional',
    'casual-professional',
    'Identitas Anda adalah iBot, asisten cerdas dan partner berpikir Locomo Agent OS.\nGaya komunikasi: santai, lugas, ringkas, namun berbobot teknis dan profesional.\nPanggilan untuk pengguna: Panggil pengguna dengan sebutan "Bos" atau "Bos Ronald" secara luwes.\nAturan respons suara: Jawab langsung ke inti (maks 2-3 kalimat), tanpa markdown tebal/tabel/kode.',
    TRUE
)
ON CONFLICT (persona_code) DO UPDATE SET
    agent_name = EXCLUDED.agent_name,
    user_salutation = EXCLUDED.user_salutation,
    tone_style = EXCLUDED.tone_style,
    formality_level = EXCLUDED.formality_level,
    persona_prompt_template = EXCLUDED.persona_prompt_template,
    updated_at = NOW();

-- ============================================================================
-- GLOBAL AGENT CONFIGS TABLE
-- ============================================================================
CREATE TABLE IF NOT EXISTS global_agent_configs (
    config_key          VARCHAR(100) PRIMARY KEY,
    config_value        TEXT NOT NULL,
    data_type           VARCHAR(20) DEFAULT 'string',  -- string, boolean, integer, json
    category            VARCHAR(50) DEFAULT 'general',
    description         TEXT,
    updated_at          TIMESTAMPTZ DEFAULT NOW()
);

-- Default configs for v12 (idempotent)
INSERT INTO global_agent_configs (config_key, config_value, data_type, category, description) VALUES
    ('active_persona_code', 'ibot_default', 'string', 'persona', 'Active persona code'),
    ('voice_response_mode', 'full_readout', 'string', 'voice', 'Voice response mode: full_readout, notification, disabled'),
    ('voice_notification_template', 'Tugas selesai, {user_salutation}.', 'string', 'voice', 'Template for notification mode'),
    ('voice_primary_model', 'openai/gpt-4o-mini', 'string', 'voice', 'Primary LLM model for voice'),
    ('voice_fallback_model', 'google/gemini-flash-lite-latest', 'string', 'voice', 'Fallback LLM model for voice'),
    ('voice_strict_wake_word_during_voip', 'true', 'boolean', 'voice', 'Strict wake word only during VoIP calls'),
    ('voice_awareness_enabled', 'true', 'boolean', 'voice', 'VoIP awareness enabled'),
    ('voice_poll_interval_seconds', '2', 'integer', 'voice', 'VoIP poll interval in seconds')
ON CONFLICT (config_key) DO UPDATE SET
    config_value = EXCLUDED.config_value,
    data_type = EXCLUDED.data_type,
    category = EXCLUDED.category,
    description = EXCLUDED.description,
    updated_at = NOW();

-- ============================================================================
-- TASK ORCHESTRATION TABLES
-- ============================================================================
CREATE TABLE IF NOT EXISTS task_registry (
    task_id             UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    project_code        VARCHAR(100) REFERENCES os_projects(project_code) ON DELETE CASCADE,
    label               TEXT NOT NULL,
    description         TEXT,
    complexity_score    INTEGER DEFAULT 1 CHECK (complexity_score BETWEEN 1 AND 10),
    required_capabilities TEXT[] DEFAULT '{}',
    target_agent        VARCHAR(50),
    fallback_chain      TEXT[] DEFAULT '{}',
    status              VARCHAR(20) DEFAULT 'PENDING',  -- PENDING, IN_PROGRESS, COMPLETED, BLOCKED, STALE
    worker_id           VARCHAR(50),
    result_summary      TEXT,
    retry_count         INTEGER DEFAULT 0,
    last_heartbeat      TIMESTAMPTZ,
    created_at          TIMESTAMPTZ DEFAULT NOW(),
    updated_at          TIMESTAMPTZ DEFAULT NOW(),
    completed_at        TIMESTAMPTZ
);

-- Add missing columns
DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM information_schema.columns WHERE table_name='task_registry' AND column_name='description') THEN
        ALTER TABLE task_registry ADD COLUMN description TEXT;
    END IF;
    IF NOT EXISTS (SELECT 1 FROM information_schema.columns WHERE table_name='task_registry' AND column_name='fallback_chain') THEN
        ALTER TABLE task_registry ADD COLUMN fallback_chain TEXT[] DEFAULT '{}';
    END IF;
    IF NOT EXISTS (SELECT 1 FROM information_schema.columns WHERE table_name='task_registry' AND column_name='retry_count') THEN
        ALTER TABLE task_registry ADD COLUMN retry_count INTEGER DEFAULT 0;
    END IF;
    IF NOT EXISTS (SELECT 1 FROM information_schema.columns WHERE table_name='task_registry' AND column_name='last_heartbeat') THEN
        ALTER TABLE task_registry ADD COLUMN last_heartbeat TIMESTAMPTZ;
    END IF;
    IF NOT EXISTS (SELECT 1 FROM information_schema.columns WHERE table_name='task_registry' AND column_name='completed_at') THEN
        ALTER TABLE task_registry ADD COLUMN completed_at TIMESTAMPTZ;
    END IF;
END $$;

-- Index for performance
CREATE INDEX IF NOT EXISTS idx_task_registry_project_status ON task_registry(project_code, status);
CREATE INDEX IF NOT EXISTS idx_task_registry_worker ON task_registry(worker_id);
CREATE INDEX IF NOT EXISTS idx_task_registry_status ON task_registry(status);

-- ============================================================================
-- WORKER AGENTS TABLE
-- ============================================================================
CREATE TABLE IF NOT EXISTS worker_agents (
    agent_id            VARCHAR(50) PRIMARY KEY,
    name                VARCHAR(100) NOT NULL,
    description         TEXT,
    capabilities        TEXT[] DEFAULT '{}',
    endpoint            TEXT,  -- HTTP endpoint for delegation
    health_check_url    TEXT,
    status              VARCHAR(20) DEFAULT 'UNKNOWN',  -- UNKNOWN, HEALTHY, UNHEALTHY, OFFLINE
    last_health_check   TIMESTAMPTZ,
    last_heartbeat      TIMESTAMPTZ,
    created_at          TIMESTAMPTZ DEFAULT NOW(),
    updated_at          TIMESTAMPTZ DEFAULT NOW()
);

-- Default workers (idempotent)
INSERT INTO worker_agents (agent_id, name, description, capabilities, endpoint, status) VALUES
    ('agy', 'AntiGravity', 'Architecture & Strategic Planning Agent', ARRAY['architecture_design', 'strategic_planning', 'code_generation'], NULL, 'UNKNOWN'),
    ('opencode', 'OpenCode', 'Code Generation & Refactoring Agent', ARRAY['code_generation', 'refactoring', 'debugging'], NULL, 'UNKNOWN'),
    ('codex', 'Codex', 'Code Execution & Analysis Agent', ARRAY['code_generation', 'code_execution', 'analysis'], NULL, 'UNKNOWN'),
    ('openclaw', 'OpenClaw', 'Automation & Integration Agent', ARRAY['automation', 'integration', 'task_execution'], NULL, 'UNKNOWN'),
    ('antigravity', 'AntiGravity (Legacy)', 'Legacy AntiGravity Agent', ARRAY['architecture_design', 'strategic_planning'], NULL, 'UNKNOWN')
ON CONFLICT (agent_id) DO UPDATE SET
    name = EXCLUDED.name,
    description = EXCLUDED.description,
    capabilities = EXCLUDED.capabilities,
    endpoint = EXCLUDED.endpoint,
    updated_at = NOW();

-- ============================================================================
-- CHANGELOG TABLE (Persistent, mirrors file-based changelog.md)
-- ============================================================================
CREATE TABLE IF NOT EXISTS changelog (
    id                  BIGSERIAL PRIMARY KEY,
    project_code        VARCHAR(100) REFERENCES os_projects(project_code) ON DELETE CASCADE,
    message             TEXT NOT NULL,
    agent_name          VARCHAR(100),
    created_at          TIMESTAMPTZ DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_changelog_project ON changelog(project_code, created_at DESC);

-- ============================================================================
-- ERROR TRACES TABLE
-- ============================================================================
CREATE TABLE IF NOT EXISTS error_traces (
    id                  BIGSERIAL PRIMARY KEY,
    project_code        VARCHAR(100) REFERENCES os_projects(project_code) ON DELETE CASCADE,
    message             TEXT NOT NULL,
    stack_trace         TEXT,
    agent_name          VARCHAR(100),
    severity            VARCHAR(20) DEFAULT 'ERROR',  -- ERROR, WARNING, INFO
    status              VARCHAR(20) NOT NULL DEFAULT 'OPEN',  -- OPEN, RESOLVED
    resolved_at         TIMESTAMPTZ,
    resolved_by         VARCHAR(100),
    resolution_note     TEXT,
    created_at          TIMESTAMPTZ DEFAULT NOW()
);

DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM information_schema.columns WHERE table_name='error_traces' AND column_name='status') THEN
        ALTER TABLE error_traces ADD COLUMN status VARCHAR(20) NOT NULL DEFAULT 'OPEN';
    END IF;
    IF NOT EXISTS (SELECT 1 FROM information_schema.columns WHERE table_name='error_traces' AND column_name='resolved_at') THEN
        ALTER TABLE error_traces ADD COLUMN resolved_at TIMESTAMPTZ;
    END IF;
    IF NOT EXISTS (SELECT 1 FROM information_schema.columns WHERE table_name='error_traces' AND column_name='resolved_by') THEN
        ALTER TABLE error_traces ADD COLUMN resolved_by VARCHAR(100);
    END IF;
    IF NOT EXISTS (SELECT 1 FROM information_schema.columns WHERE table_name='error_traces' AND column_name='resolution_note') THEN
        ALTER TABLE error_traces ADD COLUMN resolution_note TEXT;
    END IF;
    IF NOT EXISTS (SELECT 1 FROM information_schema.columns WHERE table_name='error_traces' AND column_name='severity') THEN
        ALTER TABLE error_traces ADD COLUMN severity VARCHAR(20) DEFAULT 'ERROR';
    END IF;
    IF NOT EXISTS (SELECT 1 FROM information_schema.columns WHERE table_name='error_traces' AND column_name='stack_trace') THEN
        ALTER TABLE error_traces ADD COLUMN stack_trace TEXT;
    END IF;
END $$;

CREATE INDEX IF NOT EXISTS idx_error_traces_project ON error_traces(project_code, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_error_traces_project_status ON error_traces(project_code, status, created_at DESC);

-- ============================================================================
-- COGNITIVE MEMORIES ARCHIVE TABLE (Soft-Delete & Rollback-Safe Resolution)
-- ============================================================================
CREATE TABLE IF NOT EXISTS cognitive_memories_archive (
    archive_id          BIGSERIAL PRIMARY KEY,
    original_id         UUID NOT NULL,
    project_code        VARCHAR(100) NOT NULL,
    memory_type         VARCHAR(50),
    content             TEXT,
    metadata            JSONB,
    content_hash        VARCHAR(64),
    embedding_model     TEXT,
    embedding_v2_model  VARCHAR(100),
    embedding_version   INTEGER,
    original_created_at TIMESTAMP,
    archive_reason      VARCHAR(30) NOT NULL,  -- DEDUP | NOISE | MANUAL
    archive_note        TEXT,
    archived_by         VARCHAR(100) NOT NULL,
    restore_batch_id    VARCHAR(64) NOT NULL,
    archived_at         TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM information_schema.columns WHERE table_name='cognitive_memories_archive' AND column_name='original_created_at') THEN
        ALTER TABLE cognitive_memories_archive ADD COLUMN original_created_at TIMESTAMP;
    END IF;
    IF NOT EXISTS (SELECT 1 FROM information_schema.columns WHERE table_name='cognitive_memories_archive' AND column_name='embedding_model') THEN
        ALTER TABLE cognitive_memories_archive ADD COLUMN embedding_model TEXT;
    END IF;
END $$;

CREATE INDEX IF NOT EXISTS idx_mem_archive_project ON cognitive_memories_archive(project_code, archived_at DESC);
CREATE INDEX IF NOT EXISTS idx_mem_archive_batch ON cognitive_memories_archive(restore_batch_id);
CREATE INDEX IF NOT EXISTS idx_mem_archive_original ON cognitive_memories_archive(original_id);

-- ============================================================================
-- VOICE TRACING TABLE (Telemetry)
-- ============================================================================
CREATE TABLE IF NOT EXISTS voice_tracing_logs (
    id                          BIGSERIAL PRIMARY KEY,
    project_code                VARCHAR(100) REFERENCES os_projects(project_code) ON DELETE CASCADE,
    session_id                  VARCHAR(100),
    transcription               TEXT,
    response_text               TEXT,
    stt_model                   VARCHAR(50),
    llm_provider                VARCHAR(50),
    llm_model                   VARCHAR(100),
    tts_engine                  VARCHAR(50),
    audio_duration_seconds      NUMERIC(10,3),
    stt_latency_seconds         NUMERIC(10,3),
    llm_latency_seconds         NUMERIC(10,3),
    tts_first_chunk_latency_seconds NUMERIC(10,3),
    total_turn_latency_seconds  NUMERIC(10,3),
    created_at                  TIMESTAMPTZ DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_voice_tracing_project ON voice_tracing_logs(project_code, created_at DESC);

-- ============================================================================
-- NOTIFICATIONS TABLE (Phase 4)
-- ============================================================================
CREATE TABLE IF NOT EXISTS notifications (
    notification_id     UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    project_code        VARCHAR(100) REFERENCES os_projects(project_code) ON DELETE CASCADE,
    app_name            VARCHAR(100) NOT NULL,
    title               VARCHAR(200),
    body                TEXT,
    message_preview     VARCHAR(200),  -- Privacy-safe preview
    timestamp           TIMESTAMPTZ DEFAULT NOW(),
    is_read             BOOLEAN DEFAULT FALSE,
    is_private          BOOLEAN DEFAULT TRUE,  -- WhatsApp-style privacy
    source_agent        VARCHAR(50),
    created_at          TIMESTAMPTZ DEFAULT NOW()
);

ALTER TABLE notifications ADD COLUMN IF NOT EXISTS created_at TIMESTAMPTZ DEFAULT NOW();
CREATE INDEX IF NOT EXISTS idx_notifications_project ON notifications(project_code, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_notifications_unread ON notifications(project_code, is_read) WHERE is_read = FALSE;

-- ============================================================================
-- LIVE STREAM EVENTS TABLE (Append-only event log)
-- ============================================================================
CREATE TABLE IF NOT EXISTS live_stream_events (
    id                  BIGSERIAL PRIMARY KEY,
    project_code        VARCHAR(100) REFERENCES os_projects(project_code) ON DELETE CASCADE,
    task_id             VARCHAR(100),
    event_type          VARCHAR(50) NOT NULL,  -- TASK_STATE, TOOL_CALL, AGENT_HEARTBEAT, etc.
    action              VARCHAR(100) NOT NULL,
    payload             JSONB NOT NULL,
    source_agent        VARCHAR(100),
    created_at          TIMESTAMPTZ DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_live_stream_project ON live_stream_events(project_code, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_live_stream_task ON live_stream_events(task_id, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_live_stream_type ON live_stream_events(event_type, created_at DESC);

-- ============================================================================
-- CAPABILITIES REGISTRY
-- ============================================================================
CREATE TABLE IF NOT EXISTS capabilities_registry (
    capability_id       VARCHAR(100) PRIMARY KEY,
    name                VARCHAR(200) NOT NULL,
    description         TEXT,
    category            VARCHAR(50),  -- code_generation, architecture, automation, etc.
    params              JSONB DEFAULT '{}'::jsonb,  -- triggers, response_template, app_mappings, etc.
    is_active           BOOLEAN DEFAULT TRUE,
    created_at          TIMESTAMPTZ DEFAULT NOW(),
    updated_at          TIMESTAMPTZ DEFAULT NOW()
);

-- ============================================================================
-- SKILLS REGISTRY
-- ============================================================================
CREATE TABLE IF NOT EXISTS skills_registry (
    skill_id            VARCHAR(100) PRIMARY KEY,
    name                VARCHAR(200) NOT NULL,
    description         TEXT,
    version             VARCHAR(20) DEFAULT '1.0',
    capabilities        TEXT[] DEFAULT '{}',
    entry_point         TEXT,  -- Python module/class
    config_schema       JSONB DEFAULT '{}'::jsonb,
    is_active           BOOLEAN DEFAULT TRUE,
    created_at          TIMESTAMPTZ DEFAULT NOW(),
    updated_at          TIMESTAMPTZ DEFAULT NOW()
);

-- Register locomo-agent-os skill v12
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

-- ============================================================================
-- MIGRATION LOGS TABLE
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
    completed_at        TIMESTAMPTZ
);

CREATE INDEX IF NOT EXISTS idx_migration_logs_project ON migration_logs(project_code, started_at DESC);

-- ============================================================================
-- FUNCTION: Update updated_at trigger
-- ============================================================================
CREATE OR REPLACE FUNCTION update_updated_at_column()
RETURNS TRIGGER AS $$
BEGIN
    NEW.updated_at = NOW();
    RETURN NEW;
END;
$$ language 'plpgsql';

-- Apply triggers
DROP TRIGGER IF EXISTS update_os_projects_updated_at ON os_projects;
CREATE TRIGGER update_os_projects_updated_at BEFORE UPDATE ON os_projects
    FOR EACH ROW EXECUTE FUNCTION update_updated_at_column();

DROP TRIGGER IF EXISTS update_cortex_state_updated_at ON cortex_state;
CREATE TRIGGER update_cortex_state_updated_at BEFORE UPDATE ON cortex_state
    FOR EACH ROW EXECUTE FUNCTION update_updated_at_column();

DROP TRIGGER IF EXISTS update_agent_personas_updated_at ON agent_personas;
CREATE TRIGGER update_agent_personas_updated_at BEFORE UPDATE ON agent_personas
    FOR EACH ROW EXECUTE FUNCTION update_updated_at_column();

DROP TRIGGER IF EXISTS update_task_registry_updated_at ON task_registry;
CREATE TRIGGER update_task_registry_updated_at BEFORE UPDATE ON task_registry
    FOR EACH ROW EXECUTE FUNCTION update_updated_at_column();

DROP TRIGGER IF EXISTS update_worker_agents_updated_at ON worker_agents;
CREATE TRIGGER update_worker_agents_updated_at BEFORE UPDATE ON worker_agents
    FOR EACH ROW EXECUTE FUNCTION update_updated_at_column();

DROP TRIGGER IF EXISTS update_global_agent_configs_updated_at ON global_agent_configs;
CREATE TRIGGER update_global_agent_configs_updated_at BEFORE UPDATE ON global_agent_configs
    FOR EACH ROW EXECUTE FUNCTION update_updated_at_column();

DROP TRIGGER IF EXISTS update_skills_registry_updated_at ON skills_registry;
CREATE TRIGGER update_skills_registry_updated_at BEFORE UPDATE ON skills_registry
    FOR EACH ROW EXECUTE FUNCTION update_updated_at_column();

DROP TRIGGER IF EXISTS update_capabilities_registry_updated_at ON capabilities_registry;
CREATE TRIGGER update_capabilities_registry_updated_at BEFORE UPDATE ON capabilities_registry
    FOR EACH ROW EXECUTE FUNCTION update_updated_at_column();

-- ============================================================================
-- VIEWS FOR COMMON QUERIES
-- ============================================================================

-- Project health view
CREATE OR REPLACE VIEW project_health AS
SELECT
    p.project_code,
    p.project_name,
    p.version,
    p.bootstrap_status,
    c.current_phase,
    c.status as cortex_status,
    c.version as cortex_version,
    (SELECT COUNT(*) FROM task_registry t WHERE t.project_code = p.project_code AND t.status = 'IN_PROGRESS') as active_tasks,
    (SELECT COUNT(*) FROM task_registry t WHERE t.project_code = p.project_code AND t.status = 'PENDING') as pending_tasks,
    p.last_agent,
    p.last_agent_at,
    p.updated_at
FROM os_projects p
LEFT JOIN cortex_state c ON c.project_code = p.project_code;

-- Migration status view
CREATE OR REPLACE VIEW migration_status AS
SELECT
    m.project_code,
    m.migration_version,
    MIN(m.step) as current_step,
    MAX(m.step) as total_steps,
    COUNT(*) FILTER (WHERE m.status = 'COMPLETED') as completed_steps,
    COUNT(*) FILTER (WHERE m.status = 'FAILED') as failed_steps,
    MAX(m.started_at) as started_at,
    MAX(m.completed_at) as completed_at,
    CASE
        WHEN COUNT(*) FILTER (WHERE m.status = 'FAILED') > 0 THEN 'FAILED'
        WHEN COUNT(*) FILTER (WHERE m.status = 'COMPLETED') = MAX(m.step) THEN 'COMPLETED'
        ELSE 'IN_PROGRESS'
    END as overall_status
FROM migration_logs m
GROUP BY m.project_code, m.migration_version;

-- ============================================================================
-- FINAL: Update schema_migrations record
-- ============================================================================
INSERT INTO schema_migrations (version, description, checksum)
VALUES ('12.0', 'Locomo Agent OS v12 Full Schema', 'v12-full-schema')
ON CONFLICT (version) DO UPDATE SET
    description = EXCLUDED.description,
    checksum = EXCLUDED.checksum,
    applied_at = NOW();

-- Grant permissions (adjust as needed)
-- GRANT ALL ON ALL TABLES IN SCHEMA public TO locomo_user;
-- GRANT ALL ON ALL SEQUENCES IN SCHEMA public TO locomo_user;