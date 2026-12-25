-- migrate_gel_e_durable.sql — Safe Additive Migration for Durable Core Loop (v12.5 P0)
-- NO DROP / NO TRUNCATE / ZERO DATA LOSS

ALTER TABLE task_registry
  ADD COLUMN IF NOT EXISTS fencing_token       BIGINT DEFAULT 0 NOT NULL,
  ADD COLUMN IF NOT EXISTS attempt_id          UUID,
  ADD COLUMN IF NOT EXISTS assigned_role       VARCHAR(64),
  ADD COLUMN IF NOT EXISTS assigned_harness    VARCHAR(64),
  ADD COLUMN IF NOT EXISTS assigned_model      TEXT,
  ADD COLUMN IF NOT EXISTS worktree_path       TEXT,
  ADD COLUMN IF NOT EXISTS spec_ref            TEXT,
  ADD COLUMN IF NOT EXISTS acceptance_criteria JSONB DEFAULT '[]'::jsonb,
  ADD COLUMN IF NOT EXISTS verifier_cmd        TEXT,
  ADD COLUMN IF NOT EXISTS verifier_exit_code  INT,
  ADD COLUMN IF NOT EXISTS verifier_output     TEXT;

CREATE TABLE IF NOT EXISTS worker_attempts (
  attempt_id     UUID DEFAULT gen_random_uuid() PRIMARY KEY,
  task_id        UUID NOT NULL,
  project_code   VARCHAR(100) NOT NULL,
  worker_id      TEXT NOT NULL,
  fencing_token  BIGINT NOT NULL,
  status         VARCHAR(32) NOT NULL DEFAULT 'RUNNING',
  worktree_path  TEXT,
  error_summary  TEXT,
  started_at     TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
  ended_at       TIMESTAMP
);

CREATE INDEX IF NOT EXISTS idx_worker_attempts_task ON worker_attempts (task_id, fencing_token DESC);
CREATE INDEX IF NOT EXISTS idx_task_registry_queue ON task_registry (status, created_at ASC) WHERE status IN ('PENDING', 'STALE');
