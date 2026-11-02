"""Referral program (openspec: add-referral-program, groups 1-4). Reuses the Stripe stub of tests.test_stripe to
produce paid invoices.  python3 -m unittest tests.test_referral"""

from __future__ import annotations

import os
import shutil
import sys
import tempfile
import threading
import unittest
import uuid
from http.server import HTTPServer

sys.path.insert(0, os.path.dirname(__file__))
import test_stripe as ts  # noqa: E402
from test_plans import BINARY, call, start_edge, stop_edge, ADMIN_USER, ADMIN_PASS  # noqa: E402

PORT = int(os.environ.get("TEST_REFERRAL_PORT", "18294"))
STUB = int(os.environ.get("TEST_REFERRAL_STUB_PORT", "18297"))


def webhook(event):
    return ts.webhook(event, port=PORT)


class ReferralTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if not os.path.isfile(BINARY):
            raise unittest.SkipTest("edge_host binary not found; build it first")
        cls.stub = HTTPServer(("127.0.0.1", STUB), ts.Handler)
        threading.Thread(target=cls.stub.serve_forever, daemon=True).start()
        cls.workdir = tempfile.mkdtemp(prefix="referral-")
        env = {"STRIPE_ENABLED": "true", "STRIPE_SECRET_KEY": "sk_test_stub", "STRIPE_WEBHOOK_SECRET": ts.SECRET,
               "STRIPE_API_BASE": f"http://127.0.0.1:{STUB}", "STRIPE_PRICE_PRO": "price_pro",
               "REFERRALS_ENABLED": "true", "REFERRAL_REWARD_CENTS": "1500", "REFERRAL_MONTHLY_CAP": "2",
               "STRIPE_REFERRAL_COUPON": "COUPON10"}
        cls.proc = start_edge(PORT, cls.workdir, env)
        status, login = call("POST", "/api/login", {"username": ADMIN_USER, "password": ADMIN_PASS}, port=PORT)
        cls.admin = login["token"]
        call("POST", "/api/admin/plans", {"code": "pro", "name": "Pro"}, cls.admin, port=PORT)
        call("POST", "/api/admin/plans/pro/versions", {"price_cents": 4900, "currency": "BRL", "period_days": 30,
                                                       "limits": {}, "features": {}}, cls.admin, port=PORT)
        cls.off_dir = tempfile.mkdtemp(prefix="referral-off-")
        cls.off = start_edge(PORT + 1, cls.off_dir, {})

    @classmethod
    def tearDownClass(cls):
        stop_edge(cls.proc)
        stop_edge(cls.off)
        cls.stub.shutdown()
        shutil.rmtree(cls.workdir, ignore_errors=True)
        shutil.rmtree(cls.off_dir, ignore_errors=True)

    def register(self, email=None, ref=None, port=PORT):
        name = "rf" + uuid.uuid4().hex[:10]
        body = {"username": name, "password": "senha12345", "email": email or f"{name}@{name}.test",
                "consent": True, "privacy_accepted": True}
        if ref:
            body["ref"] = ref
        status, data = call("POST", "/api/register", body, port=port)
        self.assertEqual(status, 201, data)
        status, me = call("GET", "/api/me", token=data["token"], port=port)
        return data["token"], me["user"]["id"]

    def referrals(self, token):
        status, data = call("GET", "/api/referrals", token=token, port=PORT)
        self.assertEqual(status, 200, data)
        return data

    def pay(self, account, charge=None):
        sid = "sub_" + uuid.uuid4().hex[:10]
        ts.Stub.subs[sid] = ts.make_sub(sid, account, "price_pro")
        webhook(ts.event("checkout.session.completed", {"client_reference_id": str(account), "subscription": sid, "customer": "cus_" + sid}))
        inv = {"id": "in_" + uuid.uuid4().hex[:8], "subscription": sid, "status": "paid", "amount_paid": 4900, "currency": "brl"}
        if charge:
            inv["charge"] = charge
        ev = ts.event("invoice.paid", inv)
        self.assertEqual(webhook(ev)[0], 200)
        return ev, sid

    def test_01_each_user_has_a_stable_unique_code_and_link(self):
        a, _ = self.register()
        b, _ = self.register()
        ra, rb = self.referrals(a), self.referrals(b)
        self.assertNotEqual(ra["code"], rb["code"])
        self.assertEqual(self.referrals(a)["code"], ra["code"])
        self.assertTrue(ra["link"].endswith("?ref=" + ra["code"]))

    def test_02_signup_through_a_link_is_attributed_and_unknown_codes_are_ignored(self):
        a, _ = self.register()
        code = self.referrals(a)["code"]
        self.register(ref=code)
        inv = self.referrals(a)["invitations"]
        self.assertEqual([i["status"] for i in inv], ["pending"])
        self.assertTrue(inv[0]["name"].endswith("***"))
        self.register(ref="nosuchcode")  # registration still succeeds

    def test_03_reward_comes_only_after_the_first_payment_and_only_once(self):
        a, _ = self.register()
        code = self.referrals(a)["code"]
        _, invited = self.register(ref=code)
        self.assertEqual(self.referrals(a)["balance_cents"], 0)
        ev, _ = self.pay(invited)
        data = self.referrals(a)
        self.assertEqual((data["balance_cents"], data["invitations"][0]["status"]), (1500, "rewarded"))
        webhook(ev)
        self.assertEqual(self.referrals(a)["balance_cents"], 1500)

    def test_04_invited_user_never_paying_earns_nothing(self):
        a, _ = self.register()
        self.register(ref=self.referrals(a)["code"])
        self.assertEqual(self.referrals(a)["balance_cents"], 0)

    def test_05_self_referral_by_email_is_flagged_and_not_rewarded(self):
        name = "sr" + uuid.uuid4().hex[:6]
        a, _ = self.register(email=f"{name}@example.test")
        code = self.referrals(a)["code"]
        _, invited = self.register(email=f"{name}+extra@EXAMPLE.test", ref=code)
        self.pay(invited)
        data = self.referrals(a)
        self.assertEqual((data["balance_cents"], data["invitations"][0]["status"]), (0, "review"))
        status, rows = call("GET", "/api/admin/referrals?status=review", token=self.admin, port=PORT)
        self.assertEqual(status, 200)
        self.assertTrue(any(r["status"] == "review" and r["reason"] for r in rows["referrals"]))

    def test_06_same_company_domain_is_flagged_but_public_providers_are_not(self):
        tag = uuid.uuid4().hex[:6]
        a, _ = self.register(email=f"owner{tag}@acme{tag}.com.br")
        code = self.referrals(a)["code"]
        self.register(email=f"worker{tag}@acme{tag}.com.br", ref=code)
        self.assertEqual(self.referrals(a)["invitations"][0]["status"], "review")
        g, _ = self.register(email=f"first{tag}@gmail.com")
        self.register(email=f"second{tag}@gmail.com", ref=self.referrals(g)["code"])
        self.assertEqual(self.referrals(g)["invitations"][0]["status"], "pending")

    def test_07_monthly_cap_records_but_does_not_reward(self):
        a, _ = self.register()
        code = self.referrals(a)["code"]
        for _ in range(3):
            _, invited = self.register(ref=code)
            self.pay(invited)
        data = self.referrals(a)
        self.assertEqual(data["balance_cents"], 3000)  # cap of 2
        self.assertEqual(sorted(i["status"] for i in data["invitations"]), ["capped", "rewarded", "rewarded"])

    def test_08_admin_list_needs_an_administrator(self):
        a, _ = self.register()
        self.assertEqual(call("GET", "/api/admin/referrals", token=a, port=PORT)[0], 403)

    def test_09_program_off_gives_no_codes_and_no_attribution(self):
        a, _ = self.register(port=PORT + 1)
        status, data = call("GET", "/api/referrals", token=a, port=PORT + 1)
        self.assertEqual((status, data["enabled"]), (200, False))

    # --- lifecycle (openspec: complete-referral-lifecycle) ---
    def referral_id(self, referred):
        import sqlite3
        db = sqlite3.connect(os.path.join(self.workdir, "hosting_admin.sqlite"), timeout=10)
        row = db.execute("SELECT id FROM referrals WHERE referred_id = ?", (referred,)).fetchone()
        db.close()
        return row[0]

    def test_10_refund_reverses_the_reward_once(self):
        a, _ = self.register()
        _, invited = self.register(ref=self.referrals(a)["code"])
        ev, _ = self.pay(invited)
        self.assertEqual(self.referrals(a)["balance_cents"], 1500)
        invoice = ev["data"]["object"]["id"]
        refund = ts.event("charge.refunded", {"id": "ch_r", "invoice": invoice})
        webhook(refund)
        webhook(ts.event("charge.refunded", {"id": "ch_r", "invoice": invoice}))
        data = self.referrals(a)
        self.assertEqual((data["balance_cents"], data["invitations"][0]["status"]), (0, "reversed"))

    def test_11_admin_approves_a_flagged_referral_and_the_reward_is_granted_once(self):
        name = "ap" + uuid.uuid4().hex[:6]
        a, _ = self.register(email=f"{name}@example.test")
        _, invited = self.register(email=f"{name}+x@example.test", ref=self.referrals(a)["code"])
        self.pay(invited)
        self.assertEqual(self.referrals(a)["balance_cents"], 0)
        rid = self.referral_id(invited)
        self.assertEqual(call("POST", f"/api/admin/referrals/{rid}/approve", {}, a, port=PORT)[0], 403)
        status, data = call("POST", f"/api/admin/referrals/{rid}/approve", {}, self.admin, port=PORT)
        self.assertEqual((status, data["status"]), (200, "approved"))
        self.assertEqual(self.referrals(a)["balance_cents"], 1500)
        self.assertEqual(call("POST", f"/api/admin/referrals/{rid}/approve", {}, self.admin, port=PORT)[0], 409)
        self.assertEqual(self.referrals(a)["balance_cents"], 1500)

    def test_12_admin_rejects_a_flagged_referral_and_it_never_rewards(self):
        name = "rj" + uuid.uuid4().hex[:6]
        a, _ = self.register(email=f"{name}@example.test")
        _, invited = self.register(email=f"{name}+y@example.test", ref=self.referrals(a)["code"])
        rid = self.referral_id(invited)
        status, data = call("POST", f"/api/admin/referrals/{rid}/reject", {}, self.admin, port=PORT)
        self.assertEqual((status, data["status"]), (200, "rejected"))
        self.pay(invited)
        data = self.referrals(a)
        self.assertEqual((data["balance_cents"], data["invitations"][0]["status"]), (0, "rejected"))

    def test_13_the_same_card_sends_the_referral_to_review(self):
        a, referrer = self.register()
        ts.Stub.charges["ch_ref_a"] = "fp_shared_card"
        ts.Stub.charges["ch_ref_b"] = "fp_shared_card"
        self.pay(referrer, charge="ch_ref_a")
        _, invited = self.register(ref=self.referrals(a)["code"])
        self.pay(invited, charge="ch_ref_b")
        data = self.referrals(a)
        self.assertEqual((data["balance_cents"], data["invitations"][0]["status"]), (0, "review"))

    def test_14_a_different_card_is_rewarded_and_only_a_hash_is_stored(self):
        import sqlite3
        a, referrer = self.register()
        ts.Stub.charges["ch_diff_a"] = "fp_one"
        ts.Stub.charges["ch_diff_b"] = "fp_two"
        self.pay(referrer, charge="ch_diff_a")
        _, invited = self.register(ref=self.referrals(a)["code"])
        self.pay(invited, charge="ch_diff_b")
        self.assertEqual(self.referrals(a)["balance_cents"], 1500)
        db = sqlite3.connect(os.path.join(self.workdir, "hosting_admin.sqlite"), timeout=10)
        hashes = [r[0] for r in db.execute("SELECT card_hash FROM account_cards WHERE account_id IN (?, ?)", (referrer, invited))]
        db.close()
        self.assertEqual(len(hashes), 2)
        self.assertTrue(all(len(h) == 64 and "fp_" not in h for h in hashes))


if __name__ == "__main__":
    unittest.main()
