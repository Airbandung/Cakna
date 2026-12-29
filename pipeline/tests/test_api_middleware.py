import psycopg2
import pytest
from fastapi import FastAPI, Request
from fastapi.testclient import TestClient

from api.middleware import (
    clear_api_cache,
    get_cors_allowed_origins,
    register_middleware,
)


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


def test_ttl_cache_sets_cache_control_and_serves_hits(monkeypatch) -> None:
    clear_api_cache()
    monkeypatch.setenv("API_CACHE_TTL_SECONDS", "120")
    calls = {"count": 0}
    app = FastAPI()
    register_middleware(app)

    @app.get("/api/dashboard")
    def dashboard():
        calls["count"] += 1
        return {"count": calls["count"]}

    client = TestClient(app)
    first = client.get("/api/dashboard")
    second = client.get("/api/dashboard")

    assert first.status_code == 200
    assert first.headers["X-Cache"] == "MISS"
    assert first.headers["Cache-Control"] == "public, max-age=120"
    assert first.json() == {"count": 1}

    assert second.status_code == 200
    assert second.headers["X-Cache"] == "HIT"
    assert second.headers["Cache-Control"] == "public, max-age=120"
    assert second.json() == {"count": 1}
    assert calls["count"] == 1
    clear_api_cache()


@pytest.mark.parametrize(
    ("first_encoding", "second_encoding"),
    [("gzip", "identity"), ("identity", "gzip"), ("gzip", "gzip")],
)
def test_cached_response_respects_compression_and_cors(
    monkeypatch, first_encoding, second_encoding
) -> None:
    clear_api_cache()
    monkeypatch.setenv("CORS_ALLOWED_ORIGINS", "https://cakna.dev")
    app = FastAPI()
    register_middleware(app)

    @app.get("/api/dashboard")
    def dashboard():
        return {"payload": "x" * 2048}

    client = TestClient(app)
    try:
        for encoding, cache_status in ((first_encoding, "MISS"), (second_encoding, "HIT")):
            response = client.get(
                "/api/dashboard",
                headers={"Accept-Encoding": encoding, "Origin": "https://cakna.dev"},
            )
            assert response.headers["X-Cache"] == cache_status
            assert response.headers.get("content-encoding") == (
                "gzip" if encoding == "gzip" else None
            )
            assert response.headers["access-control-allow-origin"] == "https://cakna.dev"
            assert response.json() == {"payload": "x" * 2048}
    finally:
        clear_api_cache()


def test_cache_keeps_distinct_query_strings_separate() -> None:
    clear_api_cache()
    app = FastAPI()
    register_middleware(app)

    @app.get("/api/dashboard")
    def dashboard(request: Request):
        return {"params": list(request.query_params.multi_items())}

    client = TestClient(app)
    try:
        encoded = client.get("/api/dashboard?source=one%26time_window%3D30d")
        separate = client.get("/api/dashboard?source=one&time_window=30d")
        assert encoded.json() == {"params": [["source", "one&time_window=30d"]]}
        assert separate.headers["X-Cache"] == "MISS"
        assert separate.json() == {"params": [["source", "one"], ["time_window", "30d"]]}
        first_order = client.get("/api/dashboard?source=one&source=two")
        reverse_order = client.get("/api/dashboard?source=two&source=one")
        assert first_order.json() == {"params": [["source", "one"], ["source", "two"]]}
        assert reverse_order.headers["X-Cache"] == "MISS"
        assert reverse_order.json() == {"params": [["source", "two"], ["source", "one"]]}
    finally:
        clear_api_cache()
