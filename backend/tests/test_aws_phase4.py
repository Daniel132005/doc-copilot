import sys
from pathlib import Path

from fastapi.testclient import TestClient

from app.config import Settings, get_settings
from app.main import create_app
from app.storage import build_s3_key

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT / "lambda_ingest") not in sys.path:
    sys.path.insert(0, str(REPO_ROOT / "lambda_ingest"))

import handler as lambda_handler_module  # noqa: E402

SAMPLE_PDF = REPO_ROOT / "data" / "sample_pdfs" / "guia_igtf_divisas.pdf"


def test_build_s3_key_sanitizes_and_scopes_by_category():
    key = build_s3_key("Guía IVA 2026 (final).pdf", "normativa")
    assert key.startswith("uploads/normativa/")
    assert key.endswith(".pdf")
    assert " " not in key

    rb_key = build_s3_key("deploy_rollback.pdf", "runbooks")
    assert rb_key.startswith("uploads/runbooks/")


def test_presign_returns_501_when_storage_mode_is_local():
    app = create_app()
    app.dependency_overrides[get_settings] = lambda: Settings(storage_mode="local")
    client = TestClient(app)

    res = client.post(
        "/documents/presign",
        json={
            "filename": "ley_iva.pdf",
            "category": "normativa",
            "content_type": "application/pdf",
            "size_bytes": 1024,
        },
    )
    assert res.status_code == 501


def test_lambda_infer_category_from_s3_key():
    assert lambda_handler_module.infer_category_from_key("uploads/normativa/a.pdf") == "normativa"
    assert lambda_handler_module.infer_category_from_key("uploads/runbooks/b.pdf") == "runbooks"
    assert lambda_handler_module.infer_category_from_key("otros/c.pdf") == "normativa"


def test_lambda_extract_and_chunk_sample_pdf():
    pages, chunks = lambda_handler_module.extract_and_chunk_pdf(SAMPLE_PDF.read_bytes())
    assert pages == 3
    assert len(chunks) >= 3
    assert chunks[0].page_number == 1
    assert "IGTF" in chunks[0].content
