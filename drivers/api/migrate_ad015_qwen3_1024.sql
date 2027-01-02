-- migrate_ad015_qwen3_1024.sql — AD-015 Zero-Loss Blue-Green Migration (qwen3-embedding:0.6b, 1024-dim)
-- PRESERVES existing `embedding VECTOR(1536)` columns and HNSW indexes untouched as rollback safety net!

-- 1. cognitive_memories
ALTER TABLE cognitive_memories
  ADD COLUMN IF NOT EXISTS embedding_model    TEXT DEFAULT 'qwen2.5:1.5b-legacy',
  ADD COLUMN IF NOT EXISTS embedding_version  INT  DEFAULT 1,
  ADD COLUMN IF NOT EXISTS content_hash       VARCHAR(64),
  ADD COLUMN IF NOT EXISTS embedding_v2       VECTOR(1024),
  ADD COLUMN IF NOT EXISTS embedding_v2_model TEXT;

CREATE INDEX IF NOT EXISTS idx_cognitive_memories_content_hash
  ON cognitive_memories (project_code, content_hash)
  WHERE content_hash IS NOT NULL;

-- 2. wiki_skill_embeddings
ALTER TABLE wiki_skill_embeddings
  ALTER COLUMN embedding DROP NOT NULL,
  ADD COLUMN IF NOT EXISTS embedding_v2       VECTOR(1024),
  ADD COLUMN IF NOT EXISTS embedding_v2_model TEXT;

-- Note: HNSW index on embedding_v2 is built CONCURRENTLY after backfill completes
-- so backfill inserts stay blazing fast and memory-light on 7.6 GiB RAM.
