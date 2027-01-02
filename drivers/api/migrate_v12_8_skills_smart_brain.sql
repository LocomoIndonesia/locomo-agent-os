-- migrate_v12_8_skills_smart_brain.sql — Smart Brain (WikiSkills CRUD + AD-015 embedding_v2 + lifecycle)
-- Safe & idempotent: drops legacy NOT NULL on 1536-dim embedding and adds is_active lifecycle flag.

ALTER TABLE wiki_skills
  ADD COLUMN IF NOT EXISTS is_active BOOLEAN NOT NULL DEFAULT TRUE;

ALTER TABLE wiki_skill_embeddings
  ALTER COLUMN embedding DROP NOT NULL;

CREATE INDEX IF NOT EXISTS idx_wiki_skill_emb_v2_hnsw
  ON wiki_skill_embeddings USING hnsw (embedding_v2 vector_cosine_ops);
