#pragma once

// Stripe subscriptions (openspec: add-stripe-subscriptions).
//
// The Stripe API is reached through ai-landing-engine/stripe_client.py (no card data, no SDK). This file holds
// what must stay in the edge: webhook signature verification, idempotent event recording, and converging the
// local subscription to the state Stripe reports. Stripe is the source of truth: events only say "look again",
// so duplicates and out-of-order delivery cannot leave the account in a stale state.

#include <openssl/crypto.h>
#include <openssl/evp.h>
#include <openssl/hmac.h>

#include <cstdlib>
#include <string>
#include <vector>

#include "abuse.h"
#include "api.h"
#include "store.h"
#include "billing.h"
#include "jobs.h"

using json = nlohmann::json;

namespace routes {
inline void write_entitlements_snapshot(store::Handle db, long long account);
}
namespace growth {
inline void on_invoice_paid(store::Handle db, long long account, const std::string& provider_invoice_id, long long amount_cents, const std::string& charge_id);  // referral and affiliate hooks, see growth.h
inline void on_invoice_refunded(store::Handle db, const std::string& provider_invoice_id);
inline void queue_badge_refresh(store::Handle db, long long account);
}

namespace stripe {

inline bool enabled() {
    const char* v = std::getenv("STRIPE_ENABLED");
    return v && std::string(v) == "true";
}

inline std::string env_or(const char* name, const std::string& fallback = "") {
    const char* v = std::getenv(name);
    return v && *v ? std::string(v) : fallback;
}

// STRIPE_PRICE_<CODE>, with '-' written as '_' and upper case: plan "pro-plus" -> STRIPE_PRICE_PRO_PLUS.
inline std::string price_for_plan(const std::string& code) {
    std::string name = "STRIPE_PRICE_";
    for (char c : code) name += c == '-' ? '_' : static_cast<char>(std::toupper(static_cast<unsigned char>(c)));
    return env_or(name.c_str());
}

inline std::string hex(const unsigned char* data, size_t n) {
    static const char* digits = "0123456789abcdef";
    std::string out;
    for (size_t i = 0; i < n; ++i) { out += digits[data[i] >> 4]; out += digits[data[i] & 15]; }
    return out;
}

// Stripe-Signature: t=<epoch>,v1=<hex hmac of "t.payload">[,v1=...]. Valid when one v1 matches and the
// timestamp is within the tolerance (default 300 s) of `now`.
inline bool verify_signature(const std::string& payload, const std::string& header, const std::string& secret,
                             long long now, long long tolerance = 300) {
    if (secret.empty() || header.empty()) return false;
    long long ts = 0;
    std::vector<std::string> candidates;
    size_t pos = 0;
    while (pos <= header.size()) {
        size_t comma = header.find(',', pos);
        std::string part = header.substr(pos, comma == std::string::npos ? std::string::npos : comma - pos);
        if (part.rfind("t=", 0) == 0) { try { ts = std::stoll(part.substr(2)); } catch (...) { return false; } }
        else if (part.rfind("v1=", 0) == 0) candidates.push_back(part.substr(3));
        if (comma == std::string::npos) break;
        pos = comma + 1;
    }
    if (ts == 0 || candidates.empty()) return false;
    long long skew = now > ts ? now - ts : ts - now;
    if (skew > tolerance) return false;
    std::string signed_payload = std::to_string(ts) + "." + payload;
    unsigned char mac[EVP_MAX_MD_SIZE];
    unsigned int len = 0;
    HMAC(EVP_sha256(), secret.data(), static_cast<int>(secret.size()),
         reinterpret_cast<const unsigned char*>(signed_payload.data()), signed_payload.size(), mac, &len);
    std::string expected = hex(mac, len);
    for (const auto& c : candidates)
        if (c.size() == expected.size() && CRYPTO_memcmp(c.data(), expected.data(), expected.size()) == 0) return true;
    return false;
}

// Runs one stripe_client.py command. Returns the parsed JSON; on failure `error` is set (never the key).
inline json call(const std::string& command, const json& payload, std::string& error) {
    std::string engine = api::engine_dir();
    if (engine.empty()) { error = "payment provider is not available"; return json::object(); }
    int rc = -1;
    std::string out = api::run_process({"python3", engine + "/stripe_client.py", command}, 25, rc, 256 * 1024, payload.dump());
    json parsed = json::parse(out, nullptr, false);
    if (parsed.is_discarded() || !parsed.is_object()) { error = "payment provider did not answer"; return json::object(); }
    if (rc != 0 || parsed.contains("error")) { api::flow_add(api::kProviderError); error = parsed.value("error", "payment provider error"); return json::object(); }
    api::flow_add(api::kProviderOk);
    return parsed;
}

inline std::string text(const store::Stmt& st, int col) { return st.text(col); }

// Local plan version for a Stripe price id: the current version of the plan whose STRIPE_PRICE_* matches.
inline bool plan_for_price(store::Handle db, const std::string& price, long long& version_id, std::string& code) {
    if (price.empty()) return false;
    store::Stmt st;
    st.prepare(db, "SELECT p.code, v.id FROM plans p JOIN plan_versions v ON v.plan_id = p.id"
                           " WHERE p.code <> 'legacy' AND v.version = (SELECT MAX(version) FROM plan_versions WHERE plan_id = p.id)");
    bool found = false;
    while (st.row()) {
        std::string c = text(st, 0);
        if (price_for_plan(c) == price) { code = c; version_id = st.i64(1); found = true; break; }
    }
    st.finalize();
    return found;
}

inline std::string map_status(const std::string& s) {
    if (s == "active") return "active";
    if (s == "trialing") return "trialing";
    if (s == "past_due") return "past_due";
    if (s == "unpaid") return "suspended";
    if (s == "canceled" || s == "incomplete_expired") return "canceled";
    return "";  // incomplete, paused: no change
}

inline long long json_int(const json& j, const char* key, long long fallback = 0) {
    return j.contains(key) && j[key].is_number_integer() ? j[key].get<long long>() : fallback;
}

// The period moved into the item in recent API versions; read either place.
inline long long period_field(const json& sub, const char* key) {
    long long v = json_int(sub, key);
    if (v) return v;
    if (sub.contains("items") && sub["items"].contains("data") && sub["items"]["data"].is_array() &&
        !sub["items"]["data"].empty()) return json_int(sub["items"]["data"][0], key);
    return 0;
}

inline long long local_subscription(store::Handle db, long long account, std::string* provider_id = nullptr) {
    store::Stmt st;
    st.prepare(db, "SELECT id, provider_subscription_id FROM subscriptions WHERE account_id = ? AND status <> 'canceled'"
                           " ORDER BY id DESC LIMIT 1");
    st.bind(1, account);
    long long id = 0;
    if (st.row()) { id = st.i64(0); if (provider_id) *provider_id = text(st, 1); }
    st.finalize();
    return id;
}

inline long long account_for_stripe_subscription(store::Handle db, const std::string& stripe_id) {
    if (stripe_id.empty()) return 0;
    store::Stmt st;
    st.prepare(db, "SELECT account_id FROM subscriptions WHERE provider_subscription_id = ? ORDER BY id DESC LIMIT 1");
    st.bind(1, stripe_id);
    long long account = st.row() ? st.i64(0) : 0;
    st.finalize();
    return account;
}

inline void bind_text(store::Stmt& st, int i, const std::string& s) { st.bind(i, s); }

// Gives a canceled account a fallback plan: "free" when the catalogue has one, otherwise the legacy plan.
inline void assign_fallback(store::Handle db, long long account) {
    std::string now = api::now_string();
    store::Stmt st;
    st.prepare(db, "INSERT INTO subscriptions (account_id, plan_version_id, status, period_start, period_end, provider, created_at, updated_at)"
        " SELECT ?, v.id, 'active', ?, '9999-12-31 23:59:59', 'none', ?, ? FROM plans p"
        " JOIN plan_versions v ON v.plan_id = p.id AND v.version = (SELECT MAX(version) FROM plan_versions WHERE plan_id = p.id)"
        " WHERE p.code = COALESCE((SELECT code FROM plans WHERE code = 'free'), 'legacy')");
    st.bind(1, account);
    bind_text(st, 2, now); bind_text(st, 3, now); bind_text(st, 4, now);
    st.run();
    st.finalize();
}

// Converges the account's local subscription to what Stripe reports. Returns the local status it ended in
// ("" when nothing was changed, e.g. an unknown price or a stale subscription).
inline std::string sync_subscription(store::Handle db, long long account, const json& sub) {
    std::string stripe_id = sub.value("id", "");
    std::string status = map_status(sub.value("status", ""));
    if (stripe_id.empty() || status.empty()) return "";
    std::string current_provider;
    long long current = local_subscription(db, account, &current_provider);
    std::string now = api::now_string();
    store::Stmt st;

    if (status == "canceled") {
        if (!current || current_provider != stripe_id) return "";  // an older subscription ending: nothing to do
        st.prepare(db, "UPDATE subscriptions SET status = 'canceled', cancel_at_period_end = 0, updated_at = ? WHERE id = ?");
        bind_text(st, 1, now); st.bind(2, current);
        st.run(); st.finalize();
        assign_fallback(db, account);
        routes::write_entitlements_snapshot(db, account);
        growth::queue_badge_refresh(db, account);
        abuse::append_audit(db, 0, "stripe_subscription_canceled", "account-" + std::to_string(account), stripe_id);
        return "canceled";
    }

    std::string price;
    if (sub.contains("items") && sub["items"].contains("data") && sub["items"]["data"].is_array() && !sub["items"]["data"].empty() &&
        sub["items"]["data"][0].contains("price"))
        price = sub["items"]["data"][0]["price"].value("id", "");
    long long version_id = 0;
    std::string plan_code;
    if (!plan_for_price(db, price, version_id, plan_code)) return "";

    long long start = period_field(sub, "current_period_start"), end = period_field(sub, "current_period_end");
    std::string period_start = start ? api::format_epoch(start) : now;
    std::string period_end = end ? api::format_epoch(end) : "9999-12-31 23:59:59";
    std::string grace = status == "past_due" ? api::format_epoch(api::now_epoch() + billing::grace_seconds()) : "";
    std::string customer = sub.value("customer", "");
    int cancel_flag = sub.value("cancel_at_period_end", false) ? 1 : 0;

    store::begin_write(db);
    if (current && (current_provider == stripe_id || current_provider.empty())) {
        st.prepare(db, "UPDATE subscriptions SET plan_version_id = ?, status = ?, period_start = ?, period_end = ?, grace_until = ?,"
            " provider = 'stripe', provider_subscription_id = ?, provider_customer_id = ?, cancel_at_period_end = ?, updated_at = ?"
            " WHERE id = ?");
        st.bind(1, version_id);
        bind_text(st, 2, status); bind_text(st, 3, period_start); bind_text(st, 4, period_end); bind_text(st, 5, grace);
        bind_text(st, 6, stripe_id); bind_text(st, 7, customer);
        st.bind(8, cancel_flag); bind_text(st, 9, now); st.bind(10, current);
        st.run(); st.finalize();
    } else {
        st.prepare(db, "UPDATE subscriptions SET status = 'canceled', updated_at = ? WHERE account_id = ? AND status <> 'canceled'");
        bind_text(st, 1, now); st.bind(2, account);
        st.run(); st.finalize();
        st.prepare(db, "INSERT INTO subscriptions (account_id, plan_version_id, status, period_start, period_end, grace_until, provider,"
            " provider_subscription_id, provider_customer_id, cancel_at_period_end, created_at, updated_at)"
            " VALUES (?, ?, ?, ?, ?, ?, 'stripe', ?, ?, ?, ?, ?)");
        st.bind(1, account); st.bind(2, version_id);
        bind_text(st, 3, status); bind_text(st, 4, period_start); bind_text(st, 5, period_end); bind_text(st, 6, grace);
        bind_text(st, 7, stripe_id); bind_text(st, 8, customer);
        st.bind(9, cancel_flag); bind_text(st, 10, now); bind_text(st, 11, now);
        st.run(); st.finalize();
    }
    routes::write_entitlements_snapshot(db, account);
    growth::queue_badge_refresh(db, account);
    abuse::append_audit(db, 0, "stripe_subscription_sync", "account-" + std::to_string(account), plan_code + " " + status);
    store::commit(db);
    return status;
}

// Records an invoice event (paid or failed) against the account's local subscription.
inline void record_invoice(store::Handle db, long long account, const json& inv) {
    std::string provider_id = inv.value("id", "");
    if (provider_id.empty()) return;
    long long sub = local_subscription(db, account);
    if (!sub) return;
    std::string status = inv.value("status", "") == "paid" ? "paid" : (inv.value("status", "") == "void" ? "void" :
                         (inv.value("status", "") == "uncollectible" ? "uncollectible" : "open"));
    long long amount = json_int(inv, "amount_paid") ? json_int(inv, "amount_paid") : json_int(inv, "amount_due");
    std::string currency = inv.value("currency", "brl");
    for (auto& c : currency) c = static_cast<char>(std::toupper(static_cast<unsigned char>(c)));
    std::string receipt = inv.value("hosted_invoice_url", "");
    long long ps = json_int(inv, "period_start"), pe = json_int(inv, "period_end");
    std::string now = api::now_string();
    store::Stmt st;
    st.prepare(db, "SELECT id FROM invoices WHERE provider_invoice_id = ?");
    bind_text(st, 1, provider_id);
    long long existing = st.row() ? st.i64(0) : 0;
    st.finalize();
    if (existing) {
        st.prepare(db, "UPDATE invoices SET status = ?, receipt_url = ? WHERE id = ?");
        bind_text(st, 1, status); bind_text(st, 2, receipt); st.bind(3, existing);
    } else {
        st.prepare(db, "INSERT INTO invoices (account_id, subscription_id, amount_cents, currency, period_start, period_end,"
                               " status, provider_invoice_id, issued_at, receipt_url) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)");
        st.bind(1, account); st.bind(2, sub); st.bind(3, amount);
        bind_text(st, 4, currency); bind_text(st, 5, ps ? api::format_epoch(ps) : now); bind_text(st, 6, pe ? api::format_epoch(pe) : now);
        bind_text(st, 7, status); bind_text(st, 8, provider_id); bind_text(st, 9, now); bind_text(st, 10, receipt);
    }
    st.run();
    st.finalize();
    if (status == "paid" && amount > 0) growth::on_invoice_paid(db, account, provider_id, amount, inv.value("charge", ""));
}

inline std::string account_email(store::Handle db, long long account) {
    store::Stmt st;
    st.prepare(db, "SELECT COALESCE(email, '') FROM users WHERE id = ?");
    st.bind(1, account);
    std::string email = st.row() ? text(st, 0) : "";
    st.finalize();
    return email;
}

inline void notify(store::Handle db, long long account, const std::string& subject, const std::string& body) {
    std::string email = account_email(db, account), engine = api::engine_dir();
    if (email.empty() || engine.empty()) return;
    int rc = -1;
    api::run_process({"python3", engine + "/mailer.py", "--to", email, "--subject", subject, "--body", body}, 10, rc);
}

inline long long account_from_customer(store::Handle db, const std::string& customer) {
    if (customer.empty()) return 0;
    store::Stmt st;
    st.prepare(db, "SELECT account_id FROM subscriptions WHERE provider_customer_id = ? ORDER BY id DESC LIMIT 1");
    bind_text(st, 1, customer);
    long long account = st.row() ? st.i64(0) : 0;
    st.finalize();
    return account;
}

// Applies one verified event. Returns false when it could not be applied, either because Stripe was unreachable
// or because the account could not be resolved yet (the event then stays pending and is retried: Stripe does not
// guarantee delivery order, so an invoice can arrive before the checkout that created the subscription).
inline bool process_event(store::Handle db, const json& event) {
    std::string type = event.value("type", "");
    if (!event.contains("data") || !event["data"].contains("object")) return true;
    const json& object = event["data"]["object"];
    std::string stripe_sub, error;
    long long account = 0;
    if (type == "checkout.session.completed") {
        stripe_sub = object.value("subscription", "");
        try { account = std::stoll(object.value("client_reference_id", "0")); } catch (...) { account = 0; }
    } else if (type.rfind("customer.subscription.", 0) == 0) {
        stripe_sub = object.value("id", "");
    } else if (type == "invoice.paid" || type == "invoice.payment_failed") {
        stripe_sub = object.value("subscription", "");
    } else if (type == "charge.refunded") {
        growth::on_invoice_refunded(db, object.value("invoice", ""));
        return true;
    } else {
        return true;  // not an event this integration uses
    }
    if (stripe_sub.empty()) return true;  // not a subscription event (for example a one-off payment)
    if (!account) account = account_for_stripe_subscription(db, stripe_sub);
    // The current state is always read from Stripe, never taken from the event.
    json sub = call("get-subscription", json{{"id", stripe_sub}}, error);
    if (sub.empty()) return false;
    if (!account && sub.contains("metadata") && sub["metadata"].is_object()) {
        try { account = std::stoll(sub["metadata"].value("account_id", "0")); } catch (...) { account = 0; }
    }
    if (!account) account = account_from_customer(db, sub.value("customer", ""));
    if (!account) return false;  // unresolved: stay pending
    sync_subscription(db, account, sub);
    if (type == "invoice.paid" || type == "invoice.payment_failed") record_invoice(db, account, object);
    if (type == "invoice.payment_failed")
        notify(db, account, "Falha no pagamento da assinatura",
               "Não conseguimos cobrar a sua assinatura. Atualize o método de pagamento em Minha assinatura para evitar a suspensão.");
    return true;
}

// Records the raw event before processing; returns 0 = new, 1 = already applied, 2 = recorded but unapplied.
inline int record_event(store::Handle db, const std::string& event_id, const std::string& type, const std::string& payload) {
    store::Stmt st;
    std::string now = api::now_string();
    st.prepare(db, store::sql::insert_ignore("billing_events (provider, provider_event_id, event_type, payload_json, received_at)"
                           " VALUES ('stripe', ?, ?, ?, ?)"));
    bind_text(st, 1, event_id); bind_text(st, 2, type); bind_text(st, 3, payload); bind_text(st, 4, now);
    st.run();
    int inserted = store::changes(db);
    st.finalize();
    if (inserted) return 0;
    st.prepare(db, "SELECT applied_at FROM billing_events WHERE provider = 'stripe' AND provider_event_id = ?");
    bind_text(st, 1, event_id);
    bool applied = st.row() && !text(st, 0).empty();
    st.finalize();
    return applied ? 1 : 2;
}

inline void mark_applied(store::Handle db, const std::string& event_id) {
    store::Stmt st;
    st.prepare(db, "UPDATE billing_events SET applied_at = ? WHERE provider = 'stripe' AND provider_event_id = ?");
    bind_text(st, 1, api::now_string()); bind_text(st, 2, event_id);
    st.run();
    st.finalize();
}

constexpr int kMaxEventAttempts = 5;

// Counts one failed attempt. After kMaxEventAttempts the event is closed with a note so Stripe stops retrying
// and the sweep stops too. Returns true when it was abandoned.
inline bool note_failure(store::Handle db, const std::string& event_id) {
    store::Stmt st;
    st.prepare(db, "UPDATE billing_events SET attempts = attempts + 1 WHERE provider = 'stripe' AND provider_event_id = ?");
    bind_text(st, 1, event_id);
    st.run(); st.finalize();
    st.prepare(db, "SELECT attempts FROM billing_events WHERE provider = 'stripe' AND provider_event_id = ?");
    bind_text(st, 1, event_id);
    int attempts = st.row() ? st.i32(0) : 0;
    st.finalize();
    if (attempts < kMaxEventAttempts) return false;
    st.prepare(db, "UPDATE billing_events SET applied_at = ?, note = 'abandoned: could not be applied' WHERE provider = 'stripe' AND provider_event_id = ?");
    bind_text(st, 1, api::now_string()); bind_text(st, 2, event_id);
    st.run(); st.finalize();
    return true;
}

// Reprocesses events that stayed unapplied for more than an hour. Returns how many are still pending.
inline int retry_pending(store::Handle db) {
    struct Item { std::string id, payload; };
    std::vector<Item> items;
    store::Stmt st;
    st.prepare(db, "SELECT provider_event_id, payload_json FROM billing_events WHERE provider = 'stripe' AND applied_at = ''"
                           " AND received_at < " + store::sql::ago("1 hour") + " ORDER BY id LIMIT 50");
    while (st.row()) items.push_back({text(st, 0), text(st, 1)});
    st.finalize();
    int pending = 0;
    for (const auto& item : items) {
        json event = json::parse(item.payload, nullptr, false);
        if (!event.is_object()) { note_failure(db, item.id); ++pending; continue; }
        if (process_event(db, event)) mark_applied(db, item.id);
        else if (!note_failure(db, item.id)) ++pending;
    }
    return pending;
}

// Refreshes one account from Stripe. Returns the local status, or "" with `error` set.
inline std::string sync_account(store::Handle db, long long account, std::string& error) {
    std::string stripe_id;
    long long sub = local_subscription(db, account, &stripe_id);
    if (!sub || stripe_id.empty()) { error = "the account has no Stripe subscription"; return ""; }
    json remote = call("get-subscription", json{{"id", stripe_id}}, error);
    if (remote.empty()) return "";
    std::string status = sync_subscription(db, account, remote);
    return status.empty() ? "unchanged" : status;
}

// Daily reconciliation: every account with a live Stripe subscription is refreshed from Stripe.
inline int reconcile_all(store::Handle db) {
    if (!enabled()) return 0;
    retry_pending(db);
    std::vector<long long> accounts;
    store::Stmt st;
    st.prepare(db, "SELECT DISTINCT account_id FROM subscriptions WHERE provider = 'stripe' AND status <> 'canceled'");
    while (st.row()) accounts.push_back(st.i64(0));
    st.finalize();
    int done = 0;
    for (long long account : accounts) { std::string error; if (!sync_account(db, account, error).empty()) ++done; }
    api::flow_stamp_reconcile();
    return done;
}

// Prometheus lines for work that is waiting: the age of the oldest unapplied event and the re-render queue by status.
inline std::string flow_gauges(store::Handle db) {
    std::string out;
    store::Stmt st;
    st.prepare(db, "SELECT COALESCE(MAX(" + store::sql::age_seconds("received_at") + "), 0), COUNT(*)"
                           " FROM billing_events WHERE applied_at = ''");
    long long age = 0, pending = 0;
    if (st.row()) { age = st.i64(0); pending = st.i64(1); }
    st.finalize();
    out += std::string("# TYPE superserver_read_only gauge\nsuperserver_read_only ") + (store::read_only() ? "1" : "0") + "\n";
    out += "# TYPE superserver_billing_events_pending gauge\nsuperserver_billing_events_pending " + std::to_string(pending) + "\n";
    out += "# TYPE superserver_billing_events_oldest_pending_age_seconds gauge\nsuperserver_billing_events_oldest_pending_age_seconds " + std::to_string(age) + "\n";
    if (store::dialect() == store::Dialect::Postgres) {
        // Every process (master, workers, runners, threads) holds its own connection: watch the server's ceiling.
        st.prepare(db, "SELECT (SELECT count(*) FROM pg_stat_activity WHERE datname = current_database()),"
                       " current_setting('max_connections')::bigint");
        if (st.row() && st.i64(1) > 0) {
            char ratio[32];
            std::snprintf(ratio, sizeof(ratio), "%.4f", static_cast<double>(st.i64(0)) / static_cast<double>(st.i64(1)));
            out += "# TYPE superserver_db_connections gauge\nsuperserver_db_connections " + std::to_string(st.i64(0)) + "\n";
            out += "# TYPE superserver_db_connections_max gauge\nsuperserver_db_connections_max " + std::to_string(st.i64(1)) + "\n";
            out += std::string("# TYPE superserver_db_connection_ratio gauge\nsuperserver_db_connection_ratio ") + ratio + "\n";
        }
        st.finalize();
    }
    out += "# TYPE superserver_site_refresh gauge\n";
    st.prepare(db, "SELECT status, COUNT(*) FROM site_refresh GROUP BY status");
    while (st.row()) out += "superserver_site_refresh{status=\"" + text(st, 0) + "\"} " + std::to_string(st.i64(1)) + "\n";
    st.finalize();
    return out;
}

}  // namespace stripe
