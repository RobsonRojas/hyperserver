#pragma once

// Billing rules without a payment provider (openspec: add-billing-and-reseller, groups 1.4 and 3).
//
// The subscription state machine, the entitlements a subscription grants, the usage counters per cycle, and
// the decision to block or only warn. Entitlements are read from the subscription on each check; the
// entitlements_snapshot table records what was computed when the subscription last changed.

#include <cstdlib>
#include <ctime>
#include <string>
#include <vector>

#include "api.h"
#include "jobs.h"

using json = nlohmann::json;

namespace billing {

// ---- Subscription states (1.4) ----
// trialing -> active | canceled
// active -> past_due | canceled
// past_due -> active (regularised) | suspended (grace ended) | canceled
// suspended -> active (regularised) | canceled
// canceled is terminal.
inline bool valid_status(const std::string& s) {
    return s == "trialing" || s == "active" || s == "past_due" || s == "suspended" || s == "canceled";
}

inline bool transition_allowed(const std::string& from, const std::string& to) {
    if (from == to) return false;
    if (from == "trialing") return to == "active" || to == "canceled";
    if (from == "active") return to == "past_due" || to == "canceled";
    if (from == "past_due") return to == "active" || to == "suspended" || to == "canceled";
    if (from == "suspended") return to == "active" || to == "canceled";
    return false;  // canceled is terminal
}

// Statuses that refuse paid operations (creating sites, domains, customisations) with 402. A past_due account
// keeps them during its grace period (design D7); only suspension, at the end of the grace period, blocks them.
inline bool paid_operations_blocked(const std::string& status) {
    return status == "suspended";
}

// Grace period for a failed renewal: BILLING_GRACE_SECONDS (tests) or BILLING_GRACE_DAYS, default 7 days.
inline long long grace_seconds() {
    const char* seconds = std::getenv("BILLING_GRACE_SECONDS");
    if (seconds && *seconds) {
        long long n = std::atoll(seconds);
        if (n > 0) return n;
    }
    const char* days = std::getenv("BILLING_GRACE_DAYS");
    long long n = days && *days ? std::atoll(days) : 7;
    return (n > 0 ? n : 7) * 86400;
}

// ---- Enforcement mode ----
// BILLING_ENFORCEMENT=observe records and reports limits but never blocks. Anything else enforces.
inline bool enforcing() {
    const char* v = std::getenv("BILLING_ENFORCEMENT");
    return !(v && std::string(v) == "observe");
}

// ---- Entitlements ----
// A limit missing from limits_json means no limit. The internal legacy plan has no limits and every feature.
struct Entitlements {
    bool has_subscription = false;
    std::string plan_code;
    std::string status;
    long long plan_version_id = 0;
    long long subscription_id = 0;
    std::string limits_json = "{}";
    std::string features_json = "{}";
};

inline Entitlements load_entitlements(sqlite3* db, long long account_id) {
    Entitlements e;
    sqlite3_stmt* st = nullptr;
    sqlite3_prepare_v2(db,
        "SELECT s.id, p.code, s.status, v.id, v.limits_json, v.features_json FROM subscriptions s"
        " JOIN plan_versions v ON v.id = s.plan_version_id JOIN plans p ON p.id = v.plan_id"
        " WHERE s.account_id = ? AND s.status <> 'canceled' ORDER BY s.id DESC LIMIT 1", -1, &st, nullptr);
    sqlite3_bind_int64(st, 1, account_id);
    if (sqlite3_step(st) == SQLITE_ROW) {
        e.has_subscription = true;
        e.subscription_id = sqlite3_column_int64(st, 0);
        e.plan_code = reinterpret_cast<const char*>(sqlite3_column_text(st, 1));
        e.status = reinterpret_cast<const char*>(sqlite3_column_text(st, 2));
        e.plan_version_id = sqlite3_column_int64(st, 3);
        e.limits_json = reinterpret_cast<const char*>(sqlite3_column_text(st, 4));
        e.features_json = reinterpret_cast<const char*>(sqlite3_column_text(st, 5));
    }
    sqlite3_finalize(st);
    return e;
}

// Returns the limit for a metric, or -1 when the plan does not limit it.
inline long long limit_for(const Entitlements& e, const std::string& metric) {
    try {
        json limits = json::parse(e.limits_json);
        if (limits.contains(metric) && limits[metric].is_number_integer()) return limits[metric].get<long long>();
    } catch (...) {
    }
    return -1;
}

// A feature the plan does not include is refused. Accounts without a subscription get the legacy defaults.
inline bool feature_enabled(const Entitlements& e, const std::string& feature) {
    if (!e.has_subscription) return true;
    try {
        json features = json::parse(e.features_json);
        return features.value(feature, false);
    } catch (...) {
        return false;
    }
}

// ---- Usage per cycle (3.3) ----
// The cycle is the calendar month in UTC. Counts that are state (sites, domains) are read from their tables;
// counts that accumulate (AI customisations) live in usage_counters.
inline std::string cycle_start(long long now) {
    std::time_t t = static_cast<std::time_t>(now);
    std::tm tm{};
    gmtime_r(&t, &tm);
    char buf[16];
    std::strftime(buf, sizeof(buf), "%Y-%m-01", &tm);
    return buf;
}

inline long long counter_value(sqlite3* db, long long account_id, const std::string& metric) {
    sqlite3_stmt* st = nullptr;
    long long value = 0;
    sqlite3_prepare_v2(db, "SELECT value FROM usage_counters WHERE account_id = ? AND metric = ? AND cycle_start = ?",
                       -1, &st, nullptr);
    std::string cycle = cycle_start(api::now_epoch());
    sqlite3_bind_int64(st, 1, account_id);
    sqlite3_bind_text(st, 2, metric.c_str(), -1, SQLITE_TRANSIENT);
    sqlite3_bind_text(st, 3, cycle.c_str(), -1, SQLITE_TRANSIENT);
    if (sqlite3_step(st) == SQLITE_ROW) value = sqlite3_column_int64(st, 0);
    sqlite3_finalize(st);
    return value;
}

inline void counter_add(sqlite3* db, long long account_id, const std::string& metric, long long amount) {
    sqlite3_stmt* st = nullptr;
    std::string cycle = cycle_start(api::now_epoch());
    sqlite3_prepare_v2(db,
        "INSERT INTO usage_counters (account_id, metric, cycle_start, value) VALUES (?, ?, ?, ?)"
        " ON CONFLICT (account_id, metric, cycle_start) DO UPDATE SET value = value + excluded.value", -1, &st, nullptr);
    sqlite3_bind_int64(st, 1, account_id);
    sqlite3_bind_text(st, 2, metric.c_str(), -1, SQLITE_TRANSIENT);
    sqlite3_bind_text(st, 3, cycle.c_str(), -1, SQLITE_TRANSIENT);
    sqlite3_bind_int64(st, 4, amount);
    sqlite3_step(st);
    sqlite3_finalize(st);
}

// ---- Decision (3.2 and 3.4) ----
// Why a request is refused. `code` is what the API returns; `status` is the HTTP status.
struct Refusal {
    int status = 0;
    std::string code;
    std::string message;
};

// Checks a paid operation before it runs. `current` is the amount in use before the operation, `amount` is what
// the operation adds. Returns true when it may proceed; otherwise fills `refusal`.
inline bool allowed(sqlite3* db, long long account_id, const std::string& metric, long long current,
                    long long amount, Refusal& refusal) {
    Entitlements e = load_entitlements(db, account_id);
    if (!enforcing()) return true;
    if (e.has_subscription && paid_operations_blocked(e.status)) {
        refusal = {402, "payment_required", "a assinatura está suspensa; regularize o pagamento para continuar"};
        return false;
    }
    long long limit = limit_for(e, metric);
    if (limit >= 0 && current + amount > limit) {
        refusal = {403, "plan_limit_reached",
                   "o plano atual permite até " + std::to_string(limit) + " em " + metric + "; faça upgrade para continuar"};
        return false;
    }
    return true;
}

// Usage report for the owner: used, limit and whether the warning threshold (80%) is reached.
inline json usage_report(sqlite3* db, long long account_id, long long sites_used, long long domains_used) {
    Entitlements e = load_entitlements(db, account_id);
    auto metric = [&](const std::string& name, long long used) {
        long long limit = limit_for(e, name);
        bool warning = limit > 0 && used * 10 >= limit * 8;
        return json{{"used", used}, {"limit", limit < 0 ? json(nullptr) : json(limit)}, {"warning", warning}};
    };
    json metrics{{"sites", metric("sites", sites_used)},
                 {"custom_domains", metric("custom_domains", domains_used)},
                 {"ai_customizations", metric("ai_customizations", counter_value(db, account_id, "ai_customizations"))}};
    return json{{"plan", e.has_subscription ? json(e.plan_code) : json(nullptr)},
                {"status", e.has_subscription ? json(e.status) : json("legacy")},
                {"enforcement", enforcing() ? "enforce" : "observe"},
                {"cycle_start", cycle_start(api::now_epoch())},
                {"metrics", metrics}};
}

}  // namespace billing
