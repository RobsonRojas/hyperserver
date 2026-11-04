"""Runs the Postgres renderings of the dialect helpers (edge-host/src/store.h) against a real Postgres.
Needs PG_TEST_PSQL (see test_pg_migrate.py) and the built edge-host/test_store_sql binary; skipped otherwise."""
import os
import shlex
import subprocess
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
BIN = os.path.join(HERE, "..", "edge-host", "test_store_sql")
PSQL = os.environ.get("PG_TEST_PSQL")


@unittest.skipUnless(PSQL and os.path.exists(BIN), "PG_TEST_PSQL or test_store_sql not available")
class StoreSqlPostgres(unittest.TestCase):
    def psql(self, sql):
        r = subprocess.run(shlex.split(PSQL) + ["-X", "-At", "-v", "ON_ERROR_STOP=1", "-c", sql], capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, sql + "\n" + r.stderr)
        return r.stdout.strip().splitlines()[-1] if r.stdout.strip() else ""

    def setUp(self):
        out = subprocess.run([BIN, "dump-pg"], capture_output=True, text=True, check=True).stdout.splitlines()
        self.r = [l.replace(" t (", " pg_dialect_t (") for l in out]  # now, ago, minus, plus_months, age_seconds, older_than, insert_ignore, upsert

    def test_timestamps_have_the_text_shape(self):
        for i in (0, 1):
            self.assertRegex(self.psql(self.r[i]), r"^\d{4}-\d\d-\d\d \d\d:\d\d:\d\d$")
        self.assertEqual(self.psql(self.r[2]), "2025-10-03 00:00:00")
        self.assertEqual(self.psql(self.r[3].replace("(2)::int", "(2)::int")), "2026-03-31 10:00:00")

    def test_age_and_older_than(self):
        self.assertGreater(int(self.psql(self.r[4])), 100000000)
        # the "?" parameter is the SQLite-style "-90 days" string; psql has no binding, so substitute it
        self.assertEqual(self.psql(self.r[5].replace("?", "'-90 days'")), "t")
        self.assertEqual(self.psql(self.r[5].replace("?", "'-9999 days'")), "f")

    def test_insert_ignore_and_upsert(self):
        self.psql("DROP TABLE IF EXISTS pg_dialect_t")
        self.psql("CREATE TABLE pg_dialect_t (k TEXT PRIMARY KEY, v BIGINT)")
        try:
            sub = lambda q, a, b: q.replace("?", "'%s'" % a, 1).replace("?", str(b), 1)
            self.psql(sub(self.r[7], "a", 1))
            self.psql(sub(self.r[7], "a", 2))
            self.psql(sub(self.r[6], "a", 9))
            self.assertEqual(self.psql("SELECT v FROM pg_dialect_t WHERE k = 'a'"), "2")
            self.assertEqual(self.psql("SELECT count(*) FROM pg_dialect_t"), "1")
        finally:
            self.psql("DROP TABLE pg_dialect_t")


if __name__ == "__main__":
    unittest.main()
