"""Thin PostgreSQL layer: plain SQL, rows come back as dicts. No ORM."""
from contextlib import contextmanager

from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool

_pool: ConnectionPool | None = None


def init(database_url: str, max_size: int) -> None:
    global _pool
    _pool = ConnectionPool(
        database_url,
        min_size=1,
        max_size=max_size,
        timeout=5,  # seconds to wait for a free connection before erroring
        kwargs={"row_factory": dict_row, "connect_timeout": 3},
        open=True,
    )


def pool() -> ConnectionPool:
    if _pool is None:
        raise RuntimeError("db.init() was not called")
    return _pool


def one(sql: str, params=()) -> dict | None:
    with pool().connection() as conn:
        return conn.execute(sql, params).fetchone()


def all(sql: str, params=()) -> list[dict]:  # noqa: A001 - mirrors fetchall
    with pool().connection() as conn:
        return conn.execute(sql, params).fetchall()


def execute(sql: str, params=()) -> None:
    # Leaving the `with` block commits; an exception rolls back.
    with pool().connection() as conn:
        conn.execute(sql, params)


@contextmanager
def transaction():
    """Several statements that must succeed or fail together.

    with db.transaction() as conn:
        conn.execute(...); conn.execute(...)
    """
    with pool().connection() as conn:
        with conn.transaction():
            yield conn
