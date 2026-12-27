"""The AI agent edits text far from the start of a large uploaded page (openspec: ai-locate-text-in-large-files).

Provider HTTP is mocked at ``llm_adapter._http_post``; the fake model answers from what the PROMPT carries, so these tests fail
when the file context does not reach the model.
"""

from __future__ import annotations

import json
import os
import shutil
import sys
import tempfile
import unittest
from unittest import mock

ENGINE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ENGINE_DIR not in sys.path:
    sys.path.insert(0, ENGINE_DIR)
import llm_adapter  # noqa: E402
import prompt_compression  # noqa: E402
import site_agent  # noqa: E402
from tests.test_llm_adapter import FakeResponse, anthropic_tool_use  # noqa: E402

FILLER = "".join(f"<p class=\"row\">Parágrafo de enchimento número {i} sem nada importante.</p>\n" for i in range(400))
TITLE = "<h1>Multa injusta? Não pague sem contestar.</h1>"


def page(body_after_filler=TITLE + "<button>Assinar documento</button>"):
    return ("<!doctype html><html lang=\"pt-BR\"><head><meta charset=\"utf-8\"><title>Site</title></head><body>"
            + FILLER + body_after_filler + "</body></html>")


class LargeUploadEditing(unittest.TestCase):
    def setUp(self):
        self.site = tempfile.mkdtemp(prefix="large_upload_")
        self.addCleanup(shutil.rmtree, self.site, ignore_errors=True)
        self.env = {"ANTHROPIC_API_KEY": "test-key", "GOOGLE_AI_API_KEY": "", "LLM_ENABLED": "true",
                    "LLM_USAGE_LOG_PATH": os.path.join(self.site + "-logs", "u.jsonl"),
                    "LLM_BUDGET_STATE_PATH": os.path.join(self.site + "-logs", "b.json"),
                    "LLM_MONTHLY_BUDGET_USD": "20", "RELEASES_ENABLED": "false", "LLM_AGENT_LOOP": "false"}
        os.makedirs(self.site + "-logs")
        self.addCleanup(shutil.rmtree, self.site + "-logs", ignore_errors=True)
        patcher = mock.patch.dict(os.environ, self.env)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.write("index.html", page())

    def write(self, rel, text):
        with open(os.path.join(self.site, rel), "w", encoding="utf-8") as fh:
            fh.write(text)

    def read(self, rel="index.html"):
        with open(os.path.join(self.site, rel), encoding="utf-8") as fh:
            return fh.read()

    @staticmethod
    def prompt_of(post):
        body = post.call_args.kwargs["json_body"]
        return body["messages"][0]["content"]

    def test_the_title_is_far_beyond_the_old_preview(self):
        self.assertGreater(self.read().find("Multa injusta"), 12000)

    def test_the_prompt_carries_the_source_of_the_target_and_the_edit_is_applied(self):
        seen = {}

        def fake_model(url, *, headers, json_body, timeout):
            content = json_body["messages"][0]["content"]
            seen["content"] = content
            inventory = json.loads(content[content.index("{"):])
            excerpt = next(e for e in inventory["excerpts"] if "<h1>" in e["source"])
            start = excerpt["source"].index("<h1>")
            old = excerpt["source"][start:excerpt["source"].index("</h1>") + 5]
            return anthropic_tool_use("replace_in_file", {"relpath": excerpt["file"], "old": old, "new": old.replace("</h1>", " (teste)</h1>")})

        with mock.patch.object(llm_adapter, "_http_post", side_effect=fake_model):
            result = site_agent.apply_instruction(self.site, 'no título principal que começa com "Multa injusta" acrescente (teste) no final')
        self.assertIn("Multa injusta? Não pague sem contestar. (teste)</h1>", self.read())
        self.assertIn("interpretado por IA", result["summary"])
        self.assertLess(len(seen["content"]), 30000)                  # the whole prompt stays bounded

    def test_the_context_is_bounded_not_proportional_to_the_page(self):
        sizes = []
        for rows in (400, 4000):
            self.write("index.html", page().replace(FILLER, FILLER * (rows // 400)))
            inventory = llm_adapter.build_inventory(self.site, 'altere "Multa injusta"')
            sizes.append(len(json.dumps(inventory, ensure_ascii=False)))
        self.assertLess(sizes[1], 30000)
        self.assertLess(abs(sizes[1] - sizes[0]), 6000)

    def test_an_edit_whose_text_appears_twice_is_refused_and_nothing_changes(self):
        self.write("index.html", page(TITLE + "<p>Assinar</p><p>Assinar</p>"))
        before = self.read()
        with mock.patch.object(llm_adapter, "_http_post",
                               return_value=anthropic_tool_use("replace_in_file", {"relpath": "index.html", "old": "Assinar", "new": "Firmar"})):
            with self.assertRaises(site_agent.CustomizationError) as ctx:
                site_agent.apply_instruction(self.site, "troque Assinar por Firmar")
        self.assertEqual(ctx.exception.code, "not_understood")
        self.assertIn("2 vezes", str(ctx.exception))
        self.assertEqual(self.read(), before)

    def test_the_deterministic_edit_with_a_repeated_text_is_refused_too(self):
        self.write("index.html", page(TITLE + "<p>Assinar</p><p>Assinar</p>"))
        before = self.read()
        with mock.patch.dict(os.environ, {"LLM_ENABLED": "false"}):
            with self.assertRaises(site_agent.CustomizationError) as ctx:
                site_agent.apply_instruction(self.site, 'troque "Assinar" por "Firmar"')
        self.assertIn("2 vezes", str(ctx.exception))
        self.assertEqual(self.read(), before)

    def test_a_repeated_text_keeps_its_specific_message_when_the_ai_finds_nothing_to_do(self):
        # "troque "Assinar" por "Firmar"" is ambiguous; the AI, consulted next, answers noop. The owner must hear "2 vezes", not "not found".
        self.write("index.html", page(TITLE + "<p>Assinar</p><p>Assinar</p>"))
        before = self.read()
        with mock.patch.object(llm_adapter, "_http_post", return_value=anthropic_tool_use("noop", {"reason": "ambíguo"})):
            with self.assertRaises(site_agent.CustomizationError) as ctx:
                site_agent.apply_instruction(self.site, 'troque "Assinar" por "Firmar"')
        self.assertEqual(ctx.exception.code, "not_understood")
        self.assertIn("2 vezes", str(ctx.exception))
        self.assertNotIn("Cite o texto exato", str(ctx.exception))
        self.assertEqual(self.read(), before)

    def test_a_missing_text_still_gets_the_generic_hint_when_the_ai_finds_nothing(self):
        with mock.patch.object(llm_adapter, "_http_post", return_value=anthropic_tool_use("noop", {"reason": "x"})):
            with self.assertRaises(site_agent.CustomizationError) as ctx:
                site_agent.apply_instruction(self.site, 'troque "frase que não existe" por "x"')
        self.assertIn("Cite o texto exato", str(ctx.exception))

    def test_a_text_that_is_not_in_the_site_is_not_understood_without_the_models_explanation(self):
        before = self.read()
        leak = "SEGREDO que o modelo repetiu da página"
        with mock.patch.object(llm_adapter, "_http_post", return_value=anthropic_tool_use("noop", {"reason": leak})):
            with self.assertRaises(site_agent.CustomizationError) as ctx:
                site_agent.apply_instruction(self.site, 'altere "frase que não existe" para outra coisa')
        self.assertEqual(ctx.exception.code, "not_understood")
        self.assertNotIn(leak, str(ctx.exception))
        self.assertIn("Cite o texto exato", str(ctx.exception))
        self.assertEqual(self.read(), before)

    def noop_message(self, instruction, reason):
        with mock.patch.object(llm_adapter, "_http_post", return_value=anthropic_tool_use("noop", {"reason": reason})):
            with self.assertRaises(site_agent.CustomizationError) as ctx:
                site_agent.apply_instruction(self.site, instruction)
        self.assertEqual(ctx.exception.code, "not_understood")
        return str(ctx.exception)

    def test_the_ais_reason_is_shown_when_the_instruction_quotes_nothing_missing(self):
        message = self.noop_message("deixe o botão mais bonito", "o pedido não diz o que mudar no botão")
        self.assertIn("o pedido não diz o que mudar no botão", message)
        self.assertNotIn("Cite o texto exato", message)

    def test_the_ais_reason_is_shown_when_the_quoted_text_exists(self):
        message = self.noop_message('o botão "Assinar documento" deve virar outra coisa', "não sei o que ele deve virar")
        self.assertIn("não sei o que ele deve virar", message)
        self.assertNotIn("Cite o texto exato", message)

    def test_the_reason_is_one_short_line_without_markup(self):
        message = self.noop_message("faça algo", "<b>Falta</b>\n   informação. " + "x" * 400)
        self.assertNotIn("<b>", message)
        self.assertNotIn("\n", message)
        self.assertLess(len(message), 330)
        self.assertTrue(message.endswith("…"))

    def test_an_empty_reason_still_says_something_useful(self):
        message = self.noop_message("faça algo", "")
        self.assertIn("descreva a alteração", message)

    def test_a_quote_found_only_inside_the_platform_block_does_not_count_as_found(self):
        import esign_button
        self.write("index.html", esign_button.inject_static("d.example", {"pages": ["index.html"], "available": True}, {"index.html": page()})["index.html"])
        message = self.noop_message('altere "Continuar para a assinatura" para outra coisa', "esse botão é da plataforma")
        self.assertIn("Cite o texto exato", message)
        # and the explicit form is answered by the deterministic reading, which knows exactly why
        with self.assertRaises(site_agent.CustomizationError) as ctx:
            site_agent.apply_instruction(self.site, 'troque "Continuar para a assinatura" por "Enviar"')
        self.assertIn("botão de assinatura", str(ctx.exception))

    def test_the_prompt_for_a_signature_request_carries_the_fields_and_the_ai_can_answer_with_the_prefill_tool(self):
        import esign_button
        body = ('<form><h2>Atendimento Empresa</h2><label class="f">Nome completo</label><input id="nome">'
                '<label class="f">E-mail</label><input id="email"></form><button id="sign">Assinar procuração</button>')
        self.write("index.html", esign_button.inject_static("d.example", {"pages": ["index.html"], "available": True}, {"index.html": page(body)})["index.html"])
        seen = {}

        def fake_model(url, *, headers, json_body, timeout):
            seen["content"] = json.dumps(json_body, ensure_ascii=False)
            return anthropic_tool_use("set_esign_prefill", {"relpath": "index.html", "button": "#sign", "name_from": "#nome", "email_from": "#email"})

        with mock.patch.object(llm_adapter, "_http_post", side_effect=fake_model):
            result = site_agent.apply_instruction(self.site, 'O campo "Nome completo", deve ser preenchido com os dados preenchidos no formulário "Atendimento Empresa"')
        self.assertIn("page_fields", seen["content"])
        self.assertIn("Nome completo", seen["content"])
        self.assertIn("set_esign_prefill", seen["content"])
        self.assertIn("data-esign-name-from=\"#nome\"", self.read())
        self.assertNotIn("data-esign-open", self.read())
        self.assertIn("interpretado por IA", result["summary"])

    def test_a_request_that_only_has_quotes_in_it_shows_the_ais_reason_not_the_swap_hint(self):
        # A pasted browser console is full of quoted directives; it is not a text swap, and the AI's explanation must reach the owner.
        pasted = ("Corrigir erro: Connecting to 'https://x.example/webhook' violates the following Content Security Policy directive: "
                  '"connect-src \'self\'". The policy is report-only')
        message = self.noop_message(pasted, "isso é um aviso do navegador e não diz o que mudar no site")
        self.assertIn("isso é um aviso do navegador", message)
        self.assertNotIn("Cite o texto exato", message)
        for swap in ('troque "texto que nao existe" por "x"', 'Substitua "nao existe" por "novo"', 'altere "frase que não existe" para outra coisa'):
            self.assertIn("Cite o texto exato", self.noop_message(swap, "x"), swap)

    def test_a_guessed_text_that_is_not_in_the_file_is_not_understood(self):
        before = self.read()
        with mock.patch.object(llm_adapter, "_http_post",
                               return_value=anthropic_tool_use("replace_in_file", {"relpath": "index.html", "old": "texto inventado", "new": "x"})):
            with self.assertRaises(site_agent.CustomizationError) as ctx:
                site_agent.apply_instruction(self.site, "mude o texto inventado")
        self.assertEqual(ctx.exception.code, "not_understood")
        self.assertEqual(self.read(), before)

    def test_the_excerpts_survive_prompt_compression(self):
        inventory = llm_adapter.build_inventory(self.site, 'altere "Multa injusta"')
        for mode in ("off", "compact"):
            with mock.patch.dict(os.environ, {"LLM_COMPRESSION": mode}):
                built = prompt_compression.build('altere "Multa injusta"', inventory, llm_adapter._plain_user_content)
            self.assertIn("Multa injusta? Não pague sem contestar.", built.text, mode)

    def test_template_sites_keep_their_inventory_and_their_noop_wording(self):
        import site_render
        root = tempfile.mkdtemp(prefix="large_upload_tpl_")
        self.addCleanup(shutil.rmtree, root, ignore_errors=True)
        site = site_render.instantiate("real-estate", "tpl.example.com", root)
        inventory = llm_adapter.build_inventory(site, 'altere "x"')
        self.assertTrue(inventory["item_ids"])            # structured inventory, not file excerpts
        self.assertNotIn("excerpts", inventory)
        with mock.patch.object(llm_adapter, "_http_post", return_value=anthropic_tool_use("noop", {"reason": "não sei qual imóvel mudar"})):
            with self.assertRaises(site_agent.CustomizationError) as ctx:
                site_agent.apply_instruction(site, "mude o preço para algo menor")
        self.assertIn("não sei qual imóvel mudar", str(ctx.exception))   # templates still show the model's reason


REAL = os.path.join(ENGINE_DIR, "..", "Desmultado.html")


@unittest.skipUnless(os.path.isfile(REAL), "Desmultado.html is not in the repository")
class RealDesmultadoPage(unittest.TestCase):
    def test_the_real_355kb_page_reaches_the_model_with_its_title_inside_the_budget(self):
        site = tempfile.mkdtemp(prefix="desmultado_real_")
        self.addCleanup(shutil.rmtree, site, ignore_errors=True)
        shutil.copy(REAL, os.path.join(site, "index.html"))
        inventory = llm_adapter.build_inventory(site, "no título principal da página, que começa com Multa injusta, acrescente a palavra (teste)")
        blob = json.dumps(inventory, ensure_ascii=False)
        self.assertIn("<h1>Multa injusta? Não pague sem contestar.</h1>", blob)
        self.assertLess(len(blob), 30000)
        self.assertNotIn("base64,", blob)


if __name__ == "__main__":
    unittest.main()
