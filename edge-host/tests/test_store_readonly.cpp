// The read-only guard of store.h (openspec: migrate-sqlite-to-postgres, 9.1). With PLATFORM_READ_ONLY=true no statement
// that writes may reach the database, whichever path issued it. The control half shows that the same statements DO write
// when the guard is off, so the test cannot pass by accident.
#include <sys/wait.h>
#include <unistd.h>

#include <cstdio>
#include <cstdlib>
#include <string>

#include "store.h"

namespace {
int failures = 0;
#define EXPECT(cond)                                                                                  \
    do {                                                                                              \
        if (!(cond)) { std::fprintf(stderr, "%s:%d: expected: %s\n", __FILE__, __LINE__, #cond); ++failures; } \
    } while (0)
long long count(store::Handle db) { store::Stmt s(db, "SELECT COUNT(*) FROM t"); return s.row() ? s.i64(0) : -1; }

// What the database looks like: row count, the value of the seed row, and whether a table was created.
std::string state(store::Handle db) {
    std::string seed = "gone";
    { store::Stmt s(db, "SELECT v FROM t WHERE id = 1"); if (s.row()) seed = s.text(0); }
    long long sneaky = 0;
    { store::Stmt s(db, "SELECT COUNT(*) FROM sqlite_master WHERE name = 'sneaky'"); if (s.row()) sneaky = s.i64(0); }
    return std::to_string(count(db)) + "|" + seed + "|" + std::to_string(sneaky);
}
const char* const kPristine = "1|seed|0";

// Runs every way the code has of writing; returns the resulting state.
std::string try_all_writes(store::Handle db) {
    { store::Stmt s(db, "INSERT INTO t (v) VALUES (?)"); s.bind(1, "stmt"); s.run(); }
    { store::Stmt s(db, store::sql::upsert("t (id, v) VALUES (?, ?)", "id", "v")); s.bind(1, 100).bind(2, "upsert"); s.run(); }
    { store::Stmt s(db, store::sql::insert_ignore("t (id, v) VALUES (?, ?)")); s.bind(1, 101).bind(2, "ignore"); s.run(); }
    { store::Stmt s(db, "UPDATE t SET v = 'changed' WHERE id = 1"); s.run(); }
    { store::Stmt s(db, "DELETE FROM t WHERE id = 1"); s.run(); }
    store::exec(db, "INSERT INTO t (v) VALUES ('exec')");
    store::exec(db, "CREATE TABLE sneaky (x INTEGER)");
    store::in_write_transaction(db, [&] { store::Stmt s(db, "INSERT INTO t (v) VALUES ('tx')"); return s.run(); });
    return state(db);
}
}  // namespace

int guarded_run(const std::string& path) {
    int bad = 0;
    store::Handle db = store::Db::open_file(path.c_str(), true);
    if (!store::read_only()) { std::fprintf(stderr, "child: read_only() is false\n"); bad++; }
    { std::string st = try_all_writes(db); if (st != kPristine) { std::fprintf(stderr, "child: state %s\n", st.c_str()); bad++; } }
    // reads and transaction control still work
    if (!store::begin_write(db)) { std::fprintf(stderr, "child: begin failed\n"); bad++; }
    if (!store::commit(db)) { std::fprintf(stderr, "child: commit failed\n"); bad++; }
    { store::Stmt s(db, "INSERT INTO t (v) VALUES ('x')");
      if (s.step() != store::Result::Error) { std::fprintf(stderr, "child: insert not refused\n"); bad++; }
      if (store::last_error(db).find("read-only") == std::string::npos) { std::fprintf(stderr, "child: error text: %s\n", store::last_error(db).c_str()); bad++; } }
    store::close(db);
    return bad;
}

int main(int argc, char** argv) {
    if (argc == 3 && std::string(argv[1]) == "guarded") return guarded_run(argv[2]);
    const std::string path = "/tmp/test_store_readonly_" + std::to_string(getpid()) + ".sqlite";
    unlink(path.c_str());
    {
        store::Handle db = store::Db::open_file(path.c_str(), true);
        store::exec(db, "CREATE TABLE t (id INTEGER PRIMARY KEY AUTOINCREMENT, v TEXT)");
        store::exec(db, "INSERT INTO t (v) VALUES ('seed')");
        store::close(db);
    }
    // Control: the guard is off, the same statements do write.
    {
        unsetenv("PLATFORM_READ_ONLY");
        EXPECT(!store::read_only());
        store::Handle db = store::Db::open_file(path.c_str(), true);
        std::string after = try_all_writes(db);
        EXPECT(after != kPristine);   // the writes really happened: the guard is what keeps them out below
        std::fprintf(stderr, "control state (guard off): %s\n", after.c_str());
        store::close(db);
    }
    // Start the guarded half from a clean copy of the starting state (the control run changed the file).
    unlink(path.c_str());
    {
        store::Handle db = store::Db::open_file(path.c_str(), true);
        store::exec(db, "CREATE TABLE t (id INTEGER PRIMARY KEY AUTOINCREMENT, v TEXT)");
        store::exec(db, "INSERT INTO t (v) VALUES ('seed')");
        store::close(db);
    }
    // The guarded run is this same binary started again with the flag in its environment (the flag is read once per process).
    pid_t child = fork();
    if (child == 0) {
        setenv("PLATFORM_READ_ONLY", "true", 1);
        execl(argv[0], argv[0], "guarded", path.c_str(), static_cast<char*>(nullptr));
        _exit(99);
    }
    int status = 0;
    waitpid(child, &status, 0);
    EXPECT(WIFEXITED(status) && WEXITSTATUS(status) == 0);
    unlink(path.c_str());
    if (failures) { std::fprintf(stderr, "%d failure(s)\n", failures); return 1; }
    std::puts("store read-only guard ok");
    return 0;
}
