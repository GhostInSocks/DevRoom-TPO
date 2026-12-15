"""Thin PostgreSQL layer: plain SQL, rows come back as dicts. No ORM."""
from contextlib import contextmanager

import psycopg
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


def _run(fn):
    """Run fn(conn) on a pooled connection. If PostgreSQL was restarted (or the database
    recreated) the idle connections in the pool are dead: drop them and try once more."""
    try:
        with pool().connection() as conn:
            return fn(conn)
    except psycopg.OperationalError:
        pool().check()  # closes the broken idle connections and opens new ones
        with pool().connection() as conn:
            return fn(conn)


def one(sql: str, params=()) -> dict | None:
    return _run(lambda conn: conn.execute(sql, params).fetchone())


def all(sql: str, params=()) -> list[dict]:  # noqa: A001 - mirrors fetchall
    return _run(lambda conn: conn.execute(sql, params).fetchall())


def execute(sql: str, params=()) -> None:
    # Leaving the `with` block commits; an exception rolls back.
    _run(lambda conn: conn.execute(sql, params))


@contextmanager
def transaction():
    """Several statements that must succeed or fail together.

    with db.transaction() as conn:
        conn.execute(...); conn.execute(...)
    """
    with pool().connection() as conn:
        with conn.transaction():
            yield conn
