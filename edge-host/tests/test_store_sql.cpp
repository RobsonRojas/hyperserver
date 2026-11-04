// The dialect helpers in store.h (openspec: plan-scale-out, 2.1/2.3): what each one renders for SQLite and Postgres,
// and that the SQLite renderings actually run on SQLite. `test_store_sql dump-pg` prints the Postgres renderings,
// one per line, so tests/test_store_sql_pg.py can run them against a real Postgres.
#include <cstdio>
#include <cstring>
#include <string>

#include "store.h"

namespace {
int failures = 0;
void expect_eq(const std::string& got, const std::string& want, int line) {
    if (got != want) { std::fprintf(stderr, "line %d:\n  got : %s\n  want: %s\n", line, got.c_str(), want.c_str()); ++failures; }
}
#define EXPECT_EQ(a, b) expect_eq((a), (b), __LINE__)

std::string scalar(store::Handle db, const std::string& sql) {
    store::Stmt s(db, sql);
    return s && s.row() ? s.text(0) : "<error>";
}
}  // namespace

int main(int argc, char** argv) {
    namespace sql = store::sql;
    if (argc > 1 && std::strcmp(argv[1], "dump-pg") == 0) {
        store::dialect() = store::Dialect::Postgres;
        std::printf("SELECT %s\n", sql::now().c_str());
        std::printf("SELECT %s\n", sql::ago("48 hours").c_str());
        std::printf("SELECT %s\n", sql::minus("'2026-01-01 00:00:00'", "90 days").c_str());
        std::printf("SELECT %s\n", sql::plus_months("'2026-01-31 10:00:00'", "2").c_str());
        std::printf("SELECT %s\n", sql::age_seconds("'2020-01-01 00:00:00'").c_str());
        std::printf("SELECT %s\n", sql::older_than_param("'2020-01-01 00:00:00'").c_str());
        std::printf("%s\n", sql::insert_ignore("t (k, v) VALUES (?, ?)").c_str());
        std::printf("%s\n", sql::upsert("t (k, v) VALUES (?, ?)", "k", "v").c_str());
        return 0;
    }

    store::dialect() = store::Dialect::Sqlite;
    EXPECT_EQ(sql::now(), "datetime('now')");
    EXPECT_EQ(sql::ago("48 hours"), "datetime('now', '-48 hours')");
    EXPECT_EQ(sql::minus("?", "90 days"), "datetime(?, '-90 days')");
    EXPECT_EQ(sql::plus_months("a.created_at", "?"), "datetime(a.created_at, '+' || ? || ' months')");
    EXPECT_EQ(sql::older_than_param("closed_at"), "julianday(closed_at) < julianday('now', ?)");
    EXPECT_EQ(sql::insert_ignore("t (a) VALUES (?)"), "INSERT OR IGNORE INTO t (a) VALUES (?)");
    EXPECT_EQ(sql::upsert("t (k, v) VALUES (?, ?)", "k", "v"), "INSERT OR REPLACE INTO t (k, v) VALUES (?, ?)");

    store::dialect() = store::Dialect::Postgres;
    EXPECT_EQ(sql::now(), "to_char(now() AT TIME ZONE 'utc', 'YYYY-MM-DD HH24:MI:SS')");
    EXPECT_EQ(sql::insert_ignore("t (a) VALUES (?)"), "INSERT INTO t (a) VALUES (?) ON CONFLICT DO NOTHING");
    EXPECT_EQ(sql::upsert("t (k, a, b) VALUES (?, ?, ?)", "k", "a, b"),
              "INSERT INTO t (k, a, b) VALUES (?, ?, ?) ON CONFLICT (k) DO UPDATE SET a = EXCLUDED.a, b = EXCLUDED.b");
    EXPECT_EQ(sql::upsert("t (k1, k2, v) VALUES (?, ?, ?)", "k1, k2", "v"),
              "INSERT INTO t (k1, k2, v) VALUES (?, ?, ?) ON CONFLICT (k1, k2) DO UPDATE SET v = EXCLUDED.v");
    store::dialect() = store::Dialect::Sqlite;

    // The SQLite renderings run on SQLite and mean what they say.
    store::Handle db = store::Db::open_file(":memory:", true);
    EXPECT_EQ(scalar(db, "SELECT " + sql::minus("'2026-04-01 00:00:00'", "90 days")), "2026-01-01 00:00:00");
    EXPECT_EQ(scalar(db, "SELECT " + sql::plus_months("'2026-01-15 10:00:00'", "2")), "2026-03-15 10:00:00");
    EXPECT_EQ(scalar(db, "SELECT " + sql::age_seconds("'2020-01-01 00:00:00'") + " > 100000000"), "1");
    store::exec(db, "CREATE TABLE t (k TEXT PRIMARY KEY, v INTEGER)");
    { store::Stmt s(db, sql::upsert("t (k, v) VALUES (?, ?)", "k", "v")); s.bind(1, "a"); s.bind(2, 1); EXPECT_EQ(s.run() ? "ok" : "no", "ok"); }
    { store::Stmt s(db, sql::upsert("t (k, v) VALUES (?, ?)", "k", "v")); s.bind(1, "a"); s.bind(2, 2); s.run(); }
    { store::Stmt s(db, sql::insert_ignore("t (k, v) VALUES (?, ?)")); s.bind(1, "a"); s.bind(2, 9); s.run(); }
    EXPECT_EQ(scalar(db, "SELECT v FROM t WHERE k = 'a'"), "2");
    EXPECT_EQ(scalar(db, "SELECT COUNT(*) FROM t"), "1");
    store::close(db);

    if (failures) { std::fprintf(stderr, "%d failure(s)\n", failures); return 1; }
    std::puts("store sql helpers ok");
    return 0;
}
