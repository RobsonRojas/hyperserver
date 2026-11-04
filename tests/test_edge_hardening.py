"""End-to-end checks for add-harden-edge-security-p0 on the edge host.

Covers the security response headers, HSTS gating, the CSP rollout flag, HTTP
parser compatibility on raw sockets, and rejection of future-dated deploys.

Starts the compiled edge_host binary on its own port with a throwaway working
directory, the same way tests/test_platform_api.py does.

Run from the repository root after building edge-host:
    python3 -m unittest tests.test_edge_hardening
"""

from __future__ import annotations

import crypt
import hashlib
import hmac
import http.client
import json
import os
import sqlite3
import shutil
import signal
import socket
import subprocess
import tempfile
import time
import unittest

REPO_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
BINARY = os.environ.get("EDGE_BINARY") or os.path.join(REPO_ROOT, "edge-host", "edge_host")
PORT = int(os.environ.get("TEST_EDGE_HARDEN_PORT", "18091"))
SECRET = "test-harden-secret"


def sign(timestamp: str, body: bytes) -> str:
    message = timestamp.encode() + b"." + body
    return hmac.new(SECRET.encode(), message, hashlib.sha256).hexdigest()


def raw_exchange(payload: bytes, port: int, timeout: float = 5.0) -> bytes:
    """Sends raw bytes and returns everything the server writes before closing."""
    sock = socket.create_connection(("127.0.0.1", port), timeout=timeout)
    try:
        sock.sendall(payload)
        chunks = []
        while True:
            try:
                data = sock.recv(65536)
            except socket.timeout:
                break
            if not data:
                break
            chunks.append(data)
        return b"".join(chunks)
    finally:
        sock.close()


def parse_status_and_headers(raw: bytes):
    head = raw.split(b"\r\n\r\n", 1)[0] if b"\r\n\r\n" in raw else raw.split(b"\n\n", 1)[0]
    lines = head.decode("latin-1").replace("\r\n", "\n").split("\n")
    status = int(lines[0].split(" ")[1])
    headers = {}
    for line in lines[1:]:
        if ":" in line:
            name, value = line.split(":", 1)
            headers[name.strip().lower()] = value.strip()
    return status, headers


class EdgeServer:
    """Runs one edge_host process with extra environment for a test group."""

    def __init__(self, port: int, extra_env: dict[str, str] | None = None):
        self.port = port
        self.extra_env = extra_env or {}
        self.workdir = tempfile.mkdtemp(prefix="superserver-harden-")
        self.proc: subprocess.Popen | None = None

    def start(self):
        env = dict(os.environ)
        env["EDGE_PORT"] = str(self.port)
        env["EDGE_DEV_MODE"] = "1"
        env["DEPLOY_SECRET"] = SECRET
        env["EDGE_READ_TIMEOUT_SECONDS"] = "2"
        env.update(self.extra_env)
        # stderr is kept so tests can prove that secrets are never written there.
        self.stderr_path = os.path.join(self.workdir, "stderr.log")
        self.stderr_file = open(self.stderr_path, "w")
        self.proc = subprocess.Popen(
            [BINARY],
            cwd=self.workdir,
            env=env,
            stdout=subprocess.DEVNULL,
            stderr=self.stderr_file,
            preexec_fn=os.setsid,
        )
        deadline = time.time() + 10
        while time.time() < deadline:
            try:
                conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=1)
                conn.request("GET", "/healthz")
                conn.getresponse().read()
                conn.close()
                return self
            except OSError:
                time.sleep(0.2)
        raise RuntimeError("edge_host did not start in time")

    def stop(self):
        if self.proc and self.proc.poll() is None:
            try:
                os.killpg(os.getpgid(self.proc.pid), signal.SIGTERM)
            except OSError:
                pass
            try:
                self.proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                os.killpg(os.getpgid(self.proc.pid), signal.SIGKILL)
        self.stderr_file.close()
        shutil.rmtree(self.workdir, ignore_errors=True)

    def db(self) -> sqlite3.Connection:
        return sqlite3.connect(os.path.join(self.workdir, "hosting_admin.sqlite"))

    def stderr_text(self) -> str:
        with open(self.stderr_path) as handle:
            return handle.read()


def api(port: int, method: str, path: str, body: dict | None = None):
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=20)
    payload = json.dumps(body) if body is not None else None
    headers = {"Content-Type": "application/json"} if body is not None else {}
    conn.request(method, path, body=payload, headers=headers)
    response = conn.getresponse()
    raw = response.read().decode("utf-8", "replace")
    conn.close()
    try:
        data = json.loads(raw) if raw else None
    except ValueError:
        data = raw
    return response.status, data


class SecurityHeaderTests(unittest.TestCase):
    server: EdgeServer | None = None

    @classmethod
    def setUpClass(cls):
        if not os.path.isfile(BINARY):
            raise unittest.SkipTest(f"edge_host binary not found at {BINARY}; build it first")
        cls.server = EdgeServer(PORT).start()

    @classmethod
    def tearDownClass(cls):
        if cls.server:
            cls.server.stop()

    def get(self, path: str, extra: bytes = b""):
        request = b"GET " + path.encode() + b" HTTP/1.1\r\nHost: unknown.test\r\n" + extra + b"\r\n"
        return parse_status_and_headers(raw_exchange(request, PORT))

    def assert_baseline(self, headers: dict[str, str]):
        self.assertEqual(headers.get("x-content-type-options"), "nosniff")
        self.assertEqual(headers.get("x-frame-options"), "SAMEORIGIN")
        self.assertEqual(headers.get("referrer-policy"), "strict-origin-when-cross-origin")
        self.assertEqual(headers.get("permissions-policy"), "camera=(), microphone=(), geolocation=()")
        csp = headers.get("content-security-policy-report-only", "")
        self.assertIn("frame-ancestors 'self'", csp)
        self.assertIn("object-src 'none'", csp)

    def test_headers_present_on_success(self):
        status, headers = self.get("/healthz")
        self.assertEqual(status, 200)
        self.assert_baseline(headers)

    def test_headers_present_on_unauthorized_api(self):
        status, headers = self.get("/api/me")
        self.assertEqual(status, 401)
        self.assert_baseline(headers)

    def test_headers_present_on_not_found(self):
        status, headers = self.get("/no-such-page-anywhere")
        self.assertEqual(status, 404)
        self.assert_baseline(headers)

    def test_headers_present_on_too_large(self):
        request = (b"POST /api/applications HTTP/1.1\r\nHost: a\r\n"
                   b"Content-Length: 99999999\r\n\r\n")
        status, headers = parse_status_and_headers(raw_exchange(request, PORT))
        self.assertEqual(status, 413)
        self.assert_baseline(headers)

    def test_no_hsts_over_plain_http(self):
        _, headers = self.get("/healthz")
        self.assertNotIn("strict-transport-security", headers)

    def test_lowercase_host_header_is_routed_like_canonical(self):
        # Same request, header name in lower case: the answer must match.
        canonical = raw_exchange(b"GET /no-such-page HTTP/1.1\r\nHost: unknown.test\r\n\r\n", PORT)
        lowercase = raw_exchange(b"GET /no-such-page HTTP/1.1\r\nhost: unknown.test\r\n\r\n", PORT)
        self.assertEqual(parse_status_and_headers(canonical)[0], parse_status_and_headers(lowercase)[0])

    def test_lf_only_request_is_accepted(self):
        status, _ = parse_status_and_headers(raw_exchange(b"GET /healthz HTTP/1.1\nHost: x\n\n", PORT))
        self.assertEqual(status, 200)

    def test_malformed_request_gets_400_and_worker_keeps_serving(self):
        status, _ = parse_status_and_headers(raw_exchange(b"NOT A VALID LINE\r\n\r\n", PORT))
        self.assertEqual(status, 400)
        status, _ = self.get("/healthz")
        self.assertEqual(status, 200)

    def test_future_deploy_timestamp_is_rejected(self):
        # Ahead of the server clock by an hour: outside the 60 s future skew.
        body = b"not-a-real-archive"
        timestamp = str(int(time.time()) + 3600)
        request = (b"POST /deploy HTTP/1.1\r\nHost: a\r\n"
                   + b"X-Tenant-Domain: example.test\r\n"
                   + b"X-Tenant-Timestamp: " + timestamp.encode() + b"\r\n"
                   + b"X-Tenant-Signature: " + sign(timestamp, body).encode() + b"\r\n"
                   + b"Content-Length: " + str(len(body)).encode() + b"\r\n\r\n" + body)
        status, _ = parse_status_and_headers(raw_exchange(request, PORT))
        self.assertEqual(status, 401)


class PanelCspTests(unittest.TestCase):
    """The admin panel gets the CDN allowlist; generated sites stay strict."""

    server: EdgeServer | None = None

    @classmethod
    def setUpClass(cls):
        if not os.path.isfile(BINARY):
            raise unittest.SkipTest(f"edge_host binary not found at {BINARY}; build it first")
        cls.server = EdgeServer(PORT + 6, {"CSP_ENFORCE": "true"}).start()

    @classmethod
    def tearDownClass(cls):
        if cls.server:
            cls.server.stop()

    def csp_for(self, path: str) -> str:
        raw = raw_exchange(f"GET {path} HTTP/1.1\r\nHost: x\r\n\r\n".encode(), PORT + 6)
        _, headers = parse_status_and_headers(raw)
        return headers.get("content-security-policy", "")

    def test_panel_policy_has_no_third_party_host_but_still_needs_runtime_eval(self):
        csp = self.csp_for("/admin/index.html")
        self.assertNotIn("cdn.tailwindcss.com", csp)  # openspec: self-host-and-pin-panel-assets
        self.assertNotIn("unpkg.com", csp)
        self.assertNotIn("https://", csp)
        self.assertIn("'unsafe-eval'", csp)

    def test_generated_sites_get_no_external_origins(self):
        csp = self.csp_for("/healthz")
        self.assertNotIn("https://", csp)
        self.assertNotIn("'unsafe-eval'", csp)
        self.assertIn("frame-ancestors 'self'", csp)


class HstsAndCspRolloutTests(unittest.TestCase):
    def test_hsts_when_tls_terminated(self):
        server = EdgeServer(PORT + 1, {"TLS_TERMINATED": "true"}).start()
        try:
            raw = raw_exchange(b"GET /healthz HTTP/1.1\r\nHost: x\r\n\r\n", PORT + 1)
            _, headers = parse_status_and_headers(raw)
            self.assertEqual(headers.get("strict-transport-security"), "max-age=15552000")
        finally:
            server.stop()

    def test_csp_enforce_flag_switches_header_name(self):
        server = EdgeServer(PORT + 2, {"CSP_ENFORCE": "true"}).start()
        try:
            raw = raw_exchange(b"GET /healthz HTTP/1.1\r\nHost: x\r\n\r\n", PORT + 2)
            _, headers = parse_status_and_headers(raw)
            self.assertIn("content-security-policy", headers)
            self.assertNotIn("content-security-policy-report-only", headers)
        finally:
            server.stop()

    def test_disable_flag_removes_all_security_headers(self):
        server = EdgeServer(PORT + 3, {"SECURITY_HEADERS_ENABLED": "false"}).start()
        try:
            raw = raw_exchange(b"GET /healthz HTTP/1.1\r\nHost: x\r\n\r\n", PORT + 3)
            _, headers = parse_status_and_headers(raw)
            self.assertNotIn("x-content-type-options", headers)
            self.assertNotIn("content-security-policy-report-only", headers)
        finally:
            server.stop()


class PasswordAndResetTests(unittest.TestCase):
    """Task group 2: hashing cost, rehash on login, recovery token lifecycle."""

    server: EdgeServer | None = None
    port = PORT + 4

    @classmethod
    def setUpClass(cls):
        if not os.path.isfile(BINARY):
            raise unittest.SkipTest(f"edge_host binary not found at {BINARY}; build it first")
        cls.server = EdgeServer(cls.port, {"EDGE_DEV_MODE": "1"}).start()

    @classmethod
    def tearDownClass(cls):
        if cls.server:
            cls.server.stop()

    def register(self, name: str, password: str = "password123") -> None:
        status, data = api(self.port, "POST", "/api/register", {
            "username": name, "password": password, "email": f"{name}@example.test",
            "consent": True, "privacy_accepted": True,
        })
        self.assertIn(status, (200, 201), data)

    def recovery_token(self, name: str) -> str:
        status, data = api(self.port, "POST", "/api/password/recovery", {"username": name})
        self.assertEqual(status, 200, data)
        return data["token"]

    def stored_hash(self, name: str) -> str:
        db = self.server.db()
        try:
            row = db.execute("SELECT password_hash FROM users WHERE username = ?", (name,)).fetchone()
        finally:
            db.close()
        return row[0]

    def test_new_hash_uses_versioned_format_with_floor(self):
        self.register("hashfmt")
        stored = self.stored_hash("hashfmt")
        self.assertTrue(stored.startswith("$6$rounds="), stored)
        rounds = int(stored.split("$")[2].split("=")[1])
        self.assertGreaterEqual(rounds, 12000)

    def test_legacy_hash_is_upgraded_on_successful_login(self):
        self.register("legacyuser")
        # Replace the stored hash with one made at the old cost (5000 rounds).
        db = self.server.db()
        salt = db.execute("SELECT password_salt FROM users WHERE username = 'legacyuser'").fetchone()[0]
        legacy = crypt.crypt("password123", "$6$rounds=5000$" + salt[:16] + "$")
        db.execute("UPDATE users SET password_hash = ? WHERE username = 'legacyuser'", (legacy,))
        db.commit()
        db.close()

        status, data = api(self.port, "POST", "/api/login",
                           {"username": "legacyuser", "password": "password123"})
        self.assertEqual(status, 200, data)
        self.assertNotIn("rounds=5000$", self.stored_hash("legacyuser"))

    def test_expired_reset_token_is_rejected(self):
        self.register("expiredreset")
        token = self.recovery_token("expiredreset")
        db = self.server.db()
        db.execute("UPDATE password_resets SET expires_at = 0 WHERE user_id = "
                   "(SELECT id FROM users WHERE username = 'expiredreset')")
        db.commit()
        db.close()
        status, data = api(self.port, "POST", "/api/password/reset",
                           {"token": token, "password": "brandnew123"})
        self.assertEqual(status, 400)
        self.assertEqual(data["error"], "invalid or expired recovery token")

    def test_reset_token_is_single_use(self):
        self.register("singleuse")
        token = self.recovery_token("singleuse")
        status, _ = api(self.port, "POST", "/api/password/reset",
                        {"token": token, "password": "brandnew123"})
        self.assertEqual(status, 200)
        status, data = api(self.port, "POST", "/api/password/reset",
                           {"token": token, "password": "another123"})
        self.assertEqual(status, 400)
        self.assertEqual(data["error"], "invalid or expired recovery token")

    def test_new_request_invalidates_previous_token(self):
        self.register("newest")
        first = self.recovery_token("newest")
        second = self.recovery_token("newest")
        status, data = api(self.port, "POST", "/api/password/reset",
                           {"token": first, "password": "brandnew123"})
        self.assertEqual(status, 400, data)
        status, data = api(self.port, "POST", "/api/password/reset",
                           {"token": second, "password": "brandnew123"})
        self.assertEqual(status, 200, data)

    def test_store_holds_only_the_token_hash(self):
        self.register("hashonly")
        token = self.recovery_token("hashonly")
        db = self.server.db()
        rows = db.execute("SELECT token, token_hash FROM password_resets").fetchall()
        db.close()
        self.assertTrue(rows)
        for plaintext_column, digest in rows:
            self.assertEqual(plaintext_column, "")
            self.assertNotIn(token, digest)
        self.assertIn(hashlib.sha256(token.encode()).hexdigest(), [row[1] for row in rows])

    def test_token_never_written_to_stderr(self):
        # Production mode: the token must not be returned, nor logged anywhere.
        server = EdgeServer(PORT + 5, {"EDGE_DEV_MODE": "0"}).start()
        try:
            status, _ = api(server.port, "POST", "/api/register", {
                "username": "quietreset", "password": "password123",
                "email": "quietreset@example.test", "consent": True, "privacy_accepted": True,
            })
            self.assertIn(status, (200, 201))
            status, data = api(server.port, "POST", "/api/password/recovery", {"username": "quietreset"})
            self.assertEqual(status, 200)
            self.assertNotIn("token", data)
            self.assertNotIn("rst_", server.stderr_text())
        finally:
            server.stop()


if __name__ == "__main__":
    unittest.main()
