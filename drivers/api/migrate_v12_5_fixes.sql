-- migrate_v12_5_fixes.sql — Safe Additive Migration (NO DROP / NO TRUNCATE / NO DATA LOSS)
-- Covers: Multi-project workspace hierarchy + os_projects.updated_at safety + changelog/error_traces indexes

ALTER TABLE os_projects
  ADD COLUMN IF NOT EXISTS parent_project_code VARCHAR(100),
  ADD COLUMN IF NOT EXISTS workspace_root      TEXT,
  ADD COLUMN IF NOT EXISTS project_role        VARCHAR(50) DEFAULT 'standalone',
  ADD COLUMN IF NOT EXISTS updated_at          TIMESTAMP DEFAULT CURRENT_TIMESTAMP;

CREATE INDEX IF NOT EXISTS idx_os_projects_parent
  ON os_projects (parent_project_code)
  WHERE parent_project_code IS NOT NULL;

CREATE TABLE IF NOT EXISTS changelog (
  id           UUID DEFAULT gen_random_uuid() PRIMARY KEY,
  project_code VARCHAR(100) NOT NULL,
  agent_name   VARCHAR(100),
  message      TEXT NOT NULL,
  created_at   TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS error_traces (
  id           UUID DEFAULT gen_random_uuid() PRIMARY KEY,
  project_code VARCHAR(100) NOT NULL,
  agent_name   VARCHAR(100),
  message      TEXT NOT NULL,
  created_at   TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX IF NOT EXISTS idx_changelog_project_time ON changelog (project_code, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_error_traces_project_time ON error_traces (project_code, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_tool_usage_log_project_time ON tool_usage_log (project_code, used_at DESC);
