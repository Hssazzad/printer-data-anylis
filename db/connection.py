import contextvars
import logging
import os
import queue
import threading
import time
from contextlib import contextmanager
from typing import Dict, Optional, Tuple

import pymysql
import pymysql.cursors

from config import env_int, load_dotenv

load_dotenv()
logger = logging.getLogger(__name__)

_READ_ONLY_MODE = contextvars.ContextVar("db_read_only_mode", default=False)


@contextmanager
def read_only_connection_mode():
    """Route analytics queries through optional read-only credentials."""
    token = _READ_ONLY_MODE.set(True)
    try:
        yield
    finally:
        _READ_ONLY_MODE.reset(token)


def _credentials() -> Tuple[str, str]:
    if _READ_ONLY_MODE.get():
        read_only_user = os.getenv("DB_READONLY_USER", "").strip()
        if read_only_user:
            return read_only_user, os.getenv("DB_READONLY_PASSWORD", "")
    return os.getenv("DB_USER", "root"), os.getenv("DB_PASSWORD", "")


class PooledConnection:
    """Proxy around a raw pymysql connection that returns it to the pool upon close."""

    def __init__(self, pool: "ConnectionPool", raw_conn: pymysql.connections.Connection):
        self._pool = pool
        self._raw_conn = raw_conn
        self._closed = False

    @property
    def raw_connection(self) -> pymysql.connections.Connection:
        return self._raw_conn

    def close(self):
        if not self._closed:
            self._closed = True
            if self._pool is not None and self._raw_conn is not None:
                self._pool.release(self._raw_conn)
                self._raw_conn = None

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        if exc_type and self._raw_conn is not None:
            try:
                self._raw_conn.rollback()
            except Exception:
                pass
        self.close()

    def __getattr__(self, name):
        if self._closed or self._raw_conn is None:
            raise pymysql.MySQLError("Connection is closed.")
        return getattr(self._raw_conn, name)


class ConnectionPool:
    """Thread-safe connection pool using queue.LifoQueue for connection reuse."""

    def __init__(
        self,
        host: str,
        port: int,
        user: str,
        password: str,
        database: str,
        max_size: int = 15,
        timeout: int = 10,
    ):
        self.host = host
        self.port = port
        self.user = user
        self.password = password
        self.database = database
        self.max_size = max_size
        self.timeout = timeout

        self._pool: queue.LifoQueue = queue.LifoQueue(maxsize=max_size)
        self._created_count = 0
        self._lock = threading.Lock()
        self._is_closed = False

    def _create_raw_connection(self) -> pymysql.connections.Connection:
        return pymysql.connect(
            host=self.host,
            port=self.port,
            user=self.user,
            password=self.password,
            database=self.database,
            charset="utf8mb4",
            cursorclass=pymysql.cursors.DictCursor,
            connect_timeout=env_int("DB_CONNECT_TIMEOUT", 5, minimum=1),
            read_timeout=env_int("DB_READ_TIMEOUT", 30, minimum=1),
            write_timeout=env_int("DB_WRITE_TIMEOUT", 30, minimum=1),
            autocommit=False,
        )

    def get_connection(self) -> PooledConnection:
        if self._is_closed:
            raise pymysql.MySQLError("Connection pool is closed.")

        deadline = time.time() + self.timeout
        while time.time() < deadline:
            # 1. Try to get an idle connection from the pool without blocking
            try:
                conn = self._pool.get_nowait()
                # Verify connection is still alive
                try:
                    conn.ping(reconnect=True)
                    return PooledConnection(self, conn)
                except Exception:
                    # Broken connection; close and decrement count
                    try:
                        conn.close()
                    except Exception:
                        pass
                    with self._lock:
                        self._created_count = max(0, self._created_count - 1)
                    continue
            except queue.Empty:
                pass

            # 2. If no connection available and pool is not at max, create a new one
            with self._lock:
                if self._created_count < self.max_size:
                    self._created_count += 1
                    try:
                        raw = self._create_raw_connection()
                        return PooledConnection(self, raw)
                    except Exception:
                        self._created_count -= 1
                        raise

            # 3. Pool is at capacity, wait for one to be returned
            wait_time = max(0.05, min(0.5, deadline - time.time()))
            try:
                conn = self._pool.get(timeout=wait_time)
                try:
                    conn.ping(reconnect=True)
                    return PooledConnection(self, conn)
                except Exception:
                    try:
                        conn.close()
                    except Exception:
                        pass
                    with self._lock:
                        self._created_count = max(0, self._created_count - 1)
                    continue
            except queue.Empty:
                continue

        raise pymysql.MySQLError(
            f"Timeout waiting for database connection from pool ({self.max_size} connections in use)."
        )

    def _discard(self, conn: pymysql.connections.Connection):
        try:
            conn.close()
        except Exception:
            pass
        with self._lock:
            self._created_count = max(0, self._created_count - 1)

    def release(self, conn: pymysql.connections.Connection):
        if self._is_closed:
            try:
                conn.close()
            except Exception:
                pass
            return

        # Connections use autocommit=False, so even a plain SELECT leaves a transaction
        # open with a fixed snapshot. End it here, otherwise the next borrower keeps
        # reading stale data. Anything a caller did not commit is discarded, as intended.
        try:
            conn.rollback()
        except Exception:
            self._discard(conn)
            return

        try:
            self._pool.put_nowait(conn)
        except queue.Full:
            try:
                conn.close()
            except Exception:
                pass
            with self._lock:
                self._created_count = max(0, self._created_count - 1)

    def close_all(self):
        with self._lock:
            self._is_closed = True
            while not self._pool.empty():
                try:
                    conn = self._pool.get_nowait()
                    conn.close()
                except Exception:
                    pass
            self._created_count = 0


_POOLS: Dict[Tuple[str, int, str, str], ConnectionPool] = {}
_POOLS_LOCK = threading.Lock()


def get_pool() -> ConnectionPool:
    user, password = _credentials()
    host = os.getenv("DB_HOST", "127.0.0.1")
    port = env_int("DB_PORT", 3306, minimum=1)
    database = os.getenv("DB_NAME", "print_db")
    key = (host, port, user, database)

    with _POOLS_LOCK:
        if key not in _POOLS:
            max_size = env_int("DB_POOL_SIZE", 15, minimum=2)
            timeout = env_int("DB_POOL_TIMEOUT", 10, minimum=1)
            _POOLS[key] = ConnectionPool(
                host=host,
                port=port,
                user=user,
                password=password,
                database=database,
                max_size=max_size,
                timeout=timeout,
            )
        return _POOLS[key]


def get_connection():
    """Establish or retrieve a pooled database connection."""
    pool = get_pool()
    return pool.get_connection()


def close_all_connections():
    """Drain and close all connection pools."""
    with _POOLS_LOCK:
        for pool in _POOLS.values():
            try:
                pool.close_all()
            except Exception as e:
                logger.warning("Error closing connection pool: %s", e)
        _POOLS.clear()


def test_connection() -> bool:
    """Check database health."""
    try:
        with get_connection() as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT 1")
                return True
    except Exception as e:
        logger.warning("[DB Error] %s", e)
        return False
