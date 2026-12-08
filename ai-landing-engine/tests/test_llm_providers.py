"""Choosing the AI provider from the environment (openspec: ai-provider-switch-gemini)."""

from __future__ import annotations

import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))
import llm_adapter  # noqa: E402

CLEAN = {k: "" for k in ("ANTHROPIC_API_KEY", "GOOGLE_AI_API_KEY", "LLM_PROVIDER_PRIMARY", "LLM_PROVIDER_FALLBACK", "LLM_MODEL_PRIMARY", "LLM_MODEL_FALLBACK")}


def providers(**env):
    with mock.patch.dict(os.environ, {**CLEAN, **env}):
        return llm_adapter._providers()


def summary(found):
    return [(p["role"], p["provider"], p["model"], p["key"]) for p in found]


class Selection(unittest.TestCase):
    def test_defaults_are_unchanged_for_an_anthropic_only_install(self):
        self.assertEqual(summary(providers(ANTHROPIC_API_KEY="a")), [("primary", "anthropic", "claude-haiku-4-5", "a")])

    def test_both_keys_keep_the_old_order(self):
        self.assertEqual(summary(providers(ANTHROPIC_API_KEY="a", GOOGLE_AI_API_KEY="g")),
                         [("primary", "anthropic", "claude-haiku-4-5", "a"), ("fallback", "google", "gemini-3.1-flash", "g")])

    def test_gemini_as_the_primary_uses_the_google_key_and_never_the_anthropic_one(self):
        found = providers(LLM_PROVIDER_PRIMARY="gemini", GOOGLE_AI_API_KEY="g")
        self.assertEqual(summary(found), [("primary", "google", "gemini-3.1-flash", "g")])
        found = providers(LLM_PROVIDER_PRIMARY="google", ANTHROPIC_API_KEY="a")     # only the Anthropic key exists
        self.assertEqual(found, [])

    def test_swapping_the_roles_swaps_the_order_and_each_provider_keeps_its_own_key(self):
        found = providers(LLM_PROVIDER_PRIMARY="google", LLM_PROVIDER_FALLBACK="anthropic", ANTHROPIC_API_KEY="a", GOOGLE_AI_API_KEY="g")
        self.assertEqual(summary(found), [("primary", "google", "gemini-3.1-flash", "g"), ("fallback", "anthropic", "claude-haiku-4-5", "a")])

    def test_the_same_provider_in_both_roles_is_used_once(self):
        found = providers(LLM_PROVIDER_PRIMARY="gemini", LLM_PROVIDER_FALLBACK="google", GOOGLE_AI_API_KEY="g")
        self.assertEqual(len(found), 1)

    def test_an_unknown_provider_is_ignored_and_its_name_is_not_echoed(self):
        found = providers(LLM_PROVIDER_PRIMARY="openai", ANTHROPIC_API_KEY="a", GOOGLE_AI_API_KEY="g")
        self.assertEqual([p["provider"] for p in found], ["google"])        # the fallback still works
        self.assertNotIn("openai", repr(found))

    def test_provider_names_ignore_case_and_spaces(self):
        self.assertEqual(providers(LLM_PROVIDER_PRIMARY="  Gemini ", GOOGLE_AI_API_KEY="g")[0]["provider"], "google")

    def test_an_explicit_model_is_kept(self):
        found = providers(LLM_PROVIDER_PRIMARY="gemini", LLM_MODEL_PRIMARY="gemini-9-pro", GOOGLE_AI_API_KEY="g")
        self.assertEqual(found[0]["model"], "gemini-9-pro")

    def test_a_model_of_the_other_provider_is_replaced_by_the_default(self):
        found = providers(LLM_PROVIDER_PRIMARY="gemini", LLM_MODEL_PRIMARY="claude-haiku-4-5", GOOGLE_AI_API_KEY="g")
        self.assertEqual(found[0]["model"], "gemini-3.1-flash")
        found = providers(LLM_PROVIDER_PRIMARY="anthropic", LLM_MODEL_PRIMARY="gemini-3.1-flash", ANTHROPIC_API_KEY="a")
        self.assertEqual(found[0]["model"], "claude-haiku-4-5")

    def test_the_dotted_anthropic_spelling_still_works(self):
        self.assertEqual(providers(ANTHROPIC_API_KEY="a", LLM_MODEL_PRIMARY="claude-haiku-4.5")[0]["model"], "claude-haiku-4-5")


class Prices(unittest.TestCase):
    def test_an_unlisted_gemini_model_is_not_billed_like_haiku(self):
        gemini = llm_adapter.estimate_cost("gemini-9-pro", 1_000_000, 1_000_000, "google")
        haiku = llm_adapter.estimate_cost("claude-haiku-4-5", 1_000_000, 1_000_000, "anthropic")
        self.assertLess(gemini, haiku)
        self.assertEqual(gemini, round(0.30 + 1.20, 8))

    def test_the_model_name_is_enough_when_the_provider_is_not_given(self):
        self.assertEqual(llm_adapter.estimate_cost("gemini-9-pro", 1_000_000, 0), 0.30)

    def test_known_models_keep_their_prices(self):
        self.assertEqual(llm_adapter.estimate_cost("claude-haiku-4-5", 1_000_000, 1_000_000), 6.0)
        self.assertEqual(llm_adapter.estimate_cost("gemini-3.1-flash", 1_000_000, 0, "google"), 0.30)


class Gate(unittest.TestCase):
    def test_a_gemini_only_install_is_enabled_and_has_a_provider(self):
        with mock.patch.dict(os.environ, {**CLEAN, "LLM_PROVIDER_PRIMARY": "gemini", "GOOGLE_AI_API_KEY": "g", "LLM_ENABLED": "true"}):
            self.assertTrue(llm_adapter.is_enabled())
            self.assertEqual(len(llm_adapter._providers()), 1)


if __name__ == "__main__":
    unittest.main()
