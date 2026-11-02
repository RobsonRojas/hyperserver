"""Segment pages, guides and the opt-in gallery (openspec: add-segment-seo-pages, group 3).
python3 -m unittest tests.test_segment_pages"""

from __future__ import annotations

import http.client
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

PORT = int(os.environ.get("TEST_SEGMENTS_PORT", "18300"))


def get(path, port=PORT, host=None):
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=30)
    conn.request("GET", path, headers={"Host": host} if host else {})
    r = conn.getresponse()
    body = r.read().decode("utf-8", "replace")
    conn.close()
    return r.status, r.getheader("Content-Type", ""), body


class SegmentPageTests(unittest.TestCase):
    domains: list[str] = []

    @classmethod
    def setUpClass(cls):
        if not os.path.isfile(BINARY):
            raise unittest.SkipTest("edge_host binary not found; build it first")
        cls.workdir = tempfile.mkdtemp(prefix="segments-")
        cls.proc = start_edge(PORT, cls.workdir, {"PLATFORM_URL": "https://plataforma.test"})
        shutil.rmtree(os.path.join(OUTPUT, ".marketing"), ignore_errors=True)

    @classmethod
    def tearDownClass(cls):
        stop_edge(cls.proc)
        for d in cls.domains:
            shutil.rmtree(os.path.join(OUTPUT, d), ignore_errors=True)
        shutil.rmtree(os.path.join(OUTPUT, ".marketing"), ignore_errors=True)
        shutil.rmtree(cls.workdir, ignore_errors=True)

    def account(self):
        name = "sg" + uuid.uuid4().hex[:10]
        call("POST", "/api/register", {"username": name, "password": "senha12345", "email": name + "@example.test",
                                       "consent": True, "privacy_accepted": True}, port=PORT)
        status, login = call("POST", "/api/login", {"username": name, "password": "senha12345"}, port=PORT)
        return login["token"]

    def site(self, token, template="salon"):
        status, data = call("POST", "/api/sites", {"name": "Galeria " + uuid.uuid4().hex[:6], "template": template}, token, port=PORT)
        self.assertEqual(status, 201, data)
        self.domains.append(data["site"]["domain"])
        return data["site"]["domain"]

    def test_01_segment_pages_exist_for_every_catalog_template_with_seo(self):
        for name in ("real-estate", "salon", "landing-page"):
            status, ctype, body = get(f"/segmentos/{name}/")
            self.assertEqual(status, 200, name)
            self.assertTrue(ctype.startswith("text/html"), ctype)
            self.assertIn(f'<link rel="canonical" href="https://plataforma.test/segmentos/{name}/">', body)
            self.assertIn('name="description"', body)
            self.assertIn("#/register", body)
        self.assertEqual(get("/segmentos/")[0], 200)
        self.assertEqual(get("/segmentos/nao-existe/")[0], 404)

    def test_02_guides_cover_the_three_channels_and_link_back(self):
        status, _, index = get("/guias/")
        self.assertEqual(status, 200)
        for slug, word in (("google-meu-negocio", "Google"), ("whatsapp-business", "WhatsApp"),
                           ("instagram-para-pequenos-negocios", "Instagram")):
            status, _, body = get(f"/guias/{slug}/")
            self.assertEqual(status, 200, slug)
            self.assertIn(word, body)
            self.assertIn("#/register", body)
            self.assertIn(f"/guias/{slug}/", index)
        # Segment pages link to the guides.
        self.assertIn("/guias/whatsapp-business/", get("/segmentos/salon/")[2])

    def test_03_sitemap_lists_every_marketing_page(self):
        status, ctype, body = get("/sitemap-marketing.xml")
        self.assertEqual(status, 200)
        self.assertIn("xml", ctype)
        for loc in ("/segmentos/real-estate/", "/guias/google-meu-negocio/", "/galeria/"):
            self.assertIn("https://plataforma.test" + loc, body)

    def test_04_gallery_lists_only_opted_in_sites_and_drops_them_on_revoke(self):
        token = self.account()
        yes, no = self.site(token), self.site(token)
        status, data = call("GET", f"/api/sites/{yes}/gallery", token=token, port=PORT)
        self.assertEqual((status, data["optin"]), (200, False))
        self.assertEqual(call("POST", f"/api/sites/{yes}/gallery", {"optin": True}, token, port=PORT)[0], 200)
        body = get("/galeria/")[2]
        self.assertIn(f"/site/{yes}/index.html", body)
        self.assertNotIn(no, body)
        self.assertEqual(call("POST", f"/api/sites/{yes}/gallery", {"optin": False}, token, port=PORT)[0], 200)
        self.assertNotIn(yes, get("/galeria/")[2])

    def test_05_only_the_owner_decides_and_the_value_must_be_boolean(self):
        owner, other = self.account(), self.account()
        domain = self.site(owner)
        self.assertEqual(call("POST", f"/api/sites/{domain}/gallery", {"optin": True}, other, port=PORT)[0], 404)
        self.assertEqual(call("POST", f"/api/sites/{domain}/gallery", {"optin": "yes"}, owner, port=PORT)[0], 400)

    def test_06_suspended_sites_are_not_listed_even_if_opted_in(self):
        token = self.account()
        domain, other = self.site(token), self.site(token)
        call("POST", f"/api/sites/{domain}/gallery", {"optin": True}, token, port=PORT)
        self.assertIn(domain, get("/galeria/")[2])
        db = sqlite3.connect(os.path.join(self.workdir, "hosting_admin.sqlite"), timeout=10)
        db.execute("INSERT INTO site_suspensions (domain, reason, actor_id, active, created_at) VALUES (?, 'test', 0, 1, datetime('now'))", (domain,))
        db.commit()
        db.close()
        call("POST", f"/api/sites/{other}/gallery", {"optin": True}, token, port=PORT)  # any change rebuilds the gallery
        body = get("/galeria/")[2]
        self.assertNotIn(domain, body)
        self.assertIn(other, body)

    # --- openspec: fix-platform-pages-on-customer-domains ---
    def test_07_a_customer_site_host_keeps_every_path(self):
        token = self.account()
        domain = self.site(token)
        for path in ("/guias/", "/galeria/", "/segmentos/", "/sitemap-marketing.xml"):
            status, _, body = get(path, host=domain)
            self.assertNotEqual(status, 200, path)
            self.assertNotIn("Guias para o seu negócio", body)
        # the platform host (and the test's loopback address) still get the pages
        self.assertEqual(get("/guias/")[0], 200)
        self.assertEqual(get("/guias/", host="usuario.ideiasemacao.com.br")[0], 200)
        self.assertEqual(get("/galeria/", host="admin.ideiasemacao.com.br")[0], 200)

    def test_08_a_bound_custom_domain_keeps_every_path_too(self):
        token = self.account()
        domain = self.site(token)
        custom = "cliente-" + uuid.uuid4().hex[:8] + ".example.test"
        status, data = call("POST", "/api/domains", {"site_domain": domain, "domain": custom}, token, port=PORT)
        self.assertIn(status, (200, 201), data)
        status, _, body = get("/guias/whatsapp-business/", host=custom)
        self.assertNotIn("Guias para o seu negócio", body)
        self.assertNotIn("WhatsApp Business para vender mais", body)


if __name__ == "__main__":
    unittest.main()
