"""Decision rule and comparison run for prompt compression (openspec: add-headroom-prompt-compression, 5.1-5.2)."""

from __future__ import annotations

import json
import os
import sys
import unittest
from unittest import mock

ENGINE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
for path in (ENGINE_DIR, os.path.join(ENGINE_DIR, "tests")):
    if path not in sys.path:
        sys.path.insert(0, path)

import llm_adapter  # noqa: E402
import prompt_compression as pc  # noqa: E402
import run_eval  # noqa: E402


def run(accuracy=0.97, schema=1.0, tokens=1000, calls=50, applied=50):
    return {"accuracy": accuracy, "schema_rate": schema, "tokens_in": tokens, "calls": calls, "applied": applied}


class DecisionRule(unittest.TestCase):
    def test_enable_when_nothing_is_lost_and_enough_is_saved(self):
        enable, why = run_eval.decide_compression(run(tokens=1000), run(tokens=800))
        self.assertTrue(enable)
        self.assertIn("ENABLE", why)

    def test_a_loss_of_tool_accuracy_keeps_it_off(self):
        enable, why = run_eval.decide_compression(run(accuracy=0.97), run(accuracy=0.96, tokens=700))
        self.assertFalse(enable)
        self.assertIn("tool accuracy fell", why)

    def test_a_loss_of_schema_validity_keeps_it_off(self):
        enable, why = run_eval.decide_compression(run(schema=1.0), run(schema=0.98, tokens=700))
        self.assertFalse(enable)
        self.assertIn("schema validity fell", why)

    def test_a_small_saving_keeps_it_off(self):
        enable, why = run_eval.decide_compression(run(tokens=1000), run(tokens=950))
        self.assertFalse(enable)
        self.assertIn("fell only", why)

    def test_a_guard_that_falls_back_too_often_keeps_it_off(self):
        enable, why = run_eval.decide_compression(run(tokens=1000), run(tokens=800, applied=20))
        self.assertFalse(enable)
        self.assertIn("applied on only", why)

    def test_equal_accuracy_is_not_a_loss(self):
        self.assertTrue(run_eval.decide_compression(run(accuracy=0.97), run(accuracy=0.97, tokens=850))[0])

    def test_nothing_to_compare(self):
        self.assertFalse(run_eval.decide_compression(run(calls=0), run())[0])
        self.assertFalse(run_eval.decide_compression(run(), run(calls=0))[0])

    def test_several_reasons_are_all_reported(self):
        _, why = run_eval.decide_compression(run(), run(accuracy=0.5, tokens=990, applied=0))
        for part in ("tool accuracy", "applied on only", "fell only"):
            self.assertIn(part, why)


class Comparison(unittest.TestCase):
    """The comparison run, with a provider that answers every golden entry correctly (or not, when told to)."""

    def setUp(self):
        patcher = mock.patch.dict(os.environ, {"ANTHROPIC_API_KEY": "k", "LLM_COMPRESSION": "off", "LLM_COMPRESSION_MIN_TOKENS": "800"})
        patcher.start()
        self.addCleanup(patcher.stop)
        pc._memo.clear()
        self.addCleanup(pc._memo.clear)
        self.entries = [e for e in run_eval.load_entries() if e["expect"] != "deterministic"][:20]
        self.by_instruction = {e["instruction"]: e for e in self.entries}

    def provider(self, wrong_when_compressed=False):
        def interpret(instruction, inventory, site_dir=""):
            entry = self.by_instruction[instruction]
            text = llm_adapter._user_content(instruction, inventory)
            compressed = pc.build(instruction, inventory, llm_adapter._plain_user_content).info["compression"] == "applied"
            if entry["expect"] == "noop" or (wrong_when_compressed and compressed):
                tool, args = "noop", {"reason": "x"}
            else:
                tool, args = entry["tool"], dict(entry.get("args_match", {}))
            return {"tool": tool, "args": args, "tokens_in": pc.estimate_tokens(text), "tokens_out": 10}
        return mock.patch.object(llm_adapter, "interpret", side_effect=interpret)

    def faithful_library(self):
        return mock.patch.object(pc, "_call_library", side_effect=lambda items: json.dumps(
            {"item_ids": f"[{len(items)}]{{id:string,title:string}}\n" + "".join(pc.item_row(i) + "\n" for i in items)}, ensure_ascii=False))

    def test_a_faithful_library_over_a_large_catalog_is_enabled(self):
        with self.provider(), self.faithful_library():
            ok, report = run_eval.run_compression_comparison(self.entries, items=60)
        self.assertTrue(ok, report)
        self.assertIn("ENABLE", report)
        self.assertIn("off      :", report)
        self.assertIn("headroom :", report)
        self.assertEqual(os.environ["LLM_COMPRESSION"], "off")  # the environment is restored

    def test_a_library_that_alters_titles_falls_back_every_time_and_is_kept_off(self):
        altered = mock.patch.object(pc, "_call_library", side_effect=lambda items: json.dumps({"item_ids": f"[{len(items)}]{{id:string,title:string}}\n" + "".join(
            f"{i['id']},{i['title'].replace('Apartamento', 'Apto')}\n" for i in items)}))
        with self.provider(), altered:
            ok, report = run_eval.run_compression_comparison(self.entries, items=60)
        self.assertTrue(ok)  # no regression: the guard sent the original every time
        self.assertIn("KEEP OFF", report)
        self.assertIn("applied on only 0%", report)

    def test_a_loss_of_accuracy_is_a_regression_and_fails_the_run(self):
        with self.provider(wrong_when_compressed=True), self.faithful_library():
            ok, report = run_eval.run_compression_comparison(self.entries, items=60)
        self.assertFalse(ok)
        self.assertIn("KEEP OFF", report)
        self.assertIn("tool accuracy fell", report)

    def test_a_small_catalog_never_triggers_compression(self):
        with self.provider(), self.faithful_library() as library:
            ok, report = run_eval.run_compression_comparison(self.entries, items=0)
        library.assert_not_called()
        self.assertIn("KEEP OFF", report)

    def test_without_a_key_it_says_so_instead_of_pretending(self):
        with mock.patch.dict(os.environ, {"ANTHROPIC_API_KEY": "", "GOOGLE_AI_API_KEY": ""}):
            ok, report = run_eval.run_compression_comparison(self.entries, items=60)
        self.assertFalse(ok)
        self.assertIn("no API key", report)

    def test_padding_adds_items_without_touching_the_real_ones(self):
        base = {"item_ids": [{"id": "ap-001", "title": "Real"}], "files": ["index.html"]}
        padded = run_eval.pad_inventory(base, 5)
        self.assertEqual(padded["item_ids"][0], {"id": "ap-001", "title": "Real"})
        self.assertEqual(len(padded["item_ids"]), 6)
        self.assertEqual(len(base["item_ids"]), 1)  # the original is not modified
        self.assertIs(run_eval.pad_inventory(base, 0), base)


if __name__ == "__main__":
    unittest.main()
