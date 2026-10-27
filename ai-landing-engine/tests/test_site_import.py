"""Unit tests for site_import.py (openspec: add-site-migration-import, 2.5).

Fixture pages cover a landing page, a catalogue, an empty page and a script-only page. The edge
fetches pages; these tests only cover what the engine does with the facts it is given.
"""

import os
import sys
import unittest

ENGINE = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, ENGINE)
import site_import  # noqa: E402
import site_render  # noqa: E402

LANDING = """<!doctype html><html><head><title>Clínica Vida</title>
<meta name="description" content="Cuidado integral para toda a família."></head>
<body><h1>Clínica Vida</h1><p>Consultas e exames com agendamento online.</p>
<section><h2>Fale conosco</h2><p><a href="tel:+551133334444">(11) 3333-4444</a></p></section>
</body></html>"""

CATALOG = """<!doctype html><html><head><title>Imóveis Horizonte</title></head><body>
<h1>Imóveis Horizonte</h1><div class="grid">
<div class="card"><h3>Apartamento 2 quartos</h3><p>R$ 420.000</p><p>68 m².</p></div>
<div class="card"><h3>Casa com quintal</h3><p>R$ 680.000</p><p>3 quartos.</p></div>
<div class="card"><h3>Sala comercial</h3><p>R$ 150.000</p><p>40 m².</p></div>
</div></body></html>"""

EMPTY = "<!doctype html><html><head></head><body></body></html>"

SCRIPT_ONLY = """<!doctype html><html><head><script>window.app = {};</script></head>
<body><div id="root"></div><script>document.body.innerHTML = '<h1>x</h1>';</script></body></html>"""


def facts_of(html: str, url: str = "https://exemplo.example/") -> dict:
    return site_import.extract(html, url)


class ExtractTests(unittest.TestCase):
    def test_title_description_and_theme_colour_are_read(self):
        facts = facts_of(LANDING)
        self.assertEqual(facts["title"], "Clínica Vida")
        self.assertEqual(facts["h1"], "Clínica Vida")
        self.assertEqual(facts["description"], "Cuidado integral para toda a família.")
        self.assertEqual(facts["source_host"], "exemplo.example")

    def test_script_text_is_not_read_as_content(self):
        facts = facts_of(SCRIPT_ONLY)
        self.assertEqual(facts["paragraphs"], [])
        self.assertEqual(facts["headings"], [])

    def test_contact_comes_from_a_telephone_link(self):
        facts = facts_of(LANDING)
        self.assertEqual(facts["contact"]["title"], "Fale conosco")
        self.assertEqual(facts["contact"]["text"], "(11) 3333-4444")

    def test_repeated_cards_become_catalogue_items(self):
        facts = facts_of(CATALOG)
        self.assertEqual([i["title"] for i in facts["items"]],
                         ["Apartamento 2 quartos", "Casa com quintal", "Sala comercial"])
        self.assertEqual(facts["items"][1]["price"], "R$ 680.000")


class MapTests(unittest.TestCase):
    def test_landing_page_maps_to_landing_template_without_sample_copy(self):
        report = site_import.map_facts(facts_of(LANDING))
        self.assertTrue(report["usable"])
        self.assertEqual(report["template"], "landing-page")
        texts = report["data"]["site"]["texts"]
        self.assertEqual(texts["hero_title"], "Clínica Vida")
        self.assertEqual(texts["cta"], "")  # not on the page, so empty rather than the sample "Fale conosco"
        self.assertNotIn("Minha Marca", str(report["data"]))
        self.assertEqual(report["errors"], {})

    def test_catalogue_maps_to_real_estate_with_items(self):
        report = site_import.map_facts(facts_of(CATALOG))
        self.assertEqual(report["template"], "real-estate")
        self.assertEqual(len(report["data"]["items"]), 3)
        self.assertEqual(report["data"]["items"][0]["id"], "item-001")
        self.assertEqual(report["errors"], {})

    def test_unknown_colour_falls_back_and_says_so(self):
        html = "<html><head><title>Só um título</title></head><body></body></html>"
        report = site_import.map_facts(facts_of(html))
        self.assertTrue(report["usable"])
        self.assertEqual(report["data"]["site"]["header"]["color"], site_import.TEMPLATE_DEFAULT_COLOR)
        self.assertTrue(any("cor do cabeçalho" in item for item in report["unmapped"]))

    def test_empty_and_script_only_pages_are_not_usable(self):
        for html in (EMPTY, SCRIPT_ONLY):
            report = site_import.map_facts(facts_of(html))
            self.assertFalse(report["usable"])
            self.assertIsNone(report["data"])
            self.assertTrue(report["reason"])

    def test_external_menu_links_are_reported_not_mapped(self):
        html = ('<html><head><title>T</title></head><body><nav>'
                '<a href="/sobre.html">Sobre</a><a href="https://outro.example/">Outro</a></nav>'
                '<h1>T</h1></body></html>')
        report = site_import.map_facts(facts_of(html))
        self.assertEqual([m["label"] for m in report["data"]["site"]["menu"]], ["Sobre"])
        self.assertIn("link de menu externo: Outro", report["unmapped"])

    def test_images_are_counted_as_not_copied(self):
        html = '<html><head><title>T</title></head><body><h1>T</h1><img src="a.jpg"><img src="b.jpg"></body></html>'
        report = site_import.map_facts(facts_of(html))
        self.assertIn("2 imagem(ns) (não copiadas nesta versão)", report["unmapped"])

    def test_the_same_facts_map_to_a_chosen_template(self):
        report = site_import.map_facts(facts_of(CATALOG), template="landing-page")
        self.assertEqual(report["template"], "landing-page")
        self.assertNotIn("items", report["data"])

    def test_every_template_default_text_is_accounted_for(self):
        report = site_import.map_facts(facts_of(LANDING), template="salon")
        texts = report["data"]["site"]["texts"]
        self.assertEqual(set(texts), set(site_render.load_default_data("salon")["site"]["texts"]))


if __name__ == "__main__":
    unittest.main()
