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

    def pay(self, account):
        sid = "sub_" + uuid.uuid4().hex[:10]
        ts.Stub.subs[sid] = ts.make_sub(sid, account, "price_pro")
        webhook(ts.event("checkout.session.completed", {"client_reference_id": str(account), "subscription": sid, "customer": "cus_" + sid}))
        inv = {"id": "in_" + uuid.uuid4().hex[:8], "subscription": sid, "status": "paid", "amount_paid": 4900, "currency": "brl"}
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


if __name__ == "__main__":
    unittest.main()
