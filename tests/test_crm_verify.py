"""ops/verify_crm.py (openspec: add-crm-module, 8.2).  python3 -m unittest tests.test_crm_verify"""

from __future__ import annotations

import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "ops"))
import verify_crm  # noqa: E402

GOOD = "0123456789abcdef" * 4


def levels(env, data_dir=None):
    return [level for level, _ in verify_crm.check(env, data_dir)]


class VerifyCrmTests(unittest.TestCase):
    def test_a_valid_key_passes_and_is_never_printed(self):
        results = verify_crm.check({"CRM_MASTER_KEY": GOOD, "DEPLOY_SECRET": "x"}, "/nonexistent")
        self.assertIn(("PASS", "CRM_MASTER_KEY is valid"), results)
        self.assertNotIn(GOOD, " ".join(m for _, m in results))

    def test_missing_malformed_and_weak_keys(self):
        self.assertEqual(levels({}, "/nonexistent")[0], "WARN")
        self.assertEqual(levels({"CRM_MASTER_KEY": "abcd"}, "/nonexistent")[0], "FAIL")
        self.assertEqual(levels({"CRM_MASTER_KEY": "11" * 32}, "/nonexistent")[0], "WARN")

    def test_switched_off_is_skipped(self):
        self.assertEqual(levels({"CRM_ENABLED": "false"}), ["SKIP"])

    def test_a_data_directory_open_to_others_fails(self):
        with tempfile.TemporaryDirectory() as d:
            os.chmod(d, 0o755)
            self.assertIn("FAIL", levels({"CRM_MASTER_KEY": GOOD, "DEPLOY_SECRET": "x"}, d))
            os.chmod(d, 0o700)
            self.assertNotIn("FAIL", levels({"CRM_MASTER_KEY": GOOD, "DEPLOY_SECRET": "x"}, d))

    def test_a_pending_rotation_is_flagged(self):
        env = {"CRM_MASTER_KEY": GOOD, "DEPLOY_SECRET": "x", "CRM_MASTER_KEY_PREVIOUS": "ab" * 32}
        self.assertTrue(any("rotation" in m for _, m in verify_crm.check(env, "/nonexistent")))

    def test_the_deploy_secret_is_required_to_sign_forms(self):
        self.assertTrue(any("DEPLOY_SECRET" in m for _, m in verify_crm.check({"CRM_MASTER_KEY": GOOD}, "/nonexistent")))


if __name__ == "__main__":
    unittest.main()
