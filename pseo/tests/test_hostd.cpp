// Host daemon: pool, routing, bad artifacts and the Unix socket server (openspec: add-pseo-wasm-platform, sections 4 and 7).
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
    BuildOptions bo;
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

    // Bad artifacts, each as its own tenant: tampered bytes (hash mismatch), a pack of another format version, and a
    // pack whose hash matches its metadata but whose structure is hostile (offset past the end).
    std::string good_bytes, good_meta;
    host::slurp(built[0].pack_file, good_bytes); host::slurp(built[0].meta, good_meta);
    auto write_variant = [&](const std::string& name, const std::string& bytes, bool fix_hash, const std::string& format) {
        auto m = nlohmann::json::parse(good_meta);
        m["tenant"] = name; m["format"] = format;
        if (fix_hash) { m["pack_sha256"] = Sha256::of(bytes); m["pack_bytes"] = bytes.size(); }
        std::ofstream(arts / (name + ".pack"), std::ios::binary) << bytes;
        std::ofstream(arts / (name + ".meta.json")) << m.dump();
    };
    { std::string t = good_bytes; t[t.size() / 2] ^= 0x5a; write_variant("tampered", t, false, "pack1"); }
    write_variant("other-format", good_bytes, true, "pack9");
    { std::string h = good_bytes; for (int i = 0; i < 8; ++i) h[8 + pack::kSlugMax + i] = char(0xff); write_variant("hostile", h, true, "pack1"); }

    host::Catalog catalog;
    EXPECT_EQ(catalog.scan(arts), 6u);
    EXPECT_TRUE(catalog.find("../etc/passwd") == nullptr);

    // Budget for roughly two resident tenants (the cost of a tenant is the size of its pack).
    size_t one = static_cast<size_t>(fs::file_size(built[0].pack_file));
    host::Pool pool(catalog, one * 2 + one / 2);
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
    EXPECT_TRUE(fs::exists(built[0].pack_file));
    // Cold load: a request to the evicted tenant maps it again and it re-enters the pool.
    uint64_t m2 = pool.stats().misses;
    EXPECT_EQ(status_of(server.handle(req(A, ""))), 200);
    EXPECT_EQ(pool.stats().misses, m2 + 1);
    EXPECT_TRUE(pool.is_resident(A));

    // Bad artifacts: refused with 502, reported, remembered, other tenants unaffected.
    EXPECT_EQ(status_of(server.handle(req("tampered", ""))), 502);
    EXPECT_EQ(status_of(server.handle(req("tampered", ""))), 502);  // remembered, not re-read
    EXPECT_EQ(status_of(server.handle(req("other-format", ""))), 502);
    EXPECT_EQ(status_of(server.handle(req("hostile", ""))), 502);
    EXPECT_EQ(pool.stats().rejects, 3u);
    EXPECT_EQ(catalog.rejected(), 3u);
    EXPECT_EQ(catalog.find("hostile")->reject.rfind("invalid pack", 0), 0u);
    EXPECT_TRUE(!pool.is_resident("tampered") && !pool.is_resident("other-format") && !pool.is_resident("hostile"));
    EXPECT_EQ(status_of(server.handle(req(A, ""))), 200);

    // A file that changes after it was verified (same size, hostile content) is caught when it is mapped. Done in a private
    // directory: rewriting a pack in place under a live mapping is exactly what the build never does (it renames).
    {
        fs::path d2 = dir / "arts2"; fs::create_directories(d2);
        fs::copy_file(built[1].pack_file, d2 / built[1].pack_file.filename()); fs::copy_file(built[1].meta, d2 / built[1].meta.filename());
        host::Catalog c2; c2.scan(d2);
        host::Artifact* art = c2.find(B);
        host::Catalog::verify(*art);
        EXPECT_TRUE(art->verified);
        std::string swapped = read_file(d2 / built[1].pack_file.filename());
        for (int i = 0; i < 8; ++i) swapped[8 + pack::kSlugMax + i] = char(0xff);
        std::ofstream(d2 / built[1].pack_file.filename(), std::ios::binary | std::ios::trunc) << swapped;
        host::Pool p2(c2, 64 << 20);
        pack::Ref pr; std::string w;
        EXPECT_TRUE(p2.serve(B, "", pr, &w) == host::Outcome::Failed);
        EXPECT_EQ(p2.stats().load_failures, 1u);
        EXPECT_EQ(c2.find(B)->reject, std::string());  // not a verdict on the artifact: retried on the next request
    }

    // Replaced artifact: a rebuild with new content is picked up by a rescan (SIGHUP) and the resident instance reloads.
    auto changed = city("Alfa", "alfa"); changed["content"]["description"] = "Texto novo e totalmente diferente sobre Alfa. " + std::string(200, 'z');
    BuildResult a2 = build_tenant(changed, bo, arts);
    EXPECT_TRUE(a2.ok && a2.pack_sha256 != built[0].pack_sha256);
    EXPECT_EQ(catalog.scan(arts), 6u);
    uint64_t m3 = pool.stats().misses;
    std::string fresh = server.handle(req(A, ""));
    EXPECT_EQ(status_of(fresh), 200);
    EXPECT_TRUE(fresh.find("Texto novo e totalmente diferente") != std::string::npos);
    EXPECT_EQ(pool.stats().misses, m3 + 1);
    // Unchanged artifacts keep their state across a rescan (verified and rejected flags are not lost).
    EXPECT_EQ(catalog.scan(arts), 6u);
    EXPECT_EQ(catalog.rejected(), 3u);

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
    EXPECT_TRUE(met.find("pseo_artifacts_rejected 3") != std::string::npos);
    EXPECT_TRUE(met.find("pseo_request_duration_seconds_bucket{le=\"+Inf\"}") != std::string::npos);

    stop = true; loop.join();
    fs::remove_all(dir);
    if (g_failures) { std::fprintf(stderr, "%d failure(s)\n", g_failures); return 1; }
    std::puts("ok");
    return 0;
}
