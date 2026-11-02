"""WhatsApp share link on sites (openspec: add-whatsapp-share, 3.1)."""

from __future__ import annotations

import os
import shutil
import sys
import tempfile
import unittest
from urllib.parse import parse_qs, unquote, urlsplit

ENGINE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ENGINE_DIR not in sys.path:
    sys.path.insert(0, ENGINE_DIR)

import share  # noqa: E402
import site_render  # noqa: E402

PAGE = "<!DOCTYPE html><html><head><title>x</title></head><body><p>oi</p></body></html>"


def data(on):
    return {"site": {"title": "Salão da Ana", "share": {"whatsapp": on}}}


class ShareTests(unittest.TestCase):
    def test_default_has_no_button(self):
        self.assertEqual(share.apply("x.test", {"site": {}}, {"index.html": PAGE})["index.html"], PAGE)
        self.assertEqual(share.apply("x.test", data(False), {"index.html": PAGE})["index.html"], PAGE)

    def test_enabled_adds_a_plain_link_to_every_html_page_with_its_own_address(self):
        out = share.apply("x.test", data(True), {"index.html": PAGE, "imovel/a": PAGE, "style.css": "b{}"})
        self.assertIn(share.MARKER, out["index.html"])
        self.assertEqual(out["style.css"], "b{}")
        self.assertNotIn("<script", out["index.html"].split("<body>")[1])
        link = out["imovel/a"].split('href="')[1].split('"')[0].replace("&amp;", "&")
        text = parse_qs(urlsplit(link).query)["text"][0]
        self.assertIn("https://x.test/imovel/a", text)
        self.assertIn("Salão da Ana", text)

    def test_special_characters_survive_encoding(self):
        link = share.share_link("Olá & até já #1 100%", "https://x.test/")
        self.assertTrue(link.startswith("https://wa.me/?text="))
        self.assertNotIn("&", link.split("text=")[1])
        self.assertNotIn("#", link)
        self.assertEqual(unquote(link.split("text=")[1]), "Olá & até já #1 100% https://x.test/")

    def test_long_text_is_cut(self):
        link = share.share_link("a" * 1000, "https://x.test/")
        self.assertLessEqual(len(unquote(link.split("text=")[1])), share.MAX_TEXT + 1 + len("https://x.test/"))

    def test_normalize_needs_a_boolean(self):
        with self.assertRaises(ValueError):
            share.normalize({"whatsapp": "yes"})
        self.assertEqual(share.normalize({"whatsapp": True}), {"whatsapp": True})

    def test_set_share_renders_and_removes_it_on_a_real_site(self):
        tmp = tempfile.mkdtemp(prefix="share-")
        self.addCleanup(shutil.rmtree, tmp, ignore_errors=True)
        site_render.instantiate("salon", "share-demo.test", tmp)
        site_dir = os.path.join(tmp, "share-demo.test")
        read = lambda: open(os.path.join(site_dir, "index.html"), encoding="utf-8").read()
        self.assertNotIn(share.MARKER, read())
        site_render.set_share(site_dir, {"whatsapp": True})
        self.assertIn(share.MARKER, read())
        self.assertTrue(site_render.read_settings(site_dir)["share"]["whatsapp"])
        site_render.set_share(site_dir, {"whatsapp": False})
        self.assertNotIn(share.MARKER, read())


if __name__ == "__main__":
    unittest.main()
