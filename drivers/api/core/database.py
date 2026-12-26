from contextlib import contextmanager
import logging
import threading
import psycopg2
from psycopg2 import extensions as pg_ext
from psycopg2 import pool
from pgvector.psycopg2 import register_vector
from core.config import settings

logger = logging.getLogger(__name__)

_db_pool = None
_pool_lock = threading.Lock()
_registered_conns: set[int] = set()


class _PooledConnection:
    """Drop-in wrapper around a psycopg2 pooled connection.

    Preserves full backward compatibility with callers that invoke `conn.close()`
    while safely returning clean connections back to `ThreadedConnectionPool`.
    """

    def __init__(self, raw_conn, conn_pool):
        object.__setattr__(self, "_conn", raw_conn)
        object.__setattr__(self, "_pool", conn_pool)
        object.__setattr__(self, "_closed", False)

    def __getattr__(self, name):
        return getattr(self._conn, name)

    def __setattr__(self, name, value):
        if name in ("_conn", "_pool", "_closed"):
            object.__setattr__(self, name, value)
        else:
            setattr(self._conn, name, value)

    def close(self):
        if self._closed:
            return
        object.__setattr__(self, "_closed", True)
        raw = self._conn
        conn_pool = self._pool
        if raw is None:
            return
        if conn_pool is None:
            try:
                raw.close()
            except Exception as _exc:
                logger.debug("direct close error: %s", _exc)
            return

        broken = bool(raw.closed)
        if not broken:
            try:
                status = raw.get_transaction_status()
                if status in (
                    pg_ext.TRANSACTION_STATUS_INTRANS,
                    pg_ext.TRANSACTION_STATUS_INERROR,
                ):
                    raw.rollback()
                elif status == pg_ext.TRANSACTION_STATUS_UNKNOWN:
                    broken = True
            except Exception as _exc:
                logger.debug("rollback before pool return failed: %s", _exc)
                broken = True

        if broken:
            with _pool_lock:
                _registered_conns.discard(id(raw))
        try:
            conn_pool.putconn(raw, close=broken)
        except Exception as _exc:
            logger.debug("putconn failed, closing raw conn: %s", _exc)
            with _pool_lock:
                _registered_conns.discard(id(raw))
            try:
                if not raw.closed:
                    raw.close()
            except Exception as _exc2:
                logger.debug("fallback raw close failed: %s", _exc2)

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        if exc_type is not None and not self._closed:
            try:
                self._conn.rollback()
            except Exception as _exc:
                logger.debug("rollback on __exit__ failed: %s", _exc)
        self.close()
        return False

    def __del__(self):
        try:
            if not getattr(self, "_closed", True):
                self.close()
        except Exception:
            pass


def init_db_pool():
    global _db_pool
    if not settings.DB_URL:
        logger.warning("DATABASE_URL is not set, DB pool not initialized.")
        return
    with _pool_lock:
        if _db_pool is not None:
            return
        try:
            _db_pool = pool.ThreadedConnectionPool(1, 20, settings.DB_URL)
            conn = _db_pool.getconn()
            try:
                cur = conn.cursor()
                cur.execute("CREATE EXTENSION IF NOT EXISTS vector;")
                conn.commit()
                cur.close()
                register_vector(conn)
                _registered_conns.add(id(conn))
            finally:
                _db_pool.putconn(conn)
            logger.info("Database connection pool initialized with pgvector.")
        except Exception as e:
            logger.error("Error initializing DB pool: %s", e)
            _db_pool = None


def get_db_connection(register: bool = True):
    """Return a PostgreSQL connection backed by the shared ThreadedConnectionPool.

    Falls back to a direct connection if the pool is not initialized or exhausted.
    Callers MUST call `conn.close()` (ideally in `try...finally` or `with db_connection():`).
    """
    raw = None
    used_pool = None
    try:
        active_pool = _db_pool
        if active_pool is not None:
            try:
                raw = active_pool.getconn()
                if raw.closed:
                    with _pool_lock:
                        _registered_conns.discard(id(raw))
                    active_pool.putconn(raw, close=True)
                    raw = None
                else:
                    used_pool = active_pool
            except pool.PoolError:
                logger.warning("DB pool exhausted; opening overflow direct connection.")
                raw = None

        if raw is None:
            raw = psycopg2.connect(settings.DB_URL)

        if register:
            conn_id = id(raw)
            needs_reg = True
            if used_pool is not None:
                with _pool_lock:
                    needs_reg = conn_id not in _registered_conns
            if needs_reg:
                register_vector(raw)
                if used_pool is not None:
                    with _pool_lock:
                        _registered_conns.add(conn_id)

        return _PooledConnection(raw, used_pool)
    except Exception as e:
        if raw is not None:
            if used_pool is not None:
                try:
                    used_pool.putconn(raw, close=True)
                except Exception:
                    pass
            else:
                try:
                    raw.close()
                except Exception:
                    pass
        logger.error("Failed to connect to database: %s", e)
        raise


@contextmanager
def db_connection(register: bool = True):
    """Context manager guaranteeing connection return/close in `finally`."""
    conn = get_db_connection(register=register)
    try:
        yield conn
    finally:
        conn.close()


def release_db_connection(conn):
    if conn is not None:
        try:
            conn.close()
        except Exception as _exc:
            logger.debug("ignored %s", _exc)


def close_db_pool():
    global _db_pool
    with _pool_lock:
        if _db_pool is not None:
            try:
                _db_pool.closeall()
            except Exception as _exc:
                logger.debug("ignored %s", _exc)
            _db_pool = None
            _registered_conns.clear()
