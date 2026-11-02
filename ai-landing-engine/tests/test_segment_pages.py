"""Segment pages generator (openspec: add-segment-seo-pages, 3.2)."""

from __future__ import annotations

import os
import shutil
import sys
import tempfile
import unittest

ENGINE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ENGINE_DIR not in sys.path:
    sys.path.insert(0, ENGINE_DIR)

import segment_pages  # noqa: E402


class SegmentPagesTests(unittest.TestCase):
    def test_a_new_catalog_segment_gets_its_page_and_sitemap_entry(self):
        original = segment_pages.load_catalog
        segment_pages.load_catalog = lambda: original() + [{"name": "pet-shop", "title": "Pet shop", "description": "Site para pet shop."}]
        self.addCleanup(setattr, segment_pages, "load_catalog", original)
        pages = segment_pages.build_pages([])
        self.assertIn("segmentos/pet-shop/index.html", pages)
        self.assertIn("/segmentos/pet-shop/", pages["sitemap-marketing.xml"])

    def test_gallery_escapes_titles_and_handles_empty(self):
        pages = segment_pages.build_pages([{"domain": "a.test", "title": "<script>x</script>", "template": "salon"}])
        self.assertNotIn("<script>x</script>", pages["galeria/index.html"])
        self.assertIn("&lt;script&gt;", pages["galeria/index.html"])
        self.assertIn("Em breve", segment_pages.build_pages([])["galeria/index.html"])

    def test_build_replaces_the_previous_output_atomically(self):
        tmp = tempfile.mkdtemp(prefix="seg-")
        self.addCleanup(shutil.rmtree, tmp, ignore_errors=True)
        out = os.path.join(tmp, ".marketing")
        segment_pages.build(out, [])
        segment_pages.build(out, [{"domain": "b.test", "title": "B", "template": "salon"}])
        self.assertIn("b.test", open(os.path.join(out, "galeria", "index.html"), encoding="utf-8").read())
        self.assertFalse(os.path.exists(out + ".old"))


if __name__ == "__main__":
    unittest.main()
