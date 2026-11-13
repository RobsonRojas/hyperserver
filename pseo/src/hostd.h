// pSEO host daemon pieces: artifact catalog, LRU instance pool, minimal HTTP/1.1 and the epoll server
// (openspec: add-pseo-wasm-platform, section 4). Single threaded on purpose: the target is 1 vCPU, and a single loop
// means the pool needs no locks and a page pointer into linear memory stays valid until the response is copied.
//
// Trust model: tenant and slug come from headers set by the terminator (Caddy) and the daemon only listens on a Unix
// socket, so the public port never reaches it. Artifacts are native code: each one is verified against its
// .meta.json (sha256, ABI, Wasmtime version) before the first load, and the artifact directory must be writable only
// by the build user (builds publish with an atomic rename).
#pragma once
#include <arpa/inet.h>
#include <fcntl.h>
#include <sys/epoll.h>
#include <sys/socket.h>
#include <sys/stat.h>
#include <sys/un.h>
#include <unistd.h>

#include <algorithm>
#include <array>
#include <atomic>
#include <chrono>
#include <cstdio>
#include <filesystem>
#include <fstream>
#include <list>
#include <map>
#include <sstream>
#include <string>
#include <unordered_map>

#include "sha256.h"
#include "wasm_host.h"
#include <json.hpp>

namespace pseo::host {

namespace fs = std::filesystem;

inline bool valid_id(std::string_view s, size_t max = 100) {
    if (s.size() > max) return false;
    for (char c : s) if (!((c >= 'a' && c <= 'z') || (c >= '0' && c <= '9') || c == '-')) return false;
    return true;
}

inline bool slurp(const fs::path& p, std::string& out) {
    std::ifstream f(p, std::ios::binary);
    if (!f) return false;
    std::ostringstream ss; ss << f.rdbuf(); out = ss.str();
    return true;
}

// ---------------------------------------------------------------- catalog

struct Artifact {
    std::string tenant, sha256, wasmtime;
    fs::path cwasm;
    int abi = 0, pages = 0;
    uint64_t bytes = 0;
    bool verified = false;
    std::string reject;  // non-empty: refused for good (until the artifact changes); reported in metrics and logs
};

class Catalog {
public:
    // Reads every <tenant>.meta.json in `dir`. Cheap: no .cwasm is read here (verification is lazy, at first load), so
    // a restart with thousands of artifacts is instant. Entries keep their verified/rejected state while unchanged.
    size_t scan(const fs::path& dir) {
        std::unordered_map<std::string, Artifact> fresh;
        std::error_code ec;
        for (auto& e : fs::directory_iterator(dir, ec)) {
            std::string name = e.path().filename().string();
            const std::string suffix = ".meta.json";
            if (name.size() <= suffix.size() || name.compare(name.size() - suffix.size(), suffix.size(), suffix) != 0) continue;
            std::string tenant = name.substr(0, name.size() - suffix.size());
            if (!valid_id(tenant, 200)) continue;
            try {
                std::string text;
                if (!slurp(e.path(), text)) continue;
                auto m = nlohmann::json::parse(text);
                Artifact a;
                a.tenant = tenant; a.cwasm = dir / (tenant + ".cwasm");
                a.sha256 = m.at("cwasm_sha256").get<std::string>(); a.wasmtime = m.at("wasmtime").get<std::string>();
                a.abi = m.at("abi").get<int>(); a.pages = m.value("pages", 0); a.bytes = m.at("cwasm_bytes").get<uint64_t>();
                if (m.at("tenant").get<std::string>() != tenant) continue;  // metadata of another tenant
                if (!fs::exists(a.cwasm)) continue;
                auto old = map_.find(tenant);
                if (old != map_.end() && old->second.sha256 == a.sha256) { a.verified = old->second.verified; a.reject = old->second.reject; }
                fresh.emplace(tenant, std::move(a));
            } catch (const std::exception&) { /* unreadable metadata: the tenant simply does not exist */ }
        }
        map_ = std::move(fresh);
        return map_.size();
    }

    Artifact* find(const std::string& tenant) { auto it = map_.find(tenant); return it == map_.end() ? nullptr : &it->second; }
    size_t size() const { return map_.size(); }
    size_t rejected() const { size_t n = 0; for (auto& [k, a] : map_) n += !a.reject.empty(); return n; }

    // Checks the artifact before it is handed to Wasmtime (which trusts it as native code).
    static void verify(Artifact& a) {
        if (a.verified || !a.reject.empty()) return;
        if (a.abi != 1) { a.reject = "unsupported module ABI " + std::to_string(a.abi); return; }
        if (a.wasmtime.find(std::string("wasmtime ") + WASMTIME_VERSION) != 0) {
            a.reject = "built by '" + a.wasmtime + "', host runs Wasmtime " + WASMTIME_VERSION; return;
        }
        std::string bytes;
        if (!slurp(a.cwasm, bytes)) { a.reject = "cannot read artifact"; return; }
        if (bytes.size() != a.bytes) { a.reject = "size does not match metadata"; return; }
        if (Sha256::of(bytes) != a.sha256) { a.reject = "sha256 does not match metadata"; return; }
        a.verified = true;
    }

private:
    std::unordered_map<std::string, Artifact> map_;
};

// ---------------------------------------------------------------- pool

enum class Outcome { Page, UnknownTenant, UnknownSlug, Rejected, Failed };

struct PoolStats {
    uint64_t hits = 0, misses = 0, evictions = 0, rejects = 0, load_failures = 0, traps = 0, cold_load_us = 0;
};

class Pool {
public:
    Pool(wasm::Engine& e, Catalog& c, size_t budget_bytes, wasm::Limits lim) : engine_(e), catalog_(c), budget_(budget_bytes), lim_(lim) {}

    // `page` points into the instance's linear memory: copy it before the next call.
    Outcome serve(const std::string& tenant, const std::string& slug, wasm::PageRef& page, std::string* why = nullptr) {
        Artifact* a = catalog_.find(tenant);
        if (!a) { drop(tenant); return Outcome::UnknownTenant; }
        Node* n = nullptr;
        auto it = idx_.find(tenant);
        if (it != idx_.end() && it->second->sha == a->sha256) {
            lru_.splice(lru_.begin(), lru_, it->second);
            ++stats_.hits;
            n = &*it->second;
        } else {
            if (it != idx_.end()) drop(tenant);  // artifact was replaced: reload
            ++stats_.misses;
            auto t0 = std::chrono::steady_clock::now();
            n = load(*a, why);
            if (!n) return a->reject.empty() ? Outcome::Failed : Outcome::Rejected;
            stats_.cold_load_us += static_cast<uint64_t>(std::chrono::duration_cast<std::chrono::microseconds>(std::chrono::steady_clock::now() - t0).count());
            evict(tenant);
        }
        bool failed = false;
        auto r = n->inst->lookup(slug, &failed);
        if (failed) {  // trap, fuel exhausted or corrupt result: the instance is discarded, others are unaffected
            ++stats_.traps;
            if (why) *why = n->inst->last_error();
            drop(tenant);
            return Outcome::Failed;
        }
        if (!r) return Outcome::UnknownSlug;
        page = *r;
        return Outcome::Page;
    }

    size_t resident() const { return lru_.size(); }
    size_t resident_bytes() const { return resident_bytes_; }
    size_t budget() const { return budget_; }
    const PoolStats& stats() const { return stats_; }
    bool is_resident(const std::string& tenant) const { return idx_.count(tenant) != 0; }

private:
    struct Node { std::string tenant, sha; std::unique_ptr<wasm::Module> mod; std::unique_ptr<wasm::Instance> inst; size_t cost = 0; };

    Node* load(Artifact& a, std::string* why) {
        if (!a.reject.empty()) { if (why) *why = a.reject; return nullptr; }  // already refused: no re-read, no new log line
        Catalog::verify(a);
        std::string err = a.reject;
        if (a.reject.empty()) {
            auto mod = wasm::Module::open(engine_, a.cwasm.string(), err);  // mmap of the .cwasm
            if (mod) {
                auto inst = wasm::Instance::create(engine_, *mod, lim_, err);
                if (inst) {
                    Node n; n.tenant = a.tenant; n.sha = a.sha256; n.cost = static_cast<size_t>(a.bytes) + inst->memory_bytes();
                    n.mod = std::move(mod); n.inst = std::move(inst);
                    lru_.push_front(std::move(n));
                    idx_[a.tenant] = lru_.begin();
                    resident_bytes_ += lru_.front().cost;
                    return &lru_.front();
                }
                // The module is valid but could not start under the current limits: a failed request (500), not a
                // verdict on the artifact, so it is retried instead of being remembered as rejected.
                ++stats_.load_failures;
                if (why) *why = err;
                std::fprintf(stderr, "pseo-hostd: cannot instantiate %s: %s\n", a.tenant.c_str(), err.c_str());
                return nullptr;
            }
            a.reject = err.empty() ? "load failed" : err;  // incompatible CPU/version or corrupt file
        }
        ++stats_.rejects;
        if (why) *why = a.reject;
        std::fprintf(stderr, "pseo-hostd: refusing artifact %s: %s\n", a.tenant.c_str(), a.reject.c_str());
        return nullptr;
    }

    // Evicts least recently used instances until under budget; `keep` (the one being served) is never evicted.
    void evict(const std::string& keep) {
        while (resident_bytes_ > budget_ && lru_.size() > 1) {
            auto last = std::prev(lru_.end());
            if (last->tenant == keep) break;
            ++stats_.evictions;
            erase(last);
        }
    }
    void drop(const std::string& tenant) { auto it = idx_.find(tenant); if (it != idx_.end()) erase(it->second); }
    void erase(std::list<Node>::iterator it) { resident_bytes_ -= it->cost; idx_.erase(it->tenant); lru_.erase(it); }

    wasm::Engine& engine_;
    Catalog& catalog_;
    size_t budget_;
    wasm::Limits lim_;
    std::list<Node> lru_;
    std::unordered_map<std::string, std::list<Node>::iterator> idx_;
    size_t resident_bytes_ = 0;
    PoolStats stats_;
};

// ---------------------------------------------------------------- HTTP

struct Request {
    std::string method, target, tenant, slug, accept_encoding;
    bool has_tenant = false, has_slug = false, dup_routing = false, keep_alive = true, has_body = false, bad = false;
};

inline std::string lower(std::string s) { for (auto& c : s) c = static_cast<char>(std::tolower(static_cast<unsigned char>(c))); return s; }

// Parses one request head (without the final blank line). Anything unexpected sets `bad`.
inline Request parse_head(std::string_view head) {
    Request r;
    size_t eol = head.find("\r\n");
    std::string_view line = head.substr(0, eol);
    size_t s1 = line.find(' '), s2 = s1 == std::string_view::npos ? s1 : line.find(' ', s1 + 1);
    if (s1 == std::string_view::npos || s2 == std::string_view::npos) { r.bad = true; return r; }
    r.method = std::string(line.substr(0, s1)); r.target = std::string(line.substr(s1 + 1, s2 - s1 - 1));
    std::string_view ver = line.substr(s2 + 1);
    if (ver != "HTTP/1.1" && ver != "HTTP/1.0") { r.bad = true; return r; }
    r.keep_alive = ver == "HTTP/1.1";
    size_t pos = eol == std::string_view::npos ? head.size() : eol + 2;
    while (pos < head.size()) {
        size_t e = head.find("\r\n", pos);
        std::string_view h = head.substr(pos, e == std::string_view::npos ? std::string_view::npos : e - pos);
        pos = e == std::string_view::npos ? head.size() : e + 2;
        size_t c = h.find(':');
        if (c == std::string_view::npos || c == 0) { r.bad = true; return r; }
        std::string name = lower(std::string(h.substr(0, c)));
        std::string_view v = h.substr(c + 1);
        while (!v.empty() && (v.front() == ' ' || v.front() == '\t')) v.remove_prefix(1);
        while (!v.empty() && (v.back() == ' ' || v.back() == '\t')) v.remove_suffix(1);
        if (name == "x-pseo-tenant") { if (r.has_tenant) r.dup_routing = true; r.has_tenant = true; r.tenant = std::string(v); }
        else if (name == "x-pseo-slug") { if (r.has_slug) r.dup_routing = true; r.has_slug = true; r.slug = std::string(v); }
        else if (name == "accept-encoding") r.accept_encoding = lower(std::string(v));
        else if (name == "connection") { std::string cv = lower(std::string(v)); if (cv.find("close") != std::string::npos) r.keep_alive = false; else if (cv.find("keep-alive") != std::string::npos) r.keep_alive = true; }
        else if (name == "transfer-encoding" || (name == "content-length" && v != "0")) r.has_body = true;
    }
    return r;
}

inline bool accepts_gzip(const std::string& ae) {
    size_t p = 0;
    while ((p = ae.find("gzip", p)) != std::string::npos) {
        // honour "gzip;q=0"
        size_t end = ae.find(',', p);
        std::string item = ae.substr(p, end == std::string::npos ? std::string::npos : end - p);
        item.erase(std::remove(item.begin(), item.end(), ' '), item.end());
        if (item.find("q=0") == std::string::npos || item.find("q=0.") != std::string::npos) return true;
        p += 4;
    }
    return false;
}

inline std::string response(int status, const char* reason, const char* ctype, std::string_view body, bool head_only, bool keep_alive,
                            const char* extra = "") {
    std::string out = "HTTP/1.1 " + std::to_string(status) + " " + reason + "\r\nContent-Type: " + ctype + "\r\nContent-Length: " +
                      std::to_string(body.size()) + "\r\nX-Content-Type-Options: nosniff\r\n" + extra +
                      (keep_alive ? "Connection: keep-alive\r\n\r\n" : "Connection: close\r\n\r\n");
    if (!head_only) out.append(body);
    return out;
}

// ---------------------------------------------------------------- server

struct Options {
    std::string socket_path, metrics_path;
    int allow_uid = -1;          // -1: any local user that can open the socket (permissions are the gate)
    int idle_timeout_s = 30;
    size_t max_conns = 1024;
    size_t max_head = 8192;
};

class Server {
public:
    Server(Pool& p, Catalog& c, Options o) : pool_(p), catalog_(c), opt_(std::move(o)) {}
    ~Server() {
        for (auto& [fd, c] : conns_) ::close(fd);
        if (lfd_ >= 0) { ::close(lfd_); ::unlink(opt_.socket_path.c_str()); }
        if (mfd_ >= 0) { ::close(mfd_); ::unlink(opt_.metrics_path.c_str()); }
        if (ep_ >= 0) ::close(ep_);
    }

    bool start(std::string& err) {
        ep_ = epoll_create1(EPOLL_CLOEXEC);
        lfd_ = listen_on(opt_.socket_path, 0660, err);
        if (lfd_ < 0) return false;
        add(lfd_, EPOLLIN);
        if (!opt_.metrics_path.empty()) {
            mfd_ = listen_on(opt_.metrics_path, 0600, err);  // owner only: metrics are not routable through the terminator
            if (mfd_ < 0) return false;
            add(mfd_, EPOLLIN);
        }
        return true;
    }

    // One pass of the event loop.
    void poll(int timeout_ms) {
        std::array<epoll_event, 64> evs;
        int n = epoll_wait(ep_, evs.data(), static_cast<int>(evs.size()), timeout_ms);
        for (int i = 0; i < n; ++i) {
            int fd = evs[i].data.fd;
            if (fd == lfd_) accept_all(lfd_, false);
            else if (fd == mfd_) accept_all(mfd_, true);
            else {
                auto it = conns_.find(fd);
                if (it == conns_.end()) continue;
                if (evs[i].events & (EPOLLERR | EPOLLHUP)) { close_conn(fd); continue; }
                if ((evs[i].events & EPOLLIN) && !on_readable(it->second)) { close_conn(fd); continue; }
                it = conns_.find(fd);
                if (it != conns_.end() && (evs[i].events & EPOLLOUT) && !flush(it->second)) close_conn(fd);
            }
        }
        reap_idle();
    }

    std::string metrics_text() const;

    // Handles one request and returns the full response. Public so tests can exercise routing without sockets.
    std::string handle(const Request& r);

private:
    struct Conn { int fd = -1; bool metrics = false, close_after = false, want_out = false; std::string in, out; size_t off = 0; std::chrono::steady_clock::time_point last; };

    static constexpr std::array<uint64_t, 9> kBoundsUs = {50, 100, 250, 500, 1000, 2500, 10000, 50000, UINT64_MAX};

    int listen_on(const std::string& path, mode_t mode, std::string& err) {
        sockaddr_un addr{}; addr.sun_family = AF_UNIX;
        if (path.empty() || path.size() >= sizeof(addr.sun_path)) { err = "bad socket path"; return -1; }
        std::memcpy(addr.sun_path, path.c_str(), path.size());
        struct stat st{};
        if (::lstat(path.c_str(), &st) == 0) {
            if (!S_ISSOCK(st.st_mode)) { err = path + " exists and is not a socket"; return -1; }
            ::unlink(path.c_str());  // stale socket of a previous run
        }
        int fd = ::socket(AF_UNIX, SOCK_STREAM | SOCK_NONBLOCK | SOCK_CLOEXEC, 0);
        mode_t old = ::umask(0777);  // created with no permissions, then opened up to exactly `mode`
        int rc = ::bind(fd, reinterpret_cast<sockaddr*>(&addr), sizeof(addr));
        ::umask(old);
        if (rc != 0 || ::chmod(path.c_str(), mode) != 0 || ::listen(fd, 256) != 0) { err = "cannot listen on " + path + ": " + std::strerror(errno); ::close(fd); return -1; }
        return fd;
    }
    void add(int fd, uint32_t ev) { epoll_event e{}; e.events = ev; e.data.fd = fd; epoll_ctl(ep_, EPOLL_CTL_ADD, fd, &e); }
    void mod(int fd, uint32_t ev) { epoll_event e{}; e.events = ev; e.data.fd = fd; epoll_ctl(ep_, EPOLL_CTL_MOD, fd, &e); }

    void accept_all(int lfd, bool metrics) {
        for (;;) {
            int fd = ::accept4(lfd, nullptr, nullptr, SOCK_NONBLOCK | SOCK_CLOEXEC);
            if (fd < 0) return;
            ucred cred{}; socklen_t len = sizeof(cred);
            bool ok = conns_.size() < opt_.max_conns;
            if (ok && opt_.allow_uid >= 0 && !metrics) ok = ::getsockopt(fd, SOL_SOCKET, SO_PEERCRED, &cred, &len) == 0 && static_cast<int>(cred.uid) == opt_.allow_uid;
            if (!ok) { ::close(fd); ++refused_; continue; }
            Conn c; c.fd = fd; c.metrics = metrics; c.last = std::chrono::steady_clock::now();
            conns_.emplace(fd, std::move(c));
            add(fd, EPOLLIN);
        }
    }
    void close_conn(int fd) { epoll_ctl(ep_, EPOLL_CTL_DEL, fd, nullptr); ::close(fd); conns_.erase(fd); }
    void reap_idle() {
        auto now = std::chrono::steady_clock::now();
        std::vector<int> dead;
        for (auto& [fd, c] : conns_) if (now - c.last > std::chrono::seconds(opt_.idle_timeout_s) && c.out.size() == c.off) dead.push_back(fd);
        for (int fd : dead) close_conn(fd);
    }

    // Returns false when the connection must be closed now.
    bool on_readable(Conn& c) {
        char buf[4096];
        for (;;) {
            ssize_t n = ::recv(c.fd, buf, sizeof(buf), 0);
            if (n > 0) { c.in.append(buf, static_cast<size_t>(n)); if (c.in.size() > opt_.max_head * 4) break; }
            else if (n == 0) return false;
            else if (errno == EAGAIN || errno == EWOULDBLOCK) break;
            else if (errno != EINTR) return false;
        }
        c.last = std::chrono::steady_clock::now();
        if (c.metrics) {
            c.out = response(200, "OK", "text/plain; version=0.0.4", metrics_text(), false, false);
            c.close_after = true; c.in.clear();
            return flush(c);
        }
        while (!c.close_after) {
            size_t end = c.in.find("\r\n\r\n");
            if (end == std::string::npos) {
                if (c.in.size() > opt_.max_head) { c.out += response(431, "Request Header Fields Too Large", "text/plain", "headers too large\n", false, false); c.close_after = true; ++status_[431]; }
                break;
            }
            if (end > opt_.max_head) { c.out += response(431, "Request Header Fields Too Large", "text/plain", "headers too large\n", false, false); c.close_after = true; ++status_[431]; break; }
            Request r = parse_head(std::string_view(c.in).substr(0, end));
            c.in.erase(0, end + 4);
            c.out += handle(r);
            if (r.bad || r.has_body || !r.keep_alive) c.close_after = true;
            if (c.out.size() - c.off > (4u << 20)) c.close_after = true;  // pipelining abuse
        }
        return flush(c);
    }

    bool flush(Conn& c) {
        while (c.off < c.out.size()) {
            ssize_t n = ::send(c.fd, c.out.data() + c.off, c.out.size() - c.off, MSG_NOSIGNAL);
            if (n > 0) c.off += static_cast<size_t>(n);
            else if (n < 0 && (errno == EAGAIN || errno == EWOULDBLOCK)) { if (!c.want_out) { c.want_out = true; mod(c.fd, EPOLLIN | EPOLLOUT); } return true; }
            else if (n < 0 && errno == EINTR) continue;
            else return false;
        }
        c.out.clear(); c.off = 0;
        if (c.want_out) { c.want_out = false; mod(c.fd, EPOLLIN); }
        return !c.close_after;
    }

    void note(int status, std::chrono::steady_clock::time_point t0) {
        ++status_[status];
        uint64_t us = static_cast<uint64_t>(std::chrono::duration_cast<std::chrono::microseconds>(std::chrono::steady_clock::now() - t0).count());
        size_t i = 0; while (us > kBoundsUs[i]) ++i;
        ++hist_[i]; sum_us_ += us; ++count_;
    }

    Pool& pool_; Catalog& catalog_; Options opt_;
    int ep_ = -1, lfd_ = -1, mfd_ = -1;
    std::unordered_map<int, Conn> conns_;
    std::map<int, uint64_t> status_;
    std::array<uint64_t, 9> hist_{};
    uint64_t sum_us_ = 0, count_ = 0, refused_ = 0;
};

inline std::string Server::handle(const Request& r) {
    auto t0 = std::chrono::steady_clock::now();
    auto reply = [&](int status, const char* reason, const char* msg) {
        note(status, t0);
        return response(status, reason, "text/plain; charset=utf-8", msg, r.method == "HEAD", r.keep_alive && !r.bad && !r.has_body, status == 405 ? "Allow: GET, HEAD\r\n" : "");
    };
    if (r.bad) return reply(400, "Bad Request", "bad request\n");
    if (r.has_body) return reply(400, "Bad Request", "request bodies are not accepted\n");
    if (r.method != "GET" && r.method != "HEAD") return reply(405, "Method Not Allowed", "method not allowed\n");
    // Routing comes from the terminator's headers only; the URL is never used to pick a tenant.
    if (!r.has_tenant || !r.has_slug || r.dup_routing || r.tenant.empty()) return reply(400, "Bad Request", "missing routing headers\n");
    // The city page has the empty slug, but proxies drop empty header values, so "/" (never a valid slug) means the same.
    const std::string slug = r.slug == "/" ? std::string() : r.slug;
    if (!valid_id(r.tenant, 200) || !valid_id(slug)) return reply(400, "Bad Request", "invalid routing headers\n");

    wasm::PageRef page; std::string why;
    switch (pool_.serve(r.tenant, slug, page, &why)) {
        case Outcome::UnknownTenant:
        case Outcome::UnknownSlug: return reply(404, "Not Found", "not found\n");
        case Outcome::Rejected: return reply(502, "Bad Gateway", "page module unavailable\n");
        case Outcome::Failed: return reply(500, "Internal Server Error", "internal error\n");
        case Outcome::Page: break;
    }
    bool gz = accepts_gzip(r.accept_encoding);
    std::string_view body = gz ? std::string_view(reinterpret_cast<const char*>(page.gzip), page.gzip_len)
                               : std::string_view(reinterpret_cast<const char*>(page.html), page.html_len);
    std::string out = response(200, "OK", "text/html; charset=utf-8", body, r.method == "HEAD", r.keep_alive,
                               gz ? "Content-Encoding: gzip\r\nVary: Accept-Encoding\r\nCache-Control: public, max-age=300\r\n"
                                  : "Vary: Accept-Encoding\r\nCache-Control: public, max-age=300\r\n");
    note(200, t0);
    return out;
}

inline std::string Server::metrics_text() const {
    std::ostringstream o;
    const PoolStats& s = pool_.stats();
    o << "# TYPE pseo_requests_total counter\n";
    for (auto& [st, n] : status_) o << "pseo_requests_total{status=\"" << st << "\"} " << n << "\n";
    o << "# TYPE pseo_pool_hits_total counter\npseo_pool_hits_total " << s.hits << "\n"
      << "# TYPE pseo_pool_misses_total counter\npseo_pool_misses_total " << s.misses << "\n"
      << "# TYPE pseo_pool_evictions_total counter\npseo_pool_evictions_total " << s.evictions << "\n"
      << "# TYPE pseo_artifact_rejects_total counter\npseo_artifact_rejects_total " << s.rejects << "\n"
      << "# TYPE pseo_load_failures_total counter\npseo_load_failures_total " << s.load_failures << "\n"
      << "# TYPE pseo_instance_traps_total counter\npseo_instance_traps_total " << s.traps << "\n"
      << "# TYPE pseo_cold_load_seconds_total counter\npseo_cold_load_seconds_total " << static_cast<double>(s.cold_load_us) / 1e6 << "\n"
      << "# TYPE pseo_pool_resident_instances gauge\npseo_pool_resident_instances " << pool_.resident() << "\n"
      << "# TYPE pseo_pool_resident_bytes gauge\npseo_pool_resident_bytes " << pool_.resident_bytes() << "\n"
      << "# TYPE pseo_pool_budget_bytes gauge\npseo_pool_budget_bytes " << pool_.budget() << "\n"
      << "# TYPE pseo_artifacts gauge\npseo_artifacts " << catalog_.size() << "\n"
      << "# TYPE pseo_artifacts_rejected gauge\npseo_artifacts_rejected " << catalog_.rejected() << "\n"
      << "# TYPE pseo_connections gauge\npseo_connections " << conns_.size() << "\n"
      << "# TYPE pseo_connections_refused_total counter\npseo_connections_refused_total " << refused_ << "\n"
      << "# TYPE pseo_request_duration_seconds histogram\n";
    uint64_t cum = 0;
    for (size_t i = 0; i < kBoundsUs.size(); ++i) {
        cum += hist_[i];
        o << "pseo_request_duration_seconds_bucket{le=\"";
        if (kBoundsUs[i] == UINT64_MAX) o << "+Inf"; else o << static_cast<double>(kBoundsUs[i]) / 1e6;
        o << "\"} " << cum << "\n";
    }
    o << "pseo_request_duration_seconds_sum " << static_cast<double>(sum_us_) / 1e6 << "\npseo_request_duration_seconds_count " << count_ << "\n";
    return o.str();
}

}  // namespace pseo::host
