# ADR 0003 — Guardrails Deterministas en 3 Capas y Calibración Empírica de Similitud (`0.62`)

- **Estado:** Aceptada
- **Fecha:** 2026-12-28

## Contexto
Un LLM por sí solo puede inventar citas, responder con su memoria general o obedecer instrucciones maliciosas (*prompt injection*). En pruebas reales con `gemini-embedding-001`, descubrimos dos fenómenos críticos:
1. El fallback `OR` de `tsvector` dejaba pasar preguntas trampa por una sola palabra accidental (`fts_rank ≈ 0.06`).
2. Por anisotropía del espacio vectorial en español, consultas sin relación (*Messi*, *Bitcoin*, *arepas*, *401k*) arrojaban similitud de **`54.3%–57.6%`**, mientras que las preguntas reales oscilaron entre **`68.4%–79.7%`**.

## Decisión
Implementar guardrails testeables en **3 capas** ([`guardrails.py`](../../backend/app/rag/guardrails.py)):
1. **Pre-LLM:** sanitización, límite de 500 caracteres, *rate limiting* por IP (`20 req / 60s`), redacción de **PII** en logs y bloqueo de patrones de *prompt injection* / escape de `</context>`.
2. **Grounding / Retrieval:** corte temprano sin llamar al LLM cuando `max_similarity < 0.62` **y** `max_fts < 0.20` (brecha limpia de 10.8 pts medida en [`evals/last_report.json`](../../evals/last_report.json)).
3. **Post-LLM:** *Structured Outputs* con Pydantic y **verificación determinista de citas** (cada `chunk_id` citado debe existir en el `top_k` recuperado).

Además, se agregó **Exponential Backoff + Jitter** en [`gemini_client.py`](../../backend/app/rag/gemini_client.py) para absorber picos transitorios `503`/`429`.

## Alternativas consideradas
- **Confiar solo en el system prompt:** frágil ante *prompt injection* y desperdicia tokens en preguntas claramente fuera de dominio.
- **Usar un Cross-Encoder reranker desde el día 1:** añade latencia (~200–600 ms), costo/RAM y otra dependencia cuando `Recall@5` ya es 100%.

## Consecuencias / Trade-offs
- **Positivo:** **100% `Abstention Accuracy`**, **100% `Citation Validity`**, ahorro total de tokens en preguntas fuera de tema (~30 ms de respuesta en Postgres).
- **Limitación aceptada:** `0.62` es específico de `gemini-embedding-001`; al cambiar de modelo de embeddings debe recalibrarse con `evals/run_evals.py --mode live`.
