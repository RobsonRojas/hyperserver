"""Verified and revoked custom domains re-render their site (openspec: add-growth-features, 3.5).

Uses the fake nameserver from tests/fake_dns.py. A verified domain becomes the canonical address of its site
when the owner has none; revoking it clears that canonical again. The change reaches the public page through
the runner's queue, so the tests poll for it.

Run from the repository root after building edge-host:
    python3 -m unittest tests.test_domain_refresh
"""

from __future__ import annotations

import http.client
import json
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import unittest
import uuid

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from fake_dns import FakeDNS  # noqa: E402

REPO = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
BINARY = os.environ.get("EDGE_BINARY") or os.path.join(REPO, "edge-host", "edge_host")
OUTPUT = os.path.join(REPO, "ai-landing-engine", "output")
PORT = int(os.environ.get("TEST_DOMAIN_REFRESH_PORT", "18160"))


def call(method, path, body=None, token=None):
    conn = http.client.HTTPConnection("127.0.0.1", PORT, timeout=40)
    headers = {"Content-Type": "application/json"}
    if token:
        headers["Authorization"] = "Bearer " + token
    conn.request(method, path, body=json.dumps(body) if body is not None else None, headers=headers)
    response = conn.getresponse()
    raw = response.read()
    conn.close()
    try:
        return response.status, json.loads(raw) if raw else None
    except ValueError:
        return response.status, raw


def site_page(site_domain):
    conn = http.client.HTTPConnection("127.0.0.1", PORT, timeout=30)
    conn.request("GET", f"/site/{site_domain}/index.html")
    response = conn.getresponse()
    body = response.read().decode("utf-8", "replace")
    conn.close()
    return body


def eventually(check, timeout=25.0):
    deadline = time.time() + timeout
    while True:
        if check():
            return True
        if time.time() > deadline:
            return False
        time.sleep(0.5)


class DomainRefreshTests(unittest.TestCase):
    workdir = ""
    proc = None
    dns = None

    @classmethod
    def setUpClass(cls):
        if not os.path.isfile(BINARY):
            raise unittest.SkipTest(f"edge_host binary not found at {BINARY}; build it first")
        cls.dns = FakeDNS().start()
        cls.workdir = tempfile.mkdtemp(prefix="domain-refresh-")
        env = dict(os.environ, EDGE_PORT=str(PORT), EDGE_DEV_MODE="1", DEPLOY_SECRET="domain-refresh",
                   EDGE_RATE_LIMIT_MAX="1000", LLM_ENABLED="false", EDGE_READ_TIMEOUT_SECONDS="2",
                   DOMAIN_VERIFY_NAMESERVER=f"127.0.0.1:{cls.dns.port}", DOMAIN_RECHECK_INTERVAL_SECONDS="2")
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
        if cls.dns:
            cls.dns.stop()
        shutil.rmtree(cls.workdir, ignore_errors=True)

    def test_verify_sets_canonical_and_revoke_clears_it(self):
        username = "dr" + uuid.uuid4().hex[:10]
        call("POST", "/api/register", {"username": username, "password": "senha12345",
                                       "email": username + "@example.test", "consent": True, "privacy_accepted": True})
        _, login = call("POST", "/api/login", {"username": username, "password": "senha12345"})
        token = login["token"]
        _, site = call("POST", "/api/sites", {"name": "Dominio " + username, "template": "salon"}, token)
        site_domain = site["site"]["domain"]
        self.addCleanup(shutil.rmtree, os.path.join(OUTPUT, site_domain), True)
        custom = f"refresh-{uuid.uuid4().hex[:8]}.example.com"
        status, data = call("POST", "/api/domains", {"site_domain": site_domain, "domain": custom}, token)
        self.assertEqual(status, 201, data)
        record = f"_superserver.{custom}"
        self.dns.set_txt(record, [data["domain"]["verification"]["record"]["value"]])
        self.addCleanup(self.dns.clear, record)
        status, body = call("POST", f"/api/domains/{custom}/verify", token=token)
        self.assertEqual(status, 202, body)
        self.assertEqual(body["result"], "published", body)

        expected = f'<link rel="canonical" href="https://{custom}/">'
        self.assertTrue(eventually(lambda: expected in site_page(site_domain)),
                        "canonical should point to the verified domain")

        self.dns.clear(record)  # the owner removes the record; the periodic check notices
        gone = f'<link rel="canonical" href="https://{custom}/">'
        self.assertTrue(eventually(lambda: gone not in site_page(site_domain)),
                        "canonical should be cleared after revocation")

    def test_owner_canonical_is_never_overwritten(self):
        username = "dk" + uuid.uuid4().hex[:10]
        call("POST", "/api/register", {"username": username, "password": "senha12345",
                                       "email": username + "@example.test", "consent": True, "privacy_accepted": True})
        _, login = call("POST", "/api/login", {"username": username, "password": "senha12345"})
        token = login["token"]
        _, site = call("POST", "/api/sites", {"name": "Keep " + username, "template": "salon"}, token)
        site_domain = site["site"]["domain"]
        self.addCleanup(shutil.rmtree, os.path.join(OUTPUT, site_domain), True)
        owner_choice = "https://www.escolha-do-dono.example"
        status, data = call("PUT", f"/api/sites/{site_domain}/seo", {"canonical": owner_choice}, token)
        self.assertEqual(status, 200, data)
        custom = f"keep-{uuid.uuid4().hex[:8]}.example.com"
        status, data = call("POST", "/api/domains", {"site_domain": site_domain, "domain": custom}, token)
        record = f"_superserver.{custom}"
        self.dns.set_txt(record, [data["domain"]["verification"]["record"]["value"]])
        self.addCleanup(self.dns.clear, record)
        call("POST", f"/api/domains/{custom}/verify", token=token)
        time.sleep(8)  # long enough for the runner to process the request
        self.assertIn(f'<link rel="canonical" href="{owner_choice}/">', site_page(site_domain))


if __name__ == "__main__":
    unittest.main()
