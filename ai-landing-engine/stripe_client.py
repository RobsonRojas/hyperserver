"""Minimal Stripe REST client (openspec: add-stripe-subscriptions, 1.3).

Called by the edge as `python3 stripe_client.py <command>` with a JSON object on stdin; prints one JSON object.
No SDK: requests are form-encoded and authenticated with the secret key from STRIPE_SECRET_KEY. Tests point
STRIPE_API_BASE at a local stub. The key is never printed or logged.

Commands: checkout, portal, get-subscription, update-subscription, cancel-subscription, credit-customer.
"""

from __future__ import annotations

import json
import os
import sys
import urllib.error
import urllib.parse
import urllib.request

TIMEOUT = 15


def _flatten(prefix: str, value, out: list) -> None:
    if isinstance(value, dict):
        for k, v in value.items():
            _flatten(f"{prefix}[{k}]" if prefix else str(k), v, out)
    elif isinstance(value, (list, tuple)):
        for i, v in enumerate(value):
            _flatten(f"{prefix}[{i}]", v, out)
    elif isinstance(value, bool):
        out.append((prefix, "true" if value else "false"))
    elif value is not None:
        out.append((prefix, str(value)))


def request(method: str, path: str, params: dict | None = None) -> dict:
    key = os.environ.get("STRIPE_SECRET_KEY", "")
    if not key:
        raise RuntimeError("STRIPE_SECRET_KEY is not set")
    base = os.environ.get("STRIPE_API_BASE", "https://api.stripe.com").rstrip("/")
    pairs: list = []
    _flatten("", params or {}, pairs)
    data = urllib.parse.urlencode(pairs).encode() if method != "GET" else None
    url = base + path + (("?" + urllib.parse.urlencode(pairs)) if method == "GET" and pairs else "")
    req = urllib.request.Request(url, data=data, method=method,
                                 headers={"Authorization": "Bearer " + key,
                                          "Content-Type": "application/x-www-form-urlencoded"})
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT) as resp:
            return json.loads(resp.read() or b"{}")
    except urllib.error.HTTPError as exc:
        try:
            detail = json.loads(exc.read()).get("error", {}).get("message", "")
        except Exception:
            detail = ""
        raise RuntimeError(f"stripe {exc.code}: {detail}"[:300])
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        raise RuntimeError("stripe unreachable") from exc


def checkout(p: dict) -> dict:
    params = {"mode": "subscription", "line_items": [{"price": p["price"], "quantity": 1}],
              "client_reference_id": str(p["account_id"]), "success_url": p["success_url"],
              "cancel_url": p["cancel_url"], "subscription_data": {"metadata": {"account_id": str(p["account_id"])}}}
    if p.get("coupon"):
        params["discounts"] = [{"coupon": p["coupon"]}]
    if p.get("customer"):
        params["customer"] = p["customer"]
    elif p.get("email"):
        params["customer_email"] = p["email"]
    session = request("POST", "/v1/checkout/sessions", params)
    return {"url": session.get("url", ""), "id": session.get("id", "")}


def portal(p: dict) -> dict:
    session = request("POST", "/v1/billing_portal/sessions", {"customer": p["customer"], "return_url": p["return_url"]})
    return {"url": session.get("url", "")}


def get_subscription(p: dict) -> dict:
    return request("GET", "/v1/subscriptions/" + urllib.parse.quote(p["id"], safe=""))


def update_subscription(p: dict) -> dict:
    sub = get_subscription(p)
    params: dict = {}
    if p.get("price"):
        item = sub["items"]["data"][0]["id"]
        params["items"] = [{"id": item, "price": p["price"]}]
        params["proration_behavior"] = "create_prorations"
    if "cancel_at_period_end" in p:
        params["cancel_at_period_end"] = bool(p["cancel_at_period_end"])
    return request("POST", "/v1/subscriptions/" + urllib.parse.quote(p["id"], safe=""), params)


def cancel_subscription(p: dict) -> dict:
    return request("DELETE", "/v1/subscriptions/" + urllib.parse.quote(p["id"], safe=""))


def get_charge(p: dict) -> dict:
    charge = request("GET", "/v1/charges/" + urllib.parse.quote(p["id"], safe=""))
    card = ((charge.get("payment_method_details") or {}).get("card") or {})
    return {"fingerprint": card.get("fingerprint", "")}


def check(p: dict) -> dict:
    """Read-only configuration check: key mode, account reachability and that each given price exists."""
    key = os.environ.get("STRIPE_SECRET_KEY", "")
    mode = "live" if key.startswith(("sk_live_", "rk_live_")) else "test" if key.startswith(("sk_test_", "rk_test_")) else "unknown"
    out = {"mode": mode, "reachable": False, "prices": {}}
    try:
        request("GET", "/v1/balance")
        out["reachable"] = True
    except RuntimeError as exc:
        out["error"] = str(exc)[:200]
        return out
    prices = p.get("prices") or {k[len("STRIPE_PRICE_"):].lower().replace("_", "-"): v for k, v in os.environ.items() if k.startswith("STRIPE_PRICE_") and v}
    for code, price in prices.items():
        try:
            info = request("GET", "/v1/prices/" + urllib.parse.quote(price, safe=""))
            out["prices"][code] = {"ok": True, "active": bool(info.get("active", True)), "livemode": bool(info.get("livemode", False))}
        except RuntimeError as exc:
            out["prices"][code] = {"ok": False, "error": str(exc)[:120]}
    return out


def credit_customer(p: dict) -> dict:
    """Adds credit to the customer's balance (used against the next invoice)."""
    txn = request("POST", "/v1/customers/" + urllib.parse.quote(p["customer"], safe="") + "/balance_transactions",
                  {"amount": -abs(int(p["amount_cents"])), "currency": p.get("currency", "brl").lower(),
                   "description": p.get("description", "Crédito")})
    return {"id": txn.get("id", "")}


COMMANDS = {"get-charge": get_charge, "check": check, "credit-customer": credit_customer, "checkout": checkout, "portal": portal, "get-subscription": get_subscription,
            "update-subscription": update_subscription, "cancel-subscription": cancel_subscription}


def main(argv: list[str]) -> int:
    if len(argv) != 2 or argv[1] not in COMMANDS:
        print(json.dumps({"error": "unknown command"}))
        return 2
    try:
        payload = json.loads(sys.stdin.read() or "{}")
        print(json.dumps(COMMANDS[argv[1]](payload)))
        return 0
    except Exception as exc:  # the edge shows the message, never the key
        print(json.dumps({"error": str(exc)[:300]}))
        return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv))
