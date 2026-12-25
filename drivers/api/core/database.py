import psycopg2
from psycopg2 import pool
from pgvector.psycopg2 import register_vector
from core.config import settings
import logging

logger = logging.getLogger(__name__)

_db_pool = None

def init_db_pool():
    global _db_pool
    if not settings.DB_URL:
        logger.warning("DATABASE_URL is not set, DB pool not initialized.")
        return
    try:
        # Buat pool untuk koneksi berulang
        _db_pool = pool.ThreadedConnectionPool(1, 20, settings.DB_URL)
        # Register pgvector pada satu koneksi awal untuk verifikasi extension
        conn = _db_pool.getconn()
        try:
            cur = conn.cursor()
            cur.execute("CREATE EXTENSION IF NOT EXISTS vector;")
            conn.commit()
            cur.close()
            register_vector(conn)
        finally:
            _db_pool.putconn(conn)
        logger.info("Database connection pool initialized with pgvector.")
    except Exception as e:
        logger.error(f"Error initializing DB pool: {e}")

def get_db_connection(register: bool = True):
    """
    Menghasilkan koneksi database PostgreSQL yang siap pakai dengan pgvector.
    Mendukung pemanggilan langsung dengan conn.close() atau via pool.
    """
    # Untuk kompatibilitas penuh dengan kode eksisting yang memanggil conn.close(),
    # buat koneksi langsung jika pool belum siap atau untuk isolasi transaksi.
    try:
        if _db_pool is not None:
            # Gunakan koneksi langsung terisolasi untuk memastikan `conn.close()` aman di semua route
            conn = psycopg2.connect(settings.DB_URL)
        else:
            conn = psycopg2.connect(settings.DB_URL)

        if register:
            register_vector(conn)
        return conn
    except Exception as e:
        logger.error(f"Failed to connect to database: {e}")
        raise

def release_db_connection(conn):
    if conn is not None:
        try:
            conn.close()
        except Exception as _exc:
            logger.debug("ignored %s", _exc)

def close_db_pool():
    global _db_pool
    if _db_pool is not None:
        try:
            _db_pool.closeall()
        except Exception as _exc:
            logger.debug("ignored %s", _exc)
        _db_pool = None
