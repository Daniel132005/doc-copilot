from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field

DocumentCategory = Literal["normativa", "runbooks"]
DocumentStatus = Literal["pending", "processing", "ready", "failed"]


class HealthResponse(BaseModel):
    status: Literal["ok", "degraded"]
    service: str
    database_connected: bool
    pgvector_version: str | None = None
    storage_mode: Literal["local", "s3"] = "local"


class DocumentOut(BaseModel):
    id: str
    filename: str
    category: DocumentCategory
    status: DocumentStatus
    page_count: int | None = None
    chunk_count: int = 0
    error_message: str | None = None
    created_at: datetime


class Citation(BaseModel):
    chunk_id: str
    document_name: str
    page_number: int | None = None
    quote: str


class AskRequest(BaseModel):
    question: str = Field(..., min_length=3, max_length=500)
    category: DocumentCategory = "normativa"


class AnswerResponse(BaseModel):
    answered: bool
    answer: str
    citations: list[Citation] = Field(default_factory=list)
    confidence: Literal["high", "medium", "low"]


class AskResponse(AnswerResponse):
    retrieved_chunks_count: int = 0
    max_similarity: float = 0.0
    request_id: str | None = None
    retrieval_ms: float | None = None
    llm_ms: float | None = None
    input_tokens: int | None = None
    output_tokens: int | None = None
    guardrail_reason: str | None = None


class PresignRequest(BaseModel):
    filename: str = Field(..., min_length=5, max_length=200)
    category: DocumentCategory = "normativa"
    content_type: Literal["application/pdf"] = "application/pdf"
    size_bytes: int = Field(..., gt=0, le=10 * 1024 * 1024)


class PresignResponse(BaseModel):
    document_id: str
    s3_key: str
    upload_url: str
    expires_in_seconds: int
    status: DocumentStatus = "pending"
