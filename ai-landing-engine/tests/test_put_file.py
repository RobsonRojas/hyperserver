"""Operator tool: replace one file of an uploaded site through the safe publication path (openspec: esign-sign-page-document)."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

ENGINE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ENGINE)
import esign_button  # noqa: E402
import site_agent  # noqa: E402

OLD = "<!doctype html><html><body><main><h1>Antigo</h1></main></body></html>"
NEW = '<!doctype html><html><body><main><h1>Novo</h1><button id="sign">Assinar procuração</button></main><script>const A=1;</script></body></html>'


class PutFile(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp(prefix="put_file_")
        self.addCleanup(shutil.rmtree, self.root, True)
        self.site = os.path.join(self.root, "output", "meu-site-u1")
        os.makedirs(self.site)
        self.write(self.site, "index.html", OLD)
        self.write(self.site, "style.css", "h1{color:red}")
        self.new = os.path.join(self.root, "new.html")
        self.write(self.root, "new.html", NEW)

    def write(self, directory, name, text):
        with open(os.path.join(directory, name), "w", encoding="utf-8") as fh:
            fh.write(text)

    def read(self, name="index.html"):
        with open(os.path.join(self.site, name), encoding="utf-8") as fh:
            return fh.read()

    def test_it_replaces_the_file_and_keeps_the_others(self):
        result = site_agent.put_file(self.site, "index.html", self.new)
        self.assertEqual(self.read(), NEW)
        self.assertEqual(self.read("style.css"), "h1{color:red}")
        self.assertIn("substituído", result["summary"])

    def test_with_a_provider_the_platform_block_goes_on_the_page_with_the_site_domain_and_stays_hidden(self):
        site_agent.put_file(self.site, "index.html", self.new, esign_ready=True)
        page = self.read()
        self.assertIn('data-esign-domain="meu-site-u1" data-esign-unavailable data-esign-page-ready hidden', page)
        self.assertNotIn("Assinar documento", page)
        self.assertIn("<h1>Novo</h1>", page)
        self.assertNotIn("esign.js", page)

    def test_it_is_repeatable_and_brings_an_old_block_up_to_date(self):
        stale = esign_button.inject_static("meu-site-u1", {"pages": ["index.html"], "available": False}, {"index.html": NEW})["index.html"]
        self.assertIn("ainda não está disponível", stale)
        self.write(self.root, "stale.html", stale)
        site_agent.put_file(self.site, "index.html", os.path.join(self.root, "stale.html"), esign_ready=True)
        once = self.read()
        self.assertNotIn("ainda não está disponível", once)
        self.assertEqual(once.count("data-esign-button"), 1)
        site_agent.put_file(self.site, "index.html", self.new, esign_ready=True)
        site_agent.put_file(self.site, "index.html", self.new, esign_ready=True)
        self.assertEqual(self.read().count("data-esign-button"), 1)

    def test_without_the_flag_the_file_is_published_as_it_is(self):
        site_agent.put_file(self.site, "index.html", self.new)
        self.assertNotIn("data-esign-button", self.read())

    def test_what_it_refuses_changes_nothing(self):
        for rel, source in (("../evil.html", self.new), ("index.png", self.new), ("esign.js", self.new), ("index.html", os.path.join(self.root, "missing.html"))):
            with self.assertRaises(site_agent.CustomizationError, msg=rel):
                site_agent.put_file(self.site, rel, source)
        big = os.path.join(self.root, "big.html")
        with open(big, "w", encoding="utf-8") as fh:
            fh.write("<html>" + "x" * (site_agent.MAX_PUT_FILE_BYTES + 10) + "</html>")
        with self.assertRaises(site_agent.CustomizationError):
            site_agent.put_file(self.site, "index.html", big)
        bad = os.path.join(self.root, "bad.html")
        with open(bad, "wb") as fh:
            fh.write(b"\xff\xfe not utf-8")
        with self.assertRaises(site_agent.CustomizationError):
            site_agent.put_file(self.site, "index.html", bad)
        self.assertEqual(self.read(), OLD)
        self.assertFalse(os.path.exists(os.path.join(self.root, "output", "evil.html")))

    def test_a_page_the_upload_validator_rejects_publishes_nothing(self):
        self.write(self.root, "refresh.html", '<html><head><meta http-equiv="refresh" content="0; url=https://x.example"></head></html>')
        with self.assertRaises(site_agent.CustomizationError):
            site_agent.put_file(self.site, "index.html", os.path.join(self.root, "refresh.html"))
        self.assertEqual(self.read(), OLD)

    def test_the_command_line_prints_json_and_exits_non_zero_on_a_refusal(self):
        cmd = [sys.executable, os.path.join(ENGINE, "site_agent.py"), "put-file", "--site-dir", self.site, "--file", "index.html", "--from", self.new, "--esign-ready"]
        ok = subprocess.run(cmd, capture_output=True, text=True, timeout=60)
        self.assertEqual(ok.returncode, 0, ok.stdout + ok.stderr)
        self.assertTrue(json.loads(ok.stdout.splitlines()[-1])["ok"])
        self.assertIn("data-esign-page-ready", self.read())
        bad_cmd = [sys.executable, os.path.join(ENGINE, "site_agent.py"), "put-file", "--site-dir", self.site, "--file", "../x.html", "--from", self.new]
        bad = subprocess.run(bad_cmd, capture_output=True, text=True, timeout=60)
        self.assertNotEqual(bad.returncode, 0)
        self.assertIn("error", json.loads(bad.stdout.splitlines()[-1]))


if __name__ == "__main__":
    unittest.main()
