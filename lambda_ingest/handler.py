import json
import logging
import os
import random
import re
import time
from dataclasses import dataclass
from io import BytesIO
from typing import Any
from urllib.parse import unquote_plus

import boto3
import psycopg
from google import genai
from google.genai import errors as genai_errors
from google.genai import types
from psycopg.rows import dict_row
from pypdf import PdfReader

logger = logging.getLogger("doc_copilot.lambda_ingest")
logger.setLevel(logging.INFO)

TRANSIENT_HTTP_CODES = {429, 500, 503, 504}


@dataclass(frozen=True)
class Chunk:
    chunk_index: int
    page_number: int
    content: str


def _log_json(level: str, event_name: str, **fields: Any) -> None:
    payload = {"level": level, "event": event_name, **fields}
    log_fn = logger.error if level == "ERROR" else logger.info
    log_fn(json.dumps(payload, ensure_ascii=False, default=str))


def infer_category_from_key(s3_key: str) -> str:
    """Extrae el dominio ('normativa' o 'runbooks') desde `uploads/{category}/archivo.pdf`."""
    parts = s3_key.split("/")
    if len(parts) >= 3 and parts[0] == "uploads" and parts[1] in {"normativa", "runbooks"}:
        return parts[1]
    return "normativa"


def _normalize_whitespace(text: str) -> str:
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def extract_and_chunk_pdf(
    pdf_bytes: bytes, max_chars: int = 1600, overlap_chars: int = 200
) -> tuple[int, list[Chunk]]:
    """Extrae texto por página y divide en chunks con solapamiento preservando page_number."""
    reader = PdfReader(BytesIO(pdf_bytes))
    chunks: list[Chunk] = []
    chunk_index = 0
    non_empty_pages = 0

    for page_num, page in enumerate(reader.pages, start=1):
        cleaned = _normalize_whitespace(page.extract_text() or "")
        if not cleaned:
            continue
        non_empty_pages += 1

        start = 0
        text_len = len(cleaned)
        while start < text_len:
            end = min(start + max_chars, text_len)
            if end < text_len:
                boundary = max(
                    cleaned.rfind("\n\n", start + max_chars // 2, end),
                    cleaned.rfind(". ", start + max_chars // 2, end),
                    cleaned.rfind(" ", start + max_chars // 2, end),
                )
                if boundary > start:
                    end = boundary + (1 if cleaned[boundary] == "." else 0)
            piece = cleaned[start:end].strip()
            if piece:
                chunks.append(Chunk(chunk_index=chunk_index, page_number=page_num, content=piece))
                chunk_index += 1
            if end >= text_len:
                break
            next_start = max(end - overlap_chars, start + 1)
            if next_start > 0 and next_start < text_len and not cleaned[next_start - 1].isspace():
                space_idx = cleaned.find(" ", next_start, end)
                if space_idx != -1:
                    next_start = space_idx + 1
            start = next_start

    return non_empty_pages, chunks


def _format_vector_literal(embedding: list[float]) -> str:
    return "[" + ",".join(f"{val:.8f}" for val in embedding) + "]"


def _embed_batch_with_retry(
    client: genai.Client,
    model: str,
    dimensions: int,
    texts: list[str],
    max_attempts: int = 4,
) -> list[list[float]]:
    all_vectors: list[list[float]] = []
    for start in range(0, len(texts), 50):
        batch = texts[start : start + 50]
        for attempt in range(1, max_attempts + 1):
            try:
                response = client.models.embed_content(
                    model=model,
                    contents=batch,
                    config=types.EmbedContentConfig(
                        task_type="RETRIEVAL_DOCUMENT",
                        output_dimensionality=dimensions,
                    ),
                )
                if not response.embeddings:
                    raise RuntimeError("Gemini no devolvió embeddings.")
                all_vectors.extend(list(emb.values) for emb in response.embeddings)
                break
            except (genai_errors.ServerError, genai_errors.ClientError) as exc:
                code = getattr(exc, "code", None)
                if code not in TRANSIENT_HTTP_CODES or attempt == max_attempts:
                    raise
                delay = min(15.0, 1.5 * (2 ** (attempt - 1)))
                time.sleep(delay + random.uniform(0.0, 0.5 * delay))
    return all_vectors


def process_s3_pdf_record(
    bucket: str,
    s3_key: str,
    *,
    s3_client,
    db_url: str,
    gemini_client: genai.Client,
    embedding_model: str = "gemini-embedding-001",
    embedding_dimensions: int = 768,
    request_id: str = "local",
) -> dict[str, Any]:
    """Procesa un PDF de S3 de forma idempotente (actualiza DB o falla para enviar a SQS DLQ)."""
    t0 = time.perf_counter()
    category = infer_category_from_key(s3_key)
    filename = s3_key.rsplit("/", 1)[-1]

    with psycopg.connect(db_url, row_factory=dict_row) as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO documents (filename, category, s3_key, status)
                VALUES (%s, %s, %s, 'processing')
                ON CONFLICT (s3_key) DO UPDATE
                  SET status = 'processing',
                      error_message = NULL,
                      updated_at = now()
                RETURNING id::text AS id;
                """,
                (filename, category, s3_key),
            )
            document_id = cur.fetchone()["id"]
        conn.commit()

    try:
        s3_obj = s3_client.get_object(Bucket=bucket, Key=s3_key)
        pdf_bytes = s3_obj["Body"].read()

        page_count, chunks = extract_and_chunk_pdf(pdf_bytes)
        if not chunks:
            raise ValueError("El PDF descargado de S3 no contiene texto extraíble.")

        embeddings = _embed_batch_with_retry(
            gemini_client,
            model=embedding_model,
            dimensions=embedding_dimensions,
            texts=[c.content for c in chunks],
        )

        with psycopg.connect(db_url, row_factory=dict_row) as conn:
            with conn.cursor() as cur:
                # Idempotencia: reemplaza chunks previos si AWS reintenta el mismo evento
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
                    WHERE id = %s;
                    """,
                    (page_count, document_id),
                )
            conn.commit()

        elapsed_ms = round((time.perf_counter() - t0) * 1000, 2)
        _log_json(
            "INFO",
            "lambda_document_ingested",
            request_id=request_id,
            bucket=bucket,
            s3_key=s3_key,
            document_id=document_id,
            category=category,
            page_count=page_count,
            chunk_count=len(chunks),
            elapsed_ms=elapsed_ms,
        )
        return {
            "bucket": bucket,
            "s3_key": s3_key,
            "document_id": document_id,
            "page_count": page_count,
            "chunk_count": len(chunks),
        }
    except Exception as exc:
        _log_json(
            "ERROR",
            "lambda_ingest_failed",
            request_id=request_id,
            bucket=bucket,
            s3_key=s3_key,
            document_id=document_id,
            error=str(exc)[:300],
        )
        with psycopg.connect(db_url, row_factory=dict_row) as conn:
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
        # Re-lanzar permite que AWS Lambda reintente y envíe el evento a la SQS DLQ si persiste
        raise


def lambda_handler(event: dict[str, Any], context: Any) -> dict[str, Any]:
    """Entrypoint disparado por eventos S3 (`s3:ObjectCreated:*`)."""
    records = event.get("Records", [])
    request_id = getattr(context, "aws_request_id", "local")
    db_url = os.environ["DATABASE_URL"]
    gemini_api_key = os.environ["GEMINI_API_KEY"]
    embedding_model = os.environ.get("EMBEDDING_MODEL", "gemini-embedding-001")
    embedding_dimensions = int(os.environ.get("EMBEDDING_DIMENSIONS", "768"))

    s3_client = boto3.client("s3")
    gemini_client = genai.Client(api_key=gemini_api_key)

    processed: list[dict[str, Any]] = []
    for record in records:
        s3_info = record.get("s3", {})
        bucket = s3_info.get("bucket", {}).get("name", "")
        s3_key = unquote_plus(s3_info.get("object", {}).get("key", ""))
        if not s3_key.lower().endswith(".pdf"):
            _log_json("INFO", "s3_object_skipped_non_pdf", bucket=bucket, s3_key=s3_key)
            continue

        _log_json("INFO", "s3_object_received", bucket=bucket, s3_key=s3_key, request_id=request_id)
        result = process_s3_pdf_record(
            bucket,
            s3_key,
            s3_client=s3_client,
            db_url=db_url,
            gemini_client=gemini_client,
            embedding_model=embedding_model,
            embedding_dimensions=embedding_dimensions,
            request_id=request_id,
        )
        processed.append(result)

    return {"statusCode": 200, "processed": processed}
