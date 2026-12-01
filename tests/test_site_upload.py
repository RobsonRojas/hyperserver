"""End-to-end tests for custom HTML site upload (openspec: custom-html-site-upload)."""

from __future__ import annotations

import http.client
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import unittest
import uuid

REPO = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
BINARY = os.environ.get("EDGE_BINARY") or os.path.join(REPO, "edge-host", "edge_host")
OUTPUT = os.path.join(REPO, "ai-landing-engine", "output")
sys.path.insert(0, os.path.join(REPO, "ai-landing-engine"))
import release_store  # noqa: E402


def _free_port():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    p = s.getsockname()[1]
    s.close()
    return p


class TestCustomHtmlSiteUpload(unittest.TestCase):

    @classmethod
    def extra_env(cls):
        return {}

    @classmethod
    def setUpClass(cls):
        cls.port = _free_port()
        cls.tmp = tempfile.mkdtemp(prefix="test_upload_")
        cls.db_path = os.path.join(cls.tmp, "hosting.db")
        cls.env = dict(os.environ)
        cls.env["EDGE_DEV_MODE"] = "1"
        cls.env["DB_PATH"] = cls.db_path
        cls.env["EDGE_PORT"] = str(cls.port)
        cls.env["EDGE_BIND"] = "127.0.0.1"
        cls.env.update(cls.extra_env())

        cls.proc = subprocess.Popen([BINARY], env=cls.env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        time.sleep(1.0)

    @classmethod
    def tearDownClass(cls):
        if cls.proc and cls.proc.poll() is None:
            cls.proc.terminate()
            cls.proc.wait(timeout=5)
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def _request(self, method, path, body=None, token=None, port=None):
        conn = http.client.HTTPConnection("127.0.0.1", port or self.port, timeout=5)
        h = {"Content-Type": "application/json"}
        if token:
            h["Authorization"] = f"Bearer {token}"
            h["Cookie"] = f"session={token}"
        b = json.dumps(body) if body is not None else None
        conn.request(method, path, body=b, headers=h)
        res = conn.getresponse()
        raw = res.read().decode("utf-8")
        conn.close()
        try:
            return res.status, json.loads(raw)
        except Exception:
            return res.status, raw

    def _login(self, port=None):
        name = "up" + uuid.uuid4().hex[:10]
        st, _ = self._request("POST", "/api/register", {
            "username": name,
            "password": "senha12345",
            "email": name + "@example.test",
            "consent": True,
            "privacy_accepted": True
        }, port=port)
        self.assertEqual(st, 201)
        st, data = self._request("POST", "/api/login", {"username": name, "password": "senha12345"}, port=port)
        self.assertEqual(st, 200)
        return data["token"]

    def test_upload_success_and_domain_binding(self):
        token = self._login()

        # Valid site upload with HTML and CSS
        files = [
            {"path": "index.html", "content": "<html><head><link rel='stylesheet' href='style.css'></head><body><h1>Uploaded Site</h1></body></html>"},
            {"path": "style.css", "content": "h1 { color: blue; }"}
        ]
        custom_dom = f"up{uuid.uuid4().hex[:8]}.example.com"
        st, body = self._request("POST", "/api/sites/upload", {
            "name": "Meu Site Upload",
            "custom_domain": custom_dom,
            "files": files
        }, token=token)

        self.assertEqual(st, 201)
        self.assertIn("site", body)
        self.assertIn("domain", body)
        site_domain = body["site"]["domain"]
        self.assertEqual(body["site"]["customization_mode"], "uploaded-static")
        self.assertEqual(body["domain"]["domain"], custom_dom)
        self.assertEqual(body["domain"]["verification"]["status"], "pending")
        self.assertTrue(len(body["domain"]["verification"]["record"]["value"]) > 10)
        if self.env.get("RELEASES_ENABLED"):
            self.assertIn("release_id", body)
            self.assertNotIn("release_error", body)
        else:
            # Releases are off by default: the upload behaves exactly as before.
            self.assertNotIn("release_id", body)
            self.assertNotIn("release_error", body)

        # Verify files were placed in output directory
        target_dir = os.path.join(OUTPUT, site_domain)
        self.assertTrue(os.path.exists(os.path.join(target_dir, "index.html")))
        self.assertTrue(os.path.exists(os.path.join(target_dir, "style.css")))

        # Clean up created dir
        shutil.rmtree(target_dir, ignore_errors=True)

    def test_upload_rejected_missing_index(self):
        token = self._login()

        files = [
            {"path": "style.css", "content": "h1 { color: red; }"}
        ]
        st, body = self._request("POST", "/api/sites/upload", {
            "name": "No Index Site",
            "files": files
        }, token=token)

        self.assertEqual(st, 400)
        self.assertIn("error", body)
        self.assertIn("index.html", body["error"])

    def test_upload_rejected_malicious_content(self):
        token = self._login()

        files = [
            {"path": "index.html", "content": "<html><body><script>var x = new CoinHive.Anonymous('xyz');</script></body></html>"}
        ]
        st, body = self._request("POST", "/api/sites/upload", {
            "name": "Miner Site",
            "files": files
        }, token=token)

        self.assertEqual(st, 400)
        self.assertIn("error", body)
        self.assertIn("cryptomining", body["error"])

    def test_owner_and_non_owner_customize_uploaded_site(self):
        owner_token = self._login()
        files = [{"path": "index.html", "content": "<html><body><h1>Old uploaded title</h1></body></html>"}]
        st, created = self._request("POST", "/api/sites/upload", {
            "name": "Agent Upload Site",
            "files": files
        }, token=owner_token)
        self.assertEqual(st, 201)
        self.assertEqual(created["site"]["customization_mode"], "uploaded-static")
        site_domain = created["site"]["domain"]

        st, body = self._request("POST", "/api/agent", {
            "domain": site_domain,
            "instruction": 'substitua "Old uploaded title" por "New uploaded title"'
        }, token=owner_token)
        self.assertEqual(st, 200)
        self.assertEqual(body["result"]["files"], ["index.html"])

        target = os.path.join(OUTPUT, site_domain, "index.html")
        with open(target, encoding="utf-8") as fh:
            self.assertIn("New uploaded title", fh.read())

        other_token = self._login()
        st, body = self._request("POST", "/api/agent", {
            "domain": site_domain,
            "instruction": 'substitua "New uploaded title" por "Unauthorized title"'
        }, token=other_token)
        self.assertEqual(st, 403)

        with open(target, encoding="utf-8") as fh:
            self.assertIn("New uploaded title", fh.read())
        shutil.rmtree(os.path.join(OUTPUT, site_domain), ignore_errors=True)

    def test_upload_rejected_domain_conflict(self):
        token = self._login()
        custom_dom = f"conflict{uuid.uuid4().hex[:8]}.example.com"
        files = [{"path": "index.html", "content": "<html><body>first</body></html>"}]

        first = self._request("POST", "/api/sites/upload", {
            "name": "First Conflict Site",
            "custom_domain": custom_dom,
            "files": files
        }, token=token)
        self.assertEqual(first[0], 201)

        second = self._request("POST", "/api/sites/upload", {
            "name": "Second Conflict Site",
            "custom_domain": custom_dom,
            "files": files
        }, token=token)
        self.assertEqual(second[0], 409)
        self.assertIn("already bound", second[1]["error"])

        site_domain = first[1]["site"]["domain"]
        shutil.rmtree(os.path.join(OUTPUT, site_domain), ignore_errors=True)


class TestUploadedSiteReleases(TestCustomHtmlSiteUpload):
    """Uploaded sites replicate between nodes when releases are enabled."""

    @classmethod
    def extra_env(cls):
        return {
            "RELEASES_ENABLED": "1",
            "STORAGE_BACKEND": "local",
            "RELEASES_DIR": os.path.join(cls.tmp, "releases"),
        }

    def test_upload_publishes_a_release_that_another_node_syncs(self):
        token = self._login()
        files = [
            {"path": "index.html", "content": "<html><body><h1>Release title</h1></body></html>"},
            {"path": "style.css", "content": "h1 { color: red; }"},
        ]
        st, body = self._request("POST", "/api/sites/upload", {
            "name": "Release Site",
            "files": files,
        }, token=token)
        self.assertEqual(st, 201, body)
        self.assertIn("release_id", body)
        self.assertNotIn("release_error", body)
        domain = body["site"]["domain"]
        try:
            node_b = os.path.join(self.tmp, "node-b")
            store = release_store.LocalStorage(self.env["RELEASES_DIR"])
            self.assertEqual(release_store.sync_domain(store, node_b, domain), "synced")
            with open(os.path.join(node_b, domain, "index.html"), encoding="utf-8") as fh:
                self.assertIn("Release title", fh.read())
            self.assertEqual(release_store.served_release(node_b, domain), body["release_id"])
        finally:
            shutil.rmtree(os.path.join(OUTPUT, domain), ignore_errors=True)

    def test_storage_failure_keeps_the_upload_and_reports_the_error(self):
        port = _free_port()
        workdir = tempfile.mkdtemp(prefix="test_upload_fail_")
        env = dict(os.environ, EDGE_DEV_MODE="1", DB_PATH=os.path.join(workdir, "hosting.db"),
                   EDGE_PORT=str(port), EDGE_BIND="127.0.0.1", RELEASES_ENABLED="1", STORAGE_BACKEND="ftp")
        proc = subprocess.Popen([BINARY], env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        domain = None
        try:
            deadline = time.time() + 10
            while time.time() < deadline:
                try:
                    if self._request("GET", "/healthz", port=port)[0] == 200:
                        break
                except OSError:
                    time.sleep(0.2)
            token = self._login(port=port)
            st, body = self._request("POST", "/api/sites/upload", {
                "name": "Storage Failure Site",
                "files": [{"path": "index.html", "content": "<html><body>still here</body></html>"}],
            }, token=token, port=port)
            self.assertEqual(st, 201, body)
            self.assertIn("release_error", body)
            self.assertNotIn("release_id", body)
            domain = body["site"]["domain"]
            with open(os.path.join(OUTPUT, domain, "index.html"), encoding="utf-8") as fh:
                self.assertIn("still here", fh.read())
        finally:
            if proc.poll() is None:
                proc.terminate()
                proc.wait(timeout=5)
            if domain:
                shutil.rmtree(os.path.join(OUTPUT, domain), ignore_errors=True)
            shutil.rmtree(workdir, ignore_errors=True)


if __name__ == "__main__":
    unittest.main()
