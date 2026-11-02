"""Platform badge end to end (openspec: add-powered-by-badge, 3.2): the badge follows the owner's plan.
python3 -m unittest tests.test_badge"""

from __future__ import annotations

import os
import shutil
import sys
import tempfile
import time
import unittest
import uuid

sys.path.insert(0, os.path.dirname(__file__))
from test_plans import BINARY, OUTPUT, call, start_edge, stop_edge, ADMIN_USER, ADMIN_PASS  # noqa: E402

PORT = int(os.environ.get("TEST_BADGE_PORT", "18298"))
MARKER = "data-platform-badge"


class BadgeFlowTests(unittest.TestCase):
    domains: list[str] = []

    @classmethod
    def setUpClass(cls):
        if not os.path.isfile(BINARY):
            raise unittest.SkipTest("edge_host binary not found; build it first")
        cls.workdir = tempfile.mkdtemp(prefix="badge-")
        cls.proc = start_edge(PORT, cls.workdir, {"BADGE_ENABLED": "true", "REFERRALS_ENABLED": "true", "PLATFORM_URL": "https://plataforma.test"})
        status, login = call("POST", "/api/login", {"username": ADMIN_USER, "password": ADMIN_PASS}, port=PORT)
        cls.admin = login["token"]
        for code, features in (("freebadge", {"custom_domains": False}), ("nobadge", {"remove_badge": True})):
            call("POST", "/api/admin/plans", {"code": code, "name": code}, cls.admin, port=PORT)
            status, data = call("POST", f"/api/admin/plans/{code}/versions", {"price_cents": 0 if code == "freebadge" else 4900,
                                "currency": "BRL", "period_days": 30, "limits": {}, "features": features}, cls.admin, port=PORT)
            assert status == 201, data

    @classmethod
    def tearDownClass(cls):
        stop_edge(cls.proc)
        for d in cls.domains:
            shutil.rmtree(os.path.join(OUTPUT, d), ignore_errors=True)
        shutil.rmtree(cls.workdir, ignore_errors=True)

    def account(self):
        name = "bd" + uuid.uuid4().hex[:10]
        call("POST", "/api/register", {"username": name, "password": "senha12345", "email": name + "@example.test",
                                       "consent": True, "privacy_accepted": True}, port=PORT)
        status, login = call("POST", "/api/login", {"username": name, "password": "senha12345"}, port=PORT)
        status, me = call("GET", "/api/me", token=login["token"], port=PORT)
        return login["token"], me["user"]["id"]

    def site(self, token):
        status, data = call("POST", "/api/sites", {"name": "Selo " + uuid.uuid4().hex[:6], "template": "salon"}, token, port=PORT)
        self.assertEqual(status, 201, data)
        self.domains.append(data["site"]["domain"])
        return data["site"]["domain"]

    def html(self, domain):
        with open(os.path.join(OUTPUT, domain, "index.html"), encoding="utf-8") as fh:
            return fh.read()

    def wait_for(self, domain, present, seconds=40):
        end = time.time() + seconds
        while time.time() < end:
            if (MARKER in self.html(domain)) == present:
                return True
            time.sleep(0.5)
        return False

    def test_01_legacy_accounts_never_get_the_badge(self):
        token, _ = self.account()
        domain = self.site(token)
        time.sleep(3)
        self.assertNotIn(MARKER, self.html(domain))

    def test_02_badge_appears_on_a_plan_without_removal_and_goes_after_upgrade(self):
        token, account = self.account()
        domain = self.site(token)
        status, data = call("POST", f"/api/admin/accounts/{account}/subscription", {"plan": "freebadge"}, self.admin, port=PORT)
        self.assertEqual(status, 200, data)
        self.assertTrue(self.wait_for(domain, True), "badge did not appear")
        html = self.html(domain)
        self.assertIn("https://plataforma.test/?ref=", html)
        status, data = call("POST", f"/api/admin/accounts/{account}/subscription", {"plan": "nobadge"}, self.admin, port=PORT)
        self.assertEqual(status, 200, data)
        self.assertTrue(self.wait_for(domain, False), "badge did not go away after the upgrade")

    def test_03_new_sites_of_a_badge_plan_get_it(self):
        token, account = self.account()
        call("POST", f"/api/admin/accounts/{account}/subscription", {"plan": "freebadge"}, self.admin, port=PORT)
        domain = self.site(token)
        self.assertTrue(self.wait_for(domain, True), "badge missing on a new site")

    def test_04_admin_refresh_applies_the_badge_to_existing_sites(self):
        token, account = self.account()
        domain = self.site(token)
        call("POST", f"/api/admin/accounts/{account}/subscription", {"plan": "freebadge"}, self.admin, port=PORT)
        self.assertTrue(self.wait_for(domain, True))
        self.assertEqual(call("POST", "/api/admin/badge/refresh", {}, token, port=PORT)[0], 403)
        status, data = call("POST", "/api/admin/badge/refresh", {}, self.admin, port=PORT)
        self.assertEqual(status, 200, data)


if __name__ == "__main__":
    unittest.main()
