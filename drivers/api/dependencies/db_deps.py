from core.database import get_db_connection, release_db_connection

def get_db():
    """
    FastAPI dependency that provides a database connection from the pool
    and ensures it is returned to the pool after the request completes.
    """
    conn = get_db_connection()
    try:
        yield conn
    finally:
        release_db_connection(conn)
