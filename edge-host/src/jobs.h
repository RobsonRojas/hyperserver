#pragma once

// Asynchronous site generation queue (openspec: productionize-runtime-p1, group 4).
//
// The queue lives in generation_jobs (migration 014) and is accessed with the SQLite C API,
// so runners in separate processes can claim jobs in IMMEDIATE transactions. Every rule here
// is a plain SQL statement or a small function over one job, so the behaviour can be read off
// the code. Tunables come from the environment (see below).

#include <functional>
#include "store.h"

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

// Gives the engine child the lease it publishes under (SS_FENCE_*). The engine checks it right
// before swapping or moving the release pointer, so a holder that stalled writes nothing.
inline void export_fence(const locks::Lease& lease) {
    if (!lease.held) return;
    std::error_code ec;
    if (store::configured_backend() == store::Backend::Postgres) {
        // The engine asks this binary, which already reaches the database through its environment.
        char exe[4096] = {0};
        ssize_t n = readlink("/proc/self/exe", exe, sizeof(exe) - 1);
        setenv("SS_FENCE_EDGE", n > 0 ? exe : "", 1);
    } else {
        setenv("SS_FENCE_DB", std::filesystem::absolute("hosting_admin.sqlite", ec).string().c_str(), 1);
    }
    setenv("SS_FENCE_RESOURCE", lease.resource.c_str(), 1);
    setenv("SS_FENCE_OWNER", lease.owner.c_str(), 1);
    setenv("SS_FENCE_TOKEN", std::to_string(lease.token).c_str(), 1);
}

inline void clear_fence() {
    unsetenv("SS_FENCE_DB");
    unsetenv("SS_FENCE_EDGE");
    unsetenv("SS_FENCE_RESOURCE");
    unsetenv("SS_FENCE_OWNER");
    unsetenv("SS_FENCE_TOKEN");
}

// Backoff before a retry: 2, 4, 8 ... seconds, capped at 5 minutes.
inline long backoff_seconds(long attempts) {
    long delay = 2;
    for (long i = 1; i < attempts && delay < 300; ++i) delay *= 2;
    return delay > 300 ? 300 : delay;
}

// The connection type lives in store.h; these names stay for the modules that already use them.
using Db = store::Db;
inline store::Handle open_db() { return store::Db::open_default(); }

inline void exec(store::Handle db, const char* sql) { store::exec(db, sql); }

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
inline long long queued_count(store::Handle db) {
    store::Stmt st;
    long long n = 0;
    if (st.prepare(db, "SELECT COUNT(*) FROM generation_jobs WHERE status = 'queued'") &&
        st.row()) {
        n = st.i64(0);
    }
    st.finalize();
    return n;
}

struct Enqueued {
    long long id = 0;
    bool created = false;   // false when an existing job was returned
    bool rejected = false;  // queue full: the caller answers 503
};

// Queues a re-render of `site_id`. A request with the same idempotency key, or a request
// while a job for the site is still waiting, returns that job instead of adding another.
inline Enqueued enqueue(store::Handle db, long long site_id, const std::string& idempotency_key) {
    Enqueued out;
    // Look, decide and insert as one step across every process and node: otherwise concurrent requests for one site
    // each see "nothing waiting" and each queue a job, and the queue limit can be overrun the same way.
    const bool own_tx = store::begin_write(db);
    struct End { store::Handle db; bool own; ~End() { if (own) store::commit(db); } } end{db, own_tx};
    if (!idempotency_key.empty()) {
        store::Stmt st;
        st.prepare(db, "SELECT id FROM generation_jobs WHERE idempotency_key = ?");
        st.bind(1, idempotency_key);
        if (st.row()) out.id = st.i64(0);
        st.finalize();
        if (out.id) return out;
    }
    store::Stmt st;
    st.prepare(db, "SELECT id FROM generation_jobs WHERE site_id = ? AND status = 'queued' ORDER BY id DESC LIMIT 1");
    st.bind(1, site_id);
    if (st.row()) out.id = st.i64(0);
    st.finalize();
    if (out.id) return out;

    if (queued_count(db) >= queue_max()) {
        out.rejected = true;
        return out;
    }
    std::string now = api::now_string();
    store::Stmt ins;
    ins.prepare(db, "INSERT INTO generation_jobs (site_id, kind, status, max_attempts, idempotency_key, run_after, created_at, updated_at) "
        "VALUES (?, 'rerender', 'queued', ?, ?, 0, ?, ?)");
    ins.bind(1, site_id);
    ins.bind(2, max_attempts());
    if (idempotency_key.empty()) ins.bind_null(3);
    else ins.bind(3, idempotency_key);
    ins.bind(4, now);
    ins.bind(5, now);
    if (ins.run()) {
        out.id = store::last_insert_id(db);
        out.created = true;
    }
    ins.finalize();
    return out;
}

struct Claimed {
    long long id = 0;
    long long site_id = 0;
    long long attempts = 0;
};

// Claims the oldest runnable job in one IMMEDIATE transaction: a queued job whose backoff has
// passed, or a running job whose lease expired (its runner died).
inline std::optional<Claimed> claim_next(store::Handle db) {
    long long now = now_seconds();
    const char* find =
        "SELECT id, site_id, attempts FROM generation_jobs "
        "WHERE (status = 'queued' AND run_after <= ?) OR (status = 'running' AND lease_until < ?) "
        "ORDER BY id LIMIT 1";
    // Look first without a write lock: idle runners must not take the database lock every second.
    store::Stmt pick;
    pick.prepare(db, find);
    pick.bind(1, now);
    pick.bind(2, now);
    if (!pick.row()) {
        pick.finalize();
        return std::nullopt;
    }
    pick.finalize();

    // A candidate exists: take the write lock and claim it, re-checking inside the transaction.
    store::begin_write(db);
    pick.finalize();
    pick.prepare(db, find);
    pick.bind(1, now);
    pick.bind(2, now);
    std::optional<Claimed> claimed;
    if (pick.row()) {
        Claimed c;
        c.id = pick.i64(0);
        c.site_id = pick.i64(1);
        c.attempts = pick.i64(2) + 1;
        claimed = c;
    }
    pick.finalize();
    if (claimed) {
        store::Stmt up;
        up.prepare(db, "UPDATE generation_jobs SET status = 'running', attempts = ?, lease_until = ?, updated_at = ? WHERE id = ?");
        up.bind(1, claimed->attempts);
        up.bind(2, now + lease_seconds());
        std::string ts = api::now_string();
        up.bind(3, ts);
        up.bind(4, claimed->id);
        up.run();
        up.finalize();
    }
    store::commit(db);
    return claimed;
}

// Records the outcome of a run. Success publishes the release and supersedes older waiting
// jobs for the site. Failure retries with backoff until max_attempts, then marks the job failed.
inline void finish(store::Handle db, const Claimed& job, bool ok, const std::string& error, const std::string& release) {
    std::string ts = api::now_string();
    store::Stmt st;
    if (ok) {
        st.prepare(db, "UPDATE generation_jobs SET status = 'done', error = '', release = ?, lease_until = 0, updated_at = ? WHERE id = ?");
        st.bind(1, release);
        st.bind(2, ts);
        st.bind(3, job.id);
        st.run();
        st.finalize();
        // A newer render supersedes older jobs for the same site that have not started yet.
        st.prepare(db, "UPDATE generation_jobs SET status = 'superseded', updated_at = ? "
            "WHERE site_id = ? AND status = 'queued' AND id < ?");
        st.bind(1, ts);
        st.bind(2, job.site_id);
        st.bind(3, job.id);
        st.run();
        st.finalize();
        return;
    }
    bool retry = job.attempts < max_attempts();
    st.prepare(db, "UPDATE generation_jobs SET status = ?, error = ?, run_after = ?, lease_until = 0, updated_at = ? WHERE id = ?");
    st.bind(1, retry ? "queued" : "failed");
    st.bind(2, error);
    st.bind(3, now_seconds() + (retry ? backoff_seconds(job.attempts) : 0));
    st.bind(4, ts);
    st.bind(5, job.id);
    st.run();
    st.finalize();
}

// Runs one claimed job: the engine re-renders the site into staging and publishes it only on success.
inline void run_one(store::Handle db, const Claimed& job, const std::string& engine_dir, const std::string& domain) {
    // One publisher per site across processes and nodes (openspec: plan-scale-out, 4.2). The engine checks the fencing
    // token right before it swaps the release, so a holder that stalled past its lease cannot publish.
    locks::Lease lease = locks::acquire(db, "site:" + domain, locks::owner_id(), lease_seconds());
    if (!lease.held && !lease.error) {
        finish(db, job, false, "site is being published by another node", "");
        return;
    }
    export_fence(lease);
    int rc = -1;
    std::string out = api::run_process({"python3", engine_dir + "/site_render.py", "rerender", "--site-dir",
                                        engine_dir + "/output/" + domain}, 120, rc);
    clear_fence();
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
inline void runner_loop(const std::function<void(store::Handle )>& idle = {}) {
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
        if (store::read_only()) { sleep(1); continue; }   // maintenance: no jobs are claimed, nothing is written
        auto job = claim_next(conn.db);
        if (!job) {
            if (idle) idle(conn.db);
            sleep(1);
            continue;
        }
        store::Stmt st;
        std::string domain;
        st.prepare(conn.db, "SELECT domain FROM user_sites WHERE id = ?");
        st.bind(1, job->site_id);
        if (st.row()) domain = st.text(0);
        st.finalize();
        std::string engine = api::engine_dir();
        if (domain.empty() || engine.empty() || !api::valid_domain(domain)) {
            finish(conn.db, *job, false, "site not found", "");
            continue;
        }
        run_one(conn.db, *job, engine, domain);
    }
}

}  // namespace jobs
