#pragma once
// Shared leases with fencing and the shared rate bucket (openspec: plan-scale-out, group 4).
// Both live in the shared database, so they coordinate every process and every node that uses it.

#include "store.h"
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

// Takes the lease when it is free, expired, or already ours. Taking over an expired lease raises the token.
inline Lease acquire(store::Handle db, const std::string& resource, const std::string& owner, long ttl_seconds) {
    Lease lease;
    lease.resource = resource;
    lease.owner = owner;
    if (!store::begin_write(db)) { lease.error = true; return lease; }
    long long now = now_seconds();
    bool exists = false;
    std::string holder;
    long long token = 0, expires = 0;
    {
        store::Stmt s(db, "SELECT owner, fencing_token, expires_at FROM locks WHERE resource = ?");
        if (!s) {
            store::rollback(db);
            lease.error = true;
            return lease;
        }
        s.bind(1, resource);
        if (s.row()) {
            exists = true;
            holder = s.text(0);
            token = s.i64(1);
            expires = s.i64(2);
        }
    }
    bool ok = false;
    if (!exists) {
        store::Stmt i(db, "INSERT INTO locks (resource, owner, fencing_token, expires_at) VALUES (?,?,1,?)");
        if (i) {
            i.bind(1, resource);
            i.bind(2, owner);
            i.bind(3, now + ttl_seconds);
            ok = i.run();
            lease.token = 1;
        }
    } else if (holder == owner && expires > now) {
        store::Stmt u(db, "UPDATE locks SET expires_at = ? WHERE resource = ?");
        if (u) {
            u.bind(1, now + ttl_seconds);
            u.bind(2, resource);
            ok = u.run();
            lease.token = token;
        }
    } else if (expires <= now) {
        store::Stmt u(db, "UPDATE locks SET owner = ?, fencing_token = fencing_token + 1, expires_at = ? WHERE resource = ?");
        if (u) {
            u.bind(1, owner);
            u.bind(2, now + ttl_seconds);
            u.bind(3, resource);
            ok = u.run();
            lease.token = token + 1;
        }
    }
    if (ok) store::commit(db); else store::rollback(db);
    lease.held = ok;
    return lease;
}

// True while this lease is still the current one: same owner, same token, not expired.
inline bool valid(store::Handle db, const Lease& lease) {
    if (!lease.held) return false;
    store::Stmt s(db, "SELECT 1 FROM locks WHERE resource = ? AND owner = ? AND fencing_token = ? AND expires_at > ?");
    if (!s) return false;
    s.bind(1, lease.resource);
    s.bind(2, lease.owner);
    s.bind(3, lease.token);
    s.bind(4, now_seconds());
    return s.row();
}

inline bool renew(store::Handle db, const Lease& lease, long ttl_seconds) {
    store::Stmt u(db, "UPDATE locks SET expires_at = ? WHERE resource = ? AND owner = ? AND fencing_token = ? AND expires_at > ?");
    if (!u) return false;
    long long now = now_seconds();
    u.bind(1, now + ttl_seconds);
    u.bind(2, lease.resource);
    u.bind(3, lease.owner);
    u.bind(4, lease.token);
    u.bind(5, now);
    return u.run() && store::changes(db) == 1;
}

// Frees the lease but keeps the row, so the token never goes backwards.
inline void release(store::Handle db, const Lease& lease) {
    store::Stmt u(db, "UPDATE locks SET expires_at = 0 WHERE resource = ? AND owner = ? AND fencing_token = ?");
    if (!u) return;
    u.bind(1, lease.resource);
    u.bind(2, lease.owner);
    u.bind(3, lease.token);
    u.run();
}

// Token bucket in the shared database: 1 allowed, 0 refused, -1 when the database could not answer.
inline int rate_allow(store::Handle db, const std::string& bucket, double capacity, double window_seconds) {
    if (capacity <= 0.0 || window_seconds <= 0.0) return 1;
    if (!store::begin_write(db)) return -1;
    long long now_ms = std::chrono::duration_cast<std::chrono::milliseconds>(std::chrono::system_clock::now().time_since_epoch()).count();
    double tokens = capacity;
    bool exists = false;
    {
        store::Stmt s(db, "SELECT tokens, updated_ms FROM rate_buckets WHERE bucket = ?");
        if (!s) { store::rollback(db); return -1; }
        s.bind(1, bucket);
        if (s.row()) {
            exists = true;
            double elapsed = static_cast<double>(now_ms - s.i64(1)) / 1000.0;
            tokens = s.f64(0) + (elapsed > 0 ? elapsed : 0) * (capacity / window_seconds);
            if (tokens > capacity) tokens = capacity;
        }
    }
    bool allowed = tokens >= 1.0;
    if (allowed) tokens -= 1.0;
    store::Stmt w(db, exists ? "UPDATE rate_buckets SET tokens = ?, updated_ms = ? WHERE bucket = ?"
                              : "INSERT INTO rate_buckets (tokens, updated_ms, bucket) VALUES (?,?,?)");
    if (!w) { store::rollback(db); return -1; }
    w.bind(1, tokens);
    w.bind(2, now_ms);
    w.bind(3, bucket);
    bool ok = w.run();
    if (ok) store::commit(db); else store::rollback(db);
    return ok ? (allowed ? 1 : 0) : -1;
}

}  // namespace locks
