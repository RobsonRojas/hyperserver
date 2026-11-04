"""Failure injection against a real Postgres (openspec: migrate-sqlite-to-postgres, 3.3, 3.6).
The connection-killed-mid-transaction case (3.4) and the "no request lost after a restart" case are in
edge-host/tests/test_store_pg.cpp, which can hold a transaction open and kill a single connection; an HTTP version of them
could not tell the fixed code from the broken one (checked), so it is not here.
Needs PG_TEST_PSQL (see test_pg_migrate.py), PG_TEST_CONTAINER (the container to stop/start), PG_SUITE_DSN and
EDGE_FULL_DB. Skipped otherwise."""
import http.client
import json
import os
import shlex
import shutil
import signal
import subprocess
import tempfile
import time
import unittest
import uuid

HERE = os.path.dirname(os.path.abspath(__file__))
BINARY = os.path.join(HERE, "..", "edge-host", "edge_host")
PSQL = os.environ.get("PG_TEST_PSQL")
CONTAINER = os.environ.get("PG_TEST_CONTAINER")
DSN = os.environ.get("PG_SUITE_DSN")
FULL = os.environ.get("EDGE_FULL_DB")
PORT = int(os.environ.get("TEST_PG_FAILURE_PORT", "18480"))


def psql(sql, schema=None):
    pre = ["-c", "SET search_path TO %s" % schema] if schema else []
    r = subprocess.run(shlex.split(PSQL) + ["-X", "-At", "-v", "ON_ERROR_STOP=1"] + pre + ["-c", sql], capture_output=True, text=True)
    return r.returncode, [ln for ln in r.stdout.splitlines() if ln != "SET"], r.stderr


def call(method, path, body=None, token=None, port=PORT, timeout=15):
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=timeout)
    headers = {"Content-Type": "application/json"}
    if token:
        headers["Authorization"] = "Bearer " + token
    conn.request(method, path, json.dumps(body) if body is not None else None, headers)
    r = conn.getresponse()
    raw = r.read()
    try:
        data = json.loads(raw)
    except ValueError:
        data = {}
    out = (r.status, data, dict((k.lower(), v) for k, v in r.getheaders()))
    conn.close()
    return out


@unittest.skipUnless(PSQL and CONTAINER and DSN and FULL and os.path.exists(FULL) and os.path.exists(BINARY),
                     "PG_TEST_PSQL / PG_TEST_CONTAINER / PG_SUITE_DSN / EDGE_FULL_DB not set")
class PostgresFailure(unittest.TestCase):
    def setUp(self):
        self.schema = "f_" + uuid.uuid4().hex[:8]
        psql("CREATE SCHEMA " + self.schema)
        env = dict(os.environ, PG_SCHEMA=self.schema, PG_PSQL=PSQL)
        subprocess.run(["python3", os.path.join(HERE, "..", "ops", "pg_migrate.py"), "backfill", "--sqlite", FULL],
                       env=env, check=True, capture_output=True)
        self.workdir = tempfile.mkdtemp(prefix="pg-failure-")
        env = dict(os.environ, METADATA_BACKEND="postgres", PG_DSN=DSN, PG_SCHEMA=self.schema, EDGE_PORT=str(PORT),
                   EDGE_DEV_MODE="1", ADMIN_USERNAME="siteadmin", ADMIN_PASSWORD="adminpass123", DEPLOY_SECRET="x", EDGE_RATE_LIMIT_MAX="100000",
                   PG_CONNECT_TIMEOUT="2")
        self.proc = subprocess.Popen([BINARY], cwd=self.workdir, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                     preexec_fn=os.setsid)
        for _ in range(100):
            try:
                if call("GET", "/healthz", port=PORT, timeout=1)[0] == 200:
                    break
            except OSError:
                time.sleep(0.1)
        self.token = call("POST", "/api/login", {"username": "siteadmin", "password": "adminpass123"})[1]["token"]

    def tearDown(self):
        subprocess.run(["docker", "start", CONTAINER], capture_output=True)
        self.wait_pg()
        try:
            pgid = os.getpgid(self.proc.pid)
            os.killpg(pgid, signal.SIGTERM)
            try:
                self.proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                pass
            os.killpg(pgid, signal.SIGKILL)  # whatever the drain left behind (runners, workers)
        except (ProcessLookupError, PermissionError):
            pass
        psql("DROP SCHEMA %s CASCADE" % self.schema)
        shutil.rmtree(self.workdir, ignore_errors=True)

    def wait_pg(self, timeout=40):
        end = time.time() + timeout
        while time.time() < end:
            if psql("SELECT 1")[0] == 0:
                return
            time.sleep(0.5)
        self.fail("postgres did not come back")

    def test_outage_gives_controlled_errors_and_recovers_without_a_restart(self):
        self.assertEqual(call("GET", "/api/me", token=self.token)[0], 200)
        subprocess.run(["docker", "stop", "-t", "2", CONTAINER], check=True, capture_output=True)
        statuses = []
        for _ in range(6):
            try:
                status, data, headers = call("GET", "/api/me", token=self.token, timeout=20)
                statuses.append(status)
                if status == 503:
                    self.assertIn("retry-after", headers)
            except OSError:
                statuses.append("closed")
            time.sleep(0.3)
        # Controlled: a 503 with Retry-After (checked above); never a hang, a crash or a success without a database.
        self.assertIn(503, statuses, statuses)
        self.assertNotIn(200, statuses, statuses)
        self.assertNotIn("closed", statuses, statuses)
        self.assertIsNone(self.proc.poll(), "the edge exited")
        subprocess.run(["docker", "start", CONTAINER], check=True, capture_output=True)
        self.wait_pg()
        ok = False
        for _ in range(60):
            try:
                if call("GET", "/api/me", token=self.token)[0] == 200:
                    ok = True
                    break
            except OSError:
                pass
            time.sleep(0.5)
        self.assertTrue(ok, "the edge did not recover after Postgres came back")

    def test_connection_gauges_are_exposed_and_sane(self):
        conn = http.client.HTTPConnection("127.0.0.1", PORT, timeout=10)
        conn.request("GET", "/metrics?format=prometheus")
        text = conn.getresponse().read().decode()
        conn.close()
        values = dict(line.split(" ", 1) for line in text.splitlines() if line.startswith("superserver_db_connection"))
        self.assertIn("superserver_db_connections", values, text[-600:])
        used, ceiling, ratio = (float(values[k]) for k in ("superserver_db_connections", "superserver_db_connections_max", "superserver_db_connection_ratio"))
        self.assertGreater(used, 0)
        self.assertGreater(ceiling, used)
        self.assertAlmostEqual(ratio, used / ceiling, places=3)
        # the edge keeps a handful of connections (master, workers, runners): far from the ceiling
        self.assertLess(ratio, 0.5)

    def test_a_handled_duplicate_inside_a_transaction_does_not_poison_it(self):
        """Two plans with the same code: the second insert fails on the unique key; the request still answers 409."""
        code = "dup-" + uuid.uuid4().hex[:6]
        self.assertEqual(call("POST", "/api/admin/plans", {"code": code, "name": "A"}, self.token)[0], 201)
        status = call("POST", "/api/admin/plans", {"code": code, "name": "B"}, self.token)[0]
        self.assertEqual(status, 409)
        self.assertEqual(call("GET", "/api/me", token=self.token)[0], 200)
        self.assertEqual(psql("SELECT count(*) FROM plans WHERE code = '%s'" % code, self.schema)[1][-1], "1")


if __name__ == "__main__":
    unittest.main()
