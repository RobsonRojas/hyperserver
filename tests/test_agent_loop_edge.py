"""The agent loop through the real edge: routes, ownership, quota and the engine, with a fake Anthropic server
(openspec: ai-agent-loop, 4.1 and 4.3)."""

from __future__ import annotations

import json
import os
import shutil
import tempfile
import threading
import unittest
import uuid
from http.server import BaseHTTPRequestHandler, HTTPServer

from tests.test_plans import BINARY, OUTPUT, PlanTestBase, call

FAKE_PORT = int(os.environ.get("TEST_AGENT_FAKE_PORT", "18710"))
EDGE_PORT = int(os.environ.get("TEST_AGENT_EDGE_PORT", "18711"))


class FakeAnthropic(BaseHTTPRequestHandler):
    script: list = []
    seen: list = []

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers.get("Content-Length", "0"))))
        FakeAnthropic.seen.append(body)
        step = FakeAnthropic.script.pop(0) if FakeAnthropic.script else ("noop", {"reason": "sem mais respostas"})
        name, args = step
        payload = json.dumps({"content": [{"type": "tool_use", "id": "tu_" + uuid.uuid4().hex[:8], "name": name, "input": args}],
                              "usage": {"input_tokens": 200, "output_tokens": 50}}).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    def log_message(self, *args):
        pass


class AgentLoopEdge(PlanTestBase):
    port = EDGE_PORT

    @classmethod
    def setUpClass(cls):
        if not os.path.isfile(BINARY):
            raise unittest.SkipTest(f"edge_host binary not found at {BINARY}")
        cls.fake = HTTPServer(("127.0.0.1", FAKE_PORT), FakeAnthropic)
        threading.Thread(target=cls.fake.serve_forever, daemon=True).start()
        cls.state = tempfile.mkdtemp(prefix="agent-state-")
        cls.extra_env = {"LLM_ENABLED": "true", "ANTHROPIC_API_KEY": "test-key", "GOOGLE_AI_API_KEY": "", "LLM_AGENT_LOOP": "true",
                         "LLM_ANTHROPIC_BASE_URL": f"http://127.0.0.1:{FAKE_PORT}", "AGENT_STATE_DIR": cls.state,
                         "LLM_USAGE_LOG_PATH": os.path.join(cls.state, "usage.jsonl"), "LLM_BUDGET_STATE_PATH": os.path.join(cls.state, "budget.json"),
                         "LLM_MONTHLY_BUDGET_USD": "50"}
        super().setUpClass()
        cls.addClassCleanup(shutil.rmtree, cls.state, True)
        cls.addClassCleanup(cls.fake.shutdown)

    def setUp(self):
        FakeAnthropic.script = []
        FakeAnthropic.seen = []

    def uploaded(self, token, html):
        status, data = call("POST", "/api/sites/upload", {"name": "Loop " + uuid.uuid4().hex[:6], "files": [{"path": "index.html", "content": html}]},
                            token, port=self.port)
        self.assertEqual(status, 201, data)
        self.domains.append(data["site"]["domain"])
        return data["site"]["domain"]

    def agent(self, token, path, body):
        return call("POST", "/api/agent" + path, body, token, port=self.port)

    def page(self, domain):
        return call("GET", f"/site/{domain}/index.html", port=self.port)[1]

    def quota(self, user_id):
        """How many AI customizations the account used this cycle, read from the edge's own database."""
        import sqlite3
        conn = sqlite3.connect(os.path.join(self.workdir, "hosting_admin.sqlite"))
        try:
            row = conn.execute("SELECT COALESCE(SUM(value), 0) FROM usage_counters WHERE account_id = ? AND metric = 'ai_customizations'", (user_id,)).fetchone()
        finally:
            conn.close()
        return row[0]

    HTML = "<!doctype html><html><body><main><h1>Titulo antigo</h1></main><script>var rotulo = 'Nome do sócio';</script></body></html>"

    def test_1_preview_then_apply_publishes_once_and_counts_once(self):
        token, user_id = self.account()
        domain = self.uploaded(token, self.HTML)
        FakeAnthropic.script = [("search_in_files", {"query": "sócio"}),
                                ("replace_in_file", {"relpath": "index.html", "old": "<h1>Titulo antigo</h1>", "new": "<h1>Titulo novo</h1>"}),
                                ("finish", {"summary": "titulo trocado"})]
        before = self.quota(user_id)
        status, data = self.agent(token, "", {"domain": domain, "instruction": "deixe o titulo mais claro"})
        self.assertEqual(status, 200, data)
        result = data["result"]
        self.assertEqual(result["status"], "preview", result)
        self.assertIn("Titulo antigo", self.page(domain))                 # a preview publishes nothing
        self.assertIn("Titulo novo", result["changes"][0]["after"])
        self.assertEqual(self.quota(user_id), before)                      # and costs nothing
        status, data = self.agent(token, "/apply", {"domain": domain, "session": result["session"]})
        self.assertEqual(status, 200, data)
        self.assertEqual(data["result"]["status"], "applied")
        self.assertIn("Titulo novo", self.page(domain))
        self.assertEqual(self.quota(user_id), before + 1)
        status, data = self.agent(token, "/apply", {"domain": domain, "session": result["session"]})   # the session is spent
        self.assertEqual(status, 422, data)

    def test_2_undo_restores_the_page(self):
        token, _ = self.account()
        domain = self.uploaded(token, self.HTML)
        FakeAnthropic.script = [("replace_in_file", {"relpath": "index.html", "old": "<h1>Titulo antigo</h1>", "new": "<h1>Outro</h1>"}), ("finish", {"summary": "x"})]
        session = self.agent(token, "", {"domain": domain, "instruction": "mude o titulo"})[1]["result"]["session"]
        self.assertTrue(self.agent(token, "/apply", {"domain": domain, "session": session})[1]["result"]["undo"])
        status, data = self.agent(token, "/undo", {"domain": domain})
        self.assertEqual(status, 200, data)
        self.assertIn("Titulo antigo", self.page(domain))
        self.assertEqual(self.agent(token, "/undo", {"domain": domain})[0], 422)

    def test_3_question_answer_and_discard(self):
        token, _ = self.account()
        domain = self.uploaded(token, self.HTML)
        FakeAnthropic.script = [("ask_user", {"question": "Qual titulo?", "options": ["A", "B"]})]
        asked = self.agent(token, "", {"domain": domain, "instruction": "mude o titulo"})[1]["result"]
        self.assertEqual((asked["status"], asked["options"]), ("question", ["A", "B"]))
        FakeAnthropic.script = [("replace_in_file", {"relpath": "index.html", "old": "<h1>Titulo antigo</h1>", "new": "<h1>B</h1>"}), ("finish", {"summary": "x"})]
        status, data = self.agent(token, "/answer", {"domain": domain, "session": asked["session"], "answer": "B"})
        self.assertEqual(status, 200, data)
        self.assertEqual(data["result"]["status"], "preview")
        self.assertEqual(self.agent(token, "/discard", {"domain": domain, "session": data["result"]["session"]})[0], 200)
        self.assertEqual(self.agent(token, "/apply", {"domain": domain, "session": data["result"]["session"]})[0], 422)
        self.assertIn("Titulo antigo", self.page(domain))

    def test_4_another_user_cannot_use_the_session_or_the_site(self):
        owner, _ = self.account()
        intruder, _ = self.account()
        domain = self.uploaded(owner, self.HTML)
        FakeAnthropic.script = [("replace_in_file", {"relpath": "index.html", "old": "<h1>Titulo antigo</h1>", "new": "<h1>X</h1>"}), ("finish", {"summary": "x"})]
        session = self.agent(owner, "", {"domain": domain, "instruction": "mude o titulo"})[1]["result"]["session"]
        for path, body in (("/apply", {"domain": domain, "session": session}), ("/answer", {"domain": domain, "session": session, "answer": "x"}),
                           ("/discard", {"domain": domain, "session": session}), ("/undo", {"domain": domain})):
            self.assertEqual(self.agent(intruder, path, body)[0], 403, path)
        self.assertEqual(self.agent(owner, "/apply", {"domain": domain, "session": session})[0], 200)

    def test_5_a_site_edited_after_the_preview_refuses_the_confirmation(self):
        token, _ = self.account()
        domain = self.uploaded(token, self.HTML)
        FakeAnthropic.script = [("replace_in_file", {"relpath": "index.html", "old": "<h1>Titulo antigo</h1>", "new": "<h1>Preview</h1>"}), ("finish", {"summary": "x"})]
        session = self.agent(token, "", {"domain": domain, "instruction": "mude o titulo"})[1]["result"]["session"]
        status, _ = call("POST", "/api/agent", {"domain": domain, "instruction": 'troque "Titulo antigo" por "Direto"'}, token, port=self.port)
        self.assertEqual(status, 200)                                     # the simple interpreter applies at once, no AI involved
        status, data = self.agent(token, "/apply", {"domain": domain, "session": session})
        self.assertEqual(status, 422, data)
        self.assertIn("mudou", data["error"])
        self.assertIn("Direto", self.page(domain))

    def test_6_a_template_site_goes_through_the_same_flow(self):
        token, _ = self.account()
        status, site = self.site(token)
        self.assertEqual(status, 201, site)
        domain = site["site"]["domain"]
        FakeAnthropic.script = [("change_header_color", {"color": "#0a7"}), ("finish", {"summary": "cor"})]
        status, data = self.agent(token, "", {"domain": domain, "instruction": "deixe o cabecalho mais vivo e moderno"})
        self.assertEqual(status, 200, data)
        self.assertEqual(data["result"]["status"], "preview", data)
        self.assertNotIn("#00aa77", self.page(domain).lower())
        status, data = self.agent(token, "/apply", {"domain": domain, "session": data["result"]["session"]})
        self.assertEqual(status, 200, data)
        self.assertIn("#0a7", self.page(domain).lower())

    def test_7_the_simple_interpreter_still_applies_at_once(self):
        token, user_id = self.account()
        domain = self.uploaded(token, self.HTML)
        before = self.quota(user_id)
        status, data = self.agent(token, "", {"domain": domain, "instruction": 'troque "Titulo antigo" por "Imediato"'})
        self.assertEqual(status, 200, data)
        self.assertEqual(data["result"]["status"], "applied")
        self.assertEqual(FakeAnthropic.seen, [], "no AI call is needed for an explicit replacement")
        self.assertIn("Imediato", self.page(domain))
        self.assertEqual(self.quota(user_id), before + 1)


    # ---- the history kept on the server (openspec: site-agent-history-and-progress)
    def history(self, token, domain, tail=""):
        return call("GET", f"/api/sites/{domain}/agent/history{tail}", token=token, port=self.port)

    def test_11_every_applied_change_is_listed_in_the_history_with_its_passages(self):
        token, _ = self.account()
        domain = self.uploaded(token, self.HTML)
        self.assertEqual(self.history(token, domain)[1]["items"], [])
        self.agent(token, "", {"domain": domain, "instruction": 'troque "Titulo antigo" por "Imediato"'})          # the simple interpreter
        FakeAnthropic.script = [("search_in_files", {"query": "sócio"}),
                                ("replace_in_file", {"relpath": "index.html", "old": "<h1>Imediato</h1>", "new": "<h1>Pela IA</h1>"}),
                                ("finish", {"summary": "titulo pela IA"})]
        session = self.agent(token, "", {"domain": domain, "instruction": "deixe o titulo mais claro"})[1]["result"]["session"]
        self.assertEqual(len(self.history(token, domain)[1]["items"]), 1, "a preview is not history")
        self.agent(token, "/apply", {"domain": domain, "session": session})
        status, data = self.history(token, domain)
        self.assertEqual(status, 200, data)
        items = data["items"]
        self.assertEqual([(i["kind"], i["source"]) for i in items], [("applied", "ai"), ("applied", "simple")])
        self.assertEqual((items[0]["request"], items[0]["summary"], items[0]["files"]), ("deixe o titulo mais claro", "titulo pela IA", ["index.html"]))
        self.assertNotIn("changes", items[0], "the list is light: the passages come with the item")
        detail = self.history(token, domain, "/" + items[0]["id"])[1]["item"]
        self.assertIn("Pela IA", detail["changes"][0]["after"])
        self.assertIn("Imediato", detail["changes"][0]["before"])

    def test_12_an_undo_and_a_discard_are_recorded_and_the_undone_change_is_marked(self):
        token, _ = self.account()
        domain = self.uploaded(token, self.HTML)
        FakeAnthropic.script = [("replace_in_file", {"relpath": "index.html", "old": "<h1>Titulo antigo</h1>", "new": "<h1>Outro</h1>"}), ("finish", {"summary": "x"})]
        session = self.agent(token, "", {"domain": domain, "instruction": "mude o titulo"})[1]["result"]["session"]
        self.agent(token, "/apply", {"domain": domain, "session": session})
        self.agent(token, "/undo", {"domain": domain})
        FakeAnthropic.script = [("replace_in_file", {"relpath": "index.html", "old": "<h1>Titulo antigo</h1>", "new": "<h1>Nao</h1>"}), ("finish", {"summary": "y"})]
        session = self.agent(token, "", {"domain": domain, "instruction": "outra ideia"})[1]["result"]["session"]
        self.agent(token, "/discard", {"domain": domain, "session": session})
        items = self.history(token, domain)[1]["items"]
        self.assertEqual([i["kind"] for i in items], ["discarded", "undone", "applied"])
        self.assertEqual(items[0]["request"], "outra ideia")
        self.assertEqual(items[1]["undoes"], items[2]["id"])

    def test_13_only_the_owner_reads_the_history_and_it_leaves_with_the_site(self):
        token, _ = self.account()
        other, _ = self.account()
        domain = self.uploaded(token, self.HTML)
        self.agent(token, "", {"domain": domain, "instruction": 'troque "Titulo antigo" por "Imediato"'})
        item = self.history(token, domain)[1]["items"][0]
        self.assertEqual(self.history(other, domain)[0], 403)
        self.assertEqual(self.history(other, domain, "/" + item["id"])[0], 403)
        self.assertEqual(self.history(token, domain, "/" + "0" * 32)[0], 404)
        self.assertEqual(self.history(token, "nao-existe-u9")[0], 404)
        self.assertEqual(call("DELETE", f"/api/sites/{domain}", token=token, port=self.port)[0], 200)
        import sqlite3
        conn = sqlite3.connect(os.path.join(self.workdir, "hosting_admin.sqlite"))
        try:
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM agent_history WHERE site_domain = ?", (domain,)).fetchone()[0], 0)
        finally:
            conn.close()

    def test_14_a_text_that_the_page_script_writes_back_is_warned_in_the_preview(self):
        token, _ = self.account()
        html = ('<!doctype html><html><body><main><button id="sign">Assinar procuração</button></main>'
                '<script>const $=i=>document.getElementById(i);$("sign").textContent="Assinar procuração";</script></body></html>')
        domain = self.uploaded(token, html)
        edit = ("replace_in_file", {"relpath": "index.html", "old": '<button id="sign">Assinar procuração</button>', "new": '<button id="sign">Assinar</button>'})
        FakeAnthropic.script = [("search_in_files", {"query": "Assinar"}), edit] + [("finish", {"summary": "botão"})] * 4
        result = self.agent(token, "", {"domain": domain, "instruction": "troque o texto do botão para Assinar"})[1]["result"]
        self.assertEqual(result["status"], "preview", result)
        self.assertEqual(len(result["warnings"]), 1)
        self.assertIn("#sign", result["warnings"][0])
        self.agent(token, "/apply", {"domain": domain, "session": result["session"]})
        item = self.history(token, domain)[1]["items"][0]
        self.assertEqual(item["warnings"], result["warnings"])


    WIRING_HTML = ("<!doctype html><html><body><main><h1>Procuracao</h1><input id=\"nome\"><input id=\"email\"><input id=\"cpf\">"
                   "<button id=\"go\">Assinar</button></main></body></html>")

    def add_template(self, domain):
        """A document template of the site, written the way the edge stores it (the owner's route needs a signature provider on top)."""
        import sqlite3
        tid = uuid.uuid4().hex
        fields = json.dumps([{"key": "NOME", "label": "Nome", "type": "text", "required": True, "applies": "both"},
                             {"key": "CPF", "label": "CPF", "type": "cpf", "required": True, "applies": "both"}])
        conn = sqlite3.connect(os.path.join(self.workdir, "hosting_admin.sqlite"))
        try:
            conn.execute("INSERT INTO esign_templates (site_domain, id, name, fields_json, docx, updated_epoch) VALUES (?,?,?,?,?,?)",
                         (domain, tid, "Procuracao", fields, b"PK", 1))
            conn.commit()
        finally:
            conn.close()
        return tid

    def test_8_the_sites_templates_reach_the_wiring_check_through_the_edge(self):
        token, _ = self.account()
        domain = self.uploaded(token, self.WIRING_HTML)
        tid = self.add_template(domain)
        send = f'<button id=\"go\" data-esign-send=\"{tid}\" data-esign-name-from=\"#nome\" data-esign-email-from=\"#email\">Assinar</button>'
        edits = [("replace_in_file", {"relpath": "index.html", "old": '<input id="nome">', "new": '<input id="nome" data-esign-bind="NOME">'}),
                 ("replace_in_file", {"relpath": "index.html", "old": '<input id="cpf">', "new": '<input id="cpf" data-esign-bind="CPF">'})]
        # the first "finish" comes with the send button still missing: it goes back to the model, which then adds it
        FakeAnthropic.script = edits + [("finish", {"summary": "quase"}),
                                        ("replace_in_file", {"relpath": "index.html", "old": '<button id="go">Assinar</button>', "new": send}),
                                        ("finish", {"summary": "ligado"})]
        status, data = self.agent(token, "", {"domain": domain, "instruction": "ligue o formulario ao modelo de procuracao"})
        self.assertEqual(status, 200, data)
        self.assertEqual(data["result"]["status"], "preview", data)
        self.assertIn("não fecha", json.dumps(FakeAnthropic.seen[3], ensure_ascii=False))
        status, data = self.agent(token, "/apply", {"domain": domain, "session": data["result"]["session"]})
        self.assertEqual(status, 200, data)
        self.assertIn(f'data-esign-send="{tid}"', self.page(domain))

    def test_9_a_wiring_that_does_not_close_is_refused_and_the_site_stays_as_it_was(self):
        token, _ = self.account()
        domain = self.uploaded(token, self.WIRING_HTML)
        self.add_template(domain)
        edit = ("replace_in_file", {"relpath": "index.html", "old": '<input id="nome">', "new": '<input id="nome" data-esign-bind="NOME">'})
        FakeAnthropic.script = [edit] + [("finish", {"summary": "pronto"})] * 14
        status, data = self.agent(token, "", {"domain": domain, "instruction": "ligue o formulario ao modelo de procuracao"})
        self.assertEqual(status, 422, data)
        self.assertNotIn("data-esign-bind", self.page(domain))

    def test_10_the_model_is_given_the_templates_and_the_new_tools_through_the_edge(self):
        token, _ = self.account()
        domain = self.uploaded(token, self.WIRING_HTML)
        tid = self.add_template(domain)
        self.make_signature_ready(domain)
        FakeAnthropic.script = [("outline_file", {"file": "index.html"}), ("noop", {"reason": "so queria ver"})]
        self.agent(token, "", {"domain": domain, "instruction": "ligue o formulario ao modelo de procuracao"})
        first = FakeAnthropic.seen[0]
        text = json.dumps(first, ensure_ascii=False)
        self.assertIn(tid, text)                                                    # the template id the tools need
        self.assertIn("Procuracao", text)
        self.assertIn("CPF", text)                                                  # the markers of the template
        names = [t["name"] for t in first["tools"]]
        for tool in ("outline_file", "read_lines", "set_esign_binding", "set_esign_attachment", "set_esign_send", "set_document_reading"):
            self.assertIn(tool, names)
        self.assertNotIn("steal", text)

    def make_signature_ready(self, domain):
        """A provider row (only its existence matters to the AI's inventory) and a page that carries the platform's hidden-and-ready block."""
        import sqlite3
        import sys
        conn = sqlite3.connect(os.path.join(self.workdir, "hosting_admin.sqlite"))
        try:
            conn.execute("INSERT OR REPLACE INTO esign_providers (site_domain, provider, env, creds, pages, updated_epoch) VALUES (?,?,?,?,?,?)",
                         (domain, "zapsign", "sandbox", b"x", '["index.html"]', 1))
            conn.commit()
        finally:
            conn.close()
        sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "ai-landing-engine"))
        import esign_button
        path = os.path.join(OUTPUT, domain, "index.html")
        with open(path, encoding="utf-8") as fh:
            html = fh.read()
        out = esign_button.inject_static(domain, {"pages": ["index.html"], "available": False, "provider_ready": True}, {"index.html": html})
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(out["index.html"])


if __name__ == "__main__":
    unittest.main()
