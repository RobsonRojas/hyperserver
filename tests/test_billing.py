"""Billing foundation: schema, legacy plan, backfill and immutability (openspec: add-billing-and-reseller, 1.1-1.2).

Runs its own edge in a throwaway directory. No payment provider is involved yet.

Run from the repository root after building edge-host:
    python3 -m unittest tests.test_billing
"""

from __future__ import annotations

import http.client
import json
import os
import shutil
import signal
import sqlite3
import subprocess
import tempfile
import time
import unittest
import uuid

REPO = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
BINARY = os.environ.get("EDGE_BINARY") or os.path.join(REPO, "edge-host", "edge_host")
MIGRATION = os.path.join(REPO, "edge-host", "migrations", "023_billing.sql")
PORT = int(os.environ.get("TEST_BILLING_PORT", "18180"))


def call(method, path, body=None, port=PORT):
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=30)
    conn.request(method, path, body=json.dumps(body) if body is not None else None,
                 headers={"Content-Type": "application/json"})
    response = conn.getresponse()
    raw = response.read()
    conn.close()
    try:
        return response.status, (json.loads(raw) if raw else None)
    except ValueError:
        return response.status, raw.decode("utf-8", "replace")


class BillingTests(unittest.TestCase):
    workdir = ""
    proc = None

    @classmethod
    def setUpClass(cls):
        if not os.path.isfile(BINARY):
            raise unittest.SkipTest(f"edge_host binary not found at {BINARY}; build it first")
        cls.workdir = tempfile.mkdtemp(prefix="billing-")
        env = dict(os.environ, EDGE_PORT=str(PORT), EDGE_DEV_MODE="1", DEPLOY_SECRET="billing-test",
                   EDGE_RATE_LIMIT_MAX="1000", LLM_ENABLED="false")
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
        if cls.proc and cls.proc.poll() is None:
            os.killpg(os.getpgid(cls.proc.pid), signal.SIGTERM)
            cls.proc.wait(timeout=5)
        shutil.rmtree(cls.workdir, ignore_errors=True)

    def db(self):
        return sqlite3.connect(os.path.join(self.workdir, "hosting_admin.sqlite"), timeout=10)

    def register(self):
        username = "bl" + uuid.uuid4().hex[:10]
        status, data = call("POST", "/api/register", {"username": username, "password": "senha12345",
                                                      "email": username + "@example.test", "consent": True,
                                                      "privacy_accepted": True})
        self.assertEqual(status, 201, data)
        return username

    def test_01_the_billing_tables_exist(self):
        db = self.db()
        try:
            tables = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
        finally:
            db.close()
        for name in ["plans", "plan_versions", "subscriptions", "invoices", "payments", "billing_events",
                     "usage_counters", "entitlements_snapshot"]:
            self.assertIn(name, tables)

    def test_02_new_accounts_are_direct_and_on_the_legacy_plan(self):
        username = self.register()
        db = self.db()
        try:
            account_type, parent = db.execute(
                "SELECT account_type, parent_account_id FROM users WHERE username = ?", (username,)).fetchone()
            row = db.execute(
                "SELECT p.code, s.status, s.provider FROM subscriptions s"
                " JOIN plan_versions v ON v.id = s.plan_version_id JOIN plans p ON p.id = v.plan_id"
                " JOIN users u ON u.id = s.account_id WHERE u.username = ?", (username,)).fetchone()
        finally:
            db.close()
        self.assertEqual((account_type, parent), ("direct", 0))
        self.assertEqual(row, ("legacy", "active", "none"))

    def test_03_published_plan_versions_cannot_change(self):
        db = self.db()
        try:
            with self.assertRaises(sqlite3.DatabaseError):
                db.execute("UPDATE plan_versions SET price_cents = 1")
                db.commit()
        finally:
            db.rollback()
            db.close()
        db = self.db()
        try:
            with self.assertRaises(sqlite3.DatabaseError):
                db.execute("DELETE FROM plan_versions")
                db.commit()
        finally:
            db.rollback()
            db.close()

    def test_04_issued_invoices_cannot_be_deleted_or_repriced(self):
        username = self.register()
        db = self.db()
        try:
            account = db.execute("SELECT id FROM users WHERE username = ?", (username,)).fetchone()[0]
            sub = db.execute("SELECT id FROM subscriptions WHERE account_id = ?", (account,)).fetchone()[0]
            db.execute("INSERT INTO invoices (account_id, subscription_id, amount_cents, currency, period_start,"
                       " period_end, status, issued_at) VALUES (?, ?, 4990, 'BRL', '2026-10-01', '2026-11-01',"
                       " 'open', '2026-10-01 00:00:00')", (account, sub))
            db.commit()
            invoice = db.execute("SELECT id FROM invoices WHERE account_id = ?", (account,)).fetchone()[0]
            with self.assertRaises(sqlite3.DatabaseError):
                db.execute("UPDATE invoices SET amount_cents = 1 WHERE id = ?", (invoice,))
                db.commit()
            db.rollback()
            db.execute("UPDATE invoices SET status = 'paid' WHERE id = ?", (invoice,))  # status may change
            db.commit()
            with self.assertRaises(sqlite3.DatabaseError):
                db.execute("DELETE FROM invoices WHERE id = ?", (invoice,))
                db.commit()
        finally:
            db.rollback()
            db.close()

    def test_05_backfill_gives_an_account_without_a_subscription_the_legacy_plan(self):
        username = self.register()
        db = self.db()
        try:
            account = db.execute("SELECT id FROM users WHERE username = ?", (username,)).fetchone()[0]
            db.execute("DELETE FROM subscriptions WHERE account_id = ?", (account,))
            db.commit()
            # The backfill statements of migration 023 (everything after the backfill marker), run again.
            with open(MIGRATION, encoding="utf-8") as fh:
                text = fh.read()
            backfill = text[text.index("-- Backfill (1.2)"):]
            db.executescript(backfill)
            count = db.execute("SELECT COUNT(*) FROM subscriptions WHERE account_id = ?", (account,)).fetchone()[0]
        finally:
            db.close()
        self.assertEqual(count, 1)


if __name__ == "__main__":
    unittest.main()
