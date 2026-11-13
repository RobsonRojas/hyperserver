// Host daemon: pool, routing, sandbox and the Unix socket server (openspec: add-pseo-wasm-platform, 4.1 to 4.7).
// Skips (exit 77) when the toolchain was not fetched.
#include <sys/socket.h>
#include <sys/un.h>
#include <unistd.h>

#include <thread>

#include "build.h"
#include "expect.h"
#include "hostd.h"

using namespace pseo;
namespace fs = std::filesystem;

static nlohmann::json city(const std::string& name, const std::string& slug) {
    using nlohmann::json;
    json faqs = json::array();
    for (int i = 0; i < 3; ++i) faqs.push_back({{"question", "Pergunta " + std::to_string(i) + " sobre " + name + "?"}, {"answer", "Resposta numero " + std::to_string(i) + " para " + name + "."}});
    return {{"niche", "encanador"}, {"country", "BR"}, {"state", "PR"}, {"state_name", "Paraná"}, {"city", name}, {"slug", slug}, {"population", 1000},
            {"neighborhoods", {{{"name", "Centro"}, {"slug", "centro"}}}},
            {"content", {{"description", "Atendimento em " + name + ". " + std::string(200, 'x')}, {"faqs", faqs}, {"local_facts", {"fato"}}}}};
}

static host::Request req(const std::string& tenant, const std::string& slug, const std::string& extra = "", const char* method = "GET") {
    std::string head = std::string(method) + " /" + slug + " HTTP/1.1\r\nHost: x\r\n";
    if (!tenant.empty()) head += "X-Pseo-Tenant: " + tenant + "\r\n";
    head += "X-Pseo-Slug: " + slug + "\r\n" + extra;
    return host::parse_head(head);
}
static int status_of(const std::string& r) { return std::atoi(r.c_str() + 9); }

static std::string talk(const std::string& path, const std::string& payload, bool wait_close = true) {
    int fd = ::socket(AF_UNIX, SOCK_STREAM, 0);
    sockaddr_un a{}; a.sun_family = AF_UNIX; std::strncpy(a.sun_path, path.c_str(), sizeof(a.sun_path) - 1);
    if (::connect(fd, reinterpret_cast<sockaddr*>(&a), sizeof(a)) != 0) { ::close(fd); return "<connect failed>"; }
    timeval tv{2, 0}; setsockopt(fd, SOL_SOCKET, SO_RCVTIMEO, &tv, sizeof(tv));
    (void)!::write(fd, payload.data(), payload.size());
    std::string out; char buf[8192];
    for (;;) {
        ssize_t n = ::read(fd, buf, sizeof(buf));
        if (n <= 0) break;
        out.append(buf, static_cast<size_t>(n));
        if (!wait_close && out.find("\r\n\r\n") != std::string::npos) break;
    }
    ::close(fd);
    return out;
}

int main() {
    fs::path root = PSEO_ROOT;
    BuildOptions bo;
    bo.wasi_sdk = root / "third_party/wasi-sdk"; bo.wasmtime = root / "third_party/wasmtime-cli/wasmtime"; bo.module_stub = root / "src/wasm/module_stub.cpp";
    if (!fs::exists(bo.wasmtime) || !fs::exists(bo.wasi_sdk / "bin/clang++")) { std::puts("skip: run pseo/tools/fetch_toolchain.sh"); return 77; }
    bo.render.base_domain = "paginas.test";

    fs::path dir = fs::temp_directory_path() / ("pseo-hostd-" + std::to_string(getpid()));
    fs::remove_all(dir);
    fs::path arts = dir / "artifacts";
    std::vector<BuildResult> built;
    for (auto [n, s] : std::vector<std::pair<std::string, std::string>>{{"Alfa", "alfa"}, {"Beta", "beta"}, {"Gama", "gama"}}) {
        built.push_back(build_tenant(city(n, s), bo, arts));
        if (!built.back().ok) { std::fprintf(stderr, "build failed: %s\n", built.back().error.c_str()); return 1; }
    }
    const std::string A = built[0].tenant, B = built[1].tenant, C = built[2].tenant;
    BuildOptions bo_run = bo; bo_run.module_stub = root / "tests/wasm/module_runaway.cpp";
    BuildResult runaway = build_tenant(city("Runaway", "runaway"), bo_run, arts);
    if (!runaway.ok) { std::fprintf(stderr, "build failed: %s\n", runaway.error.c_str()); return 1; }
    const std::string RUN = runaway.tenant;

    // Incompatible artifacts: another Wasmtime version, and a tampered file (hash mismatch, never deserialized).
    auto write_variant = [&](const std::string& name, const std::string& wasmtime_ver, bool tamper) {
        std::string bytes; host::slurp(built[0].cwasm, bytes);
        std::string text; host::slurp(built[0].meta, text);
        auto m = nlohmann::json::parse(text);
        m["tenant"] = name; m["wasmtime"] = wasmtime_ver;
        if (tamper) bytes[bytes.size() / 2] ^= 0x5a;
        std::ofstream(arts / (name + ".cwasm"), std::ios::binary) << bytes;
        std::ofstream(arts / (name + ".meta.json")) << m.dump();
    };
    write_variant("old-wasmtime", "wasmtime 49.0.0 (deadbeef)", false);
    { std::string t; host::slurp(built[0].meta, t); write_variant("tampered", nlohmann::json::parse(t)["wasmtime"].get<std::string>(), true); }

    wasm::Engine engine;
    host::Catalog catalog;
    EXPECT_EQ(catalog.scan(arts), 6u);
    EXPECT_TRUE(catalog.find("../etc/passwd") == nullptr);

    // Budget for roughly two resident tenants.
    size_t one = 0;
    {   // measure what one resident tenant costs in this build
        host::Catalog probe_cat; probe_cat.scan(arts);
        host::Pool probe(engine, probe_cat, 64 << 20, {});
        wasm::PageRef pr; probe.serve(A, "", pr);
        one = probe.resident_bytes();
        EXPECT_TRUE(one > static_cast<size_t>(fs::file_size(built[0].cwasm)));
    }
    host::Pool pool(engine, catalog, one * 2 + one / 2, {});
    host::Options opt; opt.socket_path = (dir / "pseo.sock").string(); opt.metrics_path = (dir / "metrics.sock").string();
    host::Server server(pool, catalog, opt);

    // Resident page: 200 with the right headers; the second request is a pool hit.
    std::string r1 = server.handle(req(A, ""));
    EXPECT_EQ(status_of(r1), 200);
    EXPECT_TRUE(r1.find("Content-Type: text/html; charset=utf-8") != std::string::npos);
    EXPECT_TRUE(r1.find("Cache-Control: public, max-age=300") != std::string::npos);
    EXPECT_TRUE(r1.find("<h1>Encanador em Alfa</h1>") != std::string::npos);
    EXPECT_EQ(pool.stats().misses, 1u);
    EXPECT_EQ(status_of(server.handle(req(A, ""))), 200);
    EXPECT_EQ(pool.stats().hits, 1u);
    EXPECT_EQ(pool.stats().misses, 1u);
    EXPECT_EQ(status_of(server.handle(req(A, "centro"))), 200);

    // gzip when accepted, identity otherwise; HEAD has no body.
    std::string gz = server.handle(req(A, "", "Accept-Encoding: br, gzip\r\n"));
    EXPECT_TRUE(gz.find("Content-Encoding: gzip") != std::string::npos);
    EXPECT_TRUE(server.handle(req(A, "", "Accept-Encoding: gzip;q=0\r\n")).find("Content-Encoding") == std::string::npos);
    std::string head = server.handle(req(A, "", "", "HEAD"));
    EXPECT_TRUE(head.size() < 400 && head.find("Content-Length: ") != std::string::npos);
    EXPECT_EQ(status_of(server.handle(req(A, "", "", "POST"))), 405);

    // "/" is the city page for proxies that cannot send an empty header value.
    EXPECT_TRUE(server.handle(req(A, "/")).find("<h1>Encanador em Alfa</h1>") != std::string::npos);

    // Unknown tenant/slug: 404 and nothing is instantiated.
    size_t before = pool.resident(); uint64_t misses = pool.stats().misses;
    EXPECT_EQ(status_of(server.handle(req("nao-existe", ""))), 404);
    EXPECT_EQ(status_of(server.handle(req(A, "bairro-que-nao-existe"))), 404);
    EXPECT_EQ(pool.resident(), before);
    EXPECT_EQ(pool.stats().misses, misses);

    // Routing contract: missing, empty, duplicate or malformed headers are rejected; the URL is never trusted.
    EXPECT_EQ(status_of(server.handle(req("", "alfa"))), 400);
    host::Request nohdr = host::parse_head("GET /" + A + " HTTP/1.1\r\nHost: " + A + ".paginas.test");
    EXPECT_EQ(status_of(server.handle(nohdr)), 400);
    EXPECT_EQ(status_of(server.handle(req(A, "", "X-Pseo-Tenant: " + B + "\r\n"))), 400);
    EXPECT_EQ(status_of(server.handle(req("A/../B", ""))), 400);
    EXPECT_EQ(status_of(server.handle(req("ALFA", ""))), 400);
    EXPECT_EQ(status_of(server.handle(host::parse_head("garbage"))), 400);
    EXPECT_EQ(status_of(server.handle(req(A, "", "Content-Length: 5\r\n"))), 400);

    // Eviction under budget: A, B, C do not fit together; the least recently used goes, the artifact stays on disk.
    EXPECT_EQ(status_of(server.handle(req(B, ""))), 200);
    EXPECT_EQ(status_of(server.handle(req(C, ""))), 200);
    EXPECT_TRUE(!pool.is_resident(A));
    EXPECT_TRUE(pool.is_resident(B) && pool.is_resident(C));
    EXPECT_TRUE(pool.stats().evictions >= 1);
    EXPECT_TRUE(pool.resident_bytes() <= pool.budget());
    EXPECT_TRUE(fs::exists(built[0].cwasm));
    // Cold load: a request to the evicted tenant maps it again and it re-enters the pool.
    uint64_t m2 = pool.stats().misses;
    EXPECT_EQ(status_of(server.handle(req(A, ""))), 200);
    EXPECT_EQ(pool.stats().misses, m2 + 1);
    EXPECT_TRUE(pool.is_resident(A));

    // Incompatible or tampered artifacts: refused with 502, reported, other tenants unaffected.
    EXPECT_EQ(status_of(server.handle(req("old-wasmtime", ""))), 502);
    EXPECT_EQ(status_of(server.handle(req("tampered", ""))), 502);
    EXPECT_EQ(status_of(server.handle(req("tampered", ""))), 502);  // remembered, not re-read
    EXPECT_EQ(pool.stats().rejects, 2u);
    EXPECT_EQ(catalog.rejected(), 2u);
    EXPECT_TRUE(!pool.is_resident("tampered") && !pool.is_resident("old-wasmtime"));
    EXPECT_EQ(status_of(server.handle(req(A, ""))), 200);

    // Runaway page: the module never returns for slug "loop". Fuel aborts it (500), the instance is discarded and the
    // other tenants, and the same tenant's next request, are served normally.
    EXPECT_EQ(status_of(server.handle(req(RUN, ""))), 200);
    EXPECT_TRUE(pool.is_resident(RUN));
    uint64_t traps = pool.stats().traps;
    EXPECT_EQ(status_of(server.handle(req(RUN, "loop"))), 500);
    EXPECT_EQ(pool.stats().traps, traps + 1);
    EXPECT_TRUE(!pool.is_resident(RUN));
    EXPECT_EQ(status_of(server.handle(req(A, ""))), 200);
    EXPECT_EQ(status_of(server.handle(req(RUN, ""))), 200);  // fresh instance
    // Starved of fuel the module cannot even start: a failed request, not a crash, and not remembered as rejected.
    {
        wasm::Limits lim; lim.fuel_per_call = 1;
        host::Pool p2(engine, catalog, 64 << 20, lim);
        wasm::PageRef pr; std::string why;
        EXPECT_TRUE(p2.serve(A, "", pr, &why) == host::Outcome::Failed);
        EXPECT_EQ(p2.stats().load_failures, 1u);
        EXPECT_EQ(catalog.find(A)->reject, std::string());
    }

    // Replaced artifact: a rebuild with new content is picked up by a rescan (SIGHUP) and the resident instance reloads.
    auto changed = city("Alfa", "alfa"); changed["content"]["description"] = "Texto novo e totalmente diferente sobre Alfa. " + std::string(200, 'z');
    BuildResult a2 = build_tenant(changed, bo, arts);
    EXPECT_TRUE(a2.ok && a2.cwasm_sha256 != built[0].cwasm_sha256);
    EXPECT_EQ(catalog.scan(arts), 6u);
    uint64_t m3 = pool.stats().misses;
    std::string fresh = server.handle(req(A, ""));
    EXPECT_EQ(status_of(fresh), 200);
    EXPECT_TRUE(fresh.find("Texto novo e totalmente diferente") != std::string::npos);
    EXPECT_EQ(pool.stats().misses, m3 + 1);
    // Unchanged artifacts keep their state across a rescan (verified and rejected flags are not lost).
    EXPECT_EQ(catalog.scan(arts), 6u);
    EXPECT_EQ(catalog.rejected(), 2u);

    // ---- socket server
    std::string err;
    if (!server.start(err)) { std::fprintf(stderr, "start failed: %s\n", err.c_str()); return 1; }
    struct stat st{}; ::stat(opt.socket_path.c_str(), &st);
    EXPECT_EQ(static_cast<int>(st.st_mode & 0777), 0660);
    ::stat(opt.metrics_path.c_str(), &st);
    EXPECT_EQ(static_cast<int>(st.st_mode & 0777), 0600);
    std::atomic<bool> stop{false};
    std::thread loop([&] { while (!stop) server.poll(20); });

    std::string get = "GET /centro HTTP/1.1\r\nHost: x\r\nX-Pseo-Tenant: " + A + "\r\nX-Pseo-Slug: centro\r\nConnection: close\r\n\r\n";
    std::string resp = talk(opt.socket_path, get);
    EXPECT_EQ(status_of(resp), 200);
    EXPECT_TRUE(resp.find("<h1>Centro - Encanador em Alfa</h1>") != std::string::npos || resp.find("Centro") != std::string::npos);
    // Keep-alive with two pipelined requests on one connection.
    std::string two = "GET / HTTP/1.1\r\nX-Pseo-Tenant: " + A + "\r\nX-Pseo-Slug: \r\n\r\nGET / HTTP/1.1\r\nX-Pseo-Tenant: " + B + "\r\nX-Pseo-Slug: \r\nConnection: close\r\n\r\n";
    std::string both = talk(opt.socket_path, two);
    size_t first = both.find("HTTP/1.1 200"); size_t second = both.find("HTTP/1.1 200", first + 1);
    EXPECT_TRUE(first != std::string::npos && second != std::string::npos);
    // Forged tenant through the public path: the terminator overwrites it; without headers the daemon refuses.
    EXPECT_EQ(status_of(talk(opt.socket_path, "GET / HTTP/1.1\r\nHost: " + A + ".paginas.test\r\nConnection: close\r\n\r\n")), 400);
    // Oversized headers and garbage do not hurt the daemon.
    EXPECT_EQ(status_of(talk(opt.socket_path, "GET / HTTP/1.1\r\nX-Junk: " + std::string(20000, 'a') + "\r\n\r\n")), 431);
    EXPECT_EQ(status_of(talk(opt.socket_path, "\x01\x02 not http\r\n\r\n")), 400);
    EXPECT_EQ(status_of(talk(opt.socket_path, get)), 200);
    // Metrics on their own socket, which is not the page socket.
    std::string met = talk(opt.metrics_path, "GET /metrics HTTP/1.1\r\n\r\n");
    EXPECT_TRUE(met.find("pseo_pool_hits_total") != std::string::npos);
    EXPECT_TRUE(met.find("pseo_requests_total{status=\"200\"}") != std::string::npos);
    EXPECT_TRUE(met.find("pseo_artifacts_rejected 2") != std::string::npos);
    EXPECT_TRUE(met.find("pseo_request_duration_seconds_bucket{le=\"+Inf\"}") != std::string::npos);

    stop = true; loop.join();
    fs::remove_all(dir);
    if (g_failures) { std::fprintf(stderr, "%d failure(s)\n", g_failures); return 1; }
    std::puts("ok");
    return 0;
}
