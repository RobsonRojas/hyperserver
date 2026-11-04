"""Stripe subscriptions (openspec: add-stripe-subscriptions, groups 2-4).

The edge talks to a local stub that behaves like the parts of the Stripe API the platform uses; webhooks are
signed exactly as Stripe signs them. Run from the repository root after building edge-host:
    python3 -m unittest tests.test_stripe
"""

from __future__ import annotations

import hashlib
import hmac
import http.client
import json
import os
import shutil
import tempfile
import threading
import time
import unittest
import urllib.parse
import uuid
from http.server import BaseHTTPRequestHandler, HTTPServer

import sys
sys.path.insert(0, os.path.dirname(__file__))
from test_plans import (BINARY, call, start_edge, stop_edge, ADMIN_USER, ADMIN_PASS)  # noqa: E402

STUB_PORT = int(os.environ.get("TEST_STRIPE_STUB_PORT", "18291"))
EDGE_PORT = int(os.environ.get("TEST_STRIPE_PORT", "18292"))
OFF_PORT = EDGE_PORT + 1
SECRET = "whsec_test_secret"


class Stub:
    """Subscriptions the stub knows, keyed by id; tests change them to simulate what happens at Stripe."""
    subs: dict = {}
    sessions = 0
    down = False
    charges: dict = {}   # charge id -> card fingerprint
    prices: set = {"price_pro", "price_biz"}


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def _send(self, code, obj):
        raw = json.dumps(obj).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def _form(self):
        n = int(self.headers.get("Content-Length") or 0)
        return urllib.parse.parse_qs(self.rfile.read(n).decode(), keep_blank_values=True)

    def _handle(self, method):
        if Stub.down:
            return self._send(500, {"error": {"message": "stub is down"}})
        if not (self.headers.get("Authorization") or "").startswith("Bearer sk_"):
            return self._send(401, {"error": {"message": "bad key"}})
        path = self.path.split("?")[0]
        form = self._form() if method != "GET" else {}
        if path == "/v1/checkout/sessions" and method == "POST":
            Stub.sessions += 1
            return self._send(200, {"id": f"cs_{Stub.sessions}", "url": f"https://checkout.stripe.test/c/{Stub.sessions}"})
        if path == "/v1/billing_portal/sessions" and method == "POST":
            return self._send(200, {"url": "https://billing.stripe.test/p/1"})
        if path == "/v1/balance":
            return self._send(200, {"available": []})
        if path.startswith("/v1/prices/"):
            pid = path.rsplit("/", 1)[1]
            if pid not in Stub.prices:
                return self._send(404, {"error": {"message": "No such price"}})
            return self._send(200, {"id": pid, "active": True, "livemode": False})
        if path.startswith("/v1/charges/"):
            cid = path.rsplit("/", 1)[1]
            return self._send(200, {"id": cid, "payment_method_details": {"card": {"fingerprint": Stub.charges.get(cid, "")}}})
        if path.startswith("/v1/subscriptions/"):
            sid = path.rsplit("/", 1)[1]
            sub = Stub.subs.get(sid)
            if not sub:
                return self._send(404, {"error": {"message": "No such subscription"}})
            if method == "POST":
                if "items[0][price]" in form:
                    sub["items"]["data"][0]["price"]["id"] = form["items[0][price]"][0]
                if "cancel_at_period_end" in form:
                    sub["cancel_at_period_end"] = form["cancel_at_period_end"][0] == "true"
            if method == "DELETE":
                sub["status"] = "canceled"
            return self._send(200, sub)
        return self._send(404, {"error": {"message": "unknown"}})

    def do_GET(self):
        self._handle("GET")

    def do_POST(self):
        self._handle("POST")

    def do_DELETE(self):
        self._handle("DELETE")


def make_sub(sid, account, price, status="active", customer="cus_1"):
    now = int(time.time())
    return {"id": sid, "customer": customer, "status": status, "cancel_at_period_end": False,
            "current_period_start": now, "current_period_end": now + 30 * 86400,
            "metadata": {"account_id": str(account)},
            "items": {"data": [{"id": "si_1", "price": {"id": price}}]}}


def webhook(event, secret=SECRET, ts=None, port=EDGE_PORT):
    payload = json.dumps(event)
    ts = int(time.time()) if ts is None else ts
    sig = hmac.new(secret.encode(), f"{ts}.{payload}".encode(), hashlib.sha256).hexdigest()
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=40)
    conn.request("POST", "/api/webhooks/stripe", body=payload,
                 headers={"Content-Type": "application/json", "Stripe-Signature": f"t={ts},v1={sig}"})
    r = conn.getresponse()
    raw = r.read()
    conn.close()
    return r.status, json.loads(raw) if raw else None


def event(kind, obj, eid=None):
    return {"id": eid or "evt_" + uuid.uuid4().hex[:12], "type": kind, "data": {"object": obj}}


class StripeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if not os.path.isfile(BINARY):
            raise unittest.SkipTest("edge_host binary not found; build it first")
        cls.stub = HTTPServer(("127.0.0.1", STUB_PORT), Handler)
        threading.Thread(target=cls.stub.serve_forever, daemon=True).start()
        cls.workdir = tempfile.mkdtemp(prefix="stripe-")
        env = {"STRIPE_ENABLED": "true", "STRIPE_SECRET_KEY": "sk_test_stub", "STRIPE_WEBHOOK_SECRET": SECRET,
               "STRIPE_API_BASE": f"http://127.0.0.1:{STUB_PORT}", "STRIPE_PRICE_PRO": "price_pro",
               "STRIPE_PRICE_BIZ": "price_biz", "PANEL_URL": "https://panel.test/admin/"}
        cls.proc = start_edge(EDGE_PORT, cls.workdir, env)
        cls.workdir_rl = tempfile.mkdtemp(prefix="stripe-rl-")
        cls.proc_rl = start_edge(OFF_PORT + 1, cls.workdir_rl, dict(env, EDGE_RATE_LIMIT_MAX="30"))
        cls.workdir_off = tempfile.mkdtemp(prefix="stripe-off-")
        cls.proc_off = start_edge(OFF_PORT, cls.workdir_off, {})
        status, login = call("POST", "/api/login", {"username": ADMIN_USER, "password": ADMIN_PASS}, port=EDGE_PORT)
        cls.admin = login["token"]
        for code, price in (("pro", 4900), ("biz", 9900), ("nostripe", 100)):
            call("POST", "/api/admin/plans", {"code": code, "name": code.title()}, cls.admin, port=EDGE_PORT)
            status, data = call("POST", f"/api/admin/plans/{code}/versions",
                                {"price_cents": price, "currency": "BRL", "period_days": 30,
                                 "limits": {"sites": 5}, "features": {"custom_domains": True}}, cls.admin, port=EDGE_PORT)
            assert status == 201, data

    @classmethod
    def tearDownClass(cls):
        stop_edge(cls.proc)
        stop_edge(cls.proc_off)
        stop_edge(cls.proc_rl)
        shutil.rmtree(cls.workdir_rl, ignore_errors=True)
        cls.stub.shutdown()
        shutil.rmtree(cls.workdir, ignore_errors=True)
        shutil.rmtree(cls.workdir_off, ignore_errors=True)

    def setUp(self):
        Stub.down = False

    def account(self, port=EDGE_PORT):
        username = "st" + uuid.uuid4().hex[:10]
        call("POST", "/api/register", {"username": username, "password": "senha12345", "email": username + "@example.test",
                                       "consent": True, "privacy_accepted": True}, port=port)
        status, login = call("POST", "/api/login", {"username": username, "password": "senha12345"}, port=port)
        self.assertEqual(status, 200, login)
        status, me = call("GET", "/api/me", token=login["token"], port=port)
        return login["token"], me["user"]["id"]

    def subscribed(self, plan_price="price_pro", status="active"):
        token, account = self.account()
        sid = "sub_" + uuid.uuid4().hex[:10]
        Stub.subs[sid] = make_sub(sid, account, plan_price, status)
        code, _ = webhook(event("checkout.session.completed", {"client_reference_id": str(account), "subscription": sid,
                                                              "customer": "cus_1"}))
        self.assertEqual(code, 200)
        return token, account, sid

    def mine(self, token):
        status, data = call("GET", "/api/billing/subscription", token=token, port=EDGE_PORT)
        self.assertEqual(status, 200, data)
        return data

    # --- webhook authentication ---
    def test_01_invalid_signature_is_rejected_and_changes_nothing(self):
        token, account = self.account()
        sid = "sub_x" + uuid.uuid4().hex[:6]
        Stub.subs[sid] = make_sub(sid, account, "price_pro")
        ev = event("checkout.session.completed", {"client_reference_id": str(account), "subscription": sid})
        self.assertEqual(webhook(ev, secret="wrong")[0], 400)
        self.assertEqual(webhook(ev, ts=int(time.time()) - 3600)[0], 400)
        conn = http.client.HTTPConnection("127.0.0.1", EDGE_PORT, timeout=20)
        conn.request("POST", "/api/webhooks/stripe", body=json.dumps(ev), headers={"Content-Type": "application/json"})
        self.assertEqual(conn.getresponse().status, 400)
        self.assertNotEqual(self.mine(token)["plan"], "pro")

    # --- checkout ---
    def test_02_checkout_returns_a_hosted_url_and_refuses_bad_plans(self):
        token, _ = self.account()
        status, data = call("POST", "/api/billing/checkout", {"plan": "pro"}, token, port=EDGE_PORT)
        self.assertEqual(status, 200, data)
        self.assertTrue(data["url"].startswith("https://checkout.stripe.test/"))
        self.assertEqual(call("POST", "/api/billing/checkout", {"plan": "nostripe"}, token, port=EDGE_PORT)[0], 400)
        self.assertEqual(call("POST", "/api/billing/checkout", {"plan": "legacy"}, token, port=EDGE_PORT)[0], 400)
        self.assertEqual(call("POST", "/api/billing/checkout", {"plan": "nope"}, token, port=EDGE_PORT)[0], 404)

    def test_03_disabled_integration_answers_503_and_keeps_plans(self):
        token, _ = self.account(port=OFF_PORT)
        self.assertEqual(call("POST", "/api/billing/checkout", {"plan": "pro"}, token, port=OFF_PORT)[0], 503)
        status, data = call("GET", "/api/billing/subscription", token=token, port=OFF_PORT)
        self.assertEqual(status, 200)
        self.assertFalse(data["stripe_enabled"])
        self.assertEqual(data["plan"], "legacy")

    # --- webhook flow ---
    def test_04_checkout_completed_activates_the_plan_and_duplicates_are_ignored(self):
        token, account = self.account()
        sid = "sub_" + uuid.uuid4().hex[:10]
        Stub.subs[sid] = make_sub(sid, account, "price_pro")
        ev = event("checkout.session.completed", {"client_reference_id": str(account), "subscription": sid, "customer": "cus_9"})
        code, body = webhook(ev)
        self.assertEqual((code, body.get("duplicate")), (200, None))
        data = self.mine(token)
        self.assertEqual((data["plan"], data["status"], data["provider"]), ("pro", "active", "stripe"))
        self.assertTrue(data["has_payment_method"])
        code, body = webhook(ev)
        self.assertEqual((code, body.get("duplicate")), (200, True))

    def test_05_failed_payment_then_paid_moves_past_due_and_back(self):
        token, account, sid = self.subscribed()
        Stub.subs[sid]["status"] = "past_due"
        webhook(event("invoice.payment_failed", {"id": "in_" + sid, "subscription": sid, "status": "open", "amount_due": 4900,
                                                  "currency": "brl"}))
        self.assertEqual(self.mine(token)["status"], "past_due")
        Stub.subs[sid]["status"] = "active"
        webhook(event("invoice.paid", {"id": "in_" + sid, "subscription": sid, "status": "paid", "amount_paid": 4900,
                                       "currency": "brl", "hosted_invoice_url": "https://invoice.stripe.test/i"}))
        data = self.mine(token)
        self.assertEqual(data["status"], "active")
        self.assertEqual(len(data["invoices"]), 1)
        self.assertEqual((data["invoices"][0]["status"], data["invoices"][0]["receipt_url"]), ("paid", "https://invoice.stripe.test/i"))

    def test_06_out_of_order_events_converge_to_stripe_state(self):
        token, account, sid = self.subscribed()
        Stub.subs[sid]["status"] = "past_due"
        newer = event("customer.subscription.updated", {"id": sid})
        webhook(newer)
        self.assertEqual(self.mine(token)["status"], "past_due")
        Stub.subs[sid]["status"] = "active"
        older = event("customer.subscription.updated", {"id": sid})
        webhook(older)
        self.assertEqual(self.mine(token)["status"], "active")

    def test_07_stripe_unreachable_leaves_the_event_unapplied_for_retry(self):
        token, account, sid = self.subscribed()
        Stub.subs[sid]["status"] = "past_due"
        Stub.down = True
        ev = event("customer.subscription.updated", {"id": sid})
        self.assertEqual(webhook(ev)[0], 503)
        self.assertEqual(self.mine(token)["status"], "active")
        Stub.down = False
        self.assertEqual(webhook(ev)[0], 200)
        self.assertEqual(self.mine(token)["status"], "past_due")

    def test_08_subscription_deleted_returns_the_account_to_a_fallback_plan(self):
        token, account, sid = self.subscribed()
        Stub.subs[sid]["status"] = "canceled"
        webhook(event("customer.subscription.deleted", {"id": sid}))
        data = self.mine(token)
        self.assertEqual(data["plan"], "legacy")
        self.assertEqual(data["provider"], "none")

    # --- self service ---
    def test_09_change_cancel_and_resume(self):
        token, account, sid = self.subscribed()
        status, data = call("POST", "/api/billing/subscription/change", {"plan": "biz"}, token, port=EDGE_PORT)
        self.assertEqual((status, data["plan"]), (200, "biz"))
        status, data = call("POST", "/api/billing/subscription/cancel", {}, token, port=EDGE_PORT)
        self.assertEqual((status, data["cancel_at_period_end"]), (200, True))
        status, data = call("POST", "/api/billing/subscription/resume", {}, token, port=EDGE_PORT)
        self.assertEqual((status, data["cancel_at_period_end"]), (200, False))
        self.assertEqual(call("POST", "/api/billing/subscription/change", {"plan": "nostripe"}, token, port=EDGE_PORT)[0], 400)

    def test_10_change_with_stripe_down_keeps_local_state(self):
        token, account, sid = self.subscribed()
        Stub.down = True
        self.assertEqual(call("POST", "/api/billing/subscription/change", {"plan": "biz"}, token, port=EDGE_PORT)[0], 502)
        Stub.down = False
        self.assertEqual(self.mine(token)["plan"], "pro")

    def test_11_portal_needs_a_customer_and_opens_for_a_subscriber(self):
        token, _ = self.account()
        self.assertEqual(call("POST", "/api/billing/portal", {}, token, port=EDGE_PORT)[0], 409)
        token, _, _ = self.subscribed()
        status, data = call("POST", "/api/billing/portal", {}, token, port=EDGE_PORT)
        self.assertEqual((status, data["url"]), (200, "https://billing.stripe.test/p/1"))

    def test_12_each_user_sees_only_their_own_subscription(self):
        a_token, a_account, _ = self.subscribed()
        b_token, _ = self.account()
        self.assertEqual(self.mine(a_token)["plan"], "pro")
        self.assertEqual(self.mine(b_token)["plan"], "legacy")

    # --- admin ---
    def test_13_admin_routes_refuse_standard_users(self):
        token, account = self.account()
        for method, path in (("GET", "/api/admin/subscriptions"), ("GET", f"/api/admin/subscriptions/{account}"),
                             ("POST", f"/api/admin/subscriptions/{account}/sync"),
                             ("POST", f"/api/admin/subscriptions/{account}/cancel")):
            status, body = call(method, path, {} if method == "POST" else None, token, port=EDGE_PORT)
            self.assertEqual(status, 403, path)

    def test_14_admin_lists_filters_and_shows_detail(self):
        token, account, sid = self.subscribed()
        Stub.subs[sid]["status"] = "past_due"
        webhook(event("invoice.payment_failed", {"id": "in_" + sid, "subscription": sid, "status": "open", "amount_due": 4900}))
        status, data = call("GET", "/api/admin/subscriptions?status=past_due", token=self.admin, port=EDGE_PORT)
        self.assertEqual(status, 200)
        self.assertIn(account, [r["account"] for r in data["subscriptions"]])
        self.assertTrue(all(r["status"] == "past_due" for r in data["subscriptions"]))
        status, data = call("GET", "/api/admin/subscriptions?q=" + urllib.parse.quote("st"), token=self.admin, port=EDGE_PORT)
        self.assertEqual(status, 200)
        status, detail = call("GET", f"/api/admin/subscriptions/{account}", token=self.admin, port=EDGE_PORT)
        self.assertEqual(status, 200)
        self.assertEqual(detail["subscription"]["status"], "past_due")
        self.assertTrue(detail["events"])
        self.assertEqual(call("GET", "/api/admin/subscriptions/999999", token=self.admin, port=EDGE_PORT)[0], 404)

    def test_15_admin_cannot_set_a_plan_by_hand_on_a_stripe_subscription(self):
        token, account, sid = self.subscribed()
        status, data = call("POST", f"/api/admin/accounts/{account}/subscription", {"plan": "biz"}, self.admin, port=EDGE_PORT)
        self.assertEqual((status, data["code"]), (409, "stripe_managed"))

    def test_16_admin_sync_and_cancel(self):
        token, account, sid = self.subscribed()
        Stub.subs[sid]["status"] = "past_due"
        status, data = call("POST", f"/api/admin/subscriptions/{account}/sync", {}, self.admin, port=EDGE_PORT)
        self.assertEqual((status, data["status"]), (200, "past_due"))
        status, data = call("POST", f"/api/admin/subscriptions/{account}/cancel", {}, self.admin, port=EDGE_PORT)
        self.assertEqual(status, 200, data)
        self.assertEqual(self.mine(token)["provider"], "none")
        plain, plain_account = self.account()
        self.assertEqual(call("POST", f"/api/admin/subscriptions/{plain_account}/sync", {}, self.admin, port=EDGE_PORT)[0], 409)

    # --- event ordering (openspec: fix-stripe-webhook-event-ordering) ---
    def test_17_invoice_before_checkout_is_applied_to_the_right_account(self):
        token, account = self.account()
        sid = "sub_" + uuid.uuid4().hex[:10]
        Stub.subs[sid] = make_sub(sid, account, "price_pro")
        inv = event("invoice.paid", {"id": "in_" + sid, "subscription": sid, "status": "paid", "amount_paid": 4900, "currency": "brl"})
        self.assertEqual(webhook(inv)[0], 200)
        data = self.mine(token)
        self.assertEqual((data["plan"], data["status"]), ("pro", "active"))
        self.assertEqual(len(data["invoices"]), 1)

    def test_18_update_before_creation_uses_the_metadata(self):
        token, account = self.account()
        sid = "sub_" + uuid.uuid4().hex[:10]
        Stub.subs[sid] = make_sub(sid, account, "price_biz")
        self.assertEqual(webhook(event("customer.subscription.updated", {"id": sid}))[0], 200)
        self.assertEqual(self.mine(token)["plan"], "biz")

    def test_19_unresolvable_event_stays_pending_then_applies_and_is_finally_abandoned(self):
        sid = "sub_" + uuid.uuid4().hex[:10]
        orphan = make_sub(sid, 0, "price_pro", customer="cus_orphan_" + uuid.uuid4().hex[:8])
        orphan["metadata"] = {}
        Stub.subs[sid] = orphan
        ev = event("customer.subscription.updated", {"id": sid})
        self.assertEqual(webhook(ev)[0], 503)
        token, account = self.account()
        Stub.subs[sid]["metadata"] = {"account_id": str(account)}
        self.assertEqual(webhook(ev)[0], 200)  # redelivery now resolves it
        self.assertEqual(self.mine(token)["plan"], "pro")
        lost = event("customer.subscription.updated", {"id": "sub_" + uuid.uuid4().hex[:10]})
        codes = [webhook(lost)[0] for _ in range(5)]
        self.assertEqual(codes[:4], [503] * 4)
        self.assertEqual(codes[4], 200)  # abandoned after five attempts: Stripe stops retrying
        status, body = webhook(lost)
        self.assertEqual((status, body.get("duplicate")), (200, True))

    def test_20_sweep_reprocesses_old_pending_events(self):
        import sqlite3
        sid = "sub_" + uuid.uuid4().hex[:10]
        orphan = make_sub(sid, 0, "price_pro", customer="cus_orphan_" + uuid.uuid4().hex[:8])
        orphan["metadata"] = {}
        Stub.subs[sid] = orphan
        ev = event("customer.subscription.updated", {"id": sid})
        self.assertEqual(webhook(ev)[0], 503)
        token, account = self.account()
        Stub.subs[sid]["metadata"] = {"account_id": str(account)}
        db = sqlite3.connect(os.path.join(self.workdir, "hosting_admin.sqlite"), timeout=10)
        db.execute("UPDATE billing_events SET received_at = datetime('now', '-2 hours') WHERE provider_event_id = ?", (ev["id"],))
        db.commit()
        db.close()
        status, data = call("POST", "/api/admin/billing/reconcile", {}, self.admin, port=EDGE_PORT)
        self.assertEqual(status, 200, data)
        self.assertEqual(self.mine(token)["plan"], "pro")
        self.assertEqual(call("POST", "/api/admin/billing/reconcile", {}, token, port=EDGE_PORT)[0], 403)

    # --- rate limits (openspec: limit-rate-on-billing-and-settings-endpoints) ---
    def rl_account(self):
        port = OFF_PORT + 1
        username = "rl" + uuid.uuid4().hex[:10]
        call("POST", "/api/register", {"username": username, "password": "senha12345", "email": username + "@example.test",
                                       "consent": True, "privacy_accepted": True}, port=port)
        return call("POST", "/api/login", {"username": username, "password": "senha12345"}, port=port)[1]["token"]

    def test_21_provider_calling_routes_are_limited_per_user(self):
        port = OFF_PORT + 1
        for code, price in (("pro", 4900),):
            call("POST", "/api/admin/plans", {"code": code, "name": code}, self.rl_admin(), port=port)
            call("POST", f"/api/admin/plans/{code}/versions", {"price_cents": price, "currency": "BRL", "period_days": 30, "limits": {}, "features": {}}, self.rl_admin(), port=port)
        token = self.rl_account()
        codes = [call("POST", "/api/billing/checkout", {"plan": "pro"}, token, port=port)[0] for _ in range(14)]
        self.assertIn(429, codes)
        self.assertEqual(codes[0], 200)
        self.assertEqual(call("POST", "/api/billing/checkout", {"plan": "pro"}, self.rl_account(), port=port)[0], 200)

    def rl_admin(self):
        return call("POST", "/api/login", {"username": ADMIN_USER, "password": ADMIN_PASS}, port=OFF_PORT + 1)[1]["token"]

    def test_22_the_429_carries_a_retry_hint(self):
        token = self.rl_account()
        for _ in range(14):
            conn = http.client.HTTPConnection("127.0.0.1", OFF_PORT + 1, timeout=20)
            conn.request("POST", "/api/billing/portal", body="{}", headers={"Authorization": "Bearer " + token, "Content-Type": "application/json"})
            r = conn.getresponse()
            r.read()
            conn.close()
            if r.status == 429:
                self.assertEqual(r.getheader("Retry-After"), "30")
                return
        self.fail("no 429 within 14 calls")

    # --- observability (openspec: add-billing-and-growth-observability) ---
    def metrics_text(self):
        conn = http.client.HTTPConnection("127.0.0.1", EDGE_PORT, timeout=20)
        conn.request("GET", "/metrics?format=prometheus")
        text = conn.getresponse().read().decode()
        conn.close()
        return text

    def counter(self, text, series):
        import re
        m = re.search(r"^" + re.escape(series) + r" (\d+)$", text, re.M)
        return int(m.group(1)) if m else 0

    def test_23_metrics_expose_flow_counters_and_pending_age(self):
        text = self.metrics_text()
        for needle in ('superserver_billing_events_total{result="applied"}', 'superserver_billing_events_total{result="invalid"}',
                       'superserver_provider_calls_total{result="ok"}', "superserver_billing_events_oldest_pending_age_seconds",
                       "superserver_last_reconcile_timestamp_seconds", "superserver_site_reports_total"):
            self.assertIn(needle, text)

    def test_24_counters_move_and_labels_never_identify_anyone(self):
        import re
        before = self.metrics_text()
        token, account = self.account()
        sid = "sub_" + uuid.uuid4().hex[:10]
        Stub.subs[sid] = make_sub(sid, account, "price_pro")
        ev = event("checkout.session.completed", {"client_reference_id": str(account), "subscription": sid})
        webhook(ev)
        webhook(ev)  # duplicate
        webhook(ev, secret="wrong")  # invalid
        call("POST", "/api/admin/billing/reconcile", {}, self.admin, port=EDGE_PORT)
        after = self.metrics_text()
        for series in ('superserver_billing_events_total{result="applied"}', 'superserver_billing_events_total{result="duplicate"}',
                       'superserver_billing_events_total{result="invalid"}', 'superserver_provider_calls_total{result="ok"}'):
            self.assertGreater(self.counter(after, series), self.counter(before, series), series)
        self.assertGreater(self.counter(after, "superserver_last_reconcile_timestamp_seconds"), 0)
        allowed = {"result", "status", "class", "host", "le", "resource"}  # resource: the four fixed saturation gauges
        for line in after.splitlines():
            if line.startswith("#") or "{" not in line:
                continue
            labels = set(re.findall(r"([a-z_]+)=\"", line.split("}")[0]))
            self.assertTrue(labels <= allowed, line)
        for secret in (sid, "sub_", "evt_"):
            self.assertNotIn(secret, after)
        # The account id is a small number that can equal a counter by chance, so look for it only where an
        # identifier would be: inside a label value.
        label_values = [v for line in after.splitlines() if "{" in line and not line.startswith("#")
                        for v in re.findall(r'="([^"]*)"', line.split("}")[0])]
        self.assertNotIn(str(account), label_values)

if __name__ == "__main__":
    unittest.main()
