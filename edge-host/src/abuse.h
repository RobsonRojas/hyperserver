#pragma once

// Abuse reports, triage and suspensions (openspec: add-compliance-and-abuse, groups 1-2).
// Uses the SQLite C API through jobs::Db, like the generation queue, so the rules are plain SQL.

#include <openssl/sha.h>

#include <chrono>
#include <cstdio>
#include <cstdlib>
#include <map>
#include <string>
#include <vector>

#include "api.h"
#include "store.h"
#include "jobs.h"

namespace abuse {

inline bool valid_category(const std::string& c) {
    static const std::vector<std::string> allowed = {"illegal", "fraud", "impersonation", "malware",
                                                     "copyright", "harassment", "other"};
    for (const auto& a : allowed) if (a == c) return true;
    return false;
}

// Categories that get the 24-hour deadline. The rest get 72 hours.
inline bool is_urgent(const std::string& category) {
    return category == "illegal" || category == "malware" || category == "fraud";
}

inline long long due_seconds(const std::string& category, long long now) {
    return now + (is_urgent(category) ? 24 : 72) * 60 * 60;
}

// Short case code the reporter keeps: AB-<8 hex>. Random, so it does not reveal the order of reports.
inline std::string new_case_code() {
    std::string hex = api::random_token("");
    return "AB-" + hex.substr(0, 8);
}

inline std::string sha256_hex(const std::string& text) {
    unsigned char digest[SHA256_DIGEST_LENGTH];
    SHA256(reinterpret_cast<const unsigned char*>(text.data()), text.size(), digest);
    static const char* hex = "0123456789abcdef";
    std::string out;
    for (unsigned char b : digest) { out += hex[b >> 4]; out += hex[b & 0x0f]; }
    return out;
}

// Hash of one audit row, chained to the previous row's hash. Fields are joined with a
// separator that cannot appear in them after the caller's checks (\x1f, the unit separator).
inline std::string audit_hash(const std::string& prev, long long actor, const std::string& action,
                              const std::string& subject, const std::string& detail, const std::string& at) {
    const std::string sep = "\x1f";
    return sha256_hex(prev + sep + std::to_string(actor) + sep + action + sep + subject + sep + detail + sep + at);
}

inline std::string last_audit_hash(store::Handle db) {
    store::Stmt st;
    std::string hash = "GENESIS";
    st.prepare(db, "SELECT hash FROM admin_audit ORDER BY id DESC LIMIT 1");
    if (st.row()) hash = st.text(0);
    st.finalize();
    return hash;
}

// Appends one audit row. Nothing updates or deletes rows: a change to history breaks verify_chain.
inline void append_audit(store::Handle db, long long actor, const std::string& action, const std::string& subject,
                         const std::string& detail) {
    // The chain links each entry to the previous hash, so reading it and appending must be one step across every
    // process and node. When the caller already holds a write transaction this joins it; otherwise it opens its own.
    const bool own_tx = store::begin_write(db);
    std::string prev = last_audit_hash(db);
    std::string at = api::now_string();
    std::string hash = audit_hash(prev, actor, action, subject, detail, at);
    store::Stmt st;
    st.prepare(db, "INSERT INTO admin_audit (actor_id, action, subject, detail, created_at, prev_hash, hash) VALUES (?,?,?,?,?,?,?)");
    st.bind(1, actor);
    st.bind(2, action);
    st.bind(3, subject);
    st.bind(4, detail);
    st.bind(5, at);
    st.bind(6, prev);
    st.bind(7, hash);
    st.run();
    st.finalize();
    if (own_tx) store::commit(db);
}

// Recomputes every row from the first. True when the chain is intact.
inline bool verify_chain(store::Handle db) {
    store::Stmt st;
    st.prepare(db, "SELECT actor_id, action, subject, detail, created_at, prev_hash, hash FROM admin_audit ORDER BY id");
    std::string expected_prev = "GENESIS";
    bool ok = true;
    auto text = [&](int c) { return st.text(c); };
    while (ok && st.row()) {
        long long actor = st.i64(0);
        std::string prev = text(5), hash = text(6);
        if (prev != expected_prev) ok = false;
        else if (audit_hash(prev, actor, text(1), text(2), text(3), text(4)) != hash) ok = false;
        expected_prev = hash;
    }
    st.finalize();
    return ok;
}

// A domain is suspended while an active suspension exists for it.
inline bool is_suspended(store::Handle db, const std::string& domain) {
    if (domain.empty()) return false;
    store::Stmt st;
    bool found = false;
    st.prepare(db, "SELECT 1 FROM site_suspensions WHERE domain = ? AND active = 1 LIMIT 1");
    st.bind(1, domain);
    found = st.row();
    st.finalize();
    return found;
}

// ABUSE_ENFORCEMENT=off records suspensions and path blocks but serves the sites anyway. It is the
// rollback switch: flipping it needs no migration and no data change.
inline bool enforcement_enabled() {
    const char* v = std::getenv("ABUSE_ENFORCEMENT");
    return !(v && std::string(v) == "off");
}

// How long a worker may reuse a suspension answer before reading the database again. A suspension
// made by another process therefore takes effect within this many seconds.
inline long status_cache_seconds() {
    const char* v = std::getenv("ABUSE_STATUS_CACHE_SECONDS");
    if (!v) return 1;
    char* end = nullptr;
    long parsed = std::strtol(v, &end, 10);
    return (end == v || parsed < 0) ? 1 : parsed;
}

// Path as the edge sees it: no query string, leading slash, no traversal. Empty when unusable.
inline std::string normalise_path(const std::string& raw) {
    std::string p = raw.substr(0, raw.find('?'));
    if (p.empty() || p[0] != '/' || p.size() > 512) return "";
    if (p.find("..") != std::string::npos || p.find('\\') != std::string::npos) return "";
    return p;
}

// True when the domain is suspended, or the exact path is blocked. Answers are cached per worker
// for status_cache_seconds(), so the database is not read on every request.
inline bool access_blocked_uncached(store::Handle db, const std::string& domain, const std::string& path) {
    if (is_suspended(db, domain)) return true;
    store::Stmt st;
    bool found = false;
    st.prepare(db, "SELECT 1 FROM path_blocks WHERE domain = ? AND path = ? AND active = 1 LIMIT 1");
    st.bind(1, domain);
    st.bind(2, path);
    found = st.row();
    st.finalize();
    return found;
}

inline bool access_blocked(store::Handle db, const std::string& domain, const std::string& path) {
    if (!enforcement_enabled() || domain.empty()) return false;
    struct Entry { bool blocked; std::chrono::steady_clock::time_point at; };
    static std::map<std::string, Entry> cache;
    const std::string key = domain + "\n" + path;
    auto now = std::chrono::steady_clock::now();
    auto hit = cache.find(key);
    if (hit != cache.end() && now - hit->second.at < std::chrono::seconds(status_cache_seconds())) {
        return hit->second.blocked;
    }
    bool blocked = access_blocked_uncached(db, domain, path);
    if (cache.size() > 4096) cache.clear();  // bounded memory; a miss only costs one query
    cache[key] = Entry{blocked, now};
    return blocked;
}

// ----- Retention (openspec: add-compliance-and-abuse, group 4) -----
// Closed cases lose their free-text personal data (description, contact, notes) after the case
// retention period, unless a legal hold is active. The code, category, status and dates stay, so
// the audit chain and the statistics keep meaning. Notification log rows expire on their own period.
// The admin_audit chain is never edited: its rows are kept, and its detail fields carry no contact data.
struct RetentionCounts {
    long long cases = 0;
    long long notifications = 0;
    long long held = 0;
};

inline long retention_days(const char* name, long fallback) {
    const char* v = std::getenv(name);
    if (!v) return fallback;
    char* end = nullptr;
    long parsed = std::strtol(v, &end, 10);
    return (end == v || parsed <= 0) ? fallback : parsed;
}

inline bool retention_enforced() {
    const char* v = std::getenv("RETENTION_MODE");
    return v && std::string(v) == "enforce";
}

// Counts what a run would change. Does not modify anything.
inline RetentionCounts retention_report(store::Handle db) {
    RetentionCounts c;
    std::string case_window = "-" + std::to_string(retention_days("RETENTION_CASE_DAYS", 90)) + " days";
    std::string note_window = "-" + std::to_string(retention_days("RETENTION_NOTIFICATION_DAYS", 180)) + " days";
    store::Stmt st;
    st.prepare(db, "SELECT COUNT(*) FROM abuse_cases WHERE status IN ('actioned','dismissed') AND closed_at != ''"
        " AND " + store::sql::older_than_param("closed_at") + " AND description != '[removido]'"
        " AND code NOT IN (SELECT case_code FROM legal_holds WHERE active = 1)");
    st.bind(1, case_window);
    if (st.row()) c.cases = st.i64(0);
    st.finalize();
    st.prepare(db, "SELECT COUNT(*) FROM abuse_cases WHERE status IN ('actioned','dismissed') AND closed_at != ''"
        " AND code IN (SELECT case_code FROM legal_holds WHERE active = 1)");
    if (st.row()) c.held = st.i64(0);
    st.finalize();
    st.prepare(db, "SELECT COUNT(*) FROM notifications WHERE " + store::sql::older_than_param("created_at"));
    st.bind(1, note_window);
    if (st.row()) c.notifications = st.i64(0);
    st.finalize();
    return c;
}

// Applies the purge when RETENTION_MODE=enforce; otherwise behaves like retention_report.
inline RetentionCounts retention_apply(store::Handle db) {
    RetentionCounts c = retention_report(db);
    if (!retention_enforced()) return c;
    std::string case_window = "-" + std::to_string(retention_days("RETENTION_CASE_DAYS", 90)) + " days";
    std::string note_window = "-" + std::to_string(retention_days("RETENTION_NOTIFICATION_DAYS", 180)) + " days";
    store::Stmt st;
    st.prepare(db, "UPDATE abuse_cases SET description = '[removido]', contact = '', notes = '', updated_at = ?"
        " WHERE status IN ('actioned','dismissed') AND closed_at != ''"
        " AND " + store::sql::older_than_param("closed_at") + " AND description != '[removido]'"
        " AND code NOT IN (SELECT case_code FROM legal_holds WHERE active = 1)");
    std::string now = api::now_string();
    st.bind(1, now);
    st.bind(2, case_window);
    st.run();
    st.finalize();
    st.prepare(db, "DELETE FROM notifications WHERE " + store::sql::older_than_param("created_at"));
    st.bind(1, note_window);
    st.run();
    st.finalize();
    return c;
}

}  // namespace abuse
