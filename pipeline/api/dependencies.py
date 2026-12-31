"""Things that API routes can ask for, such as a database connection."""

from typing import Any, Callable, Generator, Tuple


def get_db() -> Generator[Any, None, None]:
    """Give a route a database connection, and take it back when it is done."""
    from api.app import _db_connection

    with _db_connection() as conn:
        yield conn


def _runtime_services() -> Tuple[Callable, Callable]:
    """Import these late: api.app loads the routes, and tests replace them there."""
    from api.app import _db_connection, load_tech_role_names

    return _db_connection, load_tech_role_names
