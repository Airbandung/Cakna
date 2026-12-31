"""Steps shared by every API request: saved replies, logging and errors."""

from collections import OrderedDict
import os
import re
import threading
import time
import uuid
from typing import Callable, Dict, List, Tuple

import psycopg2
from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import JSONResponse, Response

from utils.logger import get_logger

logger = get_logger(__name__)

DEFAULT_CORS_ORIGINS: tuple[str, ...] = (
    "http://127.0.0.1:8501",
    "http://localhost:8501",
)
REQUEST_ID_PATTERN = re.compile(r"^[A-Za-z0-9._-]{1,64}$")
CACHEABLE_PATHS: frozenset[str] = frozenset(
    {
        "/api/dashboard",
        "/api/filters",
        "/api/statistics",
        "/api/insights",
    }
)
DEFAULT_CACHE_TTL_SECONDS = 300
MAX_CACHE_ENTRIES = 256

_CACHE_LOCK = threading.Lock()
_RESPONSE_CACHE: "OrderedDict[Tuple[str, bytes], Tuple[float, bytes, str]]" = OrderedDict()


def get_cache_ttl_seconds() -> int:
    """Return how long to keep saved replies. 0 turns saving off."""
    raw = os.getenv("API_CACHE_TTL_SECONDS", str(DEFAULT_CACHE_TTL_SECONDS)).strip()
    try:
        ttl = int(raw)
    except ValueError:
        return DEFAULT_CACHE_TTL_SECONDS
    return max(0, ttl)


def clear_api_cache() -> None:
    """Forget all saved replies."""
    with _CACHE_LOCK:
        _RESPONSE_CACHE.clear()


def _cache_is_enabled() -> bool:
    """Tell whether replies may be saved and reused."""
    if get_cache_ttl_seconds() <= 0:
        return False
    # Never save replies while a test is using its own database connection.
    from api import app as api_app
    from api import database as api_database

    return (
        api_app.get_db_connection is api_app._default_get_db_connection
        and api_database.get_db_connection is api_app._default_get_db_connection
    )


def _cache_key(request: Request) -> Tuple[str, bytes]:
    """Identify a request by its address and options."""
    return request.url.path, request.scope["query_string"]


def get_cors_allowed_origins() -> List[str]:
    """List the websites whose pages may call the API."""
    raw = os.getenv("CORS_ALLOWED_ORIGINS", "")
    if raw.strip():
        origins = [item.strip() for item in raw.split(",") if item.strip()]
        if origins:
            return origins
    return list(DEFAULT_CORS_ORIGINS)


def _resolve_request_id(header_value: str | None) -> str:
    """Use the caller's request ID if it is safe, or make a new one."""
    if header_value and REQUEST_ID_PATTERN.match(header_value):
        return header_value
    return uuid.uuid4().hex


def _error_response(
    request: Request,
    status_code: int,
    detail: str,
) -> JSONResponse:
    """Build an error reply that includes the request ID."""
    request_id = getattr(request.state, "request_id", uuid.uuid4().hex)
    return JSONResponse(
        status_code=status_code,
        content={"detail": detail, "request_id": request_id},
        headers={
            "X-Request-ID": request_id,
            "X-Content-Type-Options": "nosniff",
            "Referrer-Policy": "no-referrer",
        },
    )


def register_middleware(app: FastAPI) -> None:
    """Add saved replies, compression, website access rules, logging and errors."""
    @app.middleware("http")
    async def response_cache_middleware(
        request: Request,
        call_next: Callable,
    ) -> Response:
        """Reuse a recent reply to the same request, or save the new one."""
        ttl = get_cache_ttl_seconds()
        can_cache = (
            request.method == "GET"
            and request.url.path in CACHEABLE_PATHS
            and _cache_is_enabled()
        )
        key = _cache_key(request)

        if can_cache:
            now = time.monotonic()
            with _CACHE_LOCK:
                entry = _RESPONSE_CACHE.get(key)
                if entry is not None:
                    expires_at, body, media_type = entry
                    if expires_at > now:
                        _RESPONSE_CACHE.move_to_end(key)
                        return Response(
                            content=body,
                            status_code=200,
                            media_type=media_type,
                            headers={
                                "X-Cache": "HIT",
                                "Cache-Control": f"public, max-age={ttl}",
                            },
                        )
                    _RESPONSE_CACHE.pop(key, None)

        response = await call_next(request)

        if can_cache and response.status_code == 200:
            chunks: List[bytes] = []
            async for chunk in response.body_iterator:
                chunks.append(chunk if isinstance(chunk, bytes) else chunk.encode("utf-8"))
            body = b"".join(chunks)
            media_type = response.headers.get("content-type", "application/json")
            with _CACHE_LOCK:
                _RESPONSE_CACHE[key] = (time.monotonic() + ttl, body, media_type)
                _RESPONSE_CACHE.move_to_end(key)
                while len(_RESPONSE_CACHE) > MAX_CACHE_ENTRIES:
                    _RESPONSE_CACHE.popitem(last=False)
            headers: Dict[str, str] = {
                k: v for k, v in response.headers.items() if k.lower() != "content-length"
            }
            response = Response(
                content=body,
                status_code=response.status_code,
                media_type=media_type,
                headers=headers,
            )
            response.headers["X-Cache"] = "MISS"
            response.headers["Cache-Control"] = f"public, max-age={ttl}"

        return response

    app.add_middleware(GZipMiddleware, minimum_size=1024)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=get_cors_allowed_origins(),
        allow_credentials=False,
        allow_methods=["GET", "OPTIONS"],
        allow_headers=["*"],
    )

    @app.middleware("http")
    async def request_context_middleware(
        request: Request,
        call_next: Callable,
    ) -> Response:
        """Give each request an ID and log how long it took."""
        request_id = _resolve_request_id(request.headers.get("X-Request-ID"))
        request.state.request_id = request_id
        start = time.perf_counter()
        response = await call_next(request)

        duration_ms = (time.perf_counter() - start) * 1000.0
        response.headers.setdefault("X-Request-ID", request_id)
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("Referrer-Policy", "no-referrer")
        logger.info(
            "%s %s status=%s duration_ms=%.1f request_id=%s",
            request.method,
            request.url.path,
            response.status_code,
            duration_ms,
            request_id,
        )
        return response

    @app.exception_handler(psycopg2.Error)
    async def database_exception_handler(
        request: Request, exc: psycopg2.Error,
    ) -> JSONResponse:
        """Log a database error and send a simple message."""
        request_id = getattr(request.state, "request_id", "unknown")
        logger.exception(
            "Database error handling %s %s (request_id=%s)",
            request.method,
            request.url.path,
            request_id,
        )
        return _error_response(
            request,
            status_code=503,
            detail="Database temporarily unavailable.",
        )

    @app.exception_handler(Exception)
    async def unhandled_exception_handler(
        request: Request, exc: Exception,
    ) -> JSONResponse:
        """Log any other error and send a simple message."""
        request_id = getattr(request.state, "request_id", "unknown")
        logger.exception(
            "Unhandled error handling %s %s (request_id=%s)",
            request.method,
            request.url.path,
            request_id,
        )
        return _error_response(
            request,
            status_code=500,
            detail="Internal server error.",
        )
