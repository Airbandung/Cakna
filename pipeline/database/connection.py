import os
import psycopg2
from dotenv import load_dotenv
from utils.logger import get_logger
load_dotenv()

logger = get_logger(__name__)

def get_db_connect_kwargs(use_pooled: bool = False) -> dict:
    """Build psycopg2 connection arguments from DATABASE_URL or DB_* env vars.

    For pipeline/ETL/admin work (``use_pooled=False``), prefers
    ``DATABASE_URL_UNPOOLED`` so session state, migrations, and bulk loads avoid
    PgBouncer transaction pooling. For application traffic (``use_pooled=True``),
    prefers ``DATABASE_URL``. Falls back to ``DB_HOST``/``DB_PORT``/``DB_NAME``/
    ``DB_USER``/``DB_PASSWORD`` when no URL is set. Application traffic then uses
    ``DB_API_USER``/``DB_API_PASSWORD`` instead when ``DB_API_USER`` is set.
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
    """
    Establishes a connection to the PostgreSQL database using environment variables.

    Returns:
        connection: A psycopg2 connection object to the PostgreSQL database.
    """
    try:
        return psycopg2.connect(**get_db_connect_kwargs(use_pooled=False))
    except Exception as e:
        logger.error(f"Error connecting to the database: {e}")
        raise