"""Scale-out building blocks, end to end (openspec: plan-scale-out, groups 1 and 4).

Two edge processes that share one working directory share one database, which is how two nodes of a cluster behave.

    python3 -m unittest tests.test_scale_out
"""

from __future__ import annotations

import http.client
import json
import os
import shutil
import signal
import socket
import sqlite3
import subprocess
import sys
import tempfile
import time
import unittest
import uuid

sys.path.insert(0, os.path.dirname(__file__))
from test_generation_jobs import Edge, OUTPUT, wait_for_status  # noqa: E402
from test_plans import BINARY, call, start_edge, stop_edge  # noqa: E402

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "ai-landing-engine"))
import release_store  # noqa: E402

PORT = int(os.environ.get("TEST_SCALE_PORT", "18530"))


def raw_get(port, path):
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
    conn.request("GET", path)
    response = conn.getresponse()
    body = response.read().decode("utf-8", "replace")
    status = response.status
    conn.close()
    return status, body


def bad_logins(port, count):
    statuses = []
    for _ in range(count):
        statuses.append(call("POST", "/api/login", {"username": "nobody", "password": "x" * 10}, port=port)[0])
    return statuses


class Base(unittest.TestCase):
    def setUp(self):
        if not os.path.isfile(BINARY):
            self.skipTest("edge_host binary not found; build it first")


class SaturationMetricsTests(Base):
    def test_prometheus_exposes_every_saturation_ratio(self):
        workdir = tempfile.mkdtemp(prefix="scale-metrics-")
        proc = start_edge(PORT, workdir, {})
        try:
            status, body = raw_get(PORT, "/metrics?format=prometheus")
            self.assertEqual(status, 200)
            for resource in ("generation_queue", "disk", "cpu", "memory"):
                self.assertIn(f'superserver_saturation_ratio{{resource="{resource}"}}', body)
            self.assertIn("superserver_draining 0", body)
            self.assertIn("superserver_jobs_queued", body)
        finally:
            stop_edge(proc)
            shutil.rmtree(workdir, ignore_errors=True)

    def test_alert_rules_cover_the_three_thresholds_for_every_resource(self):
        path = os.path.join(os.path.dirname(__file__), "..", "ops", "alerts", "capacity.rules.yml")
        with open(path, encoding="utf-8") as fh:
            text = fh.read()
        for level in ("0.70", "0.85", "0.95"):
            self.assertIn(level, text)
        self.assertIn("superserver_saturation_ratio", text)


class SharedRateLimitTests(Base):
    def test_the_limit_holds_across_nodes_only_with_the_shared_backend(self):
        env = {"EDGE_RATE_LIMIT_MAX": "6", "EDGE_RATE_LIMIT_WINDOW_SECONDS": "600"}
        for backend, expect_blocked in (("db", True), ("local", False)):
            workdir = tempfile.mkdtemp(prefix="scale-rate-")
            a = start_edge(PORT + 1, workdir, {**env, "RATE_LIMIT_BACKEND": backend})
            b = start_edge(PORT + 2, workdir, {**env, "RATE_LIMIT_BACKEND": backend})  # the second node: same database
            try:
                statuses = bad_logins(PORT + 1, 5) + bad_logins(PORT + 2, 5)
                blocked = statuses.count(429)
                if expect_blocked:
                    self.assertEqual(blocked, 4, statuses)   # 10 attempts across both nodes, 6 allowed
                else:
                    self.assertEqual(blocked, 0, statuses)   # each node counted alone
            finally:
                stop_edge(a)
                stop_edge(b)
                shutil.rmtree(workdir, ignore_errors=True)

    def test_an_unknown_backend_is_refused_at_start(self):
        for name, value in (("RATE_LIMIT_BACKEND", "redis"), ("METADATA_BACKEND", "mysql")):
            workdir = tempfile.mkdtemp(prefix="scale-backend-")
            env = dict(os.environ, EDGE_PORT=str(PORT + 3), EDGE_DEV_MODE="1", ADMIN_USERNAME="adminx", ADMIN_PASSWORD="adminpass123", **{name: value})
            result = subprocess.run([BINARY], cwd=workdir, env=env, capture_output=True, text=True, timeout=20)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn(name, result.stdout + result.stderr)
            shutil.rmtree(workdir, ignore_errors=True)


    def test_postgres_that_does_not_answer_is_refused_at_start(self):
        workdir = tempfile.mkdtemp(prefix="scale-pg-down-")
        env = dict(os.environ, EDGE_PORT=str(PORT + 3), EDGE_DEV_MODE="1", METADATA_BACKEND="postgres",
                   PG_DSN="postgresql://nobody:x@127.0.0.1:1/none?connect_timeout=2")
        result = subprocess.run([BINARY], cwd=workdir, env=env, capture_output=True, text=True, timeout=20)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("METADATA_BACKEND=postgres", result.stdout + result.stderr)
        shutil.rmtree(workdir, ignore_errors=True)


class DrainTests(Base):
    def test_sigterm_drains_without_cutting_a_request_in_flight(self):
        workdir = tempfile.mkdtemp(prefix="scale-drain-")
        proc = start_edge(PORT + 4, workdir, {"DRAIN_GRACE_SECONDS": "3"})
        try:
            self.assertEqual(raw_get(PORT + 4, "/healthz")[0], 200)
            # A request that is half sent when the signal arrives.
            sock = socket.create_connection(("127.0.0.1", PORT + 4), timeout=10)
            sock.sendall(b"GET /api/templates HTTP/1.1\r\nHost: x\r\n")
            time.sleep(0.4)
            os.kill(proc.pid, signal.SIGTERM)  # only the master: it passes the drain on
            time.sleep(0.6)
            # During the grace period the node says it is leaving and still answers.
            status, body = raw_get(PORT + 4, "/healthz")
            self.assertEqual((status, body), (503, "draining"))
            self.assertEqual(raw_get(PORT + 4, "/api/templates")[0], 200)
            self.assertIn("superserver_draining 1", raw_get(PORT + 4, "/metrics?format=prometheus")[1])
            # The request in flight completes.
            sock.sendall(b"Connection: close\r\n\r\n")
            data = b""
            while True:
                chunk = sock.recv(65536)
                if not chunk:
                    break
                data += chunk
            sock.close()
            self.assertTrue(data.startswith(b"HTTP/1.1 200"), data[:80])
            # And the node leaves once the grace period is over.
            self.assertEqual(proc.wait(timeout=20), 0)
        finally:
            if proc.poll() is None:
                os.killpg(os.getpgid(proc.pid), signal.SIGKILL)
            shutil.rmtree(workdir, ignore_errors=True)

    def test_default_drain_exits_promptly(self):
        workdir = tempfile.mkdtemp(prefix="scale-drain2-")
        proc = start_edge(PORT + 5, workdir, {})
        try:
            started = time.time()
            os.killpg(os.getpgid(proc.pid), signal.SIGTERM)
            proc.wait(timeout=10)
            self.assertLess(time.time() - started, 5)
        finally:
            if proc.poll() is None:
                os.killpg(os.getpgid(proc.pid), signal.SIGKILL)
            shutil.rmtree(workdir, ignore_errors=True)


class SiteLockTests(Base):
    def test_a_publisher_waits_while_another_node_holds_the_site_and_recovers_when_the_lease_ends(self):
        edge = Edge(PORT + 6, {"JOB_MAX_ATTEMPTS": "6"})
        domain = None
        try:
            token, domain = edge.owner()
            conn = sqlite3.connect(os.path.join(edge.workdir, "hosting_admin.sqlite"), timeout=10)
            conn.execute("INSERT OR REPLACE INTO locks VALUES (?, 'other-node', 7, ?)", (f"site:{domain}", int(time.time()) + 3600))
            conn.commit()
            _, job, _ = edge.call("POST", f"/api/sites/{domain}/generation", {}, token)
            time.sleep(3.5)
            _, state, _ = edge.call("GET", f"/api/jobs/{job['id']}", token=token)
            self.assertNotEqual(state["status"], "done", state)   # the other node holds the site: nothing was published
            self.assertIn("another node", state.get("error", ""))
            conn.execute("UPDATE locks SET expires_at = 1 WHERE resource = ?", (f"site:{domain}",))  # its lease ends
            conn.commit()
            done = wait_for_status(edge, token, job["id"], {"done", "failed"}, timeout=60)
            self.assertEqual(done["status"], "done", done)
            row = conn.execute("SELECT owner, fencing_token, expires_at FROM locks WHERE resource = ?", (f"site:{domain}",)).fetchone()
            self.assertNotEqual(row[0], "other-node")
            self.assertEqual(row[1], 8)       # the takeover raised the token
            self.assertEqual(row[2], 0)       # and the lease was released after the render
            conn.close()
        finally:
            edge.stop()
            if domain:
                shutil.rmtree(os.path.join(OUTPUT, domain), ignore_errors=True)


class DegradationTests(Base):
    def test_new_work_is_shed_published_sites_keep_serving_and_recovery_is_automatic(self):
        edge = Edge(PORT + 7, {"JOB_QUEUE_MAX": "2", "JOB_MAX_ATTEMPTS": "30"})
        domains = []
        try:
            token, first = edge.owner()
            domains.append(first)
            sites = [first]
            for _ in range(2):  # more sites for the same owner
                _, extra, _ = edge.call("POST", "/api/sites", {"name": "Extra", "template": "salon"}, token)
                sites.append(extra["site"]["domain"])
            domains += sites[1:]
            conn = sqlite3.connect(os.path.join(edge.workdir, "hosting_admin.sqlite"), timeout=10)
            for d in sites:  # another node is publishing each site, so no job can run yet
                conn.execute("INSERT OR REPLACE INTO locks VALUES (?, 'other-node', 3, ?)", (f"site:{d}", int(time.time()) + 3600))
            conn.commit()
            statuses = [edge.call("POST", f"/api/sites/{d}/generation", {}, token)[0] for d in sites]
            self.assertEqual(statuses, [202, 202, 503])  # the third request is shed with an explicit answer
            # While the queue is full every new request is refused with an explicit Retry-After. A runner that has just picked a
            # job up (it is "running", so not counted) and is about to hand it back can open a gap of a few milliseconds in which
            # one request is accepted; so look at the refusal itself, and allow a few tries to land outside that gap.
            refused = None
            for _ in range(6):
                status, _, headers = edge.call("POST", f"/api/sites/{sites[2]}/generation", {}, token)
                if status == 503:
                    refused = headers
                    break
                time.sleep(0.3)
            self.assertIsNotNone(refused, "the full queue never refused a request")
            self.assertEqual(refused.get("retry-after"), "30")
            # Published sites are still served while work is being shed.
            for d in sites:
                self.assertEqual(raw_get(edge.port, f"/site/{d}/index.html")[0], 200)
            # Pressure ends: the same request is accepted again, with no restart.
            conn.execute("UPDATE locks SET expires_at = 1")
            conn.commit()
            deadline = time.time() + 60
            accepted = 0
            while time.time() < deadline:
                accepted = edge.call("POST", f"/api/sites/{sites[2]}/generation", {}, token)[0]
                if accepted == 202:
                    break
                time.sleep(1)
            self.assertEqual(accepted, 202)
            conn.close()
        finally:
            edge.stop()
            for d in domains:
                shutil.rmtree(os.path.join(OUTPUT, d), ignore_errors=True)


class UploadedSiteReplicationTests(Base):
    def test_upload_edit_and_delete_reach_a_second_node(self):
        store_dir = tempfile.mkdtemp(prefix="scale-releases-")
        node_b = tempfile.mkdtemp(prefix="scale-node-b-")
        edge = Edge(PORT + 8, {"RELEASES_ENABLED": "1", "STORAGE_BACKEND": "local",
                               "RELEASES_DIR": store_dir, "LLM_ENABLED": "false"})
        domain = None
        try:
            username = "sc" + uuid.uuid4().hex[:10]
            edge.call("POST", "/api/register", {"username": username, "password": "senha12345",
                                                 "email": username + "@example.test", "consent": True,
                                                 "privacy_accepted": True})
            status, login, _ = edge.call("POST", "/api/login", {"username": username, "password": "senha12345"})
            self.assertEqual(status, 200, login)
            token = login["token"]

            status, uploaded, _ = edge.call("POST", "/api/sites/upload", {
                "name": "Replicated upload",
                "files": [{"path": "index.html", "content": "<html><body><h1>Before edit</h1></body></html>"}],
            }, token)
            self.assertEqual(status, 201, uploaded)
            self.assertIn("release_id", uploaded)
            domain = uploaded["site"]["domain"]
            store = release_store.LocalStorage(store_dir)
            self.assertEqual(release_store.sync_domain(store, node_b, domain), "synced")
            self.assertIn("Before edit", self._read(node_b, domain))

            # An agent edit publishes a new release, and the second node follows on its next sync.
            status, edited, _ = edge.call("POST", "/api/agent", {
                "domain": domain,
                "instruction": 'substitua "Before edit" por "After edit"',
            }, token)
            self.assertEqual(status, 200, edited)
            self.assertIn("release_id", edited["result"])
            self.assertEqual(release_store.sync_domain(store, node_b, domain), "synced")
            self.assertIn("After edit", self._read(node_b, domain))

            # Deleting the site removes its releases, and the next sync drops the stale local copy.
            status, _, _ = edge.call("DELETE", f"/api/sites/{domain}", token=token)
            self.assertEqual(status, 200)
            self.assertIsNone(release_store.read_pointer(store, domain))
            self.assertEqual(release_store.list_releases(store, domain), [])
            self.assertEqual(release_store.sync_all(store, node_b).get(domain), "removed")
            self.assertFalse(os.path.isdir(os.path.join(node_b, domain)))
        finally:
            edge.stop()
            if domain:
                shutil.rmtree(os.path.join(OUTPUT, domain), ignore_errors=True)
            shutil.rmtree(store_dir, ignore_errors=True)
            shutil.rmtree(node_b, ignore_errors=True)

    @staticmethod
    def _read(node, domain):
        with open(os.path.join(node, domain, "index.html"), encoding="utf-8") as fh:
            return fh.read()


if __name__ == "__main__":
    unittest.main()
