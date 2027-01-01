"""Create the Cakna API and connect its parts."""

from contextlib import asynccontextmanager, contextmanager
from typing import Any, AsyncGenerator, Generator

from fastapi import FastAPI

from api.database import (
    close_db_pool,  # noqa: F401
    get_db_connection,
    get_db_connection as _default_get_db_connection,
    lifespan,
    _db_connection as _pooled_db_connection,
)
from api.middleware import register_middleware
from api.query_helpers import load_tech_role_names  # noqa: F401
from api.routes import router

# Tests replace get_db_connection in this file to use their own connection.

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

    with _pooled_db_connection() as conn:
        yield conn

@asynccontextmanager
async def _lifespan(app: FastAPI) -> AsyncGenerator[None, None]:
    """Close the database connections when the API stops."""
    async with lifespan(app):
        yield

app = FastAPI(title="Cakna API", lifespan=_lifespan)
register_middleware(app)
app.include_router(router)
