"""Focused tests for the migration/seed runner in edge-host/src/migrations.h.

The runner executes at startup, resolving its `migrations/` and `seeds/`
directories relative to the executable. Each test therefore copies the built
`edge_host` binary into a throwaway directory next to the migration files it
wants to exercise, starts it, and inspects the resulting SQLite database.

Run from the repository root after building edge-host:

    python3 -m unittest tests.test_migrations -v
"""

from __future__ import annotations

import os
import shutil
import signal
import sqlite3
import subprocess
import tempfile
import time
import unittest

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
# This file tests the SQLite runner inside the edge binary, so it always uses the real binary (never the Postgres
# wrapper of tests/run_suite_postgres.sh). The Postgres runner is tested in test_pg_migrate.py.
BINARY = os.path.join(REPO_ROOT, "edge-host", "edge_host")
DB_NAME = "hosting_admin.sqlite"

_next_port = [18200]


def _allocate_port() -> int:
    port = _next_port[0]
    _next_port[0] += 1
    return port


class MigrationRunnerCase(unittest.TestCase):
    """Shared harness: start the binary against a scratch dir and DB."""

    workdir: str
    proc: subprocess.Popen | None

    def setUp(self):
        if not os.path.isfile(BINARY):
            self.skipTest(f"edge_host binary not found at {BINARY}; build it first")
        self.workdir = tempfile.mkdtemp(prefix="superserver-mig-")
        self.proc = None

    def tearDown(self):
        self.stop_server()
        shutil.rmtree(self.workdir, ignore_errors=True)

    # ---------------------------------------------------------------- helpers
    def write_sql(self, subdir: str, name: str, sql: str):
        path = os.path.join(self.workdir, subdir)
        os.makedirs(path, exist_ok=True)
        with open(os.path.join(path, name), "w", encoding="utf-8") as handle:
            handle.write(sql)

    def start_server(self) -> subprocess.Popen:
        """Copy the binary next to the scratch dir's resources and launch it."""
        target = os.path.join(self.workdir, "edge_host")
        shutil.copy2(BINARY, target)
        for sub in ("migrations", "seeds"):
            os.makedirs(os.path.join(self.workdir, sub), exist_ok=True)
        env = dict(os.environ)
        env["EDGE_PORT"] = str(_allocate_port())
        self.proc = subprocess.Popen(
            [target],
            cwd=self.workdir,
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            preexec_fn=os.setsid,
        )
        return self.proc

    def stop_server(self):
        if self.proc and self.proc.poll() is None:
            try:
                os.killpg(os.getpgid(self.proc.pid), signal.SIGTERM)
            except OSError:
                pass
            try:
                self.proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                try:
                    os.killpg(os.getpgid(self.proc.pid), signal.SIGKILL)
                except OSError:
                    pass
                self.proc.wait(timeout=5)

    def output(self) -> str:
        """Read everything the (now stopped) process wrote to stdout/stderr."""
        if not self.proc:
            return ""
        out = self.proc.stdout.read() if self.proc.stdout else b""
        err = self.proc.stderr.read() if self.proc.stderr else b""
        return (out or b"").decode("utf-8", "replace") + (err or b"").decode("utf-8", "replace")

    def wait_for(self, predicate, timeout: float = 10.0) -> bool:
        deadline = time.time() + timeout
        while time.time() < deadline:
            try:
                if predicate():
                    return True
            except sqlite3.Error:
                pass  # database not ready yet
            if self.proc and self.proc.poll() is not None:
                # Process died; give the predicate one last chance.
                try:
                    return predicate()
                except sqlite3.Error:
                    return False
            time.sleep(0.1)
        return False

    def db_path(self) -> str:
        return os.path.join(self.workdir, DB_NAME)

    def connect(self) -> sqlite3.Connection:
        return sqlite3.connect(self.db_path(), timeout=2)

    def applied_migrations(self) -> list[str]:
        with self.connect() as conn:
            rows = conn.execute("SELECT version FROM schema_migrations ORDER BY version").fetchall()
        return [r[0] for r in rows]

    def table_names(self) -> list[str]:
        with self.connect() as conn:
            rows = conn.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table' ORDER BY name"
            ).fetchall()
        return [r[0] for r in rows]

    def schema_snapshot(self) -> list[tuple]:
        with self.connect() as conn:
            return conn.execute(
                "SELECT type, name, sql FROM sqlite_master ORDER BY type, name"
            ).fetchall()

    def wait_for_migration(self, name: str) -> bool:
        def applied():
            return name in self.applied_migrations()

        return self.wait_for(applied)

    # ------------------------------------------------------------------ tests
    def test_01_rerun_is_a_noop(self):
        """Starting twice runs an unrecorded migration once and changes nothing."""
        self.write_sql(
            "migrations",
            "001_create_widgets.sql",
            "CREATE TABLE widgets (id INTEGER PRIMARY KEY, name TEXT NOT NULL);\n",
        )

        self.start_server()
        self.assertTrue(self.wait_for_migration("001_create_widgets.sql"),
                        "migration was not applied on first start")
        self.stop_server()
        first_schema = self.schema_snapshot()
        first_migrations = self.applied_migrations()

        # Second start against the same database.
        self.start_server()
        # Give it a moment to run (or skip) migrations before we shut it down.
        time.sleep(1.0)
        self.stop_server()
        second_out = self.output()

        self.assertEqual(self.applied_migrations(), first_migrations)
        self.assertEqual(self.schema_snapshot(), first_schema)
        self.assertIn("widgets", self.table_names())
        self.assertNotIn(
            "Running migration: 001_create_widgets.sql",
            second_out,
            "an already-applied migration was re-executed",
        )

    def test_02_additive_columns_are_idempotent(self):
        """An ADD COLUMN for an existing column is skipped; a new one still applies."""
        # `email` is created by sync_schema, so adding it must be tolerated.
        self.write_sql(
            "migrations",
            "001_add_users_email.sql",
            "-- already provided by sync_schema\nALTER TABLE users ADD COLUMN email TEXT;\n",
        )
        # `note` does not exist yet and must actually be added. A table that is
        # not part of the ORM model is used so a later sync_schema() leaves it be.
        self.write_sql(
            "migrations",
            "002_add_widgets_note.sql",
            "CREATE TABLE widgets (id INTEGER PRIMARY KEY);\n"
            "ALTER TABLE widgets ADD COLUMN note TEXT;\n",
        )

        self.start_server()
        self.assertTrue(self.wait_for_migration("001_add_users_email.sql"))
        self.assertTrue(self.wait_for_migration("002_add_widgets_note.sql"))
        self.stop_server()
        out = self.output()

        with self.connect() as conn:
            user_columns = [row[1] for row in conn.execute("PRAGMA table_info(users)").fetchall()]
            widget_columns = [row[1] for row in conn.execute("PRAGMA table_info(widgets)").fetchall()]
        self.assertEqual(user_columns.count("email"), 1)
        self.assertIn("note", widget_columns)
        self.assertIn("skipping ADD COLUMN email", out)

    def test_03_failing_migration_rolls_back_and_is_not_recorded(self):
        """A migration that fails midway leaves no partial state and aborts startup."""
        self.write_sql(
            "migrations",
            "001_partial.sql",
            "CREATE TABLE partial_widgets (id INTEGER PRIMARY KEY);\n"
            "INSERT INTO does_not_exist VALUES (1);\n",
        )

        proc = self.start_server()
        try:
            proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            self.fail("startup did not abort after a failing migration")

        self.assertNotEqual(proc.returncode, 0)

        # The database exists (sync_schema created it) but the failed migration
        # left no partial state and was not recorded.
        self.assertNotIn("partial_widgets", self.table_names())
        self.assertNotIn("001_partial.sql", self.applied_migrations())

        out = self.output()
        self.assertIn("001_partial.sql", out)
        self.assertIn("does_not_exist", out)

    def test_04_seeds_are_idempotent(self):
        """Running seeds more than once does not duplicate rows."""
        self.write_sql(
            "migrations",
            "001_create_widgets.sql",
            "CREATE TABLE widgets (id INTEGER PRIMARY KEY, name TEXT NOT NULL);\n",
        )
        self.write_sql(
            "seeds",
            "001_seed_widgets.sql",
            "INSERT OR IGNORE INTO widgets (id, name) VALUES (1, 'first');\n",
        )

        self.start_server()
        self.assertTrue(self.wait_for_migration("001_create_widgets.sql"))
        time.sleep(1.0)
        self.stop_server()

        with self.connect() as conn:
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM widgets").fetchone()[0], 1)
            self.assertEqual(
                [r[0] for r in conn.execute("SELECT version FROM schema_seeds").fetchall()],
                ["001_seed_widgets.sql"],
            )

        # A second start must skip both the migration and the seed.
        self.start_server()
        time.sleep(1.0)
        self.stop_server()
        out = self.output()

        with self.connect() as conn:
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM widgets").fetchone()[0], 1)
        self.assertNotIn("Running seed: 001_seed_widgets.sql", out)


if __name__ == "__main__":
    unittest.main(verbosity=2)
