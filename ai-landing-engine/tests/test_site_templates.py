"""Verification tests for the site templates and AI customizer.

Run with:  python3 -m unittest discover -s tests -v
See openspec/changes/add-site-templates-ai-agent (change tasks group 8).
"""

from __future__ import annotations

import http.server
import os
import shutil
import sys
import tempfile
import threading
import unittest
import urllib.request

ENGINE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ENGINE_DIR not in sys.path:
    sys.path.insert(0, ENGINE_DIR)

import site_agent  # noqa: E402
import site_render  # noqa: E402


class SiteTemplateTestBase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="sites-test-")
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)

    def instantiate(self, template="real-estate", domain="imob.example.com"):
        return site_render.instantiate(template, domain, self.tmp)

    def read(self, path):
        with open(path, encoding="utf-8") as fh:
            return fh.read()


class TestCatalogAndInstantiation(SiteTemplateTestBase):
    def test_catalog_lists_base_templates(self):
        names = {tpl["name"] for tpl in site_render.list_templates()}
        self.assertGreaterEqual(names, {"landing-page", "real-estate", "salon"})
        for tpl in site_render.list_templates():
            self.assertIn("description", tpl)
            self.assertIn("has_catalog", tpl)

    def test_instantiate_produces_assets(self):
        site_dir = self.instantiate()
        for asset in ("index.html", "style.css", "app.js"):
            self.assertTrue(os.path.isfile(os.path.join(site_dir, asset)), asset)

    def test_catalog_template_generates_item_pages(self):
        site_dir = self.instantiate()
        data = site_render.read_site_data(site_dir)
        for item in data["items"]:
            self.assertTrue(
                os.path.isfile(os.path.join(site_dir, "imovel", item["id"])),
                f"missing page for {item['id']}",
            )

    def test_non_catalog_templates_have_no_item_pages(self):
        for template in ("landing-page", "salon"):
            site_dir = self.instantiate(template, f"{template}.example.com")
            self.assertFalse(os.path.isdir(os.path.join(site_dir, "imovel")))
            self.assertTrue(os.path.isfile(os.path.join(site_dir, "index.html")))


class TestEmbeddedData(SiteTemplateTestBase):
    def test_configuration_and_items_embedded_inline(self):
        site_dir = self.instantiate()
        html = self.read(os.path.join(site_dir, "index.html"))
        data = site_render.extract_data(html)
        self.assertIn("site", data)
        self.assertEqual(data["site"]["title"], "Imobiliária Horizonte")
        self.assertIn("header", data["site"])
        self.assertEqual(len(data["items"]), 3)

    def test_no_external_data_file_or_service(self):
        site_dir = self.instantiate()
        entries = os.listdir(site_dir)
        self.assertNotIn("site-data.js", entries)
        self.assertNotIn("data.json", entries)
        for _root, _dirs, files in os.walk(site_dir):
            for name in files:
                self.assertFalse(name.endswith(".json"), f"unexpected data file {name}")
        for _root, _dirs, files in os.walk(site_dir):
            for name in files:
                if name.endswith((".gz", ".br")):
                    continue  # compressed copies of files checked here (productionize-runtime-p1, 2.1)
                content = self.read(os.path.join(_root, name))
                self.assertNotIn("fetch(", content, f"{name} fetches external data")

    def test_catalogs_without_items_omit_items_section(self):
        site_dir = self.instantiate("salon", "salao.example.com")
        data = site_render.extract_data(self.read(os.path.join(site_dir, "index.html")))
        self.assertNotIn("items", data)


class TestServerSideRendering(SiteTemplateTestBase):
    def test_content_present_without_client_js(self):
        site_dir = self.instantiate()
        html = self.read(os.path.join(site_dir, "index.html"))
        self.assertIn("Apartamento 2 quartos", html)
        self.assertIn("R$ 420.000", html)

    def test_header_and_menu_on_every_page(self):
        site_dir = self.instantiate()
        for rel in ("index.html", "imovel/ap-001"):
            html = self.read(os.path.join(site_dir, rel))
            self.assertIn("site-header", html)
            self.assertIn("site-menu", html)
            self.assertIn("Imobiliária Horizonte", html)

    def test_item_page_at_own_url(self):
        site_dir = self.instantiate()
        page = self.read(os.path.join(site_dir, "imovel", "ap-003"))
        self.assertIn("Cobertura vista mar", page)
        self.assertIn("Rua da Praia, 45", page)

    def test_item_links_resolve_to_generated_pages(self):
        site_dir = self.instantiate()
        html = self.read(os.path.join(site_dir, "index.html"))
        self.assertIn('href="/imovel/ap-001"', html)
        self.assertTrue(os.path.isfile(os.path.join(site_dir, "imovel", "ap-001")))

    def test_landing_and_salon_render_from_data(self):
        landing = self.instantiate("landing-page", "marca.example.com")
        landing_html = self.read(os.path.join(landing, "index.html"))
        self.assertIn("Bem-vindo à Minha Marca", landing_html)

        salon = self.instantiate("salon", "salao.example.com")
        salon_html = self.read(os.path.join(salon, "index.html"))
        self.assertIn("Nossos serviços", salon_html)
        self.assertIn("Corte e escova", salon_html)


class TestCustomizer(SiteTemplateTestBase):
    def test_header_color_change_via_agent(self):
        site_dir = self.instantiate()
        site_agent.apply_instruction(site_dir, "mude a cor do cabeçalho para #00ff00")
        html = self.read(os.path.join(site_dir, "index.html"))
        self.assertIn("#00ff00", html)
        self.assertNotIn("--header-color: #0f766e", html)

    def test_edit_item_changes_only_that_item_and_its_page(self):
        site_dir = self.instantiate()
        other_before = self.read(os.path.join(site_dir, "imovel", "ap-001"))

        result = site_agent.apply_instruction(
            site_dir, "altere o preço do imóvel ap-002 para R$ 999.000"
        )

        index = self.read(os.path.join(site_dir, "index.html"))
        detail = self.read(os.path.join(site_dir, "imovel", "ap-002"))
        other_after = self.read(os.path.join(site_dir, "imovel", "ap-001"))

        self.assertIn("R$ 999.000", index)
        self.assertIn("R$ 999.000", detail)
        self.assertEqual(other_before, other_after, "unrelated item page must not change")
        self.assertIn("imovel/ap-002", result["files"])
        self.assertNotIn("imovel/ap-001", result["files"])

    def test_render_only_rewrites_changed_pages(self):
        site_dir = self.instantiate()
        result = site_agent.set_item_field(site_dir, "ap-003", "price", "R$ 1.300.000")
        self.assertIn("index.html", result["files"])
        self.assertIn("imovel/ap-003", result["files"])
        self.assertNotIn("imovel/ap-001", result["files"])

    def test_freeform_edit_preserves_unrelated_content(self):
        site_dir = self.instantiate()
        index = os.path.join(site_dir, "index.html")
        before = self.read(index)

        site_agent.replace_in_file(
            site_dir, "index.html", "Imobiliária Horizonte", "Horizonte Imóveis"
        )
        after = self.read(index)

        self.assertIn("Horizonte Imóveis", after)
        self.assertIn("Apartamento 2 quartos", after)
        self.assertIn("R$ 420.000", after)
        # Only the targeted occurrence changed; the rest is preserved.
        self.assertEqual(before.replace("Imobiliária Horizonte", "Horizonte Imóveis", 1), after)

    def test_invalid_edit_rolls_back(self):
        site_dir = self.instantiate()
        index = os.path.join(site_dir, "index.html")
        before = self.read(index)
        with self.assertRaises(site_agent.CustomizationError):
            site_agent.update_item(site_dir, "does-not-exist", {"price": "R$ 1"})
        self.assertEqual(before, self.read(index))

    def test_report_lists_modified_files_and_summary(self):
        site_dir = self.instantiate()
        report = site_agent.change_header_color(site_dir, "azul")
        self.assertTrue(report["files"])
        self.assertTrue(report["summary"])


class TestEndToEnd(SiteTemplateTestBase):
    def test_instantiate_customize_rerender_and_serve(self):
        site_dir = self.instantiate()
        site_agent.apply_instruction(site_dir, "mude a cor do cabeçalho para #123456")

        httpd = http.server.ThreadingHTTPServer(
            ("localhost", 0),
            lambda *args, **kwargs: http.server.SimpleHTTPRequestHandler(
                *args, directory=site_dir, **kwargs
            ),
        )
        port = httpd.server_address[1]
        thread = threading.Thread(target=httpd.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(httpd.shutdown)

        base = f"http://localhost:{port}"
        index = urllib.request.urlopen(f"{base}/index.html", timeout=5).read().decode()
        detail = urllib.request.urlopen(f"{base}/imovel/ap-001", timeout=5).read().decode()

        self.assertIn("#123456", index)
        self.assertIn("Apartamento 2 quartos", index)
        self.assertIn("Apartamento 2 quartos", detail)


if __name__ == "__main__":
    unittest.main()
