"""Machine-readable error codes of the site agent CLI (openspec: fix-agent-apply-error)."""
import io
import json
import os
import shutil
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import site_agent  # noqa: E402
import llm_adapter  # noqa: E402


class AgentErrorCodes(unittest.TestCase):
    def run_cli(self, instruction):
        args = mock.Mock(site_dir=self.tmp, instruction=instruction, customization_mode=None)
        out = io.StringIO()
        with redirect_stdout(out):
            rc = site_agent._cmd_apply(args)
        return rc, json.loads(out.getvalue())

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, True)

    def test_not_understood_when_the_llm_is_off_is_llm_unavailable(self):
        with mock.patch.object(site_agent, "_apply_deterministic", side_effect=self._not_understood), \
             mock.patch.object(llm_adapter, "is_enabled", return_value=False):
            rc, body = self.run_cli("xyzzy")
        self.assertEqual(rc, 1)
        self.assertIn("instruction not understood", body["error"])
        self.assertEqual(body["code"], "llm_unavailable")

    def test_llm_down_is_llm_unavailable(self):
        with mock.patch.object(site_agent, "_apply_deterministic", side_effect=self._not_understood), \
             mock.patch.object(llm_adapter, "is_enabled", return_value=True), \
             mock.patch.object(site_agent, "_apply_llm", side_effect=llm_adapter.LLMUnavailable("no key")):
            rc, body = self.run_cli("xyzzy")
        self.assertEqual(body["code"], "llm_unavailable")

    def test_llm_rejection_is_not_understood(self):
        with mock.patch.object(site_agent, "_apply_deterministic", side_effect=self._not_understood), \
             mock.patch.object(llm_adapter, "is_enabled", return_value=True), \
             mock.patch.object(site_agent, "_apply_llm", side_effect=llm_adapter.LLMInterpretError("bad")):
            rc, body = self.run_cli("xyzzy")
        self.assertEqual(body["code"], "not_understood")

    def test_other_customization_errors_are_invalid(self):
        with mock.patch.object(site_agent, "_apply_deterministic", side_effect=site_agent.CustomizationError("empty")):
            rc, body = self.run_cli("x")
        self.assertEqual(body["code"], "invalid")

    @staticmethod
    def _not_understood(*a, **k):
        err = site_agent.CustomizationError("instruction not understood: 'xyzzy'")
        err.code = "not_understood"
        raise err


if __name__ == "__main__":
    unittest.main()
