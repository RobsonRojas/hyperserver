"""CRM form definitions and rendering (openspec: add-crm-module, 2.1-2.3 and 7.6).  python3 -m unittest tests.test_crm_forms"""

from __future__ import annotations

import copy
import os
import re
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import crm_forms  # noqa: E402

FORM_ID = "0123456789abcdef"


def form(**over):
    base = crm_forms.from_template("contact")
    base.update({"id": FORM_ID, "version": 1, "published": True})
    base.update(over)
    return base


PAGES = {"index.html": "<html><body><main><h1>Oi</h1></main></body></html>"}
DATA = lambda f, enabled=True: {"site": {"crm": {"enabled": enabled, "forms": [f]}}}  # noqa: E731


class Environment(unittest.TestCase):
    def setUp(self):
        self._saved = {k: os.environ.get(k) for k in ("DEPLOY_SECRET", "CRM_ENABLED")}
        os.environ["DEPLOY_SECRET"] = "crm-forms-test"
        os.environ.pop("CRM_ENABLED", None)

    def tearDown(self):
        for key, value in self._saved.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value


class TemplateTests(Environment):
    def test_catalog_has_the_five_templates(self):
        ids = {t["id"] for t in crm_forms.template_catalog()}
        self.assertTrue({"contact", "quote", "appointment", "newsletter", "support"} <= ids)

    def test_every_template_is_a_valid_form(self):
        for item in crm_forms.template_catalog():
            f = crm_forms.from_template(item["id"])
            f.update({"id": FORM_ID, "version": 1})
            crm_forms.normalize_state({"enabled": True, "forms": [f]})

    def test_customizing_a_copy_leaves_the_catalog_intact(self):
        a = crm_forms.from_template("contact")
        a["fields"].append({"key": "extra", "label": "Extra", "type": "text"})
        b = crm_forms.from_template("contact")
        self.assertNotIn("extra", [f["key"] for f in b["fields"]])

    def test_unknown_template(self):
        with self.assertRaises(ValueError):
            crm_forms.from_template("nope")


class NormalizeTests(Environment):
    def reasons(self, f):
        with self.assertRaises(ValueError) as ctx:
            crm_forms.normalize_state({"enabled": True, "forms": [f]})
        return str(ctx.exception)

    def test_valid_state_is_returned_cleaned(self):
        out = crm_forms.normalize_state({"enabled": True, "forms": [form()]})
        self.assertTrue(out["enabled"])
        self.assertEqual(out["forms"][0]["id"], FORM_ID)

    def test_duplicate_keys_rejected(self):
        f = form()
        f["fields"].append(copy.deepcopy(f["fields"][0]))
        self.assertIn("duplicated key", self.reasons(f))

    def test_too_many_fields(self):
        f = form(fields=[{"key": f"f{i}", "label": "x", "type": "text"} for i in range(crm_forms.MAX_FIELDS + 1)])
        self.assertIn("up to 40", self.reasons(f))

    def test_markup_in_label(self):
        f = form()
        f["fields"][0]["label"] = "<script>x</script>"
        self.assertIn("markup", self.reasons(f))

    def test_redirect_must_stay_on_the_site(self):
        for bad in ("https://evil.example/x.html", "//evil.example/a.html", "../a.html", "javascript:alert(1)"):
            self.assertIn("redirect", self.reasons(form(redirect=bad)), bad)
        crm_forms.normalize_state({"enabled": True, "forms": [form(redirect="obrigado.html")]})

    def test_reserved_and_malformed_keys(self):
        for key in ("website", "t", "consent", "Name", "1a", "a-b"):
            f = form()
            f["fields"][0]["key"] = key
            self.assertIn("key", self.reasons(f), key)

    def test_choice_needs_options(self):
        f = form(fields=[{"key": "c", "label": "Escolha", "type": "select"}])
        self.assertIn("options", self.reasons(f))

    def test_retention_bounds(self):
        self.assertIn("retention_days", self.reasons(form(retention_days=1)))

    def test_bad_form_id(self):
        self.assertIn("id", self.reasons(form(id="short")))

    def test_too_many_forms(self):
        forms = []
        for i in range(crm_forms.MAX_FORMS_PER_SITE + 1):
            forms.append(form(id=f"{i:016x}"))
        with self.assertRaises(ValueError):
            crm_forms.normalize_state({"enabled": True, "forms": forms})


class RenderTests(Environment):
    def render(self, f, enabled=True):
        return crm_forms.inject("meu.example", DATA(f, enabled), PAGES, now=1000)

    def test_published_form_is_rendered_with_labels_consent_honeypot_and_token(self):
        out = self.render(form())["index.html"]
        self.assertIn(f'action="/crm/meu.example/{FORM_ID}"', out)
        self.assertIn("<label", out)
        self.assertIn('name="consent"', out)
        self.assertIn('name="website"', out)
        self.assertRegex(out, r'name="t" value="1000\.[0-9a-f]{64}"')

    def test_absent_when_disabled_unpublished_or_without_secret(self):
        self.assertEqual(self.render(form(), enabled=False), PAGES)
        self.assertEqual(self.render(form(published=False)), PAGES)
        del os.environ["DEPLOY_SECRET"]
        self.assertEqual(self.render(form()), PAGES)

    def test_rollback_switch(self):
        os.environ["CRM_ENABLED"] = "false"
        self.assertEqual(self.render(form()), PAGES)

    def test_token_binds_domain_form_and_version(self):
        key = crm_forms.signing_key()
        t1 = crm_forms.make_token("a.example", FORM_ID, 1, 5, key)
        self.assertNotEqual(t1, crm_forms.make_token("b.example", FORM_ID, 1, 5, key))
        self.assertNotEqual(t1, crm_forms.make_token("a.example", "f" * 16, 1, 5, key))
        self.assertNotEqual(t1, crm_forms.make_token("a.example", FORM_ID, 2, 5, key))

    def test_labels_are_escaped_and_no_script_is_added(self):
        f = form()
        f["fields"][0]["label"] = "Nome & sobrenome"
        out = self.render(f)["index.html"]
        self.assertIn("Nome &amp; sobrenome", out)
        self.assertNotIn("<script", out)

    def test_choice_fields_render(self):
        out = self.render(form(fields=[
            {"key": "s", "label": "Serviço", "type": "select", "options": ["A", "B"]},
            {"key": "m", "label": "Interesses", "type": "multiselect", "options": ["X", "Y"]}]))["index.html"]
        self.assertIn("<select", out)
        self.assertIn('name="m" value="X"', out)

    def test_other_pages_untouched(self):
        pages = dict(PAGES, **{"sobre.html": "<main></main>"})
        out = crm_forms.inject("meu.example", DATA(form()), pages, now=1)
        self.assertEqual(out["sobre.html"], "<main></main>")



class FileField(Environment):
    def _form(self, **field):
        base = {"key": "cv", "label": "Currículo", "type": "file", "required": True}
        base.update(field)
        f = form()
        f["fields"] = f["fields"] + [base]
        return f

    def _state(self, f):
        return crm_forms.normalize_state({"enabled": True, "forms": [f]})

    def test_defaults_are_filled(self):
        field = self._state(self._form())["forms"][0]["fields"][-1]
        self.assertEqual(field["max_files"], 1)
        self.assertEqual(field["max_bytes"], crm_forms.DEFAULT_FILE_BYTES)
        self.assertEqual(field["accept"], list(crm_forms.FILE_KINDS))
        self.assertFalse(field["searchable"])

    def test_invalid_options_are_rejected(self):
        for bad in ({"max_files": 0}, {"max_files": 6}, {"max_bytes": 0}, {"max_bytes": crm_forms.MAX_FILE_BYTES + 1},
                    {"accept": ["exe"]}, {"accept": []}, {"max_files": True}):
            with self.assertRaises(ValueError, msg=str(bad)):
                self._state(self._form(**bad))

    def test_form_with_file_is_multipart(self):
        state = self._state(self._form(max_files=2, accept=["pdf", "png"]))
        out = crm_forms.inject("a.example.com", DATA(state["forms"][0]), PAGES, now=1000)["index.html"]
        self.assertIn('enctype="multipart/form-data"', out)
        self.assertIn('type="file"', out)
        self.assertIn('accept=".pdf,.png"', out)
        self.assertIn(" multiple", out)

    def test_form_without_file_is_not_multipart(self):
        out = crm_forms.inject("a.example.com", DATA(form()), PAGES, now=1000)["index.html"]
        self.assertNotIn("multipart", out)

if __name__ == "__main__":
    unittest.main()
