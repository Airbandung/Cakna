"""Things that API routes can ask for, such as a database connection."""

from typing import Any, Generator


def get_db() -> Generator[Any, None, None]:
    """Give a route a database connection, and take it back when it is done."""
    from api.app import _db_connection

    with _db_connection() as conn:
        yield conn
