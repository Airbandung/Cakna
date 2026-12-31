"""Connect to the database using the settings in the environment."""

import os
import psycopg2
from dotenv import load_dotenv
from utils.logger import get_logger
load_dotenv()

logger = get_logger(__name__)

def get_db_connect_kwargs(use_pooled: bool = False) -> dict:
    """Work out which database to connect to, and with which login.

    The pipeline uses ``DATABASE_URL_UNPOOLED`` first: a direct connection, which
    long jobs and table changes need. The API (``use_pooled=True``) uses
    ``DATABASE_URL`` first: a shared connection, better for many short requests.

    If neither is set, the separate ``DB_*`` settings are used. The API then logs
    in as ``DB_API_USER`` if that is set.
    """
    if use_pooled:
        database_url = os.getenv("DATABASE_URL") or os.getenv("DATABASE_URL_UNPOOLED")
    else:
        database_url = os.getenv("DATABASE_URL_UNPOOLED") or os.getenv("DATABASE_URL")

    if database_url:
        return {"dsn": database_url}

    login = "DB_API" if use_pooled and os.getenv("DB_API_USER") else "DB"
    return {
        "host": os.getenv("DB_HOST"),
        "port": os.getenv("DB_PORT"),
        "database": os.getenv("DB_NAME"),
        "user": os.getenv(f"{login}_USER"),
        "password": os.getenv(f"{login}_PASSWORD"),
    }


def get_db_connection() -> psycopg2.extensions.connection:
    """Open a new database connection. The caller must close it."""
    try:
        return psycopg2.connect(**get_db_connect_kwargs(use_pooled=False))
    except Exception as e:
        logger.error(f"Error connecting to the database: {e}")
        raise