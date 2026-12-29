import re
from dataclasses import dataclass
from io import BytesIO

from pypdf import PdfReader


@dataclass(frozen=True)
class PageText:
    page_number: int
    text: str


@dataclass(frozen=True)
class TextChunk:
    chunk_index: int
    page_number: int
    content: str


def normalize_whitespace(text: str) -> str:
    """Limpia espacios redundantes conservando saltos de párrafo."""
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def extract_pdf_pages(pdf_bytes: bytes) -> list[PageText]:
    """Extrae texto de un PDF página por página preservando el número de página (1-indexed)."""
    reader = PdfReader(BytesIO(pdf_bytes))
    pages: list[PageText] = []
    for idx, page in enumerate(reader.pages, start=1):
        raw_text = page.extract_text() or ""
        cleaned = normalize_whitespace(raw_text)
        if cleaned:
            pages.append(PageText(page_number=idx, text=cleaned))
    return pages


def _split_long_text(text: str, max_chars: int, overlap_chars: int) -> list[str]:
    """Divide texto en ventanas con solapamiento intentando cortar en límites de oración/palabra."""
    if len(text) <= max_chars:
        return [text]

    pieces: list[str] = []
    start = 0
    text_len = len(text)

    while start < text_len:
        end = min(start + max_chars, text_len)
        if end < text_len:
            # Preferir corte en fin de párrafo, oración o espacio
            boundary = max(
                text.rfind("\n\n", start + max_chars // 2, end),
                text.rfind(". ", start + max_chars // 2, end),
                text.rfind(" ", start + max_chars // 2, end),
            )
            if boundary > start:
                end = boundary + (1 if text[boundary] == "." else 0)

        chunk_str = text[start:end].strip()
        if chunk_str:
            pieces.append(chunk_str)

        if end >= text_len:
            break

        next_start = max(end - overlap_chars, start + 1)
        # Avanzar al inicio de la siguiente palabra si caímos en medio de una
        if next_start > 0 and next_start < text_len and not text[next_start - 1].isspace():
            space_idx = text.find(" ", next_start, end)
            if space_idx != -1:
                next_start = space_idx + 1
        start = next_start

    return pieces


def chunk_pages(
    pages: list[PageText],
    max_chars: int = 1600,
    overlap_chars: int = 200,
) -> list[TextChunk]:
    """Convierte páginas extraídas en chunks ordenados preservando page_number y overlap."""
    if max_chars <= 0:
        raise ValueError("max_chars debe ser mayor que 0")
    if overlap_chars < 0 or overlap_chars >= max_chars:
        raise ValueError("overlap_chars debe estar entre 0 y max_chars - 1")

    chunks: list[TextChunk] = []
    chunk_index = 0

    for page in pages:
        cleaned = normalize_whitespace(page.text)
        if not cleaned:
            continue
        for piece in _split_long_text(cleaned, max_chars=max_chars, overlap_chars=overlap_chars):
            chunks.append(
                TextChunk(
                    chunk_index=chunk_index,
                    page_number=page.page_number,
                    content=piece,
                )
            )
            chunk_index += 1

    return chunks
