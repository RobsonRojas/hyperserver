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
        unavailable = with_block(state={"pages": ["index.html"], "available": False})
        self.assertEqual(site_fields.esign_context({"index.html": unavailable}), {})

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


if __name__ == "__main__":
    unittest.main()
