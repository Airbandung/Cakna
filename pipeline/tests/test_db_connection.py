from concurrent.futures import ThreadPoolExecutor
import os
import threading
import time

from psycopg2.pool import ThreadedConnectionPool

from api import database
from database import connection


def test_connect_kwargs_falls_back_to_discrete_db_vars(monkeypatch):
    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.delenv("DATABASE_URL_UNPOOLED", raising=False)
    monkeypatch.setenv("DB_HOST", "localhost")
    monkeypatch.setenv("DB_PORT", "5432")
    monkeypatch.setenv("DB_NAME", "job_market_smoke")
    monkeypatch.setenv("DB_USER", "admin")
    monkeypatch.setenv("DB_PASSWORD", "secret")
    monkeypatch.delenv("DB_API_USER", raising=False)

    assert connection.get_db_connect_kwargs(use_pooled=False) == {
        "host": "localhost",
        "port": "5432",
        "database": "job_market_smoke",
        "user": "admin",
        "password": "secret",
    }
    assert connection.get_db_connect_kwargs(use_pooled=True) == {
        "host": "localhost",
        "port": "5432",
        "database": "job_market_smoke",
        "user": "admin",
        "password": "secret",
    }


def test_connect_kwargs_prefers_unpooled_for_pipeline(monkeypatch):
    monkeypatch.setenv("DATABASE_URL", "postgresql://user:pass@ep-pooler.example/db")
    monkeypatch.setenv("DATABASE_URL_UNPOOLED", "postgresql://user:pass@ep.example/db")

    assert connection.get_db_connect_kwargs(use_pooled=False) == {
        "dsn": "postgresql://user:pass@ep.example/db"
    }
    assert connection.get_db_connect_kwargs(use_pooled=True) == {
        "dsn": "postgresql://user:pass@ep-pooler.example/db"
    }


def test_connect_kwargs_falls_back_between_url_vars(monkeypatch):
    monkeypatch.setenv("DATABASE_URL", "postgresql://user:pass@ep-pooler.example/db")
    monkeypatch.delenv("DATABASE_URL_UNPOOLED", raising=False)
    assert connection.get_db_connect_kwargs(use_pooled=False) == {
        "dsn": "postgresql://user:pass@ep-pooler.example/db"
    }

    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.setenv("DATABASE_URL_UNPOOLED", "postgresql://user:pass@ep.example/db")
    assert connection.get_db_connect_kwargs(use_pooled=True) == {
        "dsn": "postgresql://user:pass@ep.example/db"
    }


def test_only_app_traffic_uses_api_login(monkeypatch):
    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.delenv("DATABASE_URL_UNPOOLED", raising=False)
    monkeypatch.setenv("DB_USER", "admin")
    monkeypatch.setenv("DB_PASSWORD", "secret")
    monkeypatch.setenv("DB_API_USER", "cakna_api")
    monkeypatch.setenv("DB_API_PASSWORD", "api-secret")

    app = connection.get_db_connect_kwargs(use_pooled=True)
    pipeline = connection.get_db_connect_kwargs(use_pooled=False)

    assert (app["user"], app["password"]) == ("cakna_api", "api-secret")
    assert (pipeline["user"], pipeline["password"]) == ("admin", "secret")


def test_api_role_can_only_read():
    assert os.getenv("DB_NAME") == "job_market_smoke", (
        "Set DB_NAME=job_market_smoke before running this database test."
    )
    conn = connection.get_db_connection()
    try:
        with conn.cursor() as cursor:
            cursor.execute(
                """
                SELECT count(*),
                       bool_and(has_table_privilege('cakna_api', oid, 'SELECT')),
                       bool_or(has_table_privilege(
                           'cakna_api', oid, 'INSERT, UPDATE, DELETE, TRUNCATE'
                       )),
                       has_schema_privilege('cakna_api', 'public', 'CREATE'),
                       (SELECT rolsuper OR rolcreaterole OR rolcreatedb
                        FROM pg_roles WHERE rolname = 'cakna_api')
                FROM pg_class
                WHERE relnamespace = 'public'::regnamespace
                  AND relkind IN ('r', 'm')
                """
            )
            tables, reads_all, writes_any, creates, privileged = cursor.fetchone()
    finally:
        conn.close()

    assert tables > 0
    assert (reads_all, writes_any, creates, privileged) == (True, False, False, False)


def test_requests_wait_for_a_free_connection(monkeypatch):
    class FakeConnection:
        closed = 0

    class FakePool(ThreadedConnectionPool):
        def _connect(self, key=None):
            conn = FakeConnection()
            if key is None:
                self._pool.append(conn)
            else:
                self._used[key] = conn
                self._rused[id(conn)] = key
            return conn

        def _putconn(self, conn, key=None, close=False):
            del self._used[self._rused.pop(id(conn))]
            self._pool.append(conn)

    pool = FakePool(1, 2)
    monkeypatch.setattr(database, "_get_or_create_pool", lambda: pool)
    monkeypatch.setattr(database, "_POOL_SLOTS", threading.BoundedSemaphore(2))

    def use_connection(_):
        with database._db_connection():
            time.sleep(0.01)
        return True

    with ThreadPoolExecutor(8) as executor:
        assert all(executor.map(use_connection, range(8)))
