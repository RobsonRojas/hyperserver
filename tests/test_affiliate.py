"""Affiliate program (openspec: add-affiliate-program, groups 1-4). python3 -m unittest tests.test_affiliate"""

from __future__ import annotations

import os
import shutil
import sqlite3
import sys
import tempfile
import threading
import unittest
import uuid
from http.server import HTTPServer

sys.path.insert(0, os.path.dirname(__file__))
import test_stripe as ts  # noqa: E402
from test_plans import BINARY, call, start_edge, stop_edge, ADMIN_USER, ADMIN_PASS  # noqa: E402

PORT = int(os.environ.get("TEST_AFFILIATE_PORT", "18302"))
STUB = int(os.environ.get("TEST_AFFILIATE_STUB_PORT", "18304"))


def webhook(event):
    return ts.webhook(event, port=PORT)


class AffiliateTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if not os.path.isfile(BINARY):
            raise unittest.SkipTest("edge_host binary not found; build it first")
        cls.stub = HTTPServer(("127.0.0.1", STUB), ts.Handler)
        threading.Thread(target=cls.stub.serve_forever, daemon=True).start()
        cls.workdir = tempfile.mkdtemp(prefix="affiliate-")
        env = {"STRIPE_ENABLED": "true", "STRIPE_SECRET_KEY": "sk_test_stub", "STRIPE_WEBHOOK_SECRET": ts.SECRET,
               "STRIPE_API_BASE": f"http://127.0.0.1:{STUB}", "STRIPE_PRICE_PRO": "price_pro",
               "AFFILIATES_ENABLED": "true", "AFFILIATE_PERCENT": "25", "AFFILIATE_MONTHS": "12", "REFERRALS_ENABLED": "true"}
        cls.proc = start_edge(PORT, cls.workdir, env)
        status, login = call("POST", "/api/login", {"username": ADMIN_USER, "password": ADMIN_PASS}, port=PORT)
        cls.admin = login["token"]
        call("POST", "/api/admin/plans", {"code": "pro", "name": "Pro"}, cls.admin, port=PORT)
        call("POST", "/api/admin/plans/pro/versions", {"price_cents": 4900, "currency": "BRL", "period_days": 30,
                                                       "limits": {}, "features": {}}, cls.admin, port=PORT)
        cls.off_dir = tempfile.mkdtemp(prefix="affiliate-off-")
        cls.off = start_edge(PORT + 1, cls.off_dir, {})

    @classmethod
    def tearDownClass(cls):
        stop_edge(cls.proc)
        stop_edge(cls.off)
        cls.stub.shutdown()
        shutil.rmtree(cls.workdir, ignore_errors=True)
        shutil.rmtree(cls.off_dir, ignore_errors=True)

    def db(self):
        return sqlite3.connect(os.path.join(self.workdir, "hosting_admin.sqlite"), timeout=10)

    def register(self, **extra):
        name = "af" + uuid.uuid4().hex[:10]
        body = {"username": name, "password": "senha12345", "email": f"{name}@{name}.test", "consent": True,
                "privacy_accepted": True, **extra}
        status, data = call("POST", "/api/register", body, port=PORT)
        self.assertEqual(status, 201, data)
        status, me = call("GET", "/api/me", token=data["token"], port=PORT)
        return data["token"], me["user"]["id"]

    def affiliate(self, approve=True):
        token, uid = self.register()
        status, data = call("POST", "/api/affiliate/apply", {}, token, port=PORT)
        self.assertEqual((status, data["status"]), (200, "pending"))
        if approve:
            status, data = call("POST", f"/api/admin/affiliates/{uid}/approve", {}, self.admin, port=PORT)
            self.assertEqual((status, data["status"]), (200, "approved"))
        return token, uid, self.mine(token)

    def mine(self, token):
        status, data = call("GET", "/api/affiliate", token=token, port=PORT)
        self.assertEqual(status, 200, data)
        return data

    def pay(self, account):
        sid = "sub_" + uuid.uuid4().hex[:10]
        ts.Stub.subs[sid] = ts.make_sub(sid, account, "price_pro")
        webhook(ts.event("checkout.session.completed", {"client_reference_id": str(account), "subscription": sid, "customer": "cus_" + sid}))
        inv_id = "in_" + uuid.uuid4().hex[:8]
        ev = ts.event("invoice.paid", {"id": inv_id, "subscription": sid, "status": "paid", "amount_paid": 4900, "currency": "brl"})
        self.assertEqual(webhook(ev)[0], 200)
        return ev, inv_id

    def commissions(self, affiliate):
        db = self.db()
        rows = db.execute("SELECT kind, amount_cents FROM commissions WHERE affiliate_id = ? ORDER BY id", (affiliate,)).fetchall()
        db.close()
        return rows

    def test_01_application_needs_approval_before_anything_works(self):
        token, uid, info = self.affiliate(approve=False)
        self.assertEqual(self.mine(token)["status"], "pending")
        self.assertNotIn("link", self.mine(token))
        status, rows = call("GET", "/api/admin/affiliates", token=self.admin, port=PORT)
        self.assertTrue(any(r["user"] == uid and r["status"] == "pending" for r in rows["affiliates"]))
        self.assertEqual(call("POST", f"/api/admin/affiliates/{uid}/approve", {}, token, port=PORT)[0], 403)

    def test_02_approved_affiliate_gets_a_link_and_attribution_is_recorded(self):
        token, uid, info = self.affiliate()
        self.assertEqual(info["status"], "approved")
        self.assertTrue(info["link"].endswith("?aff=" + info["code"]))
        self.register(aff=info["code"])
        self.assertEqual(self.mine(token)["referrals"], 1)

    def test_03_commission_per_paid_invoice_once_and_reversal_on_refund(self):
        token, uid, info = self.affiliate()
        _, invited = self.register(aff=info["code"])
        ev, invoice = self.pay(invited)
        self.assertEqual(self.commissions(uid), [("commission", 1225)])
        webhook(ev)
        self.assertEqual(self.commissions(uid), [("commission", 1225)])
        refund = ts.event("charge.refunded", {"id": "ch_1", "invoice": invoice})
        webhook(refund)
        webhook(refund)
        self.assertEqual(self.commissions(uid), [("commission", 1225), ("reversal", -1225)])
        month = self.mine(token)["statement"][0]
        self.assertEqual((month["amount_cents"], month["state"]), (0, "open"))
        self.assertEqual(self.mine(token)["conversions"], 1)

    def test_04_unapproved_or_rejected_links_do_not_attribute(self):
        token, uid, info = self.affiliate(approve=False)
        self.register(aff="whatever")
        call("POST", f"/api/admin/affiliates/{uid}/approve", {}, self.admin, port=PORT)
        code = self.mine(token)["code"]
        call("POST", f"/api/admin/affiliates/{uid}/reject", {}, self.admin, port=PORT)
        self.register(aff=code)
        self.assertEqual(self.db().execute("SELECT COUNT(*) FROM affiliate_attributions WHERE affiliate_id = ?", (uid,)).fetchone()[0], 0)

    def test_05_first_attribution_wins_and_self_attribution_is_refused(self):
        token, uid, info = self.affiliate()
        owner, _ = self.register()
        referral_code = call("GET", "/api/referrals", token=owner, port=PORT)[1]["code"]
        _, both = self.register(ref=referral_code, aff=info["code"])
        _, rows = call("GET", "/api/admin/affiliates", token=self.admin, port=PORT)[0], None
        self.assertEqual(self.db().execute("SELECT COUNT(*) FROM affiliate_attributions WHERE referred_id = ?", (both,)).fetchone()[0], 0)
        name = "sf" + uuid.uuid4().hex[:6]
        t2, u2 = self.register()
        call("POST", "/api/affiliate/apply", {}, t2, port=PORT)
        call("POST", f"/api/admin/affiliates/{u2}/approve", {}, self.admin, port=PORT)
        code2 = self.mine(t2)["code"]
        status, data = call("POST", "/api/register", {"username": name, "password": "senha12345", "email": f"{name}@{name}.test",
                                                      "consent": True, "privacy_accepted": True, "aff": code2}, port=PORT)
        self.assertEqual(status, 201)

    def test_06_commission_stops_after_the_period(self):
        token, uid, info = self.affiliate()
        _, invited = self.register(aff=info["code"])
        db = self.db()
        db.execute("UPDATE affiliate_attributions SET created_at = datetime('now', '-30 months') WHERE referred_id = ?", (invited,))
        db.commit()
        db.close()
        self.pay(invited)
        self.assertEqual(self.commissions(uid), [])

    def test_07_closing_a_month_creates_payouts_once_and_payment_needs_a_reference(self):
        token, uid, info = self.affiliate()
        db = self.db()
        db.execute("INSERT INTO commissions (affiliate_id, referred_id, provider_invoice_id, kind, amount_cents, month, created_at)"
                   " VALUES (?, 1, 'in_old', 'commission', 3000, '2025-01', '2025-01-15 10:00:00')", (uid,))
        db.commit()
        db.close()
        self.assertEqual(call("POST", "/api/admin/affiliates/close", {"month": "2099-12"}, self.admin, port=PORT)[0], 409)
        self.assertEqual(call("POST", "/api/admin/affiliates/close", {"month": "2025-1"}, self.admin, port=PORT)[0], 400)
        self.assertEqual(call("POST", "/api/admin/affiliates/close", {"month": "2025-01"}, token, port=PORT)[0], 403)
        status, data = call("POST", "/api/admin/affiliates/close", {"month": "2025-01"}, self.admin, port=PORT)
        self.assertEqual(status, 200, data)
        self.assertGreaterEqual(data["closed"], 1)
        self.assertEqual(call("POST", "/api/admin/affiliates/close", {"month": "2025-01"}, self.admin, port=PORT)[1]["closed"], 0)
        self.assertEqual([m["state"] for m in self.mine(token)["statement"] if m["month"] == "2025-01"], ["closed"])
        status, listing = call("GET", "/api/admin/affiliates", token=self.admin, port=PORT)
        payout = next(p for p in listing["payouts"] if p["username"] and p["month"] == "2025-01" and p["amount_cents"] == 3000)
        self.assertEqual(call("POST", f"/api/admin/affiliates/payouts/{payout['id']}/paid", {}, self.admin, port=PORT)[0], 400)
        status, data = call("POST", f"/api/admin/affiliates/payouts/{payout['id']}/paid", {"reference": "PIX-123"}, self.admin, port=PORT)
        self.assertEqual(status, 200, data)
        self.assertEqual(call("POST", f"/api/admin/affiliates/payouts/{payout['id']}/paid", {"reference": "again"}, self.admin, port=PORT)[0], 409)
        month = next(m for m in self.mine(token)["statement"] if m["month"] == "2025-01")
        self.assertEqual((month["state"], month["reference"]), ("paid", "PIX-123"))

    def test_08_program_off_hides_everything(self):
        token = call("POST", "/api/register", {"username": "off" + uuid.uuid4().hex[:8], "password": "senha12345",
                     "email": uuid.uuid4().hex[:8] + "@off.test", "consent": True, "privacy_accepted": True}, port=PORT + 1)[1]["token"]
        status, data = call("GET", "/api/affiliate", token=token, port=PORT + 1)
        self.assertEqual((status, data["enabled"]), (200, False))
        self.assertEqual(call("POST", "/api/affiliate/apply", {}, token, port=PORT + 1)[0], 404)


if __name__ == "__main__":
    unittest.main()
