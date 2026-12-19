"""Connection pool. Connections are created lazily and broken ones are discarded."""
import threading
import psycopg
from psycopg import IsolationLevel
from psycopg_pool import ConnectionPool
from . import config

_pool = None
_lock = threading.Lock()


def _configure(conn):
    # CockroachDB only supports SERIALIZABLE anyway; being explicit also makes the
    # PostgreSQL proxy tests behave the same way.
    conn.isolation_level = IsolationLevel.SERIALIZABLE


def get_pool(url: str | None = None) -> ConnectionPool:
    global _pool
    with _lock:
        if _pool is None:
            _pool = ConnectionPool(
                url or config.DATABASE_URL,
                min_size=config.POOL_MIN_SIZE,
                max_size=config.POOL_MAX_SIZE,
                timeout=config.POOL_TIMEOUT_SECONDS,
                kwargs={"connect_timeout": config.CONNECT_TIMEOUT_SECONDS},
                configure=_configure,
                check=ConnectionPool.check_connection,   # drop dead connections (e.g. after node loss)
                open=True,
                name="bank-pool",
            )
        return _pool


def close_pool():
    global _pool
    with _lock:
        if _pool is not None:
            _pool.close()
            _pool = None
