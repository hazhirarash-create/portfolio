from unittest.mock import Mock

from fastapi.testclient import TestClient
from sqlalchemy.exc import OperationalError

from main import app
from routers import health
import logging

def test_liveness_returns_ok():
    with TestClient(app) as client:
        response = client.get("/health/live")

    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_readiness_returns_ready_when_database_responds(db_session, monkeypatch):
    monkeypatch.setattr(health, "engine", db_session.get_bind())

    with TestClient(app) as client:
        response = client.get("/health/ready")

    assert response.status_code == 200
    assert response.json() == {"status": "ready"}


def test_readiness_returns_503_when_database_is_unavailable(
        monkeypatch,
        caplog,
        ):
    fake_engine = Mock()
    fake_engine.connect.side_effect = OperationalError(
        None, None, RuntimeError("database unavailable")
    )
    monkeypatch.setattr(health, "engine", fake_engine)

    with TestClient(app) as client:
        readiness = client.get("/health/ready")
        liveness = client.get("/health/live")

    assert readiness.status_code == 503
    assert readiness.json() == {"status": "not_ready"}
    assert liveness.status_code == 200
    assert liveness.json() == {"status": "ok"}
    fake_engine.connect.assert_called_once_with()

    assert (
        health.__name__,
        logging.WARNING,
        "Database readiness check failed (OperationalError)",
    ) in caplog.record_tuples
