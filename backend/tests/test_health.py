from fastapi.testclient import TestClient

from app import main as main_module
from app.schemas import AskRequest


def test_health_ok(monkeypatch):
    monkeypatch.setattr(
        main_module,
        "check_db_health",
        lambda: {"connected": True, "pgvector_version": "0.8.0"},
    )
    client = TestClient(main_module.create_app())
    response = client.get("/health")
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "ok"
    assert body["database_connected"] is True
    assert body["pgvector_version"] == "0.8.0"


def test_ask_request_default_category():
    req = AskRequest(question="¿Cuál es la alícuota del IGTF?")
    assert req.category == "normativa"
