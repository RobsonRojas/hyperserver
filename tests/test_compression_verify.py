"""Deployment check for prompt compression (openspec: add-headroom-prompt-compression, 5.3).
python3 -m unittest tests.test_compression_verify"""

from __future__ import annotations

import contextlib
import importlib.util
import io
import json
import os
import stat
import sys
import tempfile
import unittest

REPO = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
ENGINE = os.path.join(REPO, "ai-landing-engine")
spec = importlib.util.spec_from_file_location("verify_compression", os.path.join(REPO, "ops", "verify_compression.py"))
vc = importlib.util.module_from_spec(spec)
spec.loader.exec_module(vc)
HAVE_LIBRARY = importlib.util.find_spec("headroom") is not None


def lines(env, engine=ENGINE, python=sys.executable):
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        vc.run(env, engine, python)
    return out.getvalue().splitlines()


class FakeInterpreter:
    """A stand-in for the engine's Python that answers the probe with a fixed result."""

    def __init__(self, test, result):
        self.dir = tempfile.mkdtemp(prefix="fake-python-")
        test.addCleanup(lambda: __import__("shutil").rmtree(self.dir, ignore_errors=True))
        self.path = os.path.join(self.dir, "python")
        with open(self.path, "w") as fh:
            fh.write("#!/bin/sh\necho '" + json.dumps(result) + "'\n")
        os.chmod(self.path, os.stat(self.path).st_mode | stat.S_IEXEC)


class CompressionVerify(unittest.TestCase):
    def test_off_and_compact_need_no_library(self):
        for mode in ("", "off", "compact"):
            out = lines({"LLM_COMPRESSION": mode} if mode else {})
            self.assertEqual(len(out), 1, mode)
            self.assertTrue(out[0].startswith("SKIP "), out)

    def test_an_unknown_value_warns_that_it_means_off(self):
        out = lines({"LLM_COMPRESSION": "turbo"})
        self.assertTrue(out[0].startswith("WARN ") and "unknown" in out[0])

    def test_the_package_is_pinned_in_its_own_requirements_file_only(self):
        self.assertEqual(vc.pinned_version(ENGINE), "0.42.0")
        with open(os.path.join(ENGINE, "requirements.txt")) as fh:
            self.assertNotIn("headroom", fh.read())  # optional: never part of the default install

    def test_a_missing_package_is_a_warning_not_a_failure(self):
        out = lines({"LLM_COMPRESSION": "headroom"}, python=FakeInterpreter(self, {"python": "3.14.1", "version": None}).path)
        self.assertEqual(len(out), 1)
        self.assertTrue(out[0].startswith("WARN ") and "not installed" in out[0] and "original request is sent" in out[0])
        self.assertFalse(any(l.startswith("FAIL") for l in out))

    def test_a_version_other_than_the_pin_warns(self):
        py = FakeInterpreter(self, {"python": "3.14.1", "version": "0.41.0", "compress_ok": True}).path
        out = lines({"LLM_COMPRESSION": "headroom"}, python=py)
        self.assertTrue(any(l.startswith("WARN ") and "0.41.0" in l and "0.42.0 is pinned" in l for l in out), out)

    def test_the_pinned_version_and_a_working_compression_pass(self):
        py = FakeInterpreter(self, {"python": "3.14.1", "version": "0.42.0", "compress_ok": True}).path
        out = lines({"LLM_COMPRESSION": "headroom"}, python=py)
        self.assertEqual([l.split(" ", 1)[0] for l in out], ["PASS", "PASS"])

    def test_a_failing_test_compression_warns(self):
        py = FakeInterpreter(self, {"python": "3.14.1", "version": "0.42.0", "compress_ok": False, "error": "Fallback: timeout"}).path
        out = lines({"LLM_COMPRESSION": "headroom"}, python=py)
        self.assertTrue(any(l.startswith("WARN ") and "test compression failed" in l and "timeout" in l for l in out), out)

    def test_vendor_switches_turned_on_in_the_env_file_are_flagged(self):
        py = FakeInterpreter(self, {"python": "3.14.1", "version": "0.42.0", "compress_ok": True}).path
        out = lines({"LLM_COMPRESSION": "headroom", "HEADROOM_TELEMETRY": "on", "DO_NOT_TRACK": "0"}, python=py)
        warned = " ".join(l for l in out if l.startswith("WARN "))
        self.assertIn("HEADROOM_TELEMETRY", warned)
        self.assertIn("DO_NOT_TRACK", warned)

    def test_a_probe_that_cannot_run_warns(self):
        out = lines({"LLM_COMPRESSION": "headroom"}, python="/nonexistent/python")
        self.assertTrue(out[0].startswith("WARN ") and "could not run" in out[0])

    def test_env_values_are_never_printed(self):
        out = "\n".join(lines({"LLM_COMPRESSION": "headroom", "ANTHROPIC_API_KEY": "sk-ant-secretvalue", "STRIPE_SECRET_KEY": "sk_live_secretvalue"},
                              python=FakeInterpreter(self, {"python": "3", "version": None}).path))
        self.assertNotIn("secretvalue", out)

    def test_a_relative_engine_path_works(self):
        previous = os.getcwd()
        self.addCleanup(os.chdir, previous)  # do not leak the working directory into other tests
        os.chdir(REPO)
        out = lines({"LLM_COMPRESSION": "headroom"}, engine="ai-landing-engine")
        self.assertTrue(out, "it must answer for a relative path too")

    @unittest.skipUnless(HAVE_LIBRARY, "headroom-ai is not installed for this interpreter")
    def test_the_real_library_passes(self):
        out = lines({"LLM_COMPRESSION": "headroom"})
        self.assertEqual([l.split(" ", 1)[0] for l in out], ["PASS", "PASS"], out)


if __name__ == "__main__":
    unittest.main()
