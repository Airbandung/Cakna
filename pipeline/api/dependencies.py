"""FastAPI dependency-injection providers for the Cakna API."""

from typing import Any, Generator, List

from fastapi import Depends


def get_db() -> Generator[Any, None, None]:
    """Yield a database connection using the app's pool (or test monkeypatch seam)."""
    from api.app import _db_connection

    with _db_connection() as conn:
        yield conn


def get_tech_role_names(conn: Any = Depends(get_db)) -> List[str]:
    """Load the technology-role allowlist from the database catalog."""
    from api.app import load_tech_role_names

    with conn.cursor() as cursor:
        return load_tech_role_names(cursor)
