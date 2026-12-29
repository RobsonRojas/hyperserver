"""Unit tests for the LLM adapter and its integration with the site agent.

Run with:  python3 -m unittest discover -s tests -v

All tests are offline: provider HTTP is mocked at ``llm_adapter._http_post``
and the agent integration tests mock ``llm_adapter.interpret``. See
openspec/changes/add-llm-customizer (tasks group 4).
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

import jsonschema  # noqa: E402

import llm_adapter  # noqa: E402
import site_agent  # noqa: E402
import site_render  # noqa: E402


class FakeResponse:
    def __init__(self, status_code: int, payload: dict):
        self.status_code = status_code
        self._payload = payload

    def json(self) -> dict:
        return self._payload


def anthropic_tool_use(name: str, args: dict, tin=100, tout=40) -> FakeResponse:
    return FakeResponse(200, {
        "content": [{"type": "tool_use", "name": name, "input": args}],
        "usage": {"input_tokens": tin, "output_tokens": tout},
    })


def gemini_function_call(name: str, args: dict, tin=90, tout=35) -> FakeResponse:
    return FakeResponse(200, {
        "candidates": [{"content": {"parts": [{"functionCall": {"name": name, "args": args}}]}}],
        "usageMetadata": {"promptTokenCount": tin, "candidatesTokenCount": tout},
    })


class EnvBase(unittest.TestCase):
    """Isolates env-driven state (keys, budget, logs) per test."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="llm-adapter-test-")
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.env = {
            "ANTHROPIC_API_KEY": "test-anthropic-key",
            "GOOGLE_AI_API_KEY": "test-google-key",
            "LLM_ENABLED": "true",
            "LLM_USAGE_LOG_PATH": os.path.join(self.tmp, "llm_usage.jsonl"),
            "LLM_PROMPTS_LOG_PATH": os.path.join(self.tmp, "llm_prompts.jsonl"),
            "LLM_BUDGET_STATE_PATH": os.path.join(self.tmp, "budget.json"),
            "LLM_MONTHLY_BUDGET_USD": "20",
            "LLM_TIMEOUT_SECONDS": "5",
            "LLM_MAX_RETRIES": "1",
            "LLM_LOG_PROMPTS": "false",
            "LLM_PROVIDER_PRIMARY": "anthropic",
            "LLM_MODEL_PRIMARY": "claude-haiku-4-5",
            "LLM_PROVIDER_FALLBACK": "google",
            "LLM_MODEL_FALLBACK": "gemini-3.1-flash",
            "LLM_AGENT_LOOP": "false",   # these tests are about the one-call path (the loop has its own tests)
        }
        patcher = mock.patch.dict(os.environ, self.env)
        patcher.start()
        self.addCleanup(patcher.stop)

    def usage_records(self):
        path = self.env["LLM_USAGE_LOG_PATH"]
        if not os.path.isfile(path):
            return []
        with open(path, encoding="utf-8") as fh:
            return [json.loads(line) for line in fh if line.strip()]


class TestToolCatalog(EnvBase):
    def test_catalog_is_closed_and_valid(self):
        self.assertEqual(
            set(llm_adapter.TOOL_SPECS),
            {
                "change_header_color", "change_header_text", "set_text", "update_item",
                "add_menu_entry", "remove_menu_entry", "replace_in_file", "insert_in_file", "set_esign_prefill", "noop",
                "set_esign_binding", "set_esign_attachment", "set_esign_send", "set_document_reading",
            },
        )

    def test_anthropic_tool_translation(self):
        tools = [
            {"name": n, "description": s["description"], "input_schema": s["schema"]}
            for n, s in llm_adapter.TOOL_SPECS.items()
        ]
        self.assertEqual(len(tools), len(llm_adapter.TOOL_SPECS))
        for tool in tools:
            self.assertIn("input_schema", tool)
            self.assertEqual(tool["input_schema"]["type"], "object")

    def test_gemini_tool_translation(self):
        decls = [
            {"name": n, "description": s["description"], "parameters": s["schema"]}
            for n, s in llm_adapter.TOOL_SPECS.items()
        ]
        self.assertEqual(len(decls), len(llm_adapter.TOOL_SPECS))
        for decl in decls:
            self.assertIn("parameters", decl)


class TestInventory(EnvBase):
    def setUp(self):
        super().setUp()
        self.site_dir = site_render.instantiate(
            "real-estate", "inv.example.com", self.tmp
        )

    def test_inventory_is_minimal(self):
        inv = llm_adapter.build_inventory(self.site_dir)
        self.assertEqual(inv["template"], "real-estate")
        self.assertEqual(inv["domain"], "inv.example.com")
        self.assertIn("menu", inv["site"])
        self.assertIn("hero_title", inv["site"]["text_keys"])
        # ids and titles only — bulk content must not leave the host
        serialized = json.dumps(inv)
        data = site_render.read_site_data(self.site_dir)
        for item in data["items"]:
            if item.get("description"):
                self.assertNotIn(item["description"], serialized)
        for entry in inv["item_ids"]:
            self.assertEqual(set(entry), {"id", "title"})

    def test_inventory_lists_files(self):
        inv = llm_adapter.build_inventory(self.site_dir)
        self.assertIn("index.html", inv["files"])
        self.assertIn("style.css", inv["files"])


class TestInterpret(EnvBase):
    def setUp(self):
        super().setUp()
        self.inventory = {"site": {}, "item_ids": [], "files": ["index.html"]}

    def test_anthropic_success(self):
        with mock.patch.object(
            llm_adapter, "_http_post",
            return_value=anthropic_tool_use("change_header_color", {"color": "#123456"}),
        ) as post:
            result = llm_adapter.interpret("mude a cor", self.inventory, "/tmp/s")
        self.assertEqual(result["tool"], "change_header_color")
        self.assertEqual(result["args"], {"color": "#123456"})
        self.assertEqual(result["role"], "primary")
        self.assertGreater(result["cost_usd"], 0)
        body = post.call_args.kwargs["json_body"]
        self.assertEqual(body["model"], "claude-haiku-4-5")
        record = self.usage_records()[-1]
        self.assertTrue(record["ok"])
        self.assertEqual(record["path"], "primary")
        self.assertEqual(record["tool"], "change_header_color")

    def test_fallback_to_gemini_on_primary_failure(self):
        responses = [FakeResponse(500, {}), FakeResponse(500, {}), gemini_function_call(
            "noop", {"reason": "instrução ambígua"}
        )]
        with mock.patch.object(llm_adapter, "_http_post", side_effect=responses):
            result = llm_adapter.interpret("algo ambíguo", self.inventory, "/tmp/s")
        self.assertEqual(result["role"], "fallback")
        self.assertEqual(result["provider"], "google")
        record = self.usage_records()[-1]
        self.assertEqual(record["path"], "fallback")
        self.assertEqual(record["provider"], "google")

    def test_all_providers_down_raises_unavailable(self):
        with mock.patch.object(llm_adapter, "_http_post", return_value=FakeResponse(503, {})):
            with self.assertRaises(llm_adapter.LLMUnavailable):
                llm_adapter.interpret("algo", self.inventory, "/tmp/s")
        # primary was attempted with retries before exhausting
        self.assertGreaterEqual(len(self.usage_records()), 2)
        self.assertFalse(any(r["ok"] for r in self.usage_records()))

    def reason_for(self, status=None, env=None):
        with mock.patch.dict(os.environ, env or {}):
            with mock.patch.object(llm_adapter, "_http_post", return_value=FakeResponse(status, {}) if status else None):
                with self.assertRaises(llm_adapter.LLMUnavailable) as ctx:
                    llm_adapter.interpret("algo", self.inventory, "/tmp/s")
        return ctx.exception.reason

    def test_unavailability_reason_is_classified(self):
        self.assertEqual(self.reason_for(401), "auth")
        self.assertEqual(self.reason_for(403), "auth")
        self.assertEqual(self.reason_for(404), "config")       # e.g. an unknown model id
        self.assertEqual(self.reason_for(429), "server")
        self.assertEqual(self.reason_for(503), "server")
        self.assertEqual(self.reason_for(env={"LLM_ENABLED": "false"}), "disabled")
        self.assertEqual(self.reason_for(env={"ANTHROPIC_API_KEY": "", "GOOGLE_AI_API_KEY": ""}), "no_key")
        llm_adapter._record_spend(25.0)
        self.assertEqual(self.reason_for(), "budget")

    def test_network_failure_reason_and_no_provider_text_in_reason(self):
        import requests
        with mock.patch("requests.post", side_effect=requests.ConnectionError("secret-host.internal refused")):
            with self.assertRaises(llm_adapter.LLMUnavailable) as ctx:
                llm_adapter.interpret("algo", self.inventory, "/tmp/s")
        self.assertEqual(ctx.exception.reason, "unreachable")

    def test_dotted_model_id_from_an_old_env_file_is_sent_dashed(self):
        # The Anthropic API answers 404 to "claude-haiku-4.5"; only the dashed id exists.
        with mock.patch.dict(os.environ, {"LLM_MODEL_PRIMARY": "claude-haiku-4.5"}):
            with mock.patch.object(llm_adapter, "_http_post",
                                   return_value=anthropic_tool_use("change_header_color", {"color": "#123456"})) as post:
                llm_adapter.interpret("mude a cor", self.inventory, "/tmp/s")
        self.assertEqual(post.call_args.kwargs["json_body"]["model"], "claude-haiku-4-5")

    def test_default_model_id_is_the_dashed_one(self):
        env = {k: v for k, v in os.environ.items() if k != "LLM_MODEL_PRIMARY"}
        with mock.patch.dict(os.environ, env, clear=True):
            self.assertEqual(llm_adapter._providers()[0]["model"], "claude-haiku-4-5")

    def test_unknown_tool_is_schema_rejected(self):
        with mock.patch.object(
            llm_adapter, "_http_post",
            return_value=anthropic_tool_use("delete_everything", {}),
        ):
            with self.assertRaises(llm_adapter.LLMInterpretError):
                llm_adapter.interpret("apague tudo", self.inventory, "/tmp/s")
        record = self.usage_records()[-1]
        self.assertTrue(record["schema_reject"])

    def test_invalid_arguments_are_schema_rejected(self):
        with mock.patch.object(
            llm_adapter, "_http_post",
            return_value=anthropic_tool_use("change_header_color", {"colour": "red"}),
        ):
            with self.assertRaises(llm_adapter.LLMInterpretError):
                llm_adapter.interpret("mude a cor", self.inventory, "/tmp/s")

    def test_disabled_switch_short_circuits(self):
        with mock.patch.dict(os.environ, {"LLM_ENABLED": "false"}):
            with mock.patch.object(llm_adapter, "_http_post") as post:
                with self.assertRaises(llm_adapter.LLMUnavailable):
                    llm_adapter.interpret("algo", self.inventory, "/tmp/s")
        post.assert_not_called()

    def test_missing_keys_short_circuit(self):
        with mock.patch.dict(os.environ, {"ANTHROPIC_API_KEY": "", "GOOGLE_AI_API_KEY": ""}):
            with mock.patch.object(llm_adapter, "_http_post") as post:
                with self.assertRaises(llm_adapter.LLMUnavailable):
                    llm_adapter.interpret("algo", self.inventory, "/tmp/s")
        post.assert_not_called()

    def test_budget_guard_disables_llm(self):
        llm_adapter._record_spend(25.0)  # over the 20.0 default budget
        with mock.patch.object(llm_adapter, "_http_post") as post:
            with self.assertRaises(llm_adapter.LLMUnavailable):
                llm_adapter.interpret("algo", self.inventory, "/tmp/s")
        post.assert_not_called()

    def test_budget_state_resets_monthly(self):
        llm_adapter._record_spend(25.0)
        with open(self.env["LLM_BUDGET_STATE_PATH"], encoding="utf-8") as fh:
            state = json.load(fh)
        state["month"] = "2000-01"
        with open(self.env["LLM_BUDGET_STATE_PATH"], "w", encoding="utf-8") as fh:
            json.dump(state, fh)
        over, _ = llm_adapter.budget_exceeded()
        self.assertFalse(over)

    def test_prompts_not_logged_by_default(self):
        with mock.patch.object(
            llm_adapter, "_http_post",
            return_value=anthropic_tool_use("noop", {"reason": "x"}),
        ):
            llm_adapter.interpret("algo", self.inventory, "/tmp/s")
        self.assertFalse(os.path.isfile(self.env["LLM_PROMPTS_LOG_PATH"]))

    def test_prompts_logged_when_enabled(self):
        with mock.patch.dict(os.environ, {"LLM_LOG_PROMPTS": "true"}):
            with mock.patch.object(
                llm_adapter, "_http_post",
                return_value=anthropic_tool_use("noop", {"reason": "x"}),
            ):
                llm_adapter.interpret("algo", self.inventory, "/tmp/s")
        self.assertTrue(os.path.isfile(self.env["LLM_PROMPTS_LOG_PATH"]))


class TestAgentIntegration(EnvBase):
    def setUp(self):
        super().setUp()
        self.site_dir = site_render.instantiate("real-estate", "agent.example.com", self.tmp)

    def test_menu_entry_added_via_llm_path(self):
        fake = {"tool": "add_menu_entry", "args": {"label": "Blog", "href": "/blog"}}
        with mock.patch.object(llm_adapter, "interpret", return_value=fake):
            result = site_agent.apply_instruction(
                self.site_dir, "adicione uma entrada de Blog no menu"
            )
        self.assertIn("entrada 'Blog' adicionada ao menu", result["summary"])
        menu = site_render.read_site_data(self.site_dir)["site"]["menu"]
        self.assertIn({"label": "Blog", "href": "/blog"}, menu)

    def test_noop_surfaces_friendly_error_and_changes_nothing(self):
        before = site_render.read_site_data(self.site_dir)
        fake = {"tool": "noop", "args": {"reason": "não sei qual imóvel mudar"}}
        with mock.patch.object(llm_adapter, "interpret", return_value=fake):
            with self.assertRaises(site_agent.CustomizationError) as ctx:
                site_agent.apply_instruction(self.site_dir, "mude o preço para algo menor")
        self.assertIn("não entendi", str(ctx.exception))
        self.assertEqual(site_render.read_site_data(self.site_dir), before)

    def test_llm_unavailable_keeps_deterministic_error(self):
        with mock.patch.object(
            llm_adapter, "interpret", side_effect=llm_adapter.LLMUnavailable("down")
        ):
            with self.assertRaises(site_agent.CustomizationError) as ctx:
                site_agent.apply_instruction(self.site_dir, "qualquer coisa estranha")
        self.assertIn("instruction not understood", str(ctx.exception))

    def test_agent_error_carries_the_unavailability_reason(self):
        for reason in ("auth", "server", "budget", "no_key"):
            with mock.patch.object(llm_adapter, "interpret", side_effect=llm_adapter.LLMUnavailable("detail with secret", reason)):
                with self.assertRaises(site_agent.CustomizationError) as ctx:
                    site_agent.apply_instruction(self.site_dir, "qualquer coisa estranha")
            self.assertEqual((ctx.exception.code, ctx.exception.reason), ("llm_unavailable", reason))
            self.assertNotIn("secret", str(ctx.exception))

    def test_disabled_llm_reports_the_disabled_reason(self):
        with mock.patch.dict(os.environ, {"LLM_ENABLED": "false"}):
            with self.assertRaises(site_agent.CustomizationError) as ctx:
                site_agent.apply_instruction(self.site_dir, "qualquer coisa estranha")
        self.assertEqual((ctx.exception.code, ctx.exception.reason), ("llm_unavailable", "disabled"))

    def test_disabled_llm_never_calls_interpret(self):
        with mock.patch.dict(os.environ, {"LLM_ENABLED": "false"}):
            with mock.patch.object(llm_adapter, "interpret") as interpret:
                with self.assertRaises(site_agent.CustomizationError):
                    site_agent.apply_instruction(self.site_dir, "qualquer coisa estranha")
        interpret.assert_not_called()

    def test_budget_exhausted_degrades_to_deterministic(self):
        llm_adapter._record_spend(25.0)
        with mock.patch.object(llm_adapter, "interpret", wraps=llm_adapter.interpret) as spy:
            with self.assertRaises(site_agent.CustomizationError):
                site_agent.apply_instruction(self.site_dir, "qualquer coisa estranha")
        spy.assert_called()  # interpret ran, then refused on budget

    def test_execute_tool_rejects_path_traversal(self):
        with self.assertRaises(site_agent.CustomizationError):
            site_agent._execute_tool(
                self.site_dir,
                "replace_in_file",
                {"relpath": "../../evil.txt", "old": "x", "new": "y"},
            )

    def test_execute_tool_rejects_unknown_item(self):
        with self.assertRaises(site_agent.CustomizationError):
            site_agent._execute_tool(
                self.site_dir, "update_item", {"item_id": "nao-existe", "fields": {"price": "1"}}
            )


class TestMenuMutations(EnvBase):
    def setUp(self):
        super().setUp()
        self.site_dir = site_render.instantiate("salon", "salao.example.com", self.tmp)

    def test_add_and_remove_menu_entry(self):
        site_agent.add_menu_entry(self.site_dir, "Contato", "/contato")
        menu = site_render.read_site_data(self.site_dir)["site"]["menu"]
        self.assertIn({"label": "Contato", "href": "/contato"}, menu)
        site_agent.remove_menu_entry(self.site_dir, "/contato")
        menu = site_render.read_site_data(self.site_dir)["site"]["menu"]
        self.assertNotIn({"label": "Contato", "href": "/contato"}, menu)

    def test_invalid_href_rejected(self):
        with self.assertRaises(site_agent.CustomizationError):
            site_agent.add_menu_entry(self.site_dir, "Evil", "javascript:alert(1)")
        with self.assertRaises(site_agent.CustomizationError):
            site_agent.add_menu_entry(self.site_dir, "Evil", "//evil.example.com")

    def test_remove_missing_entry_rejected(self):
        with self.assertRaises(site_agent.CustomizationError):
            site_agent.remove_menu_entry(self.site_dir, "/nao-existe")


class EsignTriggerRule(unittest.TestCase):
    def test_prompt_tells_the_ai_to_mark_the_owner_button_and_not_touch_the_platform_block(self):
        self.assertIn("data-esign-trigger", llm_adapter.SYSTEM_PROMPT)
        self.assertIn("data-esign-button", llm_adapter.SYSTEM_PROMPT)


if __name__ == "__main__":
    unittest.main()