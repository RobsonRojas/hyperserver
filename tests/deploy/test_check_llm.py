"""ops/check-llm.sh: reports whether the AI provider answers, and never prints the key (openspec: fix-site-agent-availability-and-layout)."""
import json
import os
import subprocess
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer

SCRIPT = os.path.join(os.path.dirname(__file__), "..", "..", "ops", "check-llm.sh")
KEY = "sk-ant-test-0123456789-SECRET-VALUE"
GKEY = "AIzaSy-test-0123456789-GOOGLE-SECRET"
SEEN = []


class Stub(BaseHTTPRequestHandler):
    status = 200
    body = b'{"error":{"message":"provider detail that must not leak"}}'

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))) or b"{}")
        SEEN.append({"model": body.get("model") or self.path.split("/models/")[-1].split(":")[0], "path": self.path,
                     "key": self.headers.get("x-api-key") or self.headers.get("x-goog-api-key")})
        self.send_response(type(self).status)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(type(self).body)

    def log_message(self, *args):
        pass


class CheckLlm(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = HTTPServer(("127.0.0.1", 0), Stub)
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()
        cls.base = f"http://127.0.0.1:{cls.server.server_port}"

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()

    def run_script(self, env_text, status=200, body=None):
        Stub.status = status
        Stub.body = body or b'{"error":{"message":"provider detail that must not leak"}}'
        SEEN.clear()
        with tempfile.NamedTemporaryFile("w", suffix=".env", delete=False) as fh:
            fh.write(env_text)
        self.addCleanup(os.unlink, fh.name)
        proc = subprocess.run(["bash", SCRIPT], capture_output=True, text=True, timeout=60,
                              env={**os.environ, "ENV_FILE": fh.name, "LLM_CHECK_BASE_URL": self.base})
        self.assertNotIn(KEY, proc.stdout + proc.stderr)           # the key is never printed
        self.assertNotIn(GKEY, proc.stdout + proc.stderr)
        self.assertNotIn("must not leak", proc.stdout + proc.stderr)  # nor the provider's own text
        return proc

    def test_ok(self):
        proc = self.run_script(f"LLM_ENABLED=true\nANTHROPIC_API_KEY={KEY}\nLLM_MODEL_PRIMARY=claude-haiku-4-5\n")
        self.assertEqual(proc.returncode, 0, proc.stdout)
        self.assertIn("ok", proc.stdout)
        self.assertEqual(SEEN[0]["key"], KEY)

    def test_refused_key_exits_1_with_the_status(self):
        proc = self.run_script(f"ANTHROPIC_API_KEY={KEY}\n", status=401)
        self.assertEqual(proc.returncode, 1)
        self.assertIn("HTTP 401", proc.stdout)

    def test_unknown_model_is_reported_as_such(self):
        proc = self.run_script(f"ANTHROPIC_API_KEY={KEY}\n", status=404)
        self.assertEqual(proc.returncode, 1)
        self.assertIn("does not exist", proc.stdout)

    def test_dotted_model_id_is_sent_dashed(self):
        self.run_script(f"ANTHROPIC_API_KEY={KEY}\nLLM_MODEL_PRIMARY=claude-haiku-4.5\n")
        self.assertEqual(SEEN[0]["model"], "claude-haiku-4-5")

    def test_quoted_values_and_default_model(self):
        self.run_script(f'ANTHROPIC_API_KEY="{KEY}"\n')
        self.assertEqual((SEEN[0]["key"], SEEN[0]["model"]), (KEY, "claude-haiku-4-5"))

    def test_off_or_no_key_exits_3_without_calling_the_provider(self):
        for text in ("LLM_ENABLED=false\nANTHROPIC_API_KEY=" + KEY + "\n", "LLM_ENABLED=true\n"):
            proc = self.run_script(text)
            self.assertEqual(proc.returncode, 3, proc.stdout)
            self.assertEqual(SEEN, [])

    def test_unreachable_provider_exits_1(self):
        Stub.status = 200
        with tempfile.NamedTemporaryFile("w", suffix=".env", delete=False) as fh:
            fh.write(f"ANTHROPIC_API_KEY={KEY}\n")
        self.addCleanup(os.unlink, fh.name)
        proc = subprocess.run(["bash", SCRIPT], capture_output=True, text=True, timeout=60,
                              env={**os.environ, "ENV_FILE": fh.name, "LLM_CHECK_BASE_URL": "http://127.0.0.1:9"})
        self.assertEqual(proc.returncode, 1)
        self.assertIn("unreachable", proc.stdout)
        self.assertNotIn(KEY, proc.stdout + proc.stderr)

    # ---- Gemini (openspec: ai-provider-switch-gemini) ----
    def test_gemini_as_the_primary_is_checked_with_its_own_key_in_a_header(self):
        proc = self.run_script(f"LLM_PROVIDER_PRIMARY=gemini\nGOOGLE_AI_API_KEY={GKEY}\nANTHROPIC_API_KEY={KEY}\n")
        self.assertEqual(proc.returncode, 0, proc.stdout)
        self.assertIn("google answered", proc.stdout)
        self.assertEqual(SEEN[0]["key"], GKEY)
        self.assertEqual(SEEN[0]["model"], "gemini-3.1-flash")
        self.assertNotIn(GKEY, SEEN[0]["path"], "the key must never be in the URL")
        self.assertIn(":generateContent", SEEN[0]["path"])

    def test_gemini_is_picked_when_it_is_the_only_provider_with_a_key(self):
        proc = self.run_script(f"GOOGLE_AI_API_KEY={GKEY}\n")          # defaults: anthropic primary has no key, google is the fallback
        self.assertEqual(proc.returncode, 0, proc.stdout)
        self.assertEqual(SEEN[0]["key"], GKEY)

    def test_a_model_of_the_other_provider_is_replaced_by_the_default(self):
        self.run_script(f"LLM_PROVIDER_PRIMARY=google\nLLM_MODEL_PRIMARY=claude-haiku-4-5\nGOOGLE_AI_API_KEY={GKEY}\n")
        self.assertEqual(SEEN[0]["model"], "gemini-3.1-flash")
        self.run_script(f"LLM_PROVIDER_PRIMARY=google\nLLM_MODEL_PRIMARY=gemini-9-pro\nGOOGLE_AI_API_KEY={GKEY}\n")
        self.assertEqual(SEEN[0]["model"], "gemini-9-pro")

    def test_empty_provider_lines_mean_the_defaults(self):
        proc = self.run_script(f"LLM_PROVIDER_PRIMARY=\nLLM_MODEL_PRIMARY=\nANTHROPIC_API_KEY={KEY}\n")
        self.assertEqual(proc.returncode, 0, proc.stdout)
        self.assertEqual((SEEN[0]["key"], SEEN[0]["model"]), (KEY, "claude-haiku-4-5"))

    def test_gemini_400_for_an_unknown_key_is_reported_as_a_refused_key(self):
        body = b'{"error":{"code":400,"message":"API key not valid. Please pass a valid API key.","details":[{"reason":"API_KEY_INVALID"}]}}'
        proc = self.run_script(f"LLM_PROVIDER_PRIMARY=gemini\nGOOGLE_AI_API_KEY={GKEY}\n", status=400, body=body)
        self.assertEqual(proc.returncode, 1)
        self.assertIn("key was refused", proc.stdout)
        self.assertNotIn("Please pass", proc.stdout)

    def test_gemini_other_failures_report_their_status(self):
        for status, expected in ((403, "refused"), (404, "does not exist"), (500, "HTTP 500")):
            proc = self.run_script(f"LLM_PROVIDER_PRIMARY=gemini\nGOOGLE_AI_API_KEY={GKEY}\n", status=status)
            self.assertEqual(proc.returncode, 1, status)
            self.assertIn(expected, proc.stdout)

    def test_an_unknown_provider_with_no_other_key_exits_3_and_does_not_echo_the_name(self):
        proc = self.run_script(f"LLM_PROVIDER_PRIMARY=openai\nLLM_PROVIDER_FALLBACK=openai\nANTHROPIC_API_KEY={KEY}\n")
        self.assertEqual(proc.returncode, 3, proc.stdout)
        self.assertNotIn("openai", proc.stdout)
        self.assertEqual(SEEN, [])

    def test_the_key_never_appears_in_the_process_list_of_the_check(self):
        with open(SCRIPT, encoding="utf-8") as fh:
            text = fh.read()
        self.assertNotRegex(text, r'curl[^\n]*\$key')                       # the key is only ever written to curl's stdin
        self.assertIn("curl -sS -K -", text)


if __name__ == "__main__":
    unittest.main()
