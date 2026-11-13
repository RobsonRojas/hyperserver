// pseo-bench: density and latency benchmark (openspec: add-pseo-wasm-platform, 6.1 and 6.2).
//
//   pseo-bench socket --socket PATH --artifacts DIR [--requests N] [--conns K] [--zipf S] [--pid PID] [--host-suffix .d]
//       (--host-suffix: talk to Caddy instead of the daemon: sends Host: <tenant>.d and the slug as the path)
//       Sends keep-alive HTTP requests over a Unix socket (to pseo-hostd, or to Caddy's socket) and reports
//       client side latency percentiles and the server's memory (/proc/PID).
//   pseo-bench inproc --backend wasm|static-mmap|static-open --artifacts DIR --pages DIR --static DIR
//                     [--requests N] [--zipf S] [--budget-mb M]
//       Compares the page backends without the HTTP layer: Wasm pool vs the same pages as static files
//       (kept mmap'd, or opened per request). Reports lookup latency and process memory.
//
// Synthetic tenants only (see tools/bench_gen.py): slugs are "/" and bairro-0..11.
#include <fcntl.h>
#include <sys/mman.h>
#include <sys/socket.h>
#include <sys/stat.h>
#include <sys/un.h>
#include <unistd.h>

#include <algorithm>
#include <chrono>
#include <cmath>
#include <cstdio>
#include <cstring>
#include <filesystem>
#include <fstream>
#include <mutex>
#include <random>
#include <thread>
#include <unordered_map>

#include "build.h"
#include "hostd.h"

using namespace pseo;
namespace fs = std::filesystem;
using Clock = std::chrono::steady_clock;

static std::string arg(int argc, char** argv, const char* name, const char* def = "") {
    for (int i = 2; i + 1 < argc; ++i) if (!std::strcmp(argv[i], name)) return argv[i + 1];
    return def;
}
static double us_since(Clock::time_point t) { return std::chrono::duration<double, std::micro>(Clock::now() - t).count(); }

static std::string status_field(const std::string& pid, const char* key) {
    std::ifstream f("/proc/" + pid + "/status"); std::string line;
    while (std::getline(f, line)) if (line.rfind(key, 0) == 0) { size_t p = line.find_first_of("0123456789"); return p == std::string::npos ? "?" : line.substr(p); }
    return "?";
}
static void print_rss(const std::string& pid, const char* label) {
    std::printf("memory %-8s VmRSS %s  (anon %s, file-mapped %s)\n", label, status_field(pid, "VmRSS").c_str(), status_field(pid, "RssAnon").c_str(), status_field(pid, "RssFile").c_str());
}
static void print_pct(std::vector<double>& v, const char* what) {
    if (v.empty()) return;
    std::sort(v.begin(), v.end());
    auto p = [&](double q) { return v[std::min(v.size() - 1, static_cast<size_t>(q * static_cast<double>(v.size())))]; };
    std::printf("%s: n=%zu  p50=%.1f us  p90=%.1f  p99=%.1f  p99.9=%.1f  max=%.1f\n", what, v.size(), p(0.50), p(0.90), p(0.99), p(0.999), v.back());
}

// Tenant picker: zipf(s) over n items, or uniform when s == 0. Deterministic per seed.
struct Picker {
    std::vector<double> cdf; std::mt19937_64 rng; std::uniform_real_distribution<double> u{0, 1};
    Picker(size_t n, double s, uint64_t seed) : rng(seed) {
        cdf.resize(n); double sum = 0;
        for (size_t i = 0; i < n; ++i) { sum += s == 0 ? 1.0 : 1.0 / std::pow(static_cast<double>(i + 1), s); cdf[i] = sum; }
        for (auto& c : cdf) c /= sum;
    }
    size_t tenant() { return static_cast<size_t>(std::lower_bound(cdf.begin(), cdf.end(), u(rng)) - cdf.begin()); }
    std::string slug() { size_t k = static_cast<size_t>(u(rng) * 13); return k == 0 ? "/" : "bairro-" + std::to_string(k - 1); }
};

static std::vector<std::string> tenants_in(const fs::path& dir) {
    std::vector<std::string> t;
    for (auto& e : fs::directory_iterator(dir)) { std::string n = e.path().filename().string(); if (n.size() > 10 && n.substr(n.size() - 10) == ".meta.json") t.push_back(n.substr(0, n.size() - 10)); }
    std::sort(t.begin(), t.end());
    return t;
}

static int run_socket(int argc, char** argv) {
    std::string sock = arg(argc, argv, "--socket"), pid = arg(argc, argv, "--pid");
    auto tenants = tenants_in(arg(argc, argv, "--artifacts"));
    size_t total = std::stoul(arg(argc, argv, "--requests", "20000")); int conns = std::stoi(arg(argc, argv, "--conns", "1"));
    double zipf = std::stod(arg(argc, argv, "--zipf", "1.0")); std::string suffix = arg(argc, argv, "--host-suffix");
    if (tenants.empty() || sock.empty()) { std::fputs("need --socket and --artifacts\n", stderr); return 2; }
    if (!pid.empty()) print_rss(pid, "before");
    std::vector<double> lat; std::mutex mu; std::map<int, size_t> codes;
    auto t0 = Clock::now();
    std::vector<std::thread> th;
    for (int c = 0; c < conns; ++c) th.emplace_back([&, c] {
        int fd = ::socket(AF_UNIX, SOCK_STREAM, 0); sockaddr_un a{}; a.sun_family = AF_UNIX; std::strncpy(a.sun_path, sock.c_str(), sizeof(a.sun_path) - 1);
        if (::connect(fd, reinterpret_cast<sockaddr*>(&a), sizeof(a)) != 0) { std::perror("connect"); return; }
        Picker pk(tenants.size(), zipf, 1234 + static_cast<uint64_t>(c));
        std::vector<double> mine; std::map<int, size_t> mc; std::string buf; char tmp[65536];
        for (size_t i = static_cast<size_t>(c); i < total; i += static_cast<size_t>(conns)) {
            const std::string& tenant = tenants[pk.tenant()];
            std::string slug = pk.slug();
            std::string req = suffix.empty()
                ? "GET / HTTP/1.1\r\nHost: x\r\nX-Pseo-Tenant: " + tenant + "\r\nX-Pseo-Slug: " + slug + "\r\nAccept-Encoding: gzip\r\n\r\n"
                : "GET " + (slug == "/" ? slug : "/" + slug) + " HTTP/1.1\r\nHost: " + tenant + suffix + "\r\nAccept-Encoding: gzip\r\n\r\n";
            auto t = Clock::now();
            if (::write(fd, req.data(), req.size()) < 0) break;
            size_t hend; buf.clear();
            while ((hend = buf.find("\r\n\r\n")) == std::string::npos) { ssize_t n = ::read(fd, tmp, sizeof tmp); if (n <= 0) goto done; buf.append(tmp, static_cast<size_t>(n)); }
            {
                size_t p = buf.find("Content-Length: ");
                if (p != std::string::npos && p < hend) {
                    size_t cl = std::stoul(buf.substr(p + 16));
                    while (buf.size() < hend + 4 + cl) { ssize_t n = ::read(fd, tmp, sizeof tmp); if (n <= 0) goto done; buf.append(tmp, static_cast<size_t>(n)); }
                } else {  // chunked (Caddy re-frames the daemon's response): walk the chunks to the final 0-chunk
                    size_t pos = hend + 4;
                    for (;;) {
                        size_t e; while ((e = buf.find("\r\n", pos)) == std::string::npos) { ssize_t n = ::read(fd, tmp, sizeof tmp); if (n <= 0) goto done; buf.append(tmp, static_cast<size_t>(n)); }
                        size_t len = std::stoul(buf.substr(pos, e - pos), nullptr, 16);
                        while (buf.size() < e + 2 + len + 2) { ssize_t n = ::read(fd, tmp, sizeof tmp); if (n <= 0) goto done; buf.append(tmp, static_cast<size_t>(n)); }
                        pos = e + 2 + len + 2;
                        if (len == 0) break;
                    }
                }
                mine.push_back(us_since(t)); ++mc[std::atoi(buf.c_str() + 9)];
            }
        }
    done:
        ::close(fd);
        std::lock_guard<std::mutex> g(mu); lat.insert(lat.end(), mine.begin(), mine.end()); for (auto& [k, v] : mc) codes[k] += v;
    });
    for (auto& t : th) t.join();
    double secs = std::chrono::duration<double>(Clock::now() - t0).count();
    std::printf("socket bench: %zu tenants, %d conn(s), zipf %.2f, %.0f req/s\n", tenants.size(), conns, zipf, static_cast<double>(lat.size()) / secs);
    for (auto& [k, v] : codes) std::printf("  status %d: %zu\n", k, v);
    print_pct(lat, "client latency");
    if (!pid.empty()) print_rss(pid, "after");
    return 0;
}

// -------- static backend: the same rendered pages as files

static void write_static(const fs::path& pages, const fs::path& out, const fs::path& arts) {
    BuildOptions bo; bo.render.base_domain = "paginas.test";
    for (auto& t : tenants_in(arts)) {
        fs::path dir = out / t;
        if (fs::exists(dir)) continue;
        fs::create_directories(dir);
        size_t idx = std::stoul(t.substr(t.rfind('-') + 1));
        char name[16]; std::snprintf(name, sizeof name, "%05zu", idx);
        auto page = nlohmann::json::parse(read_file(pages / name / "page.json"));
        for (auto& rp : render_all(page, t, bo.render)) {
            std::string base = rp.slug.empty() ? "_index" : rp.slug;
            std::ofstream(dir / (base + ".html"), std::ios::binary) << rp.html;
            std::ofstream(dir / (base + ".html.gz"), std::ios::binary) << rp.gz;
        }
    }
}

struct Mapped { void* p = nullptr; size_t n = 0; };
static Mapped map_file(const std::string& path) {
    int fd = ::open(path.c_str(), O_RDONLY | O_CLOEXEC); if (fd < 0) return {};
    struct stat st{}; ::fstat(fd, &st);
    void* p = ::mmap(nullptr, static_cast<size_t>(st.st_size), PROT_READ, MAP_PRIVATE, fd, 0); ::close(fd);
    return p == MAP_FAILED ? Mapped{} : Mapped{p, static_cast<size_t>(st.st_size)};
}

static int run_inproc(int argc, char** argv) {
    std::string backend = arg(argc, argv, "--backend"); fs::path arts = arg(argc, argv, "--artifacts"), pages = arg(argc, argv, "--pages"), stat_dir = arg(argc, argv, "--static");
    size_t total = std::stoul(arg(argc, argv, "--requests", "100000")); double zipf = std::stod(arg(argc, argv, "--zipf", "1.0"));
    size_t budget = std::stoul(arg(argc, argv, "--budget-mb", "100000")) << 20;
    auto tenants = tenants_in(arts);
    if (tenants.empty()) return 2;
    std::string self = std::to_string(::getpid());
    Picker pk(tenants.size(), zipf, 99);
    std::vector<double> lat; lat.reserve(total);
    std::string sink; size_t bytes = 0;

    std::printf("backend=%s tenants=%zu requests=%zu zipf=%.2f\n", backend.c_str(), tenants.size(), total, zipf);
    if (backend == "wasm") {
        wasm::Engine engine; host::Catalog cat; cat.scan(arts);
        host::Pool pool(engine, cat, budget, {});
        print_rss(self, "before");
        for (size_t i = 0; i < total; ++i) {
            const std::string& t = tenants[pk.tenant()]; std::string s = pk.slug(); if (s == "/") s.clear();
            auto t0 = Clock::now(); wasm::PageRef pr;
            if (pool.serve(t, s, pr) == host::Outcome::Page) { sink.assign(reinterpret_cast<const char*>(pr.gzip), pr.gzip_len); bytes += sink.size(); }
            lat.push_back(us_since(t0));
        }
        print_pct(lat, "lookup latency");
        const auto& st = pool.stats();
        std::printf("pool: resident=%zu (%.1f MB counted of %.0f MB budget) hits=%llu misses=%llu evictions=%llu avg cold load=%.0f us\n", pool.resident(),
                    static_cast<double>(pool.resident_bytes()) / 1048576.0, static_cast<double>(budget) / 1048576.0, (unsigned long long)st.hits, (unsigned long long)st.misses,
                    (unsigned long long)st.evictions, st.misses ? static_cast<double>(st.cold_load_us) / static_cast<double>(st.misses) : 0.0);
        print_rss(self, "after");
    } else {
        write_static(pages, stat_dir, arts);
        std::unordered_map<std::string, Mapped> cache;
        print_rss(self, "before");
        for (size_t i = 0; i < total; ++i) {
            const std::string& t = tenants[pk.tenant()]; std::string s = pk.slug(); std::string base = s == "/" ? "_index" : s;
            std::string path = (stat_dir / t / (base + ".html.gz")).string();
            auto t0 = Clock::now();
            if (backend == "static-mmap") {
                auto it = cache.find(path);
                if (it == cache.end()) it = cache.emplace(path, map_file(path)).first;
                if (it->second.p) { sink.assign(static_cast<const char*>(it->second.p), it->second.n); bytes += sink.size(); }
            } else {
                Mapped m = map_file(path);
                if (m.p) { sink.assign(static_cast<const char*>(m.p), m.n); bytes += sink.size(); ::munmap(m.p, m.n); }
            }
            lat.push_back(us_since(t0));
        }
        print_pct(lat, "lookup latency");
        print_rss(self, "after");
    }
    std::printf("(served %zu bytes)\n", bytes);
    return 0;
}

int main(int argc, char** argv) {
    if (argc < 2) { std::fputs("usage: pseo-bench socket|inproc ...\n", stderr); return 2; }
    std::string m = argv[1];
    if (m == "socket") return run_socket(argc, argv);
    if (m == "inproc") return run_inproc(argc, argv);
    return 2;
}
