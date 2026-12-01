"""Database connections: one pool per process, one connection per request.

Repo functions receive a connection and never commit. The request's connection is committed
when the request succeeds and rolled back when it raises, so a route is all-or-nothing by
default. Code that needs several statements to be atomic on its own uses
`with conn.transaction():`.
"""

from collections.abc import Iterator

from psycopg import Connection
from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool

from app.config import settings


def create_pool(conninfo: str) -> ConnectionPool:
    return ConnectionPool(
        conninfo,
        min_size=1,
        max_size=5,  # small on purpose: Neon's free compute has a low connection budget
        open=False,  # opened by the app's lifespan, so importing this module never connects
        name="recall",
        kwargs={
            "row_factory": dict_row,  # rows as dicts: row["email"], not row[1]
            "prepare_threshold": None,  # no server-side prepared statements via PgBouncer (D30)
        },
    )


pool = create_pool(settings.database_url)


def get_conn() -> Iterator[Connection]:
    """FastAPI dependency: borrow a pooled connection for one request.

    The pool's context manager commits on a clean exit and rolls back if the route raised.
    """
    with pool.connection() as conn:
        yield conn


def database_is_up() -> bool:
    """FastAPI dependency for /healthz: can we run SELECT 1 within 2 seconds?"""
    try:
        with pool.connection(timeout=2) as conn:
            conn.execute("SELECT 1")
    except Exception:  # noqa: BLE001 — any failure, whatever its cause, means "not healthy"
        return False
    return True
