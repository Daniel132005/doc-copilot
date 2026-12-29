from functools import lru_cache
from typing import Literal

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=(".env", "../.env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_name: str = "DocCopilot API"
    environment: Literal["local", "staging", "production"] = "local"

    # Base de datos
    database_url: str = "postgresql://doccopilot:doccopilot_dev@localhost:5432/doccopilot"

    # LLM & Embeddings
    llm_provider: Literal["gemini", "openai"] = "gemini"
    gemini_api_key: str | None = None
    openai_api_key: str | None = None
    embedding_model: str = "gemini-embedding-001"
    embedding_dimensions: int = 768
    chat_model: str = "gemini-3.5-flash-lite"

    # Guardrails RAG y Rate Limit
    rag_top_k: int = 8
    rag_min_similarity: float = 0.62
    rag_min_fts_rank: float = 0.20
    max_question_length: int = 500
    rate_limit_max_requests: int = 20
    rate_limit_window_seconds: int = 60

    # AWS / Almacenamiento (AWS_ENDPOINT_URL apunta a LocalStack en local; vacío en AWS real)
    storage_mode: Literal["local", "s3"] = "local"
    aws_region: str = "us-east-1"
    aws_endpoint_url: str | None = None
    s3_bucket_name: str = "doc-copilot-uploads-dev"

    # CORS
    cors_origins: list[str] = ["http://localhost:3000"]


@lru_cache
def get_settings() -> Settings:
    return Settings()
