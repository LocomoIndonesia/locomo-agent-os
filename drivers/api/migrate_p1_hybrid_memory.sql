-- migrate_p1_hybrid_memory.sql — Additive Wave 2 (P1) migration (NO DROP / NO DATA LOSS)
-- Adds lightweight temporal/confidence metadata and PostgreSQL FTS GIN index for hybrid retrieval.

ALTER TABLE cognitive_memories
  ADD COLUMN IF NOT EXISTS valid_from     TIMESTAMPTZ DEFAULT NOW(),
  ADD COLUMN IF NOT EXISTS valid_until    TIMESTAMPTZ,
  ADD COLUMN IF NOT EXISTS superseded_by  UUID,
  ADD COLUMN IF NOT EXISTS confidence     REAL DEFAULT 1.0,
  ADD COLUMN IF NOT EXISTS access_count   INTEGER DEFAULT 0,
  ADD COLUMN IF NOT EXISTS last_accessed  TIMESTAMPTZ;

CREATE INDEX IF NOT EXISTS idx_cognitive_memories_fts_simple
  ON cognitive_memories USING gin (to_tsvector('simple', coalesce(content, '')));

CREATE INDEX IF NOT EXISTS idx_cognitive_memories_active_type
  ON cognitive_memories (project_code, memory_type, created_at DESC)
  WHERE valid_until IS NULL;
