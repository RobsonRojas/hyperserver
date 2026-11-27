"""ops/enable-auto-deploy.sh: the one-command path to automatic deploys (openspec: add-auto-deploy-on-main)."""
import os
import stat
import subprocess
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
SCRIPT = os.path.join(ROOT, "ops", "enable-auto-deploy.sh")

FAKE_GH = """#!/bin/sh
case "$*" in
  "auth status") exit 0;;
  *permissions.admin*) echo "${FAKE_ADMIN:-true}";;
  *actions/runners\\ --jq*) echo 0;;
  *releases/latest*) echo v2.330.0;;
  *commits/main*) echo 0123456789abcdef0123456789abcdef01234567;;
  *) echo "fake gh: $*" >&2;;
esac
"""


class EnableAutoDeploy(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        gh = os.path.join(self.tmp, "gh")
        with open(gh, "w") as f:
            f.write(FAKE_GH)
        os.chmod(gh, os.stat(gh).st_mode | stat.S_IEXEC)

    def run_script(self, *args, **env):
        e = dict(os.environ, PATH=self.tmp + ":" + os.environ["PATH"], REPO="owner/name",
                 APP_ROOT=self.tmp + "/app", ENV_DIR=self.tmp + "/env", **env)
        return subprocess.run(["bash", SCRIPT, *args], capture_output=True, text=True, env=e, timeout=60)

    def test_syntax(self):
        self.assertEqual(subprocess.run(["bash", "-n", SCRIPT]).returncode, 0)

    def test_help_documents_the_steps(self):
        r = self.run_script("--help")
        self.assertEqual(r.returncode, 0)
        self.assertIn("DEPLOY_ENABLED", r.stdout)
        self.assertIn("superserver-prod", r.stdout)

    def test_dry_run_plans_every_step_and_changes_nothing(self):
        r = self.run_script("--dry-run")
        self.assertEqual(r.returncode, 0, r.stderr)
        for step in ("1/8", "2/8", "3/8", "4/8", "5/8", "6/8", "7/8", "8/8"):
            self.assertIn(step, r.stdout)
        self.assertIn("gh variable set DEPLOY_ENABLED --repo owner/name --body true", r.stdout)
        self.assertIn("gh workflow run deploy --repo owner/name --ref main -f sha=0123456789abcdef", r.stdout)
        self.assertIn("--labels 'superserver-prod'", r.stdout)
        self.assertFalse(os.path.exists(self.tmp + "/env"), "dry-run must not create the env dir")

    def test_the_gate_can_be_left_off(self):
        r = self.run_script("--dry-run", NO_GATE="1", SKIP_DISPATCH="1")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertNotIn("gh variable set", r.stdout)
        self.assertNotIn("gh workflow run", r.stdout)

    def test_a_non_admin_is_refused(self):
        r = self.run_script("--dry-run", FAKE_ADMIN="false")
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("not an admin", r.stderr)

    def test_without_gh_the_dry_run_says_it_would_install_it(self):
        os.remove(os.path.join(self.tmp, "gh"))
        e = dict(os.environ, PATH="/usr/bin:/bin", REPO="owner/name")
        if subprocess.run(["sh", "-c", "command -v gh"], env=e, capture_output=True).returncode == 0:
            self.skipTest("a system gh is installed")
        r = subprocess.run(["bash", SCRIPT, "--dry-run"], capture_output=True, text=True, env=e, timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("cli.github.com", r.stdout)

    def test_unknown_option_is_refused(self):
        self.assertNotEqual(self.run_script("--nope").returncode, 0)


if __name__ == "__main__":
    unittest.main()
