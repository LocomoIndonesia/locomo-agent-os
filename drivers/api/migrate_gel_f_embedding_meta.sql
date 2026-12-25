-- migrate_gel_f_embedding_meta.sql — SAFE PREPARATORY MIGRATION (DO NOT DROP/OVERWRITE `embedding`!)
-- Prepares cognitive_memories for Zero-Loss Blue-Green Re-Embedding (AD-015 evaluation)

ALTER TABLE cognitive_memories
  ADD COLUMN IF NOT EXISTS embedding_model   TEXT DEFAULT 'qwen2.5:1.5b-legacy',
  ADD COLUMN IF NOT EXISTS embedding_version INT  DEFAULT 1,
  ADD COLUMN IF NOT EXISTS content_hash      VARCHAR(64);

CREATE INDEX IF NOT EXISTS idx_cognitive_memories_content_hash
  ON cognitive_memories (project_code, content_hash)
  WHERE content_hash IS NOT NULL;
