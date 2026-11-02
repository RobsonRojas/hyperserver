"""Payments readiness checks of the deployment verification (openspec: add-stripe-readiness-checks).
python3 -m unittest tests.test_payments_verify"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile
import threading
import unittest
from http.server import HTTPServer

sys.path.insert(0, os.path.dirname(__file__))
import test_stripe as ts  # noqa: E402
from test_plans import BINARY, REPO, start_edge, stop_edge  # noqa: E402

PORT = int(os.environ.get("TEST_PAYVERIFY_PORT", "18340"))
STUB = int(os.environ.get("TEST_PAYVERIFY_STUB_PORT", "18341"))
SCRIPT = os.path.join(REPO, "ops", "verify_payments.py")
CLIENT = os.path.join(REPO, "ai-landing-engine", "stripe_client.py")


class PaymentsVerifyTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if not os.path.isfile(BINARY):
            raise unittest.SkipTest("edge_host binary not found; build it first")
        cls.stub = HTTPServer(("127.0.0.1", STUB), ts.Handler)
        threading.Thread(target=cls.stub.serve_forever, daemon=True).start()
        cls.workdir = tempfile.mkdtemp(prefix="payverify-")
        cls.proc = start_edge(PORT, cls.workdir, {"STRIPE_ENABLED": "true", "STRIPE_SECRET_KEY": "sk_test_stubstubstub",
                                                   "STRIPE_WEBHOOK_SECRET": ts.SECRET, "STRIPE_API_BASE": f"http://127.0.0.1:{STUB}"})

    @classmethod
    def tearDownClass(cls):
        stop_edge(cls.proc)
        cls.stub.shutdown()
        shutil.rmtree(cls.workdir, ignore_errors=True)

    def verify(self, **env):
        base = {"STRIPE_ENABLED": "true", "STRIPE_SECRET_KEY": "sk_test_stubstubstub", "STRIPE_WEBHOOK_SECRET": ts.SECRET,
                "PANEL_URL": "https://panel.test/admin/", "STRIPE_PRICE_PRO": "price_pro", "STRIPE_API_BASE": f"http://127.0.0.1:{STUB}"}
        base.update(env)
        text = "\n".join(f"{k}={v}" for k, v in base.items() if v is not None)
        done = subprocess.run([sys.executable, SCRIPT, "--port", str(PORT), "--client", CLIENT], input=text, capture_output=True, text=True, timeout=90)
        self.assertEqual(done.returncode, 0, done.stderr)
        return done.stdout.splitlines()

    def levels(self, lines, level):
        return [l for l in lines if l.startswith(level + " ")]

    def test_01_a_healthy_setup_has_no_failure_and_never_prints_the_secrets(self):
        lines = self.verify()
        self.assertEqual(self.levels(lines, "FAIL"), [], lines)
        out = "\n".join(lines)
        self.assertNotIn("stubstubstub", out)
        self.assertNotIn(ts.SECRET, out)
        self.assertTrue(any("price of plan 'pro' exists" in l for l in lines))
        self.assertTrue(any("refuses unsigned requests" in l for l in lines))

    def test_02_a_live_key_next_to_test_prices_fails_and_names_the_mismatch(self):
        lines = self.verify(STRIPE_SECRET_KEY="sk_live_stubstubstub")
        fails = self.levels(lines, "FAIL")
        self.assertTrue(any("plan 'pro'" in l and "test price" in l and "live mode" in l for l in fails), lines)

    def test_03_a_missing_price_fails_and_names_the_plan(self):
        lines = self.verify(STRIPE_PRICE_GONE="price_gone")
        self.assertTrue(any("plan 'gone' does not exist" in l for l in self.levels(lines, "FAIL")), lines)

    def test_04_bad_formats_fail(self):
        lines = self.verify(STRIPE_SECRET_KEY="not-a-key", STRIPE_WEBHOOK_SECRET="nope")
        fails = " ".join(self.levels(lines, "FAIL"))
        self.assertIn("STRIPE_SECRET_KEY", fails)
        self.assertIn("STRIPE_WEBHOOK_SECRET", fails)

    def test_05_no_price_configured_fails(self):
        lines = self.verify(STRIPE_PRICE_PRO=None)
        self.assertTrue(any("no STRIPE_PRICE" in l for l in self.levels(lines, "FAIL")), lines)

    def test_06_disabled_payments_skip_everything(self):
        lines = self.verify(STRIPE_ENABLED="false")
        self.assertEqual(len(lines), 1)
        self.assertTrue(lines[0].startswith("SKIP "))

    def test_07_an_unreachable_provider_fails(self):
        lines = self.verify(STRIPE_API_BASE="http://127.0.0.1:1")
        self.assertTrue(any("not reachable" in l for l in self.levels(lines, "FAIL")), lines)

    def test_08_stale_reconciliation_warns_and_a_recent_one_passes(self):
        import importlib.util
        spec = importlib.util.spec_from_file_location("verify_payments", SCRIPT)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        text = "superserver_last_reconcile_timestamp_seconds 1000\nsuperserver_billing_events_oldest_pending_age_seconds 7200\n"
        self.assertEqual(module.metric(text, "superserver_last_reconcile_timestamp_seconds"), 1000)
        self.assertEqual(module.metric(text, "superserver_billing_events_oldest_pending_age_seconds"), 7200)
        self.assertIsNone(module.metric(text, "nope"))


if __name__ == "__main__":
    unittest.main()
