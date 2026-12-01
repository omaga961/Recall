from fastapi.testclient import TestClient

from app.db import database_is_up
from app.main import app


def test_healthz_returns_ok_when_database_answers(client):
    response = client.get("/healthz")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_healthz_returns_503_when_database_is_down():
    app.dependency_overrides[database_is_up] = lambda: False
    try:
        response = TestClient(app).get("/healthz")
    finally:
        app.dependency_overrides.clear()
    assert response.status_code == 503
    assert response.json() == {"status": "unavailable"}


def test_database_is_up_is_false_when_pool_is_not_open():
    # Outside the app's lifespan the pool is closed, which must read as "unhealthy", not crash.
    assert database_is_up() is False
