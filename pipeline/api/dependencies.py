"""FastAPI dependency-injection providers for the Cakna API."""

from typing import Any, Generator


def get_db() -> Generator[Any, None, None]:
    """Yield a database connection using the app's pool (or test monkeypatch seam)."""
    from api.app import _db_connection

    with _db_connection() as conn:
        yield conn
