import logging
from typing import Annotated
from uuid import uuid4

from fastapi import Depends, FastAPI, File, Form, HTTPException, Query, Request, UploadFile
from fastapi.middleware.cors import CORSMiddleware

from app.config import Settings, get_settings
from app.db import check_db_health
from app.observability import configure_json_logging, log_event
from app.rag.gemini_client import EmbeddingProvider, GeminiClient, LLMProvider
from app.rag.guardrails import InMemoryRateLimiter
from app.rag.service import ask_question, delete_document, ingest_pdf_bytes, list_documents
from app.schemas import (
    AskRequest,
    AskResponse,
    DocumentCategory,
    DocumentOut,
    HealthResponse,
    PresignRequest,
    PresignResponse,
)
from app.storage import create_presigned_upload, download_pdf_from_s3, fetch_document_record

configure_json_logging()
logger = logging.getLogger("doc_copilot.api")

MAX_PDF_BYTES = 10 * 1024 * 1024  # 10 MB


def get_gemini_client(settings: Annotated[Settings, Depends(get_settings)]) -> GeminiClient:
    try:
        return GeminiClient(settings)
    except ValueError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc


def get_embedding_provider(
    client: Annotated[GeminiClient, Depends(get_gemini_client)],
) -> EmbeddingProvider:
    return client


def get_llm_provider(
    client: Annotated[GeminiClient, Depends(get_gemini_client)],
) -> LLMProvider:
    return client


def create_app(rate_limiter: InMemoryRateLimiter | None = None) -> FastAPI:
    settings = get_settings()
    limiter = rate_limiter or InMemoryRateLimiter(
        max_requests=settings.rate_limit_max_requests,
        window_seconds=settings.rate_limit_window_seconds,
    )

    app = FastAPI(
        title=settings.app_name,
        version="0.3.0",
        description="Copiloto documental con RAG híbrido, citas verificables y guardrails.",
    )
    app.state.rate_limiter = limiter

    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
        expose_headers=["X-Request-ID", "Retry-After"],
    )

    @app.middleware("http")
    async def attach_request_id(request: Request, call_next):
        request_id = request.headers.get("X-Request-ID") or str(uuid4())
        request.state.request_id = request_id
        response = await call_next(request)
        response.headers["X-Request-ID"] = request_id
        return response

    @app.get("/health", response_model=HealthResponse, tags=["system"])
    def health(
        app_settings: Annotated[Settings, Depends(get_settings)],
    ) -> HealthResponse:
        try:
            db_info = check_db_health()
            return HealthResponse(
                status="ok" if db_info["pgvector_version"] else "degraded",
                service=app_settings.app_name,
                database_connected=db_info["connected"],
                pgvector_version=db_info["pgvector_version"],
                storage_mode=app_settings.storage_mode,
            )
        except Exception as exc:
            log_event(logger, "healthcheck_failed", level=logging.WARNING, error=str(exc))
            return HealthResponse(
                status="degraded",
                service=app_settings.app_name,
                database_connected=False,
                pgvector_version=None,
                storage_mode=app_settings.storage_mode,
            )

    @app.get("/documents", response_model=list[DocumentOut], tags=["documents"])
    def get_documents(
        category: Annotated[DocumentCategory | None, Query()] = None,
    ) -> list[DocumentOut]:
        return list_documents(category=category)

    @app.post("/documents/presign", response_model=PresignResponse, tags=["documents"])
    def presign_document_upload(
        payload: PresignRequest,
        app_settings: Annotated[Settings, Depends(get_settings)],
    ) -> PresignResponse:
        if app_settings.storage_mode != "s3":
            raise HTTPException(
                status_code=501,
                detail=(
                    "Presigned URLs de S3 requieren STORAGE_MODE=s3. "
                    "En local usa POST /documents/upload."
                ),
            )
        try:
            return create_presigned_upload(
                filename=payload.filename,
                category=payload.category,
                content_type=payload.content_type,
                settings=app_settings,
            )
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.post("/documents/{document_id}/ingest", response_model=DocumentOut, tags=["documents"])
    def ingest_from_s3(
        request: Request,
        document_id: str,
        app_settings: Annotated[Settings, Depends(get_settings)],
        embedder: Annotated[EmbeddingProvider, Depends(get_embedding_provider)],
    ) -> DocumentOut:
        """Simula el trigger S3->Lambda en LocalStack: lee el PDF desde S3 y lo indexa."""
        if app_settings.storage_mode != "s3":
            raise HTTPException(
                status_code=501,
                detail="Ingesta desde S3 requiere STORAGE_MODE=s3.",
            )
        record = fetch_document_record(document_id)
        if record is None:
            raise HTTPException(status_code=404, detail="Documento no encontrado.")

        pdf_bytes = download_pdf_from_s3(record["s3_key"], settings=app_settings)
        return ingest_pdf_bytes(
            filename=record["filename"],
            pdf_bytes=pdf_bytes,
            category=record["category"],
            embedder=embedder,
            s3_key=record["s3_key"],
            request_id=getattr(request.state, "request_id", None),
        )

    @app.post("/documents/upload", response_model=DocumentOut, tags=["documents"])
    async def upload_document(
        request: Request,
        file: Annotated[UploadFile, File(...)],
        embedder: Annotated[EmbeddingProvider, Depends(get_embedding_provider)],
        category: Annotated[DocumentCategory, Form()] = "normativa",
    ) -> DocumentOut:
        filename = file.filename or "documento.pdf"
        if not filename.lower().endswith(".pdf"):
            raise HTTPException(status_code=400, detail="Solo se permiten archivos PDF (.pdf).")

        pdf_bytes = await file.read()
        if not pdf_bytes:
            raise HTTPException(status_code=400, detail="El archivo PDF está vacío.")
        if len(pdf_bytes) > MAX_PDF_BYTES:
            raise HTTPException(status_code=413, detail="El PDF supera el límite de 10 MB.")

        try:
            return ingest_pdf_bytes(
                filename=filename,
                pdf_bytes=pdf_bytes,
                category=category,
                embedder=embedder,
                request_id=getattr(request.state, "request_id", None),
            )
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

    @app.delete("/documents/{document_id}", status_code=204, tags=["documents"])
    def remove_document(document_id: str) -> None:
        if not delete_document(document_id):
            raise HTTPException(status_code=404, detail="Documento no encontrado.")

    @app.post("/ask", response_model=AskResponse, tags=["rag"])
    def ask(
        request: Request,
        payload: AskRequest,
        app_settings: Annotated[Settings, Depends(get_settings)],
        embedder: Annotated[EmbeddingProvider, Depends(get_embedding_provider)],
        llm: Annotated[LLMProvider, Depends(get_llm_provider)],
    ) -> AskResponse:
        client_ip = request.client.host if request.client else "unknown"
        allowed, retry_after = limiter.check(client_ip)
        request_id = getattr(request.state, "request_id", None)

        if not allowed:
            log_event(
                logger,
                "rate_limit_exceeded",
                level=logging.WARNING,
                request_id=request_id,
                client_ip=client_ip,
                retry_after=retry_after,
            )
            raise HTTPException(
                status_code=429,
                detail="Límite de consultas temporal alcanzado. Intenta de nuevo en unos segundos.",
                headers={"Retry-After": str(retry_after)},
            )

        return ask_question(
            question=payload.question,
            category=payload.category,
            settings=app_settings,
            embedder=embedder,
            llm=llm,
            request_id=request_id,
        )

    return app


app = create_app()
