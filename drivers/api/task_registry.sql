-- Additive startup migration for existing database volumes.
CREATE TABLE IF NOT EXISTS task_registry (
    task_id         UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    project_code    VARCHAR(50) REFERENCES os_projects(project_code) ON DELETE CASCADE,
    label           TEXT NOT NULL,
    status          VARCHAR(20) DEFAULT 'PENDING'
                    CHECK (status IN ('PENDING','IN_PROGRESS','STALE','COMPLETED','BLOCKED')),
    worker_id       TEXT,
    worker_kind     VARCHAR(20),
    complexity_score INT DEFAULT 1,
    required_capabilities JSONB DEFAULT '[]'::jsonb,
    fallback_chain  JSONB,
    retry_count     INT DEFAULT 0,
    last_heartbeat  TIMESTAMP,
    heartbeat_ttl_s INT DEFAULT 300,
    created_at      TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    completed_at    TIMESTAMP
);

CREATE INDEX IF NOT EXISTS task_heartbeat_idx
    ON task_registry (status, last_heartbeat)
    WHERE status = 'IN_PROGRESS';
