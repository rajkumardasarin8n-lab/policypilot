"""Database connection pool (D80) - the Python version of a JDBC connection pool.

Before: every question opened 2 brand-new connections to Supabase (check step + retrieve step), ~0.5 s each
(the logs showed step=check ms=503 for a step that does almost nothing).
Now: a few connections are opened once and reused. A step borrows one, uses it, and gives it back.

    from policypilot.db import connection
    with connection() as conn:          # borrow (dict rows, like before)
        conn.execute(...)
                                        # returned to the pool here

Safety:
  * check=...      before lending a connection, the pool tests it ("select 1"). Supabase closes idle
                   connections; a dead one is replaced instead of failing the question.
  * prepare_threshold=None   no server-side prepared statements. Supabase's pooler (port 6543, transaction
                   mode) cannot keep them between transactions - with a long-lived pool they would give
                   "prepared statement already exists" errors.
  * DB_POOL_ENABLED=false in .env  ->  back to one new connection per use (the old behaviour).
"""
import os
from contextlib import contextmanager

import psycopg
from psycopg.rows import dict_row

from policypilot.logging_setup import get_logger, safe

log = get_logger("db")

POOL_MIN = int(os.getenv("DB_POOL_MIN", "1"))
POOL_MAX = int(os.getenv("DB_POOL_MAX", "4"))      # free Supabase allows ~60 connections; 4 is plenty here
CONNECT_KWARGS = {"row_factory": dict_row, "prepare_threshold": None}

_pool = None


def pool_enabled() -> bool:
    return os.getenv("DB_POOL_ENABLED", "true").lower() == "true"


def open_pool(wait_seconds: float = 10):
    """Called once at API startup. Never raises: if the pool cannot start, connection() opens plain connections."""
    global _pool
    if not pool_enabled() or _pool is not None:
        return _pool
    try:
        from psycopg_pool import ConnectionPool
        _pool = ConnectionPool(os.environ["DATABASE_URL"], min_size=POOL_MIN, max_size=POOL_MAX,
                               kwargs=CONNECT_KWARGS, check=ConnectionPool.check_connection,
                               max_idle=300, timeout=wait_seconds, name="policypilot", open=True)
        _pool.wait(timeout=wait_seconds)                       # fail fast here, not on the first question
        log.info("db_pool=on min=%d max=%d", POOL_MIN, POOL_MAX)
    except Exception as error:
        log.warning("db_pool=off error=%s detail=%r (using one connection per question)",
                    type(error).__name__, safe(error))
        close_pool()
    return _pool


def close_pool():
    global _pool
    if _pool is not None:
        try:
            _pool.close()
        except Exception:
            pass
    _pool = None


def pool_stats() -> dict:
    """For /health: how many connections exist and how many are free right now."""
    if _pool is None:
        return {"pool": "off"}
    stats = _pool.get_stats()
    return {"pool": "on", "size": stats.get("pool_size", 0), "free": stats.get("pool_available", 0)}


@contextmanager
def connection():
    """Borrow a connection (dict rows). Uses the pool when it is open, else a new connection (old behaviour)."""
    if _pool is not None:
        with _pool.connection() as conn:
            yield conn
    else:
        with psycopg.connect(os.environ["DATABASE_URL"], **CONNECT_KWARGS) as conn:
            yield conn
