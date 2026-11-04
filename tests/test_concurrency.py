"""Concurrency against the platform database (openspec: migrate-sqlite-to-postgres, 6.1, 6.2, 6.4).
Runs on whichever engine EDGE_BINARY selects (tests/run_suite_postgres.sh makes it Postgres), several worker processes
hitting one database at the same time."""
import concurrent.futures as cf
import os
import shutil
import sys
import tempfile
import unittest
import uuid

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from test_plans import BINARY, call, start_edge, stop_edge, ADMIN_USER, ADMIN_PASS  # noqa: E402

PORT = int(os.environ.get("TEST_CONCURRENCY_PORT", "18510"))
THREADS = 12


class Concurrency(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if not os.path.isfile(BINARY):
            raise unittest.SkipTest("edge_host binary not found")
        cls.workdir = tempfile.mkdtemp(prefix="concurrency-")
        cls.proc = start_edge(PORT, cls.workdir, {"ASYNC_GENERATION_CONCURRENCY": "4"})
        cls.admin = call("POST", "/api/login", {"username": ADMIN_USER, "password": ADMIN_PASS}, port=PORT)[1]["token"]

    @classmethod
    def tearDownClass(cls):
        stop_edge(cls.proc)
        shutil.rmtree(cls.workdir, ignore_errors=True)

    def register(self, username, email=None):
        return call("POST", "/api/register", {"username": username, "password": "supersecret1",
                                              "email": email if email is not None else username + "@example.com", "consent": True}, port=PORT)

    def in_parallel(self, fn, n=THREADS):
        with cf.ThreadPoolExecutor(max_workers=n) as pool:
            return list(pool.map(fn, range(n)))

    def test_audit_chain_stays_intact_under_concurrent_writers(self):
        before = call("GET", "/api/moderation/audit", token=self.admin, port=PORT)[1]
        self.assertTrue(before["intact"])
        results = self.in_parallel(lambda i: call("POST", "/api/admin/plans",
                                                  {"code": f"c-{uuid.uuid4().hex[:8]}", "name": f"Plan {i}"}, self.admin, port=PORT)[0], 24)
        self.assertEqual(results, [201] * 24)
        after = call("GET", "/api/moderation/audit", token=self.admin, port=PORT)[1]
        self.assertTrue(after["intact"], "the audit hash chain broke under concurrent appends")
        self.assertEqual(after["rows"] - before["rows"], 24)

    def test_concurrent_signups_of_one_username_create_one_account(self):
        name = "race" + uuid.uuid4().hex[:8]
        statuses = self.in_parallel(lambda i: self.register(name)[0])
        self.assertEqual(statuses.count(201), 1, statuses)
        self.assertTrue(all(s in (201, 409) for s in statuses), statuses)

    def test_concurrent_signups_of_one_email_create_one_account(self):
        email = f"{uuid.uuid4().hex[:10]}@example.com"
        statuses = self.in_parallel(lambda i: self.register("mail" + uuid.uuid4().hex[:8], email)[0])
        self.assertEqual(statuses.count(201), 1, statuses)
        self.assertTrue(all(s in (201, 409) for s in statuses), statuses)

    def test_concurrent_site_creation_never_duplicates_a_domain(self):
        _, _, token = (None, None, self.register("owner" + uuid.uuid4().hex[:8])[1]["token"])
        statuses = self.in_parallel(lambda i: call("POST", "/api/sites", {"name": "Same Name", "template": "landing-page"}, token, port=PORT)[0], 8)
        self.assertTrue(all(s in (201, 403, 409) for s in statuses), statuses)
        _, sites = call("GET", "/api/sites", token=token, port=PORT)
        domains = [s["domain"] for s in (sites["sites"] if isinstance(sites, dict) else sites)]
        self.assertEqual(len(domains), len(set(domains)), domains)
        for d in domains:
            shutil.rmtree(os.path.join(os.path.dirname(BINARY), "..", "ai-landing-engine", "output", d), ignore_errors=True)

    def test_a_queued_job_is_claimed_by_exactly_one_runner(self):
        """Several runner processes poll the queue; each job must run once. Covered end to end by the job tests;
        here the claim itself is hit from many requests at once."""
        token = self.register("jobs" + uuid.uuid4().hex[:8])[1]["token"]
        _, created = call("POST", "/api/sites", {"name": "Jobs", "template": "landing-page"}, token, port=PORT)
        domain = created["site"]["domain"]
        try:
            ids = self.in_parallel(lambda i: call("POST", f"/api/sites/{domain}/generation", {}, token, port=PORT)[1].get("id"), 8)
            self.assertEqual(len({i for i in ids if i}), 1, ids)   # requests while one is waiting coalesce into the same job
        finally:
            shutil.rmtree(os.path.join(os.path.dirname(BINARY), "..", "ai-landing-engine", "output", domain), ignore_errors=True)

    def test_every_queued_job_runs_exactly_once_with_several_runners(self):
        """Four runner processes poll the same queue. A job claimed twice would show attempts == 2 (or two releases)."""
        import time
        token = self.register("runners" + uuid.uuid4().hex[:8])[1]["token"]
        domains = []
        try:
            for i in range(6):
                status, created = call("POST", "/api/sites", {"name": f"Runner {i}", "template": "landing-page"}, token, port=PORT)
                if status != 201:
                    break
                domains.append(created["site"]["domain"])
            self.assertGreaterEqual(len(domains), 3, "could not create enough sites for the test")
            job_ids = []
            for d in domains:
                status, job = call("POST", f"/api/sites/{d}/generation", {}, token, port=PORT)
                self.assertEqual(status, 202, job)
                job_ids.append(job["id"])
            deadline = time.time() + 120
            states = {}
            while time.time() < deadline:
                states = {j: call("GET", f"/api/jobs/{j}", token=token, port=PORT)[1] for j in job_ids}
                if all(v["status"] in ("done", "failed") for v in states.values()):
                    break
                time.sleep(0.5)
            for j, v in states.items():
                self.assertEqual(v["status"], "done", v)
                self.assertEqual(v["attempts"], 1, "job %s ran more than once: %s" % (j, v))
        finally:
            for d in domains:
                shutil.rmtree(os.path.join(os.path.dirname(BINARY), "..", "ai-landing-engine", "output", d), ignore_errors=True)


if __name__ == "__main__":
    unittest.main()
