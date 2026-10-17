"""End-to-end tests for the user platform API (edge-host).

Starts the compiled edge_host binary on an ephemeral port with a throwaway
working directory (so it uses a scratch SQLite database) and exercises the
authentication, dashboard, sites, AI agent and LGPD flows.

Run from the repository root after building edge-host:

    python3 -m unittest discover -s tests -v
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

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BINARY = os.path.join(REPO_ROOT, "edge-host", "edge_host")
ENGINE_OUTPUT = os.path.join(REPO_ROOT, "ai-landing-engine", "output")
PORT = int(os.environ.get("TEST_EDGE_PORT", "18089"))


class PlatformCase(unittest.TestCase):
    server: subprocess.Popen | None = None
    workdir: str = ""
    created_domains: list[str] = []

    @classmethod
    def setUpClass(cls):
        if not os.path.isfile(BINARY):
            raise unittest.SkipTest(f"edge_host binary not found at {BINARY}; build it first")

        cls.workdir = tempfile.mkdtemp(prefix="superserver-test-")
        env = dict(os.environ)
        env["EDGE_PORT"] = str(PORT)
        # DNS targets surfaced by /api/domains for the panel instructions.
        env["EDGE_PUBLIC_IP"] = "203.0.113.10"
        env["EDGE_PUBLIC_HOST"] = "edge.example.test"
        cls.server = subprocess.Popen(
            [BINARY],
            cwd=cls.workdir,
            env=env,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            preexec_fn=os.setsid,
        )
        deadline = time.time() + 10
        while time.time() < deadline:
            try:
                conn = http.client.HTTPConnection("127.0.0.1", PORT, timeout=1)
                conn.request("GET", "/api/me")
                conn.getresponse().read()
                conn.close()
                return
            except OSError:
                time.sleep(0.2)
        raise RuntimeError("edge_host did not start in time")

    @classmethod
    def tearDownClass(cls):
        if cls.server and cls.server.poll() is None:
            try:
                os.killpg(os.getpgid(cls.server.pid), signal.SIGTERM)
            except OSError:
                pass
            try:
                cls.server.wait(timeout=5)
            except subprocess.TimeoutExpired:
                os.killpg(os.getpgid(cls.server.pid), signal.SIGKILL)
        for domain in cls.created_domains:
            shutil.rmtree(os.path.join(ENGINE_OUTPUT, domain), ignore_errors=True)
        shutil.rmtree(cls.workdir, ignore_errors=True)

    # ---------------------------------------------------------------- utils
    def request(self, method, path, body=None, token=None, headers=None):
        conn = http.client.HTTPConnection("127.0.0.1", PORT, timeout=15)
        hdrs = dict(headers or {})
        if token:
            hdrs["Authorization"] = "Bearer " + token
        payload = None
        if body is not None:
            payload = json.dumps(body)
            hdrs["Content-Type"] = "application/json"
        conn.request(method, path, body=payload, headers=hdrs)
        response = conn.getresponse()
        raw = response.read().decode("utf-8", "replace")
        conn.close()
        data = None
        if raw:
            try:
                data = json.loads(raw)
            except ValueError:
                data = raw
        return response.status, data

    def unique_username(self):
        return "u" + uuid.uuid4().hex[:12]

    def register(self, username=None, password="supersecret1", email=None):
        username = username or self.unique_username()
        email = email or f"{username}@example.com"
        status, data = self.request(
            "POST",
            "/api/register",
            {"username": username, "password": password, "email": email, "consent": True},
        )
        self.assertEqual(status, 201, data)
        return username, password, email, data["token"]

    def create_site(self, token, name="Site", template="landing-page"):
        status, data = self.request(
            "POST", "/api/sites", {"name": name, "template": template}, token=token
        )
        self.assertEqual(status, 201, data)
        domain = data["site"]["domain"]
        self.__class__.created_domains.append(domain)
        return domain

    # ---------------------------------------------------------------- tests
    def test_01_register_login_and_me(self):
        username, password, email, token = self.register()

        status, data = self.request("GET", "/api/me", token=token)
        self.assertEqual(status, 200)
        self.assertEqual(data["user"]["username"], username)
        self.assertEqual(data["user"]["email"], email)

        status, data = self.request("POST", "/api/login", {"username": username, "password": password})
        self.assertEqual(status, 200)
        self.assertTrue(data["token"].startswith("tok_"))

        status, _ = self.request("POST", "/api/login", {"username": username, "password": "wrong-password"})
        self.assertEqual(status, 401)

    def test_02_registration_requires_consent(self):
        username = self.unique_username()
        status, data = self.request(
            "POST",
            "/api/register",
            {"username": username, "password": "supersecret1", "email": f"{username}@example.com"},
        )
        self.assertEqual(status, 400)
        self.assertIn("consent", data["error"].lower())

    def test_03_duplicate_username_rejected(self):
        username, _, email, _ = self.register()
        status, data = self.request(
            "POST",
            "/api/register",
            {"username": username, "password": "supersecret1", "email": "other@example.com", "consent": True},
        )
        self.assertEqual(status, 409)

    def test_04_profile_update_and_password_change(self):
        username, password, email, token = self.register()

        status, data = self.request(
            "PUT", "/api/me", {"username": username, "email": f"new-{email}"}, token=token
        )
        self.assertEqual(status, 200, data)
        self.assertEqual(data["user"]["email"], f"new-{email}")

        status, data = self.request(
            "POST",
            "/api/password/change",
            {"current_password": password, "new_password": "anothersecret2"},
            token=token,
        )
        self.assertEqual(status, 200, data)

        status, _ = self.request("POST", "/api/login", {"username": username, "password": "anothersecret2"})
        self.assertEqual(status, 200)
        status, _ = self.request("POST", "/api/login", {"username": username, "password": password})
        self.assertEqual(status, 401)

        status, data = self.request(
            "POST",
            "/api/password/change",
            {"current_password": "nope", "new_password": "whatever123"},
            token=token,
        )
        self.assertEqual(status, 403)

    def test_05_password_recovery_and_reset(self):
        username, password, _, token = self.register()

        status, data = self.request("POST", "/api/password/recovery", {"username": username})
        self.assertEqual(status, 200)
        self.assertIn("token", data)
        reset_token = data["token"]

        status, data = self.request(
            "POST", "/api/password/reset", {"token": reset_token, "password": "brandnewpass3"}
        )
        self.assertEqual(status, 200, data)

        # The reset invalidates existing sessions.
        status, _ = self.request("GET", "/api/me", token=token)
        self.assertEqual(status, 401)

        # The reset token is single-use.
        status, _ = self.request(
            "POST", "/api/password/reset", {"token": reset_token, "password": "anotherpass4"}
        )
        self.assertEqual(status, 400)

        status, _ = self.request("POST", "/api/login", {"username": username, "password": "brandnewpass3"})
        self.assertEqual(status, 200)

    def test_06_logout_invalidates_session(self):
        _, _, _, token = self.register()
        status, _ = self.request("POST", "/api/logout", {}, token=token)
        self.assertEqual(status, 200)
        status, _ = self.request("GET", "/api/me", token=token)
        self.assertEqual(status, 401)

    def test_07_unauthenticated_access_denied(self):
        for path in ("/api/me", "/api/sites", "/api/consents", "/api/gdpr/export"):
            status, _ = self.request("GET", path)
            self.assertEqual(status, 401, path)

    def test_08_template_catalog(self):
        _, _, _, token = self.register()
        status, data = self.request("GET", "/api/templates", token=token)
        self.assertEqual(status, 200)
        names = {t["name"] for t in data}
        self.assertLessEqual({"landing-page", "real-estate", "salon"}, names)

    def test_09_create_and_open_site(self):
        _, _, _, token = self.register()
        status, data = self.request(
            "POST", "/api/sites", {"name": "Meu Site de Teste", "template": "landing-page"}, token=token
        )
        self.assertEqual(status, 201, data)
        site = data["site"]
        self.__class__.created_domains.append(site["domain"])
        self.assertTrue(site["domain"].startswith("meu-site-de-teste-u"))

        status, data = self.request("GET", "/api/sites", token=token)
        self.assertEqual(status, 200)
        self.assertEqual(len(data), 1)

        # The rendered site is reachable through the path-based view.
        status, page = self.request("GET", site["view_url"].replace("/site/", "/site/"))
        self.assertEqual(status, 200)
        self.assertIn("<html", page.lower())

        status, _ = self.request(
            "POST", "/api/sites", {"name": "Bad", "template": "does-not-exist"}, token=token
        )
        self.assertEqual(status, 400)

    def test_10_agent_customizes_owned_site(self):
        _, _, _, token = self.register()
        status, data = self.request(
            "POST", "/api/sites", {"name": "Agent Site", "template": "landing-page"}, token=token
        )
        self.assertEqual(status, 201, data)
        domain = data["site"]["domain"]
        self.__class__.created_domains.append(domain)

        status, data = self.request(
            "POST",
            "/api/agent",
            {"domain": domain, "instruction": "mude a cor do cabeçalho para #123456"},
            token=token,
        )
        self.assertEqual(status, 200, data)
        self.assertIn("summary", data["result"])

        status, page = self.request("GET", f"/site/{domain}/index.html")
        self.assertEqual(status, 200)
        self.assertIn("#123456", page)

    def test_11_agent_denied_for_non_owner(self):
        _, _, _, token = self.register()
        status, data = self.request(
            "POST", "/api/sites", {"name": "Private Site", "template": "salon"}, token=token
        )
        self.assertEqual(status, 201, data)
        domain = data["site"]["domain"]
        self.__class__.created_domains.append(domain)

        _, _, _, intruder = self.register()
        status, _ = self.request(
            "POST",
            "/api/agent",
            {"domain": domain, "instruction": "mude a cor do cabeçalho para #000000"},
            token=intruder,
        )
        self.assertEqual(status, 403)

        status, _ = self.request("DELETE", f"/api/sites/{domain}", token=intruder)
        self.assertEqual(status, 403)

    def test_12_consents_recorded_at_registration(self):
        _, _, _, token = self.register()
        status, data = self.request("GET", "/api/consents", token=token)
        self.assertEqual(status, 200)
        self.assertTrue(any(c["consent_type"] == "terms_privacy" for c in data))

    def test_13_gdpr_export_contains_personal_data(self):
        username, _, email, token = self.register()
        self.request("POST", "/api/sites", {"name": "Export Site", "template": "salon"}, token=token)
        status, data = self.request("GET", "/api/sites", token=token)
        self.assertEqual(status, 200)
        for site in data:
            self.__class__.created_domains.append(site["domain"])

        status, export = self.request("GET", "/api/gdpr/export", token=token)
        self.assertEqual(status, 200)
        self.assertEqual(export["user"]["username"], username)
        self.assertEqual(export["user"]["email"], email)
        self.assertTrue(any(c["consent_type"] == "terms_privacy" for c in export["consents"]))
        self.assertEqual(len(export["sites"]), 1)

    def test_14_gdpr_delete_account(self):
        username, password, _, token = self.register()
        status, data = self.request(
            "POST", "/api/sites", {"name": "Delete Site", "template": "landing-page"}, token=token
        )
        self.assertEqual(status, 201, data)
        domain = data["site"]["domain"]

        status, _ = self.request("DELETE", "/api/gdpr/account", {"password": "wrong"}, token=token)
        self.assertEqual(status, 403)

        status, data = self.request("DELETE", "/api/gdpr/account", {"password": password}, token=token)
        self.assertEqual(status, 200, data)

        status, _ = self.request("GET", "/api/me", token=token)
        self.assertEqual(status, 401)
        status, _ = self.request("POST", "/api/login", {"username": username, "password": password})
        self.assertEqual(status, 401)
        self.assertFalse(os.path.exists(os.path.join(ENGINE_OUTPUT, domain)))

    def test_15_privacy_policy_served(self):
        status, page = self.request("GET", "/privacy")
        self.assertEqual(status, 200)
        self.assertIn("LGPD", page)

    def test_16_bind_custom_domain_to_owned_site(self):
        _, _, _, token = self.register()
        site_domain = self.create_site(token, name="Domain Site")
        custom = f"meusite-{uuid.uuid4().hex[:8]}.example.com"

        status, data = self.request(
            "POST", "/api/domains", {"site_domain": site_domain, "domain": custom}, token=token
        )
        self.assertEqual(status, 201, data)
        self.assertEqual(data["domain"]["domain"], custom)
        self.assertEqual(data["domain"]["site_domain"], site_domain)

        status, data = self.request("GET", "/api/domains", token=token)
        self.assertEqual(status, 200, data)
        self.assertTrue(any(d["domain"] == custom for d in data["domains"]))
        # The DNS targets the panel renders are surfaced.
        self.assertEqual(data["dns"]["a_record"], "203.0.113.10")
        self.assertEqual(data["dns"]["cname"], "edge.example.test")

        # The owner can remove the binding again.
        status, _ = self.request("DELETE", f"/api/domains/{custom}", token=token)
        self.assertEqual(status, 200)
        status, data = self.request("GET", "/api/domains", token=token)
        self.assertFalse(any(d["domain"] == custom for d in data["domains"]))

    def test_17_bind_foreign_site_forbidden(self):
        _, _, _, token = self.register()
        site_domain = self.create_site(token, name="Foreign Site")
        _, _, _, intruder = self.register()
        status, _ = self.request(
            "POST",
            "/api/domains",
            {"site_domain": site_domain, "domain": f"x-{uuid.uuid4().hex[:8]}.example.com"},
            token=intruder,
        )
        self.assertEqual(status, 403)

    def test_18_duplicate_domain_conflict(self):
        _, _, _, token = self.register()
        site_a = self.create_site(token, name="Dup A")
        site_b = self.create_site(token, name="Dup B")
        custom = f"dup-{uuid.uuid4().hex[:8]}.example.com"

        status, data = self.request(
            "POST", "/api/domains", {"site_domain": site_a, "domain": custom}, token=token
        )
        self.assertEqual(status, 201, data)

        status, _ = self.request(
            "POST", "/api/domains", {"site_domain": site_b, "domain": custom}, token=token
        )
        self.assertEqual(status, 409)

    def test_19_malformed_domain_rejected(self):
        _, _, _, token = self.register()
        site_domain = self.create_site(token, name="Malformed Site")
        for bad in ("not-a-domain", "has space.com", "-bad.com", "a..b.com", ""):
            status, _ = self.request(
                "POST", "/api/domains", {"site_domain": site_domain, "domain": bad}, token=token
            )
            self.assertEqual(status, 400, bad)

    def test_20_bound_domain_resolves_by_host(self):
        _, _, _, token = self.register()
        site_domain = self.create_site(token, name="Host Site", template="salon")
        custom = f"host-{uuid.uuid4().hex[:8]}.example.com"
        status, data = self.request(
            "POST", "/api/domains", {"site_domain": site_domain, "domain": custom}, token=token
        )
        self.assertEqual(status, 201, data)

        # A request for the bound domain is served from the owner's site output.
        status, page = self.request("GET", "/index.html", headers={"Host": custom})
        self.assertEqual(status, 200)
        self.assertIn("<html", page.lower())

        # An unbound host still 404s.
        status, _ = self.request("GET", "/index.html", headers={"Host": "nobody.example.com"})
        self.assertEqual(status, 404)


if __name__ == "__main__":
    unittest.main(verbosity=2)
