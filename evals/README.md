# Evals — Evaluación Automatizada del RAG

En la Fase 2, reemplaza o amplía `dataset.example.json` a `dataset.json` con **15–20 casos reales** basados en los PDFs normativos que cargues:

- **12–15 preguntas respondibles** (incluyendo artículos exactos y preguntas semánticas sin usar el término literal).
- **3–5 preguntas trampa** (temas fuera de los documentos e intentos de *prompt injection*) donde `should_answer = false`.

## Métricas objetivo
- **Retrieval Recall@5:** el fragmento correcto aparece entre los 5 recuperados por búsqueda híbrida (RRF).
- **Abstention Accuracy:** 100% en preguntas fuera de contexto.
- **Citation Validity:** 100% de `chunk_id` devueltos existen realmente en los `top_k` recuperados.
- **Latencia p50 / p95** y tokens promedio por consulta.
