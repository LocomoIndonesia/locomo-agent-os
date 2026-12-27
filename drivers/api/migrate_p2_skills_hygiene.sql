-- migrate_p2_skills_hygiene.sql — Additive Wave 3 (P2) migration (NO DROP / NO DATA LOSS)
-- Allows wiki_skill_embeddings rows to store canonical embedding_v2 (1024-dim)
-- without inserting fake zero-filled legacy 1536-dim placeholder vectors.

DO $$
BEGIN
    IF EXISTS (
        SELECT 1 FROM information_schema.tables
        WHERE table_schema = 'public' AND table_name = 'wiki_skill_embeddings'
    ) THEN
        ALTER TABLE wiki_skill_embeddings ALTER COLUMN embedding DROP NOT NULL;
    END IF;
END $$;
