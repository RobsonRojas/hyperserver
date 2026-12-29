"""E-signature providers, edge side (openspec: add-e-signature-providers, groups 1 and 2).

Starts its own edge (with a master key and a private database) and a ZapSign stub. Run from the repository root after
building edge-host:
    python3 -m unittest tests.test_esign
"""

from __future__ import annotations

import base64
import http.client
import io
import json
import os
import re
import shutil as _shutil
import subprocess
import shutil
import tempfile
import socketserver
import threading
import time
import unittest
import uuid
import urllib.request
import zipfile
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
    last_body: dict = {}
    fail_create = False
    counter = 0
    webhooks: list = []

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
        raw_body = self.rfile.read(n)
        if self.path.endswith("/user/company/webhook/"):
            if self.headers.get("Authorization") != "Bearer " + TOKEN:
                return self._send(403, {"detail": "no"})
            Stub.webhooks.append(json.loads(raw_body))
            return self._send(200, {"id": len(Stub.webhooks)})
        Stub.last_body = json.loads(raw_body)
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


class FakeSmtp(socketserver.ThreadingTCPServer):
    """Takes every message and keeps it, so a test can read what an automation e-mailed."""
    allow_reuse_address = True
    daemon_threads = True
    mails: list = []

    class Handler(socketserver.StreamRequestHandler):
        def handle(self):
            w = lambda t: self.wfile.write((t + "\r\n").encode())
            w("220 fake")
            mail = {"to": [], "data": ""}
            while True:
                line = self.rfile.readline().decode(errors="replace")
                if not line:
                    return
                cmd = line[:4].upper()
                if cmd in ("EHLO", "HELO"):
                    w("250 fake")
                elif cmd == "MAIL":
                    w("250 ok")
                elif cmd == "RCPT":
                    mail["to"].append(line.split(":", 1)[1].strip().strip("<>"))
                    w("250 ok")
                elif cmd == "DATA":
                    w("354 go")
                    chunks = []
                    while True:
                        row = self.rfile.readline().decode(errors="replace")
                        if row in (".\r\n", ".\n", ""):
                            break
                        chunks.append(row)
                    import email
                    from email import policy
                    parsed = email.message_from_string("".join(chunks), policy=policy.default)
                    body = parsed.get_body(preferencelist=("plain",))
                    mail["data"] = "Subject: " + str(parsed["Subject"]) + "\n" + (body.get_content() if body else "")
                    FakeSmtp.mails.append(dict(mail))
                    mail = {"to": [], "data": ""}
                    w("250 queued")
                elif cmd == "QUIT":
                    w("221 bye")
                    return
                else:
                    w("250 ok")


class Receiver(BaseHTTPRequestHandler):
    """The owner's address for the 'next step' call: keeps what it gets and answers with the status the test chose."""
    calls: list = []
    statuses: list = []

    def log_message(self, *a):
        pass

    def do_POST(self):
        n = int(self.headers.get("Content-Length", 0))
        Receiver.calls.append({"body": self.rfile.read(n), "sig": self.headers.get("X-Signature", "")})
        code = Receiver.statuses.pop(0) if Receiver.statuses else 200
        self.send_response(code)
        self.send_header("Content-Length", "0")
        self.end_headers()


CLICK_TOKEN = "ck-LIVE-TOKEN-" + "q1w2e3"
CLICK_STUB_PORT = int(os.environ.get("TEST_ESIGN_CLICK_STUB_PORT", "18572"))
UID = "00000000-0000-4000-8000-%012d"


class ClickStub(BaseHTTPRequestHandler):
    """Minimal Clicksign API v3 (JSON:API): envelopes, documents, signers, requirements, activation."""
    calls: list = []          # (method, path) in order
    bodies: list = []
    headers_seen: list = []
    envelopes: dict = {}      # id -> {"status", "signed", "document"}
    fail_on = ""              # path suffix that answers 500
    counter = 0

    def log_message(self, *a):
        pass

    def _send(self, code, obj=None, raw=None):
        body = raw if raw is not None else (json.dumps(obj).encode() if obj is not None else b"")
        self.send_response(code)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _body(self):
        n = int(self.headers.get("Content-Length", 0))
        return json.loads(self.rfile.read(n)) if n else None

    def _record(self, body):
        ClickStub.calls.append((self.command, self.path))
        ClickStub.bodies.append(body)
        ClickStub.headers_seen.append({k.lower(): v for k, v in self.headers.items()})

    def _new_id(self):
        ClickStub.counter += 1
        return UID % ClickStub.counter

    def _route(self):
        body = self._body()
        self._record(body)
        if self.headers.get("Authorization") != CLICK_TOKEN:
            return self._send(401, {"errors": [{"detail": "bad token " + CLICK_TOKEN}]})
        parts = self.path.removeprefix("/api/v3").strip("/").split("/")   # envelopes[/id[/documents[/id]|signers|requirements]]
        if ClickStub.fail_on and self.path.endswith(ClickStub.fail_on) and self.command != "DELETE":
            return self._send(500, {"errors": [{"detail": "boom"}]})
        if self.command == "POST" and parts == ["envelopes"]:
            eid = self._new_id()
            ClickStub.envelopes[eid] = {"status": "draft", "signed": False, "document": None}
            return self._send(201, {"data": {"id": eid, "type": "envelopes"}})
        if len(parts) >= 2 and parts[1] in ClickStub.envelopes:
            env = ClickStub.envelopes[parts[1]]
            if self.command == "POST" and parts[2:] == ["documents"]:
                env["document"] = self._new_id()
                return self._send(201, {"data": {"id": env["document"], "type": "documents"}})
            if self.command == "POST" and parts[2:] == ["signers"]:
                return self._send(201, {"data": {"id": self._new_id(), "type": "signers"}})
            if self.command == "POST" and parts[2:] == ["requirements"]:
                return self._send(201, {"data": {"id": self._new_id(), "type": "requirements"}})
            if self.command == "PATCH" and len(parts) == 2:
                env["status"] = "running"
                return self._send(200, {"data": {"id": parts[1], "type": "envelopes", "attributes": {"status": "running"}}})
            if self.command == "DELETE" and len(parts) == 2:
                ClickStub.envelopes.pop(parts[1], None)
                return self._send(204)
            if self.command == "GET" and len(parts) == 2:
                return self._send(200, {"data": {"id": parts[1], "type": "envelopes", "attributes": {"status": env["status"]}}})
            if self.command == "GET" and len(parts) == 4 and parts[2] == "documents" and parts[3] == env["document"]:
                files = {"original": f"http://127.0.0.1:{CLICK_STUB_PORT}/files/original"}
                if env["signed"]:
                    files["signed"] = f"http://127.0.0.1:{CLICK_STUB_PORT}/files/signed.pdf"
                return self._send(200, {"data": {"id": parts[3], "type": "documents", "links": {"files": files}}})
        self._send(404, {"errors": [{"detail": "not found"}]})

    do_POST = do_PATCH = do_DELETE = _route

    def do_GET(self):
        if self.path.startswith("/files/"):
            return self._send(200, raw=SIGNED)
        self._route()


D4_TOKEN = "d4-LIVE-TOKEN-" + "k7j6h5"
D4_CRYPT = "d4-CRYPT-" + "m3n2b1"
D4_SAFE = "9f08bf18-bf4b-410f-9701-c286e5b1cad1"
D4_STUB_PORT = int(os.environ.get("TEST_ESIGN_D4_STUB_PORT", "18573"))


class D4Stub(BaseHTTPRequestHandler):
    """Minimal D4Sign API v1: upload to a safe, createlist, sendtosigner, status, download. Credentials ride in the query string."""
    calls: list = []       # (method, path without query)
    queries: list = []
    bodies: list = []
    docs: dict = {}        # uuid -> statusId
    fail_on = ""
    counter = 0

    def log_message(self, *a):
        pass

    def _send(self, code, obj=None, raw=None):
        body = raw if raw is not None else json.dumps(obj).encode()
        self.send_response(code)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _route(self):
        from urllib.parse import parse_qs, urlsplit
        parts = urlsplit(self.path)
        q = {k: v[0] for k, v in parse_qs(parts.query).items()}
        n = int(self.headers.get("Content-Length", 0))
        body = json.loads(self.rfile.read(n)) if n else None
        if parts.path.startswith("/files/"):
            return self._send(200, raw=SIGNED)
        D4Stub.calls.append((self.command, parts.path))
        D4Stub.queries.append(q)
        D4Stub.bodies.append(body)
        if q.get("tokenAPI") != D4_TOKEN or q.get("cryptKey") != D4_CRYPT:
            return self._send(401, {"message": "bad credentials " + D4_TOKEN})
        if D4Stub.fail_on and parts.path.endswith(D4Stub.fail_on) and not parts.path.endswith("/cancel"):
            return self._send(500, {"message": "boom"})
        seg = parts.path.removeprefix("/api/v1").strip("/").split("/")   # documents/<uuid>[/action]
        if self.command == "POST" and len(seg) == 3 and seg[0] == "documents" and seg[1] == D4_SAFE and seg[2] == "uploadbinary":
            D4Stub.counter += 1
            uuid = "d4d4d4d4-0000-4000-8000-%012d" % D4Stub.counter
            D4Stub.docs[uuid] = "1"
            return self._send(200, {"uuid": uuid})
        if len(seg) >= 2 and seg[0] == "documents" and seg[1] in D4Stub.docs:
            uuid, action = seg[1], seg[2] if len(seg) > 2 else ""
            if self.command == "POST" and action == "createlist":
                D4Stub.docs[uuid] = "2"
                return self._send(200, [{"key_signer": "NwYu=", "email": body["signers"][0]["email"], "status": "created"}])
            if self.command == "POST" and action == "sendtosigner":
                D4Stub.docs[uuid] = "3"
                return self._send(200, {})
            if self.command == "POST" and action == "cancel":
                D4Stub.docs[uuid] = "6"
                return self._send(200, {"statusId": "6"})
            if self.command == "GET" and not action:
                return self._send(200, [{"uuidDoc": uuid, "statusId": D4Stub.docs[uuid], "statusName": "x"}])
            if self.command == "POST" and action == "download":
                if D4Stub.docs[uuid] != "4":
                    return self._send(400, {"message": "not finalized"})
                return self._send(200, {"url": f"http://127.0.0.1:{D4_STUB_PORT}/files/{uuid}.pdf", "name": "documento.pdf"})
        self._send(404, {"message": "not found"})

    do_GET = do_POST = _route


AU_TOKEN = "au-LIVE-TOKEN-" + "z9x8c7"
AU_STUB_PORT = int(os.environ.get("TEST_ESIGN_AU_STUB_PORT", "18574"))


class AuStub(BaseHTTPRequestHandler):
    """Minimal Autentique GraphQL v2: createDocument (multipart upload), createLinkToSignature, document, deleteDocument."""
    requests: list = []        # {"query", "variables", "file", "auth"} per call
    docs: dict = {}            # id -> {"signed", "rejected", "public_id"}
    graphql_errors = False
    link_in_create = False     # True: createDocument answers the signing link itself
    link_fails = False
    counter = 0

    def log_message(self, *a):
        pass

    def _send(self, code, obj=None, raw=None):
        body = raw if raw is not None else json.dumps(obj).encode()
        self.send_response(code)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if self.path.startswith("/files/"):
            return self._send(200, raw=SIGNED)
        self._send(404, {})

    def do_POST(self):
        import email
        n = int(self.headers.get("Content-Length", 0))
        raw = self.rfile.read(n)
        ctype = self.headers.get("Content-Type", "")
        file_bytes = None
        if ctype.startswith("multipart/form-data"):
            msg = email.message_from_bytes(("Content-Type: " + ctype + "\r\n\r\n").encode() + raw)
            parts = {p.get_param("name", header="content-disposition"): p.get_payload(decode=True) for p in msg.get_payload()}
            operations = json.loads(parts["operations"])
            file_bytes = parts.get("file")
            mapping = json.loads(parts["map"])
        else:
            operations, mapping = json.loads(raw), None
        AuStub.requests.append({"query": operations["query"], "variables": operations.get("variables"), "file": file_bytes, "map": mapping,
                                "auth": self.headers.get("Authorization"), "ctype": ctype})
        if self.headers.get("Authorization") != "Bearer " + AU_TOKEN:
            return self._send(401, {"errors": [{"message": "bad token " + AU_TOKEN}]})
        if AuStub.graphql_errors:
            return self._send(200, {"errors": [{"message": "Something " + AU_TOKEN}], "data": None})
        q = operations["query"]
        if "createDocument" in q:
            AuStub.counter += 1
            did, sid = f"audoc{AuStub.counter}", f"ausig{AuStub.counter}"
            AuStub.docs[did] = {"signed": False, "rejected": False, "public_id": sid}
            link = {"short_link": f"https://assina.ae/{sid}"} if AuStub.link_in_create else None
            return self._send(200, {"data": {"createDocument": {"id": did, "signatures": [{"public_id": sid, "link": link}]}}})
        if "createLinkToSignature" in q:
            if AuStub.link_fails:
                return self._send(200, {"errors": [{"message": "no"}], "data": {"createLinkToSignature": None}})
            sid = q.split('public_id: "')[1].split('"')[0]
            return self._send(200, {"data": {"createLinkToSignature": {"short_link": f"https://assina.ae/{sid}"}}})
        if "deleteDocument" in q:
            did = q.split('id: "')[1].split('"')[0]
            AuStub.docs.pop(did, None)
            return self._send(200, {"data": {"deleteDocument": True}})
        if "document(id:" in q:
            did = q.split('document(id: "')[1].split('"')[0]
            doc = AuStub.docs.get(did)
            if doc is None:
                return self._send(200, {"data": {"document": None}})
            if "files" in q:
                return self._send(200, {"data": {"document": {"files": {"signed": f"http://127.0.0.1:{AU_STUB_PORT}/files/{did}.pdf" if doc["signed"] else None}}}})
            ev = {"created_at": "2026-01-01T00:00:00Z"}
            sig = {"public_id": doc["public_id"], "signed": ev if doc["signed"] else None, "rejected": ev if doc["rejected"] else None}
            return self._send(200, {"data": {"document": {"id": did, "signatures": [sig]}}})
        self._send(200, {"errors": [{"message": "unknown operation"}], "data": None})


DS_TOKEN = "ds-LIVE-TOKEN-" + "p4o3i2"
DS_STUB_PORT = int(os.environ.get("TEST_ESIGN_DS_STUB_PORT", "18575"))
SMTP_FAKE_PORT = int(os.environ.get("TEST_ESIGN_SMTP_PORT", "18578"))
RECEIVER_PORT = int(os.environ.get("TEST_ESIGN_RECEIVER_PORT", "18579"))
DS_INTEGRATION = "11111111-1111-4111-8111-111111111111"
DS_USER = "22222222-2222-4222-8222-222222222222"
DS_ACCOUNT = "33333333-3333-4333-8333-333333333333"


def _make_rsa_pair():
    import tempfile as _t
    d = _t.mkdtemp(prefix="ds-key-")
    priv, pub = os.path.join(d, "k.pem"), os.path.join(d, "k.pub")
    subprocess.run(["openssl", "genrsa", "-out", priv, "2048"], check=True, capture_output=True)
    subprocess.run(["openssl", "rsa", "-in", priv, "-pubout", "-out", pub], check=True, capture_output=True)
    with open(priv) as fh:
        pem = fh.read()
    return pem, pub


DS_PRIVATE_PEM, DS_PUBLIC_PATH = _make_rsa_pair()


def _b64url_decode(text):
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


class DsStub(BaseHTTPRequestHandler):
    """Minimal DocuSign: OAuth (JWT grant, signature verified with the public key), userinfo, envelopes, recipient view."""
    jwts: list = []            # decoded {"header", "claims", "valid"} per token request
    token_posts = 0
    calls: list = []           # (method, path after the account)
    bodies: list = []
    envelopes: dict = {}       # id -> status
    consent_missing = False
    evil_base = False
    reject_next_api_with_401 = False
    fail_view = False
    lenient = False            # accept any signature (the test uses a key pair the stub does not know)
    counter = 0

    def log_message(self, *a):
        pass

    def _send(self, code, obj=None, raw=None, ctype="application/json"):
        body = raw if raw is not None else json.dumps(obj).encode()
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _verify(self, assertion):
        head, claims, sig = assertion.split(".")
        # openssl reads the data and the signature from files, written next to the key
        data_path = DS_PUBLIC_PATH + ".data"
        with open(data_path, "wb") as fh:
            fh.write(f"{head}.{claims}".encode())
        sig_path = DS_PUBLIC_PATH + ".sig"
        with open(sig_path, "wb") as fh:
            fh.write(_b64url_decode(sig))
        ok = subprocess.run(["openssl", "dgst", "-sha256", "-verify", DS_PUBLIC_PATH, "-signature", sig_path, data_path], capture_output=True)
        return ok.returncode == 0, json.loads(_b64url_decode(head)), json.loads(_b64url_decode(claims))

    def _route(self):
        from urllib.parse import parse_qs
        n = int(self.headers.get("Content-Length", 0))
        raw = self.rfile.read(n) if n else b""
        path = self.path.split("?")[0]
        if self.command == "POST" and path == "/oauth/token":
            DsStub.token_posts += 1
            form = {k: v[0] for k, v in parse_qs(raw.decode()).items()}
            valid, header, claims = self._verify(form["assertion"])
            DsStub.jwts.append({"header": header, "claims": claims, "valid": valid, "grant": form.get("grant_type")})
            if DsStub.consent_missing:
                return self._send(400, {"error": "consent_required"})
            if not valid and not DsStub.lenient:
                return self._send(400, {"error": "invalid_grant"})
            return self._send(200, {"access_token": DS_TOKEN, "token_type": "Bearer", "expires_in": 3600})
        if path == "/oauth/userinfo":
            if self.headers.get("Authorization") != "Bearer " + DS_TOKEN:
                return self._send(401, {})
            base = "https://evil.example.com" if DsStub.evil_base else f"http://127.0.0.1:{DS_STUB_PORT}"
            return self._send(200, {"sub": DS_USER, "accounts": [{"account_id": "99999999-9999-4999-8999-999999999999", "is_default": False, "base_uri": base},
                                                                   {"account_id": DS_ACCOUNT, "is_default": True, "base_uri": base}]})
        prefix = f"/restapi/v2.1/accounts/{DS_ACCOUNT}"
        if not path.startswith(prefix):
            return self._send(404, {})
        rest = path[len(prefix):]
        body = json.loads(raw) if raw and self.headers.get("Content-Type", "").startswith("application/json") else None
        DsStub.calls.append((self.command, rest))
        DsStub.bodies.append(body)
        if DsStub.reject_next_api_with_401 or self.headers.get("Authorization") != "Bearer " + DS_TOKEN:
            DsStub.reject_next_api_with_401 = False
            return self._send(401, {"errorCode": "AUTHORIZATION_INVALID_TOKEN"})
        seg = rest.strip("/").split("/")     # envelopes[/id[/views/recipient|documents/combined|documents/certificate]]
        if self.command == "POST" and seg == ["envelopes"]:
            DsStub.counter += 1
            eid = "dddddddd-0000-4000-8000-%012d" % DsStub.counter
            DsStub.envelopes[eid] = "sent"
            return self._send(201, {"envelopeId": eid, "status": "sent"})
        if len(seg) >= 2 and seg[0] == "envelopes" and seg[1] in DsStub.envelopes:
            eid, tail = seg[1], seg[2:]
            if self.command == "POST" and tail == ["views", "recipient"]:
                if DsStub.fail_view:
                    return self._send(400, {"errorCode": "UNKNOWN"})
                return self._send(201, {"url": f"https://demo.docusign.net/Signing/MTRedeem/v1/{eid}?slt=token"})
            if self.command == "GET" and not tail:
                return self._send(200, {"envelopeId": eid, "status": DsStub.envelopes[eid]})
            if self.command == "PUT" and not tail:
                DsStub.envelopes[eid] = body.get("status", DsStub.envelopes[eid])
                return self._send(200, {"envelopeId": eid})
            if self.command == "GET" and tail == ["documents", "combined"]:
                return self._send(200, raw=SIGNED, ctype="application/pdf")
            if self.command == "GET" and tail == ["documents", "certificate"]:
                return self._send(200, raw=b"%PDF-1.4 CERTIFICATE-OF-COMPLETION", ctype="application/pdf")
        self._send(404, {})

    do_GET = do_POST = do_PUT = _route



def make_signed_pdf(original, contents_hex="30820abc12345def"):
    """`original` plus an incremental update that carries a signature dictionary (structure only; not a real signature)."""
    pre = original + b"7 0 obj<</Type/Sig/Filter/Adobe.PPKLite/SubFilter/ETSI.CAdES.detached/ByteRange "
    gap = ("<" + contents_hex + ">").encode()
    mid_len = len(b"[0 0000000000 0000000000 0000000000]/Contents ")
    a = len(pre) + mid_len
    c = a + len(gap)
    tail = b">>endobj\ntrailer<<>>\n%%EOF\n"
    total = c + len(tail)
    rng = b"[0 %010d %010d %010d]" % (a, c, total - c)
    return pre + rng + b"/Contents " + gap + tail


CHROME = os.environ.get("CHROME_BINARY") or _shutil.which("google-chrome") or _shutil.which("chromium") or _shutil.which("chromium-browser")
NODE = _shutil.which("node")
DRIVER = os.path.join(os.path.dirname(os.path.abspath(__file__)), "esign_driver.js")


VISION_PORT = int(os.environ.get("TEST_ESIGN_VISION_PORT", "18580"))


class FakeVision(BaseHTTPRequestHandler):
    """The AI provider that reads documents: answers with the fields in `fields` (the shape of an Anthropic tool call) and remembers what it was sent."""
    fields: dict = {}
    status = 200
    seen: list = []

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers.get("Content-Length", "0"))))
        FakeVision.seen.append(body)
        payload = json.dumps({"error": "SEGREDO-DO-PROVEDOR"} if FakeVision.status != 200 else
                             {"content": [{"type": "tool_use", "id": "t1", "name": "report_fields", "input": FakeVision.fields}],
                              "usage": {"input_tokens": 1200, "output_tokens": 150}}).encode()
        self.send_response(FakeVision.status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    def log_message(self, *args):
        pass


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
        cls.click_stub = HTTPServer(("127.0.0.1", CLICK_STUB_PORT), ClickStub)
        threading.Thread(target=cls.click_stub.serve_forever, daemon=True).start()
        cls.d4_stub = HTTPServer(("127.0.0.1", D4_STUB_PORT), D4Stub)
        threading.Thread(target=cls.d4_stub.serve_forever, daemon=True).start()
        cls.au_stub = HTTPServer(("127.0.0.1", AU_STUB_PORT), AuStub)
        threading.Thread(target=cls.au_stub.serve_forever, daemon=True).start()
        cls.ds_stub = HTTPServer(("127.0.0.1", DS_STUB_PORT), DsStub)
        threading.Thread(target=cls.ds_stub.serve_forever, daemon=True).start()
        cls.smtp = FakeSmtp(("127.0.0.1", SMTP_FAKE_PORT), FakeSmtp.Handler)
        threading.Thread(target=cls.smtp.serve_forever, daemon=True).start()
        cls.receiver = HTTPServer(("127.0.0.1", RECEIVER_PORT), Receiver)
        threading.Thread(target=cls.receiver.serve_forever, daemon=True).start()
        cls.vision = HTTPServer(("127.0.0.1", VISION_PORT), FakeVision)
        threading.Thread(target=cls.vision.serve_forever, daemon=True).start()
        cls.workdir = tempfile.mkdtemp(prefix="esign-")
        cls.budget_file = os.path.join(cls.workdir, "llm_budget.json")
        cls.log = os.path.join(cls.workdir, "edge.log")
        cls.proc = start_edge(PORT, cls.workdir, {"ESIGN_API_BASE_ZAPSIGN": f"http://127.0.0.1:{STUB_PORT}", "ESIGN_API_BASE_CLICKSIGN": f"http://127.0.0.1:{CLICK_STUB_PORT}/api/v3", "ESIGN_API_BASE_D4SIGN": f"http://127.0.0.1:{D4_STUB_PORT}/api/v1", "ESIGN_API_BASE_AUTENTIQUE": f"http://127.0.0.1:{AU_STUB_PORT}/v2/graphql", "ESIGN_API_BASE_DOCUSIGN": f"http://127.0.0.1:{DS_STUB_PORT}", "ESIGN_RECONCILE_SECONDS": "3", "LEAD_RETENTION_INTERVAL_SECONDS": "3600", "ESIGN_SITE_HOURLY": "5", "CRM_SITE_STORAGE_BYTES": "9000000", "SMTP_HOST": "127.0.0.1", "SMTP_PORT": str(SMTP_FAKE_PORT), "SMTP_TLS": "none", "SMTP_FROM_EMAIL": "assinaturas@example.test", "EDGE_PUBLIC_HOST": "plataforma.example.test", "IMPORT_ALLOW_LOOPBACK": "1", "LLM_ENABLED": "true", "LLM_PROVIDER_PRIMARY": "anthropic", "ANTHROPIC_API_KEY": "test-key", "GOOGLE_AI_API_KEY": "", "LLM_ANTHROPIC_BASE_URL": f"http://127.0.0.1:{VISION_PORT}", "LLM_USAGE_LOG_PATH": os.path.join(cls.workdir, "llm_usage.jsonl"), "LLM_BUDGET_STATE_PATH": cls.budget_file, "LLM_MONTHLY_BUDGET_USD": "50", "ESIGN_READ_HOURLY": "6"}, log_path=cls.log)
        cls.addClassCleanup(stop_edge, cls.proc)
        _, login = call("POST", "/api/login", {"username": ADMIN[0], "password": ADMIN[1]}, port=PORT)
        cls.admin = login["token"]

    @classmethod
    def tearDownClass(cls):
        cls.stub.shutdown()
        cls.click_stub.shutdown()
        cls.d4_stub.shutdown()
        cls.au_stub.shutdown()
        cls.ds_stub.shutdown()
        cls.smtp.shutdown()
        cls.receiver.shutdown()
        cls.vision.shutdown()
        stop_edge(cls.proc)
        for domain in cls.domains:
            shutil.rmtree(os.path.join(OUTPUT, domain), ignore_errors=True)
        shutil.rmtree(cls.workdir, ignore_errors=True)

    def setUp(self):
        Stub.fail_create = False
        ClickStub.fail_on = ""
        ClickStub.calls.clear(); ClickStub.bodies.clear(); ClickStub.headers_seen.clear()
        D4Stub.fail_on = ""
        D4Stub.calls.clear(); D4Stub.queries.clear(); D4Stub.bodies.clear()
        DsStub.jwts.clear(); DsStub.calls.clear(); DsStub.bodies.clear(); DsStub.token_posts = 0
        DsStub.consent_missing = DsStub.evil_base = DsStub.reject_next_api_with_401 = DsStub.fail_view = DsStub.lenient = False
        AuStub.requests.clear()
        AuStub.graphql_errors = AuStub.link_in_create = AuStub.link_fails = False
        FakeVision.fields, FakeVision.status = {}, 200
        FakeVision.seen.clear()
        if os.path.exists(self.budget_file):
            os.unlink(self.budget_file)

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

    def test_09_unknown_document_is_ignored_and_creates_nothing(self):
        token, domain, record = self.mk()
        self.assertEqual(self.webhook(domain, "nope")[0], 200)  # ZapSign repeats anything that is not 200, so a delivery that is not ours is acknowledged and ignored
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

    def test_30b_zapsign_documents_can_be_refused_by_the_signer(self):
        token, domain, record = self.mk()
        self.assertEqual(self.request(token, domain, record)[0], 201)
        self.assertIs(Stub.last_body.get("allow_refuse_signature"), True)

    def test_32b_a_document_the_provider_marks_recusado_ends_the_request(self):
        """The real sandbox answers status "recusado" (the signer stays "link-opened") after a refusal."""
        token, domain, record = self.mk()
        self.request(token, domain, record)
        doc = self.rows("SELECT external_id FROM esign_requests WHERE site_domain = ?", (domain,))[0][0]
        Stub.docs[doc] = "recusado"
        self.assertEqual(self.webhook(domain, doc)[0], 200)
        self.assertEqual(self.rows("SELECT state FROM esign_requests WHERE site_domain = ?", (domain,))[0][0], "refused")
        self.assertEqual(self.rows("SELECT id FROM crm_attachments WHERE site_domain = ?", (domain,)), [])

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
            self.assertIn(status, (200, 400, 404), body)  # not JSON: refused by the router; JSON without a usable document: acknowledged and ignored
            self.assertEqual(self.rows("SELECT id FROM esign_requests WHERE site_domain = ?", (domain,)), [])

    def test_33b_every_webhook_delivery_is_recorded_without_its_body_or_token(self):
        token, domain, record = self.mk()
        self.request(token, domain, record)
        doc = self.rows("SELECT external_id FROM esign_requests WHERE site_domain = ?", (domain,))[0][0]
        hook = self.webhook_token(domain)
        self.assertEqual(self.webhook(domain, doc, token="0" * 32)[0], 401)
        self.assertEqual(self.webhook(domain, "nope")[0], 200)
        Stub.docs[doc] = "signed"
        self.assertEqual(self.webhook(domain, doc)[0], 200)
        self.assertEqual(self.webhook(domain, doc)[0], 200)  # a repeated delivery changes nothing
        results = [r[0] for r in self.rows("SELECT detail FROM crm_audit WHERE site = ? AND action = 'esign_webhook' ORDER BY id", (domain,))]
        self.assertEqual([x.split("result=")[1] for x in results], ["denied", "unknown_document", "accepted", "ignored"])
        stats = self.rows("SELECT last_result, total_count FROM esign_webhook_stats WHERE site_domain = ?", (domain,))
        self.assertEqual(stats, [("ignored", 4)])
        dump = json.dumps(self.rows("SELECT detail FROM crm_audit WHERE site = ?", (domain,))) + json.dumps(stats)
        self.assertNotIn(hook, dump)
        self.assertNotIn(doc, dump)

    def test_33c_a_flood_of_bad_deliveries_is_counted_not_audited_one_by_one(self):
        token, domain, record = self.mk()
        for _ in range(40):
            self.webhook(domain, "x", token="0" * 32)
        audited = self.rows("SELECT COUNT(*) FROM crm_audit WHERE site = ? AND action = 'esign_webhook'", (domain,))[0][0]
        self.assertLessEqual(audited, 20)
        self.assertEqual(self.rows("SELECT total_count FROM esign_webhook_stats WHERE site_domain = ?", (domain,))[0][0], 40)

    def test_33d_a_late_pending_notice_does_not_undo_a_signature_and_a_refusal_is_final(self):
        token, domain, record = self.mk()
        self.request(token, domain, record)
        doc = self.rows("SELECT external_id FROM esign_requests WHERE site_domain = ?", (domain,))[0][0]
        Stub.docs[doc] = "signed"
        self.assertEqual(self.webhook(domain, doc)[0], 200)
        Stub.docs[doc] = "pending"  # a stale answer from the provider, as a late or out-of-order notice would find
        self.assertEqual(self.webhook(domain, doc)[0], 200)
        self.assertEqual(self.rows("SELECT state FROM esign_requests WHERE site_domain = ?", (domain,))[0][0], "signed")
        token2, domain2, record2 = self.mk()
        self.request(token2, domain2, record2)
        doc2 = self.rows("SELECT external_id FROM esign_requests WHERE site_domain = ?", (domain2,))[0][0]
        Stub.docs[doc2] = "refused"
        self.assertEqual(self.webhook(domain2, doc2)[0], 200)
        self.assertEqual(self.rows("SELECT state, attach_pending FROM esign_requests WHERE site_domain = ?", (domain2,))[0], ("refused", 0))
        self.assertEqual(self.rows("SELECT id FROM crm_attachments WHERE site_domain = ?", (domain2,)), [])  # nothing is collected for a refusal
        Stub.docs[doc2] = "signed"
        self.assertEqual(self.webhook(domain2, doc2)[0], 200)
        self.assertEqual(self.rows("SELECT state FROM esign_requests WHERE site_domain = ?", (domain2,))[0][0], "refused")

    def test_33e_the_panel_sees_the_last_delivery_and_a_missing_webhook_warning(self):
        token, domain, record = self.mk()
        _, cfg = call("GET", f"/api/sites/{domain}/crm/esign", token=token, port=PORT)
        self.assertEqual(cfg["webhook"]["total"], 0)
        self.assertIsNone(cfg["webhook"]["last_epoch"])
        self.assertTrue(cfg["can_register_webhook"])
        self.request(token, domain, record)
        conn = self.db()
        conn.execute("UPDATE esign_requests SET created_epoch = created_epoch - 7200 WHERE site_domain = ?", (domain,))
        conn.commit(); conn.close()
        _, cfg = call("GET", f"/api/sites/{domain}/crm/esign", token=token, port=PORT)
        self.assertEqual(cfg["webhook"]["stale_pending"], 1)  # an hour old, no delivery ever: the webhook is probably not registered
        doc = self.rows("SELECT external_id FROM esign_requests WHERE site_domain = ?", (domain,))[0][0]
        self.webhook(domain, doc)
        _, cfg = call("GET", f"/api/sites/{domain}/crm/esign", token=token, port=PORT)
        self.assertEqual((cfg["webhook"]["total"], cfg["webhook"]["last_result"]), (1, "ignored"))

    def test_33f_the_webhook_can_be_registered_at_zapsign_only_with_this_sites_address(self):
        token, domain, record = self.mk()
        hook = self.webhook_token(domain)
        path = f"/api/esign/webhook/{domain}/{hook}"
        Stub.webhooks.clear()
        for bad in ("http://x.example" + path, "https://x.example/other", "https://x.example" + path + "?a=1", "", "https://x.example/api/esign/webhook/other/" + hook):
            status, _ = call("POST", f"/api/sites/{domain}/crm/esign/webhook", {"url": bad}, token, port=PORT)
            self.assertEqual(status, 422, bad)
        self.assertEqual(Stub.webhooks, [])
        status, data = call("POST", f"/api/sites/{domain}/crm/esign/webhook", {"url": "https://x.example" + path}, token, port=PORT)
        self.assertEqual(status, 200, data)
        self.assertEqual(Stub.webhooks, [{"url": "https://x.example" + path, "type": ""}])
        audit = self.rows("SELECT outcome, detail FROM crm_audit WHERE site = ? AND action = 'esign_webhook_register'", (domain,))
        self.assertEqual(audit, [("ok", "provider=zapsign")])
        self.assertNotIn(hook, json.dumps(audit))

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

    # ---- Clicksign (embedded widget; webhook only) ----

    def click_site(self):
        token, domain, record = self.mk(provider=False)
        self.configure(token, domain, provider="clicksign", credentials={"api_token": CLICK_TOKEN}, pages=["index.html"])
        self.set_document(token, domain)
        return token, domain, record

    def click_request(self, token, domain, record, name="Maria Souza"):
        status, data = self.request(token, domain, record, signer={"name": name, "email": "maria@example.com"})
        return status, data

    def click_webhook(self, domain, document_id, token=None):
        token = token or self.webhook_token(domain)
        body = json.dumps({"event": {"name": "document_closed", "occurred_at": "2026-01-01T00:00:00.000-03:00"}, "document": {"key": document_id}})
        return raw_call("POST", f"/api/esign/webhook/{domain}/{token}", raw=body, headers={"Content-Type": "application/json"}, port=PORT)

    def click_ids(self, domain):
        external = self.rows("SELECT external_id FROM esign_requests WHERE site_domain = ?", (domain,))[0][0]
        document, envelope = external.split(".")
        return envelope, document

    def test_40_clicksign_builds_the_envelope_in_order_and_answers_with_the_widget_data(self):
        token, domain, record = self.click_site()
        status, data = self.click_request(token, domain, record)
        self.assertEqual(status, 201, data)
        self.assertEqual(data["sign_url"], "")
        self.assertEqual(data["embed"]["provider"], "clicksign")
        self.assertEqual(data["embed"]["endpoint"], "https://sandbox.clicksign.com")
        self.assertRegex(data["embed"]["signer_id"], r"^[0-9a-f-]{36}$")
        sequence = [(m, p.removeprefix("/api/v3").split("/")[-1] if m != "PATCH" else "envelope") for m, p in ClickStub.calls]
        self.assertEqual(sequence, [("POST", "envelopes"), ("POST", "documents"), ("POST", "signers"), ("POST", "requirements"),
                                    ("POST", "requirements"), ("PATCH", "envelope")])
        # the token goes raw (no Bearer) and the bodies are JSON:API
        self.assertTrue(all(h.get("authorization") == CLICK_TOKEN for h in ClickStub.headers_seen))
        self.assertTrue(all(h.get("content-type") == "application/vnd.api+json" for h in ClickStub.headers_seen))
        document = ClickStub.bodies[1]["data"]["attributes"]
        self.assertTrue(document["content_base64"].startswith("data:application/pdf;base64,"))
        signer = ClickStub.bodies[2]["data"]["attributes"]
        self.assertEqual(signer["communicate_events"]["signature_request"], "none")   # no e-mail with a link: it signs in the page
        self.assertIs(signer["has_documentation"], False)
        reqs = [b["data"]["attributes"] for b in ClickStub.bodies[3:5]]
        self.assertEqual(reqs, [{"action": "agree", "role": "sign"}, {"action": "provide_evidence", "auth": "embedded_signature"}])
        self.assertEqual(ClickStub.bodies[5]["data"]["attributes"], {"status": "running"})
        envelope, document_id = self.click_ids(domain)
        self.assertEqual(self.rows("SELECT state FROM esign_requests WHERE site_domain = ?", (domain,))[0][0], "pending")

    def test_41_clicksign_signed_envelope_stores_the_pdf_once(self):
        token, domain, record = self.click_site()
        self.assertEqual(self.click_request(token, domain, record)[0], 201)
        envelope, document = self.click_ids(domain)
        ClickStub.envelopes[envelope].update(status="closed", signed=True)
        self.assertEqual(self.click_webhook(domain, document)[0], 200)
        self.assertEqual(self.click_webhook(domain, document)[0], 200)          # a repeated event adds nothing
        self.assertEqual(self.rows("SELECT state, attach_pending FROM esign_requests WHERE site_domain = ?", (domain,)), [("signed", 0)])
        self.assertEqual([r[0] for r in self.rows("SELECT kind FROM crm_attachments WHERE site_domain = ?", (domain,))], ["signed"])

    def test_42_clicksign_closed_without_a_signed_file_stays_pending(self):
        token, domain, record = self.click_site()
        self.click_request(token, domain, record)
        envelope, document = self.click_ids(domain)
        ClickStub.envelopes[envelope].update(status="closed", signed=False)   # e.g. closed at its deadline with no signature
        self.assertEqual(self.click_webhook(domain, document)[0], 200)
        self.assertEqual(self.rows("SELECT state FROM esign_requests WHERE site_domain = ?", (domain,))[0][0], "pending")
        self.assertEqual(self.rows("SELECT id FROM crm_attachments WHERE site_domain = ?", (domain,)), [])

    def test_43_clicksign_canceled_envelope_is_refused(self):
        token, domain, record = self.click_site()
        self.click_request(token, domain, record)
        envelope, document = self.click_ids(domain)
        ClickStub.envelopes[envelope]["status"] = "canceled"
        self.assertEqual(self.click_webhook(domain, document)[0], 200)
        self.assertEqual(self.rows("SELECT state FROM esign_requests WHERE site_domain = ?", (domain,))[0][0], "refused")

    def test_44_clicksign_webhook_needs_the_site_secret_and_a_known_document(self):
        token, domain, record = self.click_site()
        self.click_request(token, domain, record)
        envelope, document = self.click_ids(domain)
        self.assertEqual(self.click_webhook(domain, document, token="0" * 64)[0], 401)
        self.assertEqual(self.click_webhook(domain, "99999999-9999-4999-8999-999999999999")[0], 404)
        self.assertIn(self.click_webhook(domain, "x%_y")[0], (400, 404))       # not a uuid: never a LIKE wildcard

    def test_45_clicksign_pending_requests_are_never_polled(self):
        token, domain, record = self.click_site()
        self.click_request(token, domain, record)
        envelope, _ = self.click_ids(domain)
        ClickStub.envelopes[envelope].update(status="closed", signed=True)    # it IS finished at the provider...
        ClickStub.calls.clear()
        time.sleep(8)                                                           # ...but reconcile (every 3 s here) must not ask
        self.assertEqual([c for c in ClickStub.calls if c[0] == "GET" and envelope in c[1]], [])
        self.assertEqual(self.rows("SELECT state FROM esign_requests WHERE site_domain = ?", (domain,))[0][0], "pending")

    def test_46_clicksign_failure_midway_removes_the_draft_and_hides_details(self):
        token, domain, record = self.click_site()
        ClickStub.fail_on = "/requirements"
        status, data = self.click_request(token, domain, record)
        self.assertEqual(status, 502)
        self.assertNotIn(CLICK_TOKEN, json.dumps(data))
        self.assertTrue([c for c in ClickStub.calls if c[0] == "DELETE"], "the draft envelope must be removed")
        self.assertTrue(all(v["status"] != "draft" for v in ClickStub.envelopes.values()))
        self.assertEqual(self.rows("SELECT state FROM esign_requests WHERE site_domain = ?", (domain,))[0][0], "error")

    def test_47_clicksign_wrong_token_is_a_provider_failure_not_a_leak(self):
        token, domain, record = self.mk(provider=False)
        self.configure(token, domain, provider="clicksign", credentials={"api_token": "wrong-token"})
        status, data = self.click_request(token, domain, record)
        self.assertEqual(status, 502)
        self.assertNotIn("wrong-token", json.dumps(data))

    def test_48_browser_clicksign_mounts_the_embedded_widget(self):
        token, domain, record = self.click_site()
        out = self.drive(domain, {"name": "Maria Souza", "email": "maria@example.com", "expect": "embed"})
        cs = out["steps"]["widget"]
        self.assertRegex(cs["id"], r"^[0-9a-f-]{36}$")
        self.assertEqual((cs["endpoint"], cs["mounted"]), ("https://sandbox.clicksign.com", "esign-embed"))
        self.assertEqual((out["steps"]["form_hidden"], out["steps"]["embed_visible"]), (True, True))
        self.assertEqual(out["steps"]["after_signed"], "Assinatura concluída. Obrigado!")
        self.assertEqual(out["opened"], [])
        self.assertEqual(len(self.rows("SELECT id FROM esign_requests WHERE site_domain = ?", (domain,))), 1)
        page = urllib.request.urlopen(f"http://127.0.0.1:{PORT}/site/{domain}/index.html").read().decode()
        self.assertNotIn("clicksign", page.lower())     # the page names no provider: the script comes from esign.js on demand

    def test_49_the_site_policy_allows_the_widget_hosts_only(self):
        token, domain, _ = self.click_site()
        conn = http.client.HTTPConnection("127.0.0.1", PORT)
        conn.request("GET", f"/site/{domain}/index.html")
        resp = conn.getresponse()
        policy = resp.getheader("Content-Security-Policy") or resp.getheader("Content-Security-Policy-Report-Only") or ""
        self.assertIn("https://cdn-public-library.clicksign.com", policy.split("script-src")[1].split(";")[0])
        self.assertIn("https://sandbox.clicksign.com", policy.split("frame-src")[1].split(";")[0])
        self.assertNotIn("clicksign", policy.split("connect-src")[1].split(";")[0] if "connect-src" in policy else "")

    # ---- D4Sign (embed iframe; credentials in the query string; form-data webhook) ----

    D4_CREDS = {"api_token": D4_TOKEN, "crypt_key": D4_CRYPT, "safe_uuid": D4_SAFE}

    def d4_site(self):
        token, domain, record = self.mk(provider=False)
        self.configure(token, domain, provider="d4sign", credentials=dict(self.D4_CREDS), pages=["index.html"])
        self.set_document(token, domain)
        return token, domain, record

    def d4_doc(self, domain):
        return self.rows("SELECT external_id FROM esign_requests WHERE site_domain = ?", (domain,))[0][0]

    def d4_hook(self, domain, uuid, kind="urlencoded"):
        token = self.webhook_token(domain)
        if kind == "urlencoded":
            return raw_call("POST", f"/api/esign/webhook/{domain}/{token}", raw=f"uuid={uuid}&type_post=1&message=Finished+document",
                            headers={"Content-Type": "application/x-www-form-urlencoded"}, port=PORT)
        b = "----d4boundary"
        body = "".join(f'--{b}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n' for k, v in (("uuid", uuid), ("type_post", "1"))) + f"--{b}--\r\n"
        return raw_call("POST", f"/api/esign/webhook/{domain}/{token}", raw=body, headers={"Content-Type": f"multipart/form-data; boundary={b}"}, port=PORT)

    def test_50_d4sign_uploads_registers_the_signer_and_answers_with_the_embed_data(self):
        token, domain, record = self.d4_site()
        status, data = self.request(token, domain, record, signer={"name": "Maria Souza", "email": "maria@example.com"})
        self.assertEqual(status, 201, data)
        uuid = self.d4_doc(domain)
        self.assertEqual(data["sign_url"], "")
        self.assertEqual(data["embed"], {"provider": "d4sign", "host": "https://sandbox.d4sign.com.br", "document": uuid})
        self.assertEqual([(m, p.removeprefix("/api/v1").split("/")[-1]) for m, p in D4Stub.calls],
                         [("POST", "uploadbinary"), ("POST", "createlist"), ("POST", "sendtosigner")])
        self.assertTrue(all(q == {"tokenAPI": D4_TOKEN, "cryptKey": D4_CRYPT} for q in D4Stub.queries))
        upload = D4Stub.bodies[0]
        self.assertEqual((upload["mime_type"], base64.b64decode(upload["base64_binary_file"])), ("application/pdf", base64.b64decode(base64.b64encode(PDF))))
        signer = D4Stub.bodies[1]["signers"][0]
        self.assertEqual((signer["email"], signer["act"], signer["embed_methodauth"], signer["skipemail"]), ("maria@example.com", "1", "email", "1"))
        self.assertEqual(D4Stub.bodies[2]["skip_email"], "1")    # the visitor signs in the page: no e-mail with a link
        self.assertEqual(self.rows("SELECT state FROM esign_requests WHERE site_domain = ?", (domain,))[0][0], "pending")

    def test_51_d4sign_settings_need_the_safe_and_nothing_unknown(self):
        token, domain, _ = self.mk(provider=False)
        self.assertEqual(self.configure(token, domain, provider="d4sign", credentials={"api_token": D4_TOKEN})[0], 422)
        self.assertEqual(self.configure(token, domain, provider="d4sign", credentials={"api_token": D4_TOKEN, "safe_uuid": "not-a-uuid"})[0], 422)
        self.assertEqual(self.configure(token, domain, provider="d4sign", credentials={"api_token": D4_TOKEN, "safe_uuid": D4_SAFE, "other": "x"})[0], 422)
        self.assertEqual(self.configure(token, domain, provider="d4sign", credentials={"api_token": D4_TOKEN, "safe_uuid": D4_SAFE})[0], 200)  # cryptKey is optional
        cfg = call("GET", f"/api/sites/{domain}/crm/esign", token=token, port=PORT)[1]
        self.assertNotIn(D4_TOKEN, json.dumps(cfg))

    def test_52_d4sign_form_webhook_finalizes_and_stores_the_pdf_once(self):
        token, domain, record = self.d4_site()
        self.assertEqual(self.request(token, domain, record)[0], 201)
        uuid = self.d4_doc(domain)
        D4Stub.docs[uuid] = "4"
        self.assertEqual(self.d4_hook(domain, uuid)[0], 200)
        self.assertEqual(self.d4_hook(domain, uuid)[0], 200)
        self.assertEqual(self.rows("SELECT state, attach_pending FROM esign_requests WHERE site_domain = ?", (domain,)), [("signed", 0)])
        self.assertEqual([r[0] for r in self.rows("SELECT kind FROM crm_attachments WHERE site_domain = ?", (domain,))], ["signed"])

    def test_53_d4sign_multipart_webhook_is_understood_too(self):
        token, domain, record = self.d4_site()
        self.request(token, domain, record)
        uuid = self.d4_doc(domain)
        D4Stub.docs[uuid] = "6"
        self.assertEqual(self.d4_hook(domain, uuid, kind="multipart")[0], 200)
        self.assertEqual(self.rows("SELECT state FROM esign_requests WHERE site_domain = ?", (domain,))[0][0], "refused")

    def test_54_d4sign_webhook_needs_the_secret_and_a_known_document(self):
        token, domain, record = self.d4_site()
        self.request(token, domain, record)
        self.assertEqual(raw_call("POST", f"/api/esign/webhook/{domain}/{'0' * 64}", raw=f"uuid={self.d4_doc(domain)}", headers={"Content-Type": "application/x-www-form-urlencoded"}, port=PORT)[0], 401)
        self.assertEqual(self.d4_hook(domain, "99999999-9999-4999-8999-999999999999")[0], 404)
        self.assertEqual(raw_call("POST", f"/api/esign/webhook/{domain}/{self.webhook_token(domain)}", raw="garbage", headers={"Content-Type": "multipart/form-data; boundary=x"}, port=PORT)[0], 400)

    def test_55_d4sign_pending_requests_are_reconciled_without_a_webhook(self):
        token, domain, record = self.d4_site()
        self.request(token, domain, record)
        D4Stub.docs[self.d4_doc(domain)] = "4"      # finished at the provider, no webhook sent
        deadline = time.time() + 60   # five requests are asked about per round, so a long suite needs a few rounds
        while time.time() < deadline and self.rows("SELECT state, attach_pending FROM esign_requests WHERE site_domain = ?", (domain,)) != [("signed", 0)]:
            time.sleep(0.5)
        self.assertEqual(self.rows("SELECT state, attach_pending FROM esign_requests WHERE site_domain = ?", (domain,)), [("signed", 0)])

    def test_56_d4sign_failure_after_the_upload_cancels_the_document_and_hides_details(self):
        token, domain, record = self.d4_site()
        D4Stub.fail_on = "/createlist"
        status, data = self.request(token, domain, record)
        self.assertEqual(status, 502)
        self.assertNotIn(D4_TOKEN, json.dumps(data))
        self.assertTrue([c for c in D4Stub.calls if c[1].endswith("/cancel")], "the uploaded document must be canceled")
        self.assertEqual(self.rows("SELECT state FROM esign_requests WHERE site_domain = ?", (domain,))[0][0], "error")

    def test_57_d4sign_credentials_in_the_query_never_reach_the_edge_log(self):
        token, domain, record = self.d4_site()
        self.request(token, domain, record)                        # ok path
        D4Stub.fail_on = "/sendtosigner"
        self.request(token, domain, record)                        # failing path: the one that prints the most
        time.sleep(0.5)
        with open(self.log, "rb") as fh:
            logged = fh.read()
        self.assertNotIn(D4_TOKEN.encode(), logged)
        self.assertNotIn(D4_CRYPT.encode(), logged)

    def test_58_browser_d4sign_frames_the_signing_page_and_hears_signed(self):
        token, domain, record = self.d4_site()
        out = self.drive(domain, {"name": "Maria Souza", "email": "maria@example.com", "expect": "d4"})
        uuid = self.d4_doc(domain)
        self.assertEqual(out["steps"]["iframe_src"], f"https://sandbox.d4sign.com.br/embed/viewblob/{uuid}?email=maria%40example.com&display_name=Maria%20Souza")
        self.assertEqual((out["steps"]["form_hidden"], out["steps"]["embed_visible"]), (True, True))
        self.assertEqual(out["steps"]["message"], "Assinatura concluída. Obrigado!")
        self.assertEqual(out["opened"], [])

    def test_59_the_site_policy_frames_d4sign_hosts_only(self):
        token, domain, _ = self.d4_site()
        conn = http.client.HTTPConnection("127.0.0.1", PORT)
        conn.request("GET", f"/site/{domain}/index.html")
        resp = conn.getresponse()
        policy = resp.getheader("Content-Security-Policy") or resp.getheader("Content-Security-Policy-Report-Only") or ""
        frames = policy.split("frame-src")[1].split(";")[0]
        self.assertIn("https://secure.d4sign.com.br", frames)
        self.assertIn("https://sandbox.d4sign.com.br", frames)
        self.assertNotIn("d4sign", policy.split("script-src")[1].split(";")[0])

    # ---- Autentique (GraphQL; signing link; state from the signatures; panel webhook) ----

    def au_site(self, env="sandbox"):
        token, domain, record = self.mk(provider=False)
        self.configure(token, domain, provider="autentique", env=env, credentials={"api_token": AU_TOKEN}, pages=["index.html"])
        self.set_document(token, domain)
        return token, domain, record

    @staticmethod
    def au_mutations():
        """What the edge sent to create the document; the reconciliation's status queries of older requests are not counted."""
        return [r for r in AuStub.requests if r["query"].lstrip().startswith("mutation")]

    def au_doc(self, domain):
        return self.rows("SELECT external_id FROM esign_requests WHERE site_domain = ?", (domain,))[0][0]

    def au_hook(self, domain, doc_id, kind="document.finished"):
        data = {"object": "document", "id": doc_id} if kind.startswith("document.") else {"object": "signature", "public_id": "s", "document": doc_id}
        body = json.dumps({"id": "wh", "object": "webhook", "event": {"id": "e", "type": kind, "data": data}})
        return raw_call("POST", f"/api/esign/webhook/{domain}/{self.webhook_token(domain)}", raw=body, headers={"Content-Type": "application/json"}, port=PORT)

    def test_60_autentique_uploads_the_pdf_in_a_multipart_graphql_call_and_returns_the_link(self):
        token, domain, record = self.au_site()
        status, data = self.request(token, domain, record, signer={"name": "Maria Souza", "email": "maria@example.com"})
        self.assertEqual(status, 201, data)
        doc = self.au_doc(domain)
        self.assertRegex(data["sign_url"], r"^https://assina\.ae/ausig\d+$")
        self.assertNotIn("embed", data)
        first = self.au_mutations()[0]
        self.assertEqual(first["auth"], "Bearer " + AU_TOKEN)
        self.assertTrue(first["ctype"].startswith("multipart/form-data; boundary="))
        self.assertEqual(first["file"], PDF)                                  # the exact bytes the owner uploaded
        self.assertEqual(first["map"], {"file": ["variables.file"]})
        self.assertIn("sandbox: true", first["query"])                         # the sandbox environment
        self.assertEqual(first["variables"]["signers"], [{"email": "maria@example.com", "action": "SIGN"}])
        self.assertIsNone(first["variables"]["file"])
        # the answer carried no link, so the signature link was asked for
        self.assertEqual(len(self.au_mutations()), 2)
        self.assertIn("createLinkToSignature", self.au_mutations()[1]["query"])
        self.assertEqual(self.rows("SELECT state FROM esign_requests WHERE site_domain = ?", (domain,))[0][0], "pending")

    def test_61_autentique_production_does_not_use_the_sandbox_argument(self):
        token, domain, record = self.au_site(env="production")
        self.assertEqual(self.request(token, domain, record)[0], 201)
        self.assertNotIn("sandbox", self.au_mutations()[0]["query"])

    def test_62_autentique_uses_the_link_of_the_create_answer_when_it_has_one(self):
        token, domain, record = self.au_site()
        AuStub.link_in_create = True
        AuStub.link_fails = True            # asking for a link would fail: it must not be asked
        status, data = self.request(token, domain, record)
        self.assertEqual(status, 201, data)
        self.assertRegex(data["sign_url"], r"^https://assina\.ae/ausig\d+$")
        self.assertEqual(len(self.au_mutations()), 1)

    def test_63_autentique_graphql_errors_in_a_200_are_a_failure_that_hides_details(self):
        token, domain, record = self.au_site()
        AuStub.graphql_errors = True
        status, data = self.request(token, domain, record)
        self.assertEqual(status, 502)
        self.assertNotIn(AU_TOKEN, json.dumps(data))
        self.assertEqual(self.rows("SELECT state FROM esign_requests WHERE site_domain = ?", (domain,))[0][0], "error")

    def test_64_autentique_without_any_link_removes_the_document(self):
        token, domain, record = self.au_site()
        AuStub.link_fails = True
        status, data = self.request(token, domain, record)
        self.assertEqual(status, 502)
        self.assertTrue([r for r in AuStub.requests if "deleteDocument" in r["query"]], "the document must be removed")
        self.assertEqual(AuStub.docs.keys() & {r["query"].split('id: "')[1].split('"')[0] for r in AuStub.requests if "deleteDocument" in r["query"]}, set())

    def test_65_autentique_finished_webhook_stores_the_pdf_once(self):
        token, domain, record = self.au_site()
        self.request(token, domain, record)
        doc = self.au_doc(domain)
        AuStub.docs[doc]["signed"] = True
        self.assertEqual(self.au_hook(domain, doc)[0], 200)
        self.assertEqual(self.au_hook(domain, doc)[0], 200)
        self.assertEqual(self.rows("SELECT state, attach_pending FROM esign_requests WHERE site_domain = ?", (domain,)), [("signed", 0)])
        self.assertEqual([r[0] for r in self.rows("SELECT kind FROM crm_attachments WHERE site_domain = ?", (domain,))], ["signed"])

    def test_66_autentique_signature_events_name_the_document_in_data_document(self):
        token, domain, record = self.au_site()
        self.request(token, domain, record)
        doc = self.au_doc(domain)
        AuStub.docs[doc]["rejected"] = True
        self.assertEqual(self.au_hook(domain, doc, kind="signature.rejected")[0], 200)
        self.assertEqual(self.rows("SELECT state FROM esign_requests WHERE site_domain = ?", (domain,))[0][0], "refused")

    def test_67_autentique_an_unsigned_document_stays_pending_on_any_event(self):
        token, domain, record = self.au_site()
        self.request(token, domain, record)
        doc = self.au_doc(domain)
        self.assertEqual(self.au_hook(domain, doc, kind="signature.viewed")[0], 200)
        self.assertEqual(self.rows("SELECT state FROM esign_requests WHERE site_domain = ?", (domain,))[0][0], "pending")

    def test_68_autentique_webhook_needs_the_secret_and_a_safe_known_document(self):
        token, domain, record = self.au_site()
        self.request(token, domain, record)
        body = json.dumps({"event": {"type": "document.finished", "data": {"object": "document", "id": self.au_doc(domain)}}})
        self.assertEqual(raw_call("POST", f"/api/esign/webhook/{domain}/{'0' * 64}", raw=body, headers={"Content-Type": "application/json"}, port=PORT)[0], 401)
        self.assertEqual(self.au_hook(domain, "nodoc")[0], 404)
        self.assertEqual(self.au_hook(domain, 'a"b){x}')[0], 404)        # never reaches a GraphQL text
        self.assertFalse([r for r in AuStub.requests if 'a"b' in r["query"]])

    def test_69_autentique_pending_requests_are_reconciled_without_a_webhook(self):
        token, domain, record = self.au_site()
        self.request(token, domain, record)
        AuStub.docs[self.au_doc(domain)]["signed"] = True
        deadline = time.time() + 60
        while time.time() < deadline and self.rows("SELECT state, attach_pending FROM esign_requests WHERE site_domain = ?", (domain,)) != [("signed", 0)]:
            time.sleep(0.5)
        self.assertEqual(self.rows("SELECT state, attach_pending FROM esign_requests WHERE site_domain = ?", (domain,)), [("signed", 0)])

    def test_70_autentique_the_token_never_reaches_the_edge_log(self):
        token, domain, record = self.au_site()
        self.request(token, domain, record)
        AuStub.graphql_errors = True
        self.request(token, domain, record)
        time.sleep(0.5)
        with open(self.log, "rb") as fh:
            self.assertNotIn(AU_TOKEN.encode(), fh.read())

    def test_71_browser_autentique_opens_the_signing_link(self):
        token, domain, record = self.au_site()
        out = self.drive(domain, {"name": "Maria Souza", "email": "maria@example.com", "expect": "open"})
        self.assertEqual(out["api"], ["GET /token", "POST /request"])
        self.assertEqual(len(out["opened"]), 1)
        self.assertRegex(out["opened"][0], r"^https://assina\.ae/ausig\d+$")

    # ---- DocuSign (JWT grant per owner; recipient view at the moment of the click; Connect JSON webhook) ----

    def ds_creds(self, **over):
        c = {"integration_key": DS_INTEGRATION, "user_id": DS_USER, "private_key": DS_PRIVATE_PEM}
        c.update(over)
        return c

    @staticmethod
    def ds_logins(integration):
        """Token exchanges made with this integration key. The reconciliation of pending requests left by other tests logs in
        in the background with their own keys, so the global counter cannot be used."""
        return len([j for j in DsStub.jwts if j["claims"]["iss"] == integration])

    def ds_site(self):
        token, domain, record = self.mk(provider=False)
        status = self.configure(token, domain, provider="docusign", credentials=self.ds_creds(), pages=["index.html"])
        self.assertEqual(status[0], 200, status)
        self.set_document(token, domain)
        return token, domain, record

    def ds_envelope(self, domain):
        return self.rows("SELECT external_id FROM esign_requests WHERE site_domain = ?", (domain,))[0][0]

    def ds_hook(self, domain, envelope, event="envelope-completed"):
        body = json.dumps({"event": event, "apiVersion": "v2.1", "data": {"accountId": DS_ACCOUNT, "envelopeId": envelope}})
        return raw_call("POST", f"/api/esign/webhook/{domain}/{self.webhook_token(domain)}", raw=body, headers={"Content-Type": "application/json"}, port=PORT)

    def test_80_docusign_signs_a_jwt_and_creates_an_embedded_envelope(self):
        token, domain, record = self.ds_site()
        status, data = self.request(token, domain, record, signer={"name": "Maria Souza", "email": "maria@example.com"})
        self.assertEqual(status, 201, data)
        envelope = self.ds_envelope(domain)
        self.assertRegex(data["sign_url"], r"^https://demo\.docusign\.net/Signing/MTRedeem/v1/")
        self.assertNotIn("embed", data)
        jwt = DsStub.jwts[0]
        self.assertTrue(jwt["valid"], "the JWT must verify with the owner's public key")
        self.assertEqual(jwt["header"], {"alg": "RS256", "typ": "JWT"})
        self.assertEqual(jwt["grant"], "urn:ietf:params:oauth:grant-type:jwt-bearer")
        c = jwt["claims"]
        self.assertEqual((c["iss"], c["sub"], c["aud"], c["scope"]), (DS_INTEGRATION, DS_USER, "account-d.docusign.com", "signature impersonation"))
        self.assertTrue(0 < c["exp"] - c["iat"] <= 3600)
        self.assertEqual([m + " " + p for m, p in DsStub.calls], ["POST /envelopes", f"POST /envelopes/{envelope}/views/recipient"])
        env = DsStub.bodies[0]
        signer = env["recipients"]["signers"][0]
        self.assertEqual((env["status"], signer["email"], signer["name"], signer["clientUserId"]), ("sent", "maria@example.com", "Maria Souza", "1000"))
        self.assertEqual(signer["tabs"]["signHereTabs"][0]["anchorString"], "/sn1/")
        self.assertEqual(base64.b64decode(env["documents"][0]["documentBase64"]), PDF)
        view = DsStub.bodies[1]
        self.assertEqual((view["returnUrl"], view["email"], view["userName"], view["clientUserId"]), (f"https://{domain}/", "maria@example.com", "Maria Souza", "1000"))

    def test_81_docusign_reuses_the_token_and_recovers_from_a_401(self):
        token, domain, record = self.mk(provider=False)
        # A key pair and an integration key of their own: the edge keeps sessions in memory across tests, and an earlier test may
        # already hold one for ds_creds().
        pem, _ = _make_rsa_pair()
        mine = str(uuid.uuid4())
        DsStub.lenient = True
        self.assertEqual(self.configure(token, domain, provider="docusign", credentials=self.ds_creds(private_key=pem, integration_key=mine), pages=["index.html"])[0], 200)
        self.set_document(token, domain)
        for _ in range(12):
            self.assertEqual(self.request(token, domain, record)[0], 201)
        # The edge serves with 4 worker processes and each keeps its own in-memory session: at most one login per worker.
        self.assertTrue(0 < self.ds_logins(mine) <= 4, f"{self.ds_logins(mine)} token exchanges for 12 requests")
        before = self.ds_logins(mine)
        DsStub.reject_next_api_with_401 = True
        self.assertEqual(self.request(token, domain, record)[0], 201)       # one 401, then a fresh token and the call again
        self.assertIn(self.ds_logins(mine) - before, (1, 2))

    def test_82_docusign_missing_consent_is_a_failure_that_hides_details(self):
        token, domain, record = self.ds_site()
        # a new key pair would be needed to bypass the cache of the earlier tests: change the account id so the cache key differs
        self.assertEqual(self.configure(token, domain, provider="docusign", credentials=self.ds_creds(account_id=DS_ACCOUNT), pages=["index.html"])[0], 200)
        DsStub.consent_missing = True
        status, data = self.request(token, domain, record)
        self.assertEqual(status, 502)
        self.assertNotIn("consent", json.dumps(data).lower())
        self.assertNotIn(DS_PRIVATE_PEM[:60], json.dumps(data))
        self.assertEqual(self.rows("SELECT state FROM esign_requests WHERE site_domain = ?", (domain,))[0][0], "error")

    def test_83_docusign_settings_are_validated_and_the_private_key_is_never_returned(self):
        token, domain, _ = self.mk(provider=False)
        bad = lambda **over: self.configure(token, domain, provider="docusign", credentials=self.ds_creds(**over))[0]
        self.assertEqual(bad(private_key="not a key"), 422)
        self.assertEqual(bad(private_key=DS_PRIVATE_PEM[:300]), 422)
        self.assertEqual(bad(integration_key="nope"), 422)
        self.assertEqual(bad(user_id=""), 422)
        self.assertEqual(bad(account_id="x"), 422)
        self.assertEqual(bad(other="x"), 422)
        self.assertEqual(self.configure(token, domain, provider="docusign", credentials={"api_token": "x"})[0], 422)
        self.assertEqual(bad(), 200)
        cfg = call("GET", f"/api/sites/{domain}/crm/esign", token=token, port=PORT)[1]
        self.assertNotIn("PRIVATE KEY", json.dumps(cfg))
        blob = self.rows("SELECT creds FROM esign_providers WHERE site_domain = ?", (domain,))[0][0]
        self.assertNotIn(b"PRIVATE KEY", blob)
        self.assertNotIn(DS_PRIVATE_PEM.split("\n")[1].encode(), blob)

    def test_84_docusign_connect_event_stores_the_pdf_and_the_certificate_once(self):
        token, domain, record = self.ds_site()
        self.request(token, domain, record)
        envelope = self.ds_envelope(domain)
        DsStub.envelopes[envelope] = "completed"
        self.assertEqual(self.ds_hook(domain, envelope)[0], 200)
        self.assertEqual(self.ds_hook(domain, envelope)[0], 200)
        self.assertEqual(self.rows("SELECT state, attach_pending FROM esign_requests WHERE site_domain = ?", (domain,)), [("signed", 0)])
        self.assertEqual(sorted(r[0] for r in self.rows("SELECT kind FROM crm_attachments WHERE site_domain = ?", (domain,))), ["evidence", "signed"])

    def test_85_docusign_declined_and_voided_end_the_request(self):
        token, domain, record = self.ds_site()
        self.request(token, domain, record)
        envelope = self.ds_envelope(domain)
        DsStub.envelopes[envelope] = "declined"
        self.assertEqual(self.ds_hook(domain, envelope, event="recipient-declined")[0], 200)
        self.assertEqual(self.rows("SELECT state FROM esign_requests WHERE site_domain = ?", (domain,))[0][0], "refused")
        token2, domain2, record2 = self.ds_site()
        self.request(token2, domain2, record2)
        envelope2 = self.ds_envelope(domain2)
        DsStub.envelopes[envelope2] = "voided"
        self.assertEqual(self.ds_hook(domain2, envelope2, event="envelope-voided")[0], 200)
        self.assertEqual(self.rows("SELECT state FROM esign_requests WHERE site_domain = ?", (domain2,))[0][0], "expired")

    def test_86_docusign_webhook_needs_the_secret_and_a_known_envelope(self):
        token, domain, record = self.ds_site()
        self.request(token, domain, record)
        body = json.dumps({"data": {"envelopeId": self.ds_envelope(domain)}})
        self.assertEqual(raw_call("POST", f"/api/esign/webhook/{domain}/{'0' * 64}", raw=body, headers={"Content-Type": "application/json"}, port=PORT)[0], 401)
        self.assertEqual(self.ds_hook(domain, "99999999-9999-4999-8999-999999999999")[0], 404)
        self.assertEqual(self.ds_hook(domain, "not-an-envelope")[0], 404)

    def test_87_docusign_pending_requests_are_reconciled_without_connect(self):
        token, domain, record = self.ds_site()
        self.request(token, domain, record)
        DsStub.envelopes[self.ds_envelope(domain)] = "completed"
        deadline = time.time() + 60
        while time.time() < deadline and self.rows("SELECT state, attach_pending FROM esign_requests WHERE site_domain = ?", (domain,)) != [("signed", 0)]:
            time.sleep(0.5)
        self.assertEqual(self.rows("SELECT state, attach_pending FROM esign_requests WHERE site_domain = ?", (domain,)), [("signed", 0)])

    def test_88_docusign_failure_after_the_envelope_voids_it(self):
        token, domain, record = self.ds_site()
        DsStub.fail_view = True
        status, data = self.request(token, domain, record)
        self.assertEqual(status, 502)
        self.assertIn(("PUT", "/envelopes/" + [e for e in DsStub.envelopes][-1]), DsStub.calls)
        self.assertEqual(list(DsStub.envelopes.values())[-1], "voided")
        self.assertEqual(self.rows("SELECT state FROM esign_requests WHERE site_domain = ?", (domain,))[0][0], "error")

    def test_89_docusign_never_sends_the_token_to_an_address_outside_docusign(self):
        token, domain, record = self.mk(provider=False)
        pem2, _ = _make_rsa_pair()          # a key pair of its own: no cached session can answer for it
        mine = str(uuid.uuid4())
        self.assertEqual(self.configure(token, domain, provider="docusign", credentials=self.ds_creds(private_key=pem2, integration_key=mine), pages=["index.html"])[0], 200)
        DsStub.lenient = True
        DsStub.evil_base = True
        status, _ = self.request(token, domain, record)
        self.assertEqual(status, 502)
        self.assertEqual(self.ds_logins(mine), 1, "the login happened and userinfo answered with a foreign host")
        # (status polls of other tests' pending requests may run in the background; nothing may be created for this one)
        self.assertEqual([c for c in DsStub.calls if c[0] in ("POST", "PUT")], [], "no API call may be made to an address outside docusign.net")
        DsStub.evil_base = False
        self.assertEqual(self.request(token, domain, record)[0], 201)      # the same owner works once the answer is sane

    def test_90_docusign_secrets_never_reach_the_edge_log(self):
        token, domain, record = self.ds_site()
        self.request(token, domain, record)
        DsStub.fail_view = True
        self.request(token, domain, record)
        time.sleep(0.5)
        with open(self.log, "rb") as fh:
            logged = fh.read()
        self.assertNotIn(DS_TOKEN.encode(), logged)
        self.assertNotIn(b"PRIVATE KEY", logged)
        self.assertNotIn(DS_PRIVATE_PEM.split("\n")[1].encode(), logged)

    def test_91_browser_docusign_opens_the_recipient_view(self):
        token, domain, record = self.ds_site()
        out = self.drive(domain, {"name": "Maria Souza", "email": "maria@example.com", "expect": "open"})
        self.assertEqual(len(out["opened"]), 1)
        self.assertTrue(out["opened"][0].startswith("https://demo.docusign.net/Signing/MTRedeem/v1/"))

    # ---- gov.br manual (download the document, sign in the Assinador gov.br, upload the signed PDF) ----

    def gb_site(self):
        token, domain, record = self.mk(provider=False)
        self.assertEqual(self.configure(token, domain, provider="govbr", credentials={}, pages=["index.html"])[0], 200)
        self.set_document(token, domain)
        return token, domain, record

    def gb_request(self, domain):
        status, data = self.visitor(domain, "GET", "token")
        self.assertEqual(status, 200, data)
        status, data = self.visitor(domain, "POST", "request", {"t": data["t"], "signer": {"name": "Maria Souza", "email": "maria@example.com"}, "consent": True})
        self.assertEqual(status, 201, data)
        return data

    def gb_key(self, domain):
        return self.gb_request(domain)["embed"]["key"]

    def gb_upload(self, domain, key, pdf):
        return self.visitor(domain, "POST", f"upload.{key}", {"pdf_b64": base64.b64encode(pdf).decode()})

    def gb_download(self, domain, key):
        import http.client as hc
        conn = hc.HTTPConnection("127.0.0.1", PORT)
        conn.request("GET", f"/api/esign/{domain}/document.{key}")      # a link click: no Origin, no body
        r = conn.getresponse()
        return r.status, r.getheader("Content-Type"), r.getheader("X-Content-Type-Options"), r.read()

    def test_100_govbr_needs_no_credentials_and_hands_out_an_upload_key(self):
        token, domain, record = self.gb_site()
        cfg = call("GET", f"/api/sites/{domain}/crm/esign", token=token, port=PORT)[1]
        self.assertEqual((cfg["provider"], cfg["configured"]), ("govbr", True))
        data = self.gb_request(domain)
        self.assertEqual(data["sign_url"], "")
        self.assertEqual(data["embed"]["provider"], "govbr")
        key = data["embed"]["key"]
        self.assertRegex(key, r"^[0-9a-f]{64}$")
        stored = self.rows("SELECT external_id, state FROM esign_requests WHERE site_domain = ?", (domain,))
        self.assertEqual(stored[0][1], "pending")
        self.assertNotIn(key, stored[0][0])                       # only a hash of the key is stored
        self.assertEqual(len(stored[0][0]), 64)

    def test_101_govbr_serves_the_document_to_the_holder_of_the_key_only(self):
        token, domain, record = self.gb_site()
        key = self.gb_key(domain)
        status, ctype, nosniff, body = self.gb_download(domain, key)
        self.assertEqual((status, ctype, nosniff, body), (200, "application/pdf", "nosniff", PDF))
        self.assertEqual(self.gb_download(domain, "0" * 64)[0], 404)
        self.assertEqual(self.gb_download(domain, "zz")[0], 404)
        other_token, other_domain, _ = self.gb_site()
        self.assertEqual(self.gb_download(other_domain, key)[0], 404)       # a key is good for its own site only

    def test_102_govbr_signed_pdf_becomes_the_attachment_and_ends_the_request(self):
        token, domain, record = self.gb_site()
        key = self.gb_key(domain)
        signed = make_signed_pdf(PDF)
        self.assertEqual(self.gb_upload(domain, key, signed), (200, {"state": "signed"}))
        self.assertEqual(self.rows("SELECT state, attach_pending FROM esign_requests WHERE site_domain = ?", (domain,)), [("signed", 0)])
        self.assertEqual([r[0] for r in self.rows("SELECT kind FROM crm_attachments WHERE site_domain = ?", (domain,))], ["signed"])
        detail = self.rows("SELECT detail FROM crm_audit WHERE site = ? AND action = 'esign_signed'", (domain,))[-1][0]
        self.assertIn("same_document=yes", detail)
        self.assertIn("structure-only", detail)
        again = self.gb_upload(domain, key, signed)
        self.assertEqual((again[0], again[1]["code"]), (409, "esign_already_done"))
        self.assertEqual(len(self.rows("SELECT id FROM crm_attachments WHERE site_domain = ?", (domain,))), 1)
        self.assertEqual(self.gb_download(domain, key)[0], 409)             # nothing left to sign

    def test_103_govbr_files_without_a_digital_signature_are_refused_and_the_request_stays_pending(self):
        token, domain, record = self.gb_site()
        key = self.gb_key(domain)
        cases = [(PDF, "esign_signature_missing"),                                   # the unsigned document itself
                 (make_signed_pdf(PDF, "0" * 16), "esign_signature_missing"),         # an empty signature placeholder
                 (make_signed_pdf(PDF, "zz" * 8), "esign_signature_missing"),         # not hexadecimal
                 (b"MZ" + make_signed_pdf(PDF)[2:], "esign_not_pdf")]
        for pdf, code in cases:
            status, data = self.gb_upload(domain, key, pdf)
            self.assertEqual((status, data["code"]), (422, code))
        status, data = self.visitor(domain, "POST", f"upload.{key}", {"pdf_b64": "!!!"})
        self.assertEqual((status, data["code"]), (422, "esign_file_invalid"))
        self.assertEqual(self.rows("SELECT state FROM esign_requests WHERE site_domain = ?", (domain,))[0][0], "pending")
        self.assertEqual(self.rows("SELECT id FROM crm_attachments WHERE site_domain = ?", (domain,)), [])

    def test_104_govbr_a_signed_file_that_is_not_the_offered_document_is_flagged_not_refused(self):
        token, domain, record = self.gb_site()
        key = self.gb_key(domain)
        other = make_signed_pdf(b"%PDF-1.4\n1 0 obj<<>>endobj\nSOMETHING ELSE\n")
        self.assertEqual(self.gb_upload(domain, key, other)[0], 200)
        detail = self.rows("SELECT detail FROM crm_audit WHERE site = ? AND action = 'esign_signed'", (domain,))[-1][0]
        self.assertIn("same_document=no", detail)

    def test_105_govbr_an_old_request_expires(self):
        token, domain, record = self.gb_site()
        key = self.gb_key(domain)
        conn = self.db()
        try:
            conn.execute("UPDATE esign_requests SET created_epoch = ? WHERE site_domain = ?", (int(time.time()) - 73 * 3600, domain))
            conn.commit()
        finally:
            conn.close()
        status, data = self.gb_upload(domain, key, make_signed_pdf(PDF))
        self.assertEqual((status, data["code"]), (410, "esign_key_expired"))
        self.assertEqual(self.gb_download(domain, key)[0], 410)

    def test_106_govbr_two_uploads_at_once_store_one_file(self):
        token, domain, record = self.gb_site()
        key = self.gb_key(domain)
        signed = make_signed_pdf(PDF)
        results = []
        threads = [threading.Thread(target=lambda: results.append(self.gb_upload(domain, key, signed)[0])) for _ in range(6)]
        for t in threads: t.start()
        for t in threads: t.join()
        self.assertEqual(results.count(200), 1, results)
        self.assertTrue(all(r in (200, 409, 503) for r in results), results)
        self.assertEqual(len(self.rows("SELECT id FROM crm_attachments WHERE site_domain = ?", (domain,))), 1)

    def test_107_govbr_the_owner_route_and_the_webhook_do_not_apply(self):
        token, domain, record = self.gb_site()
        status, data = self.request(token, domain, record)
        self.assertEqual((status, data["code"]), (409, "esign_govbr_button_only"))
        self.assertEqual(raw_call("POST", f"/api/esign/webhook/{domain}/{self.webhook_token(domain)}", raw=json.dumps({"token": "x"}),
                                  headers={"Content-Type": "application/json"}, port=PORT)[0], 404)

    def test_108_govbr_pending_requests_are_never_reconciled(self):
        token, domain, record = self.gb_site()
        self.gb_key(domain)
        before = self.rows("SELECT updated_epoch FROM esign_requests WHERE site_domain = ?", (domain,))[0][0]
        time.sleep(8)                                    # reconcile runs every 3 s here
        self.assertEqual(self.rows("SELECT updated_epoch, state FROM esign_requests WHERE site_domain = ?", (domain,))[0], (before, "pending"))

    def test_109_browser_govbr_walks_the_three_steps(self):
        token, domain, record = self.gb_site()
        signed_path = os.path.join(self.workdir, "assinado.pdf")
        with open(signed_path, "wb") as fh:
            fh.write(make_signed_pdf(PDF))
        out = self.drive(domain, {"name": "Maria Souza", "email": "maria@example.com", "expect": "govbr", "pdf_path": signed_path})
        steps = out["steps"]
        self.assertRegex(steps["download_href"], rf"/api/esign/{domain}/document\.[0-9a-f]{{64}}$")
        self.assertEqual((steps["assinador_href"], steps["assinador_target"], steps["assinador_rel"]), ("https://assinador.iti.br/", "_blank", "noopener noreferrer"))
        self.assertEqual((steps["form_hidden"], steps["embed_visible"]), (True, True))
        self.assertEqual(steps["message"], "Documento assinado recebido. Obrigado!")
        self.assertEqual(self.rows("SELECT state FROM esign_requests WHERE site_domain = ?", (domain,))[0][0], "signed")
        self.assertEqual(out["opened"], [])

    # ---- uploaded static sites (the owner's own HTML gets the same button) ----

    STATIC_PAGE = ("<!doctype html><html lang=\"pt-BR\"><head><meta charset=\"utf-8\"><title>Procuração</title></head><body>"
                   "<main><h1>Procuração</h1><p>Texto do próprio dono do site.</p></main><footer>rodapé</footer></body></html>")

    def static_site(self, html=None):
        username = "st" + uuid.uuid4().hex[:10]
        call("POST", "/api/register", {"username": username, "password": "senha12345", "email": username + "@example.test", "consent": True, "privacy_accepted": True}, port=PORT)
        token = call("POST", "/api/login", {"username": username, "password": "senha12345"}, port=PORT)[1]["token"]
        status, site = call("POST", "/api/sites/upload", {"name": "Estatico " + username, "files": [{"path": "index.html", "content": html or self.STATIC_PAGE}]}, token, port=PORT)
        self.assertEqual(status, 201, site)
        domain = site["site"]["domain"]
        self.domains.append(domain)
        self.owner_tokens[domain] = token
        self.enable(token, domain)
        return token, domain

    def test_110_a_static_upload_gets_the_button_and_signs_through_it(self):
        token, domain = self.static_site()
        self.assertEqual(self.configure(token, domain, pages=["index.html"])[0], 200)      # was a 500: nothing to re-render from
        self.assertEqual(self.set_document(token, domain)[0], 200)
        page = call("GET", f"/site/{domain}/index.html", port=PORT)[1]
        self.assertIn("Texto do próprio dono do site.", page)
        self.assertIn("data-esign-open", page)
        self.assertIn("rodapé", page)
        self.assertTrue(page.index("data-esign-open") < page.index("<footer>"))               # inside <main>, before the footer
        self.assertEqual(call("GET", f"/site/{domain}/esign.js", port=PORT)[0], 200)
        out = self.drive(domain, {"name": "Maria Souza", "email": "maria@example.com", "expect": "open"})
        self.assertEqual(out["api"], ["GET /token", "POST /request"])
        self.assertEqual(len(out["opened"]), 1)
        self.assertEqual(len(self.rows("SELECT id FROM esign_requests WHERE site_domain = ?", (domain,))), 1)

    def test_111_a_static_page_survives_new_saves_and_removing_the_provider_disables_the_button(self):
        token, domain = self.static_site()
        self.configure(token, domain, pages=["index.html"])
        self.set_document(token, domain)
        self.configure(token, domain, pages=["index.html"])                                    # saved again
        self.assertEqual(self.set_document(token, domain, name="Outro nome")[0], 200)          # the document changes too
        page = call("GET", f"/site/{domain}/index.html", port=PORT)[1]
        self.assertEqual(page.count("data-esign-open"), 1)
        self.assertEqual(page.count('src="esign.js"'), 1)
        self.assertEqual(call("DELETE", f"/api/sites/{domain}/crm/esign", token=token, port=PORT)[0], 200)
        page = call("GET", f"/site/{domain}/index.html", port=PORT)[1]
        self.assertIn("data-esign-unavailable", page)
        self.assertNotIn("data-esign-open", page)
        self.assertIn("Texto do próprio dono do site.", page)

    def test_112_the_real_desmultado_page_keeps_working_with_the_button(self):
        path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "Desmultado.html")
        if not os.path.isfile(path):
            self.skipTest("Desmultado.html is not in the repository root")
        with open(path, encoding="utf-8") as fh:
            original = fh.read()
        token, domain = self.static_site(html=original)
        self.assertEqual(self.configure(token, domain, pages=["index.html"])[0], 200)
        self.assertEqual(self.set_document(token, domain)[0], 200)
        page = call("GET", f"/site/{domain}/index.html", port=PORT)[1]
        self.assertIn("data-esign-open", page)
        without = re.sub(r'<section class="esign" data-esign-button.*?</section>', "", page, count=1, flags=re.S).replace('<script src="esign.js" defer></script>', "")
        self.assertEqual(without, original, "the page of the owner must be unchanged except for the button and its script")
        out = self.drive(domain, {"name": "Maria Souza", "email": "maria@example.com", "expect": "open"})
        self.assertEqual(out["api"], ["GET /token", "POST /request"])
        self.assertEqual(len(out["opened"]), 1)

    def test_113_a_button_of_the_owner_marked_as_trigger_opens_the_form_and_signs(self):
        page = self.STATIC_PAGE.replace("</main>", '<button id="sign" data-esign-trigger>Assinar procuração</button></main>')
        token, domain = self.static_site(html=page)
        self.assertEqual(self.configure(token, domain, pages=["index.html"])[0], 200)
        self.assertEqual(self.set_document(token, domain)[0], 200)
        html = call("GET", f"/site/{domain}/index.html", port=PORT)[1]
        self.assertNotIn("data-esign-open", html)                  # the platform's own button is not added
        self.assertNotIn("Assinar documento", html)
        self.assertIn("Assinar procuração", html)
        out = self.drive(domain, {"name": "Maria Souza", "email": "maria@example.com", "expect": "open", "open_selector": "#sign"})
        self.assertFalse(out["steps"]["platform_button"])
        self.assertTrue(out["steps"]["form_hidden_at_start"])
        self.assertTrue(out["steps"]["form_visible_after_click"])
        self.assertEqual(out["steps"]["expanded"], "true")
        self.assertEqual(out["api"], ["GET /token", "POST /request"])
        self.assertEqual(len(out["opened"]), 1)

    def test_114_the_signature_form_is_prefilled_from_fields_of_the_page(self):
        page = self.STATIC_PAGE.replace("</main>", '<input id="nome"><input id="mail"><input id="outro">'
                                        '<button id="sign" data-esign-trigger data-esign-name-from="#nome" data-esign-email-from="#mail">Assinar procuração</button></main>')
        token, domain = self.static_site(html=page)
        self.assertEqual(self.configure(token, domain, pages=["index.html"])[0], 200)
        self.assertEqual(self.set_document(token, domain)[0], 200)
        out = self.drive(domain, {"name": "Maria Souza", "email": "maria@example.com", "expect": "open", "open_selector": "#sign",
                                  "page_fields": {"#nome": "  João da Silva ", "#mail": "joao@example.com"}, "no_submit": True})
        self.assertEqual(out["steps"]["prefilled"], {"name": "João da Silva", "email": "joao@example.com"})

    def test_115_prefill_ignores_a_selector_that_matches_nothing_or_is_invalid(self):
        page = self.STATIC_PAGE.replace("</main>", '<button id="sign" data-esign-trigger data-esign-name-from="#nao-existe" data-esign-email-from="[[[">Assinar</button></main>')
        token, domain = self.static_site(html=page)
        self.configure(token, domain, pages=["index.html"])
        self.set_document(token, domain)
        out = self.drive(domain, {"name": "Maria Souza", "email": "maria@example.com", "expect": "open", "open_selector": "#sign", "page_fields": {}, "no_submit": True})
        self.assertEqual(out["steps"]["prefilled"], {"name": "", "email": ""})    # and drive() already asserts no errors in the console

    def test_116_prefill_takes_the_first_candidate_field_that_has_a_value(self):
        page = self.STATIC_PAGE.replace("</main>", '<input id="nome-pj"><input id="nome-pf"><input id="mail">'
                                        '<button id="sign" data-esign-trigger data-esign-name-from="#nome-pj, #nome-pf" data-esign-email-from="#mail">Assinar procuração</button></main>')
        token, domain = self.static_site(html=page)
        self.configure(token, domain, pages=["index.html"])
        self.set_document(token, domain)
        out = self.drive(domain, {"name": "x", "email": "x@example.com", "expect": "open", "open_selector": "#sign", "no_submit": True,
                                  "page_fields": {"#nome-pf": "Ana Pessoa", "#mail": "ana@example.com"}})
        self.assertEqual(out["steps"]["prefilled"], {"name": "Ana Pessoa", "email": "ana@example.com"})

    # ---- the document the PAGE sends (openspec: esign-sign-page-document) ----

    @staticmethod
    def docx_bytes(text="Procuracao de teste", with_document=True):
        import io
        import zipfile
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
            z.writestr("[Content_Types].xml", "<Types/>")
            if with_document:
                z.writestr("word/document.xml", f"<w:document><w:body><w:p><w:r><w:t>{text}</w:t></w:r></w:p></w:body></w:document>")
        return buf.getvalue()

    def page_site(self, provider=True):
        token, domain = self.static_site()
        if provider:
            self.assertEqual(self.configure(token, domain, pages=["index.html"])[0], 200)     # NO fixed document is registered on purpose
        return token, domain

    def page_body(self, kind="docx", **over):
        data = self.docx_bytes() if kind == "docx" else PDF
        body = {"signer": {"name": "Maria Souza", "email": "maria@example.com"}, "consent": True,
                "document": {"name": "Procuração - Maria", ("docx_b64" if kind == "docx" else "pdf_b64"): base64.b64encode(data).decode()}}
        body.update(over)
        return body

    def test_117_the_page_document_is_signed_without_a_fixed_document_and_goes_to_zapsign_as_word(self):
        token, domain = self.page_site()
        body = self.page_body(dados={"nome": "Maria Souza", "cnh": "CNH-12345-SECRETA", "nested": {"x": 1}})
        status, data = self.visitor(domain, "POST", "document", body)
        self.assertEqual(status, 201, data)
        self.assertRegex(data["sign_url"], r"^https://app\.zapsign\.example/sign/doc\d+$")
        self.assertEqual(data["state"], "pending")
        sent = Stub.last_body
        self.assertEqual(sent["base64_docx"], body["document"]["docx_b64"])                 # the exact bytes the page sent
        self.assertNotIn("base64_pdf", sent)                                                   # Word never goes in the PDF field
        self.assertEqual(sent["name"], "Procuração - Maria")
        self.assertEqual(sent["signers"][0]["email"], "maria@example.com")
        blob = json.dumps(sent)
        self.assertNotIn("CNH-12345-SECRETA", blob)                                            # the page's own data never reaches the provider
        self.assertNotIn("dados", blob)
        self.assertEqual(len(self.rows("SELECT id FROM esign_requests WHERE site_domain = ?", (domain,))), 1)

    def test_118_a_pdf_goes_in_the_pdf_field(self):
        token, domain = self.page_site()
        status, data = self.visitor(domain, "POST", "document", self.page_body("pdf"))
        self.assertEqual(status, 201, data)
        self.assertIn("base64_pdf", Stub.last_body)
        self.assertNotIn("base64_docx", Stub.last_body)

    def test_119_the_page_data_is_kept_sealed_in_the_crm_and_readable_by_the_owner(self):
        token, domain = self.page_site()
        self.visitor(domain, "POST", "document", self.page_body(dados={"nome": "Maria", "cnh": "CNH-77777-SECRETA", "obj": {"a": 1}, "n": 5}))
        record = self.rows("SELECT id, data FROM crm_records WHERE site_domain = ? AND form_id = 'esign'", (domain,))[0]
        self.assertNotIn(b"CNH-77777-SECRETA", record[1])                                      # sealed with the site key
        status, body = call("GET", f"/api/sites/{domain}/crm/records/{record[0]}", token=token, port=PORT)
        self.assertEqual(status, 200, body)
        row = body["record"]
        self.assertIn("cnh: CNH-77777-SECRETA", row["values"]["dados"])
        self.assertNotIn("obj", row["values"]["dados"])                                         # nested values are not kept
        self.assertIn("dados", [f["key"] for f in row["form"]["fields"]])
        self.assertEqual(row["meta"]["source"], "esign-page")

    def test_120_the_signed_copy_comes_back_to_the_record_like_any_other_request(self):
        token, domain = self.page_site()
        status, data = self.visitor(domain, "POST", "document", self.page_body())
        doc = data["sign_url"].rsplit("/", 1)[1]
        Stub.docs[doc] = "signed"
        self.assertEqual(self.webhook(domain, doc)[0], 200)
        deadline = time.time() + 15
        while time.time() < deadline and self.rows("SELECT state, attach_pending FROM esign_requests WHERE site_domain = ?", (domain,)) != [("signed", 0)]:
            time.sleep(0.3)
        self.assertEqual(self.rows("SELECT state, attach_pending FROM esign_requests WHERE site_domain = ?", (domain,)), [("signed", 0)])
        self.assertEqual(len(self.rows("SELECT id FROM crm_attachments WHERE site_domain = ?", (domain,))), 1)

    def test_121_a_token_is_optional_but_when_sent_it_is_single_use(self):
        token, domain = self.page_site()
        status, issued = self.visitor(domain, "GET", "token")
        self.assertEqual(status, 409 if issued.get("code") == "esign_document_missing" else 200, issued)
        if status == 409:       # the button's token route still wants a fixed document; the page route needs none, so mint one by hand
            self.assertEqual(self.set_document(token, domain)[0], 200)
            issued = self.visitor(domain, "GET", "token")[1]
        t = issued["t"]
        self.assertEqual(self.visitor(domain, "POST", "document", self.page_body(t=t))[0], 201)
        status, data = self.visitor(domain, "POST", "document", self.page_body(t=t))
        self.assertEqual((status, data["code"]), (409, "esign_token_used"))
        status, data = self.visitor(domain, "POST", "document", self.page_body(t="1.2.3"))
        self.assertEqual((status, data["code"]), (403, "esign_token_invalid"))

    def test_122_what_is_not_a_document_is_refused_before_the_provider(self):
        token, domain = self.page_site()
        import zipfile
        b64 = lambda b: base64.b64encode(b).decode()                                            # noqa: E731
        before = Stub.counter
        cases = {
            "a PDF that is not": {"pdf_b64": b64(b"MZ not a pdf")},
            "a Word that is really a PDF": {"docx_b64": b64(PDF)},
            "a zip without word/document.xml": {"docx_b64": b64(self.docx_bytes(with_document=False))},
            "plain text as Word": {"docx_b64": b64(b"PK\x03\x04 but nothing else")},
            "both fields": {"docx_b64": b64(self.docx_bytes()), "pdf_b64": b64(PDF)},
            "neither field": {},
            "empty": {"pdf_b64": ""},
            "not base64": {"pdf_b64": "!!!not base64!!!"},
            "a number": {"docx_b64": 5},
        }
        for label, document in cases.items():
            status, data = self.visitor(domain, "POST", "document", self.page_body(document={"name": "x", **document}))
            self.assertEqual((status, data.get("code")), (422, "esign_file_invalid"), label)
        status, data = self.visitor(domain, "POST", "document", self.page_body(document="not an object"))
        self.assertEqual((status, data.get("code")), (422, "esign_file_invalid"))
        self.assertEqual(Stub.counter, before, "nothing may be sent to the provider")
        self.assertEqual(self.rows("SELECT id FROM esign_requests WHERE site_domain = ?", (domain,)), [])

    # ---- visitor attachments (esign-document-templates-and-automations, 2) ----

    JPEG = b"\xff\xd8\xff\xe0" + b"\x00\x10JFIF\x00" + b"cnh-foto-SECRETA" * 20
    PNGB = b"\x89PNG\r\n\x1a\n" + b"\x00" * 64

    def att(self, field, data, name=None):
        return {"field": field, "name": name or field, "b64": base64.b64encode(data).decode()}

    def no_new_records(self, domain):
        self.assertEqual(self.rows("SELECT id FROM crm_records WHERE site_domain = ?", (domain,)), [])
        self.assertEqual(self.rows("SELECT id FROM crm_attachments WHERE site_domain = ?", (domain,)), [])
        self.assertEqual(self.rows("SELECT id FROM esign_requests WHERE site_domain = ?", (domain,)), [])

    def test_138_the_visitors_attachments_are_stored_sealed_on_the_record_and_never_reach_the_provider(self):
        token, domain = self.page_site()
        Stub.last_body = {}
        body = self.page_body(attachments=[self.att("cnh", self.JPEG, "cnh.jpg"), self.att("crlv", PDF, "crlv.pdf")])
        status, data = self.visitor(domain, "POST", "document", body)
        self.assertEqual(status, 201, data)
        rows = self.rows("SELECT field_key, kind, size, data FROM crm_attachments WHERE site_domain = ? ORDER BY field_key", (domain,))
        self.assertEqual([(r[0], r[1]) for r in rows], [("cnh", "jpeg"), ("crlv", "pdf")])
        self.assertNotIn(b"cnh-foto-SECRETA", rows[0][3])                                       # sealed with the site key
        self.assertNotIn("cnh-foto-SECRETA", json.dumps(Stub.last_body))                        # the provider only gets the document
        self.assertNotIn(base64.b64encode(self.JPEG).decode()[:40], json.dumps(Stub.last_body))
        record = self.rows("SELECT id FROM crm_records WHERE site_domain = ? AND form_id = 'esign'", (domain,))[0][0]
        status, got = call("GET", f"/api/sites/{domain}/crm/records/{record}", token=token, port=PORT)
        self.assertEqual(status, 200, got)
        listed = got["record"]["attachments"]
        self.assertEqual(sorted((a["field"], a["name"]) for a in listed), [("cnh", "cnh.jpg"), ("crlv", "crlv.pdf")])
        att_id = [a["id"] for a in listed if a["field"] == "cnh"][0]
        self.assertEqual(self.rows("SELECT COUNT(*) FROM crm_attachments WHERE site_domain = ?", (domain,))[0][0], 2)

    def test_139_a_file_that_is_not_what_its_name_says_refuses_the_whole_request(self):
        token, domain = self.page_site()
        Stub.counter_before = Stub.counter
        for bad in (self.att("cnh", b"this is plain text, not a picture", "cnh.jpg"), self.att("x", b"MZ\x90\x00 executable", "x.pdf"), self.att("Bad Field!", self.JPEG)):
            status, data = self.visitor(domain, "POST", "document", self.page_body(attachments=[self.att("ok", self.PNGB), bad]))
            self.assertEqual(status, 422, data)
            self.assertEqual(data["code"], "esign_attachment_invalid")
        self.no_new_records(domain)
        self.assertEqual(Stub.counter, Stub.counter_before)                                      # nothing was created at the provider either

    def test_140_count_and_size_limits_refuse_the_whole_request(self):
        token, domain = self.page_site()
        status, data = self.visitor(domain, "POST", "document", self.page_body(attachments=[self.att(f"f{i}", self.PNGB) for i in range(6)]))
        self.assertEqual((status, data["code"]), (422, "esign_attachment_invalid"))
        big = b"\xff\xd8\xff\xe0" + b"x" * (8 * 1024 * 1024)
        status, data = self.visitor(domain, "POST", "document", self.page_body(attachments=[self.att("a", big)]))
        self.assertEqual((status, data["code"]), (422, "esign_attachment_invalid"))
        self.no_new_records(domain)

    def test_141_the_site_storage_limit_refuses_the_request_with_a_clear_answer(self):
        token, domain = self.page_site()
        photo = b"\xff\xd8\xff\xe0" + b"x" * (3 * 1024 * 1024)
        self.assertEqual(self.visitor(domain, "POST", "document", self.page_body(attachments=[self.att("a", photo)]))[0], 201)
        self.assertEqual(self.visitor(domain, "POST", "document", self.page_body(attachments=[self.att("a", photo)]))[0], 201)
        status, data = self.visitor(domain, "POST", "document", self.page_body(attachments=[self.att("a", photo)]))
        self.assertEqual((status, data["code"]), (507, "esign_attachment_storage"))
        self.assertEqual(len(self.rows("SELECT id FROM crm_records WHERE site_domain = ?", (domain,))), 2)

    def test_142_a_body_larger_than_the_usual_limit_is_taken_only_on_this_route(self):
        token, domain = self.page_site()
        photo = b"\xff\xd8\xff\xe0" + b"y" * (3200 * 1024)
        body = self.page_body(attachments=[self.att("a", photo), self.att("b", photo)], dados={"pad": "x" * 100})
        self.assertGreater(len(json.dumps(body)), 8 * 1024 * 1024)                               # over EDGE_MAX_BODY_BYTES
        status, data = self.visitor(domain, "POST", "document", body)
        self.assertEqual(status, 201, str(data)[:200])
        try:                                                                                     # the same size elsewhere is still refused
            status, _ = self.visitor(domain, "POST", "request", {"pad": "x" * (9 * 1024 * 1024)})
            self.assertIn(status, (400, 413))
        except OSError:
            pass

    def test_143_a_signer_who_leaves_keeps_the_record_and_the_files_with_the_request_failed_or_pending(self):
        token, domain = self.page_site()
        Stub.fail_create = True
        try:
            status, data = self.visitor(domain, "POST", "document", self.page_body(attachments=[self.att("a", self.PNGB)]))
        finally:
            Stub.fail_create = False
        self.assertEqual(status, 502, data)
        self.assertEqual(len(self.rows("SELECT id FROM crm_attachments WHERE site_domain = ?", (domain,))), 1)
        self.assertEqual(self.rows("SELECT state FROM esign_requests WHERE site_domain = ?", (domain,)), [("error",)])

    def test_123_a_big_document_within_the_limits_works_and_one_over_them_is_refused(self):
        token, domain = self.page_site()
        ok = b"%PDF-" + b"x" * (5 * 1024 * 1024)                   # 5 MB: about 6.7 MB in base64, still inside the 8 MB body limit
        status, data = self.visitor(domain, "POST", "document", self.page_body(document={"name": "grande", "pdf_b64": base64.b64encode(ok).decode()}))
        self.assertEqual(status, 201, str(data)[:200])
        self.assertEqual(len(self.rows("SELECT id FROM esign_requests WHERE site_domain = ?", (domain,))), 1)
        big = b"%PDF-" + b"x" * (8 * 1024 * 1024)                  # over the body limit: refused by the edge itself, whichever way it says so
        try:
            status, _ = self.visitor(domain, "POST", "document", self.page_body(document={"name": "x", "pdf_b64": base64.b64encode(big).decode()}))
            self.assertIn(status, (400, 413, 422))
        except OSError:
            pass                                                    # the connection was closed before the body was read
        self.assertEqual(len(self.rows("SELECT id FROM esign_requests WHERE site_domain = ?", (domain,))), 1)

    def test_124_signer_and_consent_are_required(self):
        token, domain = self.page_site()
        status, data = self.visitor(domain, "POST", "document", self.page_body(consent=False))
        self.assertEqual((status, data["code"]), (422, "consent_required"))
        body = self.page_body()
        del body["consent"]
        self.assertEqual(self.visitor(domain, "POST", "document", body)[1]["code"], "consent_required")
        for signer in ({}, {"name": "", "email": "a@b.co"}, {"name": "A", "email": "sem-arroba"}, {"name": "A" * 201, "email": "a@b.co"}):
            status, data = self.visitor(domain, "POST", "document", self.page_body(signer=signer))
            self.assertEqual((status, data["code"]), (422, "invalid_signer"), signer)
        self.assertEqual(self.rows("SELECT id FROM esign_requests WHERE site_domain = ?", (domain,)), [])

    def test_125_another_origin_gets_the_same_404_as_the_other_public_routes(self):
        token, domain = self.page_site()
        status, _, _ = raw_call("POST", f"/api/esign/{domain}/document", raw=json.dumps(self.page_body()),
                                headers={"Content-Type": "application/json", "Origin": "http://outro.example"}, port=PORT)
        self.assertEqual(status, 404)
        self.assertEqual(self.rows("SELECT id FROM esign_requests WHERE site_domain = ?", (domain,)), [])

    def test_126_the_hourly_cap_of_the_site_applies_to_page_documents(self):
        token, domain = self.page_site()
        statuses = [self.visitor(domain, "POST", "document", self.page_body())[0] for _ in range(6)]      # the suite sets ESIGN_SITE_HOURLY=5
        self.assertEqual(statuses, [201] * 5 + [429])
        self.assertEqual(self.visitor(domain, "POST", "document", self.page_body())[1]["code"], "esign_rate_limited")

    def test_127_without_a_provider_the_answer_is_409(self):
        token, domain = self.page_site(provider=False)
        status, data = self.visitor(domain, "POST", "document", self.page_body())
        self.assertEqual((status, data["code"]), (409, "esign_provider_missing"))

    def test_128_govbr_and_the_providers_without_word_refuse_what_they_cannot_take(self):
        token, domain = self.static_site()
        self.assertEqual(self.configure(token, domain, provider="govbr", credentials={}, pages=["index.html"])[0], 200)
        status, data = self.visitor(domain, "POST", "document", self.page_body("pdf"))
        self.assertEqual((status, data["code"]), (409, "esign_document_type_unsupported"))
        token, domain = self.static_site()
        self.assertEqual(self.configure(token, domain, provider="clicksign", credentials={"api_token": CLICK_TOKEN}, pages=["index.html"])[0], 200)
        calls_before = len(ClickStub.calls)
        status, data = self.visitor(domain, "POST", "document", self.page_body("docx"))
        self.assertEqual((status, data["code"]), (422, "esign_document_type_unsupported"))
        self.assertEqual(len(ClickStub.calls), calls_before, "nothing may be sent to a provider that cannot take the document")
        self.assertEqual(self.rows("SELECT id FROM esign_requests WHERE site_domain = ?", (domain,)), [])

    def test_129_a_provider_failure_gives_a_generic_answer_and_keeps_the_request_as_error(self):
        token, domain = self.page_site()
        Stub.fail_create = True
        try:
            status, data = self.visitor(domain, "POST", "document", self.page_body())
        finally:
            Stub.fail_create = False
        self.assertEqual((status, data["code"]), (502, "esign_unavailable"))
        self.assertNotIn(TOKEN, json.dumps(data))
        self.assertNotIn("boom", json.dumps(data))
        self.assertEqual([r[0] for r in self.rows("SELECT state FROM esign_requests WHERE site_domain = ?", (domain,))], ["error"])

    def test_130_the_fixed_document_button_still_works_next_to_the_page_route(self):
        token, domain = self.page_site()
        self.assertEqual(self.set_document(token, domain)[0], 200)
        status, data = self.click(domain)
        self.assertEqual(status, 201, data)
        self.assertIn("base64_pdf", Stub.last_body)
        status, data = self.visitor(domain, "POST", "document", self.page_body())
        self.assertEqual(status, 201, data)
        self.assertIn("base64_docx", Stub.last_body)

    def desmultado_with_the_signature_address(self, domain):
        """The real page, edited the way the AI agent would edit it: WEBHOOK_URL points at the platform and the payload carries what it needs."""
        path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "Desmultado.html")
        if not os.path.isfile(path):
            self.skipTest("Desmultado.html is not in the repository root")
        with open(path, encoding="utf-8") as fh:
            page = fh.read()
        old_url = 'const WEBHOOK_URL="";'
        old_payload = 'const payload={tipo:mode,dados:rowData()};\n    payload.procuracao_docx_base64=await b64(await buildDocx());'
        self.assertIn(old_url, page)
        self.assertIn(old_payload, page, "the page's own sending code changed: update this test with it")
        page = page.replace(old_url, f'const WEBHOOK_URL="/api/esign/{domain}/document";', 1)
        page = page.replace(old_payload, 'const payload={tipo:mode,dados:rowData(),signer:{name:$("nome").value.trim(),email:$("email").value.trim()},consent:true};\n'
                                         '    payload.document={name:"Procuração",docx_b64:await b64(await buildDocx())};', 1)
        return page

    def test_131_the_real_desmultado_page_sends_its_word_file_and_shows_the_signing_link(self):
        if not CHROME or not NODE:
            self.skipTest("Chrome and Node are needed to drive the page")
        token, domain = self.static_site()                                                      # the site exists, so its address is known
        self.assertEqual(self.configure(token, domain, pages=["index.html"])[0], 200)           # a provider, and NO fixed document
        page = self.desmultado_with_the_signature_address(domain)
        with open(os.path.join(OUTPUT, domain, "index.html"), "w", encoding="utf-8") as fh:     # what the owner (or the AI agent) puts in the site
            fh.write(page)
        docx = self.docx_bytes("Procuracao do Desmultado")
        scenario = {"expect": "page_document", "cdn_stubs": True, "docx_b64": base64.b64encode(docx).decode(),
                    "page_values": {"nome": "Maria Souza", "civil": "solteira", "prof": "analista", "cpf": "123.456.789-09", "rua": "Rua das Flores",
                                    "num": "10", "bairro": "Centro", "mun": "Palhoça", "cep": "88130-000", "tel": "48999093233", "email": "maria@example.com"}}
        before = Stub.counter
        out = self.drive(domain, scenario)
        steps = out["steps"]
        self.assertTrue(steps["done_visible"], steps)
        self.assertTrue(steps["link_visible"], steps)
        self.assertRegex(steps["link_href"], r"^https://app\.zapsign\.example/sign/doc\d+$")
        self.assertFalse(steps["demo_note_visible"], "the page must not fall back to its test mode")
        self.assertEqual([a for a in out["api"] if "/document" in a], ["POST /document"])
        self.assertEqual(Stub.counter, before + 1)
        self.assertEqual(base64.b64decode(Stub.last_body["base64_docx"]), docx)               # the Word file the page built, byte for byte
        blob = json.dumps(Stub.last_body)
        self.assertNotIn("123.456.789-09", blob)                                              # the CPF is in the document, not sent as data
        self.assertNotIn("Rua das Flores", blob)
        self.assertEqual(Stub.last_body["signers"][0]["email"], "maria@example.com")
        record = self.rows("SELECT id FROM crm_records WHERE site_domain = ? AND form_id = 'esign'", (domain,))[0][0]
        body = call("GET", f"/api/sites/{domain}/crm/records/{record}", token=token, port=PORT)[1]["record"]
        self.assertIn("cpf: 123.456.789-09", body["values"]["dados"])                         # kept sealed in the site's CRM for the owner

    def test_132_a_provider_without_a_fixed_document_hides_the_block_and_the_page_route_still_works(self):
        token, domain = self.static_site()
        self.assertEqual(self.configure(token, domain, pages=["index.html"])[0], 200)            # provider set up, NO fixed document
        page = call("GET", f"/site/{domain}/index.html", port=PORT)[1]
        self.assertIn(f'data-esign-domain="{domain}" data-esign-unavailable data-esign-page-ready hidden', page)
        self.assertNotIn("Assinar documento", page)                                               # no disabled button, no "not available" note
        self.assertNotIn("ainda não está disponível", page)
        status, data = self.visitor(domain, "POST", "document", self.page_body())
        self.assertEqual(status, 201, data)                                                       # the page's own document is signed anyway
        self.assertEqual(self.set_document(token, domain)[0], 200)                                # a fixed document makes the block active again
        page = call("GET", f"/site/{domain}/index.html", port=PORT)[1]
        self.assertIn("data-esign-open", page)
        self.assertNotIn("hidden></section>", page)
        self.assertEqual(call("DELETE", f"/api/sites/{domain}/crm/esign", token=token, port=PORT)[0], 200)
        page = call("GET", f"/site/{domain}/index.html", port=PORT)[1]
        self.assertIn("data-esign-unavailable", page)
        self.assertNotIn("data-esign-page-ready", page)                                           # no provider: the visible "not available" block
        self.assertIn("ainda não está disponível", page)

    # ---- the Desmultado page that signs its own procuração (Desmultado-assinatura.html; skipped when the owner's file is absent) ----

    SIGNING_PAGE = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "Desmultado-assinatura.html")

    @staticmethod
    def real_jszip():
        import glob
        candidates = [os.environ.get("JSZIP_JS", "")] + glob.glob(os.path.expanduser("~/**/node_modules/jszip/dist/jszip.min.js"), recursive=True)[:5] \
            + glob.glob("/usr/lib/node_modules/jszip/dist/jszip.min.js")
        return next((c for c in candidates if c and os.path.isfile(c)), "")

    @staticmethod
    def word_text(b64):
        import io
        import zipfile
        xml = zipfile.ZipFile(io.BytesIO(base64.b64decode(b64))).read("word/document.xml").decode("utf-8")
        return " ".join(re.sub(r"<[^>]+>", " ", xml).split())

    PF_VALUES = {"nome": "Maria Souza", "civil": "solteira", "prof": "analista", "cpf": "123.456.789-09", "rua": "Rua das Flores", "num": "10",
                 "bairro": "Centro", "mun": "Curitiba", "cep": "80730-360", "tel": "41999093233", "email": "maria@example.com"}
    PJ_VALUES = {"razao": "Transportes Alfa Ltda", "cnpj": "12.345.678/0001-95", "nome": "Carlos Pereira", "civil": "casado", "prof": "empresário",
                 "cpf": "987.654.321-00", "rua": "Avenida Brasil", "num": "500", "bairro": "Industrial", "mun": "Curitiba", "cep": "80000-000",
                 "rua2": "Rua das Acácias", "num2": "77", "bairro2": "Jardim", "mun2": "Joinville", "cep2": "89200-000",
                 "tel": "41988887777", "email": "carlos@example.com"}

    def signing_page_site(self, with_fixed_document=False):
        if not os.path.isfile(self.SIGNING_PAGE):
            self.skipTest("Desmultado-assinatura.html is not in the repository root")
        if not CHROME or not NODE:
            self.skipTest("Chrome and Node are needed to drive the page")
        jszip = self.real_jszip()
        if not jszip:
            self.skipTest("a real jszip.min.js is needed (set JSZIP_JS)")
        with open(self.SIGNING_PAGE, encoding="utf-8") as fh:
            token, domain = self.static_site(html=fh.read())                   # the owner uploads the page as it is: it has no signature block
        self.assertEqual(self.configure(token, domain, pages=["index.html"])[0], 200)     # saving the provider puts the platform's block on the page
        if with_fixed_document:
            self.assertEqual(self.set_document(token, domain)[0], 200)
        return token, domain, jszip

    def run_signing_page(self, domain, jszip, mode, values, **extra):
        scenario = {"expect": "page_redirect", "cdn_stubs": True, "jszip_path": jszip, "mode": mode, "page_values": values}
        scenario.update(extra)
        return self.drive(domain, scenario)

    def test_133_natural_person_the_button_goes_to_the_providers_page_with_the_procuração_built_from_the_form(self):
        token, domain, jszip = self.signing_page_site()
        before = Stub.counter
        out = self.run_signing_page(domain, jszip, "pf", self.PF_VALUES)
        steps = out["steps"]
        self.assertIn("Curitiba, data da assinatura digital.", steps["preview_text"])        # the municipality of the form, not a fixed one
        self.assertNotIn("Palhoça", steps["preview_text"])
        self.assertFalse(steps["platform_button_shown"], "the platform's \"Assinar documento\" must not show")
        self.assertEqual(steps["sign_domain"], domain)
        self.assertEqual(len(out["opened"]), 1, out)                                         # the browser went to the provider
        self.assertRegex(out["opened"][0], r"^https://app\.zapsign\.example/sign/doc\d+$")
        self.assertEqual(Stub.counter, before + 1)
        text = self.word_text(Stub.last_body["base64_docx"])
        for expected in ("MARIA SOUZA", "solteira", "analista", "123.456.789-09", "Rua Das Flores", "Centro", "Curitiba", "80730-360"):
            self.assertIn(expected.lower(), text.lower(), expected)
        self.assertIn("Curitiba , data da assinatura digital", text.replace("Curitiba, ", "Curitiba , "))
        self.assertNotIn("Palhoça", text)
        self.assertNotIn("{{", text)
        self.assertEqual(Stub.last_body["signers"][0]["email"], "maria@example.com")
        self.assertEqual(Stub.last_body["signers"][0]["name"], "Maria Souza")
        self.assertTrue(Stub.last_body["name"].startswith("Procuração - Maria Souza"))
        self.assertNotIn("123.456.789-09", json.dumps({k: v for k, v in Stub.last_body.items() if k != "base64_docx"}))   # the CPF stays in the document and the CRM

    def test_144_the_signing_page_sends_the_chosen_cnh_and_crlv_and_they_land_on_the_crm_record(self):
        import struct
        import tempfile
        import zlib
        token, domain, jszip = self.signing_page_site()
        def png(w=64, h=48):
            raw = b"".join(b"\x00" + b"\xc8\x20\x20" * w for _ in range(h))
            def chunk(t, d):
                return struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d) & 0xffffffff)
            return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0)) + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b"")
        with tempfile.TemporaryDirectory() as tmp:
            cnh, crlv = os.path.join(tmp, "minha-cnh.png"), os.path.join(tmp, "crlv.pdf")
            with open(cnh, "wb") as fh: fh.write(png())
            with open(crlv, "wb") as fh: fh.write(PDF)
            before = Stub.counter
            out = self.run_signing_page(domain, jszip, "pf", self.PF_VALUES, upload_files={"f1": cnh, "f2": crlv})
        self.assertEqual(len(out["opened"]), 1, out)
        self.assertEqual(Stub.counter, before + 1)
        rows = self.rows("SELECT field_key, kind FROM crm_attachments WHERE site_domain = ? ORDER BY field_key", (domain,))
        self.assertEqual(rows, [("cnh", "jpeg"), ("crlv", "pdf")])                              # the picture is shrunk to a JPEG by the page, the PDF goes as it is
        self.assertNotIn("attachments", Stub.last_body)
        self.assertNotIn(base64.b64encode(PDF).decode(), json.dumps({k: v for k, v in Stub.last_body.items() if k != "base64_docx"}))

    # ---- document templates (esign-document-templates-and-automations, 3) ----

    def tpl_url(self, domain, tail=""):
        return f"/api/sites/{domain}/crm/esign/templates{tail}"

    def library_template(self, token, domain, key="procuracao-pf"):
        status, data = call("POST", self.tpl_url(domain), {"library": key}, token, port=PORT)
        self.assertEqual(status, 201, data)
        return data["id"]

    def test_145_the_owner_copies_edits_lists_and_removes_templates_and_every_change_is_audited(self):
        token, domain = self.page_site()
        status, lib = call("GET", self.tpl_url(domain, "/library"), token=token, port=PORT)
        self.assertEqual(status, 200, lib)
        self.assertEqual(len(lib["templates"]), 8)
        tid = self.library_template(token, domain, "termo-lgpd")
        status, listed = call("GET", self.tpl_url(domain), token=token, port=PORT)
        self.assertEqual([x["name"] for x in listed["templates"]], ["Termo de consentimento (LGPD)"])
        status, got = call("GET", self.tpl_url(domain, "/" + tid), token=token, port=PORT)
        self.assertEqual(status, 200, got)
        self.assertEqual({f["key"] for f in got["fields"]}, {"NOME", "CPF", "FINALIDADE", "CONTROLADOR", "MUNICIPIO"})
        # the copy is independent: editing it does not touch the library
        edited = self.docx_bytes("{{NOME}} aceita")
        status, data = call("PUT", self.tpl_url(domain, "/" + tid), {"name": "Meu termo", "fields": [{"key": "NOME", "label": "Nome", "type": "text"}],
                                                                       "docx_b64": base64.b64encode(edited).decode()}, token, port=PORT)
        self.assertEqual(status, 200, data)
        self.assertEqual(call("GET", self.tpl_url(domain, "/library"), token=token, port=PORT)[1]["templates"][3]["name"], "Termo de consentimento (LGPD)")
        self.assertEqual(call("GET", self.tpl_url(domain), token=token, port=PORT)[1]["templates"][0]["name"], "Meu termo")
        self.assertEqual(call("DELETE", self.tpl_url(domain, "/" + tid), token=token, port=PORT)[0], 200)
        self.assertEqual(call("GET", self.tpl_url(domain, "/" + tid), token=token, port=PORT)[0], 404)
        audit = [r[0] for r in self.rows("SELECT outcome FROM crm_audit WHERE site = ? AND action = 'esign_template' ORDER BY id", (domain,))]
        self.assertEqual(audit, ["created", "updated", "removed"])

    def test_146_a_template_that_cannot_be_used_is_refused_with_the_reason(self):
        token, domain = self.page_site()
        marker_only = self.docx_bytes("{{NOME}} {{ENDERECO}}")
        status, data = call("POST", self.tpl_url(domain), {"name": "x", "fields": [{"key": "NOME", "label": "Nome"}], "docx_b64": base64.b64encode(marker_only).decode()}, token, port=PORT)
        self.assertEqual((status, data["code"]), (422, "invalid_template"))
        self.assertEqual(data["detail"]["missing"], ["ENDERECO"])
        status, data = call("POST", self.tpl_url(domain), {"name": "x", "fields": [{"key": "NOME", "label": "Nome"}], "docx_b64": base64.b64encode(b"not word").decode()}, token, port=PORT)
        self.assertEqual(status, 422, data)
        status, data = call("POST", self.tpl_url(domain), {"name": "", "library": "nope"}, token, port=PORT)
        self.assertEqual(status, 422, data)
        self.assertEqual(call("GET", self.tpl_url(domain), token=token, port=PORT)[1]["templates"], [])

    def test_147_only_the_owner_manages_templates_and_the_public_route_keeps_to_its_own_site(self):
        token, domain = self.page_site()
        other_token, other_domain = self.page_site()
        tid = self.library_template(token, domain)
        self.assertIn(call("GET", self.tpl_url(domain), token=other_token, port=PORT)[0], (403, 404))
        self.assertIn(call("POST", self.tpl_url(domain), {"library": "termo-lgpd"}, other_token, port=PORT)[0], (403, 404))
        self.assertIn(call("DELETE", self.tpl_url(domain, "/" + tid), token=other_token, port=PORT)[0], (403, 404))
        status, data = self.visitor(domain, "GET", "template." + tid)
        self.assertEqual(status, 200, data)
        self.assertEqual(data["name"], "Procuração (pessoa física)")
        self.assertTrue(base64.b64decode(data["docx_b64"]).startswith(b"PK"))
        self.assertEqual(self.visitor(other_domain, "GET", "template." + tid)[0], 404)             # another site's id is not served
        self.assertEqual(self.visitor(domain, "GET", "template." + "0" * 32)[0], 404)
        status, _, _ = raw_call("GET", f"/api/esign/{domain}/template.{tid}", headers={"Origin": "https://evil.example"}, port=PORT)
        self.assertEqual(status, 404)                                                                # another origin

    def template_page(self, token, domain, tid, attrs=""):
        self.assertEqual(self.configure(token, domain, pages=["index.html"])[0], 200)
        page = ('<!doctype html><html lang="pt-BR"><head><meta charset="utf-8"><title>Assinar</title></head><body><main>'
                f'<div data-esign-template="{tid}" data-esign-domain="{domain}" {attrs}></div></main><script src="esign-form.js" defer></script></body></html>')
        self.assertTrue(os.path.isfile(os.path.join(OUTPUT, domain, "esign-form.js")), "the platform ships the form script with esign.js")
        with open(os.path.join(OUTPUT, domain, "index.html"), "w", encoding="utf-8") as fh:
            fh.write(page)

    PF_TEMPLATE_VALUES = {"esign-f-NOME": "Maria Souza", "esign-f-CPF": "52998224725", "esign-f-RG": "1234567", "esign-f-ESTADO_CIVIL": "solteira",
                          "esign-f-PROFISSAO": "analista", "esign-f-ENDERECO": "Rua das Flores, 10", "esign-f-BAIRRO": "Centro", "esign-f-MUNICIPIO": "Curitiba",
                          "esign-f-UF": "PR", "esign-f-CEP": "80730360", "esign-f-PROCURADOR": "Joana Advogada", "esign-f-PODERES": "representar em juízo",
                          "esign-x-email": "maria@example.com"}

    def run_template_page(self, domain, values, **extra):
        scenario = {"expect": "page_redirect", "mode": "template", "button_id": "esign-send", "status_id": "esign-msg", "preview_id": "esign-preview", "page_values": values}
        scenario.update(extra)
        return self.drive(domain, scenario)

    def test_148_a_page_built_from_a_library_template_fills_the_word_file_and_goes_to_the_provider(self):
        if not CHROME or not NODE:
            self.skipTest("Chrome and Node are needed to drive the page")
        token, domain = self.page_site()
        tid = self.library_template(token, domain, "procuracao-pf")
        self.template_page(token, domain, tid)
        before = Stub.counter
        out = self.run_template_page(domain, self.PF_TEMPLATE_VALUES)
        steps = out["steps"]
        self.assertIn("Maria Souza", steps["preview_text"])
        self.assertIn("Curitiba, data da assinatura digital", steps["preview_text"])
        self.assertNotIn("{{", steps["preview_text"])
        self.assertEqual(len(out["opened"]), 1, out)
        self.assertRegex(out["opened"][0], r"^https://app\.zapsign\.example/sign/doc\d+$")
        self.assertEqual(Stub.counter, before + 1)
        text = self.word_text(Stub.last_body["base64_docx"])
        for expected in ("Maria Souza", "529.982.247-25", "Rua das Flores, 10", "Curitiba", "80730-360", "Joana Advogada", "representar em juízo"):
            self.assertIn(expected, text)
        self.assertNotIn("{{", text)
        self.assertEqual(Stub.last_body["signers"][0]["email"], "maria@example.com")
        self.assertEqual(Stub.last_body["name"], "Procuração (pessoa física) - Maria Souza")
        record = self.rows("SELECT id FROM crm_records WHERE site_domain = ? AND form_id = 'esign'", (domain,))[0][0]
        row = call("GET", f"/api/sites/{domain}/crm/records/{record}", token=token, port=PORT)[1]["record"]
        self.assertIn("CPF: 529.982.247-25", row["values"]["dados"])                               # the data stays in the CRM, sealed
        self.assertNotIn("529.982.247-25", json.dumps({k: v for k, v in Stub.last_body.items() if k != "base64_docx"}))

    def test_149_required_and_invalid_fields_block_the_sending_with_a_coloured_message(self):
        if not CHROME or not NODE:
            self.skipTest("Chrome and Node are needed to drive the page")
        token, domain = self.page_site()
        tid = self.library_template(token, domain, "procuracao-pf")
        self.template_page(token, domain, tid)
        before = Stub.counter
        values = dict(self.PF_TEMPLATE_VALUES, **{"esign-f-CPF": "11111111111", "esign-f-PODERES": ""})
        out = self.run_template_page(domain, values)
        self.assertEqual(out["opened"], [])
        self.assertEqual(Stub.counter, before)
        self.assertIn("CPF (CPF inválido)", out["steps"]["status_text"])
        self.assertIn("Poderes concedidos (obrigatório)", out["steps"]["status_text"])

    def test_150_fields_for_one_kind_of_person_show_only_for_it_and_files_go_to_the_record(self):
        if not CHROME or not NODE:
            self.skipTest("Chrome and Node are needed to drive the page")
        import tempfile
        token, domain = self.page_site()
        tid = self.library_template(token, domain, "contrato-servicos")
        self.template_page(token, domain, tid, 'data-esign-files="cnh=CNH do contratante"')
        values = {"esign-f-RAZAO_SOCIAL": "Empresa Exemplo", "esign-f-CNPJ": "11222333000181", "esign-f-ENDERECO": "Av. Central, 100", "esign-f-MUNICIPIO": "Curitiba",
                  "esign-f-CONTRATADA": "Servicos Ltda", "esign-f-SERVICO": "consultoria", "esign-f-VALOR": "1000", "esign-f-PRAZO": "12", "esign-x-name": "Carlos Diretor",
                  "esign-x-email": "carlos@example.com"}
        with tempfile.TemporaryDirectory() as tmp:
            cnh = os.path.join(tmp, "doc.pdf")
            with open(cnh, "wb") as fh:
                fh.write(PDF)
            out = self.run_template_page(domain, values, pre_clicks=["input[name=esign-kind][value=pj]"], upload_files={"[data-file=cnh]": cnh})
        self.assertEqual(len(out["opened"]), 1, out)
        text = self.word_text(Stub.last_body["base64_docx"])
        self.assertIn("Empresa Exemplo, inscrito(a) sob o nº 11.222.333/0001-81, com endereço em Av. Central, 100", text)   # the natural person's fields left no trace
        self.assertEqual(Stub.last_body["signers"][0]["name"], "Carlos Diretor")                    # no NOME field applies to a company: the form asks for the signer
        self.assertEqual(self.rows("SELECT field_key, kind FROM crm_attachments WHERE site_domain = ?", (domain,)), [("cnh", "pdf")])

    # ---- automations (esign-document-templates-and-automations, 4 and 6) ----

    def auto_url(self, domain, tail=""):
        return f"/api/sites/{domain}/crm/esign/automations{tail}"

    def add_auto(self, token, domain, event, action, params, expect=201):
        status, data = call("POST", self.auto_url(domain), {"event": event, "action": action, "params": params}, token, port=PORT)
        self.assertEqual(status, expect, data)
        return data.get("id")

    def page_request(self, domain, **over):
        status, data = self.visitor(domain, "POST", "document", self.page_body(**over))
        self.assertEqual(status, 201, data)
        return data["sign_url"].rsplit("/", 1)[1]

    def settle(self, domain, state, seconds=20):
        deadline = time.time() + seconds
        while time.time() < deadline and self.rows("SELECT state, attach_pending FROM esign_requests WHERE site_domain = ?", (domain,))[-1] != (state, 0):
            time.sleep(0.3)

    def wait_runs(self, domain, count, seconds=15):
        deadline = time.time() + seconds
        while time.time() < deadline and len([r for r in self.runs(domain) if r[2] != "running"]) < count:
            time.sleep(0.3)

    def runs(self, domain):
        return self.rows("SELECT action, event, outcome FROM esign_automation_runs WHERE site_domain = ? ORDER BY action", (domain,))

    def test_151_automations_are_validated_audited_and_only_the_owners(self):
        token, domain = self.page_site()
        other, _ = self.page_site()
        self.add_auto(token, domain, "signed", "email", {"to": []}, 422)
        self.add_auto(token, domain, "signed", "email", {"to": ["office"], "office_email": "not-an-address"}, 422)
        self.add_auto(token, domain, "pending", "email", {"to": ["signer"]}, 422)
        self.add_auto(token, domain, "signed", "stage", {"status": "lost"}, 422)                      # lost/archived are never set by an automation
        self.add_auto(token, domain, "signed", "stage", {"tag": "Bad Tag"}, 422)
        self.add_auto(token, domain, "signed", "stage", {}, 422)
        self.add_auto(token, domain, "signed", "call", {"url": "ftp://x.example/a"}, 422)
        self.add_auto(token, domain, "signed", "call", {"url": "https://"}, 422)
        self.add_auto(token, domain, "signed", "reminder", {"after_days": 3, "max": 1}, 422)         # a reminder belongs to the pending event
        self.add_auto(token, domain, "pending", "reminder", {"after_days": 0, "max": 1}, 422)
        self.add_auto(token, domain, "pending", "reminder", {"after_days": 3, "max": 9}, 422)
        self.add_auto(token, domain, "bogus", "email", {"to": ["signer"]}, 422)
        a = self.add_auto(token, domain, "signed", "email", {"to": ["signer", "office"], "office_email": "escritorio@example.test"})
        self.add_auto(token, domain, "pending", "reminder", {"after_days": 3, "max": 2})
        self.add_auto(token, domain, "pending", "reminder", {"after_days": 5, "max": 1}, 409)         # one reminder per site
        status, data = call("GET", self.auto_url(domain), token=token, port=PORT)
        self.assertEqual(status, 200, data)
        self.assertEqual(len(data["automations"]), 2)
        self.assertTrue(data["email_ready"])
        self.assertEqual(len(data["call_secret"]), 40)
        self.assertEqual(call("PUT", self.auto_url(domain, "/" + a), {"enabled": False}, token, port=PORT)[0], 200)
        self.assertFalse([x for x in call("GET", self.auto_url(domain), token=token, port=PORT)[1]["automations"] if x["id"] == a][0]["enabled"])
        self.assertIn(call("GET", self.auto_url(domain), token=other, port=PORT)[0], (403, 404))
        self.assertIn(call("DELETE", self.auto_url(domain, "/" + a), token=other, port=PORT)[0], (403, 404))
        self.assertEqual(call("DELETE", self.auto_url(domain, "/" + a), token=token, port=PORT)[0], 200)
        audit = [r[0] for r in self.rows("SELECT outcome FROM crm_audit WHERE site = ? AND action = 'esign_automation_config' ORDER BY id", (domain,))]
        self.assertEqual(audit, ["created", "created", "updated", "removed"])

    def test_152_when_the_request_is_signed_the_signer_and_the_office_are_told_once_and_the_record_moves_forward(self):
        token, domain = self.page_site()
        FakeSmtp.mails.clear()
        self.add_auto(token, domain, "signed", "email", {"to": ["signer", "office"], "office_email": "escritorio@example.test"})
        self.add_auto(token, domain, "signed", "stage", {"status": "qualified", "tag": "procuracao-assinada"})
        doc = self.page_request(domain, dados={"cpf": "529.982.247-25"})
        Stub.docs[doc] = "signed"
        self.assertEqual(self.webhook(domain, doc)[0], 200)
        self.assertEqual(self.webhook(domain, doc)[0], 200)                                           # a repeated delivery
        self.settle(domain, "signed")
        time.sleep(4)                                                                                  # the periodic check (3 s here) sees the signed request too
        recipients = sorted(t for m in FakeSmtp.mails for t in m["to"])
        self.assertEqual(recipients, ["escritorio@example.test", "maria@example.com"])                 # once each, whoever noticed the change
        everything = "".join(m["data"] for m in FakeSmtp.mails)
        self.assertIn("Procuração - Maria", everything)
        self.assertNotIn("529.982.247-25", everything)
        self.assertNotIn("sign_url", everything)
        status, rec = self.rows("SELECT status, tags FROM crm_records WHERE site_domain = ? AND form_id = 'esign'", (domain,))[0], None
        self.assertEqual(status, ("qualified", "procuracao-assinada"))
        self.assertEqual(self.runs(domain), [("email", "signed", "ok"), ("stage", "signed", "ok")])
        edits = [r[0] for r in self.rows("SELECT detail FROM crm_audit WHERE site = ? AND action = 'crm_edit'", (domain,))]
        self.assertEqual(len(edits), 1)
        self.assertIn("status=new>qualified", edits[0])

    def test_153_a_refusal_runs_only_the_refusal_automations_and_the_stage_never_goes_back_or_leaves_lost(self):
        token, domain = self.page_site()
        FakeSmtp.mails.clear()
        self.add_auto(token, domain, "refused", "email", {"to": ["office"], "office_email": "escritorio@example.test"})
        self.add_auto(token, domain, "signed", "email", {"to": ["signer"]})
        self.add_auto(token, domain, "refused", "stage", {"status": "contacted"})
        doc = self.page_request(domain)
        conn = self.db()
        conn.execute("UPDATE crm_records SET status = 'qualified' WHERE site_domain = ?", (domain,))      # the owner already moved it further
        conn.commit(); conn.close()
        Stub.docs[doc] = "refused"
        self.assertEqual(self.webhook(domain, doc)[0], 200)
        self.settle(domain, "refused")
        self.wait_runs(domain, 2)
        self.assertEqual([m["to"] for m in FakeSmtp.mails], [["escritorio@example.test"]])
        self.assertIn("recusado", FakeSmtp.mails[0]["data"])
        self.assertEqual(self.rows("SELECT status FROM crm_records WHERE site_domain = ?", (domain,))[0][0], "qualified")
        doc2 = self.page_request(domain)
        conn = self.db()
        conn.execute("UPDATE crm_records SET status = 'lost' WHERE site_domain = ? AND id IN (SELECT record_id FROM esign_requests WHERE external_id = ?)", (domain, doc2))
        conn.commit(); conn.close()
        Stub.docs[doc2] = "refused"
        self.webhook(domain, doc2)
        self.settle(domain, "refused")
        self.wait_runs(domain, 4)
        self.assertEqual({r[0] for r in self.rows("SELECT status FROM crm_records WHERE site_domain = ?", (domain,))}, {"qualified", "lost"})

    def test_154_the_next_step_is_called_with_a_signature_and_only_identifiers(self):
        token, domain = self.page_site()
        Receiver.calls.clear(); Receiver.statuses[:] = [503]
        self.add_auto(token, domain, "signed", "call", {"url": f"http://127.0.0.1:{RECEIVER_PORT}/proximo"})
        secret = call("GET", self.auto_url(domain), token=token, port=PORT)[1]["call_secret"]
        doc = self.page_request(domain, dados={"cpf": "529.982.247-25", "nome": "Maria Souza"})
        Stub.docs[doc] = "signed"
        self.assertEqual(self.webhook(domain, doc)[0], 200)
        deadline = time.time() + 15
        while time.time() < deadline and len(Receiver.calls) < 2:
            time.sleep(0.3)
        self.assertEqual(len(Receiver.calls), 2)                                                       # the first try got 503, the second 200
        import hashlib
        import hmac
        got = Receiver.calls[-1]
        self.assertEqual(got["sig"], "sha256=" + hmac.new(secret.encode(), got["body"], hashlib.sha256).hexdigest())
        body = json.loads(got["body"])
        self.assertEqual(sorted(body), ["at", "event", "record", "request", "site", "state"])
        self.assertEqual((body["event"], body["state"], body["site"]), ("signed", "signed", domain))
        self.assertNotIn(b"529.982", got["body"]); self.assertNotIn(b"Maria", got["body"])
        self.settle(domain, "signed")
        deadline = time.time() + 10
        while time.time() < deadline and self.runs(domain) != [("call", "signed", "ok")]:
            time.sleep(0.3)
        self.assertEqual(self.runs(domain), [("call", "signed", "ok")])

    def test_155_a_receiver_that_refuses_is_not_retried_and_one_failing_action_does_not_stop_the_others(self):
        token, domain = self.page_site()
        Receiver.calls.clear(); Receiver.statuses[:] = [404]
        FakeSmtp.mails.clear()
        self.add_auto(token, domain, "signed", "call", {"url": f"http://127.0.0.1:{RECEIVER_PORT}/nada"})
        self.add_auto(token, domain, "signed", "stage", {"tag": "assinado"})
        doc = self.page_request(domain)
        Stub.docs[doc] = "signed"
        self.webhook(domain, doc)
        self.settle(domain, "signed")
        deadline = time.time() + 10
        while time.time() < deadline and len(self.runs(domain)) < 2:
            time.sleep(0.3)
        self.assertEqual(len(Receiver.calls), 1)
        self.assertEqual(self.runs(domain), [("call", "signed", "failed: receiver answered 404"), ("stage", "signed", "ok")])
        self.assertEqual(self.rows("SELECT tags FROM crm_records WHERE site_domain = ?", (domain,))[0][0], "assinado")
        self.assertEqual(len(self.rows("SELECT id FROM crm_attachments WHERE site_domain = ? AND field_key = 'esign'", (domain,))), 1)   # the signed PDF was stored all the same

    def test_156_a_reminder_goes_after_the_wait_up_to_the_maximum_and_stops_when_signed_or_unsubscribed(self):
        token, domain = self.page_site()
        FakeSmtp.mails.clear()
        self.add_auto(token, domain, "pending", "reminder", {"after_days": 1, "max": 2})
        doc = self.page_request(domain)
        other = self.page_request(domain, signer={"name": "Joao Lima", "email": "joao@example.test"})
        def age(days):
            conn = self.db()
            conn.execute("UPDATE esign_requests SET created_epoch = created_epoch - ?, last_reminder_epoch = CASE WHEN last_reminder_epoch > 0 THEN last_reminder_epoch - ? ELSE 0 END WHERE site_domain = ?", (days * 86400, days * 86400, domain))
            conn.commit(); conn.close()
        def sent():
            return sorted(t for m in FakeSmtp.mails for t in m["to"])
        time.sleep(4)
        self.assertEqual(sent(), [])                                                                    # nothing is due yet
        age(2)
        deadline = time.time() + 15
        while time.time() < deadline and len(sent()) < 2:
            time.sleep(0.3)
        self.assertEqual(sent(), ["joao@example.test", "maria@example.com"])
        text = "".join(m["data"] for m in FakeSmtp.mails)
        self.assertRegex(text, r"https://app\.zapsign\.example/sign/doc\d+")                          # the signing link comes along
        link = re.search(r"https://plataforma\.example\.test(/api/esign/[^\s]+/unsubscribe\.[0-9a-f]+\.[0-9a-f]+)", text)
        self.assertTrue(link, text)
        # Joao unsubscribes; Maria signs: neither gets the second reminder, whatever time passes
        unsub = [m for m in FakeSmtp.mails if "joao@example.test" in m["to"]][0]["data"]
        path = re.search(r"https://plataforma\.example\.test(/api/esign/[^\s]+/unsubscribe\.[0-9a-f]+\.[0-9a-f]+)", unsub).group(1)
        status, _, page = raw_call("GET", path, port=PORT)                                              # an e-mail link carries no Origin
        self.assertEqual(status, 200)
        self.assertIn("Lembretes cancelados", page)
        self.assertEqual(raw_call("GET", path[:-3] + "000", port=PORT)[0], 404)                         # a forged link does nothing
        Stub.docs[doc] = "signed"
        self.webhook(domain, doc)
        self.settle(domain, "signed")
        FakeSmtp.mails.clear()
        age(2)
        time.sleep(5)
        self.assertEqual(sent(), [])
        self.assertEqual(self.rows("SELECT unsubscribed FROM esign_requests WHERE site_domain = ? AND state = 'pending'", (domain,)), [(1,)])

    def test_157_the_maximum_of_reminders_is_respected(self):
        token, domain = self.page_site()
        FakeSmtp.mails.clear()
        self.add_auto(token, domain, "pending", "reminder", {"after_days": 1, "max": 2})
        self.page_request(domain)
        for _ in range(3):
            conn = self.db()
            conn.execute("UPDATE esign_requests SET created_epoch = created_epoch - 172800, last_reminder_epoch = CASE WHEN last_reminder_epoch > 0 THEN last_reminder_epoch - 172800 ELSE 0 END WHERE site_domain = ?", (domain,))
            conn.commit(); conn.close()
            time.sleep(5)
        self.assertEqual(len(FakeSmtp.mails), 2)
        self.assertEqual(self.rows("SELECT reminders_sent FROM esign_requests WHERE site_domain = ?", (domain,)), [(2,)])

    def test_158_without_a_mail_server_the_failure_is_recorded_and_the_other_actions_still_run(self):
        token, domain = self.page_site()
        self.add_auto(token, domain, "signed", "email", {"to": ["signer"]})
        self.add_auto(token, domain, "signed", "stage", {"tag": "assinado"})
        FakeSmtp.mails.clear()
        self.smtp.shutdown(); self.smtp.server_close()                                                  # the mail server goes away
        try:
            doc = self.page_request(domain)
            Stub.docs[doc] = "signed"
            self.webhook(domain, doc)
            self.settle(domain, "signed")
            deadline = time.time() + 15
            while time.time() < deadline and (len(self.runs(domain)) < 2 or any(r[2] == "running" for r in self.runs(domain))):   # a run is claimed first, its result comes after the failed delivery
                time.sleep(0.3)
        finally:
            type(self).smtp = FakeSmtp(("127.0.0.1", SMTP_FAKE_PORT), FakeSmtp.Handler)
            threading.Thread(target=self.smtp.serve_forever, daemon=True).start()
        self.assertEqual(self.runs(domain), [("email", "signed", "failed: delivery"), ("stage", "signed", "ok")])
        self.assertEqual(sorted(self.rows("SELECT outcome FROM crm_audit WHERE site = ? AND action = 'esign_automation'", (domain,))), [("failed",), ("ok",)])   # the order depends on how long the failed delivery takes

    def template_body(self, tid, values, **over):
        body = {"signer": {"name": "Maria Souza", "email": "maria@example.com"}, "consent": True, "template": {"id": tid, "values": values}}
        body.update(over)
        return body

    def sent_word_xml(self):
        return zipfile.ZipFile(io.BytesIO(base64.b64decode(Stub.last_body["base64_docx"]))).read("word/document.xml").decode("utf-8")

    def test_159_the_page_sends_only_the_values_and_the_edge_fills_the_template_for_the_provider(self):
        token, domain = self.page_site()
        tid = self.library_template(token, domain, "procuracao-pf")
        values = {"NOME": "joão da silva", "CPF": "111.222.333-44", "ESTADO_CIVIL": "casado", "PROFISSAO": "A & B <eng>", "MUNICIPIO": "Maceió",
                  "PROCURADOR": "Dra. Ana", "PODERES": "foro em geral\nrecursos", "FORA_DO_MODELO": "{{CPF}}", "RG": "  "}
        status, data = self.visitor(domain, "POST", "document", self.template_body(tid, values, template={"id": tid, "values": values, "upper": ["NOME"]}))
        self.assertEqual(status, 201, data)
        self.assertRegex(data["sign_url"], r"^https://app\.zapsign\.example/sign/doc\d+$")
        xml = self.sent_word_xml()
        self.assertIn("JOÃO DA SILVA", xml)                       # upper-cased on request
        self.assertIn("111.222.333-44", xml)
        self.assertIn("A &amp; B &lt;eng&gt;", xml)               # escaped
        self.assertIn("foro em geral</w:t><w:br/>", xml)          # a line break becomes a Word line break
        self.assertNotIn("{{NOME}}", xml)
        self.assertNotIn("FORA_DO_MODELO", xml)                   # a key the template does not have is dropped
        self.assertEqual(xml.count("{{"), 0)
        self.assertEqual(self.rows("SELECT state FROM esign_requests WHERE site_domain = ?", (domain,)), [("pending",)])
        # the owner is told which markers stayed empty (names only, never values)
        note = self.rows("SELECT outcome, detail FROM crm_audit WHERE site = ? AND action = 'esign_template_fill'", (domain,))
        self.assertEqual(note[0][0], "ok")
        self.assertIn("RG", note[0][1])
        self.assertIn("BAIRRO", note[0][1])
        self.assertNotIn("111.222", note[0][1])
        self.assertNotIn("silva", note[0][1].lower())

    def test_160_a_request_with_a_template_is_refused_when_it_is_not_clearly_one_of_the_two_formats(self):
        token, domain = self.page_site()
        tid = self.library_template(token, domain, "termo-lgpd")
        ok = {"NOME": "Maria"}
        both = self.template_body(tid, ok, document={"name": "x", "pdf_b64": base64.b64encode(PDF).decode()})
        neither = self.template_body(tid, ok)
        del neither["template"]
        cases = {"both formats": (both, "esign_file_invalid"), "neither format": (neither, "esign_file_invalid"),
                 "unknown template": (self.template_body("0" * 32, ok), "esign_template_invalid"),
                 "id that is not an id": (self.template_body("../../etc", ok), "esign_template_invalid"),
                 "values that are not text": (self.template_body(tid, {"NOME": 5}), "esign_template_invalid"),
                 "values that are a list": (self.template_body(tid, ["NOME"]), "esign_template_invalid")}
        for label, (body, code) in cases.items():
            status, data = self.visitor(domain, "POST", "document", body)
            self.assertEqual((status, data.get("code")), (422, code), label)
        self.no_new_records(domain)

    def test_161_a_template_of_another_site_is_never_used(self):
        token, domain = self.page_site()
        other_token, other = self.page_site()
        tid = self.library_template(other_token, other, "termo-lgpd")
        status, data = self.visitor(domain, "POST", "document", self.template_body(tid, {"NOME": "Maria"}))
        self.assertEqual((status, data["code"]), (422, "esign_template_invalid"))
        self.no_new_records(domain)

    # ---- a page that only declares its wiring with attributes; the platform's script does the rest (ai-edit-reaches-desmultado-quality) ----
    def wired_page(self, token, domain, tid, body, send_extra=""):
        page = ('<!doctype html><html lang="pt-BR"><head><meta charset="utf-8"><title>Procuração</title></head><body><main>'
                '<select id="tipo" name="tipo"><option value="pf">Pessoa física</option><option value="pj">Empresa</option></select>'
                + body + f'<input id="email" type="email"><button id="go" data-esign-send="{tid}" data-esign-name-from="#nome, #responsavel" '
                'data-esign-email-from="#email" data-esign-mode-from="#tipo" data-esign-message="#msg"' + send_extra + '>Assinar procuração</button>'
                '<div id="msg"></div><div id="pv"></div></main></body></html>')
        with open(os.path.join(OUTPUT, domain, "index.html"), "w", encoding="utf-8") as fh:
            fh.write(page)
        self.assertEqual(self.configure(token, domain, pages=["index.html"])[0], 200)    # saving the provider again puts the script on the page
        html = open(os.path.join(OUTPUT, domain, "index.html"), encoding="utf-8").read()
        self.assertEqual(html.count('<script src="esign-wire.js" defer></script>'), 1)
        self.assertTrue(os.path.isfile(os.path.join(OUTPUT, domain, "esign-wire.js")))

    PF_BINDS = "".join(f'<input id="{k.lower()}" data-esign-bind="{k}"{up}>' for k, up in (
        ("NOME", ' data-esign-case="upper"'), ("CPF", ""), ("RG", ""), ("ESTADO_CIVIL", ""), ("PROFISSAO", ""), ("ENDERECO", ""), ("BAIRRO", ""),
        ("MUNICIPIO", ""), ("UF", ""), ("CEP", ""))) + (
        '<input type="hidden" data-esign-bind="PROCURADOR" data-esign-value="Joana Advogada"><textarea id="poderes" data-esign-bind="PODERES"></textarea>'
        '<input type="file" id="cnh" data-esign-attach="cnh" required><input type="file" id="qsa" data-esign-attach="qsa" data-esign-when="pj">')
    WIRED_VALUES = {"tipo": "pf", "nome": "maria souza", "cpf": "529.982.247-25", "rg": "1234567", "estado_civil": "solteira", "profissao": "analista",
                    "endereco": "Rua das Flores, 10", "bairro": "Centro", "municipio": "Curitiba", "uf": "PR", "cep": "80730-360",
                    "poderes": "representar em juízo", "email": "maria@example.com"}

    def pdf_file(self, name="cnh.pdf"):
        import tempfile
        path = os.path.join(tempfile.mkdtemp(prefix="wire-"), name)
        with open(path, "wb") as fh:
            fh.write(PDF)
        self.addCleanup(_shutil.rmtree, os.path.dirname(path), True)
        return path

    def run_wired(self, domain, values, files, **extra):
        scenario = {"expect": "page_redirect", "mode": "wire", "button_id": "go", "status_id": "msg", "preview_id": "pv", "page_values": values, "upload_files": files}
        scenario.update(extra)
        return self.drive(domain, scenario)

    def test_162_a_page_that_only_declares_its_wiring_fills_the_template_attaches_the_file_and_goes_to_the_provider(self):
        if not CHROME or not NODE:
            self.skipTest("Chrome and Node are needed to drive the page")
        token, domain = self.page_site()
        tid = self.library_template(token, domain, "procuracao-pf")
        self.wired_page(token, domain, tid, self.PF_BINDS)
        before = Stub.counter
        out = self.run_wired(domain, self.WIRED_VALUES, {"cnh": self.pdf_file(), "qsa": self.pdf_file("qsa.pdf")})
        self.assertEqual(len(out["opened"]), 1, out)
        self.assertRegex(out["opened"][0], r"^https://app\.zapsign\.example/sign/doc\d+$")
        self.assertEqual(Stub.counter, before + 1)
        text = self.word_text(Stub.last_body["base64_docx"])
        for expected in ("MARIA SOUZA", "529.982.247-25", "Rua das Flores, 10", "Curitiba", "80730-360", "Joana Advogada", "representar em juízo"):
            self.assertIn(expected, text)
        self.assertNotIn("{{", text)
        self.assertEqual(Stub.last_body["signers"][0]["email"], "maria@example.com")
        record = self.rows("SELECT id FROM crm_records WHERE site_domain = ? AND form_id = 'esign' ORDER BY created_epoch DESC", (domain,))[0][0]
        kept = sorted(r[0] for r in self.rows("SELECT field_key FROM crm_attachments WHERE site_domain = ? AND record_id = ?", (domain, record)))
        self.assertEqual(kept, ["cnh"])                       # the QSA field only counts in the "pj" mode, so the file chosen there is left out

    def test_163_a_wrong_or_missing_value_stops_the_sending_with_a_message_in_the_error_colour(self):
        if not CHROME or not NODE:
            self.skipTest("Chrome and Node are needed to drive the page")
        token, domain = self.page_site()
        tid = self.library_template(token, domain, "procuracao-pf")
        self.wired_page(token, domain, tid, self.PF_BINDS)
        before = Stub.counter
        out = self.run_wired(domain, dict(self.WIRED_VALUES, cpf="111.111.111-11", poderes=""), {})
        self.assertEqual(out["opened"], [])
        self.assertEqual(Stub.counter, before)
        said = out["steps"]["status_text"]
        self.assertIn("CPF (CPF inválido)", said)
        self.assertIn("Poderes concedidos (obrigatório)", said)
        self.assertRegex(out["steps"]["status_class"], r"\berr\b")
        out = self.run_wired(domain, self.WIRED_VALUES, {})                 # everything typed, but the required file was not chosen
        self.assertEqual(out["opened"], [])
        self.assertIn("(envie o arquivo)", out["steps"]["status_text"])
        self.assertEqual(Stub.counter, before)

    def test_164_the_mode_of_the_page_decides_which_fields_and_files_count(self):
        if not CHROME or not NODE:
            self.skipTest("Chrome and Node are needed to drive the page")
        token, domain = self.page_site()
        tid = self.library_template(token, domain, "contrato-servicos")
        body = "".join(f'<input id="{k.lower()}" data-esign-bind="{k}"{w}>' for k, w in (
            ("NOME", ' data-esign-when="pf"'), ("CPF", ' data-esign-when="pf"'), ("RAZAO_SOCIAL", ' data-esign-when="pj"'), ("CNPJ", ' data-esign-when="pj"'),
            ("ENDERECO", ""), ("MUNICIPIO", ""), ("CONTRATADA", ""), ("VALOR", ""), ("PRAZO", ""))) + (
            '<textarea id="servico" data-esign-bind="SERVICO"></textarea><input id="responsavel">'
            '<input type="file" id="qsa" data-esign-attach="qsa" data-esign-when="pj" required>')
        self.wired_page(token, domain, tid, body)
        values = {"tipo": "pj", "razao_social": "Empresa Exemplo", "cnpj": "11.222.333/0001-81", "endereco": "Av. Central, 100", "municipio": "Curitiba",
                  "contratada": "Servicos Ltda", "valor": "1000", "prazo": "12", "servico": "consultoria", "responsavel": "Carlos Diretor", "email": "carlos@example.com"}
        before = Stub.counter
        out = self.run_wired(domain, values, {"qsa": self.pdf_file("qsa.pdf")})
        self.assertEqual(len(out["opened"]), 1, out)             # NOME and CPF are for the "pf" mode and are not asked for in "pj"
        self.assertEqual(Stub.counter, before + 1)
        text = self.word_text(Stub.last_body["base64_docx"])
        self.assertIn("Empresa Exemplo", text)
        self.assertIn("11.222.333/0001-81", text)
        self.assertEqual(Stub.last_body["signers"][0]["name"], "Carlos Diretor")
        record = self.rows("SELECT id FROM crm_records WHERE site_domain = ? AND form_id = 'esign' ORDER BY created_epoch DESC", (domain,))[0][0]
        self.assertEqual([r[0] for r in self.rows("SELECT field_key FROM crm_attachments WHERE site_domain = ? AND record_id = ?", (domain, record))], ["qsa"])

    # ---- reading of personal documents (platform-document-reading) ----
    READ_FIELDS = {"nome": "MARIA SOUZA SIGILOSA", "cpf": "52998224725", "nascimento": "3/4/1990", "cnh": "01234567890", "categoria": "b", "validade": "01/02/2030"}

    def read_body(self, kind="cnh", mime="application/pdf", raw=PDF, **over):
        body = {"type": kind, "consent": True, "file": {"mime": mime, "b64": base64.b64encode(raw).decode()}}
        body.update(over)
        return body

    def reading_url(self, domain):
        return f"/api/sites/{domain}/crm/esign/reading"

    def reading_site(self, on=True):
        token, domain = self.page_site()
        if on:
            self.assertEqual(call("PUT", self.reading_url(domain), {"enabled": True}, token, port=PORT)[0], 200)
        return token, domain

    def test_165_reading_is_off_until_the_owner_turns_it_on_and_only_the_owner_can(self):
        token, domain = self.reading_site(on=False)
        status, data = self.visitor(domain, "POST", "read", self.read_body())
        self.assertEqual((status, data["code"]), (409, "esign_read_off"))
        self.assertEqual(len(FakeVision.seen), 0)
        status, cfg = call("GET", self.reading_url(domain), token=token, port=PORT)
        self.assertEqual((status, cfg["enabled"], cfg["reads"], cfg["ai_enabled"]), (200, False, 0, True))
        self.assertIn(call("PUT", self.reading_url(domain), {"enabled": True}, port=PORT)[0], (401, 403))
        self.assertEqual(call("PUT", self.reading_url(domain), {"enabled": "yes"}, token, port=PORT)[0], 422)
        self.assertEqual(call("PUT", self.reading_url(domain), {"enabled": True}, token, port=PORT)[1]["enabled"], True)
        self.assertEqual(call("PUT", self.reading_url(domain), {"enabled": False}, token, port=PORT)[1]["enabled"], False)
        outcomes = [r[0] for r in self.rows("SELECT outcome FROM crm_audit WHERE site = ? AND action = 'esign_reading_config' ORDER BY id", (domain,))]
        self.assertEqual(outcomes, ["enabled", "disabled"])

    def test_166_a_document_is_read_into_checked_fields_and_nothing_read_is_kept(self):
        token, domain = self.reading_site()
        FakeVision.fields = dict(self.READ_FIELDS, extra="x")
        status, data = self.visitor(domain, "POST", "read", self.read_body())
        self.assertEqual(status, 200, data)
        self.assertEqual(data["fields"], {"nome": "MARIA SOUZA SIGILOSA", "cpf": "529.982.247-25", "nascimento": "03/04/1990", "cnh": "01234567890",
                                          "categoria": "B", "validade": "01/02/2030"})
        sent = FakeVision.seen[0]
        self.assertEqual(sent["messages"][0]["content"][0]["type"], "document")                    # the PDF went as the provider's document block
        self.assertEqual(sent["tool_choice"], {"type": "tool", "name": "report_fields"})
        cfg = call("GET", self.reading_url(domain), token=token, port=PORT)[1]
        self.assertEqual(cfg["reads"], 1)
        self.assertGreater(cfg["cost_usd"], 0)
        note = self.rows("SELECT outcome, detail FROM crm_audit WHERE site = ? AND action = 'esign_read'", (domain,))
        self.assertEqual(note[0][0], "ok")
        self.assertRegex(note[0][1], r"^type=cnh cost=0\.\d+$")
        everywhere = json.dumps(self.rows("SELECT * FROM crm_audit WHERE site = ?", (domain,)))
        logged = open(self.log, encoding="utf-8", errors="replace").read() + open(os.path.join(self.workdir, "llm_usage.jsonl"), encoding="utf-8").read()
        for secret in ("SIGILOSA", "529.982.247", "52998224725", base64.b64encode(PDF).decode()):
            self.assertNotIn(secret, everywhere)
            self.assertNotIn(secret, logged)
        self.assertEqual(self.rows("SELECT COUNT(*) FROM crm_records WHERE site_domain = ?", (domain,)), [(0,)])   # nothing was stored as a record either

    def test_167_what_is_not_a_clear_request_never_reaches_the_provider(self):
        token, domain = self.reading_site()
        cases = {"no consent": (self.read_body(consent=False), "esign_read_consent_required"), "consent as text": (self.read_body(consent="true"), "esign_read_consent_required"),
                 "unknown type": (self.read_body(kind="rg"), "esign_read_type_invalid"),
                 "mime not accepted": (self.read_body(mime="image/gif", raw=b"GIF89a.."), "esign_read_file_invalid"),
                 "png that is a pdf": (self.read_body(mime="image/png"), "esign_read_file_invalid"),
                 "word that is not": (self.read_body(mime="application/vnd.openxmlformats-officedocument.wordprocessingml.document", raw=b"PK\x03\x04x"), "esign_read_file_invalid"),
                 "empty file": (self.read_body(raw=b""), "esign_read_file_invalid"),
                 "not an object": ([1], "esign_read_file_invalid")}
        for label, (body, code) in cases.items():
            status, data = self.visitor(domain, "POST", "read", body)
            self.assertEqual((status, data.get("code")), (422, code), label)
        self.assertEqual(len(FakeVision.seen), 0)
        self.assertEqual(call("GET", self.reading_url(domain), token=token, port=PORT)[1]["reads"], 0)

    def test_168_a_provider_that_fails_the_ai_off_or_the_budget_gone_say_so_with_a_fixed_code(self):
        token, domain = self.reading_site()
        FakeVision.status = 500
        status, data = self.visitor(domain, "POST", "read", self.read_body())
        self.assertEqual((status, data["code"]), (502, "esign_reading_failed"))
        self.assertNotIn("SEGREDO", json.dumps(data))                                              # the provider's own text never reaches the page
        FakeVision.status = 200
        FakeVision.fields = {"nome": "Ana"}
        with open(self.budget_file, "w", encoding="utf-8") as fh:                                  # this month's budget is already spent
            json.dump({"month": time.strftime("%Y-%m"), "spent_usd": 999.0}, fh)
        before = len(FakeVision.seen)
        status, data = self.visitor(domain, "POST", "read", self.read_body())
        self.assertEqual((status, data["code"]), (503, "esign_reading_unavailable"))
        self.assertEqual(len(FakeVision.seen), before)                                             # not even asked
        os.unlink(self.budget_file)
        self.assertEqual(self.visitor(domain, "POST", "read", self.read_body())[0], 200)           # and it works again when the budget does
        self.assertEqual(call("GET", self.reading_url(domain), token=token, port=PORT)[1]["reads"], 1)   # only the successful one is counted

    def test_169_one_visitor_cannot_read_without_limit_and_the_failed_attempts_count(self):
        token, domain = self.reading_site()
        FakeVision.fields = {"nome": "Ana"}
        codes = [self.visitor(domain, "POST", "read", self.read_body())[0] for _ in range(7)]       # ESIGN_READ_HOURLY is 6 in this suite
        self.assertEqual(codes, [200] * 6 + [429])
        status, data = self.visitor(domain, "POST", "read", self.read_body())
        self.assertEqual((status, data["code"]), (429, "esign_read_rate_limited"))
        self.assertEqual(len(FakeVision.seen), 6)
        denied = self.rows("SELECT outcome FROM crm_audit WHERE site = ? AND action = 'esign_read' AND outcome = 'denied'", (domain,))
        self.assertGreaterEqual(len(denied), 1)

    def test_170_the_page_asks_for_the_visitors_agreement_reads_and_fills_only_empty_fields(self):
        if not CHROME or not NODE:
            self.skipTest("Chrome and Node are needed to drive the page")
        token, domain = self.reading_site()
        tid = self.library_template(token, domain, "procuracao-pf")
        body = ('<input id="nome" data-esign-bind="NOME" data-esign-read="cnh.nome"><input id="cpf" data-esign-bind="CPF" data-esign-read="cnh.cpf">'
                '<input id="rg" data-esign-bind="RG"><input type="file" id="doc" data-esign-read-as="cnh">')
        self.wired_page(token, domain, tid, body)
        FakeVision.fields = {"nome": "Maria da CNH", "cpf": "52998224725"}
        pdf = self.pdf_file("cnh.pdf")
        steps = [{"op": "type", "selector": "#nome", "text": "Ana Digitada"},
                 {"op": "upload", "selector": "#doc", "file": pdf},
                 {"op": "snapshot", "key": "before_agreement", "expr": "document.getElementById('msg').textContent"},
                 {"op": "snapshot", "key": "reads_before", "expr": "document.querySelectorAll('.esign-read-consent input').length"},
                 {"op": "click", "selector": ".esign-read-consent input"},
                 {"op": "wait", "expr": "document.getElementById('cpf').value !== '' || /Não consegui|não está/.test(document.getElementById('msg').textContent)"},
                 {"op": "snapshot", "key": "after", "expr": "({nome: nome.value, cpf: cpf.value, msg: msg.textContent, cls: msg.className, filled: [...document.querySelectorAll('.esign-read-filled')].map(e => e.id)})"}]
        out = self.drive(domain, {"expect": "page_redirect", "mode": "wire", "button_id": "go", "status_id": "msg", "preview_id": "pv", "page_values": {}, "no_click": True, "pre_steps": steps})
        self.assertIn("Marque a caixa", out["steps"]["before_agreement"])
        self.assertEqual(out["steps"]["reads_before"], 1)
        self.assertEqual(len(FakeVision.seen), 1)                                                  # nothing was sent before the visitor agreed, and one reading after
        after = out["steps"]["after"]
        self.assertEqual(after["nome"], "Ana Digitada")                                            # what the visitor typed is kept
        self.assertEqual(after["cpf"], "529.982.247-25")
        self.assertEqual(after["filled"], ["cpf"])
        self.assertIn("Pronto", after["msg"])
        self.assertRegex(after["cls"], r"\bok\b")

    # ---- the "Desmultado level" scenarios, driven in Chrome (openspec: ai-edit-reaches-desmultado-quality, 6.2) ----
    def test_171_wiring_scenarios_the_finished_page_fills_the_word_attaches_the_files_and_goes_to_the_provider(self):
        """Each scenario's finished page (the reference solution, or the pages a live run produced: EVAL_WIRING_RESULTS=<folder with <id>.html>) is
        served by the edge and driven in Chrome: what reaches the provider as Word, the files kept on the record and the move to the signing page."""
        if not CHROME or not NODE:
            self.skipTest("Chrome and Node are needed to drive the page")
        import sys
        sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "ai-landing-engine", "tests"))
        import eval_wiring as ev
        results = os.environ.get("EVAL_WIRING_RESULTS", "")
        ran = 0
        for scenario in ev.SCENARIOS:
            spec = scenario.get("browser")
            if not spec or not ev.available(scenario):
                continue
            if results and not os.path.isfile(os.path.join(results, scenario["id"] + ".html")):
                continue
            with self.subTest(scenario["id"]):
                token, domain = self.page_site()
                real = {key: self.library_template(token, domain, key) for key in scenario["template"]}
                with ev.Site(scenario) as site:
                    if results:
                        with open(os.path.join(results, scenario["id"] + ".html"), encoding="utf-8") as fh:
                            html = fh.read()
                    else:
                        ev.run_steps(site, scenario["golden"])
                        html = site.read()
                for key, tid in real.items():                                       # the engine's stand-in ids become the ones this site really has
                    html = html.replace(ev.template_id(key), tid)
                with open(os.path.join(OUTPUT, domain, "index.html"), "w", encoding="utf-8") as fh:
                    fh.write(html)
                self.assertEqual(self.configure(token, domain, pages=["index.html"])[0], 200)    # saving the provider puts the platform's script on the page
                self.assertTrue(os.path.isfile(os.path.join(OUTPUT, domain, "esign-wire.js")))
                files = {k.lstrip("#"): self.pdf_file(k.lstrip("#") + ".pdf") for k in spec.get("files", {})}
                before = Stub.counter
                out = self.run_wired(domain, spec["values"], files, button_id=spec.get("button", "assinar"), preview_id="msg")
                self.assertEqual(len(out["opened"]), 1, (scenario["id"], out["steps"].get("status_text")))
                self.assertRegex(out["opened"][0], r"^https://app\.zapsign\.example/sign/doc\d+$")
                self.assertEqual(Stub.counter, before + 1)
                text = self.word_text(Stub.last_body["base64_docx"])
                for expected in spec["word"]:   # upper or lower case is the owner's choice and only some scenarios ask for it (their static check covers it)
                    self.assertIn(expected.lower(), text.lower(), scenario["id"])
                self.assertNotIn("{{", text)
                if spec.get("signer"):
                    self.assertEqual(Stub.last_body["signers"][0]["name"], spec["signer"])
                if "kept" in spec:
                    record = self.rows("SELECT id FROM crm_records WHERE site_domain = ? AND form_id = 'esign' ORDER BY created_epoch DESC", (domain,))[0][0]
                    self.assertEqual(sorted(r[0] for r in self.rows("SELECT field_key FROM crm_attachments WHERE site_domain = ? AND record_id = ?", (domain, record))), sorted(spec["kept"]))
                ran += 1
        self.assertGreaterEqual(ran, 1 if results else 6)

    def test_134_legal_entity_the_same_flow_with_the_company_and_its_representative(self):
        token, domain, jszip = self.signing_page_site()
        before = Stub.counter
        out = self.run_signing_page(domain, jszip, "pj", self.PJ_VALUES)
        steps = out["steps"]
        self.assertIn("Curitiba, data da assinatura digital.", steps["preview_text"])        # the company's own municipality (the outorgante), not the representative's
        self.assertNotIn("Palhoça", steps["preview_text"])
        self.assertIn("Transportes Alfa Ltda", steps["preview_text"])
        self.assertEqual(len(out["opened"]), 1, out)
        self.assertEqual(Stub.counter, before + 1)
        text = self.word_text(Stub.last_body["base64_docx"])
        for expected in ("Transportes Alfa Ltda", "12.345.678/0001-95", "CARLOS PEREIRA", "empresário", "987.654.321-00", "Avenida Brasil", "Rua Das Acácias", "Joinville", "89200-000"):
            self.assertIn(expected.lower(), text.lower(), expected)
        self.assertNotIn("Palhoça", text)
        self.assertNotIn("{{", text)
        self.assertEqual(Stub.last_body["signers"][0]["name"], "Carlos Pereira")           # the representative signs
        self.assertEqual(Stub.last_body["signers"][0]["email"], "carlos@example.com")
        place = re.search(r"Curitiba\s*,\s*data da assinatura digital", text)
        self.assertIsNotNone(place, "the place of the signature is the company's municipality")

    def test_135_the_preview_shows_the_typed_municipality_and_highlights_it_while_empty(self):
        token, domain, jszip = self.signing_page_site()
        values = dict(self.PF_VALUES, mun="")
        out = self.run_signing_page(domain, jszip, "pf", values, no_click=True)
        self.assertIn("município", out["steps"]["preview_missing"])                          # the yellow placeholder
        self.assertNotIn("Palhoça", out["steps"]["preview_text"])
        out = self.run_signing_page(domain, jszip, "pf", dict(self.PF_VALUES, mun="São José"), no_click=True)
        self.assertIn("São José, data da assinatura digital.", out["steps"]["preview_text"])

    def test_136_the_platform_button_stays_out_even_with_a_fixed_document_registered(self):
        token, domain, jszip = self.signing_page_site(with_fixed_document=True)
        page = call("GET", f"/site/{domain}/index.html", port=PORT)[1]
        self.assertIn("data-esign-open", page)                                               # the platform's block is active in the markup...
        out = self.run_signing_page(domain, jszip, "pf", self.PF_VALUES, no_click=True)
        self.assertFalse(out["steps"]["platform_button_shown"])                              # ...and the page hides it

    def test_137_without_a_provider_the_page_says_so_instead_of_sending_nowhere(self):
        if not os.path.isfile(self.SIGNING_PAGE) or not CHROME or not NODE or not self.real_jszip():
            self.skipTest("the signing page, Chrome, Node and a real jszip are needed")
        with open(self.SIGNING_PAGE, encoding="utf-8") as fh:
            token, domain = self.static_site(html=fh.read())                                 # no provider, so no block and no domain
        out = self.run_signing_page(domain, self.real_jszip(), "pf", self.PF_VALUES)
        self.assertEqual(out["steps"]["sign_domain"], "")
        self.assertEqual(out["opened"], [])
        self.assertEqual([a for a in out["api"] if "/document" in a], [])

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
