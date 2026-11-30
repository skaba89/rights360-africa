"""Unit tests for app.db — get_engine configuration (no DB connection).

``get_engine`` builds a SQLAlchemy engine from environment variables without
contacting the database (``create_engine`` is lazy). These tests verify the URL
construction, credential segregation (migration vs runtime), lru_cache identity,
and engine options. Pure (no DB) — runs in the api job.
"""
import pytest
from sqlalchemy.engine import Engine

from app.db import get_engine


@pytest.fixture(autouse=True)
def _clear_cache():
    get_engine.cache_clear()
    yield
    get_engine.cache_clear()


class TestGetEngineReturnType:
    def test_returns_engine(self, monkeypatch):
        monkeypatch.setenv("RUNTIME_DB_PASSWORD", "runtime-pw-123456789012345")
        eng = get_engine()
        assert isinstance(eng, Engine)

    def test_migration_returns_engine(self, monkeypatch):
        monkeypatch.setenv("POSTGRES_PASSWORD", "mig-pw-1234567890123456")
        eng = get_engine(migration=True)
        assert isinstance(eng, Engine)


class TestGetEngineCredentials:
    def test_runtime_uses_runtime_user(self, monkeypatch):
        monkeypatch.setenv("RUNTIME_DB_PASSWORD", "runtime-pw-123456789012345")
        eng = get_engine()
        assert eng.url.username == "rights360_runtime"
        assert eng.url.password == "runtime-pw-123456789012345"

    def test_migration_uses_migration_user(self, monkeypatch):
        monkeypatch.setenv("POSTGRES_PASSWORD", "mig-pw-1234567890123456")
        eng = get_engine(migration=True)
        assert eng.url.username == "rights360"
        assert eng.url.password == "mig-pw-1234567890123456"

    def test_runtime_distinct_from_migration(self, monkeypatch):
        monkeypatch.setenv("POSTGRES_PASSWORD", "mig-pw-1234567890123456")
        monkeypatch.setenv("RUNTIME_DB_PASSWORD", "runtime-pw-123456789012345")
        rt = get_engine()
        mig = get_engine(migration=True)
        assert rt.url.username != mig.url.username


class TestGetEngineUrl:
    def test_database_name(self, monkeypatch):
        monkeypatch.setenv("RUNTIME_DB_PASSWORD", "runtime-pw-123456789012345")
        assert get_engine().url.database == "rights360"

    def test_default_host(self, monkeypatch):
        monkeypatch.setenv("RUNTIME_DB_PASSWORD", "runtime-pw-123456789012345")
        monkeypatch.delenv("POSTGRES_HOST", raising=False)
        assert get_engine().url.host == "db"

    def test_custom_host(self, monkeypatch):
        monkeypatch.setenv("RUNTIME_DB_PASSWORD", "runtime-pw-123456789012345")
        monkeypatch.setenv("POSTGRES_HOST", "pg.prod.example")
        assert get_engine().url.host == "pg.prod.example"

    def test_driver_is_psycopg(self, monkeypatch):
        monkeypatch.setenv("RUNTIME_DB_PASSWORD", "runtime-pw-123456789012345")
        assert str(get_engine().url.drivername).startswith("postgresql+psycopg")


class TestGetEngineOptions:
    def test_pool_pre_ping(self, monkeypatch):
        monkeypatch.setenv("RUNTIME_DB_PASSWORD", "runtime-pw-123456789012345")
        eng = get_engine()
        assert eng.pool._pre_ping is True

    def test_connect_timeout(self, monkeypatch):
        # connect_args is not a public Engine attribute in SQLAlchemy 2.0;
        # spy on create_engine to capture the kwargs passed by get_engine.
        monkeypatch.setenv("RUNTIME_DB_PASSWORD", "runtime-pw-123456789012345")
        captured = {}
        import app.db as dbmod
        orig_create = dbmod.create_engine
        def spy(url, **kw):
            captured.update(kw)
            return orig_create(url, **kw)
        monkeypatch.setattr(dbmod, "create_engine", spy)
        get_engine.cache_clear()
        get_engine()
        assert captured.get("connect_args", {}).get("connect_timeout") == 3
        assert captured.get("pool_pre_ping") is True


class TestGetEngineCache:
    def test_lru_cache_same_instance(self, monkeypatch):
        monkeypatch.setenv("RUNTIME_DB_PASSWORD", "runtime-pw-123456789012345")
        a = get_engine()
        b = get_engine()
        assert a is b

    def test_migration_and_runtime_distinct_instances(self, monkeypatch):
        monkeypatch.setenv("POSTGRES_PASSWORD", "mig-pw-1234567890123456")
        monkeypatch.setenv("RUNTIME_DB_PASSWORD", "runtime-pw-123456789012345")
        assert get_engine() is not get_engine(migration=True)
