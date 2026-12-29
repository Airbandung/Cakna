import psycopg2
from fastapi import FastAPI
from fastapi.testclient import TestClient

from api.middleware import get_cors_allowed_origins, register_middleware


def _build_test_app() -> FastAPI:
    app = FastAPI()
    register_middleware(app)

    @app.get("/ok")
    def ok():
        return {"status": "ok"}

    @app.get("/boom")
    def boom():
        raise RuntimeError("sensitive internal detail")

    @app.get("/db-down")
    def db_down():
        raise psycopg2.OperationalError("connection refused")

    return app


def test_cors_origins_defaults_and_env_override(monkeypatch) -> None:
    monkeypatch.delenv("CORS_ALLOWED_ORIGINS", raising=False)
    assert get_cors_allowed_origins() == [
        "http://127.0.0.1:8501",
        "http://localhost:8501",
    ]

    monkeypatch.setenv(
        "CORS_ALLOWED_ORIGINS",
        "https://cakna.dev, https://app.cakna.dev ,",
    )
    assert get_cors_allowed_origins() == [
        "https://cakna.dev",
        "https://app.cakna.dev",
    ]


def test_request_id_and_security_headers_are_attached() -> None:
    client = TestClient(_build_test_app())

    response = client.get("/ok")
    assert response.status_code == 200
    assert response.headers["X-Request-ID"]
    assert response.headers["X-Content-Type-Options"] == "nosniff"
    assert response.headers["Referrer-Policy"] == "no-referrer"

    custom = client.get("/ok", headers={"X-Request-ID": "trace-123_abc"})
    assert custom.headers["X-Request-ID"] == "trace-123_abc"

    invalid = client.get("/ok", headers={"X-Request-ID": "bad value!"})
    assert invalid.headers["X-Request-ID"] != "bad value!"


def test_cors_allows_configured_origin_and_blocks_unknown(monkeypatch) -> None:
    monkeypatch.setenv("CORS_ALLOWED_ORIGINS", "https://cakna.dev")
    client = TestClient(_build_test_app())

    allowed = client.get("/ok", headers={"Origin": "https://cakna.dev"})
    assert allowed.headers["access-control-allow-origin"] == "https://cakna.dev"

    blocked = client.get("/ok", headers={"Origin": "https://evil.example"})
    assert "access-control-allow-origin" not in blocked.headers


def test_exception_handlers_hide_internal_errors() -> None:
    client = TestClient(_build_test_app(), raise_server_exceptions=False)

    err = client.get("/boom", headers={"X-Request-ID": "req-500"})
    assert err.status_code == 500
    assert err.json() == {
        "detail": "Internal server error.",
        "request_id": "req-500",
    }
    assert "sensitive internal detail" not in err.text
    assert err.headers["X-Request-ID"] == "req-500"
    assert err.headers["X-Content-Type-Options"] == "nosniff"

    db_err = client.get("/db-down", headers={"X-Request-ID": "req-503"})
    assert db_err.status_code == 503
    assert db_err.json() == {
        "detail": "Database temporarily unavailable.",
        "request_id": "req-503",
    }
    assert "connection refused" not in db_err.text
