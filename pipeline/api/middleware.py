"""HTTP middleware and exception handlers for the Cakna API."""

import os
import re
import time
import uuid
from typing import List

import psycopg2
from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import JSONResponse

from utils.logger import get_logger

logger = get_logger(__name__)

DEFAULT_CORS_ORIGINS: tuple[str, ...] = (
    "http://127.0.0.1:8501",
    "http://localhost:8501",
)
REQUEST_ID_PATTERN = re.compile(r"^[A-Za-z0-9._-]{1,64}$")


def get_cors_allowed_origins() -> List[str]:
    """Return allowed CORS origins from CORS_ALLOWED_ORIGINS or local defaults."""
    raw = os.getenv("CORS_ALLOWED_ORIGINS", "")
    if raw.strip():
        origins = [item.strip() for item in raw.split(",") if item.strip()]
        if origins:
            return origins
    return list(DEFAULT_CORS_ORIGINS)


def _resolve_request_id(header_value: str | None) -> str:
    if header_value and REQUEST_ID_PATTERN.match(header_value):
        return header_value
    return uuid.uuid4().hex


def _error_response(
    request: Request,
    status_code: int,
    detail: str,
) -> JSONResponse:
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
    """Attach CORS, gzip compression, request logging, and error handlers."""
    app.add_middleware(GZipMiddleware, minimum_size=1024)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=get_cors_allowed_origins(),
        allow_credentials=False,
        allow_methods=["GET", "OPTIONS"],
        allow_headers=["*"],
    )

    @app.middleware("http")
    async def request_context_middleware(request: Request, call_next):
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
    async def database_exception_handler(request: Request, exc: psycopg2.Error):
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
    async def unhandled_exception_handler(request: Request, exc: Exception):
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
