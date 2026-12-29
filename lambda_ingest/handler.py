import json
import logging
from typing import Any
from urllib.parse import unquote_plus

logger = logging.getLogger("doc_copilot.lambda_ingest")
logger.setLevel(logging.INFO)


def _log_json(level: str, event_name: str, **fields: Any) -> None:
    payload = {"level": level, "event": event_name, **fields}
    logger.info(json.dumps(payload, ensure_ascii=False))


def lambda_handler(event: dict[str, Any], context: Any) -> dict[str, Any]:
    """
    Entrypoint disparado por eventos S3 (s3:ObjectCreated:*).

    Flujo planificado (Fase 1 -> Fase 4):
    1. Extraer bucket y s3_key de cada record del evento S3.
    2. Validar idempotencia en tabla `documents` usando `s3_key`.
    3. Descargar PDF desde S3 y extraer texto preservando `page_number`.
    4. Aplicar chunking con overlap (500-700 tokens, 10-15% overlap).
    5. Generar embeddings en lote e insertar en `document_chunks` en una transacción.
    6. Actualizar `documents.status = 'ready'` (o `'failed'` con `error_message`).
    """
    records = event.get("Records", [])
    processed: list[dict[str, str]] = []

    for record in records:
        s3_info = record.get("s3", {})
        bucket = s3_info.get("bucket", {}).get("name", "")
        raw_key = s3_info.get("object", {}).get("key", "")
        s3_key = unquote_plus(raw_key)

        _log_json(
            "INFO",
            "s3_object_received",
            bucket=bucket,
            s3_key=s3_key,
            request_id=getattr(context, "aws_request_id", "local"),
        )
        processed.append({"bucket": bucket, "s3_key": s3_key})

    return {"statusCode": 200, "processed": processed}
