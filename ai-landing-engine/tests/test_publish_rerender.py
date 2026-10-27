"""Atomic re-render of a generated site (openspec: productionize-runtime-p1, 4.5)."""

import os
import shutil
import sys
import tempfile
import unittest
from unittest import mock

ENGINE = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, ENGINE)
import site_render  # noqa: E402


class PublishRerenderTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="rerender-")
        self.site = site_render.instantiate("salon", "rerender.example.test", self.tmp)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_rerender_publishes_and_keeps_the_site_readable(self):
        result = site_render.publish_rerender(self.site)
        self.assertIn("index.html", result["pages"])
        self.assertTrue(os.path.isfile(os.path.join(self.site, "index.html")))
        self.assertEqual(os.listdir(os.path.join(self.tmp, ".staging")), [])

    def test_failed_render_keeps_the_previous_release(self):
        with open(os.path.join(self.site, "index.html"), encoding="utf-8") as fh:
            before = fh.read()
        with mock.patch.object(site_render, "render_site", side_effect=RuntimeError("boom")):
            with self.assertRaises(RuntimeError):
                site_render.publish_rerender(self.site)
        with open(os.path.join(self.site, "index.html"), encoding="utf-8") as fh:
            self.assertEqual(fh.read(), before)

    def test_missing_site_fails_without_creating_one(self):
        shutil.rmtree(self.site)
        with self.assertRaises(Exception):
            site_render.publish_rerender(self.site)
        self.assertFalse(os.path.exists(self.site))


if __name__ == "__main__":
    unittest.main()
