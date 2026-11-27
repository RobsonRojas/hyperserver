"""Verification tests for the site templates and AI customizer.

Run with:  python3 -m unittest discover -s tests -v
See openspec/changes/add-site-templates-ai-agent (change tasks group 8).
"""

from __future__ import annotations

import http.server
import os
import re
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

    def test_catalog_titles_are_portuguese_and_match_template_json(self):
        expected = {"landing-page": "Página de apresentação", "real-estate": "Imobiliária", "salon": "Salão de beleza"}
        for tpl in site_render.list_templates():
            self.assertTrue(tpl.get("title"), tpl["name"])
            if tpl["name"] in expected:
                self.assertEqual(tpl["title"], expected[tpl["name"]])
            self.assertEqual(site_render.get_template_meta(tpl["name"]).get("title"), tpl["title"])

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
        self.assertIn('href="imovel/ap-001"', html)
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



class TestIntakeTemplate(SiteTemplateTestBase):
    """Template ``triagem``: a home with two buttons and one CRM form per button (add-two-screen-intake-template, 4.4)."""

    FORM_A = "0123456789abcdef"
    FORM_B = "fedcba9876543210"

    def setUp(self):
        super().setUp()
        saved = os.environ.get("DEPLOY_SECRET")
        os.environ["DEPLOY_SECRET"] = "intake-test"
        self.addCleanup(lambda: os.environ.__setitem__("DEPLOY_SECRET", saved) if saved is not None else os.environ.pop("DEPLOY_SECRET", None))

    def data_with_crm(self, enabled=True, published=(True, True), with_file=True):
        import copy
        import crm_forms
        data = copy.deepcopy(site_render.load_default_data("triagem"))
        forms = []
        for form_id, screen, is_published in zip((self.FORM_A, self.FORM_B), data["site"]["screens"], published):
            form = crm_forms.from_template(screen["form_template"])
            form.update({"id": form_id, "version": 1, "published": is_published, "page": screen["page"]})
            if with_file and screen["id"] == "a":
                form["fields"].append({"key": "anexo", "label": "Arquivo", "type": "file", "required": False})
            forms.append(form)
        data["site"]["crm"] = crm_forms.normalize_state({"enabled": enabled, "forms": forms})
        return data

    def render(self, **kw):
        return site_render.render_site("triagem", "triagem.example.com", self.data_with_crm(**kw))

    @staticmethod
    def visible(page_html):
        """What the visitor sees: the <main> block. The embedded site data (a script) lists every form on every page."""
        start = page_html.index("<main")
        return page_html[start:page_html.index("</main>") + 7]

    def test_catalog_lists_the_template(self):
        names = {tpl["name"] for tpl in site_render.list_templates()}
        self.assertIn("triagem", names)
        self.assertEqual(site_render.get_template_meta("triagem")["title"], "Triagem com dois formulários")

    def test_three_pages_and_assets_are_produced(self):
        pages = self.render()
        for rel in ("index.html", "formulario-a.html", "formulario-b.html", "style.css", "app.js"):
            self.assertIn(rel, pages)

    def test_home_has_two_buttons_and_no_form(self):
        home = self.visible(self.render()["index.html"])
        self.assertEqual(home.count('class="intake-button"'), 2)
        self.assertIn('href="formulario-a.html"', home)
        self.assertIn('href="formulario-b.html"', home)
        self.assertNotIn("<form", home)
        self.assertNotIn("crm-form", home)

    def test_each_screen_holds_only_its_own_form(self):
        pages = self.render()
        a, b = self.visible(pages["formulario-a.html"]), self.visible(pages["formulario-b.html"])
        self.assertIn(f'data-crm-form="{self.FORM_A}"', a)
        self.assertNotIn(self.FORM_B, a)
        self.assertIn(f'data-crm-form="{self.FORM_B}"', b)
        self.assertNotIn(self.FORM_A, b)
        self.assertEqual(a.count("<form"), 1)
        self.assertEqual(b.count("<form"), 1)

    def test_forms_post_to_their_own_crm_route(self):
        pages = self.render()
        self.assertIn(f'action="/crm/triagem.example.com/{self.FORM_A}"', pages["formulario-a.html"])
        self.assertIn(f'action="/crm/triagem.example.com/{self.FORM_B}"', pages["formulario-b.html"])

    def test_form_with_a_file_field_is_multipart_and_the_other_is_not(self):
        pages = self.render()
        self.assertIn('enctype="multipart/form-data"', pages["formulario-a.html"])
        self.assertIn('type="file"', pages["formulario-a.html"])
        self.assertNotIn("multipart", pages["formulario-b.html"])

    def test_navigation_works_without_javascript(self):
        pages = self.render()
        self.assertIn('<a class="intake-button" href="formulario-a.html"', pages["index.html"])
        self.assertIn('href="index.html"', pages["formulario-a.html"])   # back link is a plain link too

    def test_crm_off_marks_the_buttons_unavailable_and_renders_no_form(self):
        pages = self.render(enabled=False)
        home = self.visible(pages["index.html"])
        self.assertEqual(home.count("intake-button--off"), 2)
        self.assertNotIn('href="formulario-a.html"', home)
        for rel in ("formulario-a.html", "formulario-b.html"):
            self.assertNotIn("<form", pages[rel])

    def test_unpublished_form_makes_only_its_button_unavailable(self):
        pages = self.render(published=(True, False))
        home = self.visible(pages["index.html"])
        self.assertIn('href="formulario-a.html"', home)
        self.assertNotIn('href="formulario-b.html"', home)
        self.assertEqual(home.count("intake-button--off"), 1)
        self.assertNotIn("<form", pages["formulario-b.html"])

    def test_without_the_signing_secret_nothing_leads_to_an_empty_screen_form(self):
        os.environ.pop("DEPLOY_SECRET", None)
        pages = self.render()
        for rel in ("formulario-a.html", "formulario-b.html"):
            self.assertNotIn("<form", pages[rel])

    def test_texts_are_escaped(self):
        data = self.data_with_crm()
        data["site"]["screens"][0]["button"] = '<img src=x onerror=alert(1)>'
        home = self.visible(site_render.render_site("triagem", "triagem.example.com", data)["index.html"])
        self.assertNotIn("<img src=x", home)
        self.assertIn("&lt;img src=x", home)

    def test_instantiate_writes_the_pages_and_the_agent_keeps_them_valid(self):
        site_dir = self.instantiate(template="triagem", domain="triagem.example.com")
        for rel in ("index.html", "formulario-a.html", "formulario-b.html"):
            self.assertTrue(os.path.isfile(os.path.join(site_dir, rel)), rel)
        site_agent.change_header_color(site_dir, "#112233")
        self.assertIn("#112233", self.read(os.path.join(site_dir, "formulario-b.html")))

if __name__ == "__main__":
    unittest.main()


class TestAssetUrlsWorkUnderAnyPrefix(SiteTemplateTestBase):
    """Generated pages must not depend on being served from the host root
    (openspec: fix-site-asset-urls-under-path-prefix)."""

    ROOT_REF = re.compile(r'\b(?:href|src)="/(?!/)')

    def pages(self, template):
        site_dir = self.instantiate(template, domain=f"{template}.example.test")
        out = {}
        for root, _dirs, files in os.walk(site_dir):
            for fname in files:
                full = os.path.join(root, fname)
                rel = os.path.relpath(full, site_dir).replace(os.sep, "/")
                if fname.endswith((".br", ".gz")):
                    continue
                with open(full, encoding="utf-8", errors="replace") as fh:
                    out[rel] = fh.read()
        return site_dir, out

    def test_pages_have_no_root_relative_references(self):
        for tpl in site_render.list_templates():
            _dir, pages = self.pages(tpl["name"])
            for rel, content in pages.items():
                if content.lstrip().startswith("<!DOCTYPE html"):
                    self.assertIsNone(self.ROOT_REF.search(content), f"{tpl['name']}:{rel}")

    def test_references_follow_page_depth(self):
        _dir, pages = self.pages("real-estate")
        home, item = pages["index.html"], pages["imovel/ap-001"]
        self.assertIn('href="style.css"', home)
        self.assertIn('src="app.js"', home)
        self.assertIn('href="imovel/ap-001"', home)
        self.assertIn('href="../style.css"', item)
        self.assertIn('href="../index.html"', item)
        self.assertIn('src="../img/ap-001.svg"', item)

    def test_external_links_anchors_and_schemes_are_untouched(self):
        html = ('<a href="https://example.com/x">a</a><a href="#contato">b</a><a href="mailto:a@b.c">c</a>'
                '<a href="//cdn.example.com/x.js">d</a><a href="tel:+551100000000">e</a>')
        self.assertEqual(site_render.relativize_html(html, "imovel/ap-001"), html)

    def test_root_reference_rewrites(self):
        self.assertEqual(site_render.relativize_html('<a href="/">x</a>', "index.html"), '<a href="./">x</a>')
        self.assertEqual(site_render.relativize_html('<a href="/">x</a>', "imovel/a"), '<a href="../">x</a>')
        self.assertEqual(site_render.relativize_html('<img src="/img/a.svg">', "index.html"), '<img src="img/a.svg">')

    def test_embedded_data_keeps_its_original_values(self):
        _dir, pages = self.pages("real-estate")
        data = site_render.extract_data(pages["index.html"])
        self.assertEqual(data["site"]["menu"][0]["href"], "/index.html")
        self.assertEqual(data["items"][0]["image"], "/img/ap-001.svg")

    def test_sample_images_exist_in_the_site(self):
        site_dir, _pages = self.pages("real-estate")
        data = site_render.read_site_data(site_dir)
        for item in data["items"]:
            self.assertTrue(os.path.isfile(os.path.join(site_dir, item["image"].lstrip("/"))), item["image"])

    def test_rerender_all_upgrades_existing_sites(self):
        site_dir = self.instantiate("real-estate", domain="old.example.test")
        # Simulate a site generated before this change: root-relative HTML and the missing .jpg images.
        index = os.path.join(site_dir, "index.html")
        with open(index, encoding="utf-8") as fh:
            old = fh.read().replace('href="style.css"', 'href="/style.css"').replace(".svg", ".jpg")
        with open(index, "w", encoding="utf-8") as fh:
            fh.write(old)
        results = site_render.rerender_all(os.path.dirname(site_dir))
        self.assertEqual([r["status"] for r in results], ["ok"])
        with open(index, encoding="utf-8") as fh:
            new = fh.read()
        self.assertIn('href="style.css"', new)
        self.assertNotIn(".jpg", new)
        self.assertTrue(os.path.isfile(os.path.join(site_dir, "img", "ap-001.svg")))
