"""A changed text that the page's own script writes back (openspec: site-agent-history-and-progress)."""
import json
import os
import sys
import unittest
from unittest import mock

ENGINE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ENGINE_DIR not in sys.path:
    sys.path.insert(0, ENGINE_DIR)
import agent_loop  # noqa: E402
import effect_check  # noqa: E402
import llm_adapter  # noqa: E402
import site_agent  # noqa: E402
from tests.test_agent_loop import LoopBase, Script, turn  # noqa: E402

PAGE = ('<!doctype html><html><body><main><div class="card"><button id="sign">Assinar procuração</button><div id="shint">x</div></div></main>'
        '<script>const $=i=>document.getElementById(i);function setMode(){ $("sign").textContent="Assinar procuração"; $("shint").textContent="x"; }setMode();</script>'
        '</body></html>')


class Heuristic(unittest.TestCase):
    def test_a_changed_text_that_a_script_writes_back_is_reported_with_the_line(self):
        new = PAGE.replace('<button id="sign">Assinar procuração', '<button id="sign">Assinar')
        problems = effect_check.overwritten({"index.html": PAGE}, {"index.html": new})
        self.assertEqual(len(problems), 1)
        self.assertIn("#sign", problems[0])
        self.assertIn("linha", problems[0])

    def test_nothing_is_reported_when_the_script_carries_the_new_text_or_the_element_was_not_touched(self):
        both = PAGE.replace('<button id="sign">Assinar procuração', '<button id="sign">Assinar').replace('"Assinar procuração"', '"Assinar"')
        self.assertEqual(effect_check.overwritten({"index.html": PAGE}, {"index.html": both}), [])
        self.assertEqual(effect_check.overwritten({"index.html": PAGE}, {"index.html": PAGE}), [])

    def test_a_value_the_check_cannot_read_is_not_a_problem(self):
        dynamic = PAGE.replace('<button id="sign">Assinar procuração', '<button id="sign">Assinar').replace('"Assinar procuração"', "label")
        self.assertEqual(effect_check.overwritten({"index.html": PAGE}, {"index.html": dynamic}), [])


class InTheLoop(LoopBase):
    def setUp(self):
        super().setUp()
        self.write("index.html", PAGE)

    def test_the_model_is_sent_back_to_fix_the_script_and_the_preview_has_no_warning(self):
        script = Script(
            turn(("search_in_files", {"query": "Assinar procuração"})),
            turn(("replace_in_file", {"relpath": "index.html", "old": '<button id="sign">Assinar procuração</button>', "new": '<button id="sign">Assinar</button>'})),
            turn(("finish", {"summary": "botão renomeado"})),
            turn(("replace_in_file", {"relpath": "index.html", "old": '$("sign").textContent="Assinar procuração"', "new": '$("sign").textContent="Assinar"'})),
            turn(("finish", {"summary": "botão e script renomeados"})),
        )
        result = self.run_loop(script, "troque o texto do botão para Assinar")
        self.assertEqual(result["status"], "preview")
        self.assertEqual(result["warnings"], [])
        told = json.dumps(script.calls[3]["messages"][-1], ensure_ascii=False)
        self.assertIn("reescrito por um script", told)
        self.assertEqual(result["steps"], 5)

    def test_a_model_that_insists_gets_the_preview_with_a_warning(self):
        edit = turn(("replace_in_file", {"relpath": "index.html", "old": '<button id="sign">Assinar procuração</button>', "new": '<button id="sign">Assinar</button>'}))
        script = Script(turn(("search_in_files", {"query": "Assinar"})), edit, *[turn(("finish", {"summary": "feito"})) for _ in range(4)])
        result = self.run_loop(script, "troque o texto do botão para Assinar")
        self.assertEqual(result["status"], "preview")
        self.assertEqual(len(result["warnings"]), 1)
        self.assertIn("#sign", result["warnings"][0])


class ResultFields(LoopBase):
    def test_apply_carries_what_the_history_stores(self):
        script = Script(
            turn(("search_in_files", {"query": "Multa"})),
            turn(("replace_in_file", {"relpath": "index.html", "old": "<h1>Multa injusta</h1>", "new": "<h1>Multa</h1>"})),
            turn(("finish", {"summary": "título curto"})),
        )
        started = self.run_loop(script, "acrescente (teste) ao título")
        applied = agent_loop.apply(self.site, started["session"])
        self.assertEqual((applied["source"], applied["request"], applied["ai_summary"]), ("ai", "acrescente (teste) ao título", "título curto"))
        self.assertEqual(applied["changes"][0]["file"], "index.html")
        self.assertEqual(applied["steps"], 3)
        self.assertGreater(applied["cost_usd"], 0)
        again = self.run_loop(Script(turn(("search_in_files", {"query": "Multa"})), turn(("replace_in_file", {"relpath": "index.html", "old": "<h1>Multa</h1>", "new": "<h1>M</h1>"})), turn(("finish", {"summary": "x"}))), "acrescente (teste) ao título")
        discarded = agent_loop.discard(self.site, again["session"])
        self.assertEqual((discarded["status"], discarded["request"], discarded["source"]), ("discarded", "acrescente (teste) ao título", "ai"))

    def test_the_simple_interpreter_also_reports_the_request_the_source_and_the_passages(self):
        out = site_agent._with_history_fields(self.site, 'troque "Multa injusta" por "Multa"', lambda: site_agent.apply_instruction(self.site, 'troque "Multa injusta" por "Multa"'))
        self.assertEqual(out["source"], "simple")
        self.assertEqual(out["request"], 'troque "Multa injusta" por "Multa"')
        self.assertEqual(out["changes"][0]["file"], "index.html")
        self.assertIn("Multa", out["changes"][0]["after"])


if __name__ == "__main__":
    unittest.main()
