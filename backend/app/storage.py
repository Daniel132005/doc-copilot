import re
from uuid import uuid4

import boto3

from app.config import Settings
from app.db import get_db_connection
from app.schemas import DocumentCategory, PresignResponse

PRESIGN_EXPIRY_SECONDS = 120


def build_s3_key(filename: str, category: DocumentCategory) -> str:
    """Genera una clave S3 segura bajo `uploads/{category}/` garantizando sufijo .pdf."""
    safe_name = re.sub(r"[^A-Za-z0-9._-]", "_", filename)
    if not safe_name.lower().endswith(".pdf"):
        raise ValueError("Solo se permiten archivos PDF (.pdf).")
    return f"uploads/{category}/{uuid4().hex[:12]}_{safe_name}"


def create_presigned_upload(
    filename: str,
    category: DocumentCategory,
    content_type: str,
    settings: Settings,
    s3_client=None,
) -> PresignResponse:
    """Registra el documento como 'pending' y genera una S3 Presigned PUT URL de vida corta."""
    if not filename.lower().endswith(".pdf"):
        raise ValueError("Solo se permiten archivos PDF (.pdf).")

    s3_key = build_s3_key(filename, category)
    client = s3_client or boto3.client("s3", region_name=settings.aws_region)

    upload_url: str = client.generate_presigned_url(
        ClientMethod="put_object",
        Params={
            "Bucket": settings.s3_bucket_name,
            "Key": s3_key,
            "ContentType": content_type,
        },
        ExpiresIn=PRESIGN_EXPIRY_SECONDS,
    )

    with get_db_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO documents (filename, category, s3_key, status)
                VALUES (%s, %s, %s, 'pending')
                RETURNING id::text AS id;
                """,
                (filename, category, s3_key),
            )
            doc_id = cur.fetchone()["id"]
        conn.commit()

    return PresignResponse(
        document_id=doc_id,
        s3_key=s3_key,
        upload_url=upload_url,
        expires_in_seconds=PRESIGN_EXPIRY_SECONDS,
        status="pending",
    )
