-- Stripe mirror (openspec: add-stripe-subscriptions, 1.1). Additive.
ALTER TABLE subscriptions ADD COLUMN provider_customer_id TEXT NOT NULL DEFAULT '';
ALTER TABLE subscriptions ADD COLUMN cancel_at_period_end INTEGER NOT NULL DEFAULT 0;
ALTER TABLE invoices ADD COLUMN receipt_url TEXT NOT NULL DEFAULT '';
CREATE INDEX IF NOT EXISTS idx_subscriptions_provider ON subscriptions (provider_subscription_id);
