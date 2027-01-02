-- migrate_v12_8_skills_smart_brain.sql — Smart Brain (WikiSkills CRUD + AD-015 embedding_v2 + lifecycle + agent capabilities)
-- Safe & idempotent: drops legacy NOT NULL on 1536-dim embedding, adds is_active flag, and stores single-agent capability snapshots.

ALTER TABLE wiki_skills
  ADD COLUMN IF NOT EXISTS is_active BOOLEAN NOT NULL DEFAULT TRUE;

ALTER TABLE wiki_skill_embeddings
  ALTER COLUMN embedding DROP NOT NULL;

CREATE INDEX IF NOT EXISTS idx_wiki_skill_emb_v2_hnsw
  ON wiki_skill_embeddings USING hnsw (embedding_v2 vector_cosine_ops);

CREATE TABLE IF NOT EXISTS agent_native_capabilities (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    agent_name VARCHAR(64) NOT NULL,
    project_code VARCHAR(50) NOT NULL DEFAULT '_global',
    detected_via VARCHAR(64) NOT NULL DEFAULT 'cli',
    skills JSONB NOT NULL DEFAULT '[]'::jsonb,
    plugins JSONB NOT NULL DEFAULT '[]'::jsonb,
    mcp_servers JSONB NOT NULL DEFAULT '[]'::jsonb,
    snapshot_hash VARCHAR(64) NOT NULL DEFAULT '',
    updated_at TIMESTAMP WITHOUT TIME ZONE NOT NULL DEFAULT CURRENT_TIMESTAMP,
    UNIQUE (agent_name, project_code)
);
