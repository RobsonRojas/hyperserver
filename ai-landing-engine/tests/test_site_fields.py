"""What the AI is told about the signature and the fields of an uploaded site (openspec: ai-esign-prefill-tool-and-honest-noop)."""

from __future__ import annotations

import json
import os
import sys
import unittest

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))
import esign_button
import llm_adapter
import site_fields

STATE = {"pages": ["index.html"], "available": True}
FORM = ('<form id="ficha"><h2>Atendimento Empresa</h2><label class="f">Nome completo</label><input id="nome" value="SEGREDO-DIGITADO">'
        '<label for="mail">E-mail</label><input id="mail" type="email"><input id="senha" type="password"><input type="hidden" id="tok" value="x">'
        '<label>Telefone <input name="tel"></label><input id="cep" placeholder="CEP"></form>')
PAGE = f'<!doctype html><html><body><main>{FORM}<button id="sign">Assinar procuração</button></main></body></html>'


def with_block(page=PAGE, state=STATE):
    return esign_button.inject_static("d.example", state, {"index.html": page})["index.html"]


class Context(unittest.TestCase):
    def test_no_signature_means_no_context(self):
        self.assertEqual(site_fields.esign_context({"index.html": PAGE}), {})
        # A block that is there but has no provider behind it: the model is told so (and gets no address to use).
        unavailable = with_block(state={"pages": ["index.html"], "available": False})
        info = site_fields.esign_context({"index.html": unavailable}, "d-u1")
        self.assertEqual(set(info), {"esign"})
        self.assertFalse(info["esign"]["provider_ready"])
        self.assertNotIn("document_endpoint", info["esign"])
        self.assertIn("Nao invente", info["esign"]["note"])
        # Provider set up, no fixed document: the page's own document route works, and the model gets its address.
        ready = with_block(state={"pages": ["index.html"], "available": False, "provider_ready": True})
        info = site_fields.esign_context({"index.html": ready}, "d-u1")["esign"]
        self.assertTrue(info["provider_ready"])
        self.assertEqual(info["document_endpoint"], "/api/esign/d-u1/document")

    def test_fields_have_id_label_type_and_form_but_no_values(self):
        ctx = site_fields.esign_context({"index.html": with_block()})
        by_id = {f.get("id") or f.get("name"): f for f in ctx["page_fields"]}
        self.assertEqual(by_id["nome"]["label"], "Nome completo")       # a label before the field, with no "for"
        self.assertEqual(by_id["nome"]["form"], "ficha")
        self.assertEqual(by_id["mail"]["label"], "E-mail")              # label for=
        self.assertEqual(by_id["mail"]["type"], "email")
        self.assertEqual(by_id["tel"]["label"], "Telefone")             # wrapping label
        self.assertEqual(by_id["cep"]["label"], "CEP")                  # placeholder as the last resort
        self.assertNotIn("SEGREDO-DIGITADO", json.dumps(ctx))
        self.assertNotIn("senha", by_id)
        self.assertNotIn("tok", by_id)

    def test_the_platform_block_is_not_described(self):
        ctx = site_fields.esign_context({"index.html": with_block()})
        blob = json.dumps(ctx, ensure_ascii=False)
        self.assertFalse([f for f in ctx["page_fields"] if f.get("name") in ("consent",) or f.get("id") == "esign-form"])
        self.assertNotIn("Assinar documento", blob)
        self.assertTrue(ctx["esign"]["platform_button"])
        self.assertEqual(ctx["esign"]["pages"], ["index.html"])

    def test_buttons_and_triggers_of_the_owner(self):
        ctx = site_fields.esign_context({"index.html": with_block()})
        self.assertIn({"page": "index.html", "id": "sign", "text": "Assinar procuração"}, ctx["esign"]["buttons"])
        self.assertEqual(ctx["esign"]["triggers"], [])
        marked = with_block(PAGE.replace('<button id="sign">', '<button id="sign" data-esign-trigger>'))
        ctx = site_fields.esign_context({"index.html": marked})
        self.assertEqual(ctx["esign"]["triggers"], [{"page": "index.html", "id": "sign", "text": "Assinar procuração"}])
        self.assertFalse(ctx["esign"]["platform_button"])

    def test_at_most_sixty_fields(self):
        many = "".join(f'<input id="c{i}">' for i in range(200))
        ctx = site_fields.esign_context({"index.html": with_block(f"<html><body><main>{many}</main></body></html>")})
        self.assertEqual(len(ctx["page_fields"]), 60)

    def test_it_reaches_the_inventory_of_an_uploaded_site(self):
        import shutil
        import tempfile
        site = tempfile.mkdtemp(prefix="fields_inv_")
        self.addCleanup(shutil.rmtree, site, True)
        with open(os.path.join(site, "index.html"), "w", encoding="utf-8") as fh:
            fh.write(with_block())
        inv = llm_adapter.build_inventory(site, "preencha o nome da assinatura")
        self.assertIn("esign", inv)
        self.assertTrue([f for f in inv["page_fields"] if f.get("id") == "nome"])

    def test_the_real_desmultado_page(self):
        path = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), "Desmultado.html")
        if not os.path.isfile(path):
            self.skipTest("Desmultado.html is not in the repository root")
        with open(path, encoding="utf-8") as fh:
            ctx = site_fields.esign_context({"index.html": with_block(fh.read())})
        ids = {f["id"]: f for f in ctx["page_fields"]}
        self.assertEqual(ids["nome"]["label"], "Nome completo")
        self.assertEqual(ids["email"]["label"], "E-mail")
        self.assertLess(len(json.dumps(ctx, ensure_ascii=False)), 6000)

class DocumentEndpoint(unittest.TestCase):
    """openspec: esign-sign-page-document (the AI is told where the page can send its own document)."""

    SCRIPT = '<script>const WEBHOOK_URL=""; /* preencher */ async function enviar(){ await fetch(WEBHOOK_URL,{method:"POST"}); }</script>'

    def ctx(self, extra=""):
        page = PAGE.replace("</body>", self.SCRIPT + extra + "</body>")
        return site_fields.esign_context({"index.html": with_block(page)}, "meu-site-u2")["esign"]

    def test_the_endpoint_and_the_empty_constant_are_reported(self):
        info = self.ctx()
        self.assertEqual(info["document_endpoint"], "/api/esign/meu-site-u2/document")
        self.assertFalse(info["page_uses_endpoint"])
        self.assertEqual(info["page_webhook"], {"page": "index.html", "name": "WEBHOOK_URL", "value": ""})

    def test_a_page_that_already_uses_the_endpoint_is_reported_as_such(self):
        page = PAGE.replace("</body>", '<script>const WEBHOOK_URL="/api/esign/meu-site-u2/document";</script></body>')
        info = site_fields.esign_context({"index.html": with_block(page)}, "meu-site-u2")["esign"]
        self.assertTrue(info["page_uses_endpoint"])
        self.assertEqual(info["page_webhook"]["value"], "/api/esign/meu-site-u2/document")

    def test_other_endpoint_like_names_and_a_long_value_are_handled(self):
        page = PAGE.replace("</body>", "<script>var MAKE_ENDPOINT='https://hook.example/" + "x" * 300 + "';</script></body>")
        info = site_fields.esign_context({"index.html": with_block(page)}, "meu-site-u2")["esign"]
        self.assertEqual(info["page_webhook"]["name"], "MAKE_ENDPOINT")

    def test_without_a_domain_nothing_about_the_endpoint_is_said(self):
        info = site_fields.esign_context({"index.html": with_block()})["esign"]
        self.assertNotIn("document_endpoint", info)

    def test_the_real_desmultado_page_has_its_empty_webhook_constant(self):
        path = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), "Desmultado.html")
        if not os.path.isfile(path):
            self.skipTest("Desmultado.html is not in the repository root")
        with open(path, encoding="utf-8") as fh:
            info = site_fields.esign_context({"index.html": with_block(fh.read())}, "desmultado-teste-u2")["esign"]
        self.assertEqual(info["page_webhook"]["name"], "WEBHOOK_URL")
        self.assertEqual(info["page_webhook"]["value"], "")
        self.assertEqual(info["document_endpoint"], "/api/esign/desmultado-teste-u2/document")

    def test_the_prompt_explains_the_trigger_marker_and_names_the_endpoint(self):
        text = llm_adapter.SYSTEM_PROMPT
        self.assertIn("document_endpoint", text)
        self.assertIn("page_webhook", text)
        self.assertIn("só abre o formulário da plataforma", text)
        self.assertIn("já possui o atributo", text)

    def test_it_reaches_the_inventory_with_the_site_domain(self):
        import shutil
        import tempfile
        root = tempfile.mkdtemp(prefix="doc_endpoint_")
        self.addCleanup(shutil.rmtree, root, True)
        site = os.path.join(root, "meu-site-u2")
        os.makedirs(site)
        with open(os.path.join(site, "index.html"), "w", encoding="utf-8") as fh:
            fh.write(with_block(PAGE.replace("</body>", self.SCRIPT + "</body>")))
        inv = llm_adapter.build_inventory(site, "mande a procuração para assinar")
        self.assertEqual(inv["esign"]["document_endpoint"], "/api/esign/meu-site-u2/document")

class WhatTheModelIsShown(unittest.TestCase):
    """The AI said the site had no signature endpoint although it was in the inventory: it sat after 15k characters of excerpts, most of
    them from the platform's own esign.js (the request's words match it). openspec: esign-sign-page-document."""

    def site(self):
        import shutil
        import tempfile
        root = tempfile.mkdtemp(prefix="shown_")
        self.addCleanup(shutil.rmtree, root, True)
        site = os.path.join(root, "meu-site-u2")
        os.makedirs(site)
        page = PAGE.replace("</body>", '<script>const WEBHOOK_URL=""; async function enviar(){ if(WEBHOOK_URL){ await fetch(WEBHOOK_URL,{method:"POST"}); } }</script></body>')
        with open(os.path.join(site, "index.html"), "w", encoding="utf-8") as fh:
            fh.write(with_block(page))
        with open(os.path.join(site, "esign.js"), "w", encoding="utf-8") as fh:
            fh.write("// platform script\n" + "signer consent document assinatura documento\n" * 400)
        return site

    ASK = "Aponte o WEBHOOK_URL para o endereço de assinatura do site e faça o envio mandar signer, consent e document"

    def test_the_signature_facts_come_before_the_excerpts_in_what_the_model_reads(self):
        inv = llm_adapter.build_inventory(self.site(), self.ASK)
        self.assertEqual(next(iter(inv)), "esign")
        text = llm_adapter._user_content(self.ASK, inv)
        self.assertLess(text.index("document_endpoint"), text.index('"excerpts"'))
        self.assertLess(text.index("document_endpoint"), 3000)

    def test_the_platforms_own_script_is_not_part_of_the_context(self):
        inv = llm_adapter.build_inventory(self.site(), self.ASK)
        self.assertEqual(inv["files"], ["index.html"])
        self.assertLessEqual({e["file"] for e in inv["excerpts"]}, {"index.html"})      # nothing from esign.js, whatever the request says
        self.assertNotIn("esign.js", json.dumps(inv["file_heads"]))
        self.assertNotIn("platform script", json.dumps(inv, ensure_ascii=False))

    def test_the_agent_cannot_edit_or_read_the_platforms_script(self):
        import agent_loop
        import site_agent
        site = self.site()
        before = open(os.path.join(site, "esign.js"), encoding="utf-8").read()
        with self.assertRaises(site_agent.CustomizationError):
            site_agent.replace_in_uploaded_file(site, "esign.js", "signer", "x")
        with self.assertRaises(site_agent.CustomizationError):
            site_agent.insert_in_uploaded_file(site, "esign.js", "// platform script", "after", "// x")
        self.assertEqual(open(os.path.join(site, "esign.js"), encoding="utf-8").read(), before)
        self.assertEqual(json.loads(agent_loop.tool_search(site, {"query": "signer consent"}))["results"], [])
        self.assertIn("erro", agent_loop.tool_read(site, {"file": "esign.js", "start": 0}))

    def test_the_prompt_tells_the_model_where_the_page_script_is_read(self):
        self.assertIn("search_in_files", llm_adapter.SYSTEM_PROMPT.split("document_endpoint")[1][:1800])
        self.assertIn("page_webhook.name", llm_adapter.SYSTEM_PROMPT)

class WhatTheDatabaseKnows(unittest.TestCase):
    """desmultado-u1 in production: the provider is set up, but the page still has the old "unavailable" block (the owner never saved the
    provider again), so the AI was told "not configured" and went on to invent an address. The edge now says what the database knows."""

    STALE = with_block(state={"pages": ["index.html"], "available": False})                     # the old visible, disabled block
    NO_BLOCK = PAGE

    def ctx(self, html, ready):
        return site_fields.esign_context({"index.html": html}, "meu-site-u1", ready)

    def test_a_provider_in_the_database_wins_over_a_stale_block(self):
        info = self.ctx(self.STALE, True)["esign"]
        self.assertTrue(info["provider_ready"])
        self.assertEqual(info["document_endpoint"], "/api/esign/meu-site-u1/document")
        self.assertNotIn("note", info)

    def test_a_page_with_no_block_at_all_still_gets_the_endpoint_when_the_provider_exists(self):
        info = self.ctx(self.NO_BLOCK, True)["esign"]
        self.assertEqual(info["document_endpoint"], "/api/esign/meu-site-u1/document")
        self.assertEqual(info["pages"], ["index.html"])

    def test_no_provider_in_the_database_means_not_ready_even_with_an_active_block(self):
        active = with_block(state={"pages": ["index.html"], "available": True})
        info = self.ctx(active, False)["esign"]
        self.assertFalse(info["provider_ready"])
        self.assertNotIn("document_endpoint", info)
        self.assertIn("Nao invente", info["note"])

    def test_not_told_keeps_the_old_behaviour(self):
        self.assertEqual(self.ctx(self.NO_BLOCK, None), {})
        self.assertFalse(self.ctx(self.STALE, None)["esign"]["provider_ready"])
        self.assertTrue(self.ctx(with_block(), None)["esign"]["provider_ready"])

    def test_the_flag_travels_from_the_command_line_to_the_inventory(self):
        import shutil
        import subprocess
        import tempfile
        root = tempfile.mkdtemp(prefix="ready_flag_")
        self.addCleanup(shutil.rmtree, root, True)
        site = os.path.join(root, "meu-site-u1")
        os.makedirs(site)
        with open(os.path.join(site, "index.html"), "w", encoding="utf-8") as fh:
            fh.write(self.STALE)
        engine = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        code = ("import sys, json; sys.path.insert(0, %r); import site_agent, llm_adapter; seen = {}\n"
                "llm_adapter.is_enabled = lambda: True\n"
                "import agent_loop; agent_loop.available = lambda: False\n"
                "def fake(site_dir, instruction, esign_ready=None):\n"
                "    seen['ready'] = esign_ready; raise site_agent.CustomizationError('stop')\n"
                "llm_adapter.build_inventory = fake\n"
                "sys.argv = ['site_agent.py', 'apply', '--site-dir', %r, '--instruction', 'faça algo', '--customization-mode', 'uploaded-static', FLAG]\n"
                "try:\n    site_agent._cli()\nexcept SystemExit: pass\n"
                "print(json.dumps(seen))") % (engine, site)
        for flag, want in (("--esign-ready", True), ("--esign-not-ready", False)):
            out = subprocess.run([sys.executable, "-c", code.replace("FLAG", repr(flag))], capture_output=True, text=True, timeout=60)
            self.assertIn(json.dumps({"ready": want}), out.stdout, out.stdout + out.stderr)


if __name__ == "__main__":
    unittest.main()
