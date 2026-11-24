"""Site ownership transfer end to end (openspec: add-site-transfer, 4.1 and 4.2).
python3 -m unittest tests.test_site_transfer"""

from __future__ import annotations

import os
import re
import shutil
import sqlite3
import sys
import tempfile
import unittest
import uuid

sys.path.insert(0, os.path.dirname(__file__))
from test_plans import BINARY, OUTPUT, call, start_edge, stop_edge  # noqa: E402

PORT = int(os.environ.get("TEST_SITE_TRANSFER_PORT", "18331"))
MAIL_PORT = PORT + 1


class TransferBase(unittest.TestCase):
    extra_env: dict = {}
    port = PORT
    domains: list[str] = []

    @classmethod
    def setUpClass(cls):
        if not os.path.isfile(BINARY):
            raise unittest.SkipTest("edge_host binary not found; build it first")
        cls.workdir = tempfile.mkdtemp(prefix="transfer-")
        cls.proc = start_edge(cls.port, cls.workdir, cls.extra_env)

    @classmethod
    def tearDownClass(cls):
        stop_edge(cls.proc)
        for d in cls.domains:
            shutil.rmtree(os.path.join(OUTPUT, d), ignore_errors=True)
        shutil.rmtree(cls.workdir, ignore_errors=True)

    def account(self):
        name = "tr" + uuid.uuid4().hex[:10]
        email = name + "@example.test"
        call("POST", "/api/register", {"username": name, "password": "senha12345", "email": email,
                                       "consent": True, "privacy_accepted": True}, port=self.port)
        status, login = call("POST", "/api/login", {"username": name, "password": "senha12345"}, port=self.port)
        self.assertEqual(status, 200, login)
        return login["token"], email

    def site(self, token):
        status, data = call("POST", "/api/sites", {"name": "Transf " + uuid.uuid4().hex[:6], "template": "salon"},
                            token, port=self.port)
        self.assertEqual(status, 201, data)
        self.domains.append(data["site"]["domain"])
        return data["site"]["domain"]

    def sites_of(self, token):
        status, data = call("GET", "/api/sites", token=token, port=self.port)
        self.assertEqual(status, 200, data)
        return [s["domain"] for s in data]

    def request(self, token, domain, email):
        return call("POST", f"/api/sites/{domain}/transfer", {"recipient_email": email}, token, port=self.port)

    def confirm(self, token, domain, secret):
        return call("POST", f"/api/sites/{domain}/transfer/confirm", {"token": secret}, token, port=self.port)

    def transfers(self, domain):
        db = sqlite3.connect(os.path.join(self.workdir, "hosting_admin.sqlite"))
        try:
            return db.execute("SELECT status, attempts, token_hash FROM site_transfers t JOIN user_sites s ON s.id = t.site_id "
                              "WHERE s.domain = ? ORDER BY t.id", (domain,)).fetchall()
        finally:
            db.close()


class SiteTransferApiTests(TransferBase):
    """4.1 — dev mode: the token is also returned, so the flow can be driven without mail."""

    def test_01_owner_transfers_and_site_changes_hands(self):
        owner, _ = self.account()
        recipient, recipient_email = self.account()
        domain = self.site(owner)
        status, data = self.request(owner, domain, recipient_email.upper())
        self.assertEqual(status, 200, data)
        self.assertEqual(data["expires_in_seconds"], 900)
        status, data2 = self.confirm(owner, domain, data["token"])
        self.assertEqual(status, 200, data2)
        self.assertNotIn(domain, self.sites_of(owner))
        self.assertIn(domain, self.sites_of(recipient))

    def test_02_token_is_stored_only_as_a_hash(self):
        owner, _ = self.account()
        _, recipient_email = self.account()
        domain = self.site(owner)
        status, data = self.request(owner, domain, recipient_email)
        self.assertEqual(status, 200, data)
        rows = self.transfers(domain)
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0][0], "pending")
        self.assertNotIn(data["token"], rows[0][2])
        self.assertEqual(len(rows[0][2]), 64)

    def test_03_non_owner_gets_404(self):
        owner, _ = self.account()
        other, _ = self.account()
        _, recipient_email = self.account()
        domain = self.site(owner)
        self.assertEqual(self.request(other, domain, recipient_email)[0], 404)
        self.assertEqual(self.confirm(other, domain, "x")[0], 404)
        self.assertEqual(call("DELETE", f"/api/sites/{domain}/transfer", token=other, port=self.port)[0], 404)
        self.assertEqual(self.transfers(domain), [])

    def test_04_recipient_must_be_another_existing_account(self):
        owner, owner_email = self.account()
        domain = self.site(owner)
        self.assertEqual(self.request(owner, domain, owner_email)[0], 400)
        self.assertEqual(self.request(owner, domain, "ninguem@example.test")[0], 400)
        self.assertEqual(self.request(owner, domain, "not-an-email")[0], 400)
        self.assertEqual(self.transfers(domain), [])

    def test_05_wrong_expired_used_and_cancelled_tokens_are_rejected_alike(self):
        owner, _ = self.account()
        _, recipient_email = self.account()
        domain = self.site(owner)
        _, first = self.request(owner, domain, recipient_email)
        status, wrong = self.confirm(owner, domain, "stf_wrong")
        self.assertEqual(status, 400)
        # cancelled
        self.assertEqual(call("DELETE", f"/api/sites/{domain}/transfer", token=owner, port=self.port)[0], 200)
        cancelled = self.confirm(owner, domain, first["token"])
        self.assertEqual(cancelled[0], 400)
        self.assertEqual(cancelled[1], wrong)
        # superseded by a newer request
        _, second = self.request(owner, domain, recipient_email)
        _, third = self.request(owner, domain, recipient_email)
        self.assertEqual(self.confirm(owner, domain, second["token"]), cancelled)
        # expired
        db = sqlite3.connect(os.path.join(self.workdir, "hosting_admin.sqlite"))
        db.execute("UPDATE site_transfers SET expires_at = 1 WHERE status = 'pending'")
        db.commit()
        db.close()
        self.assertEqual(self.confirm(owner, domain, third["token"]), cancelled)
        # used
        _, fourth = self.request(owner, domain, recipient_email)
        self.assertEqual(self.confirm(owner, domain, fourth["token"])[0], 200)
        self.assertEqual(self.confirm(owner, domain, fourth["token"])[0], 404)  # no longer the owner
        self.assertEqual([r[0] for r in self.transfers(domain)],
                         ["cancelled", "superseded", "superseded", "completed"])  # 1st, 2nd, 3rd (expired), 4th

    def test_06_five_wrong_attempts_lock_the_transfer(self):
        owner, _ = self.account()
        recipient, recipient_email = self.account()
        domain = self.site(owner)
        _, data = self.request(owner, domain, recipient_email)
        for _ in range(5):
            self.assertEqual(self.confirm(owner, domain, "stf_wrong")[0], 400)
        self.assertEqual(self.transfers(domain)[0][:2], ("locked", 5))
        self.assertEqual(self.confirm(owner, domain, data["token"])[0], 400)
        self.assertIn(domain, self.sites_of(owner))
        self.assertNotIn(domain, self.sites_of(recipient))

    def test_07_recipient_cannot_confirm_for_the_owner(self):
        owner, _ = self.account()
        recipient, recipient_email = self.account()
        domain = self.site(owner)
        _, data = self.request(owner, domain, recipient_email)
        self.assertEqual(self.confirm(recipient, domain, data["token"])[0], 404)
        self.assertIn(domain, self.sites_of(owner))


class SiteTransferMailTests(TransferBase):
    """4.2 — production behaviour: the token travels only in the e-mail to the owner."""
    port = MAIL_PORT

    @classmethod
    def setUpClass(cls):
        cls.maildir = tempfile.mkdtemp(prefix="transfer-mail-")
        cls.maillog = os.path.join(cls.maildir, "mail.log")
        cls.stub = os.path.join(cls.maildir, "stub.py")
        with open(cls.stub, "w", encoding="utf-8") as fh:
            fh.write("import sys, os\n"
                     "a = sys.argv[1:]\n"
                     f"open({cls.maillog!r}, 'a').write('TO=' + a[a.index('--to') + 1] + '\\n' + a[a.index('--body') + 1] + '\\n---\\n')\n"
                     "sys.exit(1 if os.environ.get('STUB_FAIL') else 0)\n")
        cls.extra_env = {"EDGE_DEV_MODE": "0", "NOTIFY_MAILER": cls.stub}
        super().setUpClass()

    @classmethod
    def tearDownClass(cls):
        super().tearDownClass()
        shutil.rmtree(cls.maildir, ignore_errors=True)

    def mails(self):
        if not os.path.exists(self.maillog):
            return []
        with open(self.maillog, encoding="utf-8") as fh:
            return [m for m in fh.read().split("---\n") if m.strip()]

    def test_01_token_is_only_in_the_mail_to_the_owner(self):
        owner, owner_email = self.account()
        recipient, recipient_email = self.account()
        domain = self.site(owner)
        before = len(self.mails())
        status, data = self.request(owner, domain, recipient_email)
        self.assertEqual(status, 200, data)
        self.assertNotIn("token", data)
        sent = self.mails()[before:]
        self.assertEqual(len(sent), 1)
        self.assertTrue(sent[0].startswith("TO=" + owner_email))
        secret = re.search(r"stf_[0-9a-f]+", sent[0]).group(0)
        self.assertNotIn(recipient_email, sent[0].split("\n", 1)[0])

        status, data = self.confirm(owner, domain, secret)
        self.assertEqual(status, 200, data)
        self.assertIn(domain, self.sites_of(recipient))
        # The completion notice goes to the recipient and never carries the token.
        notices = [m for m in self.mails()[before + 1:] if m.startswith("TO=" + recipient_email)]
        for _ in range(20):
            if notices:
                break
            import time
            time.sleep(0.25)
            notices = [m for m in self.mails()[before + 1:] if m.startswith("TO=" + recipient_email)]
        self.assertEqual(len(notices), 1)
        self.assertNotIn("stf_", notices[0])
        self.assertIn(domain, notices[0])


if __name__ == "__main__":
    unittest.main()
