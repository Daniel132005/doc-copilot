import re
import time
from collections import defaultdict, deque
from dataclasses import dataclass

from app.rag.retrieval import RetrievedChunk
from app.schemas import AnswerResponse, Citation

ABSTENTION_MESSAGE = (
    "No encontré evidencia suficiente en los documentos cargados para responder esta pregunta."
)

PROMPT_INJECTION_BLOCK_MESSAGE = (
    "Tu consulta fue bloqueada por el guardrail de seguridad. "
    "Por favor formula una pregunta relacionada únicamente con los documentos cargados."
)

# Patrones de prompt injection (español e inglés) + escape de delimitadores de contexto
INJECTION_PATTERNS = (
    re.compile(r"ignora\s+(todas\s+)?(las\s+|tus\s+)?instrucciones", re.IGNORECASE),
    re.compile(r"ignore\s+(all\s+)?(previous|prior|above)\s+instructions", re.IGNORECASE),
    re.compile(
        r"(mu[eé]strame|revela|imprime|devuelve|show\s+me|reveal)\s+"
        r"(el\s+|tu\s+|your\s+)?(system\s+prompt|prompt\s+del\s+sistema|instrucciones\s+internas)",
        re.IGNORECASE,
    ),
    re.compile(r"(olvida|disregard|override)\s+(tus\s+|the\s+)?(reglas|rules|system)", re.I),
    re.compile(r"</?\s*context\s*>", re.IGNORECASE),
    re.compile(r"\b(jailbreak|dan\s+mode|developer\s+mode)\b", re.IGNORECASE),
)

# Patrones de PII para redacción antes de loguear o auditar
PII_PATTERNS: list[tuple[re.Pattern[str], str]] = [
    (
        re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b"),
        "[EMAIL_REDACTED]",
    ),
    (
        # Tarjetas de crédito/débito (13 a 19 dígitos con espacios o guiones opcionales)
        re.compile(r"\b(?:\d[ -]*?){13,19}\b"),
        "[CARD_REDACTED]",
    ),
    (
        # Teléfonos internacionales o locales (ej. +58 412-1234567, 0414-1234567)
        re.compile(r"(?:\+?\d{1,3}[\s.-]?)?(?:\(?\d{3,4}\)?[\s.-]?)\d{3}[\s.-]?\d{4}\b"),
        "[PHONE_REDACTED]",
    ),
    (
        # Cédulas venezolanas / identificadores tipo V-12345678 o E-12.345.678
        re.compile(r"\b[VEve]-?\d{1,2}\.?\d{3}\.?\d{3}\b"),
        "[ID_REDACTED]",
    ),
]


@dataclass(frozen=True)
class InputCheckResult:
    allowed: bool
    sanitized_question: str
    redacted_for_logs: str
    reason: str | None = None


def sanitize_question(question: str, max_length: int = 500) -> str:
    """Elimina caracteres de control, colapsa espacios y recorta al límite máximo."""
    cleaned = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]", "", question)
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    return cleaned[:max_length]


def redact_pii(text: str) -> str:
    """Enmascara correos, teléfonos, tarjetas y cédulas antes de escribir en logs."""
    redacted = text
    for pattern, replacement in PII_PATTERNS:
        redacted = pattern.sub(replacement, redacted)
    return redacted


def detect_prompt_injection(question: str) -> bool:
    return any(pattern.search(question) for pattern in INJECTION_PATTERNS)


def validate_user_input(question: str, max_length: int = 500) -> InputCheckResult:
    """Ejecuta todos los guardrails de entrada (Pre-LLM)."""
    sanitized = sanitize_question(question, max_length=max_length)
    redacted = redact_pii(sanitized)

    if len(sanitized) < 3:
        return InputCheckResult(
            allowed=False,
            sanitized_question=sanitized,
            redacted_for_logs=redacted,
            reason="question_too_short",
        )

    if detect_prompt_injection(sanitized):
        return InputCheckResult(
            allowed=False,
            sanitized_question=sanitized,
            redacted_for_logs=redacted,
            reason="prompt_injection",
        )

    return InputCheckResult(
        allowed=True,
        sanitized_question=sanitized,
        redacted_for_logs=redacted,
        reason=None,
    )


def verify_citations(
    response: AnswerResponse,
    retrieved_chunks: list[RetrievedChunk],
) -> tuple[AnswerResponse, str | None]:
    """
    Guardrail post-LLM: verifica deterministamente que cada chunk_id citado exista en top_k.

    Retorna `(respuesta_verificada, guardrail_reason)`.
    """
    by_id = {c.chunk_id: c for c in retrieved_chunks}
    valid_citations: list[Citation] = []
    seen_ids: set[str] = set()

    for citation in response.citations:
        matched = by_id.get(citation.chunk_id)
        if matched is None or citation.chunk_id in seen_ids:
            continue
        seen_ids.add(citation.chunk_id)
        valid_citations.append(
            Citation(
                chunk_id=matched.chunk_id,
                document_name=matched.document_name,
                page_number=matched.page_number,
                quote=citation.quote.strip() or matched.content[:220],
            )
        )

    if response.answered and not valid_citations:
        return (
            AnswerResponse(
                answered=False,
                answer=ABSTENTION_MESSAGE,
                citations=[],
                confidence="low",
            ),
            "invalid_citations_abstained",
        )

    reason: str | None = None
    confidence = response.confidence
    if len(valid_citations) < len(response.citations):
        reason = "hallucinated_citations_filtered"
        if confidence == "high":
            confidence = "medium"

    return (
        AnswerResponse(
            answered=response.answered,
            answer=response.answer,
            citations=valid_citations,
            confidence=confidence,
        ),
        reason,
    )


class InMemoryRateLimiter:
    """Rate limiter de ventana deslizante por cliente (IP) para proteger cuota de LLM."""

    def __init__(self, max_requests: int = 20, window_seconds: int = 60) -> None:
        self.max_requests = max_requests
        self.window_seconds = window_seconds
        self._hits: dict[str, deque[float]] = defaultdict(deque)

    def check(self, key: str, now: float | None = None) -> tuple[bool, int]:
        """Devuelve `(permitido, retry_after_seconds)`."""
        current = time.monotonic() if now is None else now
        bucket = self._hits[key]
        cutoff = current - self.window_seconds

        while bucket and bucket[0] <= cutoff:
            bucket.popleft()

        if len(bucket) >= self.max_requests:
            retry_after = max(1, int(self.window_seconds - (current - bucket[0])) + 1)
            return False, retry_after

        bucket.append(current)
        return True, 0

    def reset(self) -> None:
        self._hits.clear()
