"""Unit tests for site_compression.py (openspec: productionize-runtime-p1, 2.1 and 2.5)."""

import gzip
import os
import shutil
import sys
import tempfile
import unittest

ENGINE = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, ENGINE)
import site_compression  # noqa: E402


class CompressionTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="compression-")

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def write(self, name, data):
        path = os.path.join(self.tmp, name)
        with open(path, "wb") as fh:
            fh.write(data)
        return path

    def test_gzip_variant_round_trips(self):
        path = self.write("page.html", b"<p>hello</p>" * 300)
        site_compression.write_variants(path)
        with open(path + ".gz", "rb") as fh:
            self.assertEqual(gzip.decompress(fh.read()), b"<p>hello</p>" * 300)

    def test_brotli_variant_comes_from_the_helper_when_built(self):
        helper = site_compression.brotli_helper()
        if helper is None:
            self.skipTest("brotli_compress helper not built")
        path = self.write("page.html", b"<p>hello</p>" * 300)
        site_compression.write_variants(path)
        self.assertTrue(os.path.isfile(path + ".br"))
        self.assertLess(os.path.getsize(path + ".br"), os.path.getsize(path + ".gz") + 1)

    def test_small_files_get_no_variants(self):
        path = self.write("tiny.css", b"a{}")
        self.assertEqual(site_compression.write_variants(path), [])
        self.assertFalse(os.path.exists(path + ".gz"))

    def test_non_textual_files_get_no_variants(self):
        path = self.write("logo.png", b"x" * 5000)
        self.assertEqual(site_compression.write_variants(path), [])

    def test_stale_variants_are_removed_when_the_file_shrinks(self):
        path = self.write("page.html", b"x" * 5000)
        site_compression.write_variants(path)
        self.write("page.html", b"short")
        site_compression.write_variants(os.path.join(self.tmp, "page.html"))
        self.assertFalse(os.path.exists(path + ".gz"))

    def test_rebuild_removes_orphan_variants(self):
        orphan = self.write("gone.html.gz", b"left over")
        site_compression.rebuild_tree(self.tmp)
        self.assertFalse(os.path.exists(orphan))

    def test_rebuild_generates_variants_for_existing_files(self):
        path = self.write("index.html", b"<p>x</p>" * 400)
        generated = site_compression.rebuild_tree(self.tmp)
        self.assertIn(path + ".gz", generated)


if __name__ == "__main__":
    unittest.main()
