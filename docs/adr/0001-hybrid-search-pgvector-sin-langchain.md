# ADR 0001 — Búsqueda Híbrida en PostgreSQL (`pgvector` + `tsvector` + RRF) sin LangChain

- **Estado:** Aceptada
- **Fecha:** 2026-12-28

## Contexto
El copiloto documental necesita responder preguntas sobre normativa contable, fiscal y laboral donde coexisten consultas semánticas (*"impuesto a pagos en dólares"*) y referencias exactas (*"Artículo 27"*, *"SNAT/2011/0071"*). Además, queríamos evitar dependencias "caja negra" que ocultaran el flujo real de recuperación y dificultaran la depuración y los evals.

## Decisión
- Utilizar **PostgreSQL 16** con extensión **`pgvector`** (índice `HNSW`, similitud coseno `<=>`) y **Full-Text Search** nativo en español (`tsvector` + índice `GIN` + `ts_rank`).
- Combinar ambas listas con **Reciprocal Rank Fusion (RRF, `k=60`)** en SQL/Python propio ([`retrieval.py`](../../backend/app/rag/retrieval.py)).
- Integrar el SDK oficial **`google-genai`** directamente sin LangChain.
- Ajustar `chunking` a **`900 chars / 150 overlap`** y **`RAG_TOP_K = 8`** tras detectar dilución de chunks en un PDF narrativo de 12 páginas (Caso #11 de la bitácora).

## Alternativas consideradas
- **Base vectorial dedicada (Pinecone / Qdrant / Weaviate):** agrega otro servicio, credenciales, sincronización de metadatos y costo innecesario para este volumen.
- **Solo búsqueda vectorial:** falla en coincidencias literales de códigos legales, artículos y siglas.
- **LangChain:** acelera prototipos, pero dificulta auditar prompts exactos, tokens, fallos de `tsvector` y verificación determinista de citas.

## Consecuencias / Trade-offs
- **Positivo:** una sola base de datos ACID, 100% `Recall@5` en el *golden dataset* (14/14), `top_k=8 × 900 chars` reduce el tope de contexto frente a `5 × 1600`, cero abstracciones ocultas.
- **Limitación aceptada:** a escala de cientos de miles o millones de chunks habría que evaluar sharding o añadir un *Cross-Encoder reranker* (verificado innecesario hoy porque `Recall@5` ya es 100%).
