"""Platform badge (openspec: add-powered-by-badge, group 3.1)."""

from __future__ import annotations

import os
import sys
import tempfile
import shutil
import unittest

ENGINE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ENGINE_DIR not in sys.path:
    sys.path.insert(0, ENGINE_DIR)

import badge  # noqa: E402
import site_render  # noqa: E402

PAGE = "<!DOCTYPE html><html><head><title>x</title></head><body><footer>f</footer></body></html>"


class BadgeTests(unittest.TestCase):
    def setUp(self):
        self.old = os.environ.get("BADGE_ENABLED")
        os.environ["BADGE_ENABLED"] = "true"
        self.addCleanup(self.restore)

    def restore(self):
        if self.old is None:
            os.environ.pop("BADGE_ENABLED", None)
        else:
            os.environ["BADGE_ENABLED"] = self.old

    def data(self, **badge_settings):
        return {"site": {"badge": badge_settings}} if badge_settings else {"site": {}}

    def test_shown_in_every_html_page_but_not_in_other_files(self):
        pages = {"index.html": PAGE, "imovel/a": PAGE, "style.css": "body{}"}
        out = badge.apply("x.test", self.data(show=True, ref="abc123"), pages)
        self.assertIn(badge.MARKER, out["index.html"])
        self.assertIn(badge.MARKER, out["imovel/a"])
        self.assertEqual(out["style.css"], "body{}")
        self.assertLess(out["index.html"].index(badge.MARKER), out["index.html"].index("</body>"))

    def test_omitted_when_the_plan_removes_it_or_data_is_missing(self):
        self.assertEqual(badge.apply("x.test", self.data(show=False), {"index.html": PAGE})["index.html"], PAGE)
        self.assertEqual(badge.apply("x.test", self.data(), {"index.html": PAGE})["index.html"], PAGE)

    def test_switched_off_by_the_flag(self):
        os.environ["BADGE_ENABLED"] = "false"
        self.assertEqual(badge.apply("x.test", self.data(show=True), {"index.html": PAGE})["index.html"], PAGE)

    def test_link_carries_ref_and_is_safe(self):
        out = badge.apply("x.test", self.data(show=True, ref="abc123"), {"index.html": PAGE})["index.html"]
        self.assertIn("ref=abc123&amp;utm_source=badge", out)
        self.assertIn('rel="noopener nofollow"', out)
        self.assertIn("aria-label=", out)
        no_ref = badge.apply("x.test", self.data(show=True), {"index.html": PAGE})["index.html"]
        self.assertNotIn("?ref=", no_ref)

    def test_page_without_footer_or_body_still_gets_the_badge_once(self):
        bare = "<!DOCTYPE html><html><head></head>"
        out = badge.apply("x.test", self.data(show=True), {"index.html": bare})["index.html"]
        self.assertEqual(out.count(badge.MARKER), 1)
        again = badge.apply("x.test", self.data(show=True), {"index.html": out})["index.html"]
        self.assertEqual(again.count(badge.MARKER), 1)

    def test_normalize_rejects_a_bad_ref(self):
        with self.assertRaises(ValueError):
            badge.normalize({"show": True, "ref": "<script>"})
        self.assertEqual(badge.normalize({"show": 1, "ref": "ABC123"}), {"show": True, "ref": "abc123"})

    def test_set_badge_renders_and_removes_it_on_a_real_site(self):
        tmp = tempfile.mkdtemp(prefix="badge-")
        self.addCleanup(shutil.rmtree, tmp, ignore_errors=True)
        site_render.instantiate("salon", "badge-demo.test", tmp)
        site_dir = os.path.join(tmp, "badge-demo.test")
        site_render.set_badge(site_dir, {"show": True, "ref": "abc123"})
        html = open(os.path.join(site_dir, "index.html"), encoding="utf-8").read()
        self.assertIn(badge.MARKER, html)
        self.assertEqual(site_render.set_badge(site_dir, {"show": True, "ref": "abc123"})["status"], "unchanged")
        site_render.set_badge(site_dir, {"show": False, "ref": ""})
        html = open(os.path.join(site_dir, "index.html"), encoding="utf-8").read()
        self.assertNotIn(badge.MARKER, html)


if __name__ == "__main__":
    unittest.main()
