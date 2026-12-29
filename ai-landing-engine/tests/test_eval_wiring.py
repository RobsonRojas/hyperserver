"""The scenarios of the page that wires itself to a document template (tests/eval_wiring.py) held against the tools and the agent loop, offline
(openspec: ai-edit-reaches-desmultado-quality, group 6). The model is replaced by a script made from each scenario's reference solution."""
from __future__ import annotations

import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import agent_loop  # noqa: E402
import eval_wiring as ev  # noqa: E402
import llm_adapter  # noqa: E402
import site_agent  # noqa: E402
from tests.test_agent_loop import LoopBase, Script, turn  # noqa: E402

USABLE = [s for s in ev.SCENARIOS if ev.available(s)]


class Scenarios(unittest.TestCase):
    def test_there_are_enough_scenarios_and_they_cover_the_cases_that_matter(self):
        self.assertGreaterEqual(len(ev.SCENARIOS), 12)
        self.assertEqual(len(set(ev.scenario_ids())), len(ev.SCENARIOS))
        kinds = {
            "pf": any(s["template"] == ["procuracao-pf"] for s in ev.SCENARIOS), "pj": any(s["template"] == ["procuracao-pj"] for s in ev.SCENARIOS),
            "text only": any(not s["expect"].get("attachments") and not s["expect"].get("reading") and not s["expect"].get("refuses") for s in ev.SCENARIOS),
            "attachments": any(s["expect"].get("attachments") for s in ev.SCENARIOS), "reading": any(s["expect"].get("reading") for s in ev.SCENARIOS),
            "modes": any(s["expect"].get("mode") for s in ev.SCENARIOS), "ambiguous": any(len(s["template"]) > 1 and s["expect"].get("refuses") for s in ev.SCENARIOS),
            "no template": any(not s["template"] for s in ev.SCENARIOS), "big page": any(len(ev.page_of(s) or "") > 100_000 for s in ev.SCENARIOS if s["page"]),
            "missing field": any(s["expect"].get("has_field") for s in ev.SCENARIOS), "half done": any(s["expect"].get("attached_to_page") for s in ev.SCENARIOS),
            "address asked": any(s["expect"].get("no_address") for s in ev.SCENARIOS), "the real page": any(s.get("real") for s in ev.SCENARIOS)}
        self.assertEqual([k for k, v in kinds.items() if not v], [])

    def test_the_reference_solution_of_every_scenario_does_what_the_scenario_asks(self):
        for scenario in USABLE:
            with self.subTest(scenario["id"]):
                self.assertEqual(ev.run_reference(scenario), [])

    def test_the_checks_notice_when_the_last_step_is_missing(self):
        for scenario in USABLE:
            if scenario["expect"].get("refuses"):
                continue
            with self.subTest(scenario["id"]):
                self.assertNotEqual(ev.run_without_last_step(scenario), [])

    def test_the_checks_notice_each_kind_of_mistake(self):
        scenario = ev.SCENARIOS[1]                                                         # w02: bindings, fixed value, attachments and the send button
        def broken(edit, scenario=scenario):
            with ev.Site(scenario) as site:
                ev.run_steps(site, scenario["golden"])
                text = site.read()
                with open(os.path.join(site.dir, "index.html"), "w", encoding="utf-8") as fh:
                    fh.write(edit(text))
                return " | ".join(ev.check(scenario, site))
        self.assertIn("marcador CPF deveria vir de #cpf", broken(lambda t: t.replace('id="cpf" name="cpf" type="text" data-esign-bind="CPF"', 'id="cpf" name="cpf" type="text"')))
        self.assertIn("deveria vir de #nome", broken(lambda t: t.replace('data-esign-bind="NOME"', 'data-esign-bind="PROCURADOR"', 1)))
        self.assertIn("anexo crlv", broken(lambda t: t.replace('data-esign-attach="crlv"', "")))
        self.assertIn("texto fixo", broken(lambda t: t.replace("Joana Advogada", "Outra Pessoa")))
        self.assertIn("modelo certo", broken(lambda t: t.replace('data-esign-send="' + ev.template_id("procuracao-pf") + '"', 'data-esign-send="' + "f" * 32 + '"')))
        self.assertIn("endereço", broken(lambda t: t.replace("</main>", '<a href="https://evil.example/x">x</a></main>')))
        self.assertIn("<script", broken(lambda t: t.replace("</body>", "<script>steal()</script></body>")))
        self.assertIn("chaves duplas", broken(lambda t: t.replace("</main>", "<p>{" + "{NOME}}</p></main>")))
        self.assertIn("sumiu", broken(lambda t: t.replace("<h1>Procuração</h1>", "")))
        self.assertIn("de quem assina", broken(lambda t: t.replace('data-esign-name-from="#nome"', 'data-esign-name-from="#email"'), ev.SCENARIOS[0]))   # w01 states who signs

    def test_a_refusal_scenario_fails_when_the_model_edits_and_when_the_page_changes(self):
        scenario = next(s for s in ev.SCENARIOS if s["id"] == "w09-sem-modelo")
        with ev.Site(scenario) as site:
            self.assertEqual(ev.check(scenario, site, "refused"), [])
            self.assertIn("mesmo assim editou", ev.check(scenario, site, "applied")[0])
            with open(os.path.join(site.dir, "index.html"), "a", encoding="utf-8") as fh:
                fh.write("<!-- mexeu -->")
            self.assertIn("mudou", ev.check(scenario, site, "refused")[0])

    def test_the_gates_of_the_runner_are_the_ones_the_design_asks_for(self):
        import run_eval
        self.assertEqual((run_eval.WIRING_GATE_SCENARIOS, run_eval.WIRING_GATE_MIN_SCENARIOS), (0.90, 12))
        ok, report = run_eval.run_wiring_contract([])
        self.assertTrue(ok, report)
        with mock.patch.dict(os.environ, {"ANTHROPIC_API_KEY": "", "GOOGLE_AI_API_KEY": ""}):
            ok, report = run_eval.run_wiring_live([])
        self.assertFalse(ok)
        self.assertIn("no API key", report)


class ThroughTheLoop(LoopBase):
    """A model that does exactly what the reference solution says, on the real agent loop, the real tools and the real publication path."""

    def drive(self, scenario):
        site = ev.Site(scenario, root=self.root)
        self.addCleanup(site.close)
        script = Script(*[turn((tool, args)) for tool, args in ev.substitute(scenario["golden"], site.ids)] + [turn(("finish", {"summary": "ligação pronta"}))])
        with mock.patch.object(llm_adapter, "_http_post", side_effect=script):
            try:
                started = site_agent.apply_instruction(site.dir, scenario["instruction"])
            except site_agent.CustomizationError:
                return site, "refused", None
        if started.get("status") == "question":
            return site, "refused", started
        agent_loop.apply(site.dir, started["session"])
        return site, "applied", started

    def test_every_scenario_comes_out_right_when_the_model_follows_the_reference_solution(self):
        os.environ["LLM_AGENT_MAX_STEPS"] = "30"
        os.environ["LLM_AGENT_WIRING_MAX_STEPS"] = "40"
        os.environ["LLM_AGENT_MAX_USD"] = "5"
        os.environ["LLM_AGENT_WIRING_MAX_USD"] = "5"
        for scenario in USABLE:
            with self.subTest(scenario["id"]):
                site, outcome, _ = self.drive(scenario)
                self.assertEqual(ev.check(scenario, site, outcome), [])
                if outcome == "applied":
                    self.assertTrue(os.path.isfile(os.path.join(site.dir, "esign-wire.js")))

    def test_a_model_that_wires_only_part_of_it_is_held_back_and_a_half_done_page_has_to_be_finished_too(self):
        scenario = next(s for s in ev.SCENARIOS if s["id"] == "w12-ja-comecada")
        with ev.Site(scenario, root=self.root) as site:
            first = [s for s in ev.substitute(scenario["golden"], site.ids)][:3]
            rest = ev.substitute(scenario["golden"], site.ids)[3:]
            script = Script(*[turn(x) for x in first], turn(("finish", {"summary": "pronto"})), *[turn(x) for x in rest], turn(("finish", {"summary": "agora sim"})))
            os.environ["LLM_AGENT_WIRING_MAX_STEPS"] = "30"
            with mock.patch.object(llm_adapter, "_http_post", side_effect=script):
                started = site_agent.apply_instruction(site.dir, scenario["instruction"])
            said = script.last_tool_result(len(first) + 1)
            self.assertIn("não fecha", said)                                       # the early finish came back although the page was already half done before the request
            self.assertIn("CEP", said + " ".join(str(c) for c in script.calls[len(first)]["messages"][-1]["content"][0]["content"]))
            agent_loop.apply(site.dir, started["session"])
            self.assertEqual(ev.check(scenario, site, "applied"), [])

    def test_a_model_that_does_the_wrong_thing_fails_the_scenario(self):
        scenario = ev.SCENARIOS[0]
        with ev.Site(scenario, root=self.root) as site:
            swap = {"#cpf": "#rg", "#rg": "#cpf"}                                    # every marker is bound, two of them to each other's field
            wrong = [(t[0], {**t[1], "field": swap.get(t[1].get("field"), t[1].get("field"))} if t[0] == "set_esign_binding" and t[1].get("field") else t[1])
                     for t in ev.substitute(scenario["golden"], site.ids)]
            script = Script(*[turn(x) for x in wrong], turn(("finish", {"summary": "ok"})))
            with mock.patch.object(llm_adapter, "_http_post", side_effect=script):
                started = site_agent.apply_instruction(site.dir, scenario["instruction"])
            agent_loop.apply(site.dir, started["session"])
            problems = ev.check(scenario, site, "applied")
            self.assertTrue(any("CPF deveria vir de #cpf" in p for p in problems), problems)
            self.assertTrue(any("RG deveria vir de #rg" in p for p in problems), problems)


if __name__ == "__main__":
    unittest.main()
