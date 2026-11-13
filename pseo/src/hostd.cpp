// pseo-hostd: host daemon that serves pSEO page packs from mmap (openspec: add-pseo-wasm-platform, sections 4 and 7).
#include <csignal>
#include <cstdlib>
#include <cstring>

#include "hostd.h"

static volatile std::sig_atomic_t g_stop = 0, g_reload = 0;

static void usage() {
    std::fputs("usage: pseo-hostd --artifacts DIR --socket PATH [--metrics-socket PATH] [--budget-mb N] [--allow-uid UID]\n"
               "                  [--idle-timeout S]\n"
               "  SIGHUP rescans the artifact directory; SIGTERM/SIGINT stop the daemon.\n", stderr);
}

int main(int argc, char** argv) {
    std::string dir; pseo::host::Options opt; size_t budget_mb = 128;
    for (int i = 1; i < argc; ++i) {
        std::string a = argv[i];
        auto val = [&]() -> const char* { if (i + 1 >= argc) { usage(); std::exit(2); } return argv[++i]; };
        if (a == "--artifacts") dir = val();
        else if (a == "--socket") opt.socket_path = val();
        else if (a == "--metrics-socket") opt.metrics_path = val();
        else if (a == "--budget-mb") budget_mb = std::strtoull(val(), nullptr, 10);
        else if (a == "--allow-uid") opt.allow_uid = std::atoi(val());
        else if (a == "--idle-timeout") opt.idle_timeout_s = std::atoi(val());
        else { usage(); return 2; }
    }
    if (dir.empty() || opt.socket_path.empty()) { usage(); return 2; }

    std::signal(SIGPIPE, SIG_IGN);
    struct sigaction sa{}; sa.sa_handler = [](int s) { if (s == SIGHUP) g_reload = 1; else g_stop = 1; };
    sigaction(SIGINT, &sa, nullptr); sigaction(SIGTERM, &sa, nullptr); sigaction(SIGHUP, &sa, nullptr);

    pseo::host::Catalog catalog;
    size_t n = catalog.scan(dir);
    pseo::host::Pool pool(catalog, budget_mb << 20);
    pseo::host::Server server(pool, catalog, opt);
    std::string err;
    if (!server.start(err)) { std::fprintf(stderr, "pseo-hostd: %s\n", err.c_str()); return 1; }
    std::fprintf(stderr, "pseo-hostd: %zu artifacts, mapped-bytes budget %zu MB, listening on %s\n", n, budget_mb, opt.socket_path.c_str());
    while (!g_stop) {
        if (g_reload) { g_reload = 0; std::fprintf(stderr, "pseo-hostd: rescanned, %zu artifacts\n", catalog.scan(dir)); }
        server.poll(1000);
    }
    return 0;
}
