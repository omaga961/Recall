"""Shared fixtures: a real PostgreSQL test database, rolled back after every test.

- `test_db_url` (once per session): wipes the test database's public schema and runs the real
  migrations, so tests always see exactly the schema production will have.
- `conn` (per test): one connection inside a transaction that is ROLLED BACK at the end, so
  every test starts from an empty database and the suite stays fast.
- `client`: a TestClient whose database dependencies use that same `conn`.

Tests that don't request these fixtures (scheduler, clock) never touch a database.
"""

from collections.abc import Iterator

import psycopg
import pytest
from fastapi.testclient import TestClient
from psycopg import sql
from psycopg.conninfo import conninfo_to_dict
from psycopg.rows import dict_row

from app.config import settings
from app.db import database_is_up, get_conn
from app.main import app
from app.migrate import migrate


@pytest.fixture(scope="session")
def test_db_url() -> str:
    url = settings.test_database_url
    # Two independent guards before anything destructive runs.
    if url == settings.database_url:
        pytest.exit("TEST_DATABASE_URL must differ from DATABASE_URL", returncode=2)
    dbname = conninfo_to_dict(url).get("dbname", "")
    if not dbname.endswith("_test"):
        pytest.exit(f"refusing to wipe {dbname!r}: test database names must end in _test", 2)

    with psycopg.connect(url, autocommit=True) as conn:
        conn.execute("DROP SCHEMA IF EXISTS public CASCADE")
        conn.execute("CREATE SCHEMA public")
    migrate(url, out=lambda _msg: None)
    return url


@pytest.fixture
def conn(test_db_url: str) -> Iterator[psycopg.Connection]:
    with psycopg.connect(test_db_url, row_factory=dict_row, prepare_threshold=None) as c:
        # Start the outer transaction now. App code that opens `with conn.transaction():`
        # then gets a SAVEPOINT inside it instead of a real COMMIT, so nothing escapes the test.
        c.execute("SELECT 1")
        try:
            yield c
        finally:
            c.rollback()


@pytest.fixture
def client(conn: psycopg.Connection) -> Iterator[TestClient]:
    def _health() -> bool:
        conn.execute("SELECT 1")
        return True

    app.dependency_overrides[get_conn] = lambda: conn
    app.dependency_overrides[database_is_up] = _health
    try:
        # Not used as a context manager, so the lifespan (which opens the real pool) never runs.
        yield TestClient(app)
    finally:
        app.dependency_overrides.clear()


@pytest.fixture
def scratch_schema(test_db_url: str) -> Iterator[str]:
    """An empty, throwaway schema for tests that need to run migrations from scratch."""
    name = "scratch_migrate"
    with psycopg.connect(test_db_url, autocommit=True) as c:
        c.execute(sql.SQL("DROP SCHEMA IF EXISTS {} CASCADE").format(sql.Identifier(name)))
        c.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(name)))
    try:
        yield name
    finally:
        with psycopg.connect(test_db_url, autocommit=True) as c:
            c.execute(sql.SQL("DROP SCHEMA IF EXISTS {} CASCADE").format(sql.Identifier(name)))
