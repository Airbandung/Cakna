from database import connection


def test_connect_kwargs_falls_back_to_discrete_db_vars(monkeypatch):
    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.delenv("DATABASE_URL_UNPOOLED", raising=False)
    monkeypatch.setenv("DB_HOST", "localhost")
    monkeypatch.setenv("DB_PORT", "5432")
    monkeypatch.setenv("DB_NAME", "job_market_smoke")
    monkeypatch.setenv("DB_USER", "admin")
    monkeypatch.setenv("DB_PASSWORD", "secret")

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
