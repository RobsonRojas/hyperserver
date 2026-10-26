"""Contract between the content descriptor, the UI and validate_data (task 4.2),
plus selective re-render (task 2.2). Each test works in a temporary directory."""

from __future__ import annotations

import os
import shutil
import sys
import tempfile
import unittest

ENGINE_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, ENGINE_DIR)

import content_api  # noqa: E402
import site_render  # noqa: E402

# Labels the editor shows for the configuration fields. The panel renders these from the descriptor.
SITE_LABELS = {
    "site.title": "Título do site",
    "site.header.content": "Texto do cabeçalho",
    "site.header.color": "Cor do cabeçalho (ex.: #7c3aed)",
}


class ContractTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="content-contract-")

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def site_for(self, template):
        return site_render.instantiate(template, f"{template}-contract.example.test", self.tmp)

    def templates(self):
        return [t["name"] for t in site_render.list_templates()]

    def test_every_template_descriptor_has_labels_for_all_fields(self):
        for template in self.templates():
            with self.subTest(template=template):
                descriptor = content_api.read_content(self.site_for(template))["descriptor"]
                for section in descriptor["sections"]:
                    for field in section["fields"]:
                        if section["id"] in ("menu", "items"):
                            self.assertTrue(field.get("name"), template)
                        else:
                            self.assertTrue(field.get("label"), f"{template}: {field.get('path')}")

    def test_configuration_labels_are_the_documented_ones(self):
        descriptor = content_api.read_content(self.site_for("salon"))["descriptor"]
        site = next(s for s in descriptor["sections"] if s["id"] == "site")
        self.assertEqual({f["path"]: f["label"] for f in site["fields"]}, SITE_LABELS)

    def test_current_values_are_accepted_unchanged(self):
        for template in self.templates():
            with self.subTest(template=template):
                site = self.site_for(template)
                content = content_api.read_content(site)["content"]
                result = content_api.apply_content(site, {"content": content})
                self.assertEqual(result["changed"], [])

    def test_max_length_is_enforced_on_the_descriptor_path(self):
        site = self.site_for("salon")
        for path, limit, payload in [
            ("site.title", content_api.MAX_TITLE, {"site": {"title": "x" * (content_api.MAX_TITLE + 1)}}),
            ("site.header.content", content_api.MAX_HEADER,
             {"site": {"header": {"content": "x" * (content_api.MAX_HEADER + 1)}}}),
        ]:
            with self.subTest(path=path):
                with self.assertRaises(content_api.ContentError) as ctx:
                    content_api.apply_content(site, {"content": payload})
                self.assertIn(path, ctx.exception.errors)
                descriptor = content_api.read_content(site)["descriptor"]
                described = next(f for s in descriptor["sections"] for f in s["fields"] if f.get("path") == path)
                self.assertEqual(described["max"], limit)

    def test_required_fields_reject_empty_values(self):
        site = self.site_for("salon")
        with self.assertRaises(content_api.ContentError) as ctx:
            content_api.apply_content(site, {"content": {"site": {"header": {"content": " "}}}})
        self.assertIn("site.header.content", ctx.exception.errors)


class SelectiveRenderTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="content-selective-")
        self.site = site_render.instantiate("real-estate", "selective.example.test", self.tmp)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_item_change_regenerates_only_its_page_and_the_catalog(self):
        data = site_render.read_site_data(self.site)
        item = data["items"][0]
        key = next(k for k in item if k != "id")
        result = content_api.apply_content(self.site, {"content": {"items": [
            {**i, key: "valor novo"} if i["id"] == item["id"] else i for i in data["items"]]}})
        self.assertEqual(set(result["pages"]), {f"imovel/{item['id']}", "index.html"})
        self.assertNotIn("style.css", result["files"])
        self.assertNotIn("app.js", result["files"])

    def test_header_change_regenerates_every_page(self):
        result = content_api.apply_content(self.site, {"content": {"site": {"header": {"color": "#123456"}}}})
        self.assertIn("index.html", result["pages"])
        self.assertTrue(any(p.startswith("imovel/") for p in result["pages"]))

    def test_affected_pages_mapping(self):
        keys = ["app.js", "imovel/ap-001", "imovel/ap-002", "index.html", "style.css"]
        self.assertEqual(content_api.affected_pages(["items[ap-001].price"], keys),
                         ["imovel/ap-001", "index.html"])
        self.assertEqual(content_api.affected_pages(["items.order"], keys), ["index.html"])
        self.assertEqual(content_api.affected_pages(["site.menu"], keys), keys)
        self.assertEqual(content_api.affected_pages([], keys), [])


if __name__ == "__main__":
    unittest.main()
