"""Locating the text an instruction refers to in large uploaded files (openspec: ai-locate-text-in-large-files)."""

from __future__ import annotations

import json
import os
import sys
import time
import unittest

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))
import site_locate


def big_page(target="<h1 class=\"hero\">Multa <b>injusta</b>? Não pague sem contestar.</h1>", filler_kb=100):
    """A page where the target sits far beyond the first 12,000 characters, with a big inline script after it."""
    head = "<!doctype html><html lang=\"pt-BR\"><head><meta charset=\"utf-8\"><title>Desmultado</title><style>" + "a{color:#123}\n" * 400 + "</style></head><body>"
    filler = "".join(f"<p class=\"row\">Parágrafo de enchimento número {i} sem nada importante.</p>\n" for i in range(filler_kb * 12))
    script = "<script>var data = \"" + "x" * 200000 + " Multa injusta SEGREDO-NO-SCRIPT\";</script>"
    return head + filler + target + "<button>Assinar documento</button><footer>Rodapé</footer>" + script + "</body></html>"


class Terms(unittest.TestCase):
    def test_quoted_phrases_come_first_and_instruction_words_are_not_terms(self):
        terms = site_locate.extract_terms('no título principal, que começa com "Multa injusta", acrescente a palavra (teste) no final')
        self.assertEqual(terms[0], ("multa injusta", 3))
        words = [t for t, _w in terms[1:]]
        self.assertIn("teste", words)
        for noise in ("titulo", "principal", "acrescente", "palavra", "final", "comeca"):
            self.assertNotIn(noise, words)

    def test_accents_and_case_are_ignored_and_offsets_stay_aligned(self):
        text = "Ação — AÇÃO e ação"
        self.assertEqual(len(site_locate.normalize(text)), len(text))
        self.assertEqual(site_locate.normalize(text), "acao — acao e acao")

    def test_at_most_eight_terms(self):
        self.assertLessEqual(len(site_locate.extract_terms(" ".join(f"palavra{i}xyz" for i in range(30)))), 8)


class LargeFiles(unittest.TestCase):
    def setUp(self):
        self.page = big_page()
        self.files = {"index.html": self.page}

    def test_the_target_is_beyond_the_old_12000_character_preview(self):
        self.assertGreater(self.page.find("Multa"), 12000)
        self.assertGreater(len(self.page), 250_000)

    def test_the_excerpt_contains_the_original_source_of_the_target(self):
        ctx = site_locate.build_file_context(self.files, 'no título que começa com "Multa injusta" acrescente (teste) no final')
        sources = [e["source"] for e in ctx["excerpts"]]
        self.assertTrue(any("<b>injusta</b>" in s for s in sources), sources)
        # the text is copied from the file as it is, so it can be used as a literal `old`
        excerpt = next(e for e in ctx["excerpts"] if "<b>injusta</b>" in e["source"])
        self.assertEqual(self.page[excerpt["offset"]:excerpt["offset"] + len(excerpt["source"])], excerpt["source"])

    def test_a_phrase_split_by_tags_or_lines_is_found_by_its_words(self):
        page = big_page(target="<h1>Multa\n   injusta?</h1>")
        ctx = site_locate.build_file_context({"index.html": page}, 'altere "multa injusta"')
        self.assertTrue(any("Multa\n   injusta" in e["source"] for e in ctx["excerpts"]))

    def test_matching_ignores_case_and_accents(self):
        page = big_page(target="<h2>CONTESTAÇÃO rápida</h2>")
        ctx = site_locate.build_file_context({"index.html": page}, 'troque "contestacao rapida" por "defesa"')
        self.assertTrue(any("CONTESTAÇÃO rápida" in e["source"] for e in ctx["excerpts"]))

    def test_script_bodies_are_never_sent(self):
        ctx = site_locate.build_file_context(self.files, 'altere "Multa injusta" para outra coisa')
        blob = json.dumps(ctx, ensure_ascii=False)
        self.assertNotIn("SEGREDO-NO-SCRIPT", blob)
        self.assertNotIn("var data", blob)
        # the visible-text map has the heading but nothing from <style> or <script>
        self.assertTrue(any("Multa injusta?" in line or "Multa" in line for line in ctx["text_map"]))
        self.assertFalse(any("a{color" in line for line in ctx["text_map"]))

    def test_data_uris_stay_out_of_the_text_map(self):
        page = '<html><body><img alt="Logo oficial" src="data:image/png;base64,AAAA"><p>data:image/png;base64,BBBB</p><p>Texto normal aqui</p></body></html>'
        ctx = site_locate.build_file_context({"index.html": page}, "")
        blob = json.dumps(ctx["text_map"])
        self.assertNotIn("base64", blob)
        self.assertIn("Texto normal aqui", blob)
        self.assertIn("Logo oficial", blob)

    def test_a_word_inside_a_base64_image_is_not_a_match(self):
        noise = "AAAA" * 20 + "multa" + "BBBB" * 20
        page = f'<html><body><img src="data:image/png;base64,{noise}"><h1>Multa injusta</h1></body></html>'
        ctx = site_locate.build_file_context({"index.html": page}, 'altere "Multa injusta"')
        blob = json.dumps(ctx)
        self.assertNotIn("AAAAAAAA", blob)
        self.assertTrue(any("<h1>Multa injusta</h1>" in e["source"] for e in ctx["excerpts"]))

    def test_the_budget_is_respected_whatever_the_size_of_the_site(self):
        files = {f"p{i}.html": big_page(filler_kb=40) for i in range(6)}
        files["style.css"] = "body{color:red}\n" * 20000
        for budget in (2000, 8000, 24000):
            ctx = site_locate.build_file_context(files, 'altere "Multa injusta" e "Assinar documento" e "Rodapé"', budget)
            size = len(json.dumps({k: ctx[k] for k in ("file_heads", "excerpts", "text_map")}, ensure_ascii=False))
            self.assertLessEqual(size, budget, (budget, size))
            self.assertLessEqual(len(ctx["excerpts"]), site_locate.MAX_EXCERPTS)

    def test_no_useful_terms_still_gives_a_map_to_navigate(self):
        ctx = site_locate.build_file_context(self.files, "faça isso")
        self.assertEqual(ctx["excerpts"], [])
        self.assertTrue(ctx["text_map"])
        self.assertTrue(ctx["file_heads"]["index.html"])

    def test_heads_do_not_carry_inline_script_bodies(self):
        page = "<html><head><script>var secret='TOKEN-123';</script></head><body><h1>Oi</h1></body></html>"
        ctx = site_locate.build_file_context({"index.html": page}, "")
        self.assertNotIn("TOKEN-123", json.dumps(ctx))

    def test_a_term_that_appears_hundreds_of_times_does_not_blow_up(self):
        page = "<html><body>" + "<p>multa</p>" * 5000 + "<h1>Multa injusta</h1></body></html>"
        started = time.time()
        ctx = site_locate.build_file_context({"index.html": page}, 'altere "Multa injusta"')
        self.assertLess(time.time() - started, 5)
        self.assertTrue(any("Multa injusta" in e["source"] for e in ctx["excerpts"]))

    def test_it_is_fast_on_a_355kb_page(self):
        started = time.time()
        site_locate.build_file_context(self.files, 'no título "Multa injusta" acrescente (teste)')
        self.assertLess(time.time() - started, 3)

    def test_css_and_js_files_get_excerpts_too(self):
        css = "/* tema */\n" + "x{margin:0}\n" * 5000 + ".botao-principal{background:#0a7}\n"
        ctx = site_locate.build_file_context({"style.css": css}, 'mude o fundo de ".botao-principal"')
        self.assertTrue(any(".botao-principal{background:#0a7}" in e["source"] for e in ctx["excerpts"]))

    def test_the_platform_esign_block_is_never_offered_as_a_target(self):
        block = ('<section class="esign" data-esign-button data-esign-domain="d"><button class="esign-btn" data-esign-open>Assinar documento</button>'
                 '<form data-esign-form hidden><label>Nome completo</label></form></section>')
        page = f'<html><body><main><button id="sign">Assinar procuração</button>{block}</main></body></html>'
        ctx = site_locate.build_file_context({"index.html": page}, 'O botão "Assinar documento" deve ser substituído pelo "Assinar procuração"')
        blob = json.dumps(ctx, ensure_ascii=False)
        self.assertIn("Assinar procuração", blob)
        self.assertNotIn("data-esign-open", json.dumps(ctx["excerpts"]))
        self.assertFalse(any("Assinar documento" in line for line in ctx["text_map"]))
        self.assertFalse(any("Nome completo" in line for line in ctx["text_map"]))


if __name__ == "__main__":
    unittest.main()
