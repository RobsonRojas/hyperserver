"""End-to-end check that the rate limit is global, not per worker (openspec: productionize-runtime-p1,
3.4-3.5). The edge runs 4 workers; every request opens its own connection, so the kernel spreads them
across workers. With a burst of 5 and no refill during the test, exactly 5 requests may pass."""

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
PORT = int(os.environ.get("TEST_RATE_LIMIT_PORT", "18098"))


def call(method, path, body=None):
    conn = http.client.HTTPConnection("127.0.0.1", PORT, timeout=20)
    payload = json.dumps(body) if body is not None else None
    conn.request(method, path, body=payload, headers={"Content-Type": "application/json"})
    response = conn.getresponse()
    raw = response.read()
    conn.close()
    return response.status, raw


class GlobalRateLimitTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if not os.path.isfile(BINARY):
            raise unittest.SkipTest(f"edge_host binary not found at {BINARY}; build it first")
        cls.workdir = tempfile.mkdtemp(prefix="rate-limit-")
        env = dict(os.environ, EDGE_PORT=str(PORT), EDGE_DEV_MODE="1", DEPLOY_SECRET="rate-limit-test",
                   EDGE_RATE_LIMIT_MAX="5", EDGE_RATE_LIMIT_WINDOW_SECONDS="3600")
        cls.proc = subprocess.Popen([BINARY], cwd=cls.workdir, env=env, stdout=subprocess.DEVNULL,
                                    stderr=subprocess.DEVNULL, preexec_fn=os.setsid)
        deadline = time.time() + 10
        while time.time() < deadline:
            try:
                if call("GET", "/healthz")[0] == 200:
                    break
            except OSError:
                time.sleep(0.2)
        else:
            raise RuntimeError("edge_host did not start")

    @classmethod
    def tearDownClass(cls):
        if cls.proc.poll() is None:
            os.killpg(os.getpgid(cls.proc.pid), signal.SIGTERM)
            cls.proc.wait(timeout=5)
        shutil.rmtree(cls.workdir, ignore_errors=True)

    def test_burst_is_shared_across_workers(self):
        statuses = []
        for _ in range(20):
            # An invalid body is still a counted attempt; it is answered 400 when allowed.
            status, _ = call("POST", "/api/register", {"username": "x"})
            statuses.append(status)
        allowed = [s for s in statuses if s != 429]
        self.assertEqual(len(allowed), 5, statuses)
        self.assertEqual(statuses.count(429), 15, statuses)

    def test_rejections_are_visible_in_metrics(self):
        status, raw = call("GET", "/metrics")
        self.assertEqual(status, 200)
        self.assertGreaterEqual(json.loads(raw)["rate_limit_rejections"], 15)


if __name__ == "__main__":
    unittest.main()
