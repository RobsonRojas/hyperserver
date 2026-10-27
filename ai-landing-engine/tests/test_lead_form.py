"""Tests for lead_form.py and set_form (openspec: add-growth-features, group 1)."""

import hashlib
import hmac
import os
import re
import shutil
import sys
import tempfile
import unittest
from unittest import mock

ENGINE = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, ENGINE)
import lead_form  # noqa: E402
import site_render  # noqa: E402

FORM = {
    "enabled": True,
    "fields": ["name", "email", "phone", "message"],
    "required": ["name", "email", "message"],
    "consent_text": "Concordo em ser contatado sobre este pedido.",
    "consent_version": "v1",
    "notify_email": "dono@example.com",
    "retention_days": 90,
}


def read_index(site_dir):
    with open(os.path.join(site_dir, "index.html"), encoding="utf-8") as fh:
        return fh.read()


class FormSettingsTests(unittest.TestCase):
    def test_valid_settings_are_kept(self):
        cleaned = lead_form.normalize(FORM)
        self.assertEqual(cleaned["fields"], ["name", "email", "phone", "message"])
        self.assertEqual(cleaned["retention_days"], 90)

    def test_unknown_field_and_bad_retention_are_rejected(self):
        with self.assertRaises(ValueError) as ctx:
            lead_form.normalize(dict(FORM, fields=["name", "cpf"], retention_days=1))
        self.assertIn("fields", str(ctx.exception))
        self.assertIn("retention_days", str(ctx.exception))

    def test_required_must_be_a_shown_field(self):
        with self.assertRaises(ValueError):
            lead_form.normalize(dict(FORM, fields=["name"], required=["email"]))

    def test_bad_notify_address_is_rejected(self):
        with self.assertRaises(ValueError):
            lead_form.normalize(dict(FORM, notify_email="nao-e-email"))


class RenderTests(unittest.TestCase):
    def setUp(self):
        self.env = mock.patch.dict(os.environ, {"DEPLOY_SECRET": "unit-test-secret"})
        self.env.start()

    def tearDown(self):
        self.env.stop()

    def test_form_has_labels_consent_honeypot_and_token(self):
        block = lead_form.render_form("x.example", FORM, lead_form.signing_key(), now=1_000)
        for field in ["name", "email", "phone", "message"]:
            self.assertRegex(block, rf'<label for="lead-{field}">')
        self.assertIn('name="website"', block)
        self.assertIn('type="checkbox" name="consent"', block)
        self.assertIn('action="/forms/x.example"', block)
        self.assertRegex(block, r'name="t" value="1000\.[0-9a-f]{64}"')

    def test_token_is_an_hmac_the_edge_can_verify(self):
        key = lead_form.signing_key()
        token = lead_form.make_token("x.example", 1_000, key)
        expected = hmac.new(key, b"x.example|1000", hashlib.sha256).hexdigest()
        self.assertEqual(token, f"1000.{expected}")
        self.assertNotEqual(lead_form.make_token("other.example", 1_000, key), token)

    def test_signing_key_is_derived_not_the_raw_secret(self):
        self.assertNotEqual(lead_form.signing_key(), b"unit-test-secret")

    def test_no_secret_means_no_form(self):
        with mock.patch.dict(os.environ, {"DEPLOY_SECRET": ""}):
            self.assertEqual(lead_form.render_form("x.example", FORM, lead_form.signing_key()), "")

    def test_disabled_form_is_absent_from_the_home_page(self):
        data = site_render.load_default_data("salon")
        data["site"]["form"] = dict(FORM, enabled=False)
        self.assertNotIn("lead-form", site_render.render_site("salon", "x.example", data)["index.html"])

    def test_enabled_form_is_only_on_the_home_page(self):
        data = site_render.load_default_data("real-estate")
        data["site"]["form"] = FORM
        pages = site_render.render_site("real-estate", "x.example", data)
        self.assertIn("lead-form", pages["index.html"])
        self.assertNotIn("lead-form", pages["imovel/ap-001"])


class SetFormTests(unittest.TestCase):
    def setUp(self):
        self.env = mock.patch.dict(os.environ, {"DEPLOY_SECRET": "unit-test-secret"})
        self.env.start()
        self.root = tempfile.mkdtemp(prefix="lead-form-")
        self.site = site_render.instantiate("salon", "form.example", self.root)

    def tearDown(self):
        self.env.stop()
        shutil.rmtree(self.root, ignore_errors=True)

    def test_set_form_publishes_the_form_and_keeps_the_site(self):
        before = read_index(self.site)
        result = lead_form.normalize(FORM)
        site_render.set_form(self.site, result)
        after = read_index(self.site)
        self.assertNotIn("lead-form", before)
        self.assertIn("lead-form", after)
        self.assertIn("Salão", after)
        self.assertTrue(os.path.isfile(os.path.join(self.site, "sitemap.xml")))

    def test_set_form_rejects_invalid_settings_without_publishing(self):
        before = read_index(self.site)
        with self.assertRaises(ValueError):
            site_render.set_form(self.site, dict(FORM, notify_email="x"))
        self.assertEqual(read_index(self.site), before)

    def test_disabling_removes_the_form_on_the_next_publish(self):
        site_render.set_form(self.site, lead_form.normalize(FORM))
        site_render.set_form(self.site, lead_form.normalize(dict(FORM, enabled=False)))
        self.assertNotIn("lead-form", read_index(self.site))


if __name__ == "__main__":
    unittest.main()
