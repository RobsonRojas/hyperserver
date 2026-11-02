"""Per-page SEO (openspec: add-tracking-integrations-and-seo, 5.1)."""

from __future__ import annotations

import os
import re
import shutil
import sys
import tempfile
import unittest

ENGINE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ENGINE_DIR not in sys.path:
    sys.path.insert(0, ENGINE_DIR)

import seo  # noqa: E402
import site_render  # noqa: E402


class SeoPageTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="seopages-")
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        site_render.instantiate("real-estate", "seo-demo.test", self.tmp)
        self.dir = os.path.join(self.tmp, "seo-demo.test")

    def read(self, rel):
        with open(os.path.join(self.dir, rel), encoding="utf-8") as fh:
            return fh.read()

    def title(self, rel):
        return re.search(r"<title>(.*?)</title>", self.read(rel), re.S).group(1)

    def test_every_page_has_its_own_title_and_description(self):
        titles = {self.title(rel) for rel in ("index.html", "imovel/ap-001", "imovel/ap-002", "imovel/ap-003")}
        self.assertEqual(len(titles), 4)
        self.assertIn("—", self.title("imovel/ap-001"))
        self.assertIn("Apartamento de 68m²", self.read("imovel/ap-001"))  # the item's own description
        self.assertIn('name="description"', self.read("index.html"))

    def test_override_applies_to_that_page_only(self):
        site_render.set_seo(self.dir, {"pages": {"imovel/ap-001": {"title": "Apê no centro", "description": "Descrição própria.",
                                                                    "image": "https://cdn.test/a.jpg"}}})
        page = self.read("imovel/ap-001")
        self.assertEqual(self.title("imovel/ap-001"), "Apê no centro")
        self.assertIn('property="og:title" content="Apê no centro"', page)
        self.assertIn('name="twitter:title" content="Apê no centro"', page)
        self.assertIn('name="description" content="Descrição própria."', page)
        self.assertIn('property="og:image" content="https://cdn.test/a.jpg"', page)
        self.assertIn("summary_large_image", page)
        other = self.read("imovel/ap-002")
        self.assertNotIn("<title>Apê", other)
        self.assertNotIn('og:title" content="Apê', other)

    def test_invalid_overrides_are_rejected_and_nothing_changes(self):
        site_render.set_seo(self.dir, {"pages": {"index.html": {"title": "Casa"}}})
        for bad in ({"title": "x" * 71}, {"description": "y" * 161}, {"image": "http://insecure.test/a.jpg"},
                    {"image": "javascript:alert(1)"}, {"title": "<b>"}, {"noindex": "yes"}):
            with self.assertRaises(ValueError, msg=bad):
                site_render.set_seo(self.dir, {"pages": {"index.html": bad}})
        with self.assertRaises(ValueError):
            site_render.set_seo(self.dir, {"pages": {"../etc/passwd": {"title": "x"}}})
        self.assertEqual(self.title("index.html"), "Casa")

    def test_noindex_page_has_the_directive_and_leaves_the_sitemap(self):
        self.assertIn("/imovel/ap-002", self.read("sitemap.xml"))
        site_render.set_seo(self.dir, {"pages": {"imovel/ap-002": {"noindex": True}}})
        self.assertIn('name="robots" content="noindex,follow"', self.read("imovel/ap-002"))
        self.assertNotIn('content="noindex', self.read("imovel/ap-001"))
        self.assertNotIn("/imovel/ap-002", self.read("sitemap.xml"))
        self.assertIn("/imovel/ap-001", self.read("sitemap.xml"))

    def test_saving_site_level_settings_without_pages_keeps_the_page_overrides(self):
        site_render.set_seo(self.dir, {"pages": {"index.html": {"title": "Casa"}}})
        site_render.set_seo(self.dir, {"verification": "abcdefgh12345", "canonical": "", "robots": ""})
        self.assertEqual(self.title("index.html"), "Casa")

    def test_saving_only_pages_keeps_the_site_level_settings(self):
        site_render.set_seo(self.dir, {"verification": "abcdefgh12345", "canonical": "", "robots": "User-agent: *\nDisallow: /x"})
        site_render.set_seo(self.dir, {"pages": {"index.html": {"title": "Casa"}}})
        self.assertIn("abcdefgh12345", self.read("index.html"))
        self.assertIn("Disallow: /x", self.read("robots.txt"))

    def test_report_lists_pages_flags_duplicates_and_shows_overrides(self):
        site_render.set_seo(self.dir, {"pages": {"imovel/ap-001": {"title": "Igual"}, "imovel/ap-002": {"title": "Igual"}}})
        report = {row["path"]: row for row in site_render.page_seo_report(self.dir)["pages"]}
        self.assertTrue(report["imovel/ap-001"]["duplicate_title"])
        self.assertFalse(report["imovel/ap-003"]["duplicate_title"])
        self.assertEqual(report["imovel/ap-001"]["override"]["title"], "Igual")
        self.assertIn("index.html", report)

    def test_page_without_override_falls_back_to_the_site_description(self):
        meta = seo.page_meta("x.test", {"site": {"title": "Site", "texts": {"hero_subtitle": "Sub do site"}}}, "index.html",
                             "<html><head><title>Site</title></head></html>")
        self.assertEqual((meta["title"], meta["description"], meta["noindex"]), ("Site", "Sub do site", False))


if __name__ == "__main__":
    unittest.main()
