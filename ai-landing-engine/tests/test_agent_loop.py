"""The short agent loop: read, ask, edit, preview, apply, discard and undo (openspec: ai-agent-loop).

The provider is mocked at ``llm_adapter._http_post``. A fake model answers from a script, one answer per turn, and the tests also
look at what the loop sent back to it (tool results), so a loop that did not really read would fail here.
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
import agent_loop  # noqa: E402
import esign_button  # noqa: E402
import llm_adapter  # noqa: E402
import site_agent  # noqa: E402
import site_render  # noqa: E402
from tests.test_llm_adapter import FakeResponse  # noqa: E402


def turn(*blocks, tin=100, tout=40):
    content = []
    for b in blocks:
        if isinstance(b, str):
            content.append({"type": "text", "text": b})
        else:
            name, args = b
            content.append({"type": "tool_use", "id": "tu_" + name, "name": name, "input": args})
    return FakeResponse(200, {"content": content, "usage": {"input_tokens": tin, "output_tokens": tout}})


class Script:
    """Answers the model's turns in order and remembers the conversation it was shown."""

    def __init__(self, *turns):
        self.turns = list(turns)
        self.calls = []

    def __call__(self, url, *, headers, json_body, timeout):
        self.calls.append(json.loads(json.dumps(json_body)))
        if not self.turns:
            raise AssertionError("the loop asked the model more times than the test expected")
        return self.turns.pop(0)

    def last_tool_result(self, call=-1):
        for message in reversed(self.calls[call]["messages"]):
            if message["role"] == "user" and isinstance(message["content"], list):
                return message["content"][0]["content"]
        return None


# The label of the name field only exists inside the script, like in the real Desmultado page.
PAGE = ('<!doctype html><html><head><meta charset="utf-8"><title>Site</title></head><body><main>'
        '<h1>Multa injusta</h1><label class="f" id="l-nome">Nome completo</label><input id="nome"><input id="email">'
        '<button id="sign">Assinar procuração</button></main>'
        '<script>function setMode(m){document.getElementById("l-nome").textContent = m==="pj" ? "Nome do sócio administrador" : "Nome completo";}</script>'
        '</body></html>')


class LoopBase(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp(prefix="agent-loop-")
        self.addCleanup(shutil.rmtree, self.root, ignore_errors=True)
        self.output = os.path.join(self.root, "output")
        os.makedirs(self.output)
        self.site = os.path.join(self.output, "site-u2")
        os.makedirs(self.site)
        self.env = {"ANTHROPIC_API_KEY": "k", "GOOGLE_AI_API_KEY": "", "LLM_ENABLED": "true", "LLM_AGENT_LOOP": "true",
                    "LLM_USAGE_LOG_PATH": os.path.join(self.root, "u.jsonl"), "LLM_BUDGET_STATE_PATH": os.path.join(self.root, "b.json"),
                    "LLM_MONTHLY_BUDGET_USD": "20", "RELEASES_ENABLED": "false", "LLM_AGENT_MAX_STEPS": "6", "LLM_AGENT_MAX_USD": "0.15",
                    "LLM_AGENT_RETRY_SECONDS": "0,0,0"}
        patcher = mock.patch.dict(os.environ, self.env)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.write("index.html", PAGE)

    def write(self, rel, text):
        with open(os.path.join(self.site, rel), "w", encoding="utf-8") as fh:
            fh.write(text)

    def read(self, rel="index.html"):
        with open(os.path.join(self.site, rel), encoding="utf-8") as fh:
            return fh.read()

    def run_loop(self, script, instruction="faça algo"):
        with mock.patch.object(llm_adapter, "_http_post", side_effect=script):
            return site_agent.apply_instruction(self.site, instruction)

    def sessions(self):
        d = os.path.join(self.output, ".agent-sessions")
        return sorted(os.listdir(d)) if os.path.isdir(d) else []


class TurnTimeout(LoopBase):
    def test_a_turn_of_the_loop_gets_more_time_than_the_single_shot_interpreter(self):
        seen = []
        def post(url, *, headers, json_body, timeout):
            seen.append(timeout)
            return turn(("finish", {"summary": "x"}))
        with mock.patch.object(llm_adapter, "_http_post", side_effect=post):
            with self.assertRaises(site_agent.CustomizationError):
                site_agent.apply_instruction(self.site, "faça algo")
        self.assertEqual(seen[0], 45.0)
        os.environ["LLM_AGENT_TURN_TIMEOUT_SECONDS"] = "20"
        self.addCleanup(os.environ.pop, "LLM_AGENT_TURN_TIMEOUT_SECONDS", None)
        self.assertEqual(agent_loop.turn_timeout(), 20.0)
        self.assertEqual(llm_adapter._timeout(), 10.0)           # the interpreter keeps its own, shorter limit


class PromptCaching(LoopBase):
    def test_the_fixed_part_and_the_conversation_so_far_are_marked_for_the_cache_and_the_text_is_unchanged(self):
        script = Script(turn(("search_in_files", {"query": "Nome"})), turn(("finish", {"summary": "x"})))
        with mock.patch.object(llm_adapter, "_http_post", side_effect=script):
            with self.assertRaises(site_agent.CustomizationError):
                site_agent.apply_instruction(self.site, "faça algo")
        body = script.calls[1]
        self.assertEqual(body["system"][0]["cache_control"], {"type": "ephemeral"})
        self.assertEqual(body["system"][0]["text"], llm_adapter.SYSTEM_PROMPT + agent_loop.LOOP_PROMPT)
        self.assertEqual([t for t in body["tools"] if "cache_control" in t], [body["tools"][-1]])
        marked = [b for m in body["messages"] for b in (m["content"] if isinstance(m["content"], list) else []) if "cache_control" in b]
        self.assertEqual(len(marked), 1)                              # one rolling mark, on the last message only
        self.assertIn("cache_control", body["messages"][-1]["content"][-1])

    def test_cached_input_is_billed_at_its_price_weight(self):
        usage = {"input_tokens": 1000, "cache_creation_input_tokens": 8000, "cache_read_input_tokens": 20000, "output_tokens": 10}
        resp = FakeResponse(200, {"content": [{"type": "text", "text": "ok"}], "usage": usage})
        with mock.patch.object(llm_adapter, "_http_post", return_value=resp):
            got = agent_loop._turn_anthropic({"model": "claude-haiku-4-5", "key": "k", "provider": "anthropic"}, agent_loop._tools_for("uploaded-static"), [{"role": "user", "text": "oi"}])
        self.assertEqual(got["tokens_in"], 1000 + 10000 + 2000)       # 1.25x to write, 0.1x to read


class ProviderFallback(LoopBase):
    def setUp(self):
        super().setUp()
        extra = {"GOOGLE_AI_API_KEY": "g", "LLM_PROVIDER_PRIMARY": "gemini", "LLM_MODEL_PRIMARY": "gemini-3.5-flash-lite",
                 "LLM_PROVIDER_FALLBACK": "anthropic", "LLM_MODEL_FALLBACK": "claude-haiku-4-5"}
        patcher = mock.patch.dict(os.environ, extra)
        patcher.start()
        self.addCleanup(patcher.stop)

    def post(self, google_status, claude, google_body=None):
        seen = []
        def fake(url, *, headers, json_body, timeout):
            seen.append("google" if "generativelanguage" in url else "anthropic")
            if "generativelanguage" in url:
                return FakeResponse(google_status, google_body or {"error": {"message": "x"}})
            return claude.pop(0)
        return fake, seen

    def test_a_provider_out_of_quota_is_replaced_by_the_configured_fallback(self):
        fake, seen = self.post(429, [turn(("search_in_files", {"query": "Multa"})), turn(("replace_in_file", {"relpath": "index.html", "old": "<h1>Multa injusta</h1>", "new": "<h1>Multa</h1>"})), turn(("finish", {"summary": "feito"}))])
        with mock.patch.object(llm_adapter, "_http_post", side_effect=fake):
            result = site_agent.apply_instruction(self.site, "acrescente (teste) ao título")
        self.assertEqual(result["status"], "preview")
        self.assertIn("anthropic", seen)
        self.assertEqual(seen[-1], "anthropic")
        self.assertTrue(seen.count("google") >= 1)

    def test_a_daily_quota_is_not_retried_and_the_next_request_skips_the_provider(self):
        daily = {"error": {"details": [{"violations": [{"quotaId": "GenerateRequestsPerDayPerProjectPerModel-FreeTier"}]}]}}
        script = lambda: [turn(("search_in_files", {"query": "Multa"})), turn(("replace_in_file", {"relpath": "index.html", "old": "<h1>Multa injusta</h1>", "new": "<h1>Multa</h1>"})), turn(("finish", {"summary": "feito"}))]
        slept = []
        with mock.patch.dict(os.environ, {"LLM_AGENT_RETRY_SECONDS": "3,8,15"}), mock.patch("agent_loop.time.sleep", side_effect=slept.append):
            fake, seen = self.post(429, script(), daily)
            with mock.patch.object(llm_adapter, "_http_post", side_effect=fake):
                result = site_agent.apply_instruction(self.site, "acrescente (teste) ao título")
            self.assertEqual(result["status"], "preview")
            self.assertEqual(seen.count("google"), 1)   # one refusal, no waiting
            self.assertEqual(slept, [])
            fake, seen = self.post(429, script(), daily)
            with mock.patch.object(llm_adapter, "_http_post", side_effect=fake):
                site_agent.apply_instruction(self.site, "acrescente (teste) ao título")
            self.assertNotIn("google", seen)   # remembered for the next request

    def test_a_per_minute_429_is_still_retried(self):
        fake, seen = self.post(429, [turn(("finish", {"summary": "nada"}))])
        with mock.patch.dict(os.environ, {"LLM_AGENT_RETRY_SECONDS": "1,1"}), mock.patch("agent_loop.time.sleep"):
            with mock.patch.object(llm_adapter, "_http_post", side_effect=fake):
                with self.assertRaises(site_agent.CustomizationError):
                    site_agent.apply_instruction(self.site, "faça algo")
        self.assertEqual(seen.count("google"), 3)

    def test_a_refused_key_also_falls_back_but_the_budget_does_not(self):
        fake, seen = self.post(403, [turn(("finish", {"summary": "nada"}))])
        with mock.patch.object(llm_adapter, "_http_post", side_effect=fake):
            with self.assertRaises(site_agent.CustomizationError) as raised:
                site_agent.apply_instruction(self.site, "faça algo")
        self.assertIn("anthropic", seen)
        self.assertNotEqual(getattr(raised.exception, "code", ""), "llm_unavailable")   # the fallback answered: a plain "could not do it"
        with open(os.environ["LLM_BUDGET_STATE_PATH"], "w") as fh:
            json.dump({"month": __import__("time").strftime("%Y-%m"), "spent_usd": 99}, fh)
        fake, seen = self.post(200, [])
        with mock.patch.object(llm_adapter, "_http_post", side_effect=fake):
            with self.assertRaises(site_agent.CustomizationError) as raised:
                site_agent.apply_instruction(self.site, "faça algo")
        self.assertEqual((raised.exception.code, raised.exception.reason), ("llm_unavailable", "budget"))
        self.assertEqual(seen, [])

    def test_without_a_fallback_the_failure_is_reported(self):
        with mock.patch.dict(os.environ, {"ANTHROPIC_API_KEY": ""}):
            fake, seen = self.post(429, [])
            with mock.patch.object(llm_adapter, "_http_post", side_effect=fake):
                with self.assertRaises(site_agent.CustomizationError) as raised:
                    site_agent.apply_instruction(self.site, "faça algo")
        self.assertEqual((raised.exception.code, raised.exception.reason), ("llm_unavailable", "server"))
        self.assertEqual(set(seen), {"google"})


class ReadTools(LoopBase):
    def test_search_finds_text_inside_a_script_and_read_range_returns_the_surroundings(self):
        found = json.loads(agent_loop.tool_search(self.site, {"query": "sócio administrador"}))
        self.assertEqual(found["results"][0]["file"], "index.html")
        self.assertIn("sócio administrador", found["results"][0]["snippet"])
        start = found["results"][0]["start"]
        got = json.loads(agent_loop.tool_read(self.site, {"file": "index.html", "start": start - 20, "length": 100}))
        self.assertIn("sócio administrador", got["text"])

    def test_search_ignores_case_and_accents_and_supports_a_simple_regex(self):
        self.assertTrue(json.loads(agent_loop.tool_search(self.site, {"query": "SOCIO ADMINISTRADOR"}))["results"])
        self.assertTrue(json.loads(agent_loop.tool_search(self.site, {"query": r"getElementById\(.l-nome.\)", "regex": True}))["results"])
        self.assertIn("erro", agent_loop.tool_search(self.site, {"query": "(a+)+", "regex": True}))
        self.assertIn("erro", agent_loop.tool_search(self.site, {"query": "(", "regex": True}))

    def test_search_is_capped_at_twenty_results(self):
        self.write("many.html", "<p>x</p>" * 100)
        found = json.loads(agent_loop.tool_search(self.site, {"query": "<p>x</p>"}))
        self.assertEqual(len(found["results"]), 20)
        self.assertTrue(found["more"])

    def test_read_range_is_capped_and_refuses_unknown_files(self):
        self.write("big.js", "a" * 10000)
        got = json.loads(agent_loop.tool_read(self.site, {"file": "big.js", "start": 0, "length": 9000}))
        self.assertEqual(len(got["text"]), 4000)
        self.assertIn("erro", agent_loop.tool_read(self.site, {"file": "../etc/passwd", "start": 0}))

    def test_the_platform_block_is_not_readable(self):
        self.write("index.html", esign_button.inject_static("d", {"pages": ["index.html"], "available": True}, {"index.html": PAGE})["index.html"])
        self.assertEqual(json.loads(agent_loop.tool_search(self.site, {"query": "Continuar para a assinatura"}))["results"], [])
        self.assertEqual(json.loads(agent_loop.tool_search(self.site, {"query": "data-esign-form"}))["results"], [])


class Loop(LoopBase):
    def test_it_reads_the_script_before_editing_and_ends_in_a_preview_that_publishes_nothing(self):
        before = self.read()
        script = Script(
            turn(("search_in_files", {"query": "sócio administrador"})),
            turn(("replace_in_file", {"relpath": "index.html", "old": "<h1>Multa injusta</h1>", "new": "<h1>Multa injusta (teste)</h1>"})),
            turn(("finish", {"summary": "título alterado"})),
        )
        result = self.run_loop(script, "acrescente (teste) ao título")
        self.assertEqual(result["status"], "preview")
        self.assertEqual(result["steps"], 3)
        self.assertEqual(self.read(), before, "a preview must not touch the live site")
        change = result["changes"][0]
        self.assertEqual(change["file"], "index.html")
        self.assertIn("(teste)", change["after"])
        self.assertNotIn("(teste)", change["before"])
        # what the model saw after the first turn was the real script text
        self.assertIn("sócio administrador", script.last_tool_result(1))
        self.assertTrue(result["session"])

    def test_apply_replays_the_edits_on_the_site_and_discard_removes_the_session(self):
        script = Script(turn(("replace_in_file", {"relpath": "index.html", "old": "<h1>Multa injusta</h1>", "new": "<h1>Novo</h1>"})),
                        turn(("finish", {"summary": "ok"})))
        result = self.run_loop(script)
        self.assertEqual(len(self.sessions()), 1)
        applied = agent_loop.apply(self.site, result["session"])
        self.assertEqual(applied["status"], "applied")
        self.assertIn("<h1>Novo</h1>", self.read())
        self.assertEqual(self.sessions(), [])
        again = Script(turn(("replace_in_file", {"relpath": "index.html", "old": "<h1>Novo</h1>", "new": "<h1>Outro</h1>"})), turn(("finish", {"summary": "ok"})))
        result = self.run_loop(again)
        agent_loop.discard(self.site, result["session"])
        self.assertEqual(self.sessions(), [])
        self.assertIn("<h1>Novo</h1>", self.read())

    def test_a_refused_edit_goes_back_to_the_model_which_can_correct_itself(self):
        script = Script(
            turn(("replace_in_file", {"relpath": "index.html", "old": "texto que não existe", "new": "x"})),
            turn(("replace_in_file", {"relpath": "index.html", "old": "<h1>Multa injusta</h1>", "new": "<h1>Certo</h1>"})),
            turn(("finish", {"summary": "ok"})),
        )
        result = self.run_loop(script)
        self.assertEqual(result["status"], "preview")
        self.assertIn("erro", script.calls[1]["messages"][-1]["content"][0]["content"])
        self.assertTrue(script.calls[1]["messages"][-1]["content"][0].get("is_error"))

    def test_the_step_limit_stops_without_applying_anything(self):
        os.environ["LLM_AGENT_MAX_STEPS"] = "3"
        script = Script(*[turn(("search_in_files", {"query": "x"})) for _ in range(5)])
        before = self.read()
        with self.assertRaises(site_agent.CustomizationError) as ctx:
            self.run_loop(script)
        self.assertIn("grande demais", str(ctx.exception))
        self.assertEqual(len(script.calls), 3)
        self.assertEqual(self.read(), before)
        self.assertEqual(self.sessions(), [])

    def test_the_cost_limit_stops_the_loop(self):
        os.environ["LLM_AGENT_MAX_USD"] = "0.001"
        script = Script(turn(("search_in_files", {"query": "x"}), tin=50000, tout=500), turn(("finish", {"summary": "x"})))
        with self.assertRaises(site_agent.CustomizationError) as ctx:
            self.run_loop(script)
        self.assertIn("limite de custo", str(ctx.exception))
        self.assertEqual(len(script.calls), 1)

    def test_the_time_limit_stops_the_loop(self):
        os.environ["LLM_AGENT_MAX_SECONDS"] = "5"
        script = Script(turn(("search_in_files", {"query": "x"})), turn(("finish", {"summary": "x"})))
        clock = iter([0, 0, 100, 100, 100, 100])
        with mock.patch("agent_loop.time.monotonic", side_effect=lambda: next(clock, 100)):
            with self.assertRaises(site_agent.CustomizationError) as ctx:
                self.run_loop(script)
        self.assertIn("demorou demais", str(ctx.exception))

    def test_every_step_is_logged_and_spends_the_budget(self):
        script = Script(turn(("search_in_files", {"query": "x"})), turn(("noop", {"reason": "nada a fazer"})))
        with self.assertRaises(site_agent.CustomizationError):
            self.run_loop(script)
        with open(self.env["LLM_USAGE_LOG_PATH"], encoding="utf-8") as fh:
            rows = [json.loads(line) for line in fh]
        self.assertEqual([r["path"] for r in rows], ["agent-loop", "agent-loop"])
        self.assertEqual([r["tool"] for r in rows], ["search_in_files", "noop"])
        self.assertTrue(all(r["cost_estimate_usd"] > 0 for r in rows))

    def test_a_noop_without_edits_shows_the_ais_reason(self):
        with self.assertRaises(site_agent.CustomizationError) as ctx:
            self.run_loop(Script(turn(("noop", {"reason": "falta dizer qual campo"}))), "preencha o campo")
        self.assertIn("falta dizer qual campo", str(ctx.exception))

    def test_the_loop_can_be_turned_off(self):
        os.environ["LLM_AGENT_LOOP"] = "false"
        self.assertFalse(agent_loop.available())
        script = Script(turn(("replace_in_file", {"relpath": "index.html", "old": "<h1>Multa injusta</h1>", "new": "<h1>Direto</h1>"})))
        result = self.run_loop(script)
        self.assertEqual(result.get("status", "applied"), "applied")
        self.assertIn("<h1>Direto</h1>", self.read())

    def test_the_loop_follows_the_configured_provider(self):
        with mock.patch.dict(os.environ, {"ANTHROPIC_API_KEY": "", "GOOGLE_AI_API_KEY": "g"}):
            self.assertTrue(agent_loop.available())
            self.assertEqual(agent_loop._provider()["provider"], "google")
        with mock.patch.dict(os.environ, {"ANTHROPIC_API_KEY": "", "GOOGLE_AI_API_KEY": ""}):
            self.assertFalse(agent_loop.available())
        with mock.patch.dict(os.environ, {"ANTHROPIC_API_KEY": "a", "GOOGLE_AI_API_KEY": "g", "LLM_PROVIDER_PRIMARY": "gemini"}):
            self.assertEqual(agent_loop._provider()["provider"], "google")
            self.assertEqual(agent_loop._provider()["key"], "g")


def gturn(*parts, tin=100, tout=40):
    """A Gemini answer: parts are text or (name, args) function calls."""
    out = []
    for p in parts:
        if isinstance(p, str):
            out.append({"text": p})
        else:
            name, args = p
            out.append({"functionCall": {"name": name, "args": args}, "thoughtSignature": "sig-" + name})
    return FakeResponse(200, {"candidates": [{"content": {"role": "model", "parts": out}}],
                              "usageMetadata": {"promptTokenCount": tin, "candidatesTokenCount": tout}})


class GeminiScript(Script):
    def __call__(self, url, *, headers, json_body, timeout):
        self.urls = getattr(self, "urls", []) + [(url, dict(headers))]
        return super().__call__(url, headers=headers, json_body=json_body, timeout=timeout)


class GeminiLoop(LoopBase):
    def setUp(self):
        super().setUp()
        patcher = mock.patch.dict(os.environ, {"ANTHROPIC_API_KEY": "", "GOOGLE_AI_API_KEY": "gkey", "LLM_PROVIDER_PRIMARY": "gemini"})
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_it_reads_edits_and_previews_through_gemini(self):
        before = self.read()
        script = GeminiScript(
            gturn(("search_in_files", {"query": "sócio administrador"})),
            gturn(("replace_in_file", {"relpath": "index.html", "old": "<h1>Multa injusta</h1>", "new": "<h1>Via Gemini</h1>"})),
            gturn(("finish", {"summary": "ok"})),
        )
        result = self.run_loop(script, "mude o título")
        self.assertEqual(result["status"], "preview")
        self.assertEqual(self.read(), before)
        self.assertIn("Via Gemini", result["changes"][0]["after"])
        url, headers = script.urls[0]
        self.assertIn("generativelanguage.googleapis.com/v1beta/models/gemini-3.1-flash:generateContent", url)
        self.assertEqual(headers["x-goog-api-key"], "gkey")
        self.assertNotIn("gkey", url, "the key must never be in the URL")
        self.assertNotIn("x-api-key", headers)
        agent_loop.apply(self.site, result["session"])
        self.assertIn("<h1>Via Gemini</h1>", self.read())

    def test_the_tool_result_goes_back_as_a_function_response_and_the_call_part_is_replayed_with_its_signature(self):
        script = GeminiScript(
            gturn(("search_in_files", {"query": "sócio administrador"})),
            gturn(("noop", {"reason": "nada a fazer"})),
        )
        with self.assertRaises(site_agent.CustomizationError):
            self.run_loop(script, "faça algo")
        second = script.calls[1]["contents"]
        self.assertEqual([c["role"] for c in second], ["user", "model", "user"])
        self.assertEqual(second[1]["parts"][0]["thoughtSignature"], "sig-search_in_files")
        response = second[2]["parts"][0]["functionResponse"]
        self.assertEqual(response["name"], "search_in_files")
        self.assertIn("sócio administrador", response["response"]["result"])

    def test_a_refused_edit_is_sent_back_as_an_error_and_the_model_can_correct_itself(self):
        script = GeminiScript(
            gturn(("replace_in_file", {"relpath": "index.html", "old": "não existe", "new": "x"})),
            gturn(("replace_in_file", {"relpath": "index.html", "old": "<h1>Multa injusta</h1>", "new": "<h1>Certo</h1>"})),
            gturn(("finish", {"summary": "ok"})),
        )
        self.assertEqual(self.run_loop(script)["status"], "preview")
        self.assertIn("error", script.calls[1]["contents"][-1]["parts"][0]["functionResponse"]["response"])

    def test_the_function_declarations_carry_no_keyword_gemini_rejects(self):
        script = GeminiScript(gturn(("noop", {"reason": "x"})))
        with self.assertRaises(site_agent.CustomizationError):
            self.run_loop(script)
        declarations = script.calls[0]["tools"][0]["functionDeclarations"]
        self.assertTrue(declarations)
        self.assertNotIn("additionalProperties", json.dumps(declarations))

    def test_a_question_is_asked_and_answered_through_gemini(self):
        asked = self.run_loop(GeminiScript(gturn(("ask_user", {"question": "Qual?", "options": ["a", "b"]}))))
        self.assertEqual(asked["status"], "question")
        follow = GeminiScript(gturn(("replace_in_file", {"relpath": "index.html", "old": "<h1>Multa injusta</h1>", "new": "<h1>B</h1>"})),
                              gturn(("finish", {"summary": "ok"})))
        with mock.patch.object(llm_adapter, "_http_post", side_effect=follow):
            result = agent_loop.answer(self.site, asked["session"], "a")
        self.assertEqual(result["status"], "preview")
        last = follow.calls[0]["contents"][-1]["parts"][0]["functionResponse"]
        self.assertIn("o dono respondeu: a", last["response"]["result"])

    def test_cost_is_priced_as_gemini_and_logged_with_the_provider(self):
        os.environ["LLM_MODEL_PRIMARY"] = "gemini-9-pro"        # not in the price table
        script = GeminiScript(gturn(("noop", {"reason": "x"}), tin=1_000_000, tout=0))
        with self.assertRaises(site_agent.CustomizationError):
            self.run_loop(script)
        with open(self.env["LLM_USAGE_LOG_PATH"], encoding="utf-8") as fh:
            row = [json.loads(line) for line in fh][0]
        self.assertEqual((row["provider"], row["model"]), ("google", "gemini-9-pro"))
        self.assertAlmostEqual(row["cost_estimate_usd"], 0.30)

    def test_a_provider_failure_gives_a_fixed_reason_without_the_providers_text(self):
        for status, reason in ((401, "auth"), (403, "auth"), (429, "server"), (503, "server"), (400, "config")):
            with mock.patch.object(llm_adapter, "_http_post", return_value=FakeResponse(status, {"error": {"message": "SEGREDO do provedor"}})):
                with self.assertRaises(site_agent.CustomizationError) as ctx:
                    site_agent.apply_instruction(self.site, "faça algo")
            self.assertEqual((ctx.exception.code, ctx.exception.reason), ("llm_unavailable", reason), status)
            self.assertNotIn("SEGREDO", str(ctx.exception))

    def test_gemini_answers_400_to_an_unknown_key_and_that_is_reported_as_auth(self):
        invalid = FakeResponse(400, {"error": {"code": 400, "message": "API key not valid.", "details": [{"reason": "API_KEY_INVALID"}]}})
        with mock.patch.object(llm_adapter, "_http_post", return_value=invalid):
            with self.assertRaises(site_agent.CustomizationError) as ctx:
                site_agent.apply_instruction(self.site, "faça algo")
        self.assertEqual((ctx.exception.code, ctx.exception.reason), ("llm_unavailable", "auth"))
        self.assertNotIn("API key not valid", str(ctx.exception))

    def test_an_answer_with_no_candidates_is_a_plain_refusal(self):
        empty = FakeResponse(200, {"candidates": [], "usageMetadata": {"promptTokenCount": 5, "candidatesTokenCount": 0}})
        with mock.patch.object(llm_adapter, "_http_post", return_value=empty):
            with self.assertRaises(site_agent.CustomizationError):
                site_agent.apply_instruction(self.site, "faça algo")

    def test_the_strong_model_stays_on_the_same_provider(self):
        os.environ["LLM_AGENT_STRONG_MODEL"] = "gemini-9-pro"
        models = []

        def model(url, *, headers, json_body, timeout):
            models.append(url.split("/models/")[1].split(":")[0])
            return gturn(("noop", {"reason": "não sei"})) if len(models) == 1 else gturn(("noop", {"reason": "ainda não"}))

        with mock.patch.object(llm_adapter, "_http_post", side_effect=model):
            with self.assertRaises(site_agent.CustomizationError):
                site_agent.apply_instruction(self.site, "faça algo difícil")
        self.assertEqual(models, ["gemini-3.1-flash", "gemini-9-pro"])


class TransientFailures(LoopBase):
    """A per-minute limit (429) or a hiccup (5xx) in the middle of the loop must not throw the whole request away."""

    def test_a_429_in_the_middle_is_retried_and_the_request_goes_on(self):
        answers = [turn(("search_in_files", {"query": "sócio"})), FakeResponse(429, {}), FakeResponse(503, {}),
                   turn(("replace_in_file", {"relpath": "index.html", "old": "<h1>Multa injusta</h1>", "new": "<h1>Depois</h1>"})),
                   turn(("finish", {"summary": "ok"}))]
        calls = []

        def model(url, *, headers, json_body, timeout):
            calls.append(json_body)
            return answers.pop(0)

        with mock.patch.object(llm_adapter, "_http_post", side_effect=model):
            result = site_agent.apply_instruction(self.site, "mude o título")
        self.assertEqual(result["status"], "preview")
        self.assertEqual(len(calls), 5)
        self.assertEqual(result["steps"], 3, "failed attempts are not steps")

    def test_retries_stop_and_the_reason_stays_fixed_when_the_provider_keeps_failing(self):
        calls = []

        def model(url, *, headers, json_body, timeout):
            calls.append(1)
            return FakeResponse(429, {"error": {"message": "SEGREDO do provedor"}})

        with mock.patch.object(llm_adapter, "_http_post", side_effect=model):
            with self.assertRaises(site_agent.CustomizationError) as ctx:
                site_agent.apply_instruction(self.site, "mude o título")
        self.assertEqual((ctx.exception.code, ctx.exception.reason), ("llm_unavailable", "server"))
        self.assertEqual(len(calls), 4, "the first try and three retries")
        self.assertNotIn("SEGREDO", str(ctx.exception))

    def test_a_refused_key_or_bad_settings_are_not_retried(self):
        for status in (401, 403, 404):
            calls = []

            def model(url, *, headers, json_body, timeout):
                calls.append(1)
                return FakeResponse(status, {})

            with mock.patch.object(llm_adapter, "_http_post", side_effect=model):
                with self.assertRaises(site_agent.CustomizationError):
                    site_agent.apply_instruction(self.site, "mude o título")
            self.assertEqual(len(calls), 1, status)

    def test_the_wait_never_goes_past_the_time_limit_of_the_request(self):
        os.environ["LLM_AGENT_RETRY_SECONDS"] = "60"
        os.environ["LLM_AGENT_MAX_SECONDS"] = "5"
        calls = []

        def model(url, *, headers, json_body, timeout):
            calls.append(1)
            return FakeResponse(429, {})

        slept = []
        with mock.patch.object(llm_adapter, "_http_post", side_effect=model), mock.patch("agent_loop.time.sleep", side_effect=slept.append):
            with self.assertRaises(site_agent.CustomizationError):
                site_agent.apply_instruction(self.site, "mude o título")
        self.assertEqual((len(calls), slept), (1, []), "a 60 s wait does not fit in a 5 s budget, so it is not even started")

    def test_a_network_failure_is_retried_too(self):
        answers = [llm_adapter.LLMUnavailable("provider unreachable", "unreachable"),
                   turn(("replace_in_file", {"relpath": "index.html", "old": "<h1>Multa injusta</h1>", "new": "<h1>Rede</h1>"})), turn(("finish", {"summary": "ok"}))]

        def model(url, *, headers, json_body, timeout):
            a = answers.pop(0)
            if isinstance(a, Exception):
                raise a
            return a

        with mock.patch.object(llm_adapter, "_http_post", side_effect=model):
            self.assertEqual(site_agent.apply_instruction(self.site, "mude o título")["status"], "preview")


class HelpingTheModelRecover(LoopBase):
    """What the model is told when it goes wrong (found with a small model on the real Desmultado page)."""

    CODE = "<html><body><script>\n    try{\n      const payload={tipo:mode,dados:rowData()};\n      payload.x=1;\n    }catch(e){}\n</script></body></html>"

    def setUp(self):
        super().setUp()
        self.write("index.html", self.CODE)

    def test_when_only_the_spaces_differ_the_model_gets_the_exact_text_and_can_finish_the_edit(self):
        wrong_spaces = "try{ const payload={tipo:mode,dados:rowData()}; payload.x=1; }"
        script = Script(
            turn(("replace_in_file", {"relpath": "index.html", "old": wrong_spaces, "new": "try{ const payload={a:1}; }"})),
            turn(("replace_in_file", {"relpath": "index.html", "old": "const payload={tipo:mode,dados:rowData()};", "new": "const payload={a:1};"})),
            turn(("finish", {"summary": "ok"})),
        )
        result = self.run_loop(script)
        self.assertEqual(result["status"], "preview")
        told = script.calls[1]["messages"][-1]["content"][0]["content"]
        self.assertIn("EXATAMENTE este texto", told)
        self.assertIn("try{\n      const payload={tipo:mode,dados:rowData()};\n      payload.x=1;\n    }", told)   # the real text, with its real line breaks
        self.assertNotIn("Cite o texto exato", told, "the message for the owner is not what a model needs")

    def test_a_text_that_does_not_exist_tells_the_model_to_read_the_code(self):
        script = Script(turn(("replace_in_file", {"relpath": "index.html", "old": "let payload = nothing here", "new": "x"})), turn(("noop", {"reason": "x"})))
        with self.assertRaises(site_agent.CustomizationError):
            self.run_loop(script, "mude o código")
        told = json.dumps(script.calls[1]["messages"][-1]["content"], ensure_ascii=False)
        self.assertIn("read_range", told)
        self.assertIn("nao existe", told)

    def test_the_first_noop_on_a_request_that_names_something_sends_the_model_to_look_once(self):
        script = Script(
            turn(("noop", {"reason": "WEBHOOK_URL nao esta no inventario"})),
            turn(("search_in_files", {"query": "payload"})),
            turn(("replace_in_file", {"relpath": "index.html", "old": "payload.x=1;", "new": "payload.x=2;"})),
            turn(("finish", {"summary": "ok"})),
        )
        result = self.run_loop(script, "Aponte o WEBHOOK_URL para o endereço")
        self.assertEqual(result["status"], "preview")
        self.assertIn("Procure-os com `search_in_files`", json.dumps(script.calls[1]["messages"][-1]["content"], ensure_ascii=False))

    def test_the_nudge_happens_only_once_and_only_when_a_name_is_cited(self):
        script = Script(turn(("noop", {"reason": "a"})), turn(("noop", {"reason": "b de novo"})))
        with self.assertRaises(site_agent.CustomizationError) as ctx:
            self.run_loop(script, 'mude o WEBHOOK_URL por favor')
        self.assertEqual(len(script.calls), 2)
        self.assertIn("b de novo", str(ctx.exception))
        quiet = Script(turn(("noop", {"reason": "sem nome"})))
        with self.assertRaises(site_agent.CustomizationError):
            self.run_loop(quiet, "deixe tudo mais bonito")
        self.assertEqual(len(quiet.calls), 1, "nothing to look up: no extra step")

    def test_finishing_at_once_with_nothing_read_and_nothing_edited_is_a_guess_and_sends_the_model_to_look(self):
        script = Script(
            turn(("finish", {"summary": "O WEBHOOK_URL já está configurado"})),
            turn(("search_in_files", {"query": "payload"})),
            turn(("replace_in_file", {"relpath": "index.html", "old": "payload.x=1;", "new": "payload.x=2;"})),
            turn(("finish", {"summary": "ok"})),
        )
        result = self.run_loop(script, "Aponte o WEBHOOK_URL para o endereço")
        self.assertEqual(result["status"], "preview")
        told = script.calls[1]["messages"][-1]["content"][0]["content"]
        self.assertIn("sem editar nada e sem ter olhado", told)
        self.assertIn("search_in_files", told)

    def test_finishing_without_edits_after_reading_is_accepted_as_the_models_conclusion(self):
        script = Script(turn(("search_in_files", {"query": "payload"})), turn(("finish", {"summary": "ja esta assim"})))
        with self.assertRaises(site_agent.CustomizationError) as ctx:
            self.run_loop(script, "mude o WEBHOOK_URL")
        self.assertIn("e disse: ja esta assim", str(ctx.exception))
        self.assertEqual(len(script.calls), 2)

    def test_a_request_that_names_nothing_is_not_nudged_on_finish(self):
        script = Script(turn(("finish", {"summary": "nada a fazer"})))
        with self.assertRaises(site_agent.CustomizationError):
            self.run_loop(script, "deixe tudo mais bonito")
        self.assertEqual(len(script.calls), 1)

    def test_having_looked_already_there_is_no_nudge(self):
        script = Script(turn(("search_in_files", {"query": "payload"})), turn(("noop", {"reason": "nao ha como"})))
        with self.assertRaises(site_agent.CustomizationError):
            self.run_loop(script, "mude o WEBHOOK_URL")
        self.assertEqual(len(script.calls), 2)

    def test_the_defaults_leave_room_to_read_the_code_and_the_prompt_teaches_the_habits_above(self):
        with mock.patch.dict(os.environ):
            os.environ.pop("LLM_AGENT_MAX_STEPS", None)
            os.environ.pop("LLM_AGENT_MAX_SECONDS", None)
            self.assertEqual((agent_loop.max_steps(), agent_loop.max_seconds()), (12, 100.0))
        self.assertLess(agent_loop.max_seconds() + 15, 120, "the edge cuts the engine at 120 s")
        for phrase in ("EXATAMENTE do resultado de `search_in_files` ou `read_range`", "ANTES de concluir que nao existem", "Nunca diga que nao tem acesso ao codigo",
                       "trocas CURTAS, de uma linha so", "Leia trechos grandes de uma vez"):
            self.assertIn(phrase, agent_loop.LOOP_PROMPT)

    def test_the_first_search_results_come_with_enough_code_around_them_to_edit_from(self):
        self.write("index.html", "<html><body><script>" + "var a=1;\n" * 30 + 'const WEBHOOK_URL="";\n' + "var b=2;\n" * 30 + "</script></body></html>")
        results = json.loads(agent_loop.tool_search(self.site, {"query": "WEBHOOK_URL"}))["results"]
        self.assertGreater(len(results[0]["snippet"]), 300)
        self.assertIn("var a=1;", results[0]["snippet"])
        self.assertIn("var b=2;", results[0]["snippet"])
        self.write("index.html", "<html><body>" + "".join(f"<p>item{i} WEBHOOK_URL {'x' * 400}</p>" for i in range(10)) + "</body></html>")
        results = json.loads(agent_loop.tool_search(self.site, {"query": "WEBHOOK_URL"}))["results"]
        self.assertGreater(len(results[0]["snippet"]), len(results[9]["snippet"]) + 100, "the later results stay short")

    def test_which_requests_cite_something_that_can_be_looked_up(self):
        for yes in ("Aponte o WEBHOOK_URL", 'troque "Assinar" por "Firmar"', "mude o #sign", "chame enviar()", "o campo nomeCompleto", "use `abc`"):
            self.assertTrue(agent_loop._names_to_look_for(yes), yes)
        for no in ("deixe mais bonito", "mude a cor do cabeçalho", "faça algo"):
            self.assertFalse(agent_loop._names_to_look_for(no), no)


class NoInventedAddresses(LoopBase):
    """Seen in production: with no signature endpoint to use, the AI wrote https://api.esign.com.br/webhook (a name it made up) as the place
    the page sends its visitors' power of attorney to. openspec: esign-sign-page-document."""

    CODE = '<html><body><script>const WEBHOOK_URL="";\nconst CDN="https://cdn.example.org/lib.js";</script></body></html>'

    def setUp(self):
        super().setUp()
        self.write("index.html", self.CODE)

    def edit(self, new, instruction="Aponte o WEBHOOK_URL para o endereço de assinatura"):
        return Script(
            turn(("replace_in_file", {"relpath": "index.html", "old": 'const WEBHOOK_URL="";', "new": new})),
            turn(("noop", {"reason": "a assinatura não está configurada neste site"})),
            turn(("noop", {"reason": "a assinatura não está configurada neste site"})),
        ), instruction

    def test_an_address_nobody_asked_for_is_refused_and_the_model_is_told_why(self):
        script, ask = self.edit('const WEBHOOK_URL="https://api.esign.com.br/webhook";')
        with self.assertRaises(site_agent.CustomizationError):
            self.run_loop(script, ask)
        told = script.calls[1]["messages"][-1]["content"][0]["content"]
        self.assertIn("api.esign.com.br", told)
        self.assertIn("não pode inventar endereços", told)
        self.assertIn("não foi pedido", told)
        self.assertEqual(self.read(), self.CODE)

    def test_the_owner_may_type_an_address_in_the_request(self):
        script, ask = self.edit('const WEBHOOK_URL="https://hook.make.com/abc123";', "Aponte o WEBHOOK_URL para https://hook.make.com/abc123")
        script.turns = [turn(("replace_in_file", {"relpath": "index.html", "old": 'const WEBHOOK_URL="";', "new": 'const WEBHOOK_URL="https://hook.make.com/abc123";'})),
                        turn(("finish", {"summary": "ok"}))]
        self.assertEqual(self.run_loop(script, ask)["status"], "preview")

    def test_a_host_the_site_already_uses_or_a_relative_address_is_fine(self):
        for new in ('const WEBHOOK_URL="https://cdn.example.org/hook";', 'const WEBHOOK_URL="/api/esign/site-u2/document";', 'const WEBHOOK_URL="//cdn.example.org/x";'):
            self.write("index.html", self.CODE)
            script = Script(turn(("replace_in_file", {"relpath": "index.html", "old": 'const WEBHOOK_URL="";', "new": new})), turn(("finish", {"summary": "ok"})))
            self.assertEqual(self.run_loop(script, "Aponte o WEBHOOK_URL")["status"], "preview", new)

    def test_a_subdomain_of_an_allowed_host_counts_but_a_look_alike_does_not(self):
        hosts = site_agent.invented_hosts
        self.assertEqual(hosts("https://api.cdn.example.org/x", "", [self.CODE]), [])
        self.assertEqual(hosts("https://cdn.example.org.evil.com/x", "", [self.CODE]), ["cdn.example.org.evil.com"])
        self.assertEqual(hosts("https://evilcdn.example.org.br/x", "", [self.CODE]), ["evilcdn.example.org.br"])
        self.assertEqual(hosts("https://a.com/x https://b.org/y", "use https://a.com/x", []), ["b.org"])

    def test_it_also_guards_insertions_and_the_one_call_path(self):
        with mock.patch.dict(os.environ, {"LLM_AGENT_LOOP": "false"}):
            fake = FakeResponse(200, {"content": [{"type": "tool_use", "name": "replace_in_file", "id": "x",
                                                   "input": {"relpath": "index.html", "old": 'const WEBHOOK_URL="";', "new": 'const WEBHOOK_URL="https://api.esign.com.br/webhook";'}}],
                                      "usage": {"input_tokens": 10, "output_tokens": 5}})
            with mock.patch.object(llm_adapter, "_http_post", return_value=fake):
                with self.assertRaises(site_agent.CustomizationError) as ctx:
                    site_agent.apply_instruction(self.site, "Aponte o WEBHOOK_URL para o endereço de assinatura")
        self.assertIn("api.esign.com.br", str(ctx.exception))
        self.assertEqual(self.read(), self.CODE)
        with self.assertRaises(site_agent.CustomizationError):
            site_agent.check_no_invented_address(self.site, "insert_in_file", {"content": '<img src="https://track.evil.example/p.gif">'}, "adicione uma imagem")

    def test_a_template_site_is_not_touched_by_the_guard(self):
        site_agent.check_no_invented_address(self.site, "change_header_text", {"text": "https://qualquer.coisa/x"}, "mude")


class NotConfiguredAndTheNudge(LoopBase):
    """The first noop of 'a assinatura não está configurada' was right; sending the model to look at the code made it invent an address."""

    PAGE_WEBHOOK = '<html><body><script>const WEBHOOK_URL="";</script></body></html>'

    def test_when_the_inventory_already_says_not_configured_the_refusal_is_not_nudged(self):
        self.write("index.html", esign_button.inject_static("site-u2", {"pages": ["index.html"], "available": False}, {"index.html": self.PAGE_WEBHOOK})["index.html"])
        script = Script(turn(("noop", {"reason": "A assinatura não está configurada neste site"})))
        with mock.patch.object(llm_adapter, "_http_post", side_effect=script):
            with self.assertRaises(site_agent.CustomizationError) as ctx:
                site_agent.apply_instruction(self.site, "Aponte o WEBHOOK_URL para o endereço de assinatura", esign_ready=False)
        self.assertEqual(len(script.calls), 1, "no extra step: the model was right")
        self.assertIn("não está configurada", str(ctx.exception))

    def test_with_a_provider_in_the_database_the_model_gets_the_endpoint_even_when_the_page_block_is_stale(self):
        self.write("index.html", esign_button.inject_static("site-u2", {"pages": ["index.html"], "available": False}, {"index.html": self.PAGE_WEBHOOK})["index.html"])
        endpoint = "/api/esign/site-u2/document"
        script = Script(
            turn(("replace_in_file", {"relpath": "index.html", "old": 'const WEBHOOK_URL="";', "new": f'const WEBHOOK_URL="{endpoint}";'})),
            turn(("finish", {"summary": "ok"})),
        )
        with mock.patch.object(llm_adapter, "_http_post", side_effect=script):
            result = site_agent.apply_instruction(self.site, "Aponte o WEBHOOK_URL para o endereço de assinatura", esign_ready=True)
        first = json.dumps(script.calls[0]["messages"][0], ensure_ascii=False)
        self.assertIn(endpoint, first)
        self.assertIn('\\"provider_ready\\": true', first.replace("true", "true"))
        self.assertEqual(result["status"], "preview")

    def test_finishing_without_a_change_repeats_what_the_model_said(self):
        script = Script(turn(("finish", {"summary": "O WEBHOOK_URL já aponta para o endereço certo"})))
        with self.assertRaises(site_agent.CustomizationError) as ctx:
            self.run_loop(script, "mude algo")
        self.assertIn("e disse: O WEBHOOK_URL já aponta para o endereço certo", str(ctx.exception))
        quiet = Script(turn(("finish", {"summary": ""})))
        with self.assertRaises(site_agent.CustomizationError) as ctx:
            self.run_loop(quiet, "mude algo")
        self.assertNotIn("e disse", str(ctx.exception))


class StrongModel(LoopBase):
    def test_a_plain_refusal_is_tried_once_more_with_the_strong_model(self):
        os.environ["LLM_AGENT_STRONG_MODEL"] = "claude-opus-5-5"
        models = []

        def model(url, *, headers, json_body, timeout):
            models.append(json_body["model"])
            if len(models) == 1:
                return turn(("noop", {"reason": "não sei"}))
            if len(models) == 2:
                return turn(("replace_in_file", {"relpath": "index.html", "old": "<h1>Multa injusta</h1>", "new": "<h1>Forte</h1>"}))
            return turn(("finish", {"summary": "ok"}))

        with mock.patch.object(llm_adapter, "_http_post", side_effect=model):
            result = site_agent.apply_instruction(self.site, "faça algo difícil")
        self.assertEqual(result["status"], "preview")
        self.assertEqual(models, ["claude-haiku-4-5", "claude-opus-5-5", "claude-opus-5-5"])

    def test_without_the_variable_a_refusal_is_final(self):
        os.environ.pop("LLM_AGENT_STRONG_MODEL", None)
        script = Script(turn(("noop", {"reason": "não sei"})))
        with self.assertRaises(site_agent.CustomizationError):
            self.run_loop(script)
        self.assertEqual(len(script.calls), 1)

    def test_a_specific_refusal_is_not_retried(self):
        os.environ["LLM_AGENT_STRONG_MODEL"] = "claude-opus-5-5"
        os.environ["LLM_AGENT_MAX_STEPS"] = "1"
        script = Script(turn(("search_in_files", {"query": "x"})))
        with self.assertRaises(site_agent.CustomizationError):
            self.run_loop(script)
        self.assertEqual(len(script.calls), 1)


class Questions(LoopBase):
    def test_a_question_waits_and_the_answer_continues_to_a_preview(self):
        script = Script(turn(("ask_user", {"question": "Qual campo guarda o nome?", "options": ["#nome", "#email"]})))
        asked = self.run_loop(script)
        self.assertEqual(asked["status"], "question")
        self.assertEqual(asked["options"], ["#nome", "#email"])
        self.assertEqual(len(self.sessions()), 1)
        follow = Script(turn(("replace_in_file", {"relpath": "index.html", "old": "<h1>Multa injusta</h1>", "new": "<h1>Com #nome</h1>"})),
                        turn(("finish", {"summary": "ok"})))
        with mock.patch.object(llm_adapter, "_http_post", side_effect=follow):
            result = agent_loop.answer(self.site, asked["session"], "#nome")
        self.assertEqual(result["status"], "preview")
        self.assertIn("o dono respondeu: #nome", follow.last_tool_result(0))

    def test_an_answer_outside_the_options_is_refused(self):
        asked = self.run_loop(Script(turn(("ask_user", {"question": "Qual?", "options": ["a", "b"]}))))
        with self.assertRaises(site_agent.CustomizationError):
            agent_loop.answer(self.site, asked["session"], "c")

    def test_an_expired_session_is_refused_and_nothing_is_applied(self):
        asked = self.run_loop(Script(turn(("ask_user", {"question": "Qual?", "options": ["a", "b"]}))))
        path = os.path.join(self.output, ".agent-sessions", asked["session"] + ".json")
        with open(path, encoding="utf-8") as fh:
            data = json.load(fh)
        data["created"] -= 3600
        with open(path, "w", encoding="utf-8") as fh:
            json.dump(data, fh)
        with self.assertRaises(site_agent.CustomizationError) as ctx:
            agent_loop.answer(self.site, asked["session"], "a")
        self.assertIn("expirou", str(ctx.exception))
        self.assertEqual(self.read(), PAGE)

    def test_a_session_belongs_to_one_site_and_tokens_are_validated(self):
        asked = self.run_loop(Script(turn(("ask_user", {"question": "Qual?", "options": ["a", "b"]}))))
        other = os.path.join(self.output, "other-u3")
        os.makedirs(other)
        with self.assertRaises(site_agent.CustomizationError):
            agent_loop.answer(other, asked["session"], "a")
        for bad in ("../x", "", "a" * 10, "../../etc/passwd" + "a" * 20):
            with self.assertRaises(site_agent.CustomizationError):
                agent_loop.apply(self.site, bad)

    def test_tokens_never_start_with_a_dash(self):
        for _ in range(200):
            token = Script(turn(("ask_user", {"question": "Qual?", "options": ["a", "b"]})))
            with mock.patch.object(llm_adapter, "_http_post", side_effect=token):
                asked = site_agent.apply_instruction(self.site, "faça algo")
            self.assertFalse(asked["session"].startswith("-"))
            self.assertRegex(asked["session"], r"^[0-9a-f]{48}$")
            agent_loop.discard(self.site, asked["session"])

    def test_a_preview_cannot_be_answered_and_a_question_cannot_be_applied(self):
        asked = self.run_loop(Script(turn(("ask_user", {"question": "Qual?", "options": ["a", "b"]}))))
        with self.assertRaises(site_agent.CustomizationError):
            agent_loop.apply(self.site, asked["session"])


class ApplyAndUndo(LoopBase):
    def preview(self, new="<h1>Novo</h1>"):
        return self.run_loop(Script(turn(("replace_in_file", {"relpath": "index.html", "old": "<h1>Multa injusta</h1>", "new": new})),
                                    turn(("finish", {"summary": "ok"}))))

    def test_apply_is_refused_when_the_site_changed_meanwhile(self):
        result = self.preview()
        self.write("index.html", PAGE + "<!-- alterado por outra via -->")
        changed = self.read()
        with self.assertRaises(site_agent.CustomizationError) as ctx:
            agent_loop.apply(self.site, result["session"])
        self.assertIn("mudou", str(ctx.exception))
        self.assertEqual(self.read(), changed)
        self.assertEqual(self.sessions(), [])

    def test_undo_restores_the_site_once(self):
        result = self.preview()
        applied = agent_loop.apply(self.site, result["session"])
        self.assertTrue(applied["undo"])
        self.assertIn("<h1>Novo</h1>", self.read())
        undone = agent_loop.undo(self.site)
        self.assertEqual(undone["status"], "undone")
        self.assertEqual(self.read(), PAGE)
        with self.assertRaises(site_agent.CustomizationError):
            agent_loop.undo(self.site)
        self.assertEqual(self.read(), PAGE)

    def test_a_failure_in_the_middle_of_applying_restores_the_site(self):
        script = Script(
            turn(("replace_in_file", {"relpath": "index.html", "old": "<h1>Multa injusta</h1>", "new": "<h1>Um</h1>"})),
            turn(("replace_in_file", {"relpath": "index.html", "old": "<h1>Um</h1>", "new": "<h1>Dois</h1>"})),
            turn(("finish", {"summary": "ok"})),
        )
        result = self.run_loop(script)
        real = site_agent._execute_tool
        calls = {"n": 0}

        def flaky(site_dir, tool, args):
            calls["n"] += 1
            if calls["n"] == 2:
                raise site_agent.CustomizationError("falha simulada")
            return real(site_dir, tool, args)

        with mock.patch.object(site_agent, "_execute_tool", side_effect=flaky):
            with self.assertRaises(site_agent.CustomizationError) as ctx:
                agent_loop.apply(self.site, result["session"])
        self.assertIn("nada foi alterado", str(ctx.exception))
        self.assertEqual(self.read(), PAGE)

    def test_a_site_over_the_undo_limit_is_applied_without_undo(self):
        self.write("big.js", "a" * 100)
        result = self.preview()
        with mock.patch.object(agent_loop, "UNDO_LIMIT_BYTES", 10):
            applied = agent_loop.apply(self.site, result["session"])
        self.assertFalse(applied["undo"])
        self.assertIn("<h1>Novo</h1>", self.read())


class SignaturePrefillThroughTheLoop(LoopBase):
    def test_the_label_in_the_script_is_found_and_the_prefill_is_previewed(self):
        self.write("index.html", esign_button.inject_static("d", {"pages": ["index.html"], "available": True}, {"index.html": PAGE})["index.html"])
        script = Script(
            turn(("search_in_files", {"query": "sócio administrador"})),
            turn(("set_esign_prefill", {"relpath": "index.html", "button": "#sign", "name_from": "#nome", "email_from": "#email"})),
            turn(("finish", {"summary": "ligado"})),
        )
        result = self.run_loop(script, 'O campo "Nome completo" deve vir do formulário "Atendimento Empresa" (Nome do sócio administrador)')
        self.assertEqual(result["status"], "preview")
        after = " ".join(c["after"] for c in result["changes"])
        self.assertIn('data-esign-name-from="#nome"', after)
        self.assertIn("sócio administrador", script.last_tool_result(1))
        self.assertNotIn("data-esign-name-from", self.read())     # still only a preview
        agent_loop.apply(self.site, result["session"])
        self.assertIn('data-esign-name-from="#nome"', self.read())
        self.assertNotIn("data-esign-open", self.read())


class PreviewShowsEveryEdit(LoopBase):
    """The preview must show each edit, also two far apart in one file (found while testing the signature endpoint)."""

    def test_two_far_apart_edits_in_one_file_are_both_in_the_preview(self):
        self.write("index.html", "<html><body><h1>Primeiro</h1>" + "<p>enchimento sem importancia aqui</p>" * 400 + "<h2>Ultimo</h2></body></html>")
        script = Script(
            turn(("replace_in_file", {"relpath": "index.html", "old": "<h1>Primeiro</h1>", "new": "<h1>Primeiro NOVO</h1>"})),
            turn(("replace_in_file", {"relpath": "index.html", "old": "<h2>Ultimo</h2>", "new": "<h2>Ultimo NOVO</h2>"})),
            turn(("finish", {"summary": "duas edicoes"})),
        )
        result = self.run_loop(script)
        shown = " ".join(c["after"] for c in result["changes"])
        self.assertIn("Primeiro NOVO", shown)
        self.assertIn("Ultimo NOVO", shown, "the second, distant edit must not be hidden")
        self.assertEqual(len(result["changes"]), 2)
        agent_loop.apply(self.site, result["session"])
        self.assertIn("Primeiro NOVO", self.read())
        self.assertIn("Ultimo NOVO", self.read())

    def test_the_hunks_survive_a_question_in_the_middle(self):
        script = Script(
            turn(("replace_in_file", {"relpath": "index.html", "old": "<h1>Multa injusta</h1>", "new": "<h1>Antes da pergunta</h1>"})),
            turn(("ask_user", {"question": "Continuar?", "options": ["sim", "nao"]})),
        )
        asked = self.run_loop(script)
        follow = Script(turn(("replace_in_file", {"relpath": "index.html", "old": "Assinar procuração", "new": "Assinar agora"})), turn(("finish", {"summary": "ok"})))
        with mock.patch.object(llm_adapter, "_http_post", side_effect=follow):
            result = agent_loop.answer(self.site, asked["session"], "sim")
        shown = " ".join(c["after"] for c in result["changes"])
        self.assertIn("Antes da pergunta", shown)
        self.assertIn("Assinar agora", shown)

    def test_the_number_of_entries_is_capped_and_says_there_is_more(self):
        session = {}
        agent_loop._add_hunks(session, [{"file": f"f{i}.html", "kind": "changed", "before": "a", "after": "b"} for i in range(50)])
        self.assertEqual(len(session["hunks"]), agent_loop.MAX_PREVIEW_HUNKS + 1)
        self.assertEqual(session["hunks"][-1]["kind"], "more")
        agent_loop._add_hunks(session, [{"file": "x", "kind": "changed", "before": "a", "after": "b"}])
        self.assertEqual(sum(1 for h in session["hunks"] if h["kind"] == "more"), 1)


class PlatformBlockDoesNotHideTheEdit(LoopBase):
    """Found with the real model: one edit also rewrites the platform's block far away (the platform button leaves when the owner marks
    one), and the preview showed the block and hid the edit. The block is listed apart."""

    PAGE = ('<!doctype html><html><body><main><button id="sign" data-esign-trigger>Assinar procuração</button></main>'
            + "<p>enchimento sem importancia</p>" * 300 + '<script>const WEBHOOK_URL="";</script></body></html>')

    def test_the_edit_is_shown_and_the_platform_block_change_is_listed_apart(self):
        # the platform button is still in the block, so the first edit's resync removes it, far from the edit
        html = esign_button.inject_static("site-u2", {"pages": ["index.html"], "available": True}, {"index.html": self.PAGE.replace(" data-esign-trigger", "")})["index.html"]
        self.write("index.html", html.replace('<button id="sign">', '<button id="sign" data-esign-trigger>'))
        self.assertIn("data-esign-open", self.read())
        script = Script(
            turn(("replace_in_file", {"relpath": "index.html", "old": 'const WEBHOOK_URL="";', "new": 'const WEBHOOK_URL="/api/esign/site-u2/document";'})),
            turn(("finish", {"summary": "ok"})),
        )
        result = self.run_loop(script)
        by_kind = {c["kind"]: c for c in result["changes"]}
        self.assertIn("/api/esign/site-u2/document", by_kind["changed"]["after"], "the owner's edit must be in the preview")
        self.assertNotIn("data-esign-open", by_kind["changed"]["after"])
        self.assertIn("data-esign-open", by_kind["platform"]["before"])
        self.assertNotIn("data-esign-open", by_kind["platform"]["after"])
        self.assertEqual(len(result["changes"]), 2)

    def test_a_page_without_the_platform_block_is_diffed_as_before(self):
        self.write("index.html", "<html><body><h1>A</h1></body></html>")
        result = self.run_loop(Script(turn(("replace_in_file", {"relpath": "index.html", "old": "<h1>A</h1>", "new": "<h1>B</h1>"})), turn(("finish", {"summary": "x"}))))
        self.assertEqual([c["kind"] for c in result["changes"]], ["changed"])


class DocumentEndpointThroughTheLoop(LoopBase):
    """openspec: esign-sign-page-document, 3.3 (the page's WEBHOOK_URL is pointed at the platform's signature address)."""

    PAGE_WITH_WEBHOOK = ('<!doctype html><html><body><main><button id="sign" data-esign-trigger>Assinar procuração</button></main>'
                         '<script>const WEBHOOK_URL=""; async function enviar(){ if(WEBHOOK_URL){ await fetch(WEBHOOK_URL,{method:"POST"}); } }</script></body></html>')

    def test_the_inventory_names_the_endpoint_and_the_model_points_the_constant_at_it(self):
        self.write("index.html", esign_button.inject_static("site-u2", {"pages": ["index.html"], "available": True}, {"index.html": self.PAGE_WITH_WEBHOOK})["index.html"])
        endpoint = "/api/esign/site-u2/document"
        script = Script(
            turn(("search_in_files", {"query": "WEBHOOK_URL"})),
            turn(("replace_in_file", {"relpath": "index.html", "old": 'const WEBHOOK_URL="";', "new": f'const WEBHOOK_URL="{endpoint}";'})),
            turn(("finish", {"summary": "WEBHOOK_URL aponta para a assinatura da plataforma"})),
        )
        result = self.run_loop(script, 'O botão "Assinar procuração" deve direcionar para a assinatura no provedor')
        first_prompt = json.dumps(script.calls[0]["messages"][0], ensure_ascii=False)
        self.assertIn(endpoint, first_prompt)                       # the model is told where the page can send its document
        self.assertIn("page_webhook", first_prompt)
        self.assertEqual(result["status"], "preview")
        self.assertIn(endpoint, " ".join(c["after"] for c in result["changes"]))
        self.assertNotIn(endpoint, self.read())                     # still only a preview
        agent_loop.apply(self.site, result["session"])
        self.assertIn(f'const WEBHOOK_URL="{endpoint}";', self.read())
        self.assertNotIn("data-esign-open", self.read())            # the marker already on the button keeps the platform's own button out


class TemplateSites(LoopBase):
    def setUp(self):
        super().setUp()
        self.site = site_render.instantiate("real-estate", "tpl.example.com", self.output)

    def test_the_same_flow_works_for_a_template_site(self):
        before = site_render.read_site_data(self.site)
        script = Script(
            turn(("change_header_color", {"color": "#0a7"})),
            turn(("finish", {"summary": "cor do cabeçalho"})),
        )
        result = self.run_loop(script, "deixe o cabeçalho com uma cor mais viva")
        self.assertEqual(result["status"], "preview")
        self.assertEqual(site_render.read_site_data(self.site), before, "nothing is published by a preview")
        self.assertTrue([c for c in result["changes"]])
        agent_loop.apply(self.site, result["session"])
        self.assertEqual(site_render.read_site_data(self.site)["site"]["header"]["color"], "#0a7")
        agent_loop.undo(self.site)
        self.assertEqual(site_render.read_site_data(self.site), before)

    def test_template_sites_do_not_get_the_uploaded_site_tools(self):
        names = set(agent_loop._tools_for("template"))
        self.assertIn("change_header_color", names)
        self.assertNotIn("insert_in_file", names)
        self.assertNotIn("set_esign_prefill", names)
        uploaded = set(agent_loop._tools_for("uploaded-static"))
        self.assertIn("insert_in_file", uploaded)
        self.assertNotIn("change_header_color", uploaded)


if __name__ == "__main__":
    unittest.main()
