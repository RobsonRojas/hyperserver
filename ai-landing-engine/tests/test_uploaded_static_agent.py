"""Unit tests for AI editing of uploaded static sites."""

from __future__ import annotations

import os
import shutil
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))
import site_agent
import llm_adapter


class TestUploadedStaticAgent(unittest.TestCase):

    def setUp(self):
        self.site_dir = tempfile.mkdtemp(prefix="uploaded_static_agent_")
        with open(os.path.join(self.site_dir, "index.html"), "w", encoding="utf-8") as fh:
            fh.write("<html><body><h1>Old title</h1></body></html>")
        with open(os.path.join(self.site_dir, "style.css"), "w", encoding="utf-8") as fh:
            fh.write("h1 { color: blue; }")

    def tearDown(self):
        shutil.rmtree(self.site_dir, ignore_errors=True)

    def test_detects_uploaded_static_site(self):
        self.assertTrue(site_agent.is_uploaded_static_site(self.site_dir))

    def test_replaces_text_and_preserves_other_file(self):
        result = site_agent.apply_instruction(
            self.site_dir,
            'substitua "Old title" por "New title"',
        )
        with open(os.path.join(self.site_dir, "index.html"), encoding="utf-8") as fh:
            html = fh.read()
        with open(os.path.join(self.site_dir, "style.css"), encoding="utf-8") as fh:
            css = fh.read()
        self.assertIn("New title", html)
        self.assertEqual(css, "h1 { color: blue; }")
        self.assertEqual(result["files"], ["index.html"])

    def test_static_inventory_excludes_unsupported_files(self):
        with open(os.path.join(self.site_dir, "notes.txt"), "w", encoding="utf-8"):
            pass
        inventory = llm_adapter.build_inventory(self.site_dir)
        self.assertIn("index.html", inventory["files"])
        self.assertIn("style.css", inventory["files"])
        self.assertNotIn("notes.txt", inventory["files"])
        self.assertTrue(all(os.path.splitext(path)[1].lower() in {".html", ".css", ".js"}
                            for path in inventory["files"]))

    def test_explicit_template_mode_preserves_template_routing(self):
        with self.assertRaises(site_agent.CustomizationError):
            site_agent.apply_instruction(
                self.site_dir,
                'substitua "Old title" por "New title"',
                customization_mode="template",
            )

    def test_rejected_unsafe_edit_rolls_back(self):
        with self.assertRaises(site_agent.CustomizationError) as ctx:
            site_agent.replace_in_uploaded_file(
                self.site_dir,
                "index.html",
                "Old title",
                "<?php echo 1; ?>",
            )
        self.assertIn("validation failed", str(ctx.exception))
        with open(os.path.join(self.site_dir, "index.html"), encoding="utf-8") as fh:
            self.assertIn("Old title", fh.read())


if __name__ == "__main__":
    unittest.main()
