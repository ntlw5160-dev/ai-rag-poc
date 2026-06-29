-- =============================================================================
-- bge-m3 embedding storage migration
-- Adds local JSONB storage for Ollama embedding vectors.
-- =============================================================================

BEGIN;

ALTER TABLE vector_embeddings
    ADD COLUMN IF NOT EXISTS embedding_json JSONB;

UPDATE vector_embeddings
SET embedding_model = 'keyword-index'
WHERE embedding_model IS NULL OR embedding_model = '';

COMMIT;