"""The e-signature button on a site's OWN host, with host routing enforced as in production (openspec: add-e-signature-providers).

The other e-signature tests run path-based (no HOST_ROUTING_ENFORCE), where /api/ is reachable from any host. In production a
site's host serves only its content, /forms/, /crm/ and the compliance pages, so the button's calls to /api/esign/... have to be
allowed on purpose; this test fails when they are not.
"""
from __future__ import annotations

import base64
import json
import os
import shutil
import tempfile
import threading
import time
import unittest
import uuid
from http.server import HTTPServer

from tests.test_crm import ADMIN, BINARY, OUTPUT, call, raw_call, start_edge, stop_edge
from tests.test_esign import PDF, TOKEN, Stub

PORT = int(os.environ.get("TEST_ESIGN_HOSTS_PORT", "18576"))
STUB_PORT = int(os.environ.get("TEST_ESIGN_HOSTS_STUB_PORT", "18577"))
BASE = "plataforma.test"
USER_HOST = f"usuario.{BASE}"
PAGE = ("<!doctype html><html lang=\"pt-BR\"><head><meta charset=\"utf-8\"><title>Site</title></head><body>"
        "<main><h1>Procuração</h1></main><footer>rodapé</footer></body></html>")


class StubOnHostsPort(Stub):
    """The ZapSign stub of the e-signature tests, on a port of its own so both suites can run together."""


class EsignOnTheSitesOwnHost(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if not os.path.isfile(BINARY):
            raise unittest.SkipTest("edge_host binary not found")
        cls.stub = HTTPServer(("127.0.0.1", STUB_PORT), StubOnHostsPort)
        threading.Thread(target=cls.stub.serve_forever, daemon=True).start()
        cls.workdir = tempfile.mkdtemp(prefix="esign-hosts-")
        cls.proc = start_edge(PORT, cls.workdir, {
            "HOST_ROUTING_ENFORCE": "true", "PLATFORM_BASE_DOMAIN": BASE,
            # dev mode and loopback are what let the edge reach the local ZapSign stub; the routing under test does not depend on them
            "ESIGN_API_BASE_ZAPSIGN": f"http://127.0.0.1:{STUB_PORT}", "IMPORT_ALLOW_LOOPBACK": "1"})
        cls.addClassCleanup(stop_edge, cls.proc)
        cls.domains = []

    @classmethod
    def tearDownClass(cls):
        cls.stub.shutdown()
        stop_edge(cls.proc)
        for d in cls.domains:
            shutil.rmtree(os.path.join(OUTPUT, d), ignore_errors=True)
        shutil.rmtree(cls.workdir, ignore_errors=True)

    # ---- helpers: every call names the host it comes from, as the proxy would forward it ----

    def on(self, host, method, path, body=None, token=None, extra=None):
        headers = {"Host": host}
        headers.update(extra or {})
        return raw_call(method, path, body=body, token=token, port=PORT, headers=headers)

    def api(self, method, path, body=None, token=None):
        status, _, text = self.on(USER_HOST, method, path, body, token)
        try:
            return status, json.loads(text)
        except ValueError:
            return status, text

    def make_site(self):
        name = "hs" + uuid.uuid4().hex[:8]
        self.assertEqual(self.api("POST", "/api/register", {"username": name, "password": "senha12345", "email": name + "@example.test",
                                                            "consent": True, "privacy_accepted": True})[0], 201)
        token = self.api("POST", "/api/login", {"username": name, "password": "senha12345"})[1]["token"]
        status, site = self.api("POST", "/api/sites/upload", {"name": "Teste " + name, "files": [{"path": "index.html", "content": PAGE}]}, token)
        self.assertEqual(status, 201, site)
        domain = site["site"]["domain"]
        self.domains.append(domain)
        host = f"{name}.{BASE}"
        status, claimed = self.api("POST", "/api/domains", {"domain": host, "site_domain": domain}, token)
        self.assertIn(status, (200, 201), claimed)
        return token, domain, host

    def configure(self, token, domain):
        self.assertEqual(self.api("PUT", f"/api/sites/{domain}/crm", {"enabled": True}, token)[0], 200)
        status, data = self.api("PUT", f"/api/sites/{domain}/crm/esign", {"provider": "zapsign", "env": "sandbox", "credentials": {"api_token": TOKEN}, "pages": ["index.html"]}, token)
        self.assertEqual(status, 200, data)
        pdf = base64.b64encode(PDF).decode()
        self.assertEqual(self.api("PUT", f"/api/sites/{domain}/crm/esign/document", {"name": "Procuração", "pdf_b64": pdf}, token)[0], 200)

    def test_the_button_calls_work_from_the_sites_host_and_the_webhook_from_the_user_host(self):
        token, domain, host = self.make_site()
        self.configure(token, domain)
        origin = {"Origin": f"https://{host}", "Referer": f"https://{host}/"}

        status, _, page = self.on(host, "GET", "/")
        self.assertEqual(status, 200)
        self.assertIn("data-esign-open", page)                                    # the button is on the site's own page
        self.assertEqual(self.on(host, "GET", "/esign.js")[0], 200)

        status, _, text = self.on(host, "GET", f"/api/esign/{domain}/token", extra=origin)
        self.assertEqual(status, 200, text)                                       # was 404 before the route was allowed on sites
        t = json.loads(text)["t"]
        body = {"t": t, "signer": {"name": "Maria Souza", "email": "maria@example.com"}, "consent": True}
        status, _, text = self.on(host, "POST", f"/api/esign/{domain}/request", body, extra={**origin, "Content-Type": "application/json"})
        self.assertEqual(status, 201, text)
        self.assertTrue(json.loads(text)["sign_url"].startswith("https://app.zapsign.example/sign/"))

        # the rest of /api/ stays closed on a site's host, and the provider webhook is not a site route either
        self.assertEqual(self.on(host, "GET", "/api/me")[0], 404)
        secret = self.api("GET", f"/api/sites/{domain}/crm/esign", token=token)[1]["webhook_path"]
        self.assertEqual(self.on(host, "POST", secret, {"token": "x"})[0], 404)
        status, _, _ = self.on(USER_HOST, "POST", secret, {"token": "nope"})
        self.assertEqual(status, 404)                                             # reaches the handler: an unknown document, not a blocked route

        # the guard is the Origin of the page, as for the /crm/ forms: another site's Origin gets the same 404
        stranger = {"Origin": f"https://outro.{BASE}", "Referer": f"https://outro.{BASE}/"}
        self.assertEqual(self.on(host, "GET", f"/api/esign/{domain}/token", extra=stranger)[0], 404)

    def test_the_gov_br_steps_work_from_the_sites_host(self):
        token, domain, host = self.make_site()
        self.assertEqual(self.api("PUT", f"/api/sites/{domain}/crm", {"enabled": True}, token)[0], 200)
        self.assertEqual(self.api("PUT", f"/api/sites/{domain}/crm/esign", {"provider": "govbr", "env": "sandbox", "credentials": {}, "pages": ["index.html"]}, token)[0], 200)
        self.assertEqual(self.api("PUT", f"/api/sites/{domain}/crm/esign/document", {"name": "Procuração", "pdf_b64": base64.b64encode(PDF).decode()}, token)[0], 200)
        origin = {"Origin": f"https://{host}", "Referer": f"https://{host}/"}
        t = json.loads(self.on(host, "GET", f"/api/esign/{domain}/token", extra=origin)[2])["t"]
        body = {"t": t, "signer": {"name": "Maria Souza", "email": "maria@example.com"}, "consent": True}
        status, _, text = self.on(host, "POST", f"/api/esign/{domain}/request", body, extra={**origin, "Content-Type": "application/json"})
        self.assertEqual(status, 201, text)
        key = json.loads(text)["embed"]["key"]
        status, _, doc = self.on(host, "GET", f"/api/esign/{domain}/document.{key}")          # a link click: no Origin
        self.assertEqual((status, doc.encode("latin-1")[:5]), (200, b"%PDF-"))


if __name__ == "__main__":
    unittest.main()
