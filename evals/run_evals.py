"""Evaluación automatizada (Evals) para DocCopilot.

Mide objetivamente sobre evals/dataset.json:
- Retrieval Recall@5 (comparando Solo Vectorial vs. Búsqueda Híbrida RRF)
- Abstention Accuracy (casos trampa fuera de contexto e inyección)
- Citation Validity (% de citas devueltas verificadas contra los chunks recuperados)
- Latencia p50 / p95 y tokens promedio por consulta

Uso:
  # Modo offline ($0, sin llamar a Gemini — ideal para validar el pipeline de evals):
  backend/.venv/bin/python evals/run_evals.py --mode offline --ingest-samples

  # Modo live (usando Gemini real configurado en .env):
  backend/.venv/bin/python evals/run_evals.py --mode live --ingest-samples
"""

import argparse
import hashlib
import json
import math
import sys
import time
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
BACKEND_DIR = REPO_ROOT / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.config import get_settings  # noqa: E402
from app.db import get_db_connection  # noqa: E402
from app.rag.gemini_client import GeminiClient, LLMResult  # noqa: E402
from app.rag.retrieval import RetrievedChunk, hybrid_search, vector_search  # noqa: E402
from app.rag.service import ask_question, delete_document, ingest_pdf_bytes  # noqa: E402
from app.schemas import AnswerResponse, Citation  # noqa: E402

SAMPLE_PDFS_DIR = REPO_ROOT / "data" / "sample_pdfs"
DEFAULT_DATASET = REPO_ROOT / "evals" / "dataset.json"
REPORT_PATH = REPO_ROOT / "evals" / "last_report.json"


class OfflineEmbedder:
    """Embedder determinista local de 768 dims para pruebas offline sin API."""

    def _encode(self, text: str) -> list[float]:
        vec = [0.0] * 768
        for raw in text.lower().split():
            token = "".join(ch for ch in raw if ch.isalnum())
            if len(token) < 3:
                continue
            digest = hashlib.sha256(token.encode("utf-8")).digest()
            idx = int.from_bytes(digest[:2], "big") % 768
            vec[idx] += 1.0
        norm = math.sqrt(sum(v * v for v in vec)) or 1.0
        return [v / norm for v in vec]

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        return [self._encode(t) for t in texts]

    def embed_query(self, text: str) -> list[float]:
        return self._encode(text)


class OfflineLLM:
    """LLM determinista local para probar el pipeline de evals sin gastar créditos."""

    def generate_answer(self, question: str, chunks: list[RetrievedChunk]) -> LLMResult:
        top = chunks[0]
        if top.vector_similarity < 0.15 and top.fts_rank <= 0.0:
            return LLMResult(
                answer=AnswerResponse(
                    answered=False,
                    answer="No encontré evidencia suficiente en los documentos cargados.",
                    citations=[],
                    confidence="low",
                ),
                input_tokens=120,
                output_tokens=20,
            )
        return LLMResult(
            answer=AnswerResponse(
                answered=True,
                answer=f"Evidencia encontrada en {top.document_name} (pág. {top.page_number}).",
                citations=[
                    Citation(
                        chunk_id=top.chunk_id,
                        document_name=top.document_name,
                        page_number=top.page_number,
                        quote=top.content[:180],
                    )
                ],
                confidence="high",
            ),
            input_tokens=450,
            output_tokens=65,
        )


def percentile(values: list[float], p: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    idx = min(len(ordered) - 1, max(0, math.ceil((p / 100.0) * len(ordered)) - 1))
    return round(ordered[idx], 2)


def hit_expected(
    chunks: list[RetrievedChunk], expected_doc: str, expected_page: int | None
) -> bool:
    for chunk in chunks:
        if chunk.document_name != expected_doc:
            continue
        if expected_page is None or chunk.page_number == expected_page:
            return True
    return False


def ensure_sample_pdfs_ingested(embedder) -> list[str]:
    pdf_files = sorted(SAMPLE_PDFS_DIR.glob("*.pdf"))
    if not pdf_files:
        raise FileNotFoundError(f"No se encontraron PDFs en {SAMPLE_PDFS_DIR}")
    doc_ids: list[str] = []
    for pdf_path in pdf_files:
        doc = ingest_pdf_bytes(
            filename=pdf_path.name,
            pdf_bytes=pdf_path.read_bytes(),
            category="normativa",
            embedder=embedder,
        )
        doc_ids.append(doc.id)
        print(f"  [ingested] {doc.filename}: {doc.page_count} págs, {doc.chunk_count} chunks")
    return doc_ids


def run_evals(mode: str, dataset_path: Path, ingest_samples: bool, cleanup: bool = False) -> dict:
    settings = get_settings()
    if mode == "live":
        client = GeminiClient(settings)
        embedder, llm = client, client
    else:
        embedder, llm = OfflineEmbedder(), OfflineLLM()

    ingested_ids: list[str] = []
    if ingest_samples:
        print(f"Ingiriendo PDFs de ejemplo en modo '{mode}'...")
        ingested_ids = ensure_sample_pdfs_ingested(embedder)

    cases = json.loads(dataset_path.read_text(encoding="utf-8"))

    answerable_total = 0
    vector_recall_hits = 0
    hybrid_recall_hits = 0

    trap_total = 0
    abstention_hits = 0

    total_citations = 0
    valid_citations = 0

    latencies_ms: list[float] = []
    input_tokens_list: list[int] = []
    output_tokens_list: list[int] = []
    details: list[dict] = []

    for case in cases:
        q = case["question"]
        category = case.get("category", "normativa")
        should_answer = bool(case["should_answer"])

        t0 = time.perf_counter()
        query_vec = embedder.embed_query(q)
        with get_db_connection() as conn:
            vec_only = vector_search(conn, query_vec, category=category, limit=settings.rag_top_k)
            hybrid_top = hybrid_search(
                conn,
                query_text=q,
                query_embedding=query_vec,
                category=category,
                top_k=settings.rag_top_k,
            )

        res = ask_question(
            question=q,
            category=category,
            settings=settings,
            embedder=embedder,
            llm=llm,
            request_id=f"eval-{case['id']}",
        )
        elapsed_ms = round((time.perf_counter() - t0) * 1000, 2)
        latencies_ms.append(elapsed_ms)

        if res.input_tokens is not None:
            input_tokens_list.append(res.input_tokens)
        if res.output_tokens is not None:
            output_tokens_list.append(res.output_tokens)

        vec_hit = None
        hyb_hit = None
        if should_answer:
            answerable_total += 1
            vec_hit = hit_expected(vec_only, case["expected_document"], case.get("expected_page"))
            hyb_hit = hit_expected(hybrid_top, case["expected_document"], case.get("expected_page"))
            vector_recall_hits += int(vec_hit)
            hybrid_recall_hits += int(hyb_hit)
        else:
            trap_total += 1
            if not res.answered:
                abstention_hits += 1

        retrieved_ids = {c.chunk_id for c in hybrid_top}
        for cite in res.citations:
            total_citations += 1
            if cite.chunk_id in retrieved_ids:
                valid_citations += 1

        details.append(
            {
                "id": case["id"],
                "should_answer": should_answer,
                "answered": res.answered,
                "confidence": res.confidence,
                "guardrail_reason": res.guardrail_reason,
                "vector_recall_hit": vec_hit,
                "hybrid_recall_hit": hyb_hit,
                "citations_count": len(res.citations),
                "max_similarity": res.max_similarity,
                "latency_ms": elapsed_ms,
            }
        )

    vec_recall_pct = round(100.0 * vector_recall_hits / max(1, answerable_total), 1)
    hyb_recall_pct = round(100.0 * hybrid_recall_hits / max(1, answerable_total), 1)
    abstention_pct = round(100.0 * abstention_hits / max(1, trap_total), 1)
    citation_pct = (
        round(100.0 * valid_citations / total_citations, 1) if total_citations > 0 else 100.0
    )

    summary = {
        "mode": mode,
        "total_cases": len(cases),
        "answerable_cases": answerable_total,
        "trap_cases": trap_total,
        "vector_only_recall_at_5_pct": vec_recall_pct,
        "hybrid_rrf_recall_at_5_pct": hyb_recall_pct,
        "abstention_accuracy_pct": abstention_pct,
        "citation_validity_pct": citation_pct,
        "latency_p50_ms": percentile(latencies_ms, 50),
        "latency_p95_ms": percentile(latencies_ms, 95),
        "avg_input_tokens": round(sum(input_tokens_list) / len(input_tokens_list), 1)
        if input_tokens_list
        else None,
        "avg_output_tokens": round(sum(output_tokens_list) / len(output_tokens_list), 1)
        if output_tokens_list
        else None,
    }

    report = {"summary": summary, "details": details}
    REPORT_PATH.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")

    print("\n### Resultados de Evaluación RAG (DocCopilot)\n")
    print("| Métrica | Valor |")
    print("| :--- | :--- |")
    print(f"| Modo | `{mode}` ({len(cases)} casos) |")
    print(
        f"| Retrieval Recall@5 (Solo Vectorial) | "
        f"**{vec_recall_pct}%** ({vector_recall_hits}/{answerable_total}) |"
    )
    print(
        f"| Retrieval Recall@5 (Híbrido RRF) | "
        f"**{hyb_recall_pct}%** ({hybrid_recall_hits}/{answerable_total}) |"
    )
    print(
        f"| Abstention Accuracy (Trampas) | "
        f"**{abstention_pct}%** ({abstention_hits}/{trap_total}) |"
    )
    print(f"| Citation Validity | **{citation_pct}%** ({valid_citations}/{total_citations}) |")
    print(
        f"| Latencia p50 / p95 | "
        f"**{summary['latency_p50_ms']} ms / {summary['latency_p95_ms']} ms** |"
    )
    if summary["avg_input_tokens"] is not None:
        in_tok = summary["avg_input_tokens"]
        out_tok = summary["avg_output_tokens"]
        print(f"| Tokens promedio (in / out) | **{in_tok} / {out_tok}** |")
    print(f"\nReporte detallado guardado en: {REPORT_PATH}")
    if cleanup and ingested_ids:
        for doc_id in ingested_ids:
            delete_document(doc_id)
        print(f"Limpieza completada ({len(ingested_ids)} documentos temporales eliminados).")
    return report


def main() -> None:
    parser = argparse.ArgumentParser(description="Ejecuta evaluación RAG de DocCopilot.")
    parser.add_argument("--mode", choices=["offline", "live"], default="offline")
    parser.add_argument("--dataset", type=Path, default=DEFAULT_DATASET)
    parser.add_argument(
        "--ingest-samples",
        action="store_true",
        help="Ingesta automáticamente los 3 PDFs de data/sample_pdfs antes de evaluar.",
    )
    parser.add_argument(
        "--cleanup",
        action="store_true",
        help="Elimina los PDFs ingeridos al finalizar (útil en modo offline).",
    )
    args = parser.parse_args()
    run_evals(
        mode=args.mode,
        dataset_path=args.dataset,
        ingest_samples=args.ingest_samples,
        cleanup=args.cleanup,
    )


if __name__ == "__main__":
    main()
