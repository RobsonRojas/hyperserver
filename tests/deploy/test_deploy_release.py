"""Tests for ops/deploy-release.sh and ops/rollback.sh (openspec: add-auto-deploy-on-main).

No root and no systemd: the edge host is replaced by a stub that answers /healthz, and
systemctl is replaced by fakectl.py, which starts and stops the stub. Failures are
injected with files named FAIL_<sha> in the shared directory:
    "candidate"  -> the candidate boot (live port + 1) fails
    "live"       -> the live boot fails
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile
import textwrap
import time
import unittest
import urllib.request

REPO = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
DEPLOY = os.path.join(REPO, "ops", "deploy-release.sh")
ROLLBACK = os.path.join(REPO, "ops", "rollback.sh")
PORT = int(os.environ.get("TEST_DEPLOY_PORT", "18420"))  # not 18190: tests/test_plans.py uses that one and may still be shutting down

STUB = textwrap.dedent("""\
    #!/usr/bin/env python3
    # Stand-in for edge_host: answers /healthz, honours injected boot failures.
    import http.server, os, socketserver, sys
    # `--init-schema` (used by ops/pg_init.sh) is delegated to the real edge when the test provides one.
    if len(sys.argv) > 1 and sys.argv[1] == "--init-schema":
        real = os.environ.get("REAL_EDGE_HOST")
        if not real:
            sys.exit(3)
        os.execv(real, [real, "--init-schema"])
    # releases/<sha>/edge-host/edge_host -> <app>/shared, wherever the process was started from
    shared = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.realpath(__file__))))), "shared")
    port = int(os.environ["EDGE_PORT"])
    live = int(open(os.path.join(shared, "deploy.conf")).read().split("=")[1].split()[0])
    sha = os.path.basename(os.path.dirname(os.path.dirname(os.path.realpath(__file__))))
    marker = os.path.join(shared, "FAIL_" + sha)
    if os.path.exists(marker):
        mode = open(marker).read().strip()
        if (mode == "candidate" and port == live + 1) or (mode == "live" and port == live):
            sys.exit(1)
    with open(os.path.join(shared, "env_%d.txt" % port), "w") as fh:
        fh.write("\\n".join(sorted(os.environ)))
    open(os.path.join(shared, "booted_" + sha + "_%d" % port), "w").close()
    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            ok = self.path == "/healthz"
            body = b"ok" if ok else b"not found"
            self.send_response(200 if ok else 404)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        def log_message(self, *args):
            pass
    socketserver.TCPServer.allow_reuse_address = True
    with socketserver.TCPServer(("127.0.0.1", port), Handler) as server:
        server.serve_forever()
    """)

FAKECTL = textwrap.dedent("""\
    #!/usr/bin/env python3
    # Minimal systemctl replacement: start/stop the live edge stub in the background.
    import os, signal, subprocess, sys
    action = sys.argv[1]
    app = os.environ["APP_ROOT"]
    pid_file = os.path.join(app, "shared", "state", "live.pid")
    def stop():
        if os.path.exists(pid_file):
            pid = int(open(pid_file).read())
            try:
                os.killpg(pid, signal.SIGTERM)
            except ProcessLookupError:
                pass
            os.remove(pid_file)
    if action == "stop":
        if os.environ.get("FAKECTL_KILL_PARENT") == "1":
            os.kill(os.getppid(), signal.SIGKILL)   # the deploy dies at the moment it would stop the live service,
            sys.exit(0)                             # before anything is stopped
        stop()
    elif action == "start":
        env = {"PATH": os.environ.get("PATH", ""), "HOME": os.environ.get("HOME", ""),
               "EDGE_PORT": os.environ["LIVE_PORT"], "EDGE_BIND": "127.0.0.1",
               "SECRET_FROM_ENV_FILE": "must-not-reach-the-candidate"}
        proc = subprocess.Popen([os.path.join(app, "current", "edge-host", "edge_host")],
                                cwd=os.path.join(app, "shared"), env=env,
                                start_new_session=True,
                                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        os.makedirs(os.path.dirname(pid_file), exist_ok=True)
        open(pid_file, "w").write(str(proc.pid))
    sys.exit(0)
    """)


def healthz(port: int) -> str:
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/healthz", timeout=2) as resp:
            return resp.read().decode()
    except Exception:
        return ""


class DeployCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="deploy-test-")
        self.app = os.path.join(self.tmp, "app")
        self.source = os.path.join(self.tmp, "source")
        os.makedirs(os.path.join(self.app, "shared"))
        os.makedirs(os.path.join(self.source, "edge-host", "migrations"))
        os.makedirs(os.path.join(self.source, "edge-host", "seeds"))
        os.makedirs(os.path.join(self.source, "admin-panel"))
        os.makedirs(os.path.join(self.source, "ai-landing-engine", "output"))
        with open(os.path.join(self.source, "edge-host", "migrations", "001.sql"), "w") as fh:
            fh.write("-- additive\n")
        with open(os.path.join(self.source, "admin-panel", "index.html"), "w") as fh:
            fh.write("<html></html>")
        with open(os.path.join(self.source, "ai-landing-engine", "engine.py"), "w") as fh:
            fh.write("# engine\n")
        self.stub_path = os.path.join(self.tmp, "edge_stub.py")
        with open(self.stub_path, "w") as fh:
            fh.write(STUB)
        os.chmod(self.stub_path, 0o755)
        self.fakectl = os.path.join(self.tmp, "fakectl.py")
        with open(self.fakectl, "w") as fh:
            fh.write(FAKECTL)
        os.chmod(self.fakectl, 0o755)
        self.live = PORT
        with open(os.path.join(self.app, "shared", "deploy.conf"), "w") as fh:
            fh.write(f"HEALTH_PORT={self.live}\n")
        self.sha_a = "a" * 40
        self.sha_b = "b" * 40
        self.set_source_binary(self.sha_a)

    def tearDown(self):
        subprocess.run([sys.executable, self.fakectl, "stop"],
                       env={**os.environ, "APP_ROOT": self.app}, check=False)
        time.sleep(0.2)
        shutil.rmtree(self.tmp, ignore_errors=True)

    def set_source_binary(self, label):
        # The stub reads its own release name from its path; the source binary is the same stub.
        shutil.copy(self.stub_path, os.path.join(self.source, "edge-host", "edge_host"))
        os.chmod(os.path.join(self.source, "edge-host", "edge_host"), 0o755)

    def env(self):
        return {**os.environ, "APP_ROOT": self.app, "SOURCE_DIR": self.source,
                "SERVICE": "superserver-edge", "SKIP_BUILD": "1", "HEALTH_TIMEOUT": "10",
                "SYSTEMCTL": self.fakectl, "LIVE_PORT": str(self.live), "HEALTH_PORT": str(self.live)}

    def run_script(self, args, env=None, timeout=120):
        """Runs a script with its output in files, not pipes: the live service it starts inherits the descriptors and
        would otherwise keep the pipes open long after the script has finished."""
        out_path, err_path = os.path.join(self.tmp, "run.out"), os.path.join(self.tmp, "run.err")
        with open(out_path, "w") as out, open(err_path, "w") as err:
            proc = subprocess.run(args, env=env or self.env(), stdout=out, stderr=err, timeout=timeout)
        with open(out_path) as out, open(err_path) as err:
            return subprocess.CompletedProcess(args, proc.returncode, out.read(), err.read())

    def deploy(self, sha):
        return self.run_script(["bash", DEPLOY, sha])

    def rollback(self, *args):
        return self.run_script(["bash", ROLLBACK, *args])

    def current(self):
        path = os.path.join(self.app, "current")
        return os.path.basename(os.readlink(path)) if os.path.islink(path) else None

    def shared(self, *parts):
        return os.path.join(self.app, "shared", *parts)


class DeployTests(DeployCase):
    def test_healthy_deploy_switches_current_and_keeps_state(self):
        result = self.deploy(self.sha_a)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(self.current(), self.sha_a)
        self.assertEqual(healthz(self.live), "ok")

    def test_the_release_carries_the_ai_health_check_that_verify_runs(self):
        # `setup-and-deploy.sh verify` looks for ops/check-llm.sh in the active release; without it the check was silently skipped.
        os.makedirs(os.path.join(self.source, "ops"), exist_ok=True)
        shutil.copy(os.path.join(REPO, "ops", "check-llm.sh"), os.path.join(self.source, "ops", "check-llm.sh"))
        result = self.deploy(self.sha_a)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertTrue(os.path.isfile(os.path.join(self.app, "releases", self.sha_a, "ops", "check-llm.sh")))

    def test_generated_sites_and_database_survive_two_deploys(self):
        self.assertEqual(self.deploy(self.sha_a).returncode, 0)
        site = os.path.join(self.app, "shared", "output", "salao-u1")
        os.makedirs(site)
        with open(os.path.join(site, "index.html"), "w") as fh:
            fh.write("<h1>site</h1>")
        with open(self.shared("hosting_admin.sqlite"), "w") as fh:
            fh.write("db-content")
        self.set_source_binary(self.sha_b)
        self.assertEqual(self.deploy(self.sha_b).returncode, 0)
        self.assertEqual(self.current(), self.sha_b)
        self.assertTrue(os.path.exists(os.path.join(site, "index.html")))
        with open(self.shared("hosting_admin.sqlite")) as fh:
            self.assertEqual(fh.read(), "db-content")
        # The new release sees the shared output through its symlink.
        link = os.path.join(self.app, "releases", self.sha_b, "ai-landing-engine", "output")
        self.assertTrue(os.path.islink(link))

    def test_candidate_failure_leaves_live_service_untouched(self):
        self.assertEqual(self.deploy(self.sha_a).returncode, 0)
        with open(self.shared(f"FAIL_{self.sha_b}"), "w") as fh:
            fh.write("candidate")
        self.set_source_binary(self.sha_b)
        result = self.deploy(self.sha_b)
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertEqual(self.current(), self.sha_a)
        self.assertFalse(os.path.exists(os.path.join(self.app, "releases", self.sha_b)))
        self.assertEqual(healthz(self.live), "ok")

    def test_failed_switch_rolls_back_to_previous_release(self):
        self.assertEqual(self.deploy(self.sha_a).returncode, 0)
        with open(self.shared(f"FAIL_{self.sha_b}"), "w") as fh:
            fh.write("live")
        self.set_source_binary(self.sha_b)
        result = self.deploy(self.sha_b)
        self.assertEqual(result.returncode, 2, result.stdout + result.stderr)
        self.assertIn("rolled back", result.stdout)
        self.assertEqual(self.current(), self.sha_a)
        self.assertEqual(healthz(self.live), "ok")

    def test_candidate_does_not_receive_the_live_environment(self):
        self.assertEqual(self.deploy(self.sha_a).returncode, 0)
        with open(self.shared(f"env_{self.live + 1}.txt")) as fh:
            candidate_env = fh.read()
        self.assertNotIn("SECRET_FROM_ENV_FILE", candidate_env)

    def test_manual_rollback_returns_to_the_recorded_previous_release(self):
        self.assertEqual(self.deploy(self.sha_a).returncode, 0)
        self.set_source_binary(self.sha_b)
        self.assertEqual(self.deploy(self.sha_b).returncode, 0)
        result = self.rollback()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(self.current(), self.sha_a)
        self.assertEqual(healthz(self.live), "ok")

    def test_deploy_never_reads_the_environment_file_or_writes_the_database(self):
        for script in (DEPLOY, ROLLBACK):
            with open(script, encoding="utf-8") as fh:
                code = "\n".join(line for line in fh if not line.lstrip().startswith("#"))
            self.assertNotIn("edge.env", code, script)
            self.assertNotIn("hosting_admin.sqlite", code, script)

    def test_invalid_sha_is_rejected(self):
        result = subprocess.run(["bash", DEPLOY, "not-a-sha"], env=self.env(),
                                capture_output=True, text=True)
        self.assertEqual(result.returncode, 64)


PG_CONTAINER = os.environ.get("PG_TEST_CONTAINER")
REAL_EDGE = os.path.join(REPO, "edge-host", "edge_host")


@unittest.skipUnless(PG_CONTAINER and os.path.exists(REAL_EDGE), "PG_TEST_CONTAINER and a built edge_host are needed")
class PostgresDeployTests(DeployCase):
    """The database step of ops/deploy-release.sh (openspec: migrate-sqlite-to-postgres, 8.2, 8.4)."""

    def setUp(self):
        super().setUp()
        import uuid
        self.db = "dep_" + uuid.uuid4().hex[:8]
        self.wrap = f"docker exec -i {PG_CONTAINER} psql -U postgres"
        subprocess.run(["docker", "exec", PG_CONTAINER, "psql", "-U", "postgres", "-qAt", "-c", f"CREATE DATABASE {self.db}"], check=True, capture_output=True)
        self.dsn = f"postgresql://postgres:test@localhost:5432/{self.db}"     # as seen from inside the container
        with open(self.shared("deploy.conf"), "w") as fh:
            fh.write(f"HEALTH_PORT={self.live}\nDB_BACKEND=postgres\n")
        self.write_dsn(self.dsn)
        # the source tree carries the Postgres tooling and the project's real migrations and seeds
        os.makedirs(os.path.join(self.source, "ops"), exist_ok=True)
        for f in ("pg_migrate.py", "pg_init.sh"):
            shutil.copy(os.path.join(REPO, "ops", f), os.path.join(self.source, "ops", f))
        shutil.rmtree(os.path.join(self.source, "edge-host", "migrations"))
        shutil.copytree(os.path.join(REPO, "edge-host", "migrations"), os.path.join(self.source, "edge-host", "migrations"))
        shutil.rmtree(os.path.join(self.source, "edge-host", "seeds"))
        shutil.copytree(os.path.join(REPO, "edge-host", "seeds"), os.path.join(self.source, "edge-host", "seeds"))

    def tearDown(self):
        subprocess.run(["docker", "exec", PG_CONTAINER, "psql", "-U", "postgres", "-qAt", "-c", f"DROP DATABASE IF EXISTS {self.db} WITH (FORCE)"], capture_output=True)
        super().tearDown()

    def write_dsn(self, dsn):
        path = self.shared("pg-migrate.dsn")
        with open(path, "w") as fh:
            fh.write(dsn)
        os.chmod(path, 0o600)

    def env(self):
        return {**super().env(), "PSQL": self.wrap, "PG_PSQL": self.wrap, "REAL_EDGE_HOST": REAL_EDGE}

    def q(self, sql):
        r = subprocess.run(["docker", "exec", PG_CONTAINER, "psql", "-U", "postgres", "-d", self.db, "-qAt", "-c", sql], capture_output=True, text=True)
        return r.stdout.strip()

    def test_first_deploy_creates_the_schema_applies_it_once_and_switches(self):
        r = self.deploy(self.sha_a)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(self.current(), self.sha_a)
        self.assertEqual(self.q("select to_regclass('ss_sqlite_schema') is not null"), "t")
        self.assertEqual(self.q("select count(*) from schema_migrations"), str(len(os.listdir(os.path.join(REPO, "edge-host", "migrations")))))
        self.assertGreater(int(self.q("select count(*) from roles")), 0)                     # the seeds ran
        self.assertFalse(os.path.exists(self.shared("hosting_admin.sqlite")), "the candidate must never write the real database")
        self.assertIn("database step ok", open(self.shared("logs", "deploy.log")).read())

    def test_a_later_release_applies_only_its_new_migration(self):
        self.assertEqual(self.deploy(self.sha_a).returncode, 0)
        before = self.q("select count(*) from schema_migrations")
        with open(os.path.join(self.source, "edge-host", "migrations", "990_new_feature.sql"), "w") as fh:
            fh.write("CREATE TABLE IF NOT EXISTS new_feature (id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL);\n")
        self.set_source_binary(self.sha_b)
        r = self.deploy(self.sha_b)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(self.current(), self.sha_b)
        self.assertEqual(int(self.q("select count(*) from schema_migrations")), int(before) + 1)
        self.assertEqual(self.q("select to_regclass('new_feature') is not null"), "t")
        # rolling the code back leaves the (additive) schema as it is, and the old release keeps serving
        self.assertEqual(self.rollback().returncode, 0)
        self.assertEqual(self.current(), self.sha_a)
        self.assertEqual(healthz(self.live), "ok")

    def test_redeploying_the_same_state_changes_nothing(self):
        self.assertEqual(self.deploy(self.sha_a).returncode, 0)
        rows = self.q("select count(*) from schema_migrations")
        self.set_source_binary(self.sha_b)
        self.assertEqual(self.deploy(self.sha_b).returncode, 0)
        self.assertEqual(self.q("select count(*) from schema_migrations"), rows)

    def test_postgres_down_stops_the_deploy_before_the_switch(self):
        self.assertEqual(self.deploy(self.sha_a).returncode, 0)
        self.write_dsn("postgresql://postgres:test@localhost:1/nowhere?connect_timeout=2")
        self.set_source_binary(self.sha_b)
        r = self.deploy(self.sha_b)
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("Postgres does not answer", r.stdout)
        self.assertEqual(self.current(), self.sha_a)
        self.assertEqual(healthz(self.live), "ok")
        self.assertFalse(os.path.exists(os.path.join(self.app, "releases", self.sha_b)))

    def test_a_failing_migration_is_rolled_back_and_the_old_release_keeps_serving(self):
        self.assertEqual(self.deploy(self.sha_a).returncode, 0)
        with open(os.path.join(self.source, "edge-host", "migrations", "990_half.sql"), "w") as fh:
            fh.write("CREATE TABLE IF NOT EXISTS half_done (id INTEGER PRIMARY KEY);\nINSERT INTO table_that_does_not_exist VALUES (1);\n")
        self.set_source_binary(self.sha_b)
        r = self.deploy(self.sha_b)
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertEqual(self.current(), self.sha_a)
        self.assertEqual(healthz(self.live), "ok")
        self.assertEqual(self.q("select to_regclass('half_done') is null"), "t")             # nothing of it was applied
        self.assertEqual(self.q("select count(*) from schema_migrations where version = '990_half.sql'"), "0")

    def test_a_deploy_killed_after_the_schema_step_leaves_the_old_release_and_a_rerun_completes(self):
        self.assertEqual(self.deploy(self.sha_a).returncode, 0)
        with open(os.path.join(self.source, "edge-host", "migrations", "990_new_feature.sql"), "w") as fh:
            fh.write("CREATE TABLE IF NOT EXISTS new_feature (id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL);\n")
        self.set_source_binary(self.sha_b)
        killed = self.run_script(["bash", DEPLOY, self.sha_b], env={**self.env(), "FAKECTL_KILL_PARENT": "1"})
        self.assertNotEqual(killed.returncode, 0)                                             # it never finished
        self.assertEqual(self.q("select to_regclass('new_feature') is not null"), "t")       # the schema step had completed
        self.assertEqual(self.current(), self.sha_a)                                          # but the traffic did not move
        self.assertEqual(healthz(self.live), "ok")
        r = self.deploy(self.sha_b)                                                           # the same deploy, again
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(self.current(), self.sha_b)
        self.assertEqual(self.q("select count(*) from schema_migrations where version = '990_new_feature.sql'"), "1")

    def test_postgres_backend_without_the_dsn_file_is_refused(self):
        os.remove(self.shared("pg-migrate.dsn"))
        r = self.deploy(self.sha_a)
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("not readable", r.stdout)
        self.assertIsNone(self.current())


if __name__ == "__main__":
    unittest.main()
