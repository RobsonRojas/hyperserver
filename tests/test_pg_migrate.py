"""Contract test for ops/pg_migrate.py (openspec: plan-scale-out, 2.2/2.4/2.6).

Needs a throwaway Postgres: set PG_TEST_PSQL to the psql command, e.g.
  PG_TEST_PSQL="docker exec -i superserver-pg-test psql -U postgres -d superserver_test"
and EDGE_FULL_DB to a SQLite file that already has the full schema (run the edge once in an empty directory).
Skipped when either is missing. Each test works inside its own schema and drops it afterwards.
"""
import os
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import unittest
import uuid

HERE = os.path.dirname(os.path.abspath(__file__))
TOOL = os.path.join(HERE, "..", "ops", "pg_migrate.py")
PSQL = os.environ.get("PG_TEST_PSQL")
FULL = os.environ.get("EDGE_FULL_DB")

TRICKY = "linha1\nlinha2\ttab \\ barra \r fim ' aspas \" ção ✓ \\N"


@unittest.skipUnless(PSQL and FULL and os.path.exists(FULL), "PG_TEST_PSQL / EDGE_FULL_DB not set")
class PgMigrate(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.db = os.path.join(self.tmp, "src.sqlite")
        shutil.copy(FULL, self.db)
        self.schema = "t_" + uuid.uuid4().hex[:8]
        self.env = dict(os.environ, PG_PSQL=PSQL, PG_SCHEMA=self.schema)
        self.psql("CREATE SCHEMA " + self.schema, schema=False)
        con = sqlite3.connect(self.db)
        con.execute("DELETE FROM roles")
        con.execute("INSERT INTO roles (id, name) VALUES (1,'admin'),(2,'user')")
        con.execute("INSERT INTO users (id, username, password_hash, password_salt, role_id, email, created_at, account_type, parent_account_id)"
                    " VALUES (5,'ana',?,NULL,2,'a@x.com','2026-01-01 00:00:00','owner',0)", (TRICKY,))
        con.execute("INSERT INTO users (id, username, password_hash, password_salt, role_id, email, created_at, account_type, parent_account_id)"
                    " VALUES (9,'bia','h','s',1,'b@x.com','2026-01-02 00:00:00','owner',0)")
        con.execute("INSERT INTO sessions (token, user_id, expires_at, surface) VALUES ('t1',5,NULL,'')")
        con.execute("INSERT INTO rate_buckets (bucket, tokens, updated_ms) VALUES ('a', 3.0, 1), ('b', 0.1, 2)")
        con.execute("INSERT INTO locks VALUES ('site:x','o',7,123)")
        con.commit()
        con.close()

    def tearDown(self):
        self.psql("DROP SCHEMA %s CASCADE" % self.schema, schema=False)
        shutil.rmtree(self.tmp, ignore_errors=True)

    def psql(self, sql, schema=True):
        import shlex
        r = subprocess.run(shlex.split(PSQL) + ["-X", "-At", "-c", sql], capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        return r.stdout.strip()

    def tool(self, *args, ok=True):
        r = subprocess.run([sys.executable, TOOL, *args], capture_output=True, text=True, env=self.env)
        if ok:
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        return r

    def q(self, sql):
        return self.psql("SET search_path TO %s; %s" % (self.schema, sql)).splitlines()[-1]

    def test_roundtrip_is_lossless(self):
        self.tool("backfill", "--sqlite", self.db)
        self.assertEqual(self.q("SELECT count(*) FROM users"), "2")
        self.assertEqual(self.q("SELECT tokens FROM rate_buckets WHERE bucket='b'"), "0.1")
        self.tool("verify", "--sqlite", self.db)
        back = os.path.join(self.tmp, "back.sqlite")
        self.tool("reverse", "--sqlite", back)
        a, b = sqlite3.connect(self.db), sqlite3.connect(back)
        for (t,) in a.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'"):
            self.assertEqual(sorted(a.execute('SELECT * FROM "%s"' % t).fetchall(), key=repr),
                             sorted(b.execute('SELECT * FROM "%s"' % t).fetchall(), key=repr), t)
        self.assertEqual(b.execute("SELECT password_hash FROM users WHERE id=5").fetchone()[0], TRICKY)
        self.assertEqual(
            [r[0] for r in a.execute("SELECT sql FROM sqlite_master WHERE sql IS NOT NULL ORDER BY name")],
            [r[0] for r in b.execute("SELECT sql FROM sqlite_master WHERE sql IS NOT NULL ORDER BY name")])
        self.tool("reverse", "--sqlite", back, ok=False)  # never overwrites

    def test_identity_continues_after_backfill(self):
        self.tool("backfill", "--sqlite", self.db)
        self.q("INSERT INTO users (username,password_hash,role_id,email,created_at,account_type,parent_account_id)"
               " VALUES ('novo','h',2,'n@x.com','t','owner',0)")
        self.assertEqual(self.q("SELECT max(id) FROM users"), "10")

    def test_applied_once(self):
        self.tool("backfill", "--sqlite", self.db)
        self.q("DELETE FROM users WHERE id=9")
        r = self.tool("backfill", "--sqlite", self.db)  # second run: marker present, no-op, does not re-copy
        self.assertIn("already applied", r.stdout + r.stderr)
        self.assertEqual(self.q("SELECT count(*) FROM users"), "1")

    def test_verify_detects_divergence(self):
        self.tool("backfill", "--sqlite", self.db)
        prom = os.path.join(self.tmp, "m.prom")
        self.q("UPDATE users SET email='mudou@x.com' WHERE id=9")
        r = self.tool("verify", "--sqlite", self.db, "--prom-file", prom, ok=False)
        self.assertEqual(r.returncode, 1)
        self.assertIn("DIVERGED", r.stdout)
        with open(prom) as f:
            text = f.read()
        self.assertIn('superserver_metadata_divergence_total{table="users"} 1', text)
        self.assertIn('superserver_metadata_divergence_total{table="roles"} 0', text)

    def test_immutability_triggers_survive(self):
        con = sqlite3.connect(self.db)
        con.execute("INSERT OR IGNORE INTO plans VALUES (1,'free','Free','t')")
        con.execute("INSERT OR IGNORE INTO plan_versions VALUES (1,1,1,0,'BRL',30,'{}','{}','t')")
        con.commit()
        con.close()
        self.tool("backfill", "--sqlite", self.db)
        import shlex
        for stmt in ("UPDATE plan_versions SET price_cents = 5", "DELETE FROM plan_versions"):
            r = subprocess.run(shlex.split(PSQL) + ["-X", "-c", "SET search_path TO %s; %s" % (self.schema, stmt)],
                               capture_output=True, text=True)
            self.assertNotEqual(r.returncode, 0)
            self.assertIn("plan versions are immutable", r.stderr)
        self.assertEqual(self.q("SELECT count(*) FROM plan_versions WHERE price_cents = 5"), "0")


MIGRATIONS = os.path.join(HERE, "..", "edge-host", "migrations")
SEEDS = os.path.join(HERE, "..", "edge-host", "seeds")


@unittest.skipUnless(PSQL and FULL and os.path.exists(FULL), "PG_TEST_PSQL / EDGE_FULL_DB not set")
class PgMigrateRunner(PgMigrate):
    """`pg_migrate.py migrate`: the Postgres counterpart of tests/test_migrations.py (openspec: migrate-sqlite-to-postgres, 2.2/5.5)."""

    def setUp(self):
        super().setUp()
        self.tool("backfill", "--sqlite", self.db)
        self.dir = os.path.join(self.tmp, "mig")
        self.seeds = os.path.join(self.tmp, "seeds")
        os.makedirs(self.dir)
        os.makedirs(self.seeds)

    def write(self, name, sql, seeds=False):
        with open(os.path.join(self.seeds if seeds else self.dir, name), "w") as f:
            f.write(sql)

    def migrate(self, ok=True, migrations=None):
        return self.tool("migrate", "--migrations", migrations or self.dir, "--seeds", self.seeds, ok=ok)

    def test_rerun_is_a_noop(self):
        self.write("900_widgets.sql", "CREATE TABLE IF NOT EXISTS widgets (id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL);\n"
                                      "INSERT INTO widgets (name) VALUES ('a');")
        self.assertIn("1 applied", self.migrate().stdout)
        self.assertIn("0 applied", self.migrate().stdout)
        self.assertEqual(self.q("SELECT count(*) FROM widgets"), "1")
        self.assertEqual(self.q("SELECT count(*) FROM schema_migrations WHERE version = '900_widgets.sql'"), "1")

    def test_additive_column_already_present_is_tolerated(self):
        self.write("900_email.sql", "ALTER TABLE users ADD COLUMN email TEXT NOT NULL DEFAULT '';")
        self.write("901_new.sql", "ALTER TABLE users ADD COLUMN nickname TEXT NOT NULL DEFAULT '';")
        self.migrate()
        self.assertEqual(self.q("SELECT count(*) FROM information_schema.columns WHERE table_schema = current_schema() "
                                "AND table_name = 'users' AND column_name = 'nickname'"), "1")
        self.assertEqual(self.q("SELECT count(*) FROM schema_migrations WHERE version IN ('900_email.sql', '901_new.sql')"), "2")

    def test_failing_migration_rolls_back_and_is_not_recorded(self):
        self.write("900_good.sql", "CREATE TABLE IF NOT EXISTS gadgets (id INTEGER PRIMARY KEY, name TEXT);")
        self.write("901_bad.sql", "CREATE TABLE IF NOT EXISTS half (id INTEGER PRIMARY KEY);\nINSERT INTO no_such_table VALUES (1);")
        r = self.migrate(ok=False)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("901_bad.sql", r.stdout + r.stderr)
        self.assertEqual(self.q("SELECT to_regclass('half') IS NULL"), "t")                      # rolled back
        self.assertEqual(self.q("SELECT count(*) FROM schema_migrations WHERE version = '901_bad.sql'"), "0")
        self.assertEqual(self.q("SELECT count(*) FROM schema_migrations WHERE version = '900_good.sql'"), "1")  # earlier one kept

    def test_seeds_are_idempotent(self):
        self.write("900_seed.sql", "INSERT OR IGNORE INTO roles (id, name) VALUES (77, 'auditor');", seeds=True)
        self.migrate()
        self.migrate()
        self.assertEqual(self.q("SELECT count(*) FROM roles WHERE name = 'auditor'"), "1")

    def test_two_runners_at_once_apply_once(self):
        self.write("900_counter.sql", "CREATE TABLE IF NOT EXISTS counter (n INTEGER NOT NULL);\nINSERT INTO counter (n) VALUES (1);")
        procs = [subprocess.Popen([sys.executable, TOOL, "migrate", "--migrations", self.dir, "--seeds", self.seeds],
                                  stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, env=self.env) for _ in range(4)]
        codes = [p.wait() for p in procs]
        self.assertEqual(codes, [0, 0, 0, 0])
        self.assertEqual(self.q("SELECT count(*) FROM counter"), "1")

    def test_a_database_without_a_schema_is_refused(self):
        self.psql("DROP SCHEMA %s CASCADE; CREATE SCHEMA %s" % (self.schema, self.schema), schema=False)
        r = self.migrate(ok=False)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("no schema yet", r.stdout + r.stderr)

    def test_the_projects_own_migrations_bring_an_older_schema_up_to_date(self):
        """A database created before migration 033 gets exactly the same schema as a fresh one."""
        con = sqlite3.connect(self.db)
        con.execute("ALTER TABLE crm_forms DROP COLUMN position")
        con.execute("DELETE FROM schema_migrations WHERE version = '033_crm_forms_position.sql'")
        con.commit()
        con.close()
        self.psql("DROP SCHEMA %s CASCADE; CREATE SCHEMA %s" % (self.schema, self.schema), schema=False)
        self.tool("backfill", "--sqlite", self.db)
        self.assertEqual(self.q("SELECT count(*) FROM information_schema.columns WHERE table_schema = current_schema() "
                                "AND table_name = 'crm_forms' AND column_name = 'position'"), "0")
        self.tool("migrate", "--migrations", MIGRATIONS, "--seeds", SEEDS)
        self.assertEqual(self.q("SELECT count(*) FROM information_schema.columns WHERE table_schema = current_schema() "
                                "AND table_name = 'crm_forms' AND column_name = 'position'"), "1")
        self.assertIn("0 applied", self.tool("migrate", "--migrations", MIGRATIONS, "--seeds", SEEDS).stdout)


if __name__ == "__main__":
    unittest.main()
