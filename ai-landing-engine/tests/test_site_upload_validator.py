"""Unit and integration tests for site_upload_validator (openspec: custom-html-site-upload)."""

import os
import sys
import unittest

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))
import site_upload_validator


class TestSiteUploadValidator(unittest.TestCase):

    def test_valid_package_html_only(self):
        files = [
            {"path": "index.html", "content": "<!DOCTYPE html><html><body><h1>Hello</h1></body></html>"}
        ]
        valid, err, sanitized = site_upload_validator.validate_upload_package(files)
        self.assertTrue(valid)
        self.assertIsNone(err)
        self.assertEqual(len(sanitized), 1)
        self.assertEqual(sanitized[0]["path"], "index.html")

    def test_valid_package_with_css_and_js(self):
        files = [
            {"path": "index.html", "content": "<html><head><link rel='stylesheet' href='style.css'></head><body><h1>Hi</h1><script src='app.js'></script></body></html>"},
            {"path": "style.css", "content": "body { background: #fff; color: #333; }"},
            {"path": "app.js", "content": "console.log('Site ready');"}
        ]
        valid, err, sanitized = site_upload_validator.validate_upload_package(files)
        self.assertTrue(valid)
        self.assertIsNone(err)
        self.assertEqual(len(sanitized), 3)

    def test_missing_index_html(self):
        files = [
            {"path": "style.css", "content": "body { color: red; }"}
        ]
        valid, err, sanitized = site_upload_validator.validate_upload_package(files)
        self.assertFalse(valid)
        self.assertIn("required 'index.html' file is missing", err)

    def test_path_traversal_rejected(self):
        files = [
            {"path": "index.html", "content": "<html><body>ok</body></html>"},
            {"path": "../secret.txt", "content": "passwords"}
        ]
        valid, err, sanitized = site_upload_validator.validate_upload_package(files)
        self.assertFalse(valid)
        self.assertIn("path-traversal", err)

    def test_forbidden_extension_rejected(self):
        files = [
            {"path": "index.html", "content": "<html><body>ok</body></html>"},
            {"path": "script.php", "content": "<?php echo 1; ?>"}
        ]
        valid, err, sanitized = site_upload_validator.validate_upload_package(files)
        self.assertFalse(valid)
        self.assertIn("unsupported or forbidden file extension", err)

    def test_malicious_cryptomining_rejected(self):
        files = [
            {"path": "index.html", "content": "<html><body>ok</body></html>"},
            {"path": "miner.js", "content": "var miner = new CoinHive.Anonymous('site-key'); miner.start();"}
        ]
        valid, err, sanitized = site_upload_validator.validate_upload_package(files)
        self.assertFalse(valid)
        self.assertIn("cryptomining", err)

    def test_php_tag_in_html_rejected(self):
        files = [
            {"path": "index.html", "content": "<html><body><?php phpinfo(); ?></body></html>"}
        ]
        valid, err, sanitized = site_upload_validator.validate_upload_package(files)
        self.assertFalse(valid)
        self.assertIn("PHP executable tag", err)

    def test_file_size_exceeded(self):
        oversized = "a" * (2 * 1024 * 1024 + 10)
        files = [
            {"path": "index.html", "content": oversized}
        ]
        valid, err, sanitized = site_upload_validator.validate_upload_package(files)
        self.assertFalse(valid)
        self.assertIn("exceeds max size limit", err)

    def test_server_template_tags_rejected(self):
        files = [{"path": "index.html", "content": "<html><body>{{ username }}</body></html>"}]
        valid, err, sanitized = site_upload_validator.validate_upload_package(files)
        self.assertFalse(valid)
        self.assertIn("template tag", err)

    def test_dangerous_external_redirect_rejected(self):
        files = [{"path": "index.html", "content": "<meta http-equiv='refresh' content='0;url=https://evil.example'>"}]
        valid, err, sanitized = site_upload_validator.validate_upload_package(files)
        self.assertFalse(valid)
        self.assertIn("external redirect", err)

    def test_htm_extension_rejected(self):
        files = [{"path": "index.html", "content": "<html></html>"}, {"path": "page.htm", "content": "<html></html>"}]
        valid, err, sanitized = site_upload_validator.validate_upload_package(files)
        self.assertFalse(valid)
        self.assertIn("unsupported or forbidden file extension", err)


if __name__ == "__main__":
    unittest.main()
