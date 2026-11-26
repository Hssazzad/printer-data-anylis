"""Connection pool must not hand out connections stuck in an old transaction.

Connections use autocommit=False, so a SELECT opens a transaction with a
fixed REPEATABLE READ snapshot. If a connection goes back to the pool with
that transaction still open, the next borrower keeps seeing old data.
"""

import os
import unittest

import pymysql

import db.connection as dbc
from isolated_test_schema import IsolatedSchema


class _FakeRaw:
    def __init__(self):
        self.rollbacks = 0
        self.closed = False

    def rollback(self):
        self.rollbacks += 1

    def ping(self, reconnect=True):
        return True

    def close(self):
        self.closed = True


class PoolReleaseTests(unittest.TestCase):
    def _pool(self):
        return dbc.ConnectionPool("h", 1, "u", "p", "d", max_size=2, timeout=1)

    def test_release_ends_the_open_transaction(self):
        pool, raw = self._pool(), _FakeRaw()
        pool.release(raw)
        self.assertEqual(raw.rollbacks, 1)
        self.assertFalse(raw.closed)

    def test_connection_that_cannot_roll_back_is_discarded(self):
        pool, raw = self._pool(), _FakeRaw()
        raw.rollback = lambda: (_ for _ in ()).throw(pymysql.MySQLError("gone"))
        pool._created_count = 1
        pool.release(raw)
        self.assertTrue(raw.closed)
        self.assertEqual(pool._created_count, 0)
        self.assertTrue(pool._pool.empty())


class PoolFreshReadTests(unittest.TestCase):
    """Live check on a throwaway schema; real data is never touched."""

    def setUp(self):
        self.schema = IsolatedSchema("zz_pool_test_", tables=[], copy_rows=())
        self.schema.create(lambda cur: (cur.execute("CREATE TABLE t (id INT PRIMARY KEY)"),
                                        cur.execute("INSERT INTO t VALUES (1)")))

    def tearDown(self):
        dbc.close_all_connections()
        self.schema.drop()

    def _count(self):
        with dbc.get_connection() as conn, conn.cursor() as cur:
            cur.execute("SELECT COUNT(*) AS n FROM t")
            return cur.fetchone()["n"]

    def test_reused_connection_sees_rows_committed_elsewhere(self):
        self.assertEqual(self._count(), 1)
        user, password = dbc._credentials()
        other = pymysql.connect(host=os.getenv("DB_HOST", "127.0.0.1"), port=int(os.getenv("DB_PORT", 3306)),
                                user=user, password=password, database=os.environ["DB_NAME"], autocommit=True)
        try:
            with other.cursor() as cur:
                cur.execute("INSERT INTO t VALUES (2)")
        finally:
            other.close()
        self.assertEqual(self._count(), 2)


if __name__ == "__main__":
    unittest.main()
