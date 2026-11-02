"""GTM and Meta Pixel integration (openspec: add-tracking-integrations-and-seo, 5.1)."""

from __future__ import annotations

import os
import shutil
import sys
import tempfile
import unittest

ENGINE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ENGINE_DIR not in sys.path:
    sys.path.insert(0, ENGINE_DIR)

import site_render  # noqa: E402
import tracking  # noqa: E402

PAGE = "<!DOCTYPE html><html><head><title>x</title></head><body><main>oi</main></body></html>"


def data(gtm="", pixel=""):
    return {"site": {"tracking": {"gtm": gtm, "pixel": pixel}}}


class TrackingTests(unittest.TestCase):
    def test_nothing_configured_changes_nothing(self):
        pages = {"index.html": PAGE}
        self.assertEqual(tracking.apply("x.test", {"site": {}}, pages), pages)
        self.assertEqual(tracking.apply("x.test", data("", ""), pages), pages)

    def test_identifiers_are_validated(self):
        self.assertEqual(tracking.normalize({"gtm": " gtm-abc1234 ", "pixel": "12345678"}), {"gtm": "GTM-ABC1234", "pixel": "12345678"})
        self.assertEqual(tracking.normalize({}), {"gtm": "", "pixel": ""})
        for bad in ({"gtm": "UA-123"}, {"gtm": "GTM-<script>"}, {"pixel": "abc"}, {"pixel": "123"}, {"pixel": "1234567890123456789012"}):
            with self.assertRaises(ValueError, msg=bad):
                tracking.normalize(bad)

    def test_every_html_page_gets_the_notice_and_a_loader_with_the_right_relative_path(self):
        out = tracking.apply("x.test", data("GTM-ABC1234", "1234567890"), {"index.html": PAGE, "imovel/a": PAGE, "style.css": "b{}"})
        self.assertIn(tracking.MARKER, out["index.html"])
        self.assertIn('src="tracking.js"', out["index.html"])
        self.assertIn('src="../tracking.js"', out["imovel/a"])
        self.assertIn('data-gtm="GTM-ABC1234"', out["index.html"])
        self.assertIn('data-pixel="1234567890"', out["index.html"])
        self.assertEqual(out["style.css"], "b{}")
        self.assertIn("tracking.js", out)

    def test_consent_is_scoped_to_the_site(self):
        # openspec: fix-tracking-consent-scope-per-site
        out = tracking.apply("a.test", data("GTM-ABC1234", ""), {"index.html": PAGE})["index.html"]
        self.assertIn('data-site="a.test"', out)
        js = tracking.LOADER_JS
        self.assertIn("'ss_consent:' + (me.getAttribute('data-site')", js)
        self.assertNotIn("KEY = 'ss_consent';", js)

    def test_html_never_contacts_the_providers_before_consent(self):
        out = tracking.apply("x.test", data("GTM-ABC1234", "1234567890"), {"index.html": PAGE})["index.html"]
        for host in ("googletagmanager.com", "facebook.net", "facebook.com", "fbq("):
            self.assertNotIn(host, out)
        self.assertIn("hidden", out)  # the notice starts hidden; the loader shows it only while no choice was made

    def test_only_one_provider_is_loaded_when_only_one_id_is_set(self):
        out = tracking.apply("x.test", data("", "1234567890"), {"index.html": PAGE})["index.html"]
        self.assertIn("data-pixel", out)
        self.assertNotIn("data-gtm", out)

    def test_stored_values_that_do_not_validate_are_not_rendered(self):
        pages = {"index.html": PAGE}
        self.assertEqual(tracking.apply("x.test", data('GTM-X"><script>', ""), pages), pages)

    def test_the_loader_waits_for_consent_and_signals_leads_only_on_receipt(self):
        js = tracking.LOADER_JS
        self.assertIn("'granted'", js)
        self.assertIn("'denied'", js)
        self.assertIn("res.status === 202", js)
        self.assertIn("generate_lead", js)
        self.assertIn("'Lead'", js)

    def test_flag_off_removes_everything(self):
        os.environ["TRACKING_ENABLED"] = "false"
        self.addCleanup(os.environ.pop, "TRACKING_ENABLED", None)
        pages = {"index.html": PAGE}
        self.assertEqual(tracking.apply("x.test", data("GTM-ABC1234", "1234567890"), pages), pages)

    def test_set_tracking_renders_then_clearing_an_id_removes_its_code(self):
        tmp = tempfile.mkdtemp(prefix="tracking-")
        self.addCleanup(shutil.rmtree, tmp, ignore_errors=True)
        site_render.instantiate("salon", "track-demo.test", tmp)
        site_dir = os.path.join(tmp, "track-demo.test")
        read = lambda: open(os.path.join(site_dir, "index.html"), encoding="utf-8").read()
        site_render.set_tracking(site_dir, {"gtm": "GTM-ABC1234", "pixel": "1234567890"})
        self.assertIn('data-pixel="1234567890"', read())
        self.assertTrue(os.path.isfile(os.path.join(site_dir, "tracking.js")))
        site_render.set_tracking(site_dir, {"gtm": "GTM-ABC1234", "pixel": ""})
        self.assertNotIn("data-pixel", read())
        self.assertIn("data-gtm", read())
        with self.assertRaises(ValueError):
            site_render.set_tracking(site_dir, {"gtm": "nope"})
        self.assertIn("data-gtm", read())  # a rejected value changes nothing


if __name__ == "__main__":
    unittest.main()
