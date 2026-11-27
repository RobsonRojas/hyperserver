"""E-signature providers, edge side (openspec: add-e-signature-providers, groups 1 and 2).

Starts its own edge (with a master key and a private database) and a ZapSign stub. Run from the repository root after
building edge-host:
    python3 -m unittest tests.test_esign
"""

from __future__ import annotations

import base64
import json
import os
import shutil as _shutil
import subprocess
import shutil
import tempfile
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer

from tests.test_crm import (ADMIN, BINARY, OUTPUT, CrmBase, call, crm_token, page_for, raw_call, start_edge, stop_edge)

PORT = int(os.environ.get("TEST_ESIGN_PORT", "18571"))
STUB_PORT = int(os.environ.get("TEST_ESIGN_STUB_PORT", "18570"))
TOKEN = "zs-LIVE-TOKEN-" + "x9y8z7"
PDF = b"%PDF-1.4\n1 0 obj<<>>endobj\n%%EOF\n"
SIGNED = b"%PDF-1.4 SIGNED-COPY-" + b"A" * 40


class Stub(BaseHTTPRequestHandler):
    """Minimal ZapSign: documents move through states set by the test."""
    docs: dict = {}
    refused_signer: set = set()
    seen_auth: list = []
    fail_create = False
    counter = 0

    def log_message(self, *a):
        pass

    def _send(self, code, obj=None, raw=None):
        body = raw if raw is not None else json.dumps(obj).encode()
        self.send_response(code)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self):
        n = int(self.headers.get("Content-Length", 0))
        json.loads(self.rfile.read(n))
        Stub.seen_auth.append(self.headers.get("Authorization"))
        if Stub.fail_create or self.headers.get("Authorization") != "Bearer " + TOKEN:
            return self._send(500, {"detail": "boom " + TOKEN})
        Stub.counter += 1
        doc = f"doc{Stub.counter}"
        Stub.docs[doc] = "pending"
        self._send(200, {"token": doc, "signers": [{"sign_url": f"https://app.zapsign.example/sign/{doc}"}]})

    def do_GET(self):
        if self.path.startswith("/files/"):
            return self._send(200, raw=SIGNED)
        doc = self.path.strip("/").split("/")[-1]
        if doc not in Stub.docs:
            return self._send(404, {})
        signers = [{"status": "refused" if doc in Stub.refused_signer else "new"}]
        self._send(200, {"status": Stub.docs[doc], "signers": signers, "signed_file": f"http://127.0.0.1:{STUB_PORT}/files/{doc}.pdf"})


CHROME = os.environ.get("CHROME_BINARY") or _shutil.which("google-chrome") or _shutil.which("chromium") or _shutil.which("chromium-browser")
NODE = _shutil.which("node")
DRIVER = os.path.join(os.path.dirname(os.path.abspath(__file__)), "esign_driver.js")


class EsignTests(CrmBase):
    port = PORT
    workdir = ""
    proc = None

    @classmethod
    def setUpClass(cls):
        if not os.path.isfile(BINARY):
            raise unittest.SkipTest(f"edge_host binary not found at {BINARY}; build it first")
        cls.stub = HTTPServer(("127.0.0.1", STUB_PORT), Stub)
        threading.Thread(target=cls.stub.serve_forever, daemon=True).start()
        cls.workdir = tempfile.mkdtemp(prefix="esign-")
        cls.log = os.path.join(cls.workdir, "edge.log")
        cls.proc = start_edge(PORT, cls.workdir, {"ESIGN_API_BASE_ZAPSIGN": f"http://127.0.0.1:{STUB_PORT}", "ESIGN_RECONCILE_SECONDS": "3", "ESIGN_SITE_HOURLY": "5", "IMPORT_ALLOW_LOOPBACK": "1"}, log_path=cls.log)
        cls.addClassCleanup(stop_edge, cls.proc)
        _, login = call("POST", "/api/login", {"username": ADMIN[0], "password": ADMIN[1]}, port=PORT)
        cls.admin = login["token"]

    @classmethod
    def tearDownClass(cls):
        cls.stub.shutdown()
        stop_edge(cls.proc)
        for domain in cls.domains:
            shutil.rmtree(os.path.join(OUTPUT, domain), ignore_errors=True)
        shutil.rmtree(cls.workdir, ignore_errors=True)

    def setUp(self):
        Stub.fail_create = False

    def site_with_record(self, provider=True):
        token, domain = self.owner_site()
        self.enable(token, domain)
        form = self.create_form(token, domain)
        page_token = crm_token(page_for(domain, port=PORT), form["id"])
        time.sleep(2.6)
        status, _, body = self.submit(domain, form["id"], self.contact(), page_token)
        self.assertEqual(status, 202, body)
        record = self.rows("SELECT id FROM crm_records WHERE site_domain = ?", (domain,))[0][0]
        if provider:
            self.configure(token, domain)
        return token, domain, record

    def rows(self, sql, args=()):
        conn = self.db()
        try:
            return conn.execute(sql, args).fetchall()
        finally:
            conn.close()

    def configure(self, token, domain, **over):
        body = {"provider": "zapsign", "env": "sandbox", "credentials": {"api_token": TOKEN}}
        body.update(over)
        return call("PUT", f"/api/sites/{domain}/crm/esign", body, token, port=PORT)

    def request(self, token, domain, record, pdf=PDF, signer=None):
        body = {"pdf_b64": base64.b64encode(pdf).decode(), "name": "Procuração",
                "signer": signer or {"name": "Maria", "email": "maria@example.com"}}
        return call("POST", f"/api/sites/{domain}/crm/records/{record}/esign", body, token, port=PORT)

    def webhook(self, domain, doc, token=None):
        if token is None:
            token = self.webhook_token(domain)
        return raw_call("POST", f"/api/esign/webhook/{domain}/{token}", raw=json.dumps({"event_type": "x", "token": doc}),
                        headers={"Content-Type": "application/json"}, port=PORT)

    def webhook_token(self, domain):
        _, cfg = call("GET", f"/api/sites/{domain}/crm/esign", token=self.owner_tokens[domain], port=PORT)
        return cfg["webhook_path"].rsplit("/", 1)[1]

    owner_tokens: dict = {}

    def mk(self, provider=True):
        token, domain, record = self.site_with_record(provider)
        self.owner_tokens[domain] = token
        return token, domain, record

    # ---- configuration (1.2, 2.1) ----

    def test_01_unknown_provider_and_missing_token_are_422(self):
        token, domain, _ = self.mk(provider=False)
        self.assertEqual(self.configure(token, domain, provider="outro")[0], 422)
        self.assertEqual(self.configure(token, domain, credentials={})[0], 422)
        self.assertEqual(self.configure(token, domain, env="prod")[0], 422)
        self.assertFalse(call("GET", f"/api/sites/{domain}/crm/esign", token=token, port=PORT)[1]["configured"])

    def test_02_config_never_returns_or_stores_the_secret_in_clear(self):
        token, domain, _ = self.mk()
        status, cfg = call("GET", f"/api/sites/{domain}/crm/esign", token=token, port=PORT)
        self.assertEqual((status, cfg["provider"], cfg["env"], cfg["has_credentials"]), (200, "zapsign", "sandbox", True))
        self.assertNotIn(TOKEN, json.dumps(cfg))
        blobs = self.rows("SELECT creds FROM esign_providers WHERE site_domain = ?", (domain,))[0][0]
        self.assertNotIn(TOKEN.encode(), blobs)
        for suffix in ("", "-wal"):
            path = os.path.join(self.workdir, "hosting_admin.sqlite") + suffix
            if os.path.exists(path):
                with open(path, "rb") as fh:
                    self.assertNotIn(TOKEN.encode(), fh.read())
        audit = self.rows("SELECT action, detail FROM crm_audit WHERE site = ?", (domain,))
        self.assertTrue(any(a == "esign_config" for a, _ in audit))
        self.assertNotIn(TOKEN, json.dumps(audit))

    def test_03_another_user_cannot_read_or_change_it(self):
        token, domain, _ = self.mk()
        other, _ = self.owner_site()
        self.assertIn(call("GET", f"/api/sites/{domain}/crm/esign", token=other, port=PORT)[0], (403, 404))
        self.assertIn(self.configure(other, domain)[0], (403, 404))
        self.assertTrue(call("GET", f"/api/sites/{domain}/crm/esign", token=token, port=PORT)[1]["configured"])

    # ---- requests (2.2) ----

    def test_04_without_a_provider_the_answer_is_409(self):
        token, domain, record = self.mk(provider=False)
        status, data = self.request(token, domain, record)
        self.assertEqual((status, data["code"]), (409, "esign_provider_missing"))

    def test_05_invalid_documents_never_reach_the_provider(self):
        token, domain, record = self.mk()
        before = Stub.counter
        self.assertEqual(self.request(token, domain, record, pdf=b"MZ not a pdf")[0], 422)
        self.assertEqual(call("POST", f"/api/sites/{domain}/crm/records/{record}/esign", {"pdf_b64": "!!!"}, token, port=PORT)[0], 422)
        self.assertEqual(self.request(token, domain, record, signer={"name": "", "email": "x"})[0], 422)
        self.assertEqual(Stub.counter, before)

    def test_06_request_returns_the_signing_link(self):
        token, domain, record = self.mk()
        status, data = self.request(token, domain, record)
        self.assertEqual(status, 201, data)
        self.assertEqual(data["state"], "pending")
        self.assertTrue(data["sign_url"].startswith("https://app.zapsign.example/sign/"))
        status, listing = call("GET", f"/api/sites/{domain}/crm/records/{record}/esign", token=token, port=PORT)
        self.assertEqual([r["state"] for r in listing["requests"]], ["pending"])
        signer_blob = self.rows("SELECT signer FROM esign_requests WHERE site_domain = ?", (domain,))[0][0]
        self.assertNotIn(b"maria@example.com", signer_blob)

    def test_07_provider_failure_is_502_and_recorded_as_error(self):
        token, domain, record = self.mk()
        Stub.fail_create = True
        status, data = self.request(token, domain, record)
        self.assertEqual((status, data["code"]), (502, "esign_provider_failed"))
        self.assertNotIn(TOKEN, json.dumps(data))
        self.assertEqual([r[0] for r in self.rows("SELECT state FROM esign_requests WHERE site_domain = ?", (domain,))], ["error"])
        self.assertNotIn(TOKEN, json.dumps(self.rows("SELECT detail FROM crm_audit WHERE site = ?", (domain,))))

    # ---- webhook and completion (2.3, 2.4) ----

    def test_08_webhook_with_a_bad_token_is_401_and_changes_nothing(self):
        token, domain, record = self.mk()
        _, data = self.request(token, domain, record)
        doc = self.rows("SELECT external_id FROM esign_requests WHERE site_domain = ?", (domain,))[0][0]
        Stub.docs[doc] = "signed"
        status, _, _ = self.webhook(domain, doc, token="0" * 32)
        self.assertEqual(status, 401)
        self.assertEqual(self.rows("SELECT state FROM esign_requests WHERE site_domain = ?", (domain,))[0][0], "pending")

    def test_09_unknown_document_is_404_and_creates_nothing(self):
        token, domain, record = self.mk()
        self.assertEqual(self.webhook(domain, "nope")[0], 404)
        self.assertEqual(self.rows("SELECT id FROM esign_requests WHERE site_domain = ?", (domain,)), [])

    def test_10_signed_event_stores_the_pdf_once_and_the_owner_can_download_it(self):
        token, domain, record = self.mk()
        self.request(token, domain, record)
        doc = self.rows("SELECT external_id FROM esign_requests WHERE site_domain = ?", (domain,))[0][0]
        self.assertEqual(self.webhook(domain, doc)[0], 200)  # still pending at the provider: nothing yet
        self.assertEqual(self.rows("SELECT id FROM crm_attachments WHERE site_domain = ?", (domain,)), [])
        Stub.docs[doc] = "signed"
        self.assertEqual(self.webhook(domain, doc)[0], 200)
        self.assertEqual(self.webhook(domain, doc)[0], 200)  # repeated event
        self.assertEqual(self.rows("SELECT state, attach_pending FROM esign_requests WHERE site_domain = ?", (domain,)), [("signed", 0)])
        atts = self.rows("SELECT id, kind, data FROM crm_attachments WHERE site_domain = ?", (domain,))
        self.assertEqual([a[1] for a in atts], ["signed"])
        self.assertNotIn(b"SIGNED-COPY", atts[0][2])
        from tests.test_crm_attachments import raw_call_bytes
        import http.client
        conn = http.client.HTTPConnection("127.0.0.1", PORT, timeout=30)
        conn.request("GET", f"/api/sites/{domain}/crm/records/{record}/files/{atts[0][0]}", headers={"Authorization": "Bearer " + token})
        response = conn.getresponse()
        status, body, headers = response.status, response.read(), {k.lower(): v for k, v in response.getheaders()}
        conn.close()
        self.assertEqual((status, body), (200, SIGNED))
        self.assertEqual(headers["content-type"], "application/octet-stream")
        audit = [a for a, in self.rows("SELECT action FROM crm_audit WHERE site = ?", (domain,))]
        self.assertEqual(audit.count("esign_signed"), 1)

    def test_11_a_final_state_never_goes_back(self):
        token, domain, record = self.mk()
        self.request(token, domain, record)
        doc = self.rows("SELECT external_id FROM esign_requests WHERE site_domain = ?", (domain,))[0][0]
        Stub.docs[doc] = "signed"
        self.webhook(domain, doc)
        Stub.docs[doc] = "pending"
        self.webhook(domain, doc)
        Stub.docs[doc] = "refused"
        self.webhook(domain, doc)
        self.assertEqual(self.rows("SELECT state FROM esign_requests WHERE site_domain = ?", (domain,))[0][0], "signed")

    def test_11b_reconciliation_catches_a_lost_webhook(self):
        token, domain, record = self.mk()
        self.request(token, domain, record)
        doc = self.rows("SELECT external_id FROM esign_requests WHERE site_domain = ?", (domain,))[0][0]
        Stub.docs[doc] = "signed"  # no webhook is sent
        done = lambda: self.rows("SELECT state, attach_pending FROM esign_requests WHERE site_domain = ?", (domain,)) == [("signed", 0)]
        deadline = time.time() + 20
        while time.time() < deadline and not done():
            time.sleep(0.5)
        self.assertTrue(done())
        time.sleep(7)  # two more reconciliation ticks (ESIGN_RECONCILE_SECONDS=3): a second collector would store the PDF again
        self.assertEqual([r[0] for r in self.rows("SELECT kind FROM crm_attachments WHERE site_domain = ?", (domain,))], ["signed"])

    # ---- adapter behaviour through the stub (replaces the unit tests of the old Python client) ----

    def test_31_adapter_sends_the_token_as_bearer_and_only_there(self):
        token, domain, record = self.mk()
        Stub.seen_auth.clear()
        self.assertEqual(self.request(token, domain, record)[0], 201)
        self.assertEqual(Stub.seen_auth, ["Bearer " + TOKEN])

    def test_32_a_refusing_signer_ends_the_request(self):
        token, domain, record = self.mk()
        self.request(token, domain, record)
        doc = self.rows("SELECT external_id FROM esign_requests WHERE site_domain = ?", (domain,))[0][0]
        Stub.refused_signer.add(doc)
        self.assertEqual(self.webhook(domain, doc)[0], 200)
        self.assertEqual(self.rows("SELECT state FROM esign_requests WHERE site_domain = ?", (domain,))[0][0], "refused")
        self.assertEqual(self.rows("SELECT id FROM crm_attachments WHERE site_domain = ?", (domain,)), [])

    def test_33_webhook_bodies_that_are_not_usable_are_refused(self):
        token, domain, record = self.mk()
        for body in ("{}", "not json", json.dumps({"token": 5}), ""):
            status, _, _ = raw_call("POST", f"/api/esign/webhook/{domain}/{self.webhook_token(domain)}", raw=body,
                                    headers={"Content-Type": "application/json"}, port=PORT)
            self.assertIn(status, (400, 404), body)  # the router itself refuses a body that is not JSON

    # ---- the site's document and the public button (4.0) ----

    def set_document(self, token, domain, pdf=PDF, name="Procuração"):
        return call("PUT", f"/api/sites/{domain}/crm/esign/document", {"name": name, "pdf_b64": base64.b64encode(pdf).decode()}, token, port=PORT)

    def visitor(self, domain, method, action, body=None):
        headers = {"Content-Type": "application/json", "Origin": f"http://{domain}", "Referer": f"http://{domain}/site/{domain}/index.html"}
        status, _, text = raw_call(method, f"/api/esign/{domain}/{action}", raw=json.dumps(body) if body is not None else None, headers=headers, port=PORT)
        try:
            return status, json.loads(text)
        except ValueError:
            return status, text

    def click(self, domain, **over):
        status, data = self.visitor(domain, "GET", "token")
        self.assertEqual(status, 200, data)
        body = {"t": data["t"], "signer": {"name": "Visitante", "email": "v@example.com"}, "consent": True}
        body.update(over)
        return self.visitor(domain, "POST", "request", body)

    def test_15_document_is_sealed_and_only_metadata_comes_back(self):
        token, domain, _ = self.mk()
        self.assertEqual(self.set_document(token, domain, pdf=b"%PDF-1.4 SECRET-DOC-" + b"Z" * 30)[0], 200)
        status, meta = call("GET", f"/api/sites/{domain}/crm/esign/document", token=token, port=PORT)
        self.assertEqual((status, meta["configured"], meta["name"]), (200, True, "Procuração"))
        blob = self.rows("SELECT data FROM esign_documents WHERE site_domain = ?", (domain,))[0][0]
        self.assertNotIn(b"SECRET-DOC", blob)
        self.assertEqual(self.set_document(token, domain, pdf=b"MZ not pdf")[0], 422)
        self.assertEqual(call("DELETE", f"/api/sites/{domain}/crm/esign/document", token=token, port=PORT)[1]["configured"], False)

    def test_16_button_without_provider_or_document_is_409(self):
        token, domain, _ = self.mk(provider=False)
        self.assertEqual(self.visitor(domain, "GET", "token")[1]["code"], "esign_provider_missing")
        self.configure(token, domain)
        self.assertEqual(self.visitor(domain, "GET", "token")[1]["code"], "esign_document_missing")

    def test_17_visitor_click_creates_a_record_and_a_request(self):
        token, domain, _ = self.mk()
        self.set_document(token, domain)
        status, data = self.click(domain)
        self.assertEqual(status, 201, data)
        self.assertEqual(set(data), {"sign_url", "state"})
        rows = self.rows("SELECT r.id, e.state FROM esign_requests e JOIN crm_records r ON r.id = e.record_id AND r.site_domain = e.site_domain"
                         " WHERE e.site_domain = ? AND r.form_id = 'esign'", (domain,))
        self.assertEqual([r[1] for r in rows], ["pending"])
        status, rec = call("GET", f"/api/sites/{domain}/crm/records/{rows[0][0]}", token=token, port=PORT)
        self.assertEqual(status, 200, rec)
        self.assertIn("Visitante", json.dumps(rec))

    def test_18_token_is_single_use_and_forged_tokens_fail(self):
        token, domain, _ = self.mk()
        self.set_document(token, domain)
        _, t = self.visitor(domain, "GET", "token")
        body = {"t": t["t"], "signer": {"name": "A", "email": "a@x.com"}, "consent": True}
        self.assertEqual(self.visitor(domain, "POST", "request", body)[0], 201)
        status, data = self.visitor(domain, "POST", "request", body)
        self.assertEqual((status, data["code"]), (409, "esign_token_used"))
        forged = dict(body, t=t["t"][:-4] + "0000")
        self.assertEqual(self.visitor(domain, "POST", "request", forged)[0], 403)
        self.assertEqual(self.visitor(domain, "POST", "request", dict(body, t="1.x.y"))[0], 403)

    def test_19_consent_and_signer_are_required_and_nothing_is_stored_without_them(self):
        token, domain, _ = self.mk()
        self.set_document(token, domain)
        before = Stub.counter
        self.assertEqual(self.click(domain, consent=False)[0], 422)
        self.assertEqual(self.click(domain, signer={"name": "", "email": "x"})[0], 422)
        self.assertEqual(Stub.counter, before)
        self.assertEqual(self.rows("SELECT id FROM esign_requests WHERE site_domain = ?", (domain,)), [])

    def test_20_other_origin_is_refused_and_the_hourly_cap_holds(self):
        token, domain, _ = self.mk()
        self.set_document(token, domain)
        status, _, _ = raw_call("GET", f"/api/esign/{domain}/token", headers={"Origin": "http://evil.example", "Referer": "http://evil.example/"}, port=PORT)
        self.assertEqual(status, 404)
        codes = [self.click(domain)[0] for _ in range(7)]
        self.assertEqual(codes[:5], [201] * 5)
        self.assertEqual(codes[5:], [429, 429])

    def test_21_provider_failure_hides_details_from_the_visitor(self):
        token, domain, _ = self.mk()
        self.set_document(token, domain)
        Stub.fail_create = True
        status, data = self.click(domain)
        self.assertEqual((status, data["code"]), (502, "esign_unavailable"))
        self.assertNotIn(TOKEN, json.dumps(data))

    def test_23_published_page_has_the_button_and_follows_the_state(self):
        token, domain, _ = self.mk(provider=False)
        self.assertNotIn("data-esign-button", page_for(domain, port=PORT))
        self.configure(token, domain, pages=["index.html"])
        page = page_for(domain, port=PORT)
        self.assertIn("data-esign-unavailable", page)  # provider but no document yet
        self.assertNotIn("zapsign", page.lower())
        self.set_document(token, domain)
        page = page_for(domain, port=PORT)
        self.assertIn("data-esign-open", page)
        self.assertIn('src="esign.js"', page)
        self.assertEqual(raw_call("GET", f"/site/{domain}/esign.js", port=PORT)[0], 200)
        call("DELETE", f"/api/sites/{domain}/crm/esign", token=token, port=PORT)
        self.assertIn("data-esign-unavailable", page_for(domain, port=PORT))

    def test_24_invalid_pages_are_422(self):
        token, domain, _ = self.mk(provider=False)
        for bad in ([], ["../x.html"], ["a.txt"], "index.html", [1]):
            self.assertEqual(self.configure(token, domain, pages=bad)[0], 422)

    def test_22_document_survives_a_key_rotation(self):
        token, domain, _ = self.mk()
        self.set_document(token, domain)
        self.assertEqual(call("POST", f"/api/admin/crm/sites/{domain}/rotate-key", token=self.admin, port=PORT)[0], 200)
        self.assertEqual(self.click(domain)[0], 201)

    # ---- the button in a real browser (4.3) ----

    def drive(self, domain, scenario):
        if not CHROME or not NODE:
            self.skipTest("Chrome and Node are needed to drive the button")
        result = subprocess.run([NODE, DRIVER, CHROME, f"http://127.0.0.1:{PORT}/site/{domain}/index.html", json.dumps(scenario)],
                                capture_output=True, text=True, timeout=90)
        self.assertEqual(result.returncode, 0, result.stderr[-1500:])
        out = json.loads(result.stdout.strip().splitlines()[-1])
        self.assertEqual(out["errors"], [], "the page raised errors in the browser")
        return out

    def ready_site(self):
        token, domain, _ = self.mk()
        self.configure(token, domain, pages=["index.html"])
        self.set_document(token, domain)
        return token, domain

    def test_25_browser_click_opens_the_signer(self):
        token, domain = self.ready_site()
        out = self.drive(domain, {"name": "Maria Souza", "email": "maria@example.com", "expect": "open"})
        self.assertEqual(out["steps"]["form_hidden_at_start"], True)
        self.assertEqual((out["steps"]["form_visible_after_click"], out["steps"]["expanded"]), (True, "true"))
        self.assertEqual(out["api"], ["GET /token", "POST /request"])
        self.assertEqual(len(out["opened"]), 1)
        self.assertTrue(out["opened"][0].startswith("https://app.zapsign.example/sign/"))
        self.assertEqual(len(self.rows("SELECT id FROM esign_requests WHERE site_domain = ?", (domain,))), 1)

    def test_26_browser_double_submit_creates_one_request(self):
        token, domain = self.ready_site()
        out = self.drive(domain, {"name": "Maria", "email": "m@example.com", "expect": "open", "double_click": True})
        self.assertEqual(out["api"].count("POST /request"), 1)
        self.assertEqual(len(self.rows("SELECT id FROM esign_requests WHERE site_domain = ?", (domain,))), 1)

    def test_27_browser_failure_shows_a_message_and_allows_retry(self):
        token, domain = self.ready_site()
        Stub.fail_create = True
        out = self.drive(domain, {"name": "Maria", "email": "m@example.com", "expect": "message"})
        self.assertIn("não está disponível", out["steps"]["message"])
        self.assertNotIn(TOKEN, out["steps"]["message"])
        self.assertTrue(out["steps"]["submit_enabled_again"])
        self.assertEqual(out["opened"], [])

    def test_28_browser_missing_consent_sends_nothing(self):
        token, domain = self.ready_site()
        out = self.drive(domain, {"name": "Maria", "email": "m@example.com", "consent": False, "expect": "message"})
        self.assertIn("Aceite", out["steps"]["message"])
        self.assertEqual(out["api"], [])

    def test_29_browser_unavailable_button_is_disabled(self):
        token, domain, _ = self.mk(provider=False)
        self.configure(token, domain, pages=["index.html"])  # provider but no document
        out = self.drive(domain, {})
        self.assertEqual((out["steps"]["has_button"], out["steps"]["unavailable"]), (False, True))

    def test_30_the_secret_never_reaches_the_edge_log(self):
        token, domain, record = self.mk()
        self.set_document(token, domain)
        Stub.fail_create = True
        self.request(token, domain, record)         # a failing provider call: the path that prints the most
        self.click(domain)
        Stub.fail_create = False
        self.request(token, domain, record)
        time.sleep(0.5)
        with open(self.log, "rb") as fh:
            logged = fh.read()
        self.assertGreater(len(logged), 0)
        self.assertNotIn(TOKEN.encode(), logged)

    # ---- keys and deletion (1.2, 2.6) ----

    def test_12_credentials_survive_a_key_rotation(self):
        token, domain, record = self.mk()
        status, _ = call("POST", f"/api/admin/crm/sites/{domain}/rotate-key", token=self.admin, port=PORT)
        self.assertEqual(status, 200)
        status, data = self.request(token, domain, record)
        self.assertEqual(status, 201, data)

    def test_13_deleting_the_record_removes_its_requests(self):
        token, domain, record = self.mk()
        self.request(token, domain, record)
        status, _ = call("DELETE", f"/api/sites/{domain}/crm/records/{record}", token=token, port=PORT)
        self.assertIn(status, (200, 204))
        self.assertEqual(self.rows("SELECT id FROM esign_requests WHERE site_domain = ?", (domain,)), [])

    def test_14_erasing_the_site_data_removes_the_provider_and_requests(self):
        token, domain, record = self.mk()
        self.request(token, domain, record)
        self.set_document(token, domain)
        status, _ = call("DELETE", f"/api/sites/{domain}/crm/data", {"confirm": domain}, token, port=PORT)
        self.assertEqual(status, 200)
        self.assertEqual(self.rows("SELECT site_domain FROM esign_providers WHERE site_domain = ?", (domain,)), [])
        self.assertEqual(self.rows("SELECT id FROM esign_requests WHERE site_domain = ?", (domain,)), [])
        self.assertEqual(self.rows("SELECT site_domain FROM esign_documents WHERE site_domain = ?", (domain,)), [])


if __name__ == "__main__":
    unittest.main()
