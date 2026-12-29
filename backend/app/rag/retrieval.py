import re
from dataclasses import dataclass

import psycopg


@dataclass(frozen=True)
class RetrievedChunk:
    chunk_id: str
    document_id: str
    document_name: str
    page_number: int | None
    chunk_index: int
    content: str
    vector_similarity: float = 0.0
    fts_rank: float = 0.0
    rrf_score: float = 0.0


def _format_vector_literal(embedding: list[float]) -> str:
    return "[" + ",".join(f"{val:.8f}" for val in embedding) + "]"


def _build_or_tsquery(query_text: str) -> str:
    tokens = re.findall(r"[A-Za-zÁÉÍÓÚÜÑáéíóúüñ0-9]{3,}", query_text)
    unique_tokens = list(dict.fromkeys(tokens))[:12]
    return " | ".join(unique_tokens)


def vector_search(
    conn: psycopg.Connection,
    query_embedding: list[float],
    category: str = "normativa",
    limit: int = 20,
) -> list[RetrievedChunk]:
    """Búsqueda semántica en PostgreSQL usando pgvector y similitud coseno (<=>)."""
    vec_literal = _format_vector_literal(query_embedding)
    sql = """
        SELECT
            c.id::text AS chunk_id,
            c.document_id::text AS document_id,
            d.filename AS document_name,
            c.page_number,
            c.chunk_index,
            c.content,
            1 - (c.embedding <=> %s::vector) AS vector_similarity
        FROM document_chunks c
        JOIN documents d ON d.id = c.document_id
        WHERE d.status = 'ready'
          AND d.category = %s
        ORDER BY c.embedding <=> %s::vector
        LIMIT %s;
    """
    with conn.cursor() as cur:
        cur.execute(sql, (vec_literal, category, vec_literal, limit))
        rows = cur.fetchall()

    return [
        RetrievedChunk(
            chunk_id=row["chunk_id"],
            document_id=row["document_id"],
            document_name=row["document_name"],
            page_number=row["page_number"],
            chunk_index=row["chunk_index"],
            content=row["content"],
            vector_similarity=float(row["vector_similarity"]),
        )
        for row in rows
    ]


def full_text_search(
    conn: psycopg.Connection,
    query_text: str,
    category: str = "normativa",
    limit: int = 20,
) -> list[RetrievedChunk]:
    """Búsqueda léxica en PostgreSQL (tsvector + ts_rank) con fallback OR para preguntas largas."""
    strict_sql = """
        SELECT
            c.id::text AS chunk_id,
            c.document_id::text AS document_id,
            d.filename AS document_name,
            c.page_number,
            c.chunk_index,
            c.content,
            ts_rank(c.tsv, plainto_tsquery('spanish', %s)) AS fts_rank
        FROM document_chunks c
        JOIN documents d ON d.id = c.document_id
        WHERE d.status = 'ready'
          AND d.category = %s
          AND c.tsv @@ plainto_tsquery('spanish', %s)
        ORDER BY fts_rank DESC
        LIMIT %s;
    """
    with conn.cursor() as cur:
        cur.execute(strict_sql, (query_text, category, query_text, limit))
        rows = cur.fetchall()

        if not rows:
            or_query = _build_or_tsquery(query_text)
            if or_query:
                relaxed_sql = """
                    SELECT
                        c.id::text AS chunk_id,
                        c.document_id::text AS document_id,
                        d.filename AS document_name,
                        c.page_number,
                        c.chunk_index,
                        c.content,
                        ts_rank(c.tsv, to_tsquery('spanish', %s)) AS fts_rank
                    FROM document_chunks c
                    JOIN documents d ON d.id = c.document_id
                    WHERE d.status = 'ready'
                      AND d.category = %s
                      AND c.tsv @@ to_tsquery('spanish', %s)
                    ORDER BY fts_rank DESC
                    LIMIT %s;
                """
                cur.execute(relaxed_sql, (or_query, category, or_query, limit))
                rows = cur.fetchall()

    return [
        RetrievedChunk(
            chunk_id=row["chunk_id"],
            document_id=row["document_id"],
            document_name=row["document_name"],
            page_number=row["page_number"],
            chunk_index=row["chunk_index"],
            content=row["content"],
            fts_rank=float(row["fts_rank"]),
        )
        for row in rows
    ]


def reciprocal_rank_fusion(
    vector_results: list[RetrievedChunk],
    fts_results: list[RetrievedChunk],
    k: int = 60,
    top_k: int = 5,
) -> list[RetrievedChunk]:
    """Combina rankings vectoriales y léxicos mediante Reciprocal Rank Fusion (RRF)."""
    scores: dict[str, float] = {}
    merged: dict[str, RetrievedChunk] = {}

    for rank, chunk in enumerate(vector_results, start=1):
        scores[chunk.chunk_id] = scores.get(chunk.chunk_id, 0.0) + 1.0 / (k + rank)
        merged[chunk.chunk_id] = chunk

    for rank, chunk in enumerate(fts_results, start=1):
        scores[chunk.chunk_id] = scores.get(chunk.chunk_id, 0.0) + 1.0 / (k + rank)
        if chunk.chunk_id in merged:
            existing = merged[chunk.chunk_id]
            merged[chunk.chunk_id] = RetrievedChunk(
                chunk_id=existing.chunk_id,
                document_id=existing.document_id,
                document_name=existing.document_name,
                page_number=existing.page_number,
                chunk_index=existing.chunk_index,
                content=existing.content,
                vector_similarity=existing.vector_similarity,
                fts_rank=chunk.fts_rank,
            )
        else:
            merged[chunk.chunk_id] = chunk

    ranked_ids = sorted(scores.keys(), key=lambda cid: scores[cid], reverse=True)[:top_k]
    return [
        RetrievedChunk(
            chunk_id=merged[cid].chunk_id,
            document_id=merged[cid].document_id,
            document_name=merged[cid].document_name,
            page_number=merged[cid].page_number,
            chunk_index=merged[cid].chunk_index,
            content=merged[cid].content,
            vector_similarity=merged[cid].vector_similarity,
            fts_rank=merged[cid].fts_rank,
            rrf_score=scores[cid],
        )
        for cid in ranked_ids
    ]


def hybrid_search(
    conn: psycopg.Connection,
    query_text: str,
    query_embedding: list[float],
    category: str = "normativa",
    top_k: int = 5,
    candidate_limit: int = 20,
) -> list[RetrievedChunk]:
    """Ejecuta búsqueda vectorial + Full-Text Search y fusiona con RRF."""
    vec_hits = vector_search(
        conn, query_embedding=query_embedding, category=category, limit=candidate_limit
    )
    fts_hits = full_text_search(
        conn, query_text=query_text, category=category, limit=candidate_limit
    )
    return reciprocal_rank_fusion(vec_hits, fts_hits, k=60, top_k=top_k)
