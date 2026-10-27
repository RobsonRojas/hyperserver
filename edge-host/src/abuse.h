#pragma once

// Abuse reports, triage and suspensions (openspec: add-compliance-and-abuse, groups 1-2).
// Uses the SQLite C API through jobs::Db, like the generation queue, so the rules are plain SQL.

#include <openssl/sha.h>

#include <cstdio>
#include <string>
#include <vector>

#include "api.h"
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

inline std::string last_audit_hash(sqlite3* db) {
    sqlite3_stmt* st = nullptr;
    std::string hash = "GENESIS";
    sqlite3_prepare_v2(db, "SELECT hash FROM admin_audit ORDER BY id DESC LIMIT 1", -1, &st, nullptr);
    if (sqlite3_step(st) == SQLITE_ROW) hash = reinterpret_cast<const char*>(sqlite3_column_text(st, 0));
    sqlite3_finalize(st);
    return hash;
}

// Appends one audit row. Nothing updates or deletes rows: a change to history breaks verify_chain.
inline void append_audit(sqlite3* db, long long actor, const std::string& action, const std::string& subject,
                         const std::string& detail) {
    std::string prev = last_audit_hash(db);
    std::string at = api::now_string();
    std::string hash = audit_hash(prev, actor, action, subject, detail, at);
    sqlite3_stmt* st = nullptr;
    sqlite3_prepare_v2(db,
        "INSERT INTO admin_audit (actor_id, action, subject, detail, created_at, prev_hash, hash) VALUES (?,?,?,?,?,?,?)",
        -1, &st, nullptr);
    sqlite3_bind_int64(st, 1, actor);
    sqlite3_bind_text(st, 2, action.c_str(), -1, SQLITE_TRANSIENT);
    sqlite3_bind_text(st, 3, subject.c_str(), -1, SQLITE_TRANSIENT);
    sqlite3_bind_text(st, 4, detail.c_str(), -1, SQLITE_TRANSIENT);
    sqlite3_bind_text(st, 5, at.c_str(), -1, SQLITE_TRANSIENT);
    sqlite3_bind_text(st, 6, prev.c_str(), -1, SQLITE_TRANSIENT);
    sqlite3_bind_text(st, 7, hash.c_str(), -1, SQLITE_TRANSIENT);
    sqlite3_step(st);
    sqlite3_finalize(st);
}

// Recomputes every row from the first. True when the chain is intact.
inline bool verify_chain(sqlite3* db) {
    sqlite3_stmt* st = nullptr;
    sqlite3_prepare_v2(db,
        "SELECT actor_id, action, subject, detail, created_at, prev_hash, hash FROM admin_audit ORDER BY id",
        -1, &st, nullptr);
    std::string expected_prev = "GENESIS";
    bool ok = true;
    auto text = [&](int c) {
        const unsigned char* t = sqlite3_column_text(st, c);
        return std::string(t ? reinterpret_cast<const char*>(t) : "");
    };
    while (ok && sqlite3_step(st) == SQLITE_ROW) {
        long long actor = sqlite3_column_int64(st, 0);
        std::string prev = text(5), hash = text(6);
        if (prev != expected_prev) ok = false;
        else if (audit_hash(prev, actor, text(1), text(2), text(3), text(4)) != hash) ok = false;
        expected_prev = hash;
    }
    sqlite3_finalize(st);
    return ok;
}

// A domain is suspended while an active suspension exists for it.
inline bool is_suspended(sqlite3* db, const std::string& domain) {
    if (domain.empty()) return false;
    sqlite3_stmt* st = nullptr;
    bool found = false;
    sqlite3_prepare_v2(db, "SELECT 1 FROM site_suspensions WHERE domain = ? AND active = 1 LIMIT 1", -1, &st, nullptr);
    sqlite3_bind_text(st, 1, domain.c_str(), -1, SQLITE_TRANSIENT);
    found = sqlite3_step(st) == SQLITE_ROW;
    sqlite3_finalize(st);
    return found;
}

}  // namespace abuse
