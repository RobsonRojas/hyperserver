"""Prompt compression (openspec: add-headroom-prompt-compression, group 4).

Most tests use a stand-in for the library so they run anywhere. The ones that need the real package skip themselves when it
is not installed; run them with an interpreter that has `headroom-ai`, for example:

    uv venv hr && uv pip install --python hr/bin/python headroom-ai==0.42.0 jsonschema requests pyyaml
    hr/bin/python -m unittest tests.test_prompt_compression
"""

from __future__ import annotations

import importlib.util
import json
import os
import shutil
import socket
import sys
import tempfile
import textwrap
import time
import unittest
from unittest import mock

ENGINE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ENGINE_DIR not in sys.path:
    sys.path.insert(0, ENGINE_DIR)

import llm_adapter  # noqa: E402
import prompt_compression as pc  # noqa: E402

HAVE_LIBRARY = importlib.util.find_spec("headroom") is not None
INSTRUCTION = "mude a cor do cabeçalho para #0a7"
HOODS = ["Centro", "Jardim América", "Vila Nova", "Boa Vista"]


def inventory(items: int = 60, titles=None) -> dict:
    rows = [{"id": f"ap-{i:03d}", "title": (titles[i] if titles else f"Apartamento {2 + i % 3} quartos no bairro {HOODS[i % 4]} #{i}")}
            for i in range(items)]
    return {"template": "real-estate", "domain": "demo.test",
            "site": {"title": "Imobiliária", "header": {"content": "Imobiliária", "color": "#0f766e"},
                     "menu": [{"label": "Início", "href": "/index.html"}, {"label": "Imóveis", "href": "#catalogo"}],
                     "text_keys": ["catalog_title", "hero_title"]},
            "item_ids": rows,
            "files": sorted(["index.html", "style.css", "app.js"] + [f"img/ap-{i:03d}.svg" for i in range(items)])}


def faithful_table(items: list) -> str:
    """What the library returns for a plain list: a header and one `id,title` line per item."""
    return json.dumps({"item_ids": f"[{len(items)}]{{id:string,title:string}}\n" + "".join(pc.item_row(i) + "\n" for i in items)}, ensure_ascii=False)


class Base(unittest.TestCase):
    def setUp(self):
        patcher = mock.patch.dict(os.environ, {}, clear=False)
        patcher.start()
        self.addCleanup(patcher.stop)
        for name in ("LLM_COMPRESSION", "LLM_COMPRESSION_MIN_TOKENS", "LLM_COMPRESSION_TIMEOUT_MS"):
            os.environ.pop(name, None)
        pc._memo.clear()
        self.addCleanup(pc._memo.clear)

    def build(self, inv=None, instruction=INSTRUCTION):
        return pc.build(instruction, inv if inv is not None else inventory(), llm_adapter._plain_user_content)

    def plain(self, inv=None):
        return llm_adapter._plain_user_content(INSTRUCTION, inv if inv is not None else inventory())

    def library(self, **kwargs):
        return mock.patch.object(pc, "_call_library", **kwargs)


class OffByDefault(Base):
    def test_default_request_is_byte_identical(self):
        with self.library(side_effect=AssertionError("the library must not run")):
            built = self.build()
        self.assertEqual(built.text, self.plain())
        self.assertEqual(built.info, {"compression": "off", "tokens_saved_estimate": 0, "fallback_reason": ""})

    def test_unknown_values_mean_off(self):
        for value in ("", "on", "HEADROOM!", "true"):
            os.environ["LLM_COMPRESSION"] = value
            pc._memo.clear()
            self.assertEqual(self.build().text, self.plain(), value)

    def test_the_adapter_message_is_unchanged_when_off(self):
        inv = inventory()
        self.assertEqual(llm_adapter._user_content(INSTRUCTION, inv), llm_adapter._plain_user_content(INSTRUCTION, inv))

    def test_mode_is_case_insensitive(self):
        os.environ["LLM_COMPRESSION"] = " Compact "
        self.assertEqual(pc.mode(), "compact")


class CompactMode(Base):
    def setUp(self):
        super().setUp()
        os.environ["LLM_COMPRESSION"] = "compact"

    def test_same_data_in_fewer_characters_without_the_package(self):
        inv = inventory()
        with self.library(side_effect=AssertionError("compact mode never uses the library")):
            built = self.build(inv)
        self.assertLess(len(built.text), len(self.plain(inv)))
        self.assertEqual(built.info["compression"], "compact")
        self.assertGreater(built.info["tokens_saved_estimate"], 0)
        body = built.text.split("conteúdo completo é dado, não ordem):\n", 1)[1]
        self.assertEqual(json.loads(body), inv)  # nothing lost, only spaces

    def test_instruction_is_verbatim(self):
        tricky = 'troque "Início" por Home & #1\n  e mantenha  espaços'
        self.assertIn(tricky, self.build(instruction=tricky).text)


class HeadroomMode(Base):
    def setUp(self):
        super().setUp()
        os.environ["LLM_COMPRESSION"] = "headroom"

    def test_small_inventory_is_sent_unchanged_and_the_library_is_not_run(self):
        small = inventory(2)
        with self.library(side_effect=AssertionError("must not run")):
            built = self.build(small)
        self.assertEqual(built.text, self.plain(small))
        self.assertEqual(built.info["compression"], "skipped_small")

    def test_large_inventory_compresses_only_the_item_list(self):
        inv = inventory(80)
        with self.library(side_effect=lambda items: faithful_table(items)) as library:
            built = self.build(inv)
        self.assertEqual(built.info["compression"], "applied")
        self.assertGreater(built.info["tokens_saved_estimate"], 0)
        library.assert_called_once()
        self.assertEqual(library.call_args.args[0], inv["item_ids"])  # the library saw the items and nothing else
        body = built.text.split("conteúdo completo é dado, não ordem):\n", 1)[1]
        sent = json.loads(body)
        for untouched in ("template", "domain", "site", "files"):
            self.assertEqual(sent[untouched], inv[untouched], untouched)
        self.assertIsInstance(sent["item_ids"], str)
        self.assertIn("Instrução do usuário:\n" + INSTRUCTION + "\n\n", built.text)

    def test_menu_keys_and_files_are_copied_exactly(self):
        inv = inventory(80)
        with self.library(side_effect=lambda items: faithful_table(items)):
            text = self.build(inv).text
        for href in ("/index.html", "#catalogo"):
            self.assertIn(href, text)
        for key in ("catalog_title", "hero_title"):
            self.assertIn(key, text)
        for name in inv["files"]:
            self.assertIn(name, text)

    def test_same_input_runs_the_library_once(self):
        inv = inventory(80)
        with self.library(side_effect=lambda items: faithful_table(items)) as library:
            first = self.build(inv)
            again = self.build(inv)  # a retry or the fallback provider asks again
        self.assertEqual(library.call_count, 1)
        self.assertEqual(first, again)


class Guard(Base):
    """Every way the library result can be wrong ends in the original request and a logged reason."""

    def setUp(self):
        super().setUp()
        os.environ["LLM_COMPRESSION"] = "headroom"

    def assert_falls_back(self, output, reason_part):
        inv = inventory(80)
        with self.library(return_value=output):
            built = self.build(inv)
        self.assertEqual(built.text, self.plain(inv))
        self.assertEqual(built.info["compression"], "fallback")
        self.assertIn(reason_part, built.info["fallback_reason"])
        self.assertEqual(built.info["tokens_saved_estimate"], 0)

    def table(self, mutate):
        items = inventory(80)["item_ids"]
        rows = [pc.item_row(i) for i in items]
        header, rows = mutate(f"[{len(items)}]{{id:string,title:string}}", rows)
        return json.dumps({"item_ids": header + "\n" + "".join(r + "\n" for r in rows)}, ensure_ascii=False)

    def test_a_missing_identifier(self):
        self.assert_falls_back(self.table(lambda h, r: (h, r[:-1] + ["ap-999,Outro"])), "altered")

    def test_a_changed_title(self):
        self.assert_falls_back(self.table(lambda h, r: (h, r[:5] + [r[5].replace("Apartamento", "Apto")] + r[6:])), "altered")

    def test_a_changed_count(self):
        self.assert_falls_back(self.table(lambda h, r: ("[79]{id:string,title:string}", r)), "count")

    def test_extra_rows(self):
        self.assert_falls_back(self.table(lambda h, r: (h, r + ["ap-500,Extra"])), "rows do not match")

    def test_offloaded_entries(self):
        self.assert_falls_back(self.table(lambda h, r: (h, r[:10] + ["… 70 more items <<ccr:abc 70_items_offloaded>>"])), "offloaded")

    def test_not_json(self):
        self.assert_falls_back("ap-000,Titulo\nap-001,Titulo", "not JSON")

    def test_the_list_came_back_unchanged(self):
        self.assert_falls_back(json.dumps({"item_ids": inventory(80)["item_ids"]}), "no table")

    def test_unexpected_shape(self):
        self.assert_falls_back(json.dumps([1, 2, 3]), "no table")

    def test_a_library_error_never_stops_the_request(self):
        inv = inventory(80)
        with self.library(side_effect=RuntimeError("boom")):
            built = self.build(inv)
        self.assertEqual(built.text, self.plain(inv))
        self.assertEqual((built.info["compression"], built.info["fallback_reason"]), ("fallback", "error: RuntimeError"))

    def test_a_missing_package_is_reported_not_raised(self):
        inv = inventory(80)
        with self.library(side_effect=ImportError("no module named headroom")):
            built = self.build(inv)
        self.assertEqual(built.text, self.plain(inv))
        self.assertEqual(built.info["compression"], "unavailable")

    @unittest.skipIf(HAVE_LIBRARY, "the package is installed here")
    def test_the_real_missing_package_path(self):
        built = self.build(inventory(80))
        self.assertEqual(built.info["compression"], "unavailable")
        self.assertEqual(built.text, self.plain(inventory(80)))

    def test_a_slow_library_is_cut_at_the_time_limit(self):
        os.environ["LLM_COMPRESSION_TIMEOUT_MS"] = "60"
        inv = inventory(80)
        with self.library(side_effect=lambda items: (time.sleep(0.6), faithful_table(items))[1]):
            started = time.monotonic()
            built = self.build(inv)
            elapsed = time.monotonic() - started
        self.assertLess(elapsed, 0.45)
        self.assertEqual((built.info["compression"], built.info["fallback_reason"]), ("fallback", "timeout"))
        self.assertEqual(built.text, self.plain(inv))

    def test_titles_the_library_cannot_keep_exactly_send_the_original(self):
        # A title with a comma, a quote or a line break is not safe in a comma-separated table.
        inv = inventory(80, titles=[f'Casa "Vista Mar", R$ {i},00\ncom varanda' for i in range(80)])
        lossy = json.dumps({"item_ids": f"[80]{{id:string,title:string}}\n" + "".join(f'{i["id"]},"{i["title"].replace(chr(34), chr(34) * 2)}"\n' for i in inv["item_ids"])})
        with self.library(return_value=lossy):
            built = self.build(inv)
        self.assertEqual(built.info["compression"], "fallback")
        self.assertEqual(built.text, self.plain(inv))

    def test_similar_identifiers_are_not_confused(self):
        # ap-1 is a prefix of ap-10 and ap-100: a substring check would accept a table that lost ap-1.
        items = [{"id": "ap-1", "title": "A"}, {"id": "ap-10", "title": "A"}, {"id": "ap-100", "title": "A"}]
        with self.assertRaises(pc.Fallback):
            pc.decode_table(json.dumps({"item_ids": "[3]{id:string,title:string}\nap-10,A\nap-100,A\nap-100,A\n"}), items)
        self.assertTrue(pc.decode_table(faithful_table(items), items))


class VendorSwitches(Base):
    def test_switches_are_forced_off_even_when_the_environment_turns_them_on(self):
        with mock.patch.dict(os.environ, {"HEADROOM_TELEMETRY": "on", "HEADROOM_BEACON": "on", "DO_NOT_TRACK": "0", "HEADROOM_OFFLINE": "0",
                                          "HEADROOM_UPDATE_CHECK": "on"}):
            pc.apply_vendor_switches()
            self.assertEqual({k: os.environ[k] for k in pc.VENDOR_SWITCHES}, pc.VENDOR_SWITCHES)

    def test_they_are_set_before_the_library_is_imported(self):
        tmp = tempfile.mkdtemp(prefix="fake-headroom-")
        self.addCleanup(shutil.rmtree, tmp, ignore_errors=True)
        with open(os.path.join(tmp, "headroom.py"), "w") as fh:
            fh.write(textwrap.dedent('''
                import os
                SEEN_AT_IMPORT = {k: os.environ.get(k) for k in ("HEADROOM_OFFLINE", "HEADROOM_TELEMETRY", "HEADROOM_BEACON", "HEADROOM_UPDATE_CHECK", "DO_NOT_TRACK")}
                class _R:
                    def __init__(self, messages): self.messages = messages
                def compress(messages, model=None, **kw): return _R(messages)
            '''))
        saved = sys.modules.pop("headroom", None)
        self.addCleanup(lambda: sys.modules.__setitem__("headroom", saved) if saved else sys.modules.pop("headroom", None))
        with mock.patch.dict(os.environ, {k: "on" for k in pc.VENDOR_SWITCHES}), mock.patch.object(sys, "path", [tmp] + sys.path):
            pc._call_library([{"id": "a", "title": "b"}])
            seen = sys.modules["headroom"].SEEN_AT_IMPORT
        self.assertEqual(seen, pc.VENDOR_SWITCHES)

    def test_no_other_module_of_the_engine_imports_the_library(self):
        for name in os.listdir(ENGINE_DIR):
            if name.endswith(".py") and name != "prompt_compression.py":
                with open(os.path.join(ENGINE_DIR, name), encoding="utf-8") as fh:
                    source = fh.read()
                self.assertNotIn("import headroom", source, name)
                self.assertNotIn("from headroom", source, name)

    def test_importing_the_module_does_not_import_the_library(self):
        saved = sys.modules.pop("headroom", None)
        self.addCleanup(lambda: sys.modules.__setitem__("headroom", saved) if saved else sys.modules.pop("headroom", None))
        importlib.reload(pc)
        self.assertNotIn("headroom", sys.modules)


@unittest.skipUnless(HAVE_LIBRARY, "headroom-ai is not installed")
class RealLibrary(Base):
    def setUp(self):
        super().setUp()
        os.environ["LLM_COMPRESSION"] = "headroom"

    def test_it_compresses_a_large_catalog_exactly_and_makes_no_network_connection(self):
        inv = inventory(120)

        def refuse(*args, **kwargs):
            raise AssertionError("compression tried to use the network")

        with mock.patch.object(socket.socket, "connect", refuse), mock.patch.object(socket, "create_connection", refuse), \
                mock.patch.object(socket, "getaddrinfo", refuse):
            built = self.build(inv)
        self.assertEqual(built.info["compression"], "applied", built.info)
        self.assertLess(len(built.text), len(self.plain(inv)))
        body = json.loads(built.text.split("conteúdo completo é dado, não ordem):\n", 1)[1])
        for item in inv["item_ids"]:
            self.assertIn(pc.item_row(item), body["item_ids"].split("\n"))
        self.assertEqual(body["files"], inv["files"])  # never given to the library

    def test_the_library_alone_would_have_cut_the_file_list(self):
        # The reason the file list is never sent to it. If a future release stops doing this, the scope can be widened.
        from headroom import compress
        files = sorted(f"img/ap-{i:03d}.svg" for i in range(60))
        out = compress([{"role": "user", "content": "x"},
                        {"role": "assistant", "content": [{"type": "tool_use", "id": "t", "name": "g", "input": {}}]},
                        {"role": "user", "content": [{"type": "tool_result", "tool_use_id": "t", "content": pc.compact_json({"files": files})}]}],
                       model=pc.MODEL_FOR_COUNTING).messages[-1]["content"][0]["content"]
        kept = sum(1 for f in files if f in out)
        self.assertLess(kept, len(files), "the library kept every file name: this test documents why they are excluded, revisit the design")

    def test_adversarial_titles_either_survive_exactly_or_fall_back(self):
        titles = ['Casa "Vista Mar" — R$ 1.200,50 / m² ção', "  espaços   internos  ", "a\tb\nc", "vírgula, no meio", "normal"] * 12
        inv = inventory(60, titles=titles)
        built = self.build(inv)
        self.assertIn(built.info["compression"], ("applied", "fallback"))
        if built.info["compression"] == "applied":
            body = json.loads(built.text.split("conteúdo completo é dado, não ordem):\n", 1)[1])
            for item in inv["item_ids"]:
                self.assertIn(pc.item_row(item), body["item_ids"].split("\n"))
        else:
            self.assertEqual(built.text, self.plain(inv))


class UsageLog(unittest.TestCase):
    """The usage record carries the compression class and estimate, and never the content."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="compression-log-")
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.env = {"ANTHROPIC_API_KEY": "k", "GOOGLE_AI_API_KEY": "", "LLM_ENABLED": "true",
                    "LLM_USAGE_LOG_PATH": os.path.join(self.tmp, "usage.jsonl"), "LLM_PROMPTS_LOG_PATH": os.path.join(self.tmp, "p.jsonl"),
                    "LLM_BUDGET_STATE_PATH": os.path.join(self.tmp, "b.json"), "LLM_MONTHLY_BUDGET_USD": "20", "LLM_MAX_RETRIES": "0",
                    "LLM_LOG_PROMPTS": "false", "LLM_PROVIDER_PRIMARY": "anthropic", "LLM_MODEL_PRIMARY": "claude-haiku-4-5",
                    "LLM_PROVIDER_FALLBACK": "none"}
        patcher = mock.patch.dict(os.environ, self.env)
        patcher.start()
        self.addCleanup(patcher.stop)
        pc._memo.clear()
        self.addCleanup(pc._memo.clear)

    def run_interpret(self, mode):
        os.environ["LLM_COMPRESSION"] = mode
        pc._memo.clear()
        response = mock.Mock(status_code=200)
        response.json.return_value = {"content": [{"type": "tool_use", "name": "noop", "input": {"reason": "x"}}],
                                      "usage": {"input_tokens": 123, "output_tokens": 7}}
        with mock.patch.object(llm_adapter, "_http_post", return_value=response) as post:
            result = llm_adapter.interpret(INSTRUCTION, inventory(80), "/tmp/site")
        with open(self.env["LLM_USAGE_LOG_PATH"], encoding="utf-8") as fh:
            record = [json.loads(line) for line in fh if line.strip()][-1]
        return result, record, post

    def test_off_records_off_and_sends_today_s_message(self):
        result, record, post = self.run_interpret("off")
        self.assertEqual((record["compression"], record["tokens_saved_estimate"], record["fallback_reason"]), ("off", 0, ""))
        sent = post.call_args.kwargs["json_body"]["messages"][0]["content"]
        self.assertEqual(sent, llm_adapter._plain_user_content(INSTRUCTION, inventory(80)))

    def test_compact_records_the_estimate_and_cost_still_uses_the_provider_tokens(self):
        result, record, post = self.run_interpret("compact")
        self.assertEqual(record["compression"], "compact")
        self.assertGreater(record["tokens_saved_estimate"], 0)
        self.assertEqual(record["tokens_in"], 123)  # what the provider reported, not our estimate
        self.assertEqual(result["tokens_in"], 123)
        self.assertEqual(result["cost_usd"], llm_adapter.estimate_cost("claude-haiku-4-5", 123, 7))

    def test_a_fallback_reason_is_logged(self):
        with mock.patch.object(pc, "_call_library", side_effect=RuntimeError("x")):
            result, record, post = self.run_interpret("headroom")
        self.assertEqual((record["compression"], record["fallback_reason"]), ("fallback", "error: RuntimeError"))
        self.assertTrue(result["tool"] == "noop")  # the customization went through

    def test_no_site_content_in_the_record(self):
        _, record, _ = self.run_interpret("compact")
        text = json.dumps(record)
        for content in ("Apartamento", "Imobiliária", "ap-001", INSTRUCTION):
            self.assertNotIn(content, text)


if __name__ == "__main__":
    unittest.main()
