"""End-to-end checks for /metrics (openspec: productionize-runtime-p1, 5.1-5.4)."""

import http.client
import json
import os
import shutil
import signal
import subprocess
import tempfile
import time
import unittest

REPO = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
BINARY = os.environ.get("EDGE_BINARY") or os.path.join(REPO, "edge-host", "edge_host")
PORT = int(os.environ.get("TEST_METRICS_PORT", "18099"))


def get(path, host="metrics.example.test"):
    conn = http.client.HTTPConnection("127.0.0.1", PORT, timeout=20)
    conn.request("GET", path, headers={"Host": host})
    response = conn.getresponse()
    body = response.read().decode("utf-8", "replace")
    ctype = response.getheader("Content-Type", "")
    conn.close()
    return response.status, body, ctype


class MetricsTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if not os.path.isfile(BINARY):
            raise unittest.SkipTest(f"edge_host binary not found at {BINARY}; build it first")
        cls.workdir = tempfile.mkdtemp(prefix="metrics-")
        env = dict(os.environ, EDGE_PORT=str(PORT), EDGE_DEV_MODE="1", DEPLOY_SECRET="metrics-test")
        cls.proc = subprocess.Popen([BINARY], cwd=cls.workdir, env=env, stdout=subprocess.DEVNULL,
                                    stderr=subprocess.DEVNULL, preexec_fn=os.setsid)
        deadline = time.time() + 10
        while time.time() < deadline:
            try:
                if get("/healthz")[0] == 200:
                    break
            except OSError:
                time.sleep(0.2)
        else:
            raise RuntimeError("edge_host did not start")
        for _ in range(30):
            get("/healthz")
        for _ in range(3):
            get("/healthz", host="bad host")  # not a valid host label: counted in totals only

    @classmethod
    def tearDownClass(cls):
        if cls.proc.poll() is None:
            os.killpg(os.getpgid(cls.proc.pid), signal.SIGTERM)
            cls.proc.wait(timeout=5)
        shutil.rmtree(cls.workdir, ignore_errors=True)

    def test_json_reports_ordered_percentiles(self):
        status, body, ctype = get("/metrics")
        self.assertEqual(status, 200)
        self.assertIn("application/json", ctype)
        doc = json.loads(body)
        latency = doc["latency_ms"]
        self.assertGreaterEqual(latency["count"], 33)
        self.assertLessEqual(latency["p50"], latency["p95"])
        self.assertLessEqual(latency["p95"], latency["p99"])
        self.assertGreaterEqual(latency["p99"], 0)

    def test_hosts_are_counted_per_host_and_invalid_labels_are_not(self):
        doc = json.loads(get("/metrics")[1])
        self.assertIn("metrics.example.test", doc["hosts"])
        self.assertGreaterEqual(doc["hosts"]["metrics.example.test"]["2xx"], 30)
        self.assertNotIn("bad host", doc["hosts"])

    def test_prometheus_format(self):
        status, body, ctype = get("/metrics?format=prometheus")
        self.assertEqual(status, 200)
        self.assertIn("text/plain", ctype)
        self.assertIn("# TYPE superserver_request_duration_ms histogram", body)
        self.assertIn('superserver_request_duration_ms_bucket{le="+Inf"}', body)
        self.assertIn('superserver_host_requests_total{host="metrics.example.test",class="2xx"}', body)
        self.assertIn("superserver_jobs_queued", body)
        # Bucket counts are cumulative and end at the total count.
        buckets = [int(line.rsplit(" ", 1)[1]) for line in body.splitlines()
                   if line.startswith("superserver_request_duration_ms_bucket")]
        self.assertEqual(buckets, sorted(buckets))
        count = int([line for line in body.splitlines()
                     if line.startswith("superserver_request_duration_ms_count")][0].rsplit(" ", 1)[1])
        self.assertEqual(buckets[-1], count)


if __name__ == "__main__":
    unittest.main()
