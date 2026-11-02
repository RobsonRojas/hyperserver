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
#include "billing.h"
#include "jobs.h"

using json = nlohmann::json;

namespace routes {
inline void write_entitlements_snapshot(sqlite3* db, long long account);
}
namespace growth {
inline void on_invoice_paid(sqlite3* db, long long account, const std::string& provider_invoice_id, long long amount_cents, const std::string& charge_id);  // referral and affiliate hooks, see growth.h
inline void on_invoice_refunded(sqlite3* db, const std::string& provider_invoice_id);
inline void queue_badge_refresh(sqlite3* db, long long account);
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

inline std::string text(sqlite3_stmt* st, int col) {
    const unsigned char* t = sqlite3_column_text(st, col);
    return t ? reinterpret_cast<const char*>(t) : "";
}

// Local plan version for a Stripe price id: the current version of the plan whose STRIPE_PRICE_* matches.
inline bool plan_for_price(sqlite3* db, const std::string& price, long long& version_id, std::string& code) {
    if (price.empty()) return false;
    sqlite3_stmt* st = nullptr;
    sqlite3_prepare_v2(db, "SELECT p.code, v.id FROM plans p JOIN plan_versions v ON v.plan_id = p.id"
                           " WHERE p.code <> 'legacy' AND v.version = (SELECT MAX(version) FROM plan_versions WHERE plan_id = p.id)",
                       -1, &st, nullptr);
    bool found = false;
    while (sqlite3_step(st) == SQLITE_ROW) {
        std::string c = text(st, 0);
        if (price_for_plan(c) == price) { code = c; version_id = sqlite3_column_int64(st, 1); found = true; break; }
    }
    sqlite3_finalize(st);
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

inline long long local_subscription(sqlite3* db, long long account, std::string* provider_id = nullptr) {
    sqlite3_stmt* st = nullptr;
    sqlite3_prepare_v2(db, "SELECT id, provider_subscription_id FROM subscriptions WHERE account_id = ? AND status <> 'canceled'"
                           " ORDER BY id DESC LIMIT 1", -1, &st, nullptr);
    sqlite3_bind_int64(st, 1, account);
    long long id = 0;
    if (sqlite3_step(st) == SQLITE_ROW) { id = sqlite3_column_int64(st, 0); if (provider_id) *provider_id = text(st, 1); }
    sqlite3_finalize(st);
    return id;
}

inline long long account_for_stripe_subscription(sqlite3* db, const std::string& stripe_id) {
    if (stripe_id.empty()) return 0;
    sqlite3_stmt* st = nullptr;
    sqlite3_prepare_v2(db, "SELECT account_id FROM subscriptions WHERE provider_subscription_id = ? ORDER BY id DESC LIMIT 1",
                       -1, &st, nullptr);
    sqlite3_bind_text(st, 1, stripe_id.c_str(), -1, SQLITE_TRANSIENT);
    long long account = sqlite3_step(st) == SQLITE_ROW ? sqlite3_column_int64(st, 0) : 0;
    sqlite3_finalize(st);
    return account;
}

inline void bind_text(sqlite3_stmt* st, int i, const std::string& s) { sqlite3_bind_text(st, i, s.c_str(), -1, SQLITE_TRANSIENT); }

// Gives a canceled account a fallback plan: "free" when the catalogue has one, otherwise the legacy plan.
inline void assign_fallback(sqlite3* db, long long account) {
    std::string now = api::now_string();
    sqlite3_stmt* st = nullptr;
    sqlite3_prepare_v2(db,
        "INSERT INTO subscriptions (account_id, plan_version_id, status, period_start, period_end, provider, created_at, updated_at)"
        " SELECT ?, v.id, 'active', ?, '9999-12-31 23:59:59', 'none', ?, ? FROM plans p"
        " JOIN plan_versions v ON v.plan_id = p.id AND v.version = (SELECT MAX(version) FROM plan_versions WHERE plan_id = p.id)"
        " WHERE p.code = COALESCE((SELECT code FROM plans WHERE code = 'free'), 'legacy')", -1, &st, nullptr);
    sqlite3_bind_int64(st, 1, account);
    bind_text(st, 2, now); bind_text(st, 3, now); bind_text(st, 4, now);
    sqlite3_step(st);
    sqlite3_finalize(st);
}

// Converges the account's local subscription to what Stripe reports. Returns the local status it ended in
// ("" when nothing was changed, e.g. an unknown price or a stale subscription).
inline std::string sync_subscription(sqlite3* db, long long account, const json& sub) {
    std::string stripe_id = sub.value("id", "");
    std::string status = map_status(sub.value("status", ""));
    if (stripe_id.empty() || status.empty()) return "";
    std::string current_provider;
    long long current = local_subscription(db, account, &current_provider);
    std::string now = api::now_string();
    sqlite3_stmt* st = nullptr;

    if (status == "canceled") {
        if (!current || current_provider != stripe_id) return "";  // an older subscription ending: nothing to do
        sqlite3_prepare_v2(db, "UPDATE subscriptions SET status = 'canceled', cancel_at_period_end = 0, updated_at = ? WHERE id = ?",
                           -1, &st, nullptr);
        bind_text(st, 1, now); sqlite3_bind_int64(st, 2, current);
        sqlite3_step(st); sqlite3_finalize(st);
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

    jobs::exec(db, "BEGIN IMMEDIATE");
    if (current && (current_provider == stripe_id || current_provider.empty())) {
        sqlite3_prepare_v2(db,
            "UPDATE subscriptions SET plan_version_id = ?, status = ?, period_start = ?, period_end = ?, grace_until = ?,"
            " provider = 'stripe', provider_subscription_id = ?, provider_customer_id = ?, cancel_at_period_end = ?, updated_at = ?"
            " WHERE id = ?", -1, &st, nullptr);
        sqlite3_bind_int64(st, 1, version_id);
        bind_text(st, 2, status); bind_text(st, 3, period_start); bind_text(st, 4, period_end); bind_text(st, 5, grace);
        bind_text(st, 6, stripe_id); bind_text(st, 7, customer);
        sqlite3_bind_int(st, 8, cancel_flag); bind_text(st, 9, now); sqlite3_bind_int64(st, 10, current);
        sqlite3_step(st); sqlite3_finalize(st);
    } else {
        sqlite3_prepare_v2(db, "UPDATE subscriptions SET status = 'canceled', updated_at = ? WHERE account_id = ? AND status <> 'canceled'",
                           -1, &st, nullptr);
        bind_text(st, 1, now); sqlite3_bind_int64(st, 2, account);
        sqlite3_step(st); sqlite3_finalize(st);
        sqlite3_prepare_v2(db,
            "INSERT INTO subscriptions (account_id, plan_version_id, status, period_start, period_end, grace_until, provider,"
            " provider_subscription_id, provider_customer_id, cancel_at_period_end, created_at, updated_at)"
            " VALUES (?, ?, ?, ?, ?, ?, 'stripe', ?, ?, ?, ?, ?)", -1, &st, nullptr);
        sqlite3_bind_int64(st, 1, account); sqlite3_bind_int64(st, 2, version_id);
        bind_text(st, 3, status); bind_text(st, 4, period_start); bind_text(st, 5, period_end); bind_text(st, 6, grace);
        bind_text(st, 7, stripe_id); bind_text(st, 8, customer);
        sqlite3_bind_int(st, 9, cancel_flag); bind_text(st, 10, now); bind_text(st, 11, now);
        sqlite3_step(st); sqlite3_finalize(st);
    }
    routes::write_entitlements_snapshot(db, account);
    growth::queue_badge_refresh(db, account);
    abuse::append_audit(db, 0, "stripe_subscription_sync", "account-" + std::to_string(account), plan_code + " " + status);
    jobs::exec(db, "COMMIT");
    return status;
}

// Records an invoice event (paid or failed) against the account's local subscription.
inline void record_invoice(sqlite3* db, long long account, const json& inv) {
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
    sqlite3_stmt* st = nullptr;
    sqlite3_prepare_v2(db, "SELECT id FROM invoices WHERE provider_invoice_id = ?", -1, &st, nullptr);
    bind_text(st, 1, provider_id);
    long long existing = sqlite3_step(st) == SQLITE_ROW ? sqlite3_column_int64(st, 0) : 0;
    sqlite3_finalize(st);
    if (existing) {
        sqlite3_prepare_v2(db, "UPDATE invoices SET status = ?, receipt_url = ? WHERE id = ?", -1, &st, nullptr);
        bind_text(st, 1, status); bind_text(st, 2, receipt); sqlite3_bind_int64(st, 3, existing);
    } else {
        sqlite3_prepare_v2(db, "INSERT INTO invoices (account_id, subscription_id, amount_cents, currency, period_start, period_end,"
                               " status, provider_invoice_id, issued_at, receipt_url) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                           -1, &st, nullptr);
        sqlite3_bind_int64(st, 1, account); sqlite3_bind_int64(st, 2, sub); sqlite3_bind_int64(st, 3, amount);
        bind_text(st, 4, currency); bind_text(st, 5, ps ? api::format_epoch(ps) : now); bind_text(st, 6, pe ? api::format_epoch(pe) : now);
        bind_text(st, 7, status); bind_text(st, 8, provider_id); bind_text(st, 9, now); bind_text(st, 10, receipt);
    }
    sqlite3_step(st);
    sqlite3_finalize(st);
    if (status == "paid" && amount > 0) growth::on_invoice_paid(db, account, provider_id, amount, inv.value("charge", ""));
}

inline std::string account_email(sqlite3* db, long long account) {
    sqlite3_stmt* st = nullptr;
    sqlite3_prepare_v2(db, "SELECT COALESCE(email, '') FROM users WHERE id = ?", -1, &st, nullptr);
    sqlite3_bind_int64(st, 1, account);
    std::string email = sqlite3_step(st) == SQLITE_ROW ? text(st, 0) : "";
    sqlite3_finalize(st);
    return email;
}

inline void notify(sqlite3* db, long long account, const std::string& subject, const std::string& body) {
    std::string email = account_email(db, account), engine = api::engine_dir();
    if (email.empty() || engine.empty()) return;
    int rc = -1;
    api::run_process({"python3", engine + "/mailer.py", "--to", email, "--subject", subject, "--body", body}, 10, rc);
}

inline long long account_from_customer(sqlite3* db, const std::string& customer) {
    if (customer.empty()) return 0;
    sqlite3_stmt* st = nullptr;
    sqlite3_prepare_v2(db, "SELECT account_id FROM subscriptions WHERE provider_customer_id = ? ORDER BY id DESC LIMIT 1", -1, &st, nullptr);
    bind_text(st, 1, customer);
    long long account = sqlite3_step(st) == SQLITE_ROW ? sqlite3_column_int64(st, 0) : 0;
    sqlite3_finalize(st);
    return account;
}

// Applies one verified event. Returns false when it could not be applied, either because Stripe was unreachable
// or because the account could not be resolved yet (the event then stays pending and is retried: Stripe does not
// guarantee delivery order, so an invoice can arrive before the checkout that created the subscription).
inline bool process_event(sqlite3* db, const json& event) {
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
inline int record_event(sqlite3* db, const std::string& event_id, const std::string& type, const std::string& payload) {
    sqlite3_stmt* st = nullptr;
    std::string now = api::now_string();
    sqlite3_prepare_v2(db, "INSERT OR IGNORE INTO billing_events (provider, provider_event_id, event_type, payload_json, received_at)"
                           " VALUES ('stripe', ?, ?, ?, ?)", -1, &st, nullptr);
    bind_text(st, 1, event_id); bind_text(st, 2, type); bind_text(st, 3, payload); bind_text(st, 4, now);
    sqlite3_step(st);
    int inserted = sqlite3_changes(db);
    sqlite3_finalize(st);
    if (inserted) return 0;
    sqlite3_prepare_v2(db, "SELECT applied_at FROM billing_events WHERE provider = 'stripe' AND provider_event_id = ?", -1, &st, nullptr);
    bind_text(st, 1, event_id);
    bool applied = sqlite3_step(st) == SQLITE_ROW && !text(st, 0).empty();
    sqlite3_finalize(st);
    return applied ? 1 : 2;
}

inline void mark_applied(sqlite3* db, const std::string& event_id) {
    sqlite3_stmt* st = nullptr;
    sqlite3_prepare_v2(db, "UPDATE billing_events SET applied_at = ? WHERE provider = 'stripe' AND provider_event_id = ?", -1, &st, nullptr);
    bind_text(st, 1, api::now_string()); bind_text(st, 2, event_id);
    sqlite3_step(st);
    sqlite3_finalize(st);
}

constexpr int kMaxEventAttempts = 5;

// Counts one failed attempt. After kMaxEventAttempts the event is closed with a note so Stripe stops retrying
// and the sweep stops too. Returns true when it was abandoned.
inline bool note_failure(sqlite3* db, const std::string& event_id) {
    sqlite3_stmt* st = nullptr;
    sqlite3_prepare_v2(db, "UPDATE billing_events SET attempts = attempts + 1 WHERE provider = 'stripe' AND provider_event_id = ?", -1, &st, nullptr);
    bind_text(st, 1, event_id);
    sqlite3_step(st); sqlite3_finalize(st);
    sqlite3_prepare_v2(db, "SELECT attempts FROM billing_events WHERE provider = 'stripe' AND provider_event_id = ?", -1, &st, nullptr);
    bind_text(st, 1, event_id);
    int attempts = sqlite3_step(st) == SQLITE_ROW ? sqlite3_column_int(st, 0) : 0;
    sqlite3_finalize(st);
    if (attempts < kMaxEventAttempts) return false;
    sqlite3_prepare_v2(db, "UPDATE billing_events SET applied_at = ?, note = 'abandoned: could not be applied' WHERE provider = 'stripe' AND provider_event_id = ?", -1, &st, nullptr);
    bind_text(st, 1, api::now_string()); bind_text(st, 2, event_id);
    sqlite3_step(st); sqlite3_finalize(st);
    return true;
}

// Reprocesses events that stayed unapplied for more than an hour. Returns how many are still pending.
inline int retry_pending(sqlite3* db) {
    struct Item { std::string id, payload; };
    std::vector<Item> items;
    sqlite3_stmt* st = nullptr;
    sqlite3_prepare_v2(db, "SELECT provider_event_id, payload_json FROM billing_events WHERE provider = 'stripe' AND applied_at = ''"
                           " AND received_at < datetime('now', '-1 hour') ORDER BY id LIMIT 50", -1, &st, nullptr);
    while (sqlite3_step(st) == SQLITE_ROW) items.push_back({text(st, 0), text(st, 1)});
    sqlite3_finalize(st);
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
inline std::string sync_account(sqlite3* db, long long account, std::string& error) {
    std::string stripe_id;
    long long sub = local_subscription(db, account, &stripe_id);
    if (!sub || stripe_id.empty()) { error = "the account has no Stripe subscription"; return ""; }
    json remote = call("get-subscription", json{{"id", stripe_id}}, error);
    if (remote.empty()) return "";
    std::string status = sync_subscription(db, account, remote);
    return status.empty() ? "unchanged" : status;
}

// Daily reconciliation: every account with a live Stripe subscription is refreshed from Stripe.
inline int reconcile_all(sqlite3* db) {
    if (!enabled()) return 0;
    retry_pending(db);
    std::vector<long long> accounts;
    sqlite3_stmt* st = nullptr;
    sqlite3_prepare_v2(db, "SELECT DISTINCT account_id FROM subscriptions WHERE provider = 'stripe' AND status <> 'canceled'", -1, &st, nullptr);
    while (sqlite3_step(st) == SQLITE_ROW) accounts.push_back(sqlite3_column_int64(st, 0));
    sqlite3_finalize(st);
    int done = 0;
    for (long long account : accounts) { std::string error; if (!sync_account(db, account, error).empty()) ++done; }
    api::flow_stamp_reconcile();
    return done;
}

// Prometheus lines for work that is waiting: the age of the oldest unapplied event and the re-render queue by status.
inline std::string flow_gauges(sqlite3* db) {
    std::string out;
    sqlite3_stmt* st = nullptr;
    sqlite3_prepare_v2(db, "SELECT COALESCE(MAX(CAST(strftime('%s','now') AS INTEGER) - CAST(strftime('%s', received_at) AS INTEGER)), 0), COUNT(*)"
                           " FROM billing_events WHERE applied_at = ''", -1, &st, nullptr);
    long long age = 0, pending = 0;
    if (sqlite3_step(st) == SQLITE_ROW) { age = sqlite3_column_int64(st, 0); pending = sqlite3_column_int64(st, 1); }
    sqlite3_finalize(st);
    out += "# TYPE superserver_billing_events_pending gauge\nsuperserver_billing_events_pending " + std::to_string(pending) + "\n";
    out += "# TYPE superserver_billing_events_oldest_pending_age_seconds gauge\nsuperserver_billing_events_oldest_pending_age_seconds " + std::to_string(age) + "\n";
    out += "# TYPE superserver_site_refresh gauge\n";
    sqlite3_prepare_v2(db, "SELECT status, COUNT(*) FROM site_refresh GROUP BY status", -1, &st, nullptr);
    while (sqlite3_step(st) == SQLITE_ROW) out += "superserver_site_refresh{status=\"" + text(st, 0) + "\"} " + std::to_string(sqlite3_column_int64(st, 1)) + "\n";
    sqlite3_finalize(st);
    return out;
}

}  // namespace stripe
