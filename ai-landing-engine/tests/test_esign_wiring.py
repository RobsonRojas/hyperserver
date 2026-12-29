"""The check of a page's document wiring (openspec: ai-edit-reaches-desmultado-quality, ai-esign-page-wiring)."""
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import agent_loop  # noqa: E402
import esign_wiring as w  # noqa: E402
import site_agent  # noqa: E402
from tests.test_agent_loop import LoopBase, Script, turn  # noqa: E402

TID = "a" * 32
TEMPLATE = {"id": TID, "name": "Procuração", "fields": [{"key": "NOME", "required": True}, {"key": "CPF", "required": True}, {"key": "COMPL", "required": False}]}

GOOD = """<html><body><form>
<input id="nome" name="nome" data-esign-bind="NOME" data-esign-case="upper">
<input id="cpf" name="cpf" data-esign-bind="CPF">
<input id="email" name="email">
<input type="file" id="f1" data-esign-attach="cnh">
<input type="file" id="f2" data-esign-attach="crlv" data-esign-when="pf">
<select id="tipo" name="tipo"><option>pf</option></select>\n<button id="go" data-esign-mode-from="#tipo" data-esign-send="%s" data-esign-name-from="#nome" data-esign-email-from="[name=email]">Assinar</button>
</form></body></html>""" % TID


def problems(html, templates=(TEMPLATE,), name="index.html"):
    return w.verify({name: html}, list(templates))


class VerifyTests(unittest.TestCase):
    def test_a_complete_page_passes(self):
        r = problems(GOOD)
        self.assertEqual(r["problems"], [])
        self.assertTrue(r["ok"])
        self.assertEqual(r["pages"], ["index.html"])

    def test_a_page_that_declares_nothing_is_not_checked(self):
        r = problems("<html><body><input id='x'><button>ok</button></body></html>")
        self.assertEqual((r["ok"], r["pages"]), (True, []))

    def test_a_required_marker_with_no_field_is_listed_but_an_optional_one_is_not(self):
        r = problems(GOOD.replace(' data-esign-bind="CPF"', ""))
        self.assertEqual(len(r["problems"]), 1)
        self.assertIn("CPF", r["problems"][0])
        self.assertNotIn("COMPL", " ".join(r["problems"]))

    def test_a_fixed_value_counts_as_binding(self):
        html = GOOD.replace(' data-esign-bind="CPF"', "").replace("</form>", '<input type="hidden" data-esign-bind="CPF" data-esign-value="000.000.000-00"></form>')
        self.assertEqual(problems(html)["problems"], [])

    def test_a_marker_the_template_does_not_have_is_refused(self):
        r = problems(GOOD.replace('data-esign-bind="CPF"', 'data-esign-bind="RENAVAM"'))
        self.assertTrue(any("RENAVAM" in p and "não tem" in p for p in r["problems"]))

    def test_the_send_button_must_be_exactly_one_and_point_to_a_template_of_the_site(self):
        self.assertTrue(any("falta o botão" in p for p in problems(GOOD.replace("data-esign-send", "data-x"))["problems"]))
        twice = GOOD.replace("</form>", f'<button data-esign-send="{TID}">de novo</button></form>')
        self.assertTrue(any("2 botões" in p for p in problems(twice)["problems"]))
        self.assertTrue(any("não existe" in p for p in problems(GOOD.replace(TID, "b" * 32))["problems"]))
        self.assertTrue(any("não existe" in p for p in problems(GOOD.replace(TID, "https://evil.example/x"))["problems"]))
        self.assertTrue(any("não existe" in p for p in problems(GOOD, templates=[])["problems"]))

    def test_name_and_email_selectors_must_exist_on_the_page(self):
        self.assertTrue(any("#fantasma" in p for p in problems(GOOD.replace("#nome", "#fantasma"))["problems"]))
        self.assertTrue(any("e-mail" in p for p in problems(GOOD.replace(' data-esign-email-from="[name=email]"', ""))["problems"]))
        self.assertTrue(any("div > p" in p or "não existe" in p for p in problems(GOOD.replace("#nome", "div > p"))["problems"]))

    def test_attachments_need_a_file_field_a_valid_name_and_no_repeat(self):
        self.assertTrue(any("input type=file" in p for p in problems(GOOD.replace('type="file" id="f1"', 'type="text" id="f1"'))["problems"]))
        self.assertTrue(any("não é válido" in p for p in problems(GOOD.replace('"cnh"', '"CNH Foto"'))["problems"]))
        self.assertTrue(any("dois campos" in p for p in problems(GOOD.replace('"crlv"', '"cnh"'))["problems"]))

    def test_a_marker_bound_to_a_file_field_or_to_something_unreadable_is_refused(self):
        self.assertTrue(any("data-esign-attach" in p for p in problems(GOOD.replace("</form>", '<input type="file" id="z" data-esign-bind="COMPL"></form>'))["problems"]))
        self.assertTrue(any("não é um campo" in p for p in problems(GOOD.replace("</form>", '<div data-esign-bind="COMPL">x</div></form>'))["problems"]))

    def test_a_mode_is_needed_when_something_depends_on_it_and_the_optional_selectors_must_exist(self):
        without = GOOD.replace(' data-esign-mode-from="#tipo"', "")
        self.assertTrue(any("data-esign-mode-from" in p for p in problems(without)["problems"]))      # GOOD has an attachment with data-esign-when
        with_mode = GOOD
        self.assertEqual(problems(with_mode)["problems"], [])
        self.assertTrue(any("#fantasma" in p for p in problems(with_mode.replace("#tipo", "#fantasma"))["problems"]))
        extra = with_mode.replace('data-esign-mode-from="#tipo"', 'data-esign-mode-from="#tipo" data-esign-consent="#aceito" data-esign-message="#msg"')
        self.assertEqual(len([p for p in problems(extra)["problems"] if "autorização" in p or "mensagens" in p]), 2)

    def test_document_reading_is_declared_on_a_file_field_with_a_known_type_and_known_targets(self):
        reading = GOOD.replace('<input id="nome" name="nome" data-esign-bind="NOME"', '<input id="nome" name="nome" data-esign-read="cnh.nome, qsa.administrador" data-esign-bind="NOME"') \
                      .replace("</form>", '<input type="file" id="doc" data-esign-read-as="cnh"></form>')
        self.assertEqual(problems(reading)["problems"], [])
        self.assertTrue(any("cnh.fantasma" in p for p in problems(reading.replace("cnh.nome", "cnh.fantasma"))["problems"]))
        self.assertTrue(any("tipo" in p and "rg" in p for p in problems(reading.replace('read-as="cnh"', 'read-as="rg"'))["problems"]))
        self.assertTrue(any("campo de arquivo" in p for p in problems(reading.replace('type="file" id="doc"', 'type="text" id="doc"'))["problems"]))
        self.assertTrue(any("nenhum campo de arquivo" in p for p in problems(reading.replace(' data-esign-read-as="cnh"', ""))["problems"]))
        self.assertTrue(any("só vale em campos" in p for p in problems(reading.replace("</form>", '<input type="checkbox" data-esign-read="cnh.nome"></form>'))["problems"]))

    def test_case_can_only_be_upper(self):
        self.assertTrue(any("upper" in p for p in problems(GOOD.replace('"upper"', '"lower"'))["problems"]))

    def test_the_platforms_own_block_is_not_read(self):
        block = '<section class="esign" data-esign-button><input id="q" data-esign-bind="NOME"><button data-esign-send="x">a</button></section>'
        self.assertEqual(problems(block)["pages"], [])

    def test_only_new_problems_are_attributed_to_an_edit(self):
        before = problems(GOOD.replace(' data-esign-bind="CPF"', ""))
        same = problems(GOOD.replace(' data-esign-bind="CPF"', "").replace("Assinar", "Assinar agora"))
        self.assertEqual(w.new_problems(before, same), [])
        worse = problems(GOOD.replace(' data-esign-bind="CPF"', "").replace('data-esign-case="upper"', 'data-esign-case="x"'))
        self.assertEqual(len(w.new_problems(before, worse)), 1)


class PublishGateTests(unittest.TestCase):
    """The check runs where every edit is written, and refuses before anything changes on disk."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.site = os.path.join(self.tmp.name, "output", "demo.example")
        os.makedirs(self.site)
        self.addCleanup(w.state.update, templates=w.state["templates"])

    def test_a_broken_edit_is_refused_and_leaves_the_files_alone(self):
        w.state["templates"] = [TEMPLATE]
        broken = GOOD.replace(' data-esign-bind="CPF"', "")
        with self.assertRaises(site_agent.CustomizationError) as caught:
            site_agent._check_esign_wiring({"index.html": "<html></html>"}, {"index.html": broken})
        self.assertIn("nada foi alterado", str(caught.exception))
        self.assertIn("CPF", str(caught.exception))

    def test_a_good_edit_and_a_check_that_was_not_asked_for_both_pass(self):
        w.state["templates"] = [TEMPLATE]
        site_agent._check_esign_wiring({"index.html": "<html></html>"}, {"index.html": GOOD})
        w.state["templates"] = None
        site_agent._check_esign_wiring({"index.html": "<html></html>"}, {"index.html": GOOD.replace(' data-esign-bind="CPF"', "")})

    def test_an_unrelated_edit_of_an_already_broken_page_is_not_refused(self):
        w.state["templates"] = [TEMPLATE]
        broken = GOOD.replace(' data-esign-bind="CPF"', "")
        site_agent._check_esign_wiring({"index.html": broken}, {"index.html": broken.replace("Assinar", "Enviar")})

    def test_the_templates_come_from_the_command_line_and_are_taken_out_of_the_arguments(self):
        rest = site_agent._take_esign_templates(["apply", "--esign-templates", '[{"id": "x", "fields": []}]', "--site-dir", "d"])
        self.assertEqual(rest, ["apply", "--site-dir", "d"])
        self.assertEqual(w.state["templates"], [{"id": "x", "fields": []}])
        site_agent._take_esign_templates(["apply", "--esign-templates", "not json"])
        self.assertIsNone(w.state["templates"])


def edit(old, new):
    return turn(("replace_in_file", {"relpath": "index.html", "old": old, "new": new}))


NOME_FIELD = ('<input id="nome">', '<input id="nome" data-esign-bind="NOME">')
CPF_FIELD = ('<input id="email">', '<input id="email"><input id="cpf" data-esign-bind="CPF">')
SEND = ('<button id="sign">Assinar procuração</button>',
        f'<button id="sign" data-esign-send="{TID}" data-esign-name-from="#nome" data-esign-email-from="#email">Assinar procuração</button>')


class LoopWiringTests(LoopBase):
    """The agent writes one edit at a time, so the check waits for the end: a half-done wiring is not an error until the model says it is done."""

    def setUp(self):
        super().setUp()
        self.addCleanup(w.state.update, templates=w.state["templates"])
        w.state["templates"] = [{"id": TID, "fields": [{"key": "NOME", "required": True}, {"key": "CPF", "required": True}]}]

    def test_finishing_with_the_wiring_open_goes_back_to_the_model_which_closes_it(self):
        script = Script(edit(*NOME_FIELD), turn(("finish", {"summary": "pronto"})), edit(*CPF_FIELD), edit(*SEND), turn(("finish", {"summary": "ligado"})))
        before = self.read()
        result = self.run_loop(script, "ligue a página ao modelo")
        self.assertEqual(result["status"], "preview")
        seen = script.last_tool_result(2)
        self.assertIn("não fecha", seen)
        self.assertIn("botão", seen)
        self.assertTrue(script.calls[2]["messages"][-1]["content"][0].get("is_error"))
        self.assertEqual(self.read(), before)                      # still only a preview
        applied = agent_loop.apply(self.site, result["session"])
        self.assertEqual(applied["status"], "applied")
        page = self.read()
        self.assertIn('data-esign-bind="NOME"', page)
        self.assertIn(f'data-esign-send="{TID}"', page)

    def test_a_wiring_that_never_closes_ends_without_saving_anything(self):
        os.environ["LLM_AGENT_MAX_STEPS"] = "4"
        script = Script(edit(*NOME_FIELD), turn(("finish", {"summary": "a"})), turn(("finish", {"summary": "b"})), turn(("finish", {"summary": "c"})))
        before = self.read()
        with self.assertRaises(site_agent.CustomizationError):
            self.run_loop(script, "ligue a página ao modelo")
        self.assertEqual(self.read(), before)
        self.assertEqual(self.sessions(), [])

    def test_a_site_that_changed_its_templates_after_the_preview_refuses_the_confirmation(self):
        script = Script(edit(*NOME_FIELD), edit(*CPF_FIELD), edit(*SEND), turn(("finish", {"summary": "ligado"})))
        result = self.run_loop(script, "ligue a página ao modelo")
        self.assertEqual(result["status"], "preview")
        before = self.read()
        w.state["templates"] = []                          # the owner removed the template in the meantime
        with self.assertRaises(site_agent.CustomizationError) as caught:
            agent_loop.apply(self.site, result["session"])
        self.assertIn("nada foi alterado", str(caught.exception))
        self.assertIn("não existe", str(caught.exception))
        self.assertEqual(self.read(), before)

    def test_an_edit_that_has_nothing_to_do_with_the_wiring_is_not_held_up(self):
        script = Script(edit("<h1>Multa injusta</h1>", "<h1>Outro</h1>"), turn(("finish", {"summary": "ok"})))
        self.assertEqual(self.run_loop(script, "mude o título")["status"], "preview")


if __name__ == "__main__":
    unittest.main()
