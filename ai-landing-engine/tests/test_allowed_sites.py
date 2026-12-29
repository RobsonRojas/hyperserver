"""The AI turned on for chosen sites only (LLM_ALLOWED_SITES; openspec: ai-edit-reaches-desmultado-quality, 7.1)."""
from __future__ import annotations

import base64
import json
import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import agent_loop  # noqa: E402
import document_reader as dr  # noqa: E402
import llm_adapter  # noqa: E402
import site_agent  # noqa: E402
from tests.test_agent_loop import LoopBase, Script, turn  # noqa: E402
from tests.test_document_reader import JPEG, anthropic_answer, b64  # noqa: E402


class Setting(unittest.TestCase):
    def check(self, value):
        with mock.patch.dict(os.environ, {"LLM_ALLOWED_SITES": value}):
            return llm_adapter.allowed_sites()

    def test_unset_empty_or_a_star_means_every_site_and_a_list_restricts(self):
        for value in ("", "  ", "*", "a-u1, *"):
            self.assertIsNone(self.check(value), value)
        self.assertEqual(self.check(" Teste-U2 , outro-u3,, "), {"teste-u2", "outro-u3"})
        with mock.patch.dict(os.environ):
            os.environ.pop("LLM_ALLOWED_SITES", None)
            self.assertIsNone(llm_adapter.allowed_sites())

    def test_the_site_is_the_last_part_of_its_folder_and_the_comparison_ignores_case(self):
        with mock.patch.dict(os.environ, {"LLM_ALLOWED_SITES": "desmultado-teste-u2"}):
            self.assertTrue(llm_adapter.site_allowed("/srv/output/desmultado-teste-u2"))
            self.assertTrue(llm_adapter.site_allowed("/srv/output/Desmultado-Teste-U2/"))
            self.assertTrue(llm_adapter.site_allowed("desmultado-teste-u2"))
            for other in ("/srv/output/desmultado-u1", "/srv/output/x-desmultado-teste-u2", "", "/srv/output/desmultado-teste-u2.evil"):
                self.assertFalse(llm_adapter.site_allowed(other), other)

    def test_the_master_switch_wins_and_the_reasons_are_fixed_words(self):
        env = {"LLM_ENABLED": "true", "LLM_ALLOWED_SITES": "a-u1"}
        with mock.patch.dict(os.environ, env):
            self.assertEqual((llm_adapter.unavailable_reason("a-u1"), llm_adapter.unavailable_reason("b-u2")), ("", "not_allowed"))
        with mock.patch.dict(os.environ, {**env, "LLM_ENABLED": "false"}):
            self.assertEqual((llm_adapter.unavailable_reason("a-u1"), llm_adapter.unavailable_reason("b-u2")), ("disabled", "disabled"))


class Behaviour(LoopBase):
    """The site of LoopBase is ``site-u2``. Nothing may reach the provider for a site that is not on the list."""

    def asking(self, allowed):
        os.environ["LLM_ALLOWED_SITES"] = allowed
        self.addCleanup(os.environ.pop, "LLM_ALLOWED_SITES", None)

    def test_a_site_that_is_not_on_the_list_gets_the_plain_answer_with_its_own_reason_and_no_call(self):
        self.asking("another-u7")
        script = Script()
        with self.assertRaises(site_agent.CustomizationError) as caught:
            self.run_loop(script, "deixe o título mais bonito")
        self.assertEqual((caught.exception.code, caught.exception.reason), ("llm_unavailable", "not_allowed"))
        self.assertEqual(script.calls, [])

    def test_the_site_on_the_list_works_as_before(self):
        self.asking("site-u2, another-u7")
        script = Script(turn(("replace_in_file", {"relpath": "index.html", "old": "<h1>Multa injusta</h1>", "new": "<h1>Outro</h1>"})), turn(("finish", {"summary": "ok"})))
        self.assertEqual(self.run_loop(script, "deixe o título mais bonito")["status"], "preview")

    def test_no_list_keeps_every_site_working(self):
        os.environ.pop("LLM_ALLOWED_SITES", None)
        script = Script(turn(("replace_in_file", {"relpath": "index.html", "old": "<h1>Multa injusta</h1>", "new": "<h1>Outro</h1>"})), turn(("finish", {"summary": "ok"})))
        self.assertEqual(self.run_loop(script, "deixe o título mais bonito")["status"], "preview")

    def test_the_loop_and_the_single_shot_interpreter_both_refuse_a_site_that_is_not_on_the_list(self):
        self.asking("another-u7")
        with self.assertRaises(llm_adapter.LLMUnavailable) as caught:
            agent_loop.start(self.site, "mude algo", "uploaded-static")
        self.assertEqual(caught.exception.reason, "not_allowed")
        with self.assertRaises(llm_adapter.LLMUnavailable) as caught:
            llm_adapter.interpret("mude algo", {}, site_dir=self.site)
        self.assertEqual(caught.exception.reason, "not_allowed")

    def test_the_deterministic_edits_do_not_depend_on_the_list(self):
        self.asking("another-u7")
        result = site_agent.apply_instruction(self.site, 'troque "Multa injusta" por "Multa justa"')
        self.assertIn("Multa justa", self.read())
        self.assertTrue(result.get("files"))


class Reading(unittest.TestCase):
    def setUp(self):
        import shutil
        import tempfile
        root = tempfile.mkdtemp(prefix="allowed-")
        self.addCleanup(shutil.rmtree, root, ignore_errors=True)
        env = {"LLM_ENABLED": "true", "ANTHROPIC_API_KEY": "k", "GOOGLE_AI_API_KEY": "", "LLM_PROVIDER_PRIMARY": "anthropic", "LLM_USAGE_LOG_PATH": os.path.join(root, "u.jsonl"),
               "LLM_BUDGET_STATE_PATH": os.path.join(root, "b.json"), "LLM_MONTHLY_BUDGET_USD": "5", "LLM_ALLOWED_SITES": "yes-u2"}
        patcher = mock.patch.dict(os.environ, env)
        patcher.start()
        self.addCleanup(patcher.stop)

    def read(self, site):
        from tests.test_llm_adapter import FakeResponse  # noqa: F401
        with mock.patch.object(llm_adapter, "_http_post", return_value=anthropic_answer({"nome": "Ana"})) as post:
            try:
                return dr.read_document({"type": "cnh", "mime": "image/jpeg", "b64": b64(JPEG), "site": site}), post.call_count
            except dr.Refused as exc:
                return exc, post.call_count

    def test_reading_follows_the_same_list(self):
        out, calls = self.read("yes-u2")
        self.assertEqual((out["fields"]["nome"], calls), ("Ana", 1))
        out, calls = self.read("no-u3")
        self.assertEqual((out.code, out.status, calls), ("unavailable", 10, 0))


if __name__ == "__main__":
    unittest.main()
