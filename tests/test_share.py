"""WhatsApp share through the edge (openspec: add-whatsapp-share, 3.1). python3 -m unittest tests.test_share"""

from __future__ import annotations

import os
import shutil
import sys
import tempfile
import unittest
import uuid

sys.path.insert(0, os.path.dirname(__file__))
from test_plans import BINARY, OUTPUT, call, start_edge, stop_edge  # noqa: E402

PORT = int(os.environ.get("TEST_SHARE_PORT", "18310"))


class ShareTests(unittest.TestCase):
    domains: list[str] = []

    @classmethod
    def setUpClass(cls):
        if not os.path.isfile(BINARY):
            raise unittest.SkipTest("edge_host binary not found; build it first")
        cls.workdir = tempfile.mkdtemp(prefix="share-")
        cls.proc = start_edge(PORT, cls.workdir, {})

    @classmethod
    def tearDownClass(cls):
        stop_edge(cls.proc)
        for d in cls.domains:
            shutil.rmtree(os.path.join(OUTPUT, d), ignore_errors=True)
        shutil.rmtree(cls.workdir, ignore_errors=True)

    def account(self):
        name = "sh" + uuid.uuid4().hex[:10]
        call("POST", "/api/register", {"username": name, "password": "senha12345", "email": name + "@example.test",
                                       "consent": True, "privacy_accepted": True}, port=PORT)
        return call("POST", "/api/login", {"username": name, "password": "senha12345"}, port=PORT)[1]["token"]

    def site(self, token):
        status, data = call("POST", "/api/sites", {"name": "Share " + uuid.uuid4().hex[:6], "template": "salon"}, token, port=PORT)
        self.assertEqual(status, 201, data)
        self.domains.append(data["site"]["domain"])
        return data["site"]["domain"]

    def html(self, domain):
        with open(os.path.join(OUTPUT, domain, "index.html"), encoding="utf-8") as fh:
            return fh.read()

    def test_01_default_off_then_on_then_off_changes_the_published_pages(self):
        token = self.account()
        domain = self.site(token)
        self.assertNotIn("data-whatsapp-share", self.html(domain))
        self.assertFalse(call("GET", f"/api/sites/{domain}/share", token=token, port=PORT)[1]["whatsapp"])
        status, data = call("POST", f"/api/sites/{domain}/share", {"whatsapp": True}, token, port=PORT)
        self.assertEqual((status, data["whatsapp"]), (200, True))
        self.assertIn("data-whatsapp-share", self.html(domain))
        self.assertTrue(call("GET", f"/api/sites/{domain}/share", token=token, port=PORT)[1]["whatsapp"])
        call("POST", f"/api/sites/{domain}/share", {"whatsapp": False}, token, port=PORT)
        self.assertNotIn("data-whatsapp-share", self.html(domain))

    def test_02_other_users_and_bad_values_are_refused(self):
        owner, other = self.account(), self.account()
        domain = self.site(owner)
        self.assertEqual(call("POST", f"/api/sites/{domain}/share", {"whatsapp": True}, other, port=PORT)[0], 404)
        self.assertEqual(call("GET", f"/api/sites/{domain}/share", token=other, port=PORT)[0], 404)
        self.assertEqual(call("POST", f"/api/sites/{domain}/share", {"whatsapp": "yes"}, owner, port=PORT)[0], 400)
        self.assertNotIn("data-whatsapp-share", self.html(domain))


if __name__ == "__main__":
    unittest.main()
