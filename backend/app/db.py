from contextlib import contextmanager
from typing import Any

import psycopg
from psycopg.rows import dict_row

from app.config import get_settings


@contextmanager
def get_db_connection():
    settings = get_settings()
    with psycopg.connect(settings.database_url, row_factory=dict_row) as conn:
        yield conn


def check_db_health() -> dict[str, Any]:
    """Verifica conectividad con PostgreSQL y que la extensión pgvector esté activa."""
    with get_db_connection() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT 1 AS ok;")
            cur.execute("SELECT extversion FROM pg_extension WHERE extname = 'vector';")
            row = cur.fetchone()
            return {
                "connected": True,
                "pgvector_version": row["extversion"] if row else None,
            }
