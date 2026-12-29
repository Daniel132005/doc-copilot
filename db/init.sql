-- ============================================================================
-- DocCopilot: Esquema inicial PostgreSQL 16 + pgvector + Full-Text Search
-- Soporta múltiples dominios ('normativa' por defecto, listo para 'runbooks')
-- ============================================================================

CREATE EXTENSION IF NOT EXISTS vector;
CREATE EXTENSION IF NOT EXISTS pgcrypto;

CREATE TABLE IF NOT EXISTS documents (
  id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  filename TEXT NOT NULL,
  category TEXT NOT NULL DEFAULT 'normativa'
    CHECK (category IN ('normativa', 'runbooks')),
  s3_key TEXT NOT NULL UNIQUE,
  status TEXT NOT NULL DEFAULT 'pending'
    CHECK (status IN ('pending', 'processing', 'ready', 'failed')),
  page_count INT,
  error_message TEXT,
  created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS document_chunks (
  id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  document_id UUID NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
  chunk_index INT NOT NULL,
  page_number INT,
  content TEXT NOT NULL,
  tsv tsvector GENERATED ALWAYS AS (to_tsvector('spanish', content)) STORED,
  embedding vector(768) NOT NULL,
  created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  UNIQUE (document_id, chunk_index)
);

-- Índice vectorial aproximado (similitud coseno <=>)
CREATE INDEX IF NOT EXISTS idx_chunks_embedding
  ON document_chunks
  USING hnsw (embedding vector_cosine_ops);

-- Índice invertido para búsqueda léxica exacta (artículos, códigos, siglas)
CREATE INDEX IF NOT EXISTS idx_chunks_tsv
  ON document_chunks
  USING gin (tsv);

-- Índices auxiliares para filtros por dominio y estado
CREATE INDEX IF NOT EXISTS idx_documents_category_status
  ON documents (category, status);

CREATE INDEX IF NOT EXISTS idx_chunks_document_id
  ON document_chunks (document_id);
