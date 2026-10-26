"""Structural checks for .github/workflows/deploy.yml (openspec: add-auto-deploy-on-main).

These pin the rules the spec depends on: deploy only after a green CI run on main, a single
deploy queue that never cancels a running deploy, and the self-hosted production runner."""

import os
import unittest

import yaml

WORKFLOW = os.path.join(os.path.dirname(__file__), "..", "..", ".github", "workflows", "deploy.yml")


class DeployWorkflowTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with open(WORKFLOW, encoding="utf-8") as fh:
            cls.wf = yaml.safe_load(fh)
        # PyYAML parses the bare key "on" as boolean True.
        cls.triggers = cls.wf.get("on", cls.wf.get(True))
        cls.job = cls.wf["jobs"]["deploy"]

    def test_runs_only_after_a_completed_ci_run_on_main(self):
        run = self.triggers["workflow_run"]
        self.assertEqual(run["workflows"], ["ci"])
        self.assertIn("completed", run["types"])
        self.assertEqual(run["branches"], ["main"])
        self.assertIn("github.event.workflow_run.conclusion == 'success'", self.job["if"])
        self.assertIn("github.event.workflow_run.head_branch == 'main'", self.job["if"])

    def test_deploy_is_gated_by_the_repository_variable(self):
        self.assertIn("vars.DEPLOY_ENABLED == 'true'", self.job["if"])

    def test_single_queue_that_never_cancels_a_running_deploy(self):
        self.assertEqual(self.wf["concurrency"]["group"], "production-deploy")
        self.assertIs(self.wf["concurrency"]["cancel-in-progress"], False)

    def test_runs_on_the_production_self_hosted_runner(self):
        self.assertEqual(self.job["runs-on"], ["self-hosted", "superserver-prod"])

    def test_checks_out_the_commit_that_passed_ci(self):
        checkout = next(s for s in self.job["steps"] if str(s.get("uses", "")).startswith("actions/checkout"))
        self.assertIn("workflow_run.head_sha", checkout["with"]["ref"])

    def test_deploy_step_calls_the_release_script(self):
        run_steps = [s.get("run", "") for s in self.job["steps"]]
        self.assertTrue(any("ops/deploy-release.sh" in r for r in run_steps))

    def test_no_secrets_are_used_by_the_workflow(self):
        with open(WORKFLOW, encoding="utf-8") as fh:
            text = fh.read()
        self.assertNotIn("secrets.", text)


if __name__ == "__main__":
    unittest.main()
