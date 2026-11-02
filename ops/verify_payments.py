#!/usr/bin/env python3
"""Payments readiness checks for `setup-and-deploy.sh verify` (openspec: add-stripe-readiness-checks).

Reads the edge environment file on stdin (so the caller decides who may read it) and prints one line per check:
    PASS <text> | WARN <text> | FAIL <text> | SKIP <text>
Secrets are only checked for format and never printed. Read-only: it retrieves prices and the balance at the provider,
posts an unsigned body to the local webhook route to prove it refuses it, and reads the local metrics.

    python3 verify_payments.py --port 8081 --client /opt/superserver/current/ai-landing-engine/stripe_client.py < edge.env
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import time
import urllib.error
import urllib.request

KEY_RE = re.compile(r"^(sk|rk)_(test|live)_[A-Za-z0-9]{8,}$")
STALE_SECONDS = 2 * 86400


def parse_env(text: str) -> dict[str, str]:
    env: dict[str, str] = {}
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        env[key.strip()] = value.strip().strip('"').strip("'")
    return env


def say(level: str, text: str) -> None:
    print(f"{level} {text}")


def metric(text: str, name: str) -> float | None:
    match = re.search(rf"^{re.escape(name)}(?:\{{[^}}]*\}})? ([0-9.eE+-]+)$", text, re.M)
    return float(match.group(1)) if match else None


def run(env: dict[str, str], port: int, client: str, now: float | None = None) -> None:
    now = time.time() if now is None else now
    if env.get("STRIPE_ENABLED", "").lower() != "true":
        say("SKIP", "payments are disabled (STRIPE_ENABLED is not true): payment checks skipped")
        return
    key = env.get("STRIPE_SECRET_KEY", "")
    match = KEY_RE.match(key)
    if match:
        say("PASS", f"STRIPE_SECRET_KEY has a valid format ({match.group(2)} mode)")
    else:
        say("FAIL", "STRIPE_SECRET_KEY is missing or not a Stripe secret key (sk_test_… or sk_live_…)")
    if env.get("STRIPE_WEBHOOK_SECRET", "").startswith("whsec_"):
        say("PASS", "STRIPE_WEBHOOK_SECRET is set")
    else:
        say("FAIL", "STRIPE_WEBHOOK_SECRET is missing or does not start with whsec_")
    if env.get("PANEL_URL", "").startswith("https://"):
        say("PASS", "PANEL_URL is an https address (checkout returns there)")
    else:
        say("WARN", "PANEL_URL is not set to an https address: the default panel address is used after checkout")
    prices = {k[len("STRIPE_PRICE_"):].lower().replace("_", "-"): v for k, v in env.items() if k.startswith("STRIPE_PRICE_") and v}
    if not prices:
        say("FAIL", "no STRIPE_PRICE_<PLAN> is configured: no plan can be purchased")

    if match and prices:
        child_env = dict(os.environ, STRIPE_SECRET_KEY=key)
        if env.get("STRIPE_API_BASE"):
            child_env["STRIPE_API_BASE"] = env["STRIPE_API_BASE"]
        try:
            done = subprocess.run([sys.executable, "-B", client, "check"], input=json.dumps({"prices": prices}), capture_output=True,
                                  text=True, timeout=60, env=child_env, cwd="/")
            result = json.loads(done.stdout or "{}")
        except (subprocess.SubprocessError, ValueError, OSError):
            result = {}
        if not result.get("reachable"):
            say("FAIL", "the Stripe API is not reachable with this key" + (f" ({result.get('error', '')[:80]})" if result.get("error") else ""))
        else:
            say("PASS", "the Stripe API answers with this key")
            for plan, info in sorted((result.get("prices") or {}).items()):
                if not info.get("ok"):
                    say("FAIL", f"price of plan '{plan}' does not exist at Stripe")
                elif info.get("livemode") != (match.group(2) == "live"):
                    say("FAIL", f"price of plan '{plan}' is a {'live' if info.get('livemode') else 'test'} price but the key is in {match.group(2)} mode")
                elif not info.get("active", True):
                    say("WARN", f"price of plan '{plan}' is archived at Stripe")
                else:
                    say("PASS", f"price of plan '{plan}' exists and matches the key mode")

    try:
        request = urllib.request.Request(f"http://127.0.0.1:{port}/api/webhooks/stripe", data=b"{}", method="POST",
                                         headers={"Content-Type": "application/json"})
        urllib.request.urlopen(request, timeout=5)
        say("FAIL", "the webhook route accepted an unsigned request")
    except urllib.error.HTTPError as exc:
        if exc.code == 400:
            say("PASS", "the webhook route is reachable and refuses unsigned requests (confirm deliveries in the Stripe dashboard)")
        else:
            say("FAIL", f"the webhook route answered {exc.code} to an unsigned request, expected 400")
    except OSError:
        say("FAIL", f"the webhook route is not reachable on port {port}")

    try:
        text = urllib.request.urlopen(f"http://127.0.0.1:{port}/metrics?format=prometheus", timeout=5).read().decode()
    except OSError:
        say("WARN", "metrics are not readable: reconciliation and pending events were not checked")
        return
    last = metric(text, "superserver_last_reconcile_timestamp_seconds") or 0
    if last == 0:
        say("WARN", "no Stripe reconciliation has completed since the last start (it runs daily; normal in the first day)")
    elif now - last > STALE_SECONDS:
        say("WARN", f"the last Stripe reconciliation was {int((now - last) // 86400)} days ago, expected daily")
    else:
        say("PASS", "the Stripe reconciliation ran in the last two days")
    pending_age = metric(text, "superserver_billing_events_oldest_pending_age_seconds") or 0
    if pending_age > 3600:
        say("WARN", f"a Stripe event has been waiting {int(pending_age // 60)} minutes to be applied")
    else:
        say("PASS", "no Stripe event is stuck waiting")
    if env.get("SITE_REPORT_ENABLED", "").lower() == "true":
        report = metric(text, "superserver_last_report_pass_timestamp_seconds") or 0
        if report == 0:
            say("WARN", "no monthly report pass has run since the last start")
        elif now - report > STALE_SECONDS:
            say("WARN", "the monthly report job has not run for more than two days, expected every 6 hours")
        else:
            say("PASS", "the monthly report job is running")


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, required=True)
    parser.add_argument("--client", required=True)
    args = parser.parse_args(argv)
    run(parse_env(sys.stdin.read()), args.port, args.client)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
