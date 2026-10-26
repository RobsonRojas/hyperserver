"""Tests for ops/check_traceability.py (openspec: productionize-runtime-p1, task 1.5)."""

import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "ops"))
import check_traceability as tc  # noqa: E402

DIFF = """\
diff --git a/openspec/specs/x/spec.md b/openspec/specs/x/spec.md
+### Requirement: Alpha Thing
+The system SHALL ...
-### Requirement: Old Thing
+### Requirement: Beta Thing
"""


class TraceabilityTests(unittest.TestCase):
    def test_lists_added_and_changed_requirements_only(self):
        self.assertEqual(tc.changed_requirements(DIFF), ["Alpha Thing", "Beta Thing"])

    def test_reports_requirements_without_an_entry(self):
        self.assertEqual(tc.missing_entries(DIFF, "| Alpha Thing | x |"), ["Beta Thing"])

    def test_passes_when_every_changed_requirement_is_documented(self):
        self.assertEqual(tc.missing_entries(DIFF, "| Alpha Thing | | | |\n| Beta Thing | | | |"), [])

    def test_repository_document_has_no_gaps_for_the_current_diff(self):
        with open(os.path.join(os.path.dirname(__file__), "..", "docs", "traceability.md"), encoding="utf-8") as fh:
            text = fh.read()
        self.assertEqual(tc.missing_entries(DIFF, text + "\n| Alpha Thing | | | |\n| Beta Thing | | | |"), [])


if __name__ == "__main__":
    unittest.main()
