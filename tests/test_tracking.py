"""GTM / Pixel and per-page SEO through the edge (openspec: add-tracking-integrations-and-seo, 5.3).
python3 -m unittest tests.test_tracking"""

from __future__ import annotations

import http.client
import os
import shutil
import sys
import tempfile
import unittest
import uuid

sys.path.insert(0, os.path.dirname(__file__))
import sqlite3
from test_plans import BINARY, OUTPUT, call, start_edge, stop_edge, ADMIN_USER, ADMIN_PASS  # noqa: E402

PORT = int(os.environ.get("TEST_TRACKING_PORT", "18312"))


def site_headers(domain, port=PORT):
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=20)
    conn.request("GET", f"/site/{domain}/index.html")
    r = conn.getresponse()
    r.read()
    conn.close()
    return {k.lower(): v for k, v in r.getheaders()}


class TrackingTests(unittest.TestCase):
    domains: list[str] = []

    @classmethod
    def setUpClass(cls):
        if not os.path.isfile(BINARY):
            raise unittest.SkipTest("edge_host binary not found; build it first")
        cls.workdir = tempfile.mkdtemp(prefix="tracking-")
        cls.proc = start_edge(PORT, cls.workdir, {})
        cls.off_dir = tempfile.mkdtemp(prefix="tracking-off-")
        cls.off = start_edge(PORT + 1, cls.off_dir, {"TRACKING_ENABLED": "false"})

    @classmethod
    def tearDownClass(cls):
        stop_edge(cls.proc)
        stop_edge(cls.off)
        for d in cls.domains:
            shutil.rmtree(os.path.join(OUTPUT, d), ignore_errors=True)
        shutil.rmtree(cls.workdir, ignore_errors=True)
        shutil.rmtree(cls.off_dir, ignore_errors=True)

    def account(self, port=PORT):
        name = "tk" + uuid.uuid4().hex[:10]
        call("POST", "/api/register", {"username": name, "password": "senha12345", "email": name + "@example.test",
                                       "consent": True, "privacy_accepted": True}, port=port)
        return call("POST", "/api/login", {"username": name, "password": "senha12345"}, port=port)[1]["token"]

    def site(self, token, template="real-estate", port=PORT):
        status, data = call("POST", "/api/sites", {"name": "Track " + uuid.uuid4().hex[:6], "template": template}, token, port=port)
        self.assertEqual(status, 201, data)
        self.domains.append(data["site"]["domain"])
        return data["site"]["domain"]

    def html(self, domain, rel="index.html"):
        with open(os.path.join(OUTPUT, domain, rel), encoding="utf-8") as fh:
            return fh.read()

    def test_01_owner_sets_identifiers_and_every_page_gets_the_loader(self):
        token = self.account()
        domain = self.site(token)
        self.assertEqual(call("GET", f"/api/sites/{domain}/tracking", token=token, port=PORT)[1]["tracking"], {"gtm": "", "pixel": ""})
        status, data = call("POST", f"/api/sites/{domain}/tracking", {"gtm": "gtm-abc1234", "pixel": "1234567890"}, token, port=PORT)
        self.assertEqual((status, data["tracking"]["gtm"]), (200, "GTM-ABC1234"))
        self.assertIn('data-gtm="GTM-ABC1234"', self.html(domain))
        self.assertIn('src="../tracking.js"', self.html(domain, "imovel/ap-001"))
        self.assertTrue(os.path.isfile(os.path.join(OUTPUT, domain, "tracking.js")))
        status, data = call("GET", f"/api/sites/{domain}/tracking", token=token, port=PORT)
        self.assertEqual(data["tracking"], {"gtm": "GTM-ABC1234", "pixel": "1234567890"})

    def test_02_invalid_identifiers_are_refused_with_the_reason(self):
        token = self.account()
        domain = self.site(token)
        status, data = call("POST", f"/api/sites/{domain}/tracking", {"gtm": "UA-1", "pixel": "x"}, token, port=PORT)
        self.assertEqual(status, 422, data)
        self.assertIn("gtm", data["error"])
        self.assertNotIn("data-gtm", self.html(domain))
        self.assertEqual(call("POST", f"/api/sites/{domain}/tracking", {"gtm": '<script>'}, token, port=PORT)[0], 422)

    def test_03_removing_the_ids_removes_the_code(self):
        token = self.account()
        domain = self.site(token)
        call("POST", f"/api/sites/{domain}/tracking", {"pixel": "1234567890"}, token, port=PORT)
        self.assertIn("data-pixel", self.html(domain))
        call("POST", f"/api/sites/{domain}/tracking", {"gtm": "", "pixel": ""}, token, port=PORT)
        self.assertNotIn("data-site-consent", self.html(domain))

    def test_04_only_the_owner_can_read_or_change_it(self):
        owner, other = self.account(), self.account()
        domain = self.site(owner)
        self.assertEqual(call("POST", f"/api/sites/{domain}/tracking", {"pixel": "1234567890"}, other, port=PORT)[0], 403)
        self.assertEqual(call("GET", f"/api/sites/{domain}/tracking", token=other, port=PORT)[0], 403)
        self.assertNotIn("data-pixel", self.html(domain))

    def test_05_platform_switch_off_leaves_sites_without_the_code(self):
        token = self.account(PORT + 1)
        domain = self.site(token, port=PORT + 1)
        status, data = call("POST", f"/api/sites/{domain}/tracking", {"pixel": "1234567890"}, token, port=PORT + 1)
        self.assertEqual((status, data["enabled"]), (200, False))
        self.assertNotIn("data-site-consent", self.html(domain))

    def test_06_seo_per_page_through_the_existing_seo_api_and_the_page_report(self):
        token = self.account()
        domain = self.site(token)
        status, data = call("PUT", f"/api/sites/{domain}/seo", {"pages": {"imovel/ap-001": {"title": "Apê", "noindex": True}}}, token, port=PORT)
        self.assertEqual(status, 200, data)
        self.assertIn('noindex,follow', self.html(domain, "imovel/ap-001"))
        self.assertNotIn("/imovel/ap-001", self.html(domain, "sitemap.xml"))
        status, data = call("PUT", f"/api/sites/{domain}/seo", {"pages": {"index.html": {"title": "x" * 80}}}, token, port=PORT)
        self.assertEqual(status, 422, data)
        status, report = call("GET", f"/api/sites/{domain}/seo/pages", token=token, port=PORT)
        self.assertEqual(status, 200, report)
        rows = {r["path"]: r for r in report["pages"]}
        self.assertTrue(rows["imovel/ap-001"]["noindex"])
        self.assertEqual(rows["imovel/ap-001"]["override"]["title"], "Apê")
        self.assertEqual(call("GET", f"/api/sites/{domain}/seo/pages", token=self.account(), port=PORT)[0], 403)

    def test_07_site_policy_allows_the_tracking_origins_only_when_the_switch_is_on(self):
        token = self.account()
        domain = self.site(token)
        on = site_headers(domain)
        policy = on.get("content-security-policy") or on.get("content-security-policy-report-only", "")
        self.assertIn("https://www.googletagmanager.com", policy)
        self.assertIn("https://connect.facebook.net", policy)
        off_token = self.account(PORT + 1)
        off_domain = self.site(off_token, port=PORT + 1)
        off = site_headers(off_domain, PORT + 1)
        off_policy = off.get("content-security-policy") or off.get("content-security-policy-report-only", "")
        self.assertNotIn("googletagmanager", off_policy)

    # --- openspec: reduce-site-screen-load-cost ---
    def cache_db(self):
        return sqlite3.connect(os.path.join(self.workdir, "hosting_admin.sqlite"), timeout=10)

    def test_08_site_settings_come_in_one_answer(self):
        token = self.account()
        domain = self.site(token)
        call("POST", f"/api/sites/{domain}/tracking", {"gtm": "GTM-ABC1234"}, token, port=PORT)
        status, data = call("GET", f"/api/sites/{domain}/settings", token=token, port=PORT)
        self.assertEqual(status, 200, data)
        self.assertEqual(data["tracking"], {"gtm": "GTM-ABC1234", "pixel": ""})
        self.assertTrue(data["tracking_enabled"] and data["report_enabled"])
        self.assertFalse(data["gallery_optin"] or data["whatsapp"])
        self.assertIn("index.html", [p["path"] for p in data["seo_pages"]])
        self.assertEqual(call("GET", f"/api/sites/{domain}/settings", token=self.account(), port=PORT)[0], 403)

    def test_09_reopening_reads_the_cache_and_a_change_refreshes_it(self):
        token = self.account()
        domain = self.site(token)
        call("GET", f"/api/sites/{domain}/settings", token=token, port=PORT)  # fills the cache
        db = self.cache_db()
        row = db.execute("SELECT json FROM site_settings_cache WHERE site_domain = ?", (domain,)).fetchone()
        self.assertIsNotNone(row)
        import json
        doctored = json.loads(row[0])
        doctored["tracking"] = {"gtm": "GTM-FROMCACHE", "pixel": ""}  # proof that the next read does not run the engine
        db.execute("UPDATE site_settings_cache SET json = ? WHERE site_domain = ?", (json.dumps(doctored), domain))
        db.commit()
        db.close()
        self.assertEqual(call("GET", f"/api/sites/{domain}/settings", token=token, port=PORT)[1]["tracking"]["gtm"], "GTM-FROMCACHE")
        call("POST", f"/api/sites/{domain}/tracking", {"gtm": "GTM-REAL1234"}, token, port=PORT)  # publishes: new mtime
        self.assertEqual(call("GET", f"/api/sites/{domain}/settings", token=token, port=PORT)[1]["tracking"]["gtm"], "GTM-REAL1234")

    def test_10_database_flags_are_always_live(self):
        token = self.account()
        domain = self.site(token)
        call("GET", f"/api/sites/{domain}/settings", token=token, port=PORT)
        call("POST", f"/api/sites/{domain}/gallery", {"optin": True}, token, port=PORT)
        call("POST", f"/api/sites/{domain}/report", {"enabled": False}, token, port=PORT)
        data = call("GET", f"/api/sites/{domain}/settings", token=token, port=PORT)[1]
        self.assertTrue(data["gallery_optin"])
        self.assertFalse(data["report_enabled"])

    # --- openspec: enforce-csp-policy ---
    def post_report(self, body, ctype="application/csp-report"):
        conn = http.client.HTTPConnection("127.0.0.1", PORT, timeout=20)
        import json
        conn.request("POST", "/api/csp-report", body=json.dumps(body), headers={"Content-Type": ctype, "User-Agent": "TestBrowser/1.0"})
        r = conn.getresponse()
        r.read()
        conn.close()
        return r.status

    def test_11_every_policy_names_the_report_endpoint(self):
        token = self.account()
        domain = self.site(token)
        policy = (lambda h: h.get("content-security-policy") or h.get("content-security-policy-report-only", ""))
        self.assertIn("report-uri /api/csp-report", policy(site_headers(domain)))
        conn = http.client.HTTPConnection("127.0.0.1", PORT, timeout=20)
        conn.request("GET", "/healthz")
        r = conn.getresponse()
        r.read()
        conn.close()
        self.assertIn("report-uri /api/csp-report", r.getheader("Content-Security-Policy-Report-Only") or r.getheader("Content-Security-Policy"))

    def test_12_reports_are_counted_by_directive_and_origin_only(self):
        report = {"csp-report": {"effective-directive": "script-src-elem", "blocked-uri": "https://tracker.example/path/x.js?id=77",
                                 "document-uri": "https://visitor.example/private?token=secret", "referrer": "https://r.example/"}}
        for _ in range(3):
            self.assertEqual(self.post_report(report), 204)
        self.assertEqual(self.post_report({"csp-report": {"effective-directive": "style-src", "blocked-uri": "inline"}}), 204)
        admin = call("POST", "/api/login", {"username": ADMIN_USER, "password": ADMIN_PASS}, port=PORT)[1]["token"]
        status, data = call("GET", "/api/admin/csp-reports", token=admin, port=PORT)
        self.assertEqual(status, 200)
        rows = {(r["directive"], r["origin"]): r["count"] for r in data["reports"]}
        self.assertGreaterEqual(rows[("script-src-elem", "https://tracker.example")], 3)
        self.assertIn(("style-src", "inline"), rows)
        db = self.cache_db()
        dumped = " ".join(" ".join(map(str, row)) for row in db.execute("SELECT * FROM csp_reports"))
        db.close()
        for secret in ("secret", "visitor.example", "TestBrowser", "id=77", "/path/x.js"):
            self.assertNotIn(secret, dumped)
        self.assertEqual(call("GET", "/api/admin/csp-reports", token=self.account(), port=PORT)[0], 403)

    def test_13_malformed_reports_are_refused(self):
        self.assertEqual(self.post_report({"csp-report": {"effective-directive": "Not A Directive!", "blocked-uri": "x"}}), 400)
        self.assertEqual(self.post_report({"nothing": True}), 400)
        self.assertEqual(self.post_report([1, 2, 3]), 400)


if __name__ == "__main__":
    unittest.main()
