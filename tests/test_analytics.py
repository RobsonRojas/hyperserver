"""End-to-end checks for site analytics (openspec: add-growth-features, group 2).

Views are counted when a site page is served (200 or 304). Bots and asset requests are not counted,
no cookie is set, and no raw IP is stored. The report reads raw events for today and the rollup for earlier
days; the rollup runs every five minutes in a runner, so these tests check today's raw figures.

Run from the repository root after building edge-host:
    python3 -m unittest tests.test_analytics
"""

from __future__ import annotations

import http.client
import json
import os
import shutil
import signal
import sqlite3
import subprocess
import tempfile
import time
import unittest
import uuid

REPO = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
BINARY = os.environ.get("EDGE_BINARY") or os.path.join(REPO, "edge-host", "edge_host")
OUTPUT = os.path.join(REPO, "ai-landing-engine", "output")
PORT = int(os.environ.get("TEST_ANALYTICS_PORT", "18140"))

DESKTOP = "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 Chrome/120.0 Safari/537.36"
MOBILE = "Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) AppleWebKit/605.1.15 Mobile/15E148"


def call(method, path, body=None, token=None, headers=None, port=PORT):
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=30)
    hdrs = {"Content-Type": "application/json"}
    if token:
        hdrs["Authorization"] = "Bearer " + token
    if headers:
        hdrs.update(headers)
    conn.request(method, path, body=json.dumps(body) if body is not None else None, headers=hdrs)
    response = conn.getresponse()
    raw = response.read()
    headers_out = {k.lower(): v for k, v in response.getheaders()}
    conn.close()
    try:
        data = json.loads(raw) if raw else None
    except ValueError:
        data = raw
    return response.status, data, headers_out


def eventually(check, timeout=20.0):
    deadline = time.time() + timeout
    while True:
        if check():
            return True
        if time.time() > deadline:
            return False
        time.sleep(0.3)


def visit(domain, path="/index.html", headers=None):
    return call("GET", f"/site/{domain}{path}", headers=headers or {})


class AnalyticsTests(unittest.TestCase):
    workdir = ""
    proc = None
    domains: list[str] = []

    @classmethod
    def setUpClass(cls):
        if not os.path.isfile(BINARY):
            raise unittest.SkipTest(f"edge_host binary not found at {BINARY}; build it first")
        cls.workdir = tempfile.mkdtemp(prefix="analytics-")
        env = dict(os.environ, EDGE_PORT=str(PORT), EDGE_DEV_MODE="1", DEPLOY_SECRET="analytics-test",
                   EDGE_RATE_LIMIT_MAX="1000", LLM_ENABLED="false")
        cls.proc = subprocess.Popen([BINARY], cwd=cls.workdir, env=env, stdout=subprocess.DEVNULL,
                                    stderr=subprocess.DEVNULL, preexec_fn=os.setsid)
        deadline = time.time() + 10
        while time.time() < deadline:
            try:
                if call("GET", "/healthz")[0] == 200:
                    break
            except OSError:
                time.sleep(0.2)
        else:
            raise RuntimeError("edge_host did not start")

    @classmethod
    def tearDownClass(cls):
        if cls.proc and cls.proc.poll() is None:
            os.killpg(os.getpgid(cls.proc.pid), signal.SIGTERM)
            cls.proc.wait(timeout=5)
        for domain in cls.domains:
            shutil.rmtree(os.path.join(OUTPUT, domain), ignore_errors=True)
        shutil.rmtree(cls.workdir, ignore_errors=True)

    def owner_site(self):
        username = "an" + uuid.uuid4().hex[:10]
        call("POST", "/api/register", {"username": username, "password": "senha12345",
                                       "email": username + "@example.test", "consent": True,
                                       "privacy_accepted": True})
        _, login, _ = call("POST", "/api/login", {"username": username, "password": "senha12345"})
        token = login["token"]
        _, site, _ = call("POST", "/api/sites", {"name": "Analytics " + username, "template": "salon"}, token)
        domain = site["site"]["domain"]
        self.domains.append(domain)
        return token, domain

    def report(self, token, domain):
        status, data, _ = call("GET", f"/api/sites/{domain}/analytics", token=token)
        self.assertEqual(status, 200, data)
        return data

    def db(self):
        return sqlite3.connect(os.path.join(self.workdir, "hosting_admin.sqlite"))

    def test_01_a_page_view_is_counted_with_its_classes(self):
        token, domain = self.owner_site()
        status, _, _ = visit(domain, headers={"User-Agent": DESKTOP, "Referer": "https://www.google.com/search?q=x"})
        self.assertEqual(status, 200)
        data = self.report(token, domain)
        self.assertEqual(data["views"], 1)
        self.assertEqual(data["visitors"], 1)
        self.assertEqual(data["top_pages"][0], {"name": "/", "views": 1})
        self.assertEqual({r["name"]: r["views"] for r in data["referrers"]}, {"search": 1})
        self.assertEqual({d["name"]: d["views"] for d in data["devices"]}, {"desktop": 1})

    def test_02_bots_and_assets_are_not_counted(self):
        token, domain = self.owner_site()
        visit(domain, headers={"User-Agent": "Googlebot/2.1 (+http://www.google.com/bot.html)"})
        visit(domain, headers={"User-Agent": ""})
        visit(domain, path="/style.css", headers={"User-Agent": DESKTOP})
        data = self.report(token, domain)
        self.assertEqual(data["views"], 0)

    def test_03_same_visitor_on_two_views_is_one_visitor(self):
        token, domain = self.owner_site()
        visit(domain, headers={"User-Agent": MOBILE})
        status, body, _ = visit(domain, path="/", headers={"User-Agent": MOBILE})
        # A directory request is answered with the index page, in full (it used to send an empty body).
        self.assertEqual(status, 200)
        self.assertIn(b"</html>", body)
        data = self.report(token, domain)
        self.assertEqual(data["views"], 2)
        self.assertEqual(data["visitors"], 1)
        self.assertEqual({d["name"]: d["views"] for d in data["devices"]}, {"mobile": 2})

    def test_04_no_cookie_is_set_and_no_raw_ip_is_stored(self):
        token, domain = self.owner_site()
        _, _, headers = visit(domain, headers={"User-Agent": DESKTOP})
        self.assertNotIn("set-cookie", headers)
        db = self.db()
        try:
            rows = db.execute("SELECT visitor_hash FROM analytics_events WHERE site_domain = ?", (domain,)).fetchall()
            columns = [c[1] for c in db.execute("PRAGMA table_info(analytics_events)")]
        finally:
            db.close()
        self.assertTrue(rows)
        for (visitor,) in rows:
            self.assertEqual(len(visitor), 32)
            self.assertNotIn("127.0.0.1", visitor)
        self.assertNotIn("ip", columns)

    def test_05_only_the_owner_reads_the_report(self):
        token, domain = self.owner_site()
        other, _ = self.owner_site()
        self.assertEqual(call("GET", f"/api/sites/{domain}/analytics", token=other)[0], 403)
        self.assertEqual(call("GET", f"/api/sites/{domain}/analytics")[0], 401)

    def test_06_the_report_covers_the_last_thirty_days(self):
        token, domain = self.owner_site()
        visit(domain, headers={"User-Agent": DESKTOP})
        data = self.report(token, domain)
        self.assertEqual(data["to_day"] - data["from_day"], 29)
        self.assertEqual(data["per_day"][-1]["day"], data["to_day"])


    def test_07_the_analytics_export_is_csv_for_the_owner(self):
        token, domain = self.owner_site()
        visit(domain, headers={"User-Agent": DESKTOP, "Referer": "https://www.google.com/"})
        status, body, headers = call("GET", f"/api/sites/{domain}/analytics.csv", token=token)
        self.assertEqual(status, 200)
        self.assertIn("text/csv", headers.get("content-type", ""))
        text = body if isinstance(body, str) else body.decode("utf-8")
        self.assertTrue(text.startswith("day,path,referrer,device,views,visitors\n"))
        self.assertIn(',"/","search","desktop",1,1', text)
        other, _ = self.owner_site()
        self.assertEqual(call("GET", f"/api/sites/{domain}/analytics.csv", token=other)[0], 403)


class AnalyticsRotationTests(unittest.TestCase):
    """Short salt period and rollup interval, so the rotation and the 48-hour purge can be seen (openspec: 2.6)."""
    workdir = ""
    proc = None
    PORT_FAST = PORT + 1

    @classmethod
    def setUpClass(cls):
        if not os.path.isfile(BINARY):
            raise unittest.SkipTest(f"edge_host binary not found at {BINARY}; build it first")
        cls.workdir = tempfile.mkdtemp(prefix="analytics-rotation-")
        env = dict(os.environ, EDGE_PORT=str(cls.PORT_FAST), EDGE_DEV_MODE="1", DEPLOY_SECRET="analytics-test",
                   EDGE_RATE_LIMIT_MAX="1000", LLM_ENABLED="false",
                   ANALYTICS_SALT_PERIOD_SECONDS="2", ANALYTICS_ROLLUP_SECONDS="2")
        cls.proc = subprocess.Popen([BINARY], cwd=cls.workdir, env=env, stdout=subprocess.DEVNULL,
                                    stderr=subprocess.DEVNULL, preexec_fn=os.setsid)
        deadline = time.time() + 10
        while time.time() < deadline:
            try:
                if call("GET", "/healthz", port=cls.PORT_FAST)[0] == 200:
                    break
            except OSError:
                time.sleep(0.2)
        else:
            raise RuntimeError("edge_host did not start")

    @classmethod
    def tearDownClass(cls):
        if cls.proc and cls.proc.poll() is None:
            os.killpg(os.getpgid(cls.proc.pid), signal.SIGTERM)
            cls.proc.wait(timeout=5)
        shutil.rmtree(cls.workdir, ignore_errors=True)

    def db(self):
        return sqlite3.connect(os.path.join(self.workdir, "hosting_admin.sqlite"), timeout=10)

    def test_the_same_ip_is_a_new_visitor_after_the_salt_rotates(self):
        username = "rt" + uuid.uuid4().hex[:10]
        call("POST", "/api/register", {"username": username, "password": "senha12345",
                                       "email": username + "@example.test", "consent": True,
                                       "privacy_accepted": True}, port=self.PORT_FAST)
        _, login, _ = call("POST", "/api/login", {"username": username, "password": "senha12345"}, port=self.PORT_FAST)
        token = login["token"]
        _, site, _ = call("POST", "/api/sites", {"name": "Rotacao " + username, "template": "salon"}, token,
                       port=self.PORT_FAST)
        domain = site["site"]["domain"]
        self.addCleanup(shutil.rmtree, os.path.join(OUTPUT, domain), True)
        visit_fast = lambda: call("GET", f"/site/{domain}/index.html", headers={"User-Agent": DESKTOP},
                                  port=self.PORT_FAST)
        first = visit_fast()
        time.sleep(4.5)  # more than two salt periods, and the master checks every period
        second = visit_fast()
        self.assertEqual((first[0], second[0]), (200, 200), (first[0], second[0]))
        db = self.db()
        try:
            hashes = [r[0] for r in db.execute(
                "SELECT visitor_hash FROM analytics_events WHERE site_domain = ? ORDER BY id", (domain,))]
        finally:
            db.close()
        self.assertEqual(len(hashes), 2)
        self.assertNotEqual(hashes[0], hashes[1])

    def test_raw_events_older_than_48_hours_are_summarised_and_removed(self):
        username = "pu" + uuid.uuid4().hex[:10]
        call("POST", "/api/register", {"username": username, "password": "senha12345",
                                       "email": username + "@example.test", "consent": True,
                                       "privacy_accepted": True}, port=self.PORT_FAST)
        _, login, _ = call("POST", "/api/login", {"username": username, "password": "senha12345"}, port=self.PORT_FAST)
        _, site, _ = call("POST", "/api/sites", {"name": "Expurgo " + username, "template": "salon"},
                       login["token"], port=self.PORT_FAST)
        domain = site["site"]["domain"]
        self.addCleanup(shutil.rmtree, os.path.join(OUTPUT, domain), True)
        old_day = 10957  # 2000-01-01 (UTC day number)
        db = self.db()
        try:
            db.execute("INSERT INTO analytics_events (site_domain, path, referrer_class, device_class, visitor_hash, day, created_at)"
                       " VALUES (?, '/', 'none', 'desktop', 'aaaa', ?, '2000-01-01 00:00:00')", (domain, old_day))
            db.commit()
        finally:
            db.close()

        def summarised():
            db = self.db()
            try:
                rows = db.execute("SELECT views FROM analytics_daily WHERE site_domain = ? AND day = ?",
                                  (domain, old_day)).fetchall()
                left = db.execute("SELECT COUNT(*) FROM analytics_events WHERE site_domain = ?", (domain,)).fetchone()[0]
            finally:
                db.close()
            return rows == [(1,)] and left == 0

        self.assertTrue(eventually(summarised, timeout=20))


if __name__ == "__main__":
    unittest.main()
