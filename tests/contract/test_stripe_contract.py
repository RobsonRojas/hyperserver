"""Provider contract tests against Stripe's TEST mode (openspec: add-stripe-readiness-checks).

Opt-in: skipped unless STRIPE_CONTRACT_KEY is a test-mode key (sk_test_…) and STRIPE_CONTRACT_PRICE / STRIPE_CONTRACT_PRICE_2
are two recurring test-mode price ids. It exercises the same client the edge uses: checkout, portal, plan change, cancel at
period end, resume and cancellation, and deletes the customer it created. Not part of the default suite or of CI.

    STRIPE_CONTRACT_KEY=sk_test_… STRIPE_CONTRACT_PRICE=price_… STRIPE_CONTRACT_PRICE_2=price_… \
        python3 -m unittest discover -s tests/contract -v
"""

from __future__ import annotations

import os
import sys
import unittest

ENGINE = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", "ai-landing-engine"))
sys.path.insert(0, ENGINE)

KEY = os.environ.get("STRIPE_CONTRACT_KEY", "")
PRICE = os.environ.get("STRIPE_CONTRACT_PRICE", "")
PRICE2 = os.environ.get("STRIPE_CONTRACT_PRICE_2", "")


@unittest.skipUnless(KEY.startswith("sk_test_") and PRICE and PRICE2, "set STRIPE_CONTRACT_KEY (sk_test_), STRIPE_CONTRACT_PRICE and STRIPE_CONTRACT_PRICE_2")
class StripeContract(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        os.environ["STRIPE_SECRET_KEY"] = KEY
        os.environ.pop("STRIPE_API_BASE", None)
        import stripe_client
        cls.client = stripe_client
        cls.customer = stripe_client.request("POST", "/v1/customers", {"email": "contract-test@example.test", "metadata": {"purpose": "contract-test"}})["id"]
        stripe_client.request("POST", f"/v1/payment_methods/pm_card_visa/attach", {"customer": cls.customer})
        stripe_client.request("POST", f"/v1/customers/{cls.customer}", {"invoice_settings": {"default_payment_method": "pm_card_visa"}})
        cls.subscription = stripe_client.request("POST", "/v1/subscriptions", {"customer": cls.customer, "items": [{"price": PRICE}]})["id"]

    @classmethod
    def tearDownClass(cls):
        try:
            cls.client.request("DELETE", f"/v1/customers/{cls.customer}")
        except RuntimeError:
            pass

    def test_1_checkout_session_is_hosted(self):
        out = self.client.checkout({"price": PRICE, "account_id": 1, "success_url": "https://example.test/ok", "cancel_url": "https://example.test/no"})
        self.assertTrue(out["url"].startswith("https://checkout.stripe.com/"))

    def test_2_portal_session_opens_for_the_customer(self):
        out = self.client.portal({"customer": self.customer, "return_url": "https://example.test/"})
        self.assertTrue(out["url"].startswith("https://billing.stripe.com/"))

    def test_3_change_plan_then_cancel_at_period_end_resume_and_cancel(self):
        changed = self.client.update_subscription({"id": self.subscription, "price": PRICE2})
        self.assertEqual(changed["items"]["data"][0]["price"]["id"], PRICE2)
        self.assertTrue(self.client.update_subscription({"id": self.subscription, "cancel_at_period_end": True})["cancel_at_period_end"])
        self.assertFalse(self.client.update_subscription({"id": self.subscription, "cancel_at_period_end": False})["cancel_at_period_end"])
        self.assertEqual(self.client.cancel_subscription({"id": self.subscription})["status"], "canceled")


if __name__ == "__main__":
    unittest.main()
