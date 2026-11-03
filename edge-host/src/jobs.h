#pragma once

// Asynchronous site generation queue (openspec: productionize-runtime-p1, group 4).
//
// The queue lives in generation_jobs (migration 014) and is accessed with the SQLite C API,
// so runners in separate processes can claim jobs in IMMEDIATE transactions. Every rule here
// is a plain SQL statement or a small function over one job, so the behaviour can be read off
// the code. Tunables come from the environment (see below).

#include <functional>
#include <sqlite3.h>

#include <chrono>
#include <cstdlib>
#include <optional>
#include <string>
#include <vector>

#include <filesystem>
#include "api.h"
#include "locks.h"

namespace jobs {

inline long env_long(const char* name, long fallback) {
    const char* v = std::getenv(name);
    if (!v || !*v) return fallback;
    char* end = nullptr;
    long parsed = std::strtol(v, &end, 10);
    return (end != v && *end == '\0' && parsed >= 0) ? parsed : fallback;
}

inline bool async_enabled() { return api::env_flag("ASYNC_GENERATION", true); }
inline long queue_max() { return env_long("JOB_QUEUE_MAX", 100); }
inline long lease_seconds() { return env_long("JOB_LEASE_SECONDS", 300); }
inline long max_attempts() { return env_long("JOB_MAX_ATTEMPTS", 3); }
inline long runner_count() { return env_long("ASYNC_GENERATION_CONCURRENCY", 2); }

// Backoff before a retry: 2, 4, 8 ... seconds, capped at 5 minutes.
inline long backoff_seconds(long attempts) {
    long delay = 2;
    for (long i = 1; i < attempts && delay < 300; ++i) delay *= 2;
    return delay > 300 ? 300 : delay;
}

// Opens the shared database file with a busy timeout, so concurrent writers wait briefly.
inline sqlite3* open_db() {
    sqlite3* db = nullptr;
    if (sqlite3_open_v2("hosting_admin.sqlite", &db, SQLITE_OPEN_READWRITE, nullptr) != SQLITE_OK) {
        if (db) sqlite3_close(db);
        return nullptr;
    }
    sqlite3_busy_timeout(db, 5000);
    return db;
}

// Owns one connection. Movable, not copyable: two owners of one handle would close it twice.
struct Db {
    sqlite3* db = nullptr;
    Db() : db(open_db()) {}
    Db(Db&& other) noexcept : db(other.db) { other.db = nullptr; }
    Db& operator=(Db&& other) noexcept {
        if (this != &other) {
            if (db) sqlite3_close(db);
            db = other.db;
            other.db = nullptr;
        }
        return *this;
    }
    Db(const Db&) = delete;
    Db& operator=(const Db&) = delete;
    ~Db() { if (db) sqlite3_close(db); }
    explicit operator bool() const { return db != nullptr; }
};

inline void exec(sqlite3* db, const char* sql) { sqlite3_exec(db, sql, nullptr, nullptr, nullptr); }

inline long long now_seconds() { return static_cast<long long>(api::now_epoch()); }

// One connection per process for checks on the request path (suspension, metrics). Opening and
// closing a connection per request makes SQLite checkpoint the WAL each time, which competes with
// the other writers for the lock. A worker is single-threaded, so one handle is safe to keep.
inline Db& process_connection() {
    static Db conn;
    if (!conn) conn = Db();
    return conn;
}

// Number of jobs waiting to run. Used for backpressure and for /metrics.
inline long long queued_count(sqlite3* db) {
    sqlite3_stmt* st = nullptr;
    long long n = 0;
    if (sqlite3_prepare_v2(db, "SELECT COUNT(*) FROM generation_jobs WHERE status = 'queued'", -1, &st, nullptr) == SQLITE_OK &&
        sqlite3_step(st) == SQLITE_ROW) {
        n = sqlite3_column_int64(st, 0);
    }
    sqlite3_finalize(st);
    return n;
}

struct Enqueued {
    long long id = 0;
    bool created = false;   // false when an existing job was returned
    bool rejected = false;  // queue full: the caller answers 503
};

// Queues a re-render of `site_id`. A request with the same idempotency key, or a request
// while a job for the site is still waiting, returns that job instead of adding another.
inline Enqueued enqueue(sqlite3* db, long long site_id, const std::string& idempotency_key) {
    Enqueued out;
    if (!idempotency_key.empty()) {
        sqlite3_stmt* st = nullptr;
        sqlite3_prepare_v2(db, "SELECT id FROM generation_jobs WHERE idempotency_key = ?", -1, &st, nullptr);
        sqlite3_bind_text(st, 1, idempotency_key.c_str(), -1, SQLITE_TRANSIENT);
        if (sqlite3_step(st) == SQLITE_ROW) out.id = sqlite3_column_int64(st, 0);
        sqlite3_finalize(st);
        if (out.id) return out;
    }
    sqlite3_stmt* st = nullptr;
    sqlite3_prepare_v2(db, "SELECT id FROM generation_jobs WHERE site_id = ? AND status = 'queued' ORDER BY id DESC LIMIT 1",
                       -1, &st, nullptr);
    sqlite3_bind_int64(st, 1, site_id);
    if (sqlite3_step(st) == SQLITE_ROW) out.id = sqlite3_column_int64(st, 0);
    sqlite3_finalize(st);
    if (out.id) return out;

    if (queued_count(db) >= queue_max()) {
        out.rejected = true;
        return out;
    }
    std::string now = api::now_string();
    sqlite3_stmt* ins = nullptr;
    sqlite3_prepare_v2(db,
        "INSERT INTO generation_jobs (site_id, kind, status, max_attempts, idempotency_key, run_after, created_at, updated_at) "
        "VALUES (?, 'rerender', 'queued', ?, ?, 0, ?, ?)", -1, &ins, nullptr);
    sqlite3_bind_int64(ins, 1, site_id);
    sqlite3_bind_int64(ins, 2, max_attempts());
    if (idempotency_key.empty()) sqlite3_bind_null(ins, 3);
    else sqlite3_bind_text(ins, 3, idempotency_key.c_str(), -1, SQLITE_TRANSIENT);
    sqlite3_bind_text(ins, 4, now.c_str(), -1, SQLITE_TRANSIENT);
    sqlite3_bind_text(ins, 5, now.c_str(), -1, SQLITE_TRANSIENT);
    if (sqlite3_step(ins) == SQLITE_DONE) {
        out.id = sqlite3_last_insert_rowid(db);
        out.created = true;
    }
    sqlite3_finalize(ins);
    return out;
}

struct Claimed {
    long long id = 0;
    long long site_id = 0;
    long long attempts = 0;
};

// Claims the oldest runnable job in one IMMEDIATE transaction: a queued job whose backoff has
// passed, or a running job whose lease expired (its runner died).
inline std::optional<Claimed> claim_next(sqlite3* db) {
    long long now = now_seconds();
    const char* find =
        "SELECT id, site_id, attempts FROM generation_jobs "
        "WHERE (status = 'queued' AND run_after <= ?) OR (status = 'running' AND lease_until < ?) "
        "ORDER BY id LIMIT 1";
    // Look first without a write lock: idle runners must not take the database lock every second.
    sqlite3_stmt* pick = nullptr;
    sqlite3_prepare_v2(db, find, -1, &pick, nullptr);
    sqlite3_bind_int64(pick, 1, now);
    sqlite3_bind_int64(pick, 2, now);
    if (sqlite3_step(pick) != SQLITE_ROW) {
        sqlite3_finalize(pick);
        return std::nullopt;
    }
    sqlite3_finalize(pick);

    // A candidate exists: take the write lock and claim it, re-checking inside the transaction.
    exec(db, "BEGIN IMMEDIATE");
    pick = nullptr;
    sqlite3_prepare_v2(db, find, -1, &pick, nullptr);
    sqlite3_bind_int64(pick, 1, now);
    sqlite3_bind_int64(pick, 2, now);
    std::optional<Claimed> claimed;
    if (sqlite3_step(pick) == SQLITE_ROW) {
        Claimed c;
        c.id = sqlite3_column_int64(pick, 0);
        c.site_id = sqlite3_column_int64(pick, 1);
        c.attempts = sqlite3_column_int64(pick, 2) + 1;
        claimed = c;
    }
    sqlite3_finalize(pick);
    if (claimed) {
        sqlite3_stmt* up = nullptr;
        sqlite3_prepare_v2(db,
            "UPDATE generation_jobs SET status = 'running', attempts = ?, lease_until = ?, updated_at = ? WHERE id = ?",
            -1, &up, nullptr);
        sqlite3_bind_int64(up, 1, claimed->attempts);
        sqlite3_bind_int64(up, 2, now + lease_seconds());
        std::string ts = api::now_string();
        sqlite3_bind_text(up, 3, ts.c_str(), -1, SQLITE_TRANSIENT);
        sqlite3_bind_int64(up, 4, claimed->id);
        sqlite3_step(up);
        sqlite3_finalize(up);
    }
    exec(db, "COMMIT");
    return claimed;
}

// Records the outcome of a run. Success publishes the release and supersedes older waiting
// jobs for the site. Failure retries with backoff until max_attempts, then marks the job failed.
inline void finish(sqlite3* db, const Claimed& job, bool ok, const std::string& error, const std::string& release) {
    std::string ts = api::now_string();
    sqlite3_stmt* st = nullptr;
    if (ok) {
        sqlite3_prepare_v2(db,
            "UPDATE generation_jobs SET status = 'done', error = '', release = ?, lease_until = 0, updated_at = ? WHERE id = ?",
            -1, &st, nullptr);
        sqlite3_bind_text(st, 1, release.c_str(), -1, SQLITE_TRANSIENT);
        sqlite3_bind_text(st, 2, ts.c_str(), -1, SQLITE_TRANSIENT);
        sqlite3_bind_int64(st, 3, job.id);
        sqlite3_step(st);
        sqlite3_finalize(st);
        // A newer render supersedes older jobs for the same site that have not started yet.
        sqlite3_prepare_v2(db,
            "UPDATE generation_jobs SET status = 'superseded', updated_at = ? "
            "WHERE site_id = ? AND status = 'queued' AND id < ?", -1, &st, nullptr);
        sqlite3_bind_text(st, 1, ts.c_str(), -1, SQLITE_TRANSIENT);
        sqlite3_bind_int64(st, 2, job.site_id);
        sqlite3_bind_int64(st, 3, job.id);
        sqlite3_step(st);
        sqlite3_finalize(st);
        return;
    }
    bool retry = job.attempts < max_attempts();
    sqlite3_prepare_v2(db,
        "UPDATE generation_jobs SET status = ?, error = ?, run_after = ?, lease_until = 0, updated_at = ? WHERE id = ?",
        -1, &st, nullptr);
    sqlite3_bind_text(st, 1, retry ? "queued" : "failed", -1, SQLITE_STATIC);
    sqlite3_bind_text(st, 2, error.c_str(), -1, SQLITE_TRANSIENT);
    sqlite3_bind_int64(st, 3, now_seconds() + (retry ? backoff_seconds(job.attempts) : 0));
    sqlite3_bind_text(st, 4, ts.c_str(), -1, SQLITE_TRANSIENT);
    sqlite3_bind_int64(st, 5, job.id);
    sqlite3_step(st);
    sqlite3_finalize(st);
}

// Runs one claimed job: the engine re-renders the site into staging and publishes it only on success.
inline void run_one(sqlite3* db, const Claimed& job, const std::string& engine_dir, const std::string& domain) {
    // One publisher per site across processes and nodes (openspec: plan-scale-out, 4.2). The engine checks the fencing
    // token right before it swaps the release, so a holder that stalled past its lease cannot publish.
    locks::Lease lease = locks::acquire(db, "site:" + domain, locks::owner_id(), lease_seconds());
    if (!lease.held && !lease.error) {
        finish(db, job, false, "site is being published by another node", "");
        return;
    }
    if (lease.held) {
        std::error_code ec;
        setenv("SS_FENCE_DB", std::filesystem::absolute("hosting_admin.sqlite", ec).string().c_str(), 1);
        setenv("SS_FENCE_RESOURCE", lease.resource.c_str(), 1);
        setenv("SS_FENCE_OWNER", lease.owner.c_str(), 1);
        setenv("SS_FENCE_TOKEN", std::to_string(lease.token).c_str(), 1);
    }
    int rc = -1;
    std::string out = api::run_process({"python3", engine_dir + "/site_render.py", "rerender", "--site-dir",
                                        engine_dir + "/output/" + domain}, 120, rc);
    unsetenv("SS_FENCE_DB");
    unsetenv("SS_FENCE_RESOURCE");
    unsetenv("SS_FENCE_OWNER");
    unsetenv("SS_FENCE_TOKEN");
    if (lease.held) locks::release(db, lease);
    if (rc == 0) {
        finish(db, job, true, "", "rel-" + std::to_string(job.id));
    } else {
        finish(db, job, false, "render failed", "");
    }
}

// Runner loop, one per runner process forked by the master. Sleeps when the queue is empty.
// `idle` runs on the runner's own connection whenever the queue is empty (every second). It is how
// the lead notices and retention run without a second process forking children from the master.
inline void runner_loop(const std::function<void(sqlite3*)>& idle = {}) {
    // One connection for the life of the runner. Opening and closing a connection every second
    // would make SQLite checkpoint the WAL each time, and that competes with the master and the
    // workers for the write lock.
    jobs::Db conn;
    while (true) {
        if (!conn) {
            sleep(1);
            conn = jobs::Db();
            continue;
        }
        auto job = claim_next(conn.db);
        if (!job) {
            if (idle) idle(conn.db);
            sleep(1);
            continue;
        }
        sqlite3_stmt* st = nullptr;
        std::string domain;
        sqlite3_prepare_v2(conn.db, "SELECT domain FROM user_sites WHERE id = ?", -1, &st, nullptr);
        sqlite3_bind_int64(st, 1, job->site_id);
        if (sqlite3_step(st) == SQLITE_ROW) domain = reinterpret_cast<const char*>(sqlite3_column_text(st, 0));
        sqlite3_finalize(st);
        std::string engine = api::engine_dir();
        if (domain.empty() || engine.empty() || !api::valid_domain(domain)) {
            finish(conn.db, *job, false, "site not found", "");
            continue;
        }
        run_one(conn.db, *job, engine, domain);
    }
}

}  // namespace jobs
