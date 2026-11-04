"""Read-only maintenance (openspec: migrate-sqlite-to-postgres, 9.1). While PLATFORM_READ_ONLY=true nothing may write to the
platform database: writes get 503 + Retry-After, reads keep working, and the database is byte-for-byte the same afterwards.
Runs on whichever engine EDGE_BINARY selects."""
import hashlib
import os
import shutil
import sqlite3
import sys
import tempfile
import time
import unittest
import uuid

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from test_plans import BINARY, call, start_edge, stop_edge, ADMIN_USER, ADMIN_PASS  # noqa: E402

PORT = int(os.environ.get("TEST_READONLY_PORT", "18540"))
OUTPUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "ai-landing-engine", "output")


def raw(method, path, body=None, headers=None, port=PORT):
    import http.client
    c = http.client.HTTPConnection("127.0.0.1", port, timeout=15)
    c.request(method, path, body, headers or {})
    r = c.getresponse()
    data = r.read()
    out = (r.status, dict((k.lower(), v) for k, v in r.getheaders()), data)
    c.close()
    return out


def fingerprint(workdir):
    """A digest of every row of every table, taken through the same door the tests use for the platform database."""
    conn = sqlite3.connect(os.path.join(workdir, "hosting_admin.sqlite"), timeout=10)
    try:
        tables = [r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%' ORDER BY name")]
        h = hashlib.sha256()
        for t in tables:
            h.update(t.encode())
            for row in conn.execute('SELECT * FROM "%s"' % t):
                h.update(repr(row).encode())
        return h.hexdigest(), tables
    finally:
        conn.close()


class ReadOnly(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if not os.path.isfile(BINARY):
            raise unittest.SkipTest("edge_host binary not found")
        cls.workdir = tempfile.mkdtemp(prefix="readonly-")
        proc = start_edge(PORT, cls.workdir, {})
        try:
            cls.admin = call("POST", "/api/login", {"username": ADMIN_USER, "password": ADMIN_PASS}, port=PORT)[1]["token"]
            cls.user = "ro" + uuid.uuid4().hex[:8]
            status, data = call("POST", "/api/register", {"username": cls.user, "password": "supersecret1", "email": cls.user + "@example.com", "consent": True}, port=PORT)
            assert status == 201, data
            cls.token = data["token"]
            status, site = call("POST", "/api/sites", {"name": "Read Only", "template": "landing-page"}, cls.token, port=PORT)
            assert status == 201, site
            cls.domain = site["site"]["domain"]
        finally:
            stop_edge(proc)
        cls.before, cls.tables = fingerprint(cls.workdir)
        cls.proc = start_edge(PORT, cls.workdir, {"PLATFORM_READ_ONLY": "true"})

    @classmethod
    def tearDownClass(cls):
        stop_edge(cls.proc)
        shutil.rmtree(os.path.join(OUTPUT, getattr(cls, "domain", "x")), ignore_errors=True)
        shutil.rmtree(cls.workdir, ignore_errors=True)

    def test_01_writes_are_refused_with_retry_after(self):
        for method, path, body in (("POST", "/api/login", {"username": ADMIN_USER, "password": ADMIN_PASS}),
                                   ("POST", "/api/register", {"username": "late" + uuid.uuid4().hex[:6], "password": "supersecret1", "email": "l@example.com", "consent": True}),
                                   ("POST", "/api/sites", {"name": "Nope", "template": "landing-page"}),
                                   ("PUT", "/api/me", {"email": "changed@example.com"}),
                                   ("DELETE", f"/api/sites/{self.domain}", None),
                                   ("POST", "/api/admin/plans", {"code": "x", "name": "X"})):
            status, data = call(method, path, body, self.token, port=PORT)
            self.assertEqual(status, 503, (method, path, data))
        status, headers, data = raw("POST", "/api/login", b"{}", {"Content-Type": "application/json"})
        self.assertEqual(status, 503)
        self.assertIn("retry-after", headers)
        self.assertIn(b"read-only", data)

    def test_02_reads_keep_working(self):
        self.assertEqual(raw("GET", "/healthz")[0], 200)
        status, data = call("GET", "/api/me", token=self.token, port=PORT)
        self.assertEqual(status, 200, data)                     # an existing session still reads
        self.assertEqual(call("GET", "/api/sites", token=self.token, port=PORT)[0], 200)
        status, _, body = raw("GET", f"/site/{self.domain}/index.html")
        self.assertEqual(status, 200)
        self.assertIn(b"<html", body.lower())

    def test_03_the_metric_says_so(self):
        status, _, body = raw("GET", "/metrics?format=prometheus")
        self.assertEqual(status, 200)
        self.assertIn(b"superserver_read_only 1", body)

    def test_04_nothing_was_written_to_the_database(self):
        # End-to-end smoke only: these reads do not write even in normal mode (checked), so this cannot fail by itself.
        # The guarantee that NOTHING can write is proven with a negative control in edge-host/tests/test_store_readonly.cpp.
        for _ in range(5):
            raw("GET", f"/site/{self.domain}/index.html")
            call("GET", "/api/me", token=self.token, port=PORT)
        time.sleep(2.5)                                          # give runners and background threads a chance to write
        after, tables = fingerprint(self.workdir)
        self.assertEqual(tables, self.tables)
        self.assertEqual(after, self.before, "the platform database changed during read-only maintenance")


class WritesResumeAfterMaintenance(unittest.TestCase):
    def test_leaving_read_only_mode_restores_writes(self):
        if not os.path.isfile(BINARY):
            self.skipTest("edge_host binary not found")
        workdir = tempfile.mkdtemp(prefix="readonly-resume-")
        try:
            p = start_edge(PORT + 1, workdir, {})
            self.assertEqual(call("POST", "/api/login", {"username": ADMIN_USER, "password": ADMIN_PASS}, port=PORT + 1)[0], 200)
            stop_edge(p)
            p = start_edge(PORT + 1, workdir, {"PLATFORM_READ_ONLY": "true"})
            self.assertEqual(call("POST", "/api/login", {"username": ADMIN_USER, "password": ADMIN_PASS}, port=PORT + 1)[0], 503)
            stop_edge(p)
            p = start_edge(PORT + 1, workdir, {})
            self.assertEqual(call("POST", "/api/login", {"username": ADMIN_USER, "password": ADMIN_PASS}, port=PORT + 1)[0], 200)
            stop_edge(p)
        finally:
            shutil.rmtree(workdir, ignore_errors=True)


if __name__ == "__main__":
    unittest.main()
