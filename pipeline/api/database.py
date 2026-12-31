"""Open, share and close the API's database connections."""

from contextlib import asynccontextmanager, contextmanager
import os
import threading
from typing import Any, AsyncGenerator, Generator, Optional

from fastapi import FastAPI
from psycopg2 import pool as pg_pool

from database.connection import (
    get_db_connect_kwargs,
    get_db_connection as _default_get_db_connection,
)

get_db_connection = _default_get_db_connection

_POOL_LOCK = threading.Lock()
_DB_POOL_MAX = int(os.getenv("DB_POOL_MAX", "10"))
# The pool raises when empty, so extra requests wait here for a free connection.
_POOL_SLOTS = threading.BoundedSemaphore(_DB_POOL_MAX)
_DB_POOL: Optional[pg_pool.ThreadedConnectionPool] = None


def _get_or_create_pool() -> pg_pool.ThreadedConnectionPool:
    """Return the shared set of connections, creating it on first use."""
    global _DB_POOL
    if _DB_POOL is None or _DB_POOL.closed:
        with _POOL_LOCK:
            if _DB_POOL is None or _DB_POOL.closed:
                _DB_POOL = pg_pool.ThreadedConnectionPool(
                    minconn=1,
                    maxconn=_DB_POOL_MAX,
                    **get_db_connect_kwargs(use_pooled=True),
                )
    return _DB_POOL


@contextmanager
def _db_connection() -> Generator[Any, None, None]:
    """Lend out a shared database connection, or a test's own one."""
    if get_db_connection is not _default_get_db_connection:
        conn = get_db_connection()
        try:
            yield conn
        finally:
            conn.close()
        return

    with _POOL_SLOTS:
        db_pool = _get_or_create_pool()
        conn = db_pool.getconn()
        try:
            yield conn
        except Exception:
            if not conn.closed:
                try:
                    conn.rollback()
                except Exception:
                    pass
            raise
        finally:
            db_pool.putconn(conn, close=bool(conn.closed))


def close_db_pool() -> None:
    """Close all shared connections."""
    global _DB_POOL
    with _POOL_LOCK:
        if _DB_POOL is not None and not _DB_POOL.closed:
            _DB_POOL.closeall()
        _DB_POOL = None


@asynccontextmanager
async def lifespan(_app: FastAPI) -> AsyncGenerator[None, None]:
    """Close the database connections when the API stops."""
    try:
        yield
    finally:
        close_db_pool()
