"""Backup and verification of the Postgres database (openspec: migrate-sqlite-to-postgres, 7.1, 7.2, 7.4).
Needs PG_TEST_CONTAINER (a postgres container; the tools run inside it with `docker exec`) and EDGE_FULL_DB.
Skipped otherwise."""
import os
import shlex
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
import uuid

HERE = os.path.dirname(os.path.abspath(__file__))
OPS = os.path.join(HERE, "..", "ops")
CONTAINER = os.environ.get("PG_TEST_CONTAINER")
FULL = os.environ.get("EDGE_FULL_DB")


def dexec(*args, stdin=None, check=True):
    return subprocess.run(["docker", "exec", "-i", CONTAINER, *args], input=stdin, capture_output=True, text=True, check=check)


@unittest.skipUnless(CONTAINER and FULL and os.path.exists(FULL), "PG_TEST_CONTAINER / EDGE_FULL_DB not set")
class PostgresBackup(unittest.TestCase):
    def setUp(self):
        self.db = "bk_" + uuid.uuid4().hex[:8]
        self.tmp = tempfile.mkdtemp(prefix="pg-backup-")
        dexec("psql", "-U", "postgres", "-qAt", "-c", "CREATE DATABASE " + self.db)
        self.psql_cmd = "docker exec -i %s psql -U postgres -d %s" % (CONTAINER, self.db)
        env = dict(os.environ, PG_PSQL=self.psql_cmd)
        subprocess.run([sys.executable, os.path.join(OPS, "pg_migrate.py"), "backfill", "--sqlite", FULL], env=env, check=True, capture_output=True)
        self.q("INSERT INTO users (username, password_hash, role_id, email, created_at, account_type, parent_account_id) "
               "VALUES ('bk-ana', 'h', 2, 'bk@x.com', 't', 'direct', 0)")
        self.dsn = "postgresql://postgres:test@127.0.0.1:5432/" + self.db        # as seen from inside the container
        self.env = dict(os.environ, PG_DSN=self.dsn, PG_ADMIN_DSN="postgresql://postgres:test@127.0.0.1:5432/postgres",
                        BACKUP_DIR=os.path.join(self.tmp, "b"), BACKUP_KEEP="3",
                        PG_DUMP="docker exec -i %s pg_dump" % CONTAINER, PG_RESTORE="docker exec -i %s pg_restore" % CONTAINER,
                        PSQL="docker exec -i %s psql" % CONTAINER)

    def tearDown(self):
        dexec("psql", "-U", "postgres", "-qAt", "-c", "DROP DATABASE IF EXISTS %s WITH (FORCE)" % self.db, check=False)
        shutil.rmtree(self.tmp, ignore_errors=True)

    def q(self, sql):
        r = dexec("psql", "-U", "postgres", "-d", self.db, "-qAt", "-c", sql)
        return r.stdout.strip()

    def run_script(self, name, **extra):
        return subprocess.run(["bash", os.path.join(OPS, name)], env=dict(self.env, **extra), capture_output=True, text=True)

    def dumps(self):
        d = os.path.join(self.tmp, "b")
        return sorted(f for f in os.listdir(d) if f.endswith(".dump")) if os.path.isdir(d) else []

    def prom(self, name):
        with open(os.path.join(self.tmp, "b", name)) as f:
            return dict(ln.split(" ", 1) for ln in f.read().splitlines() if not ln.startswith("#"))

    def test_backup_verifies_and_is_observable(self):
        r = self.run_script("backup-postgres.sh")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(len(self.dumps()), 1)
        self.assertEqual(self.prom("backup.prom")["superserver_backup_last_success"].strip(), "1")
        r = self.run_script("verify-backup-postgres.sh")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("backup verified", r.stdout)
        self.assertEqual(self.prom("verify.prom")["superserver_backup_verify_ok"].strip(), "1")
        # the scratch database was dropped
        left = dexec("psql", "-U", "postgres", "-qAt", "-c", "SELECT count(*) FROM pg_database WHERE datname LIKE 'verify\\_%'").stdout.strip()
        self.assertEqual(left, "0")

    def test_restore_gives_back_the_data(self):
        self.run_script("backup-postgres.sh")
        self.q("DELETE FROM users WHERE username = 'bk-ana'")
        newest = os.path.join(self.tmp, "b", self.dumps()[-1])
        dexec("psql", "-U", "postgres", "-qAt", "-c", "CREATE DATABASE %s_restored" % self.db)
        try:
            with open(newest, "rb") as f:
                r = subprocess.run(["docker", "exec", "-i", CONTAINER, "pg_restore", "-U", "postgres", "-d", self.db + "_restored", "--no-owner"],
                                   stdin=f, capture_output=True)
            self.assertEqual(r.returncode, 0, r.stderr)
            got = dexec("psql", "-U", "postgres", "-d", self.db + "_restored", "-qAt", "-c", "SELECT count(*) FROM users WHERE username = 'bk-ana'").stdout.strip()
            self.assertEqual(got, "1")
        finally:
            dexec("psql", "-U", "postgres", "-qAt", "-c", "DROP DATABASE IF EXISTS %s_restored WITH (FORCE)" % self.db, check=False)

    def test_a_corrupted_dump_is_detected(self):
        self.run_script("backup-postgres.sh")
        newest = os.path.join(self.tmp, "b", self.dumps()[-1])
        with open(newest, "r+b") as f:
            f.seek(0, 2)
            size = f.tell()
            f.seek(size // 2)
            f.write(b"\x00CORRUPTED\x00" * 50)
        r = self.run_script("verify-backup-postgres.sh")
        self.assertNotEqual(r.returncode, 0, r.stdout)
        self.assertEqual(self.prom("verify.prom")["superserver_backup_verify_ok"].strip(), "0")

    def test_a_difference_between_the_backup_and_the_database_is_detected(self):
        self.run_script("backup-postgres.sh")
        self.q("INSERT INTO users (username, password_hash, role_id, email, created_at, account_type, parent_account_id) "
               "VALUES ('bk-late', 'h', 2, 'late@x.com', 't', 'direct', 0)")
        r = self.run_script("verify-backup-postgres.sh")
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("users", r.stderr)
        r = self.run_script("verify-backup-postgres.sh", VERIFY_TOLERANCE="5")   # writes since the dump are tolerated on request
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

    def test_retention_keeps_the_newest_and_never_all(self):
        for _ in range(5):
            self.assertEqual(self.run_script("backup-postgres.sh").returncode, 0)
            time.sleep(1.1)  # distinct timestamps
        self.assertEqual(len(self.dumps()), 3)
        r = self.run_script("backup-postgres.sh", BACKUP_KEEP="0")   # a nonsense setting still keeps one
        self.assertEqual(r.returncode, 0)
        self.assertEqual(len(self.dumps()), 1)

    def test_a_failed_backup_is_loud_and_leaves_no_partial_file(self):
        r = self.run_script("backup-postgres.sh", PG_DSN="postgresql://postgres:wrong@127.0.0.1:5432/nonexistent_db")
        self.assertNotEqual(r.returncode, 0)
        self.assertEqual(self.dumps(), [])
        self.assertFalse([f for f in os.listdir(os.path.join(self.tmp, "b")) if f.endswith(".partial")])
        self.assertEqual(self.prom("backup.prom")["superserver_backup_last_success"].strip(), "0")
        # the live database is untouched
        self.assertEqual(self.q("SELECT count(*) FROM users WHERE username = 'bk-ana'"), "1")

    def test_verification_without_any_backup_fails(self):
        os.makedirs(os.path.join(self.tmp, "b"))
        r = self.run_script("verify-backup-postgres.sh")
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("no backup found", r.stderr)

    def test_restore_drill_brings_the_platform_back_and_measures_it(self):
        """Backup, lose the database, restore into a clean one, start the edge on it, and check the data. Prints RTO."""
        import http.client
        import json
        import signal
        binary = os.path.join(HERE, "..", "edge-host", "edge_host")
        if not os.path.exists(binary) or not os.environ.get("PG_SUITE_HOST_DSN_BASE"):
            self.skipTest("edge_host or PG_SUITE_HOST_DSN_BASE (host-side DSN prefix) not available")
        self.assertEqual(self.run_script("backup-postgres.sh").returncode, 0)
        taken_at = time.time()
        marker = self.q("SELECT count(*) FROM users")
        newest = os.path.join(self.tmp, "b", self.dumps()[-1])
        # the disaster
        dexec("psql", "-U", "postgres", "-qAt", "-c", "DROP DATABASE %s WITH (FORCE)" % self.db)
        started = time.time()
        restored = self.db + "_new"
        dexec("psql", "-U", "postgres", "-qAt", "-c", "CREATE DATABASE " + restored)
        try:
            with open(newest, "rb") as f:
                r = subprocess.run(["docker", "exec", "-i", CONTAINER, "pg_restore", "-U", "postgres", "-d", restored, "--no-owner"],
                                   stdin=f, capture_output=True)
            self.assertEqual(r.returncode, 0, r.stderr)
            # the restored data, before the platform starts (it seeds the administrator when it comes up)
            self.assertEqual(dexec("psql", "-U", "postgres", "-d", restored, "-qAt", "-c", "SELECT count(*) FROM users").stdout.strip(), marker)
            self.assertEqual(dexec("psql", "-U", "postgres", "-d", restored, "-qAt", "-c", "SELECT count(*) FROM users WHERE username = 'bk-ana'").stdout.strip(), "1")
            port = 18530
            env = dict(os.environ, METADATA_BACKEND="postgres", PG_DSN=os.environ["PG_SUITE_HOST_DSN_BASE"] + restored,
                       EDGE_PORT=str(port), EDGE_DEV_MODE="1", ADMIN_USERNAME="siteadmin", ADMIN_PASSWORD="adminpass123", DEPLOY_SECRET="x")
            proc = subprocess.Popen([binary], cwd=self.tmp, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, preexec_fn=os.setsid)
            try:
                token = None
                for _ in range(100):
                    try:
                        c = http.client.HTTPConnection("127.0.0.1", port, timeout=2)
                        c.request("POST", "/api/login", json.dumps({"username": "siteadmin", "password": "adminpass123"}), {"Content-Type": "application/json"})
                        resp = c.getresponse()
                        data = json.loads(resp.read() or b"{}")
                        c.close()
                        if resp.status == 200:
                            token = data["token"]
                            break
                    except (OSError, ValueError):
                        pass
                    time.sleep(0.2)
                rto = time.time() - started
                self.assertIsNotNone(token, "the platform did not serve on the restored database")
                got = dexec("psql", "-U", "postgres", "-d", restored, "-qAt", "-c", "SELECT count(*) FROM users WHERE username = 'bk-ana'").stdout.strip()
                self.assertEqual(got, "1")     # still there once the platform is serving
                rpo = started - taken_at
                print("\n  restore drill: RTO %.1f s (disaster to first successful login), data written after the dump is lost "
                      "(here %.1f s old)" % (rto, rpo))
                self.assertLess(rto, 60)
            finally:
                try:
                    pgid = os.getpgid(proc.pid)
                    os.killpg(pgid, signal.SIGTERM)
                    try:
                        proc.wait(timeout=10)
                    except subprocess.TimeoutExpired:
                        pass
                    os.killpg(pgid, signal.SIGKILL)
                except (ProcessLookupError, PermissionError):
                    pass
        finally:
            dexec("psql", "-U", "postgres", "-qAt", "-c", "DROP DATABASE IF EXISTS %s WITH (FORCE)" % restored, check=False)


if __name__ == "__main__":
    unittest.main()
