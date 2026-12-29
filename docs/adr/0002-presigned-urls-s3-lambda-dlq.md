# ADR 0002 — Subida vía S3 Presigned PUT URLs e Ingesta Asíncrona con AWS Lambda + SQS DLQ

- **Estado:** Aceptada
- **Fecha:** 2026-12-28

## Contexto
Extraer texto de PDFs, fragmentar en chunks y generar embeddings es una operación lenta y costosa en CPU/RAM. Si los archivos pasan directamente por el servidor FastAPI, la API se bloquea y duplica ancho de banda. Además, los fallos transitorios durante la ingesta no deben perder documentos ni duplicar chunks si AWS reintenta.

## Decisión
- El backend (`POST /documents/presign`, [`storage.py`](../../backend/app/storage.py)) valida tipo y tamaño (máx. 10 MB), crea el registro `pending` y genera una **S3 Presigned PUT URL** con expiración corta (`120s`) bajo `uploads/{category}/{id}_{archivo}.pdf`.
- El navegador sube el PDF **directo a S3** (bucket privado con cifrado `AES256`, bloqueo público total y CORS restringido).
- El evento `s3:ObjectCreated:*` dispara **`lambda_ingest/handler.py`**, diseñada con **idempotencia por `s3_key`** (reemplaza chunks previos en una sola transacción) y **SQS Dead-Letter Queue (DLQ)** con retención de 14 días para capturar fallos persistentes.
- Mantener `STORAGE_MODE=local` como alternativa para despliegues gratuitos sin S3 y `POST /documents/{id}/ingest` para probar el flujo completo con **LocalStack**.

## Alternativas consideradas
- **Subida síncrona multipart en FastAPI para producción:** más simple localmente, pero no escala bien bajo concurrencia ni desacopla el cómputo pesado.
- **S3 público:** descartado por seguridad; los documentos privados nunca deben exponerse públicamente.

## Consecuencias / Trade-offs
- **Positivo:** backend ligero, arquitectura *event-driven* real, trazabilidad por `s3_key` y cero pérdida silenciosa de PDFs gracias a la DLQ.
- **Limitación aceptada:** mayor complejidad de configuración (CORS en S3, permisos IAM separados y consistencia eventual entre `pending` y `ready`).
