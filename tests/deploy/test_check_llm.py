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
SEEN = []


class Stub(BaseHTTPRequestHandler):
    status = 200

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))) or b"{}")
        SEEN.append({"model": body.get("model"), "key": self.headers.get("x-api-key")})
        self.send_response(type(self).status)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(b'{"error":{"message":"provider detail that must not leak"}}')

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

    def run_script(self, env_text, status=200):
        Stub.status = status
        SEEN.clear()
        with tempfile.NamedTemporaryFile("w", suffix=".env", delete=False) as fh:
            fh.write(env_text)
        self.addCleanup(os.unlink, fh.name)
        proc = subprocess.run(["bash", SCRIPT], capture_output=True, text=True, timeout=60,
                              env={**os.environ, "ENV_FILE": fh.name, "LLM_CHECK_BASE_URL": self.base})
        self.assertNotIn(KEY, proc.stdout + proc.stderr)           # the key is never printed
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


if __name__ == "__main__":
    unittest.main()
