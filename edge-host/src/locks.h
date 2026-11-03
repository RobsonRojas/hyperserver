#pragma once
// Shared leases with fencing and the shared rate bucket (openspec: plan-scale-out, group 4).
// Both live in the shared database, so they coordinate every process and every node that uses it.

#include <sqlite3.h>
#include <unistd.h>

#include <chrono>
#include <cstdlib>
#include <random>
#include <string>

namespace locks {

struct Lease {
    bool held = false;
    bool error = false;  // the database could not answer (for example a missing table): not the same as "someone else holds it"
    long long token = 0;
    std::string resource, owner;
};

inline long long now_seconds() {
    return std::chrono::duration_cast<std::chrono::seconds>(std::chrono::system_clock::now().time_since_epoch()).count();
}

// Identifies this process on this host. Two nodes never share it.
inline std::string owner_id() {
    static const std::string id = [] {
        char host[128] = {0};
        gethostname(host, sizeof(host) - 1);
        std::random_device rd;
        return std::string(host) + ":" + std::to_string(getpid()) + ":" + std::to_string(rd() % 100000);
    }();
    return id;
}

namespace detail {
struct Stmt {
    sqlite3_stmt* st = nullptr;
    Stmt(sqlite3* db, const char* sql) { if (sqlite3_prepare_v2(db, sql, -1, &st, nullptr) != SQLITE_OK) st = nullptr; }
    ~Stmt() { if (st) sqlite3_finalize(st); }
};
inline bool exec(sqlite3* db, const char* sql) { return sqlite3_exec(db, sql, nullptr, nullptr, nullptr) == SQLITE_OK; }
}  // namespace detail

// Takes the lease when it is free, expired, or already ours. Taking over an expired lease raises the token.
inline Lease acquire(sqlite3* db, const std::string& resource, const std::string& owner, long ttl_seconds) {
    Lease lease;
    lease.resource = resource;
    lease.owner = owner;
    if (!detail::exec(db, "BEGIN IMMEDIATE")) { lease.error = true; return lease; }
    long long now = now_seconds();
    bool exists = false;
    std::string holder;
    long long token = 0, expires = 0;
    {
        detail::Stmt s(db, "SELECT owner, fencing_token, expires_at FROM locks WHERE resource = ?");
        if (!s.st) {
            detail::exec(db, "ROLLBACK");
            lease.error = true;
            return lease;
        }
        {
            sqlite3_bind_text(s.st, 1, resource.c_str(), -1, SQLITE_TRANSIENT);
            if (sqlite3_step(s.st) == SQLITE_ROW) {
                exists = true;
                const unsigned char* t = sqlite3_column_text(s.st, 0);
                holder = t ? reinterpret_cast<const char*>(t) : "";
                token = sqlite3_column_int64(s.st, 1);
                expires = sqlite3_column_int64(s.st, 2);
            }
        }
    }
    bool ok = false;
    if (!exists) {
        detail::Stmt i(db, "INSERT INTO locks (resource, owner, fencing_token, expires_at) VALUES (?,?,1,?)");
        if (i.st) {
            sqlite3_bind_text(i.st, 1, resource.c_str(), -1, SQLITE_TRANSIENT);
            sqlite3_bind_text(i.st, 2, owner.c_str(), -1, SQLITE_TRANSIENT);
            sqlite3_bind_int64(i.st, 3, now + ttl_seconds);
            ok = sqlite3_step(i.st) == SQLITE_DONE;
            lease.token = 1;
        }
    } else if (holder == owner && expires > now) {
        detail::Stmt u(db, "UPDATE locks SET expires_at = ? WHERE resource = ?");
        if (u.st) {
            sqlite3_bind_int64(u.st, 1, now + ttl_seconds);
            sqlite3_bind_text(u.st, 2, resource.c_str(), -1, SQLITE_TRANSIENT);
            ok = sqlite3_step(u.st) == SQLITE_DONE;
            lease.token = token;
        }
    } else if (expires <= now) {
        detail::Stmt u(db, "UPDATE locks SET owner = ?, fencing_token = fencing_token + 1, expires_at = ? WHERE resource = ?");
        if (u.st) {
            sqlite3_bind_text(u.st, 1, owner.c_str(), -1, SQLITE_TRANSIENT);
            sqlite3_bind_int64(u.st, 2, now + ttl_seconds);
            sqlite3_bind_text(u.st, 3, resource.c_str(), -1, SQLITE_TRANSIENT);
            ok = sqlite3_step(u.st) == SQLITE_DONE;
            lease.token = token + 1;
        }
    }
    detail::exec(db, ok ? "COMMIT" : "ROLLBACK");
    lease.held = ok;
    return lease;
}

// True while this lease is still the current one: same owner, same token, not expired.
inline bool valid(sqlite3* db, const Lease& lease) {
    if (!lease.held) return false;
    detail::Stmt s(db, "SELECT 1 FROM locks WHERE resource = ? AND owner = ? AND fencing_token = ? AND expires_at > ?");
    if (!s.st) return false;
    sqlite3_bind_text(s.st, 1, lease.resource.c_str(), -1, SQLITE_TRANSIENT);
    sqlite3_bind_text(s.st, 2, lease.owner.c_str(), -1, SQLITE_TRANSIENT);
    sqlite3_bind_int64(s.st, 3, lease.token);
    sqlite3_bind_int64(s.st, 4, now_seconds());
    return sqlite3_step(s.st) == SQLITE_ROW;
}

inline bool renew(sqlite3* db, const Lease& lease, long ttl_seconds) {
    detail::Stmt u(db, "UPDATE locks SET expires_at = ? WHERE resource = ? AND owner = ? AND fencing_token = ? AND expires_at > ?");
    if (!u.st) return false;
    long long now = now_seconds();
    sqlite3_bind_int64(u.st, 1, now + ttl_seconds);
    sqlite3_bind_text(u.st, 2, lease.resource.c_str(), -1, SQLITE_TRANSIENT);
    sqlite3_bind_text(u.st, 3, lease.owner.c_str(), -1, SQLITE_TRANSIENT);
    sqlite3_bind_int64(u.st, 4, lease.token);
    sqlite3_bind_int64(u.st, 5, now);
    return sqlite3_step(u.st) == SQLITE_DONE && sqlite3_changes(db) == 1;
}

// Frees the lease but keeps the row, so the token never goes backwards.
inline void release(sqlite3* db, const Lease& lease) {
    detail::Stmt u(db, "UPDATE locks SET expires_at = 0 WHERE resource = ? AND owner = ? AND fencing_token = ?");
    if (!u.st) return;
    sqlite3_bind_text(u.st, 1, lease.resource.c_str(), -1, SQLITE_TRANSIENT);
    sqlite3_bind_text(u.st, 2, lease.owner.c_str(), -1, SQLITE_TRANSIENT);
    sqlite3_bind_int64(u.st, 3, lease.token);
    sqlite3_step(u.st);
}

// Token bucket in the shared database: 1 allowed, 0 refused, -1 when the database could not answer.
inline int rate_allow(sqlite3* db, const std::string& bucket, double capacity, double window_seconds) {
    if (capacity <= 0.0 || window_seconds <= 0.0) return 1;
    if (!detail::exec(db, "BEGIN IMMEDIATE")) return -1;
    long long now_ms = std::chrono::duration_cast<std::chrono::milliseconds>(std::chrono::system_clock::now().time_since_epoch()).count();
    double tokens = capacity;
    bool exists = false;
    {
        detail::Stmt s(db, "SELECT tokens, updated_ms FROM rate_buckets WHERE bucket = ?");
        if (!s.st) { detail::exec(db, "ROLLBACK"); return -1; }
        sqlite3_bind_text(s.st, 1, bucket.c_str(), -1, SQLITE_TRANSIENT);
        if (sqlite3_step(s.st) == SQLITE_ROW) {
            exists = true;
            double elapsed = static_cast<double>(now_ms - sqlite3_column_int64(s.st, 1)) / 1000.0;
            tokens = sqlite3_column_double(s.st, 0) + (elapsed > 0 ? elapsed : 0) * (capacity / window_seconds);
            if (tokens > capacity) tokens = capacity;
        }
    }
    bool allowed = tokens >= 1.0;
    if (allowed) tokens -= 1.0;
    detail::Stmt w(db, exists ? "UPDATE rate_buckets SET tokens = ?, updated_ms = ? WHERE bucket = ?"
                              : "INSERT INTO rate_buckets (tokens, updated_ms, bucket) VALUES (?,?,?)");
    if (!w.st) { detail::exec(db, "ROLLBACK"); return -1; }
    sqlite3_bind_double(w.st, 1, tokens);
    sqlite3_bind_int64(w.st, 2, now_ms);
    sqlite3_bind_text(w.st, 3, bucket.c_str(), -1, SQLITE_TRANSIENT);
    bool ok = sqlite3_step(w.st) == SQLITE_DONE;
    detail::exec(db, ok ? "COMMIT" : "ROLLBACK");
    return ok ? (allowed ? 1 : 0) : -1;
}

}  // namespace locks
