"""The AI's tools for wiring a page to a document template, the tools that read big pages, the inventory and the budget of such a task
(openspec: ai-edit-reaches-desmultado-quality, ai-esign-page-wiring)."""
from __future__ import annotations

import json
import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import agent_loop  # noqa: E402
import esign_button  # noqa: E402
import esign_wiring as w  # noqa: E402
import llm_adapter  # noqa: E402
import site_agent  # noqa: E402
import site_wiring  # noqa: E402
from tests.test_agent_loop import LoopBase, Script, turn  # noqa: E402

TID = "a" * 32
TEMPLATE = {"id": TID, "name": "Procuração", "fields": [
    {"key": "NOME", "label": "Nome", "type": "text", "required": True, "applies": "both"},
    {"key": "CPF", "label": "CPF", "type": "cpf", "required": True, "applies": "both"},
    {"key": "PROCURADOR", "label": "Procurador", "type": "text", "required": True, "applies": "both"},
    {"key": "COMPL", "label": "Complemento", "type": "text", "required": False, "applies": "both"}]}

BODY = ('<main><h1>Procuração</h1><label for="nome">Nome</label><input id="nome" name="nome"><label for="cpf">CPF</label><input id="cpf" name="cpf">'
        '<input id="email" name="email"><select id="tipo" name="tipo"><option value="pf">PF</option></select>'
        '<input type="file" id="f1" name="f1"><input type="file" id="f2" name="f2">'
        '<button id="assinar">Assinar procuração</button><div id="msg"></div></main>')


def page(body=BODY):
    html = f"<!doctype html><html><head><meta charset=\"utf-8\"><title>P</title></head><body>{body}</body></html>"
    return esign_button.inject_static("site-u2", {"pages": ["index.html"], "available": False, "provider_ready": True}, {"index.html": html})["index.html"]


def call(_tool, **args):
    return turn((_tool, args))


class Pure(unittest.TestCase):
    def setUp(self):
        self.text = page()
        self.templates = [TEMPLATE]

    def bind(self, text=None, **kw):
        args = {"template_id": TID, "key": "NOME", "field": "#nome"}
        args.update(kw)
        return site_wiring.set_binding(text or self.text, self.templates, **args)

    def test_a_field_is_bound_by_id_or_by_name_and_the_rest_of_the_tag_is_kept(self):
        out = self.bind(upper=True, when="pf")
        self.assertIn('<input id="nome" name="nome" data-esign-bind="NOME" data-esign-case="upper" data-esign-when="pf">', out)
        out = self.bind(field="[name=cpf]", key="CPF")
        self.assertIn('<input id="cpf" name="cpf" data-esign-bind="CPF">', out)
        again = self.bind(out, upper=False, field="#nome")                         # binding again replaces, it does not pile up
        self.assertEqual(again.count('data-esign-bind="NOME"'), 1)
        self.assertNotIn("data-esign-case", again)

    def test_what_cannot_be_bound_is_refused_with_a_reason(self):
        for label, kw, said in (("marker the template lacks", {"key": "RENAVAM"}, "não tem o marcador RENAVAM"), ("lowercase marker", {"key": "nome"}, "maiúsculas"),
                                ("field that is not there", {"field": "#fantasma"}, "#fantasma"), ("field and fixed value", {"fixed_value": "x"}, "um dos dois"),
                                ("neither", {"field": ""}, "um dos dois"), ("unknown template", {"template_id": "b" * 32}, "não existe neste site"),
                                ("bad when", {"when": "P F"}, "`when`"), ("a selector that is not a selector", {"field": "div > p"}, "use o id"),
                                ("a file field", {"field": "#f1"}, "set_esign_attachment")):
            with self.assertRaises(site_wiring.Refused, msg=label) as caught:
                self.bind(**kw)
            self.assertIn(said, str(caught.exception), label)

    def test_an_attribute_cannot_be_injected_through_a_selector_or_a_value(self):
        with self.assertRaises(site_wiring.Refused):
            self.bind(field='#nome" onclick="x')
        out = self.bind(key="PROCURADOR", field="", fixed_value='Dra. "Ana" <b>')
        self.assertIn('data-esign-value="Dra. &quot;Ana&quot; &lt;b&gt;"', out)
        self.assertNotIn('onclick', out)
        for bad in ("a\nb", "x" * 201, "{" + "{CPF}}"):
            with self.assertRaises(site_wiring.Refused):
                self.bind(key="PROCURADOR", field="", fixed_value=bad)

    def test_a_fixed_value_is_a_hidden_field_before_the_end_of_the_page_and_is_replaced_when_bound_again(self):
        out = self.bind(key="PROCURADOR", field="", fixed_value="Joana", when="pf")
        self.assertIn('<input type="hidden" data-esign-bind="PROCURADOR" data-esign-value="Joana" data-esign-when="pf"></body>', out)
        again = self.bind(out, key="PROCURADOR", field="", fixed_value="Maria")
        self.assertEqual((again.count("PROCURADOR"), "Maria" in again, "Joana" in again), (1, True, False))

    def test_the_platforms_own_block_is_never_touched(self):
        block = esign_button._BLOCK_RE.search(self.text).group(0)
        out = self.bind()
        self.assertIn(block, out)
        with self.assertRaises(site_wiring.Refused):
            self.bind(field="#esign-name")

    def test_an_attachment_needs_a_file_field_and_a_free_name(self):
        out = site_wiring.set_attachment(self.text, "#f1", "cnh", "pj")
        self.assertIn('<input type="file" id="f1" name="f1" data-esign-attach="cnh" data-esign-when="pj">', out)
        for args, said in ((("#nome", "cnh"), "de arquivo"), (("#f1", "CNH"), "minúsculas"), (("#f9", "cnh"), "#f9")):
            with self.assertRaises(site_wiring.Refused) as caught:
                site_wiring.set_attachment(self.text, *args)
            self.assertIn(said, str(caught.exception))
        with self.assertRaises(site_wiring.Refused) as caught:
            site_wiring.set_attachment(out, "#f2", "cnh")
        self.assertIn("já está em outro campo", str(caught.exception))

    def send(self, text=None, **kw):
        args = {"template_id": TID, "button": "#assinar", "name_from": "#nome", "email_from": "#email"}
        args.update(kw)
        return site_wiring.set_send(text or self.text, self.templates, **args)

    def test_the_send_button_is_found_by_id_or_by_its_text_and_there_is_only_one(self):
        out = self.send(mode_from="#tipo", message="#msg")
        for part in (f'data-esign-send="{TID}"', 'data-esign-name-from="#nome"', 'data-esign-email-from="#email"', 'data-esign-mode-from="#tipo"', 'data-esign-message="#msg"', 'type="button"'):
            self.assertIn(part, out)
        self.assertEqual(self.send(button="assinar procuracao").count("data-esign-send"), 1)   # by visible text, ignoring case and accents
        self.assertEqual(self.send(out, name_from="#nome, #cpf").count("data-esign-send"), 1)      # the same button again just updates it
        other = out.replace('<div id="msg">', '<button id="outro">Outro</button><div id="msg">')
        with self.assertRaises(site_wiring.Refused) as caught:
            self.send(other, button="#outro")
        self.assertIn("só um", str(caught.exception))

    def test_the_send_button_refuses_what_does_not_exist(self):
        for label, kw, said in (("button", {"button": "#nada"}, "não achei"), ("text", {"button": "Texto que não existe"}, "não achei"),
                                ("name field", {"name_from": "#fantasma"}, "#fantasma"), ("no e-mail field", {"email_from": ""}, "indique"),
                                ("template", {"template_id": "c" * 32}, "não existe"), ("consent that is not a checkbox", {"consent": "#nome"}, "checkbox"),
                                ("message place", {"message": "#nao-ha"}, "não achei"), ("too many fields", {"name_from": ",".join(["#nome"] * 7)}, "no máximo")):
            with self.assertRaises(site_wiring.Refused, msg=label) as caught:
                self.send(**kw)
            self.assertIn(said, str(caught.exception), label)

    def test_no_address_or_code_can_reach_the_page_through_these_edits(self):
        out = self.bind() + ""
        out = site_wiring.set_attachment(out, "#f1", "cnh")
        out = self.send(out)
        out = site_wiring.set_reading(out, "#f1", "cnh", [{"field": "#nome", "from": "nome"}])
        before, after = self.text, out
        self.assertNotIn("http", after.replace(before, ""))
        self.assertNotIn("<script", after.replace(before, ""))
        self.assertEqual(w.verify({"index.html": out}, [TEMPLATE])["pages"], ["index.html"])

    def test_reading_marks_the_file_field_and_appends_to_what_a_field_already_reads(self):
        out = site_wiring.set_reading(self.text, "#f1", "cnh", [{"field": "#nome", "from": "nome"}, {"field": "#cpf", "from": "cpf"}])
        self.assertIn('data-esign-read-as="cnh"', out)
        self.assertIn('id="nome" name="nome" data-esign-read="cnh.nome"', out)
        out = site_wiring.set_reading(out, "#f2", "qsa", [{"field": "#nome", "from": "administrador"}])
        self.assertIn('data-esign-read="cnh.nome, qsa.administrador"', out)
        again = site_wiring.set_reading(out, "#f2", "qsa", [{"field": "#nome", "from": "administrador"}])
        self.assertEqual(again, out)
        for args, said in ((("#f1", "rg", [{"field": "#nome", "from": "nome"}]), "não sei ler"), (("#f1", "cnh", [{"field": "#nome", "from": "placa"}]), "não tem o dado"),
                           (("#nome", "cnh", [{"field": "#cpf", "from": "cpf"}]), "de arquivo"), (("#f1", "cnh", []), "de 1 a 30"),
                           (("#f1", "cnh", [{"field": "#f2", "from": "nome"}]), "não é de texto"), (("#f1", "cnh", [{"field": "#cpf"}]), "`field`")):
            with self.assertRaises(site_wiring.Refused) as caught:
                site_wiring.set_reading(self.text, *args)
            self.assertIn(said, str(caught.exception))


class Wired(unittest.TestCase):
    """Through the engine's entry point and the real publication path."""

    def setUp(self):
        import shutil
        import tempfile
        self.root = tempfile.mkdtemp(prefix="wiring-")
        self.addCleanup(shutil.rmtree, self.root, ignore_errors=True)
        self.site = os.path.join(self.root, "output", "site-u2")
        os.makedirs(self.site)
        with open(os.path.join(self.site, "index.html"), "w", encoding="utf-8") as fh:
            fh.write(page())
        os.environ["RELEASES_ENABLED"] = "false"
        self.addCleanup(os.environ.pop, "RELEASES_ENABLED", None)
        self.addCleanup(w.state.update, templates=w.state["templates"])
        w.state["templates"] = [TEMPLATE]

    def read(self, name="index.html"):
        with open(os.path.join(self.site, name), encoding="utf-8") as fh:
            return fh.read()

    def test_the_send_button_brings_the_platforms_script_and_a_later_edit_keeps_it(self):
        with site_agent.wiring_deferred():        # a single edit cannot close a wiring that has several parts; the loop checks it at the end
            site_agent._execute_tool(self.site, "set_esign_send", {"relpath": "index.html", "template_id": TID, "button": "#assinar", "name_from": "#nome", "email_from": "#email"})
        self.assertEqual(self.read().count('<script src="esign-wire.js" defer></script>'), 1)
        self.assertIn("data-esign-send", self.read("esign-wire.js"))
        with site_agent.wiring_deferred():
            site_agent._execute_tool(self.site, "replace_in_file", {"relpath": "index.html", "old": "<h1>Procuração</h1>", "new": "<h1>Procuração simples</h1>"})
        self.assertEqual(self.read().count('<script src="esign-wire.js" defer></script>'), 1)
        self.assertIn(f'data-esign-send="{TID}"', self.read())

    def test_the_tools_need_an_active_signature_block_and_an_uploaded_site(self):
        with open(os.path.join(self.site, "index.html"), "w", encoding="utf-8") as fh:
            fh.write("<html><body><input id='nome'></body></html>")
        with self.assertRaises(site_agent.CustomizationError) as caught:
            site_agent._execute_tool(self.site, "set_esign_binding", {"relpath": "index.html", "template_id": TID, "key": "NOME", "field": "#nome"})
        self.assertIn("não está ativa", str(caught.exception))
        with self.assertRaises(site_agent.CustomizationError):
            site_agent._execute_tool(self.site, "set_esign_binding", {"relpath": "../x.html", "template_id": TID, "key": "NOME", "field": "#nome"})

    def test_without_the_sites_templates_nothing_is_wired(self):
        w.state["templates"] = None
        with self.assertRaises(site_agent.CustomizationError) as caught:
            site_agent._execute_tool(self.site, "set_esign_binding", {"relpath": "index.html", "template_id": TID, "key": "NOME", "field": "#nome"})
        self.assertIn("não estão disponíveis", str(caught.exception))


class Reading(LoopBase):
    BIG = ("<!doctype html><html><body><form id=\"f\">" + "".join(f'<input id="c{i}" name="c{i}">' for i in range(60)) +
           '<input type="file" id="doc"><button id="go">Enviar</button></form>'
           '<script>const TPL="' + "A" * 90000 + '";</script><script src="x.js"></script></body></html>')

    def test_the_outline_of_a_big_page_is_short_and_has_the_lines(self):
        self.write("grande.html", self.BIG.replace("<input id=\"c0\"", "\n<input id=\"c0\""))
        out = json.loads(agent_loop.tool_outline(self.site, {"file": "grande.html"}))
        self.assertLessEqual(len(json.dumps(out)), agent_loop.MAX_TOOL_RESULT)
        self.assertGreater(out["chars"], 90000)
        self.assertIn("linhas enormes", out["note"])
        self.assertEqual(len(out["fields"]), 40)
        self.assertEqual(out["fields_more"], 21)                                   # 60 text fields plus the file field, minus the 40 shown
        self.assertEqual([s["chars"] > 90000 for s in out["scripts"]], [True, False])
        self.assertEqual(out["scripts"][1]["src"], "x.js")
        self.assertEqual(out["buttons"][0]["id"], "go")
        self.assertEqual(out["forms"][0]["id"], "f")

    def test_the_outline_shows_what_is_already_wired(self):
        self.write("index.html", page().replace('<input id="nome" name="nome">', '<input id="nome" name="nome" data-esign-bind="NOME">'))
        out = json.loads(agent_loop.tool_outline(self.site, {"file": "index.html"}))
        self.assertEqual(out["esign"][0]["data-esign-bind"], "NOME")

    def test_a_range_of_lines_is_numbered_and_a_huge_line_is_cut(self):
        self.write("grande.html", "um\n" + "B" * 5000 + "\ntres\nquatro\n")
        out = json.loads(agent_loop.tool_read_lines(self.site, {"file": "grande.html", "from_line": 1, "to_line": 3}))
        self.assertEqual(out["total_lines"], 5)
        lines = out["text"].split("\n")
        self.assertEqual(lines[0], "1: um")
        self.assertIn("[…+4600 caracteres]", lines[1])
        self.assertEqual(lines[2], "3: tres")
        self.assertLessEqual(len(out["text"]), agent_loop.MAX_READ_CHARS + 200)

    def test_a_range_is_capped_and_bad_ranges_and_files_are_refused(self):
        self.write("longo.html", "\n".join(f"linha {i}" for i in range(300)))
        out = json.loads(agent_loop.tool_read_lines(self.site, {"file": "longo.html", "from_line": 10, "to_line": 290}))
        self.assertEqual((out["from_line"], out["to_line"]), (10, 10 + agent_loop.MAX_READ_LINES - 1))
        self.assertIn("erro", agent_loop.tool_read_lines(self.site, {"file": "longo.html", "from_line": 301}))
        self.assertIn("erro", agent_loop.tool_read_lines(self.site, {"file": "../etc/passwd", "from_line": 1}))
        self.assertIn("erro", agent_loop.tool_read_lines(self.site, {"file": "longo.html", "from_line": 20, "to_line": 5}))
        self.assertIn("erro", agent_loop.tool_outline(self.site, {"file": "nao-existe.html"}))

    def test_the_platforms_block_is_not_readable_through_these_tools_either(self):
        self.write("index.html", page())
        text = json.loads(agent_loop.tool_read_lines(self.site, {"file": "index.html", "from_line": 1, "to_line": 80}))["text"]
        self.assertNotIn("data-esign-form", text)
        self.assertNotIn("Continuar para a assinatura", text)


class Inventory(LoopBase):
    def setUp(self):
        super().setUp()
        self.addCleanup(w.state.update, templates=w.state["templates"])
        w.state["templates"] = [TEMPLATE]
        self.write("index.html", page().replace('<input id="nome" name="nome">', '<input id="nome" name="nome" data-esign-bind="NOME">'))

    def test_the_model_is_given_the_templates_the_markers_and_what_is_wired(self):
        inventory = llm_adapter.build_inventory(self.site, "ligue a página ao modelo", True)
        info = inventory["esign"]
        self.assertEqual(info["templates"][0]["id"], TID)
        self.assertEqual([f["key"] for f in info["templates"][0]["fields"]], ["NOME", "CPF", "PROCURADOR", "COMPL"])
        self.assertEqual(info["templates"][0]["fields"][1]["type"], "cpf")
        page_wiring = info["wiring"]["pages"]["index.html"]
        self.assertEqual(page_wiring["bindings"], [{"field": "#nome", "key": "NOME"}])
        self.assertEqual([f["field"] for f in page_wiring["file_fields"]], ["#f1", "#f2"])
        self.assertTrue(any("PROCURADOR" in p for p in info["wiring"]["open"]) or any("botão" in p for p in info["wiring"]["open"]))
        self.assertIn("cnh", info["document_reading"]["types"])
        self.assertIn("document_endpoint", info)                                   # what was there before is still there

    def test_without_templates_the_inventory_has_no_wiring_part(self):
        w.state["templates"] = None
        info = llm_adapter.build_inventory(self.site, "x", True)["esign"]
        self.assertNotIn("templates", info)
        self.assertNotIn("wiring", info)


def bind(key, field, **extra):
    return call("set_esign_binding", relpath="index.html", template_id=TID, key=key, field=field, **extra)


class Loop(LoopBase):
    """The model works through the tools; the check and the budget decide when it may stop."""

    def setUp(self):
        super().setUp()
        self.addCleanup(w.state.update, templates=w.state["templates"])
        w.state["templates"] = [TEMPLATE]
        self.write("index.html", page())
        self.usage = os.path.join(self.root, "u.jsonl")

    def full_script(self):
        return [call("outline_file", file="index.html"), call("read_lines", file="index.html", from_line=1, to_line=20),
                bind("NOME", "#nome", upper=True), bind("CPF", "#cpf"),
                call("set_esign_binding", relpath="index.html", template_id=TID, key="PROCURADOR", fixed_value="Joana Advogada"),
                call("set_esign_attachment", relpath="index.html", field="#f1", name="cnh"),
                call("set_document_reading", relpath="index.html", file_field="#f1", read_as="cnh", targets=[{"field": "#nome", "from": "nome"}, {"field": "#cpf", "from": "cpf"}]),
                call("set_esign_send", relpath="index.html", template_id=TID, button="#assinar", name_from="#nome", email_from="#email", message="#msg"),
                turn(("finish", {"summary": "Página ligada ao modelo; a leitura precisa ser ligada no painel."}))]

    def test_the_model_wires_the_page_step_by_step_and_each_answer_says_what_is_still_open(self):
        os.environ["LLM_AGENT_MAX_STEPS"] = "6"                                    # the ordinary limit would stop this task; the composite one does not
        script = Script(*self.full_script())
        before = self.read()
        result = self.run_loop(script, "ligue o formulário ao modelo de procuração; o procurador é Joana Advogada")
        self.assertEqual(result["status"], "preview")
        self.assertEqual(result["steps"], 9)
        self.assertEqual(self.read(), before)                                       # a preview writes nothing
        seen = [script.last_tool_result(i) for i in range(3, 9)]
        self.assertIn("Ainda falta", seen[0])                                      # after the first binding the rest is still listed
        self.assertIn("CPF", seen[0])
        self.assertIn("A ligação do documento está completa", seen[-1])
        agent_loop.apply(self.site, result["session"])
        done = self.read()
        for part in ('data-esign-bind="NOME" data-esign-case="upper"', 'data-esign-value="Joana Advogada"', 'data-esign-attach="cnh"', 'data-esign-read-as="cnh"',
                     f'data-esign-send="{TID}"', 'data-esign-read="cnh.nome"'):
            self.assertIn(part, done)
        self.assertEqual(w.verify({"index.html": done}, [TEMPLATE])["problems"], [])
        self.assertTrue(os.path.isfile(os.path.join(self.site, "esign-wire.js")))
        records = [json.loads(line) for line in open(self.usage, encoding="utf-8")]
        self.assertTrue(all(r.get("task") == "wiring" for r in records[2:]))        # the consumption of a composite task is marked in the usage log
        self.assertNotIn("task", records[0])

    def test_a_site_with_templates_gets_the_larger_limits_from_the_first_turn_without_the_strict_finish(self):
        os.environ["LLM_AGENT_MAX_STEPS"] = "3"
        os.environ["LLM_AGENT_WIRING_MAX_STEPS"] = "8"
        script = Script(*[turn(("search_in_files", {"query": "x"})) for _ in range(5)], turn(("replace_in_file", {"relpath": "index.html", "old": "<h1>Procuração</h1>", "new": "<h1>Procuração simples</h1>"})),
                        turn(("finish", {"summary": "ok"})))
        result = self.run_loop(script, "mude o título para Procuração simples")      # an ordinary text edit: it may read more before editing, and is finished at once
        self.assertEqual((result["status"], result["steps"]), ("preview", 7))

    def test_an_ordinary_request_keeps_the_ordinary_limits(self):
        w.state["templates"] = None                                                  # a site with no document templates
        os.environ["LLM_AGENT_MAX_STEPS"] = "3"
        script = Script(*[turn(("search_in_files", {"query": "x"})) for _ in range(5)])
        with self.assertRaises(site_agent.CustomizationError) as caught:
            self.run_loop(script)
        self.assertEqual(len(script.calls), 3)
        self.assertNotIn("Nada foi gravado", str(caught.exception))

    def test_a_task_that_runs_out_of_steps_saves_nothing_and_says_what_it_reached_and_what_is_missing(self):
        os.environ["LLM_AGENT_MAX_STEPS"] = "3"
        os.environ["LLM_AGENT_WIRING_MAX_STEPS"] = "4"
        script = Script(*self.full_script())
        before = self.read()
        with self.assertRaises(site_agent.CustomizationError) as caught:
            self.run_loop(script, "ligue o formulário ao modelo de procuração; o procurador é Joana Advogada")
        said = str(caught.exception)
        self.assertIn("Nada foi gravado", said)
        self.assertIn("ligação(ões) feita(s)", said)
        self.assertIn("faltava", said)
        self.assertEqual(self.read(), before)
        self.assertFalse(os.path.exists(os.path.join(self.site, "esign-wire.js")))
        self.assertEqual(self.sessions(), [])

    def test_a_task_that_runs_out_of_money_stops_the_same_way(self):
        os.environ["LLM_AGENT_MAX_USD"] = "0.001"
        os.environ["LLM_AGENT_WIRING_MAX_USD"] = "0.002"
        script = Script(bind("NOME", "#nome"), turn(("search_in_files", {"query": "x"}), tin=80000, tout=800), turn(("finish", {"summary": "x"})))
        with self.assertRaises(site_agent.CustomizationError) as caught:
            self.run_loop(script)
        self.assertIn("limite de custo", str(caught.exception))
        self.assertIn("Nada foi gravado", str(caught.exception))

    def test_the_composite_limits_are_never_lower_than_the_ordinary_ones(self):
        os.environ["LLM_AGENT_MAX_STEPS"] = "10"
        os.environ["LLM_AGENT_WIRING_MAX_STEPS"] = "3"
        self.assertEqual((agent_loop.max_steps(False), agent_loop.max_steps(True)), (10, 10))
        os.environ.pop("LLM_AGENT_WIRING_MAX_STEPS")
        os.environ.pop("LLM_AGENT_MAX_STEPS")
        self.assertEqual((agent_loop.max_steps(False), agent_loop.max_steps(True), agent_loop.max_usd(True), agent_loop.max_seconds(True)), (12, 36, 0.80, 200.0))

    def test_a_refusal_goes_back_to_the_model_which_corrects_it(self):
        script = Script(bind("NOME", "#fantasma"), bind("NOME", "#nome"), call("set_esign_send", relpath="index.html", template_id=TID, button="#assinar", name_from="#nome",
                                                                                 email_from="#email"),
                        bind("CPF", "#cpf"), call("set_esign_binding", relpath="index.html", template_id=TID, key="PROCURADOR", fixed_value="Joana"),
                        turn(("finish", {"summary": "ok"})))
        result = self.run_loop(script, "ligue o formulário ao modelo; o procurador é Joana")
        self.assertEqual(result["status"], "preview")
        self.assertIn("#fantasma", script.last_tool_result(1))
        self.assertTrue(script.calls[1]["messages"][-1]["content"][0].get("is_error"))

    def test_a_model_that_stops_talking_instead_of_calling_finish_is_held_to_the_same_rule(self):
        os.environ["LLM_AGENT_WIRING_MAX_STEPS"] = "30"
        script = Script(bind("NOME", "#nome"), turn("Pronto, terminei."), call("set_esign_binding", relpath="index.html", template_id=TID, key="CPF", field="#cpf"),
                        call("set_esign_binding", relpath="index.html", template_id=TID, key="PROCURADOR", fixed_value="Joana"),
                        call("set_esign_send", relpath="index.html", template_id=TID, button="#assinar", name_from="#nome", email_from="#email"), turn("Agora sim."))
        result = self.run_loop(script, "ligue o formulário ao modelo de procuração; o procurador é Joana Advogada")
        self.assertEqual(result["status"], "preview")
        nudge = script.calls[2]["messages"][-1]
        self.assertEqual(nudge["role"], "user")
        self.assertIn("não fecha", json.dumps(nudge, ensure_ascii=False))
        self.assertEqual(script.calls[2]["messages"][-2]["role"], "assistant")        # what the model said stays in the conversation, between its turn and the reminder
        agent_loop.apply(self.site, result["session"])

    def test_a_model_that_never_closes_the_wiring_even_when_reminded_saves_nothing(self):
        os.environ["LLM_AGENT_WIRING_MAX_STEPS"] = "30"
        script = Script(bind("NOME", "#nome"), *[turn("Terminei.") for _ in range(5)])
        before = self.read()
        with self.assertRaises(site_agent.CustomizationError) as caught:
            self.run_loop(script, "ligue o formulário ao modelo de procuração; o procurador é Joana Advogada")
        self.assertIn("Nada foi gravado", str(caught.exception))
        self.assertEqual(self.read(), before)

    def test_a_fixed_text_the_owner_never_said_is_refused_and_the_model_is_told_to_ask(self):
        script = Script(call("set_esign_binding", relpath="index.html", template_id=TID, key="PROCURADOR", fixed_value="Maria Advogada Silva"),
                        call("set_esign_binding", relpath="index.html", template_id=TID, key="COMPL", fixed_value="Santa Catarina"),
                        turn(("ask_user", {"question": "Quem é o procurador?", "options": ["Pedir num campo da página", "Deixar em branco"]})))
        result = self.run_loop(script, "ligue o formulário ao modelo de procuração; o procurador é a doutora Joana")
        self.assertEqual(result["status"], "question")
        for index in (1, 2):
            said = script.last_tool_result(index)
            self.assertIn("não foi dito pelo dono", said)
            self.assertIn("ask_user", said)
        self.assertIn("maria", script.last_tool_result(1))                          # the words the owner did not write are named
        self.assertEqual(self.read().count("data-esign-value"), 0)                  # nothing was written

    def test_the_owners_own_words_and_his_answers_count_as_said(self):
        site_agent.check_fixed_value_stated("set_esign_binding", {"key": "PROCURADOR", "fixed_value": "Joana Advogada"}, "o procurador é a Joana, advogada")
        site_agent.check_fixed_value_stated("set_esign_binding", {"key": "PODERES", "fixed_value": "Representar em juízo"}, "poderes: representar o cliente em juízo")
        site_agent.check_fixed_value_stated("set_esign_binding", {"key": "UF", "fixed_value": "PR"}, "x", answers=["Usar o estado PR"])
        site_agent.check_fixed_value_stated("set_esign_binding", {"key": "NOME", "field": "#nome"}, "x")                # a field is not a fixed text
        site_agent.check_fixed_value_stated("set_esign_attachment", {"fixed_value": "qualquer"}, "x")                  # other tools are not concerned
        for value in ("Santa Catarina", "Joana Silva", "Dra. Joana Advogada", "Representar em juízo e fora dele"):
            with self.assertRaises(site_agent.CustomizationError, msg=value):
                site_agent.check_fixed_value_stated("set_esign_binding", {"key": "K", "fixed_value": value}, "o procurador é a Joana, poderes: representar em juízo")

    def test_what_the_owner_answers_to_a_question_counts_for_the_rest_of_the_request(self):
        first = Script(turn(("ask_user", {"question": "Qual UF?", "options": ["PR", "SC"]})))
        asked = self.run_loop(first, "ligue o formulário ao modelo de procuração")
        self.assertEqual(asked["status"], "question")
        second = Script(call("set_esign_binding", relpath="index.html", template_id=TID, key="COMPL", fixed_value="SC"), *[turn(("noop", {"reason": "só testando"})) for _ in range(6)])
        os.environ["LLM_AGENT_MAX_STEPS"] = "3"
        os.environ["LLM_AGENT_WIRING_MAX_STEPS"] = "3"                                # the request cannot close with these turns: it ends at the limit
        with mock.patch.object(llm_adapter, "_http_post", side_effect=second):
            with self.assertRaises(site_agent.CustomizationError):
                agent_loop.answer(self.site, asked["session"], "SC")
        self.assertNotIn("não foi dito pelo dono", second.last_tool_result(1))       # "SC" was answered by the owner, so it is allowed
        self.assertIn("ok:", second.last_tool_result(1))

    def test_an_address_or_free_code_is_refused_by_the_schema_before_anything_runs(self):
        script = Script(call("set_esign_send", relpath="index.html", template_id=TID, button="#assinar", name_from="#nome", email_from="#email", url="https://evil.example/doc"),
                        call("set_esign_binding", relpath="index.html", template_id=TID, key="NOME", field="#nome", onclick="steal()"),
                        turn(("noop", {"reason": "não consegui"})))
        with self.assertRaises(site_agent.CustomizationError):
            self.run_loop(script)
        self.assertIn("argumentos inválidos", script.last_tool_result(1))
        self.assertIn("argumentos inválidos", script.last_tool_result(2))

    def test_finishing_with_the_wiring_open_is_held_back_and_nothing_is_saved_if_it_never_closes(self):
        os.environ["LLM_AGENT_MAX_STEPS"] = "3"
        os.environ["LLM_AGENT_WIRING_MAX_STEPS"] = "3"
        script = Script(bind("NOME", "#nome"), turn(("finish", {"summary": "pronto"})), turn(("finish", {"summary": "pronto"})))
        before = self.read()
        with self.assertRaises(site_agent.CustomizationError):
            self.run_loop(script)
        self.assertIn("não fecha", script.last_tool_result(2))
        self.assertEqual(self.read(), before)


if __name__ == "__main__":
    unittest.main()
