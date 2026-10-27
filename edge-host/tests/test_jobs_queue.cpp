// Unit tests for the generation queue (openspec: productionize-runtime-p1, 4.7).
// Runs in a temporary directory with its own hosting_admin.sqlite, because jobs::open_db()
// opens that file relative to the working directory.
#include <sqlite3.h>
#include <unistd.h>

#include <cstdio>
#include <cstdlib>
#include <filesystem>
#include <string>

#include "jobs.h"

namespace {

int failures = 0;

#define EXPECT_TRUE(cond)                                                \
    do {                                                                 \
        if (!(cond)) {                                                   \
            std::fprintf(stderr, "%s:%d: expected true: %s\n", __FILE__, \
                         __LINE__, #cond);                               \
            ++failures;                                                  \
        }                                                                \
    } while (0)

void exec_sql(sqlite3* db, const char* sql) {
    char* err = nullptr;
    if (sqlite3_exec(db, sql, nullptr, nullptr, &err) != SQLITE_OK) {
        std::fprintf(stderr, "sql failed: %s\n", err ? err : "?");
        std::exit(2);
    }
}

long long scalar(sqlite3* db, const char* sql) {
    sqlite3_stmt* st = nullptr;
    sqlite3_prepare_v2(db, sql, -1, &st, nullptr);
    long long v = sqlite3_step(st) == SQLITE_ROW ? sqlite3_column_int64(st, 0) : -1;
    sqlite3_finalize(st);
    return v;
}

void backoff_grows_and_is_capped() {
    EXPECT_TRUE(jobs::backoff_seconds(1) == 2);
    EXPECT_TRUE(jobs::backoff_seconds(2) == 4);
    EXPECT_TRUE(jobs::backoff_seconds(3) == 8);
    EXPECT_TRUE(jobs::backoff_seconds(40) == 300);
}

}  // namespace

int main() {
    backoff_grows_and_is_capped();

    namespace fs = std::filesystem;
    fs::path dir = fs::temp_directory_path() / ("jobs-queue-test-" + std::to_string(getpid()));
    fs::remove_all(dir);
    fs::create_directories(dir);
    if (chdir(dir.c_str()) != 0) return 2;
    setenv("JOB_MAX_ATTEMPTS", "3", 1);
    setenv("JOB_QUEUE_MAX", "100", 1);

    {
        sqlite3* db = nullptr;
        sqlite3_open("hosting_admin.sqlite", &db);
        exec_sql(db, "CREATE TABLE user_sites (id INTEGER PRIMARY KEY, user_id INTEGER, name TEXT, domain TEXT,"
                     " template TEXT, created_at TEXT, content_version INTEGER);"
                     "INSERT INTO user_sites VALUES (1, 1, 'S', 's-u1', 'salon', 'now', 1);"
                     "INSERT INTO user_sites VALUES (2, 1, 'T', 't-u1', 'salon', 'now', 1);");
        std::FILE* migration = std::fopen(MIGRATION_PATH, "rb");
        if (!migration) return 2;
        std::string sql;
        char buf[4096];
        size_t n;
        while ((n = std::fread(buf, 1, sizeof(buf), migration)) > 0) sql.append(buf, n);
        std::fclose(migration);
        exec_sql(db, sql.c_str());
        sqlite3_close(db);
    }

    {
    jobs::Db q;
    EXPECT_TRUE(static_cast<bool>(q));
    sqlite3* db = q.db;

    // Coalescing: a second request while the first is waiting returns the same job.
    auto first = jobs::enqueue(db, 1, "");
    auto again = jobs::enqueue(db, 1, "");
    EXPECT_TRUE(first.created && first.id > 0);
    EXPECT_TRUE(!again.created && again.id == first.id);

    // Idempotency key: the same key maps to the same job even for another site.
    auto keyed = jobs::enqueue(db, 2, "key-1");
    auto keyed_again = jobs::enqueue(db, 2, "key-1");
    EXPECT_TRUE(keyed.id == keyed_again.id && keyed.created && !keyed_again.created);

    // State transitions and retry with backoff, then failure after max attempts.
    auto claim = jobs::claim_next(db);
    EXPECT_TRUE(claim && claim->id == first.id && claim->attempts == 1);
    EXPECT_TRUE(scalar(db, "SELECT COUNT(*) FROM generation_jobs WHERE status='running'") >= 1);
    jobs::finish(db, *claim, false, "render failed", "");
    EXPECT_TRUE(scalar(db, "SELECT COUNT(*) FROM generation_jobs WHERE id=1 AND status='queued' AND run_after > 0") == 1);
    // Job 1 is in backoff, so the next claim must not return it (another site's job may be returned).
    auto other = jobs::claim_next(db);
    EXPECT_TRUE(!other || other->id != first.id);
    exec_sql(db, "UPDATE generation_jobs SET run_after = 0 WHERE id = 1");
    claim = jobs::claim_next(db);
    EXPECT_TRUE(claim && claim->attempts == 2);
    jobs::finish(db, *claim, false, "render failed", "");
    exec_sql(db, "UPDATE generation_jobs SET run_after = 0 WHERE id = 1");
    claim = jobs::claim_next(db);
    EXPECT_TRUE(claim && claim->attempts == 3);
    jobs::finish(db, *claim, false, "render failed", "");
    EXPECT_TRUE(scalar(db, "SELECT COUNT(*) FROM generation_jobs WHERE id=1 AND status='failed'") == 1);

    // A success publishes the release and supersedes older jobs of the same site that are still queued.
    exec_sql(db, "INSERT INTO generation_jobs (id, site_id, status, attempts, run_after, lease_until, created_at, updated_at)"
                 " VALUES (50, 2, 'queued', 0, 9999999999, 0, 'now', 'now'),"
                 "        (51, 2, 'running', 1, 0, 1, 'now', 'now')");
    claim = jobs::claim_next(db);  // 51 holds an expired lease, so it is reclaimed
    EXPECT_TRUE(claim && claim->id == 51 && claim->attempts == 2);
    jobs::finish(db, *claim, true, "", "rel-51");
    EXPECT_TRUE(scalar(db, "SELECT COUNT(*) FROM generation_jobs WHERE id=50 AND status='superseded'") == 1);
    EXPECT_TRUE(scalar(db, "SELECT COUNT(*) FROM generation_jobs WHERE id=51 AND status='done' AND release='rel-51'") == 1);

    // A running job whose lease expired (its runner died) is reclaimed by the next claim.
    exec_sql(db, "INSERT INTO generation_jobs (id, site_id, status, attempts, lease_until, created_at, updated_at)"
                 " VALUES (60, 1, 'running', 1, 1, 'now', 'now')");
    claim = jobs::claim_next(db);
    EXPECT_TRUE(claim && claim->id == 60 && claim->attempts == 2);
    jobs::finish(db, *claim, true, "", "rel-60");

    // Backpressure: a full queue rejects new work.
    setenv("JOB_QUEUE_MAX", "0", 1);
    auto full = jobs::enqueue(db, 2, "");
    EXPECT_TRUE(full.rejected && full.id == 0);
    setenv("JOB_QUEUE_MAX", "100", 1);

    }  // the connection closes here, before the directory is removed
    fs::remove_all(dir);
    chdir("/");
    if (failures == 0) {
        std::printf("test_jobs_queue: all checks passed\n");
        return 0;
    }
    std::fprintf(stderr, "test_jobs_queue: %d failure(s)\n", failures);
    return 1;
}
