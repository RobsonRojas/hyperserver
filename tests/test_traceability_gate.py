"""Traceability gate: completed-but-unarchived changes (openspec: sync-main-specs-with-implementation, 3.2).
python3 -m unittest tests.test_traceability_gate"""

from __future__ import annotations

import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "ops"))
import check_traceability as gate  # noqa: E402


class GateTests(unittest.TestCase):
    def test_a_task_list_is_done_only_when_it_has_boxes_and_none_is_open(self):
        self.assertTrue(gate.all_tasks_done("## 1\n- [x] a\n- [X] b\n"))
        self.assertFalse(gate.all_tasks_done("- [x] a\n- [ ] b\n"))
        self.assertFalse(gate.all_tasks_done("no boxes here"))

    def test_lists_only_active_completed_changes(self):
        with tempfile.TemporaryDirectory() as tmp:
            for name, body in (("done-one", "- [x] a\n"), ("open-one", "- [x] a\n- [ ] b\n"), ("archive", "- [x] a\n"), ("no-tasks", None)):
                os.makedirs(os.path.join(tmp, name))
                if body is not None:
                    with open(os.path.join(tmp, name, "tasks.md"), "w") as fh:
                        fh.write(body)
            self.assertEqual(gate.completed_unarchived(tmp), ["done-one"])

    def test_missing_directory_is_empty(self):
        self.assertEqual(gate.completed_unarchived("/nonexistent/changes"), [])

    def test_changed_requirements_are_still_found(self):
        diff = "+### Requirement: Something New\n+text\n-### Requirement: Old\n"
        self.assertEqual(gate.changed_requirements(diff), ["Something New"])


if __name__ == "__main__":
    unittest.main()
