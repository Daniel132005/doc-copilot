import logging
import re
import time

from app.config import Settings
from app.db import get_db_connection
from app.observability import log_event
from app.rag.chunker import chunk_pages, extract_pdf_pages
from app.rag.gemini_client import EmbeddingProvider, LLMProvider, LLMResult
from app.rag.guardrails import (
    ABSTENTION_MESSAGE,
    PROMPT_INJECTION_BLOCK_MESSAGE,
    detect_prompt_injection,
    validate_user_input,
    verify_citations,
)
from app.rag.retrieval import _format_vector_literal, hybrid_search
from app.schemas import AskResponse, DocumentCategory, DocumentOut

logger = logging.getLogger("doc_copilot.rag")

__all__ = [
    "ABSTENTION_MESSAGE",
    "ask_question",
    "delete_document",
    "detect_prompt_injection",
    "ingest_pdf_bytes",
    "list_documents",
    "verify_citations",
]


def ingest_pdf_bytes(
    filename: str,
    pdf_bytes: bytes,
    category: DocumentCategory,
    embedder: EmbeddingProvider,
    s3_key: str | None = None,
    request_id: str | None = None,
) -> DocumentOut:
    """Extrae páginas, crea chunks con overlap, genera embeddings e inserta de forma idempotente."""
    t0 = time.perf_counter()
    safe_name = re.sub(r"[^A-Za-z0-9._-]", "_", filename)
    resolved_key = s3_key or f"local/{category}/{safe_name}"

    with get_db_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO documents (filename, category, s3_key, status)
                VALUES (%s, %s, %s, 'processing')
                ON CONFLICT (s3_key) DO UPDATE
                  SET filename = EXCLUDED.filename,
                      category = EXCLUDED.category,
                      status = 'processing',
                      error_message = NULL,
                      updated_at = now()
                RETURNING id::text AS id, created_at;
                """,
                (filename, category, resolved_key),
            )
            doc_row = cur.fetchone()
            document_id = doc_row["id"]
        conn.commit()

    try:
        pages = extract_pdf_pages(pdf_bytes)
        if not pages:
            raise ValueError("El PDF no contiene texto extraíble.")

        chunks = chunk_pages(pages)
        embeddings = embedder.embed_documents([c.content for c in chunks])
        if len(embeddings) != len(chunks):
            raise RuntimeError("Cantidad de embeddings no coincide con la cantidad de chunks.")

        with get_db_connection() as conn:
            with conn.cursor() as cur:
                cur.execute("DELETE FROM document_chunks WHERE document_id = %s;", (document_id,))
                for chunk, vec in zip(chunks, embeddings, strict=True):
                    cur.execute(
                        """
                        INSERT INTO document_chunks (
                            document_id, chunk_index, page_number, content, embedding
                        )
                        VALUES (%s, %s, %s, %s, %s::vector);
                        """,
                        (
                            document_id,
                            chunk.chunk_index,
                            chunk.page_number,
                            chunk.content,
                            _format_vector_literal(vec),
                        ),
                    )
                cur.execute(
                    """
                    UPDATE documents
                    SET status = 'ready',
                        page_count = %s,
                        error_message = NULL,
                        updated_at = now()
                    WHERE id = %s
                    RETURNING id::text AS id, filename, category, status, page_count,
                              error_message, created_at;
                    """,
                    (len(pages), document_id),
                )
                final_row = cur.fetchone()
            conn.commit()

        total_ms = round((time.perf_counter() - t0) * 1000, 2)
        log_event(
            logger,
            "document_ingested",
            request_id=request_id,
            document_id=document_id,
            filename=filename,
            category=category,
            pages=len(pages),
            chunks=len(chunks),
            total_ms=total_ms,
        )

        return DocumentOut(
            id=final_row["id"],
            filename=final_row["filename"],
            category=final_row["category"],
            status=final_row["status"],
            page_count=final_row["page_count"],
            chunk_count=len(chunks),
            error_message=final_row["error_message"],
            created_at=final_row["created_at"],
        )
    except Exception as exc:
        log_event(
            logger,
            "document_ingest_failed",
            level=logging.ERROR,
            request_id=request_id,
            document_id=document_id,
            filename=filename,
            error=str(exc)[:300],
        )
        with get_db_connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    UPDATE documents
                    SET status = 'failed',
                        error_message = %s,
                        updated_at = now()
                    WHERE id = %s;
                    """,
                    (str(exc)[:500], document_id),
                )
            conn.commit()
        raise


def list_documents(category: DocumentCategory | None = None) -> list[DocumentOut]:
    sql = """
        SELECT
            d.id::text AS id,
            d.filename,
            d.category,
            d.status,
            d.page_count,
            COUNT(c.id)::int AS chunk_count,
            d.error_message,
            d.created_at
        FROM documents d
        LEFT JOIN document_chunks c ON c.document_id = d.id
        {where_clause}
        GROUP BY d.id
        ORDER BY d.created_at DESC;
    """
    where_clause = "WHERE d.category = %s" if category else ""
    params = (category,) if category else ()

    with get_db_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(sql.format(where_clause=where_clause), params)
            rows = cur.fetchall()

    return [DocumentOut(**row) for row in rows]


def delete_document(document_id: str) -> bool:
    with get_db_connection() as conn:
        with conn.cursor() as cur:
            cur.execute("DELETE FROM documents WHERE id = %s RETURNING id;", (document_id,))
            deleted = cur.fetchone() is not None
        conn.commit()
    return deleted


def ask_question(
    question: str,
    category: DocumentCategory,
    settings: Settings,
    embedder: EmbeddingProvider,
    llm: LLMProvider,
    request_id: str | None = None,
) -> AskResponse:
    """Pipeline completo: Guardrail entrada -> Búsqueda Híbrida RRF -> Grounding -> LLM -> Citas."""
    t_start = time.perf_counter()

    # 1. Guardrails de entrada (sanitización, PII para logs, prompt injection)
    input_check = validate_user_input(question, max_length=settings.max_question_length)
    if not input_check.allowed:
        log_event(
            logger,
            "guardrail_blocked",
            level=logging.WARNING,
            request_id=request_id,
            category=category,
            reason=input_check.reason,
            question_redacted=input_check.redacted_for_logs,
        )
        return AskResponse(
            answered=False,
            answer=PROMPT_INJECTION_BLOCK_MESSAGE,
            citations=[],
            confidence="low",
            retrieved_chunks_count=0,
            max_similarity=0.0,
            request_id=request_id,
            retrieval_ms=0.0,
            llm_ms=0.0,
            guardrail_reason=input_check.reason,
        )

    # 2. Recuperación híbrida (pgvector + tsvector + RRF)
    t_ret = time.perf_counter()
    query_embedding = embedder.embed_query(input_check.sanitized_question)
    with get_db_connection() as conn:
        retrieved = hybrid_search(
            conn,
            query_text=input_check.sanitized_question,
            query_embedding=query_embedding,
            category=category,
            top_k=settings.rag_top_k,
        )
    retrieval_ms = round((time.perf_counter() - t_ret) * 1000, 2)

    if not retrieved:
        log_event(
            logger,
            "ask_completed",
            request_id=request_id,
            category=category,
            answered=False,
            guardrail_reason="no_documents_retrieved",
            retrieval_ms=retrieval_ms,
            llm_ms=0.0,
            question_redacted=input_check.redacted_for_logs,
        )
        return AskResponse(
            answered=False,
            answer=ABSTENTION_MESSAGE,
            citations=[],
            confidence="low",
            retrieved_chunks_count=0,
            max_similarity=0.0,
            request_id=request_id,
            retrieval_ms=retrieval_ms,
            llm_ms=0.0,
            guardrail_reason="no_documents_retrieved",
        )

    max_sim = max(c.vector_similarity for c in retrieved)
    max_fts = max(c.fts_rank for c in retrieved)

    # 3. Guardrail de grounding (abstención temprana sin llamar al LLM)
    if max_sim < settings.rag_min_similarity and max_fts < settings.rag_min_fts_rank:
        log_event(
            logger,
            "ask_completed",
            request_id=request_id,
            category=category,
            answered=False,
            guardrail_reason="low_similarity_abstention",
            retrieved_count=len(retrieved),
            max_similarity=round(max_sim, 4),
            retrieval_ms=retrieval_ms,
            llm_ms=0.0,
            question_redacted=input_check.redacted_for_logs,
        )
        return AskResponse(
            answered=False,
            answer=ABSTENTION_MESSAGE,
            citations=[],
            confidence="low",
            retrieved_chunks_count=len(retrieved),
            max_similarity=round(max_sim, 4),
            request_id=request_id,
            retrieval_ms=retrieval_ms,
            llm_ms=0.0,
            guardrail_reason="low_similarity_abstention",
        )

    # 4. Generación estructurada con LLM
    t_llm = time.perf_counter()
    llm_out = llm.generate_answer(input_check.sanitized_question, retrieved)
    llm_ms = round((time.perf_counter() - t_llm) * 1000, 2)

    if isinstance(llm_out, LLMResult):
        raw_answer = llm_out.answer
        input_tokens = llm_out.input_tokens
        output_tokens = llm_out.output_tokens
    else:
        raw_answer = llm_out
        input_tokens = None
        output_tokens = None

    # 5. Guardrail post-LLM: verificación determinista de citas
    verified, post_reason = verify_citations(raw_answer, retrieved)
    total_ms = round((time.perf_counter() - t_start) * 1000, 2)

    log_event(
        logger,
        "ask_completed",
        request_id=request_id,
        category=category,
        answered=verified.answered,
        confidence=verified.confidence,
        citations_count=len(verified.citations),
        retrieved_count=len(retrieved),
        max_similarity=round(max_sim, 4),
        retrieval_ms=retrieval_ms,
        llm_ms=llm_ms,
        total_ms=total_ms,
        input_tokens=input_tokens,
        output_tokens=output_tokens,
        guardrail_reason=post_reason,
        question_redacted=input_check.redacted_for_logs,
    )

    return AskResponse(
        answered=verified.answered,
        answer=verified.answer,
        citations=verified.citations,
        confidence=verified.confidence,
        retrieved_chunks_count=len(retrieved),
        max_similarity=round(max_sim, 4),
        request_id=request_id,
        retrieval_ms=retrieval_ms,
        llm_ms=llm_ms,
        input_tokens=input_tokens,
        output_tokens=output_tokens,
        guardrail_reason=post_reason,
    )
