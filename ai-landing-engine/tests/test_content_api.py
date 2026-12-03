"""Unit tests for content_api (openspec: add-site-content-editor, task 4.1).

Each test generates its own site in a temporary directory, so the repository's
output directory is never touched.
"""

from __future__ import annotations

import copy
import os
import shutil
import sys
import tempfile
import unittest
from unittest import mock

ENGINE_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, ENGINE_DIR)

import content_api  # noqa: E402
import site_render  # noqa: E402


class ContentApiCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="content-api-")
        self.domain = "editor-test.example.test"
        self.site = site_render.instantiate("salon", self.domain, self.tmp)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def current(self):
        return site_render.read_site_data(self.site)

    def content(self):
        return content_api.read_content(self.site)["content"]

    def page(self):
        with open(os.path.join(self.site, "index.html"), encoding="utf-8") as fh:
            return fh.read()


class ReadTests(ContentApiCase):
    def test_read_returns_editable_parts_and_descriptor(self):
        result = content_api.read_content(self.site)
        self.assertEqual(result["template"], "salon")
        self.assertEqual({s["id"] for s in result["descriptor"]["sections"]},
                         {"site", "menu", "texts", "items"})
        header = result["content"]["site"]["header"]
        self.assertTrue(header["color"].startswith("#"))

    def test_descriptor_lists_each_text_key_as_a_field(self):
        result = content_api.read_content(self.site)
        text_paths = {f["path"] for f in next(
            s for s in result["descriptor"]["sections"] if s["id"] == "texts")["fields"]}
        expected = {f"site.texts.{k}" for k in result["content"]["site"]["texts"]}
        self.assertEqual(text_paths, expected)


class ValidationTests(ContentApiCase):
    def test_valid_color_is_normalized_and_applied(self):
        result = content_api.apply_content(
            self.site, {"content": {"site": {"header": {"color": "#ABC"}}}})
        self.assertEqual(result["changed"], ["site.header.color"])
        self.assertEqual(self.current()["site"]["header"]["color"], "#abc")
        self.assertIn("#abc", self.page().lower())

    def test_invalid_color_is_reported_on_its_field(self):
        before = self.current()
        with self.assertRaises(content_api.ContentError) as ctx:
            content_api.apply_content(self.site, {"content": {"site": {"header": {"color": "nope"}}}})
        self.assertIn("site.header.color", ctx.exception.errors)
        self.assertEqual(self.current(), before)

    def test_markup_in_plain_text_is_rejected(self):
        with self.assertRaises(content_api.ContentError) as ctx:
            content_api.apply_content(self.site, {"content": {"site": {"title": "<script>x</script>"}}})
        self.assertIn("site.title", ctx.exception.errors)

    def test_unsafe_menu_url_is_rejected(self):
        with self.assertRaises(content_api.ContentError) as ctx:
            content_api.apply_content(self.site, {"content": {"site": {"menu": [
                {"label": "Ok", "href": "/ok"},
                {"label": "Bad", "href": "javascript:alert(1)"},
            ]}}})
        self.assertIn("site.menu[1].href", ctx.exception.errors)
        self.assertNotIn("site.menu[0].href", ctx.exception.errors)

    def test_anchor_and_relative_and_https_urls_are_accepted(self):
        content_api.apply_content(self.site, {"content": {"site": {"menu": [
            {"label": "Serviços", "href": "#servicos"},
            {"label": "Início", "href": "/index.html"},
            {"label": "Site", "href": "https://example.com/x"},
        ]}}})
        hrefs = [e["href"] for e in self.current()["site"]["menu"]]
        self.assertEqual(hrefs, ["#servicos", "/index.html", "https://example.com/x"])

    def test_unknown_field_is_rejected(self):
        with self.assertRaises(content_api.ContentError) as ctx:
            content_api.apply_content(self.site, {"content": {"site": {"css": "body{}"}}})
        self.assertIn("site.css", ctx.exception.errors)

    def test_unknown_text_key_is_rejected(self):
        with self.assertRaises(content_api.ContentError) as ctx:
            content_api.apply_content(self.site, {"content": {"site": {"texts": {"nao_existe": "x"}}}})
        self.assertIn("site.texts.nao_existe", ctx.exception.errors)

    def test_empty_required_title_is_rejected(self):
        with self.assertRaises(content_api.ContentError) as ctx:
            content_api.apply_content(self.site, {"content": {"site": {"title": "   "}}})
        self.assertIn("site.title", ctx.exception.errors)

    def test_all_field_errors_are_reported_together(self):
        with self.assertRaises(content_api.ContentError) as ctx:
            content_api.apply_content(self.site, {"content": {"site": {
                "title": "", "header": {"color": "nope"}}}})
        self.assertEqual({"site.title", "site.header.color"}, set(ctx.exception.errors))


class ItemTests(ContentApiCase):
    # real-estate has a catalog; salon does not.
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="content-api-")
        self.domain = "items-test.example.test"
        self.site = site_render.instantiate("real-estate", self.domain, self.tmp)

    def test_items_list_round_trips_without_change(self):
        result = content_api.apply_content(self.site, {"content": {"items": self.content()["items"]}})
        self.assertEqual(result["changed"], [])

    def test_item_field_change_is_reported_by_field(self):
        content = self.content()
        if not content["items"]:
            self.fail("real-estate template should have catalog items")
        target = content["items"][0]
        key = next(k for k in target if k != "id")
        target[key] = "novo valor"
        result = content_api.apply_content(self.site, {"content": {"items": content["items"]}})
        self.assertIn(f"items[{target['id']}].{key}", result["changed"])

    def test_duplicate_item_ids_are_rejected(self):
        content = self.content()
        if not content["items"]:
            self.fail("real-estate template should have catalog items")
        dup = [copy.deepcopy(content["items"][0]), copy.deepcopy(content["items"][0])]
        with self.assertRaises(content_api.ContentError) as ctx:
            content_api.apply_content(self.site, {"content": {"items": dup}})
        self.assertTrue(any(k.endswith(".id") for k in ctx.exception.errors))


class AtomicityTests(ContentApiCase):
    def test_render_failure_restores_previous_files(self):
        before_page = self.page()
        before_data = self.current()
        with mock.patch.object(site_render, "render_site", side_effect=RuntimeError("boom")):
            with self.assertRaises(content_api.ContentError) as ctx:
                content_api.apply_content(self.site, {"content": {"site": {"header": {"color": "#00ff00"}}}})
        self.assertIn("render", ctx.exception.errors)
        self.assertEqual(self.page(), before_page)
        self.assertEqual(self.current(), before_data)

    def test_failed_validation_never_calls_render(self):
        with mock.patch.object(site_render, "render_site") as render:
            with self.assertRaises(content_api.ContentError):
                content_api.apply_content(self.site, {"content": {"site": {"title": ""}}})
        render.assert_not_called()


class CliTests(ContentApiCase):
    def run_cli(self, argv, stdin_text=""):
        import io
        out = io.StringIO()
        with mock.patch("sys.stdin", io.StringIO(stdin_text)), mock.patch("sys.stdout", out):
            code = content_api._cli(argv)
        return code, out.getvalue()

    def test_read_prints_json(self):
        code, out = self.run_cli(["read", self.site])
        self.assertEqual(code, 0)
        self.assertIn('"descriptor"', out)

    def test_apply_error_exits_2_with_errors_json(self):
        code, out = self.run_cli(["apply", self.site], '{"content":{"site":{"title":""}}}')
        self.assertEqual(code, 2)
        self.assertIn('"errors"', out)

    def test_malformed_stdin_is_a_client_error(self):
        code, out = self.run_cli(["apply", self.site], "{not json")
        self.assertEqual(code, 2)
        self.assertIn('"payload inválido"', out)

    def plain_site(self):
        import tempfile
        d = tempfile.mkdtemp(prefix="plain_site_")
        self.addCleanup(shutil.rmtree, d, ignore_errors=True)
        with open(os.path.join(d, "index.html"), "w", encoding="utf-8") as fh:
            fh.write("<!doctype html><html><body><h1>Enviado por upload</h1></body></html>")
        return d

    def test_site_without_embedded_data_exits_3_not_internal_error(self):
        # An uploaded static site has no structured data: that is "not applicable", not a failure.
        site = self.plain_site()
        for argv, stdin in ((["read", site], ""), (["apply", site], '{"content":{"site":{"title":"x"}}}')):
            code, out = self.run_cli(argv, stdin)
            self.assertEqual(code, 3, out)
            self.assertIn('"no-structured-content"', out)
            self.assertNotIn("erro interno", out)

    def test_a_real_failure_stays_a_generic_internal_error(self):
        with mock.patch.object(content_api, "read_content", side_effect=RuntimeError("secret detail /srv/x")):
            code, out = self.run_cli(["read", self.site])
        self.assertEqual(code, 1)
        self.assertIn("erro interno", out)
        self.assertNotIn("secret detail", out)


if __name__ == "__main__":
    unittest.main()
