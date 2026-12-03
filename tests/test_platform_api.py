"""End-to-end tests for the user platform API (edge-host).

Starts the compiled edge_host binary on an ephemeral port with a throwaway
working directory (so it uses a scratch SQLite database) and exercises the
authentication, dashboard, sites, AI agent and LGPD flows.

Run from the repository root after building edge-host:

    python3 -m unittest discover -s tests -v
"""

from __future__ import annotations

import contextlib
import email
import hashlib
import hmac
import http.client
import io
import json
import os
import re
import shutil
import signal
import socket
import sqlite3
import subprocess
import sys
import tarfile
import tempfile
import threading
import time
import unittest
import uuid

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BINARY = os.environ.get("EDGE_BINARY") or os.path.join(REPO_ROOT, "edge-host", "edge_host")
ENGINE_OUTPUT = os.path.join(REPO_ROOT, "ai-landing-engine", "output")
PORT = int(os.environ.get("TEST_EDGE_PORT", "18089"))

# Shared secret the test edge_host is started with; used to sign deploys.
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from fake_dns import FakeDNS  # noqa: E402

DEPLOY_SECRET = "test-deploy-secret"
ADMIN_USERNAME = "siteadmin"
ADMIN_PASSWORD = "adminpass123"


def sign_deploy(timestamp: str, body: bytes, secret: str = DEPLOY_SECRET) -> str:
    message = timestamp.encode() + b"." + body
    return hmac.new(secret.encode(), message, hashlib.sha256).hexdigest()


def build_tar(entries) -> bytes:
    """Build an uncompressed tar from ``(name, content)`` pairs."""
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w") as tar:
        for name, content in entries:
            data = content.encode("utf-8") if isinstance(content, str) else content
            info = tarfile.TarInfo(name)
            info.size = len(data)
            tar.addfile(info, io.BytesIO(data))
    return buf.getvalue()


class FakeSMTP:
    """Minimal single-message SMTP sink (stdlib only, no STARTTLS).

    Lets the email-reset end-to-end test assert delivery over real SMTP
    without depending on an external staging server.
    """

    def __init__(self):
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self.sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self.sock.bind(("127.0.0.1", 0))
        self.sock.listen(1)
        self.port = self.sock.getsockname()[1]
        self.messages: list[str] = []
        self._thread = threading.Thread(target=self._serve, daemon=True)
        self._thread.start()

    def _serve(self):
        try:
            conn, _ = self.sock.accept()
        except OSError:
            return
        with conn:
            stream = conn.makefile("rwb")
            stream.write(b"220 fake ESMTP ready\r\n")
            stream.flush()
            in_data = False
            data_lines: list[bytes] = []
            while True:
                line = stream.readline()
                if not line:
                    break
                if in_data:
                    if line.rstrip(b"\r\n") == b".":
                        in_data = False
                        self.messages.append(
                            b"\r\n".join(data_lines).decode("utf-8", "replace")
                        )
                        stream.write(b"250 OK\r\n")
                    else:
                        data_lines.append(line.rstrip(b"\r\n"))
                    stream.flush()
                    continue
                command = line.strip().upper()
                if command.startswith(b"EHLO") or command.startswith(b"HELO"):
                    stream.write(b"250-fake\r\n250 8BITMIME\r\n")
                elif command.startswith(b"DATA"):
                    in_data = True
                    stream.write(b"354 End data with <CR><LF>.<CR><LF>\r\n")
                elif command.startswith(b"QUIT"):
                    stream.write(b"221 Bye\r\n")
                    stream.flush()
                    break
                else:
                    stream.write(b"250 OK\r\n")
                stream.flush()

    def close(self):
        try:
            self.sock.close()
        except OSError:
            pass


@contextlib.contextmanager
def extra_server(env_overrides, port):
    """Run a second edge_host on its own port and throwaway workdir.

    Used by tests that need a differently configured instance (production mode,
    or a low rate limit) without disturbing the shared test server.
    """
    workdir = tempfile.mkdtemp(prefix="superserver-extra-")
    env = dict(os.environ)
    env["EDGE_PORT"] = str(port)
    env.pop("EDGE_DEV_MODE", None)  # production by default
    env.update(env_overrides)
    proc = subprocess.Popen(
        [BINARY],
        cwd=workdir,
        env=env,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        preexec_fn=os.setsid,
    )
    try:
        deadline = time.time() + 10
        started = False
        while time.time() < deadline:
            try:
                conn = http.client.HTTPConnection("127.0.0.1", port, timeout=1)
                conn.request("GET", "/api/me")
                conn.getresponse().read()
                conn.close()
                started = True
                break
            except OSError:
                time.sleep(0.2)
        if not started:
            raise RuntimeError("extra edge_host did not start in time")
        yield port
    finally:
        if proc.poll() is None:
            try:
                os.killpg(os.getpgid(proc.pid), signal.SIGTERM)
            except OSError:
                pass
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                os.killpg(os.getpgid(proc.pid), signal.SIGKILL)
        shutil.rmtree(workdir, ignore_errors=True)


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
        # Signed deploy webhook: the tests sign with this shared secret.
        env["DEPLOY_SECRET"] = DEPLOY_SECRET
        # Development mode returns the reset token in the response (test_05);
        # production behaviour is covered by a separate instance in test_27.
        env["EDGE_DEV_MODE"] = "1"
        # Keep the stalled-request test (test_30) quick.
        env["EDGE_READ_TIMEOUT_SECONDS"] = "2"
        # Domain verification resolves TXT records through a fake nameserver the
        # tests control, and re-checks verified domains every 2 s.
        cls.dns = FakeDNS().start()
        env["DOMAIN_VERIFY_NAMESERVER"] = f"127.0.0.1:{cls.dns.port}"
        env["DOMAIN_RECHECK_INTERVAL_SECONDS"] = "2"
        # Many accounts are created from one client address; the global limit is raised here.
        # test_28 starts its own server with a strict limit.
        env["EDGE_RATE_LIMIT_MAX"] = "1000"
        # A super user for the administrative domain override (test_45).
        env["ADMIN_USERNAME"] = ADMIN_USERNAME
        env["ADMIN_PASSWORD"] = ADMIN_PASSWORD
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
        if getattr(cls, "dns", None):
            cls.dns.stop()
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
        shutil.rmtree(os.path.join(ENGINE_OUTPUT, ".staging"), ignore_errors=True)
        shutil.rmtree(cls.workdir, ignore_errors=True)

    # ---------------------------------------------------------------- utils
    def request(self, method, path, body=None, token=None, headers=None, port=None):
        conn = http.client.HTTPConnection("127.0.0.1", port or PORT, timeout=15)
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

    def raw_post(self, path, body, headers):
        """POST raw bytes (used for the binary deploy tarball)."""
        conn = http.client.HTTPConnection("127.0.0.1", PORT, timeout=15)
        conn.request("POST", path, body=body, headers=headers)
        response = conn.getresponse()
        raw = response.read().decode("utf-8", "replace")
        conn.close()
        try:
            data = json.loads(raw) if raw else None
        except ValueError:
            data = raw
        return response.status, data

    def deploy(self, domain, entries, secret=DEPLOY_SECRET, timestamp=None, signature=None):
        body = build_tar(entries)
        ts = timestamp if timestamp is not None else str(int(time.time()))
        sig = signature if signature is not None else sign_deploy(ts, body, secret)
        headers = {
            "Content-Type": "application/x-tar",
            "X-Tenant-Domain": domain,
            "X-Tenant-Timestamp": ts,
            "X-Tenant-Signature": sig,
        }
        return self.raw_post("/deploy", body, headers)

    def site_page(self, domain, path="/index.html"):
        return self.request("GET", f"/site/{domain}{path}")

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
        for t in data:  # Portuguese display title next to the identifier (openspec: show-template-names-in-portuguese)
            self.assertTrue(t.get("title"), t["name"])
            self.assertTrue(t.get("description"), t["name"])

    def test_09_create_and_open_site(self):
        _, _, _, token = self.register()
        status, data = self.request(
            "POST", "/api/sites", {"name": "Meu Site de Teste", "template": "landing-page"}, token=token
        )
        self.assertEqual(status, 201, data)
        site = data["site"]
        self.__class__.created_domains.append(site["domain"])
        self.assertTrue(site["domain"].startswith("meu-site-de-teste-u"))
        self.assertEqual(site["customization_mode"], "template")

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

    def test_10b_agent_not_understood_is_a_422_object_with_a_code(self):
        _, _, _, token = self.register()
        status, data = self.request("POST", "/api/sites", {"name": "Agent Msg", "template": "landing-page"}, token=token)
        self.assertEqual(status, 201, data)
        domain = data["site"]["domain"]
        self.__class__.created_domains.append(domain)
        status, data = self.request("POST", "/api/agent", {"domain": domain, "instruction": "xyzzy plugh"}, token=token)
        self.assertEqual(status, 422, data)
        self.assertIsInstance(data, dict)
        self.assertIn("error", data)
        self.assertIn(data["code"], ("not_understood", "llm_unavailable"))
        if data["code"] == "llm_unavailable":
            # the engine's fixed reason reaches the panel; no key is configured in this suite
            self.assertIn(data["reason"], ("disabled", "no_key"), data)
            self.assertNotIn("sk-", json.dumps(data))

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

        # A new binding is pending: not served until the owner publishes the token.
        status, _ = self.request("GET", "/index.html", headers={"Host": custom})
        self.assertEqual(status, 404)

        # Once the TXT record is published and verified, the owner's site is served.
        self.publish_and_verify(token, custom, data)
        status, page = self.request("GET", "/index.html", headers={"Host": custom})
        self.assertEqual(status, 200)
        self.assertIn("<html", page.lower())

        # An unbound host still 404s.
        status, _ = self.request("GET", "/index.html", headers={"Host": "nobody.example.com"})
        self.assertEqual(status, 404)

    # ------------------------------------------- domain ownership verification
    def bind_domain(self, token, site_domain=None):
        """Creates a site and binds a fresh domain to it; returns (domain, response)."""
        site = site_domain or self.create_site(token, name="Verify Site", template="salon")
        domain = f"verify-{uuid.uuid4().hex[:8]}.example.com"
        status, data = self.request("POST", "/api/domains",
                                    {"site_domain": site, "domain": domain}, token=token)
        self.assertEqual(status, 201, data)
        return domain, data

    def txt_value(self, data):
        return data["domain"]["verification"]["record"]["value"]

    def publish_and_verify(self, token, domain, data):
        self.dns.set_txt(f"_superserver.{domain}", [self.txt_value(data)])
        self.addCleanup(self.dns.clear, f"_superserver.{domain}")
        status, body = self.request("POST", f"/api/domains/{domain}/verify", token=token)
        self.assertEqual(status, 202, body)
        self.assertEqual(body["result"], "published", body)
        return body

    def test_40_new_binding_is_pending_and_shows_txt_record(self):
        _, _, _, token = self.register()
        domain, data = self.bind_domain(token)
        verification = data["domain"]["verification"]
        self.assertEqual(verification["status"], "pending")
        self.assertEqual(verification["record"]["name"], f"_superserver.{domain}")
        self.assertEqual(verification["record"]["type"], "TXT")
        self.assertGreaterEqual(len(verification["record"]["value"]), 60)
        self.assertFalse(data["domain"]["served"])

    def test_41_wrong_token_keeps_domain_pending(self):
        _, _, _, token = self.register()
        domain, data = self.bind_domain(token)
        self.dns.set_txt(f"_superserver.{domain}", ["not-the-token"])
        self.addCleanup(self.dns.clear, f"_superserver.{domain}")
        status, body = self.request("POST", f"/api/domains/{domain}/verify", token=token)
        self.assertEqual(status, 202, body)
        self.assertEqual(body["result"], "missing")
        self.assertEqual(body["domain"]["verification"]["status"], "pending")
        status, _ = self.request("GET", "/index.html", headers={"Host": domain})
        self.assertEqual(status, 404)

    def test_42_dns_failure_preserves_verified_state(self):
        _, _, _, token = self.register()
        domain, data = self.bind_domain(token)
        self.publish_and_verify(token, domain, data)
        self.dns.set_failure(f"_superserver.{domain}")
        self.addCleanup(self.dns.clear_failure, f"_superserver.{domain}")
        status, body = self.request("POST", f"/api/domains/{domain}/verify", token=token)
        self.assertEqual(status, 202, body)
        self.assertEqual(body["result"], "unavailable")
        self.assertEqual(body["domain"]["verification"]["status"], "verified")
        status, _ = self.request("GET", "/index.html", headers={"Host": domain})
        self.assertEqual(status, 200)

    def test_43_other_users_cannot_verify_a_domain(self):
        _, _, _, owner_token = self.register()
        _, _, _, other_token = self.register()
        domain, _ = self.bind_domain(owner_token)
        status, _ = self.request("POST", f"/api/domains/{domain}/verify", token=other_token)
        self.assertEqual(status, 403)

    def test_44_lost_ownership_is_detected_by_recheck(self):
        _, _, _, token = self.register()
        domain, data = self.bind_domain(token)
        self.publish_and_verify(token, domain, data)
        # The owner removes the TXT record; the periodic re-check (every 2 s here)
        # must notice and stop serving the site.
        self.dns.clear(f"_superserver.{domain}")
        deadline = time.time() + 15
        while time.time() < deadline:
            status, _ = self.request("GET", "/index.html", headers={"Host": domain})
            if status == 404:
                break
            time.sleep(0.5)
        self.assertEqual(status, 404)
        status, listing = self.request("GET", "/api/domains", token=token)
        mine = [d for d in listing["domains"] if d["domain"] == domain][0]
        self.assertEqual(mine["verification"]["status"], "failed")

    def admin_token(self):
        status, data = self.request("POST", "/api/login",
                                    {"username": ADMIN_USERNAME, "password": ADMIN_PASSWORD})
        self.assertEqual(status, 200, data)
        return data["token"]

    def test_45_admin_override_is_audited_and_requires_reason(self):
        _, _, _, token = self.register()
        domain, _ = self.bind_domain(token)
        admin = self.admin_token()
        status, _ = self.request("POST", f"/api/admin/domains/{domain}/verify",
                                 {"reason": "approved by phone"}, token=token)
        self.assertEqual(status, 403)
        status, _ = self.request("POST", f"/api/admin/domains/{domain}/verify", {}, token=admin)
        self.assertEqual(status, 400)
        status, data = self.request("POST", f"/api/admin/domains/{domain}/verify",
                                    {"reason": "approved by phone"}, token=admin)
        self.assertEqual(status, 200, data)
        self.assertEqual(data["domain"]["verification"]["status"], "verified")
        self.assertEqual(data["domain"]["verification"]["method"], "admin")
        status, _ = self.request("GET", "/index.html", headers={"Host": domain})
        self.assertEqual(status, 200)

        status, data = self.request("POST", f"/api/admin/domains/{domain}/revoke",
                                    {"reason": "abuse report"}, token=admin)
        self.assertEqual(status, 200, data)
        status, _ = self.request("GET", "/index.html", headers={"Host": domain})
        self.assertEqual(status, 404)

        db = sqlite3.connect(os.path.join(self.workdir, "hosting_admin.sqlite"))
        try:
            actions = [row[0] for row in db.execute(
                "SELECT action FROM domain_audit WHERE domain = ? ORDER BY id", (domain,))]
            reasons = [row[0] for row in db.execute(
                "SELECT reason FROM domain_audit WHERE domain = ? ORDER BY id", (domain,))]
        finally:
            db.close()
        self.assertEqual(actions, ["verify_override", "revoke"])
        self.assertEqual(reasons, ["approved by phone", "abuse report"])

    # --------------------------------------------------- signed deploy
    def _deploy_domain(self):
        domain = f"deploy-{uuid.uuid4().hex[:10]}.example.com"
        self.__class__.created_domains.append(domain)
        return domain

    def test_21_valid_signed_deploy_replaces_site(self):
        domain = self._deploy_domain()

        status, data = self.deploy(domain, [("index.html", "<h1>release-one</h1>")])
        self.assertEqual(status, 200, data)

        status, page = self.site_page(domain)
        self.assertEqual(status, 200)
        self.assertIn("release-one", page)

        # A second signed deploy atomically replaces the first release.
        status, data = self.deploy(domain, [("index.html", "<h1>release-two</h1>")])
        self.assertEqual(status, 200, data)
        status, page = self.site_page(domain)
        self.assertEqual(status, 200)
        self.assertIn("release-two", page)
        self.assertNotIn("release-one", page)

    def test_22_missing_or_invalid_signature_rejected(self):
        domain = self._deploy_domain()
        status, data = self.deploy(domain, [("index.html", "<h1>keep-me</h1>")])
        self.assertEqual(status, 200, data)

        # Wrong signature.
        status, data = self.deploy(
            domain, [("index.html", "<h1>evil</h1>")], signature="deadbeef" * 8
        )
        self.assertEqual(status, 401, data)

        # Missing signature header entirely.
        status, data = self.deploy(domain, [("index.html", "<h1>evil</h1>")], signature="")
        self.assertEqual(status, 401, data)

        # The site still serves the original release.
        status, page = self.site_page(domain)
        self.assertEqual(status, 200)
        self.assertIn("keep-me", page)
        self.assertNotIn("evil", page)

    def test_23_stale_timestamp_rejected(self):
        domain = self._deploy_domain()
        status, data = self.deploy(domain, [("index.html", "<h1>keep-me</h1>")])
        self.assertEqual(status, 200, data)

        stale = str(int(time.time()) - 3600)
        status, data = self.deploy(domain, [("index.html", "<h1>evil</h1>")], timestamp=stale)
        self.assertEqual(status, 401, data)

        status, page = self.site_page(domain)
        self.assertEqual(status, 200)
        self.assertIn("keep-me", page)
        self.assertNotIn("evil", page)

    def test_24_archive_traversal_rejected(self):
        domain = self._deploy_domain()
        status, data = self.deploy(domain, [("index.html", "<h1>keep-me</h1>")])
        self.assertEqual(status, 200, data)

        # A correctly signed archive that tries to escape the staging root.
        status, data = self.deploy(
            domain,
            [("../escape.txt", "pwned"), ("index.html", "<h1>evil</h1>")],
        )
        self.assertNotEqual(status, 200, data)

        # The escape file must not have been written anywhere under staging.
        escaped = os.path.join(ENGINE_OUTPUT, ".staging", "escape.txt")
        self.assertFalse(os.path.exists(escaped))

        status, page = self.site_page(domain)
        self.assertEqual(status, 200)
        self.assertIn("keep-me", page)
        self.assertNotIn("evil", page)


    # --------------------------------------------------- hardening
    def test_25_path_traversal_rejected(self):
        # Traversal out of the admin root must 404 and never leak source.
        status, body = self.request("GET", "/admin/../edge-host/src/auth.h")
        self.assertEqual(status, 404)
        self.assertNotIn("hash_password", str(body))
        status, _ = self.request("GET", "/admin/../../../../etc/passwd")
        self.assertEqual(status, 404)

        # Traversal out of a site output root.
        status, _ = self.request("GET", "/site/foo.example.com/../../../../etc/passwd")
        self.assertEqual(status, 404)

        # Traversal through the Host-based route.
        status, _ = self.request("GET", "/../../../../etc/passwd", headers={"Host": "foo.example.com"})
        self.assertEqual(status, 404)

        # A legitimate admin asset is still served.
        status, page = self.request("GET", "/admin/index.html")
        self.assertEqual(status, 200)

    def _user_password_rows(self, usernames):
        path = os.path.join(self.workdir, "hosting_admin.sqlite")
        conn = sqlite3.connect(path, timeout=10)
        try:
            placeholders = ",".join("?" for _ in usernames)
            rows = conn.execute(
                f"SELECT username, password_hash, password_salt FROM users WHERE username IN ({placeholders})",
                tuple(usernames),
            ).fetchall()
        finally:
            conn.close()
        return {r[0]: (r[1], r[2]) for r in rows}

    def test_26_identical_passwords_have_distinct_hashes(self):
        shared = "samepassword1"
        u1, _, _, _ = self.register(password=shared)
        u2, _, _, _ = self.register(password=shared)

        rows = self._user_password_rows([u1, u2])
        h1, s1 = rows[u1]
        h2, s2 = rows[u2]
        self.assertTrue(h1 and h2, "both accounts store a hash")
        self.assertTrue(s1 and s2, "both accounts store a per-account salt")
        self.assertNotEqual(s1, s2, "salts must differ")
        self.assertNotEqual(h1, h2, "stored hashes must differ")

    def test_27_recovery_token_only_in_dev_mode(self):
        # Development mode (the shared test server): the token is returned.
        username, _, _, _ = self.register()
        status, data = self.request("POST", "/api/password/recovery", {"username": username})
        self.assertEqual(status, 200)
        self.assertIn("token", data)

        # Production mode: the token is withheld and the reply is uniform for
        # existing and missing accounts alike.
        with extra_server({}, PORT + 1) as port:
            status, data = self.request(
                "POST",
                "/api/register",
                {"username": "recoverme", "password": "supersecret1",
                 "email": "recoverme@example.com", "consent": True},
                port=port,
            )
            self.assertEqual(status, 201, data)

            status, existing = self.request(
                "POST", "/api/password/recovery", {"username": "recoverme"}, port=port
            )
            self.assertEqual(status, 200)
            self.assertNotIn("token", existing)

            status, missing = self.request(
                "POST", "/api/password/recovery", {"username": "does-not-exist"}, port=port
            )
            self.assertEqual(status, 200)
            self.assertEqual(existing, missing, "replies must not reveal existence")

    def test_28_login_attempts_rate_limited(self):
        with extra_server(
            {"EDGE_RATE_LIMIT_MAX": "3", "EDGE_RATE_LIMIT_WINDOW_SECONDS": "60"}, PORT + 2
        ) as port:
            statuses = [
                self.request(
                    "POST", "/api/login",
                    {"username": f"nobody{i}", "password": "wrongpass1"},
                    port=port,
                )[0]
                for i in range(40)
            ]
        self.assertIn(401, statuses, "the first attempts are ordinary failures")
        self.assertIn(429, statuses, "the window must eventually throttle")

    def test_29_expired_session_rejected(self):
        username, password, _, token = self.register()
        status, _ = self.request("GET", "/api/me", token=token)
        self.assertEqual(status, 200)

        # Expire the session directly in the throwaway database.
        conn = sqlite3.connect(os.path.join(self.workdir, "hosting_admin.sqlite"), timeout=10)
        try:
            conn.execute("UPDATE sessions SET expires_at = 0")
            conn.commit()
        finally:
            conn.close()

        status, _ = self.request("GET", "/api/me", token=token)
        self.assertEqual(status, 401)

    def test_30_bounded_request_intake(self):
        # A body larger than the maximum is rejected without being read.
        s = socket.create_connection(("127.0.0.1", PORT), timeout=10)
        s.sendall(
            b"POST /api/login HTTP/1.1\r\nHost: x\r\nContent-Length: 999999999\r\n\r\n"
        )
        data = s.recv(4096).decode("latin1", "replace")
        s.close()
        self.assertIn("413", data)

        # A request that stalls before completing its body times out.
        s = socket.create_connection(("127.0.0.1", PORT), timeout=10)
        s.sendall(
            b"POST /api/login HTTP/1.1\r\nHost: x\r\nContent-Length: 100\r\n\r\npartial"
        )
        data = s.recv(4096).decode("latin1", "replace")
        s.close()
        self.assertIn("408", data)


        self.assertIn("408", data)


    # ------------------------------------------------- observability (Task 2)
    def access_log_path(self):
        return os.path.join(tempfile.gettempdir(), "superserver-access-%s.log" % uuid.uuid4().hex)

    def read_access_log(self, path):
        """Poll for access-log records (writes are asynchronous to the client)."""
        deadline = time.time() + 5
        while time.time() < deadline:
            if os.path.exists(path):
                with open(path, "r", encoding="utf-8") as fh:
                    lines = [json.loads(line) for line in fh if line.strip()]
                if lines:
                    return lines
            time.sleep(0.1)
        return []

    def test_31_healthz_and_metrics(self):
        with extra_server({}, PORT + 3) as port:
            status, data = self.request("GET", "/healthz", port=port)
            self.assertEqual(status, 200)
            self.assertEqual(data, "ok")

            # Move the counters with ordinary requests, then read them back.
            self.request("GET", "/api/me", port=port)
            self.request("GET", "/api/me", port=port)
            status, metrics = self.request("GET", "/metrics", port=port)
            self.assertEqual(status, 200)
            self.assertIsInstance(metrics, dict)
            for key in ("uptime_seconds", "total_requests", "workers_alive",
                        "workers_total", "worker_restarts", "status_by_class"):
                self.assertIn(key, metrics)
            # Liveness: every worker slot reports a live pid.
            self.assertGreaterEqual(metrics["workers_total"], 1)
            self.assertEqual(metrics["workers_alive"], metrics["workers_total"])
            # Counters include at least the two 401s above (and the startup probe).
            self.assertGreaterEqual(metrics["total_requests"], 3)
            classes = metrics["status_by_class"]
            self.assertGreaterEqual(classes.get("4xx", 0), 2)
            self.assertLessEqual(sum(classes.values()), metrics["total_requests"])

    def test_32_access_log_records_and_redacts(self):
        log_path = self.access_log_path()
        try:
            with extra_server(
                {"ACCESS_LOG_PATH": log_path, "EDGE_MAX_BODY_BYTES": "1024",
                 "ACCESS_LOG_MAX_RECORD_BYTES": "200"}, PORT + 4
            ) as port:
                # An ordinary request (unauthenticated: 401).
                self.request("GET", "/api/me", port=port)
                # A request carrying a secret in the Authorization header and a
                # sensitive query string; neither may reach the log.
                secret = "s3cr3t-" + uuid.uuid4().hex
                self.request(
                    "GET", "/api/me?access_token=" + secret, token=secret, port=port
                )
                # An oversized record is written compactly, with a marker.
                self.request("GET", "/" + "a" * 500, port=port)
                # A body over the limit is rejected with 413 and still logged.
                s = socket.create_connection(("127.0.0.1", port), timeout=10)
                s.sendall(
                    b"POST /api/login HTTP/1.1\r\nHost: x\r\n"
                    b"Content-Length: 999999999\r\n\r\n"
                )
                data = s.recv(4096).decode("latin1", "replace")
                s.close()
                self.assertIn("413", data)

                records = self.read_access_log(log_path)
                self.assertTrue(records, "the access log must receive records")
                for record in records:
                    for key in ("ts", "method", "path", "status", "bytes",
                                "latency_ms", "host"):
                        self.assertIn(key, record)
                paths = [r["path"] for r in records]
                statuses = [r["status"] for r in records]
                self.assertIn("/api/me", paths)
                self.assertIn(401, statuses)
                self.assertIn(413, statuses)
                self.assertTrue(
                    any(r.get("truncated") for r in records),
                    "oversized records must be marked as truncated",
                )

                with open(log_path, "r", encoding="utf-8") as fh:
                    raw = fh.read()
                self.assertNotIn(secret, raw, "credentials must not be logged")
                self.assertNotIn("Authorization", raw)
                self.assertNotIn("Bearer", raw)
                self.assertNotIn("access_token", raw, "query strings must be dropped")
        finally:
            if os.path.exists(log_path):
                os.remove(log_path)

    def test_33_password_reset_email_end_to_end(self):
        """Full reset flow: recovery -> SMTP delivery → reset → login.

        Runs a local SMTP sink so the flow is exercised end to end without an
        external staging server, and asserts the token never leaks into the
        HTTP response or the access log.
        """
        smtp = FakeSMTP()
        log_path = self.access_log_path()
        try:
            with extra_server(
                {
                    "ACCESS_LOG_PATH": log_path,
                    "SMTP_HOST": "127.0.0.1",
                    "SMTP_PORT": str(smtp.port),
                    "SMTP_FROM_EMAIL": "no-reply@example.com",
                    "SMTP_TLS": "none",
                },
                PORT + 5,
            ) as port:
                username = self.unique_username()
                user_email = f"{username}@example.com"
                status, data = self.request(
                    "POST", "/api/register",
                    {"username": username, "password": "supersecret1",
                     "email": user_email, "consent": True},
                    port=port,
                )
                self.assertEqual(status, 201, data)

                # Recovery: production mode replies uniformly, without the token.
                status, ack = self.request(
                    "POST", "/api/password/recovery", {"username": username}, port=port
                )
                self.assertEqual(status, 200, ack)
                self.assertNotIn("token", ack)

                # The token must arrive out-of-band, over SMTP.
                deadline = time.time() + 10
                while time.time() < deadline and not smtp.messages:
                    time.sleep(0.05)
                self.assertTrue(smtp.messages, "the reset email must be delivered")
                message = email.message_from_string(smtp.messages[0])
                body = ""
                for part in message.walk():
                    if part.get_content_type() == "text/plain":
                        payload = part.get_payload(decode=True)
                        if payload:
                            body += payload.decode("utf-8", "replace")
                match = re.search(r"rst_[0-9a-fA-F]+", body)
                self.assertIsNotNone(match, body)
                token = match.group(0)

                # The token must never appear in the access log.
                self.read_access_log(log_path)
                with open(log_path, "r", encoding="utf-8") as fh:
                    self.assertNotIn(token, fh.read())

                # Reset using the emailed token, then log in with the new password.
                status, data = self.request(
                    "POST", "/api/password/reset",
                    {"token": token, "password": "brandnewpass1"}, port=port,
                )
                self.assertEqual(status, 200, data)
                status, data = self.request(
                    "POST", "/api/login",
                    {"username": username, "password": "brandnewpass1"}, port=port,
                )
                self.assertEqual(status, 200, data)
        finally:
            smtp.close()
            if os.path.exists(log_path):
                os.remove(log_path)


if __name__ == "__main__":
    unittest.main(verbosity=2)
