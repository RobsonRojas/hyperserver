"""Manual validation of the ZapSign adapter against the REAL ZapSign sandbox (openspec: add-e-signature-providers, 6.5).

Not part of CI: it needs a sandbox token and a person to open the signing link.

    ZAPSIGN_SANDBOX_TOKEN_FILE=~/.zapsign-sandbox-token \
    python3 -m unittest tests.zapsign_sandbox_check.Sandbox.test_flow

What it does, with the edge started locally and NO base-URL override (so the adapter talks to sandbox.api.zapsign.com.br):
  1. configures a test site with the ZapSign sandbox token, uploads a real one-page PDF, asks for a signature;
  2. checks the link, reads the document back directly and PRINTS the shape of the answer (field names and values of
     `status`, `signers[].status`, `signed_file`; never the token);
  3. waits (up to ZAPSIGN_WAIT_SECONDS, default 900) for a person to open the link and sign, while the edge's own
     reconciliation (every 15 s here) notices it and attaches the signed PDF; repeat with REFUSE=1 to see how a refusal looks.
The signing link is written to the path in ZAPSIGN_LINK_FILE (default /tmp/zapsign-sign-link.txt) as soon as it exists.
"""
from __future__ import annotations

import base64
import json
import os
import tempfile
import time
import unittest
import urllib.request

from tests.test_crm import BINARY, call, crm_token, page_for, start_edge, stop_edge
from tests.test_esign import PORT, EsignTests   # the helpers of the suite talk to this port, so the edge runs on it too


def one_page_pdf(text="Procuracao de teste (sandbox)"):
    """A small, valid one-page PDF (a real xref table), so the provider accepts it."""
    objs = [b"<< /Type /Catalog /Pages 2 0 R >>", b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
            b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] /Contents 4 0 R /Resources << /Font << /F1 5 0 R >> >> >>"]
    stream = f"BT /F1 18 Tf 72 760 Td ({text}) Tj ET\nBT /F1 12 Tf 72 700 Td (Assinatura do outorgante:) Tj ET".encode()
    objs.append(b"<< /Length %d >>\nstream\n" % len(stream) + stream + b"\nendstream")
    objs.append(b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>")
    out = b"%PDF-1.4\n"
    offsets = []
    for i, body in enumerate(objs, 1):
        offsets.append(len(out))
        out += b"%d 0 obj\n" % i + body + b"\nendobj\n"
    xref = len(out)
    out += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objs) + 1)
    for off in offsets:
        out += b"%010d 00000 n \n" % off
    out += b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (len(objs) + 1, xref)
    return out


def read_token():
    path = os.path.expanduser(os.environ.get("ZAPSIGN_SANDBOX_TOKEN_FILE", "~/.zapsign-sandbox-token"))
    token = os.environ.get("ZAPSIGN_SANDBOX_TOKEN", "")
    if not token and os.path.isfile(path):
        with open(path) as fh:
            token = fh.read().strip()
    return token


class Sandbox(EsignTests):
    @classmethod
    def setUpClass(cls):
        cls.token = read_token()
        if not cls.token:
            raise unittest.SkipTest("no sandbox token: set ZAPSIGN_SANDBOX_TOKEN or ZAPSIGN_SANDBOX_TOKEN_FILE")
        if not os.path.isfile(BINARY):
            raise unittest.SkipTest("edge_host binary not found")
        cls.workdir = tempfile.mkdtemp(prefix="zapsign-sandbox-")
        cls.log = os.path.join(cls.workdir, "edge.log")
        # No ESIGN_API_BASE_ZAPSIGN: the adapter must reach the real sandbox host.
        cls.proc = start_edge(PORT, cls.workdir, {"ESIGN_RECONCILE_SECONDS": "15"}, log_path=cls.log)
        cls.addClassCleanup(stop_edge, cls.proc)
        cls.port = PORT

    @classmethod
    def tearDownClass(cls):
        stop_edge(cls.proc)

    def setUp(self):
        pass

    def direct(self, doc_token):
        req = urllib.request.Request(f"https://sandbox.api.zapsign.com.br/api/v1/docs/{doc_token}/",
                                     headers={"Authorization": "Bearer " + self.token})
        with urllib.request.urlopen(req, timeout=30) as resp:
            return json.loads(resp.read())

    @staticmethod
    def shape(doc):
        signers = [{"status": s.get("status"), "keys": sorted(s.keys())} for s in doc.get("signers", [])]
        return {"status": doc.get("status"), "has_signed_file": bool(doc.get("signed_file")), "signers": signers, "doc_keys": sorted(doc.keys())}

    def test_flow(self):
        token, domain = self.owner_site()
        self.enable(token, domain)
        form = self.create_form(token, domain)
        page_token = crm_token(page_for(domain, port=PORT), form["id"])
        time.sleep(2.6)
        status, _, body = self.submit(domain, form["id"], self.contact(), page_token)
        self.assertEqual(status, 202, body)
        record = self.rows("SELECT id FROM crm_records WHERE site_domain = ?", (domain,))[0][0]
        self.owner_tokens[domain] = token

        put = call("PUT", f"/api/sites/{domain}/crm/esign", {"provider": "zapsign", "env": "sandbox", "credentials": {"api_token": self.token}, "pages": ["index.html"]}, token, port=PORT)
        self.assertEqual(put[0], 200, put)
        pdf = one_page_pdf()
        self.assertEqual(self.set_document(token, domain, pdf=pdf)[0], 200)
        signer = {"name": "Assinante de Teste", "email": os.environ.get("ZAPSIGN_SIGNER_EMAIL", "assinante.teste@example.com")}
        status, data = self.request(token, domain, record, pdf=pdf, signer=signer)
        print("\n[1] create ->", status, {k: (v if k != "sign_url" else "<link>") for k, v in data.items()})
        self.assertEqual(status, 201, data)
        self.assertTrue(data["sign_url"].startswith("https://"), data)
        host = data["sign_url"].split("/")[2]
        print("[1] signing link host:", host, "| path shape:", "/".join(["<seg>"] * (len(data["sign_url"].split("/")) - 3)))
        link_file = os.environ.get("ZAPSIGN_LINK_FILE", "/tmp/zapsign-sign-link.txt")
        with open(link_file, "w") as fh:
            fh.write(data["sign_url"] + "\n")
        print("[1] the signing link was written to", link_file)

        doc_token = self.rows("SELECT external_id FROM esign_requests WHERE site_domain = ?", (domain,))[0][0]
        print("[2] document read back directly ->", json.dumps(self.shape(self.direct(doc_token)), ensure_ascii=False))
        print("[2] state in the edge:", self.rows("SELECT state FROM esign_requests WHERE site_domain = ?", (domain,))[0][0])

        if os.environ.get("REFUSE_VIA_API"):
            # The company side refuses the document (POST /refuse/), as the owner could: no person needed. It also shows what the
            # provider's own answer looks like afterwards (status "recusado", the signer stays "link-opened").
            req = urllib.request.Request("https://sandbox.api.zapsign.com.br/api/v1/refuse/", method="POST",
                                         data=json.dumps({"doc_token": doc_token, "rejected_reason": "teste de recusa no sandbox", "notify_signer": False}).encode(),
                                         headers={"Authorization": "Bearer " + self.token, "Content-Type": "application/json"})
            with urllib.request.urlopen(req, timeout=30) as resp:
                print("[2b] refused through the API -> HTTP", resp.status)
        wait = int(os.environ.get("ZAPSIGN_WAIT_SECONDS", "900"))
        if not os.environ.get("REFUSE_VIA_API"):
            print(f"[3] open the link and {'REFUSE' if os.environ.get('REFUSE') else 'SIGN'} the document; waiting up to {wait} s ...", flush=True)
        deadline = time.time() + wait
        last = ""
        while time.time() < deadline:
            state, pending = self.rows("SELECT state, attach_pending FROM esign_requests WHERE site_domain = ?", (domain,))[0]
            if state != last:
                print("[3] edge state ->", state, "| attach_pending", pending, flush=True)
                last = state
            if state in ("signed", "refused", "expired", "error") and not pending:
                break
            time.sleep(5)
        final = self.shape(self.direct(doc_token))
        print("[4] document at the provider ->", json.dumps(final, ensure_ascii=False))
        state = self.rows("SELECT state FROM esign_requests WHERE site_domain = ?", (domain,))[0][0]
        attachments = [r[0] for r in self.rows("SELECT kind FROM crm_attachments WHERE site_domain = ?", (domain,))]
        print("[4] final edge state:", state, "| attachments:", attachments)
        if os.environ.get("REFUSE") or os.environ.get("REFUSE_VIA_API"):
            self.assertEqual(state, "refused", "a refusal at the sandbox must end the request as refused")
        else:
            self.assertEqual(state, "signed")
            self.assertEqual(attachments, ["signed"])
            with open(self.log, "rb") as fh:
                self.assertNotIn(self.token.encode(), fh.read(), "the token must never reach the edge log")
