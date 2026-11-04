// Shared leases with fencing and the shared rate bucket (openspec: plan-scale-out, 4.1, 4.3 and 4.5).
// Two connections to one database file stand for two nodes.
#include <unistd.h>

#include <cstdio>
#include <cstdlib>
#include <filesystem>
#include <string>

#include "locks.h"

namespace {
int failures = 0;
#define EXPECT_TRUE(cond)                                                                   \
    do {                                                                                    \
        if (!(cond)) { std::fprintf(stderr, "%s:%d: expected true: %s\n", __FILE__, __LINE__, #cond); ++failures; } \
    } while (0)

store::Handle open(const std::string& path) { return store::Db::open_file(path.c_str(), true, 3000); }
void exec_sql(store::Handle db, const char* sql) {
    std::string err;
    if (!store::exec(db, sql, err)) { std::fprintf(stderr, "sql failed: %s\n", err.c_str()); std::exit(2); }
}
}  // namespace

int main() {
    namespace fs = std::filesystem;
    fs::path dir = fs::temp_directory_path() / ("locks-test-" + std::to_string(getpid()));
    fs::remove_all(dir);
    fs::create_directories(dir);
    std::string file = (dir / "db.sqlite").string();
    store::Handle a = open(file);
    exec_sql(a, "CREATE TABLE locks (resource TEXT PRIMARY KEY, owner TEXT NOT NULL, fencing_token INTEGER NOT NULL, expires_at INTEGER NOT NULL);"
                "CREATE TABLE rate_buckets (bucket TEXT PRIMARY KEY, tokens REAL NOT NULL, updated_ms INTEGER NOT NULL);");
    store::Handle b = open(file);

    // Only one node holds a site lock.
    locks::Lease first = locks::acquire(a, "site:x", "node-a", 30);
    locks::Lease second = locks::acquire(b, "site:x", "node-b", 30);
    EXPECT_TRUE(first.held && first.token == 1);
    EXPECT_TRUE(!second.held);
    EXPECT_TRUE(locks::valid(a, first));
    // The holder asking again keeps its token; another resource is independent.
    locks::Lease again = locks::acquire(a, "site:x", "node-a", 30);
    EXPECT_TRUE(again.held && again.token == 1);
    EXPECT_TRUE(locks::acquire(b, "site:y", "node-b", 30).held);

    // A released lease can be taken at once, and the token only grows.
    locks::release(a, first);
    EXPECT_TRUE(!locks::valid(a, first));
    locks::Lease after_release = locks::acquire(b, "site:x", "node-b", 1);
    EXPECT_TRUE(after_release.held && after_release.token == 2);

    // A stalled holder: the lease expires, another node takes over with a larger token, and the old one is stale.
    sleep(2);
    EXPECT_TRUE(!locks::valid(b, after_release));
    locks::Lease takeover = locks::acquire(a, "site:x", "node-a", 30);
    EXPECT_TRUE(takeover.held && takeover.token == 3);
    EXPECT_TRUE(!locks::valid(b, after_release));      // the stale holder is refused
    EXPECT_TRUE(!locks::renew(b, after_release, 30));  // and cannot extend a lease it lost
    EXPECT_TRUE(locks::renew(a, takeover, 30));
    EXPECT_TRUE(locks::valid(a, takeover));

    // The shared bucket: the limit holds across the two connections.
    int allowed = 0;
    for (int i = 0; i < 6; ++i) {
        store::Handle db = (i % 2) ? a : b;
        if (locks::rate_allow(db, "login:1.2.3.4", 4, 60) == 1) ++allowed;
    }
    EXPECT_TRUE(allowed == 4);
    EXPECT_TRUE(locks::rate_allow(a, "login:other", 4, 60) == 1);  // buckets are per key
    EXPECT_TRUE(locks::rate_allow(a, "x", 0, 60) == 1);            // a limit of zero means no limit

    store::close(a);
    store::close(b);
    fs::remove_all(dir);
    if (failures) { std::fprintf(stderr, "%d failure(s)\n", failures); return 1; }
    std::puts("locks: ok");
    return 0;
}
