#include <iostream>
#include <sys/socket.h>
#include <netinet/in.h>
#include <arpa/inet.h>
#include <unistd.h>
#include <sys/wait.h>
#include <signal.h>
#include <cstdlib>
#include <cctype>
#include <cstring>
#include <chrono>
#include <optional>
#include <thread>
#include "locks.h"

#include <sys/sendfile.h>
#include <sys/stat.h>
#include <fcntl.h>
#include <string>

#include "migrations.h"
#include "dotenv.h"
#include "models.h"
#include "api.h"
#include "core/http_request.h"
#include "core/host_routing.h"
#include "routes.h"
#include "analytics.h"
#include "auth.h"
#include "deploy.h"
#include "../vendor/nlohmann/json.hpp"
#include <sqlite_orm/sqlite_orm.h>

#define PORT 8080
#define NUM_WORKERS 4

// Error responses the edge produces itself carry a Content-Type and a short generic body, so a browser shows a
// readable error page instead of an empty response (openspec: fix-panel-host-root-and-h3). The text depends only
// on the status, never on why the request failed, so it reveals nothing about what exists on another host.
inline std::string error_response(int code, const char* reason, const char* text) {
    std::string body = std::string(text) + "\n";
    std::string res = "HTTP/1.1 " + std::to_string(code) + " " + reason +
                      "\r\nContent-Type: text/plain; charset=utf-8\r\nContent-Length: " +
                      std::to_string(body.size()) + "\r\n\r\n" + body;
    api::record_raw_response(code, body.size());
    return res;
}
inline std::string not_found_response() { return error_response(404, "Not Found", "Não encontrado"); }

// Task 2.4: Zero-copy static asset delivery
std::string content_type_for(const std::string& filepath) {
    auto ends_with = [&](const char* suffix) {
        size_t n = strlen(suffix);
        return filepath.size() >= n && filepath.compare(filepath.size() - n, n, suffix) == 0;
    };
    if (ends_with(".html") || ends_with(".htm")) return "text/html; charset=utf-8";
    if (ends_with(".css")) return "text/css; charset=utf-8";
    if (ends_with(".js")) return "application/javascript; charset=utf-8";
    if (ends_with(".json")) return "application/json";
    if (ends_with(".xml")) return "application/xml; charset=utf-8";  // sitemap.xml
    if (ends_with(".txt")) return "text/plain; charset=utf-8";       // robots.txt
    if (ends_with(".svg")) return "image/svg+xml";
    if (ends_with(".png")) return "image/png";
    if (ends_with(".jpg") || ends_with(".jpeg")) return "image/jpeg";
    if (ends_with(".gif")) return "image/gif";
    if (ends_with(".webp")) return "image/webp";
    if (ends_with(".ico")) return "image/x-icon";
    if (ends_with(".woff2")) return "font/woff2";
    // Generated site pages without an extension (catalog item pages such as imovel/<id>) are HTML.
    // Limited to the generated-site trees (output/<domain>/..., previews copy the site under .../site/...).
    {
        size_t slash = filepath.find_last_of('/');
        std::string last = slash == std::string::npos ? filepath : filepath.substr(slash + 1);
        bool in_site_tree = filepath.find("/output/") != std::string::npos || filepath.find("/site/") != std::string::npos;
        if (in_site_tree && !last.empty() && last.find('.') == std::string::npos) return "text/html; charset=utf-8";
    }
    return "application/octet-stream";
}

// Compressed variants, negotiation and caching (openspec: productionize-runtime-p1, 2.2-2.4).
// The renderer writes <file>.br and <file>.gz next to textual files (ai-landing-engine/site_compression.py).
inline bool compression_enabled() { return api::env_flag("COMPRESSION_ENABLED", true); }

inline bool is_textual_path(const std::string& path) {
    static const char* suffixes[] = {".html", ".htm", ".css", ".js", ".json", ".svg", ".txt", ".xml"};
    for (const char* suffix : suffixes) {
        size_t n = strlen(suffix);
        if (path.size() >= n && path.compare(path.size() - n, n, suffix) == 0) return true;
    }
    return false;
}

// q-value of `coding` in an Accept-Encoding header. An explicit entry wins over "*".
// Returns -1 when the coding is not mentioned at all.
inline double accept_encoding_q(const std::string& accept, const std::string& coding) {
    double exact = -1, wildcard = -1;
    size_t start = 0;
    while (start <= accept.size()) {
        size_t comma = accept.find(',', start);
        std::string item = accept.substr(start, comma == std::string::npos ? std::string::npos : comma - start);
        start = comma == std::string::npos ? accept.size() + 1 : comma + 1;
        std::string lower;
        for (char c : item) lower += static_cast<char>(tolower(static_cast<unsigned char>(c)));
        size_t semi = lower.find(';');
        std::string name = lower.substr(0, semi);
        name.erase(0, name.find_first_not_of(" \t"));
        name.erase(name.find_last_not_of(" \t") + 1);
        double q = 1.0;
        if (semi != std::string::npos) {
            size_t qpos = lower.find("q=", semi);
            if (qpos != std::string::npos) q = strtod(lower.c_str() + qpos + 2, nullptr);
        }
        if (name == coding) exact = q;
        else if (name == "*") wildcard = q;
    }
    return exact >= 0 ? exact : wildcard;
}

struct StaticVariant {
    std::string path;      // file to read
    std::string encoding;  // Content-Encoding value, "" for the plain file
};

// Picks the best pre-compressed variant the client accepts. Brotli wins ties with gzip.
inline StaticVariant choose_static_variant(const std::string& filepath, const std::string& accept) {
    StaticVariant plain{filepath, ""};
    if (filepath.empty() || accept.empty() || !compression_enabled() || !is_textual_path(filepath)) return plain;
    StaticVariant pick = plain;
    double best = 0;
    const std::pair<const char*, const char*> codings[] = {{"br", ".br"}, {"gzip", ".gz"}};
    for (const auto& [coding, suffix] : codings) {
        double q = accept_encoding_q(accept, coding);
        std::string candidate = filepath + suffix;
        struct stat st {};
        if (q > best && stat(candidate.c_str(), &st) == 0 && S_ISREG(st.st_mode)) {
            best = q;
            pick = {candidate, coding};
        }
    }
    return pick;
}

// Cache policy by type: HTML must be revalidated, other textual assets are short-lived,
// and everything else gets a short default.
inline std::string cache_control_for(const std::string& filepath) {
    auto ends = [&](const char* suffix) {
        size_t n = strlen(suffix);
        return filepath.size() >= n && filepath.compare(filepath.size() - n, n, suffix) == 0;
    };
    if (ends(".html") || ends(".htm")) return "no-cache";
    if (ends(".css") || ends(".js")) return "public, max-age=3600";
    return "public, max-age=300";
}

// A strong validator per variant: the variant's size and modification time.
inline std::string etag_for(const struct stat& st) {
    char buf[64];
    snprintf(buf, sizeof(buf), "\"%llx-%llx\"", static_cast<unsigned long long>(st.st_size),
             static_cast<unsigned long long>(st.st_mtime));
    return buf;
}

inline bool if_none_match_hits(const std::string& header, const std::string& etag) {
    if (header.empty()) return false;
    if (header.find('*') != std::string::npos) return true;
    size_t start = 0;
    while (start <= header.size()) {
        size_t comma = header.find(',', start);
        std::string item = header.substr(start, comma == std::string::npos ? std::string::npos : comma - start);
        start = comma == std::string::npos ? header.size() + 1 : comma + 1;
        item.erase(0, item.find_first_not_of(" \t"));
        item.erase(item.find_last_not_of(" \t") + 1);
        if (item.rfind("W/", 0) == 0) item.erase(0, 2);
        if (item == etag) return true;
    }
    return false;
}

void serve_static_file(int client_fd, const std::string& filepath, const std::string& accept_encoding = "",
                       const std::string& if_none_match = "") {
    StaticVariant variant = choose_static_variant(filepath, accept_encoding);
    // An empty path means the request was rejected by path confinement; return
    // 404 with no body so we never disclose whether the target file exists.
    int file_fd = variant.path.empty() ? -1 : open(variant.path.c_str(), O_RDONLY);
    if (file_fd < 0) {
        api::send_response(client_fd, not_found_response());
        return;
    }

    struct stat stat_buf;
    fstat(file_fd, &stat_buf);
    if (S_ISDIR(stat_buf.st_mode)) {
        // A directory is served as its index page. Sending it as a file would promise a body that never comes.
        close(file_fd);
        std::string index = filepath + (!filepath.empty() && filepath.back() == '/' ? "" : "/") + "index.html";
        serve_static_file(client_fd, index, accept_encoding, if_none_match);
        return;
    }
    std::string etag = etag_for(stat_buf);
    std::string vary = (compression_enabled() && is_textual_path(filepath)) ? "Vary: Accept-Encoding\r\n" : "";
    std::string cache = "Cache-Control: " + cache_control_for(filepath) + "\r\n";

    if (if_none_match_hits(if_none_match, etag)) {
        std::string res = "HTTP/1.1 304 Not Modified\r\nETag: " + etag + "\r\n" + vary + cache + "Content-Length: 0\r\n\r\n";
        api::record_raw_response(304, 0);
        api::send_response(client_fd, res);
        close(file_fd);
        return;
    }

    std::string header = "HTTP/1.1 200 OK\r\nContent-Type: " + content_type_for(filepath) + "\r\n";
    if (!variant.encoding.empty()) header += "Content-Encoding: " + variant.encoding + "\r\n";
    header += "Content-Length: " + std::to_string(stat_buf.st_size) + "\r\nETag: " + etag + "\r\n" + vary + cache + "\r\n";
    api::record_raw_response(200, static_cast<size_t>(stat_buf.st_size));
    api::send_response(client_fd, header);

    off_t offset = 0;
    sendfile(client_fd, file_fd, &offset, stat_buf.st_size);
    close(file_fd);
}

using json = nlohmann::json;

inline auto init_db() {
    using namespace sqlite_orm;
    auto storage = make_storage("hosting_admin.sqlite",
                        make_table("schema_migrations",
                                   make_column("version", &SchemaMigration::version, primary_key())),
                        make_table("schema_seeds",
                                   make_column("version", &SchemaSeed::version, primary_key())),
                        make_table("roles",
                                   make_column("id", &Role::id, primary_key().autoincrement()),
                                   make_column("name", &Role::name)),
                        make_table("users",
                                   make_column("id", &User::id, primary_key().autoincrement()),
                                   make_column("username", &User::username),
                                   make_column("password_hash", &User::password_hash),
                                   make_column("password_salt", &User::password_salt),
                                   make_column("role_id", &User::role_id),
                                   make_column("email", &User::email),
                                   make_column("created_at", &User::created_at),
                                   make_column("account_type", &User::account_type),
                                   make_column("parent_account_id", &User::parent_account_id)),
                        make_table("applications",
                                   make_column("id", &Application::id, primary_key().autoincrement()),
                                   make_column("name", &Application::name),
                                   make_column("domain", &Application::domain),
                                   make_column("user_id", &Application::user_id),
                                   make_column("created_at", &Application::created_at)),
                        make_table("sessions",
                                   // The physical column keeps its original name
                                   // ("token") but now stores a hash of the token.
                                   make_column("token", &Session::token_hash, primary_key()),
                                   make_column("user_id", &Session::user_id),
                                   make_column("expires_at", &Session::expires_at),
                                   make_column("surface", &Session::surface, default_value(""))),
                        make_table("password_resets",
                                   make_column("id", &PasswordReset::id, primary_key().autoincrement()),
                                   make_column("user_id", &PasswordReset::user_id),
                                   make_column("token", &PasswordReset::token),
                                   make_column("token_hash", &PasswordReset::token_hash),
                                   make_column("expires_at", &PasswordReset::expires_at),
                                   make_column("used", &PasswordReset::used),
                                   make_column("created_at", &PasswordReset::created_at),
                                   make_column("used_at", &PasswordReset::used_at)),
                        make_table("user_sites",
                                   make_column("id", &UserSite::id, primary_key().autoincrement()),
                                   make_column("user_id", &UserSite::user_id),
                                   make_column("name", &UserSite::name),
                                   make_column("domain", &UserSite::domain),
                                   make_column("template", &UserSite::template_name),
                                   make_column("created_at", &UserSite::created_at),
                                   make_column("content_version", &UserSite::content_version)),
                        make_table("consents",
                                   make_column("id", &Consent::id, primary_key().autoincrement()),
                                   make_column("user_id", &Consent::user_id),
                                   make_column("consent_type", &Consent::consent_type),
                                   make_column("granted_at", &Consent::granted_at),
                                   make_column("ip", &Consent::ip),
                                   make_column("user_agent", &Consent::user_agent)),
                        make_table("custom_domains",
                                   make_column("id", &CustomDomain::id, primary_key().autoincrement()),
                                   make_column("user_id", &CustomDomain::user_id),
                                   make_column("site_id", &CustomDomain::site_id),
                                   make_column("domain", &CustomDomain::domain, unique()),
                                   make_column("created_at", &CustomDomain::created_at),
                                   make_column("verification_status", &CustomDomain::verification_status),
                                   make_column("verification_token", &CustomDomain::verification_token),
                                   make_column("verification_method", &CustomDomain::verification_method),
                                   make_column("verified_at", &CustomDomain::verified_at),
                                   make_column("last_checked_at", &CustomDomain::last_checked_at),
                                   make_column("grace_until", &CustomDomain::grace_until)),
                        make_table("content_audit",
                                   make_column("id", &ContentAudit::id, primary_key().autoincrement()),
                                   make_column("site_id", &ContentAudit::site_id),
                                   make_column("actor_id", &ContentAudit::actor_id),
                                   make_column("fields_json", &ContentAudit::fields_json),
                                   make_column("version", &ContentAudit::version),
                                   make_column("source", &ContentAudit::source),
                                   make_column("created_at", &ContentAudit::created_at)),
                        make_table("domain_audit",
                                   make_column("id", &DomainAudit::id, primary_key().autoincrement()),
                                   make_column("domain", &DomainAudit::domain),
                                   make_column("action", &DomainAudit::action),
                                   make_column("actor_user_id", &DomainAudit::actor_user_id),
                                   make_column("reason", &DomainAudit::reason),
                                   make_column("created_at", &DomainAudit::created_at)));
    // Runners and the master share the file: wait for the write lock instead of failing. Set on
    // every connection the storage opens: a PRAGMA run once here is lost when the storage is moved.
    storage.on_open = [](sqlite3* db) { sqlite3_busy_timeout(db, 5000); };
    return storage;
}

using json = nlohmann::json;

// Best-effort extraction of method and path from a full or partial request
// line, used for access logging even when the request was rejected before
// parsing (413/408). The query string is dropped so query tokens never reach
// the log.
inline void best_effort_request_line(const std::string& request,
                                     std::string& method, std::string& path) {
    size_t sp = request.find(' ');
    if (sp == std::string::npos || sp == 0 || sp > 16) return;
    std::string m = request.substr(0, sp);
    if (m.find_first_of("\r\n") != std::string::npos) return;
    method = m;
    size_t sp2 = request.find(' ', sp + 1);
    if (sp2 == std::string::npos) return;
    std::string p = request.substr(sp + 1, sp2 - (sp + 1));
    size_t q = p.find('?');
    if (q != std::string::npos) p = p.substr(0, q);
    path = p;
}

// Suspended sites answer 410 Gone with no detail (openspec: add-compliance-and-abuse, 2.2).
// The domain is suspended, or this exact path is blocked (openspec: add-compliance-and-abuse, 2.1-2.2).
inline bool site_blocked(const std::string& domain, const std::string& path) {
    jobs::Db& conn = jobs::process_connection();
    return conn && abuse::access_blocked(conn.db, domain, abuse::normalise_path(path));
}

// Page views of site HTML that were actually served (200 or 304). Analytics never affects the response.
inline void track_view(const std::string& method, const std::string& domain, const std::string& path,
                       const std::string& referer, const std::string& user_agent, const std::string& client_ip) {
    if (method != "GET") return;
    int status = api::last_response().status;
    if (status != 200 && status != 304) return;
    analytics::record_view(domain, path, referer, user_agent, client_ip);
}

inline void serve_gone(int client_fd) {
    api::send_response(client_fd, error_response(410, "Gone", "Este site não está mais disponível"));
}

static volatile long g_drain_started = 0;
static volatile sig_atomic_t g_master_stop = 0;
inline long drain_grace_seconds() {
    const char* v = getenv("DRAIN_GRACE_SECONDS");
    long n = (v && *v) ? atol(v) : 0;
    return n < 0 ? 0 : n;
}
inline long drain_timeout_seconds() {
    const char* v = getenv("DRAIN_TIMEOUT_SECONDS");
    long n = (v && *v) ? atol(v) : 30;
    return n <= 0 ? 30 : n;
}

void worker_process(int server_fd, int worker_slot) {

    api::metrics_set_worker(worker_slot, getpid());

    // Basic sigaltstack setup for crash handling (Task 2.1 prep)
    stack_t ss;
    ss.ss_sp = malloc(SIGSTKSZ);
    if (ss.ss_sp == NULL) {
        perror("malloc");
        exit(EXIT_FAILURE);
    }
    ss.ss_size = SIGSTKSZ;
    ss.ss_flags = 0;
    if (sigaltstack(&ss, NULL) == -1) {
        perror("sigaltstack");
        exit(EXIT_FAILURE);
    }

    struct sigaction sa;
    sa.sa_flags = SA_ONSTACK;
    sa.sa_sigaction = [](int sig, siginfo_t *si, void *unused) {
        _exit(139); // Exit cleanly on segfault
    };
    sigemptyset(&sa.sa_mask);
    sigaction(SIGSEGV, &sa, NULL);

    // Graceful drain (openspec: plan-scale-out, 4.4): SIGTERM marks the node as draining; the worker finishes the
    // request in hand, keeps answering during DRAIN_GRACE_SECONDS so the balancer notices the failing /healthz, then exits.
    g_drain_started = 0;
    struct sigaction term;
    term.sa_flags = 0;
    term.sa_handler = [](int) {
        if (!api::draining_flag()) { g_drain_started = static_cast<long>(time(nullptr)); api::draining_flag() = 1; }
    };
    sigemptyset(&term.sa_mask);
    sigaction(SIGTERM, &term, NULL);
    sigaction(SIGINT, &term, NULL);

    while (true) {
        if (api::draining_flag() && time(nullptr) - g_drain_started >= drain_grace_seconds()) _exit(0);
        struct pollfd waiting = {server_fd, POLLIN, 0};
        if (poll(&waiting, 1, 200) <= 0) continue;  // wakes up to notice a drain
        struct sockaddr_in address;
        int addrlen = sizeof(address);
        int new_socket = accept(server_fd, (struct sockaddr *)&address, (socklen_t*)&addrlen);
        if (new_socket < 0) {
            continue;
        }
        // One bad request must not take the worker down: exceptions from the database or
        // the engine are answered with a 500 below (productionize-runtime-p1, group 4 follow-up).
        try {
        api::reset_response();
        // Latency is measured from the moment the connection is accepted to the
        // moment the response has been sent — not from the previous loop turn,
        // so idle wait in accept() is not counted.
        auto req_start = std::chrono::steady_clock::now();
        
        // Bound how long a client may take to send a request (Task 7.2): a
        // stalled peer makes read() return EAGAIN/EWOULDBLOCK instead of
        // blocking a worker forever.
        struct timeval recv_timeout;
        recv_timeout.tv_sec = api::read_timeout_seconds();
        recv_timeout.tv_usec = 0;
        setsockopt(new_socket, SOL_SOCKET, SO_RCVTIMEO, &recv_timeout, sizeof(recv_timeout));

        // Read the complete HTTP request. A single read() is not enough: the
        // client (and the network) may deliver the headers and the body in
        // separate segments. The parser decides when the header block and the
        // declared body have fully arrived. Both are size-bounded (Task 7.1).
        char buffer[4096];
        std::string request;
        http::Request req;
        http::ParseStatus status = http::ParseStatus::Incomplete;
        const size_t max_header = api::max_header_bytes();
        const size_t max_body = api::max_body_bytes();

        while (true) {
            ssize_t n = read(new_socket, buffer, sizeof(buffer));
            if (n < 0) {
                if (errno == EINTR) continue;
                break; // timeout (EAGAIN/EWOULDBLOCK) or error: handled below
            }
            if (n == 0) break; // peer closed before the request was complete
            request.append(buffer, static_cast<size_t>(n));
            status = http::parse(request, req, max_header, max_body);
            if (status != http::ParseStatus::Incomplete) break;
        }

        // HSTS is decided per request, from the raw bytes, so rejected requests
        // over HTTPS still get the policy.
        api::set_request_is_https(api::forwarded_proto_is_https(request));
        // Rejected requests keep the strict CSP; only parsed /admin requests get the panel policy.
        api::set_request_is_panel(false);
        api::set_request_is_site(false);
        api::set_request_idempotency_key("");

        // Rejected requests are logged with a best-effort method and path,
        // because they never parsed. The query string is dropped by the helper.
        auto reject = [&](int code, const char* message) {
            api::error(new_socket, code, message);
            std::string m, p;
            best_effort_request_line(request, m, p);
            long ms = std::chrono::duration_cast<std::chrono::milliseconds>(
                          std::chrono::steady_clock::now() - req_start).count();
            api::log_access(m, p, "", ms);
            api::metrics_record(code);
            api::metrics_observe("", code, ms);
            close(new_socket);
        };
        if (status == http::ParseStatus::TooLarge) {
            reject(413, "request too large");
            continue;
        }
        // Syntactically invalid request line or header block: 400, worker keeps serving.
        if (status == http::ParseStatus::Malformed) {
            reject(400, "malformed request");
            continue;
        }
        // A request that never completed (headers or body) is either a stalled
        // client or one that hung up early: respond 408 and close (Task 7.2).
        if (status == http::ParseStatus::Incomplete) {
            reject(408, "request timeout");
            continue;
        }

        if (status == http::ParseStatus::Ok) {
            std::string method = req.method;
            std::string path = req.path;   // query already dropped by the parser
            api::set_request_idempotency_key(req.header("idempotency-key"));
            api::set_request_query(req.target);
            std::string body = req.body;

            std::string auth_token;
            std::string authorization = req.header("authorization");
            if (authorization.size() > 7 &&
                http::detail::to_lower(authorization.substr(0, 7)) == "bearer ") {
                auth_token = http::detail::trim(authorization.substr(7));
            }

            std::string client_ip = inet_ntoa(address.sin_addr);
            std::string user_agent = req.header("user-agent");

            // Host without port, lower case: domains are stored lower case.
            std::string host_hdr = req.header("host");
            size_t cpos = host_hdr.find(':');
            if (cpos != std::string::npos) host_hdr = host_hdr.substr(0, cpos);
            for (char& c : host_hdr) c = static_cast<char>(tolower(static_cast<unsigned char>(c)));

            // Host surface (openspec: add-host-based-routing). With HOST_ROUTING_ENFORCE off the
            // dispatch stays path-based, so development and legacy setups behave as before.
            const bool host_enforced = host_routing::enforce_enabled();
            const host_routing::Surface surface = host_routing::classify(host_hdr);
            const bool panel_surface = surface != host_routing::Surface::Site;
            bool legacy_panel_redirect = false;
            // Panels are served from the root of their own host, with or without enforcement, so opening
            // https://admin.<domain>/ shows the panel instead of an empty 404.
            if (panel_surface && path == "/") path = "/admin/index.html";
            if (host_enforced) {
                // The old shared host may send panel visitors to the user panel for a while.
                const char* legacy_host = std::getenv("LEGACY_PANEL_HOST");
                legacy_panel_redirect = legacy_host && *legacy_host &&
                                        host_hdr == host_routing::lower(legacy_host) &&
                                        (path == "/admin" || path.rfind("/admin/", 0) == 0);
            }
            const bool host_blocked = host_enforced && !legacy_panel_redirect && path != "/deploy" &&
                                      path != "/internal/tls-ask" &&
                                      path != "/healthz" && path != "/metrics" &&
                                      !host_routing::route_allowed(surface, path);
            api::set_request_is_panel(host_enforced
                                          ? (panel_surface && !host_blocked)
                                          : (path == "/admin" || path.rfind("/admin/", 0) == 0));

            // Tokens are bound to the surface that issued them (4.1/4.2); recorded only when enforced.
            host_routing::set_request_surface(host_enforced ? host_routing::surface_name(surface) : "");

            std::string engine_dir = api::engine_dir();
            std::string admin_dir = api::admin_dir();

            auto db = init_db();

            // Signed deploy webhook. It is authenticated by an HMAC signature
            // over "<timestamp>.<body>" (not by a session token), so it must be
            // handled before the session-authenticated API router.
            if (legacy_panel_redirect) {
                std::string res = "HTTP/1.1 302 Found\r\nLocation: https://" + host_routing::user_host() +
                                  "/\r\nContent-Length: 0\r\n\r\n";
                api::record_raw_response(302, 0);
                api::send_response(new_socket, res);
            } else if (host_blocked) {
                // Same neutral 404 for every route a surface does not own: it never reveals
                // that the route exists on another host.
                api::send_response(new_socket, not_found_response());
            } else if (path == "/deploy" && method == "POST") {
                std::string output_root = engine_dir.empty() ? "" : engine_dir + "/output";
                deploy::handle_deploy(new_socket, request, body, output_root);
            } else if (path == "/internal/tls-ask") {
                // Caddy asks before issuing a certificate on demand. Only Caddy's own request on the
                // internal network may ask: anything that went through the public proxy carries a
                // forwarding header and gets the neutral 404.
                std::string asked;
                size_t q = req.target.find("domain=");
                if (q != std::string::npos) {
                    asked = req.target.substr(q + 7);
                    asked = asked.substr(0, asked.find('&'));
                }
                bool via_proxy = !req.header("x-forwarded-for").empty() || !req.header("x-forwarded-proto").empty();
                bool allowed = !via_proxy && routes::tls_ask_allowed(db, asked);
                std::string res = allowed ? std::string("HTTP/1.1 200 OK\r\nContent-Length: 0\r\n\r\n")
                                          : not_found_response();
                if (allowed) api::record_raw_response(200, 0);
                api::send_response(new_socket, res);
            } else if (path == "/healthz") {
                // A draining node tells the balancer to stop sending requests (openspec: plan-scale-out, 4.4).
                const char* ok = api::draining_flag()
                    ? "HTTP/1.1 503 Service Unavailable\r\nContent-Length: 8\r\nContent-Type: text/plain\r\nRetry-After: 5\r\n\r\ndraining"
                    : "HTTP/1.1 200 OK\r\nContent-Length: 2\r\nContent-Type: text/plain\r\n\r\nok";
                api::record_raw_response(api::draining_flag() ? 503 : 200, api::draining_flag() ? 8 : 2);
                api::send_response(new_socket, ok);
            } else if (path == "/metrics") {
                // Queue depth is read from the shared database (productionize-runtime-p1, 4.6).
                jobs::Db& queue = jobs::process_connection();
                long long queued = queue ? jobs::queued_count(queue.db) : 0;
                std::string body;
                std::string content_type = "application/json";
                if (req.target.find("format=prometheus") != std::string::npos) {
                    body = api::metrics_prometheus(queued);
                    body += api::saturation_prometheus(queued, jobs::queue_max());
                    if (queue) body += stripe::flow_gauges(queue.db);
                    content_type = "text/plain; version=0.0.4";
                } else {
                    json doc = json::parse(api::metrics_json());
                    doc["jobs_queued"] = queued;
                    body = doc.dump();
                }
                std::string res = "HTTP/1.1 200 OK\r\nContent-Type: " + content_type + "\r\nContent-Length: " + std::to_string(body.length()) + "\r\n\r\n" + body;
                api::record_raw_response(200, body.length());
                api::send_response(new_socket, res);
            } else if (path.find("/api/applications") == 0) {
                auto db = init_db();
                User app_user{};
                if (!routes::auth_user(db, auth_token, app_user)) {
                    api::send_response(new_socket, error_response(401, "Unauthorized", "Não autorizado"));
                } else {
                    int user_id = app_user.id;
                    auto role = db.get<Role>(app_user.role_id);
                    bool is_admin = (role.name == "admin");

                    if (method == "GET") {
                        auto apps = is_admin 
                            ? db.get_all<Application>() 
                            : db.get_all<Application>(sqlite_orm::where(sqlite_orm::c(&Application::user_id) == user_id));
                        
                        json j_apps = json::array();
                        for (auto& app : apps) {
                            j_apps.push_back({{"id", app.id}, {"name", app.name}, {"domain", app.domain}, {"user_id", app.user_id}, {"created_at", app.created_at}});
                        }
                        std::string res_body = j_apps.dump();
                        std::string res = "HTTP/1.1 200 OK\r\nContent-Type: application/json\r\nContent-Length: " + std::to_string(res_body.length()) + "\r\n\r\n" + res_body;
                        api::record_raw_response(200, res_body.length());
                        api::send_response(new_socket, res);
                    } else if (method == "POST") {
                        try {
                            auto payload = json::parse(body);
                            Application app{-1, payload.value("name", ""), payload.value("domain", ""), user_id, "2026-10-03"};
                            int app_id = db.insert(app);
                            std::string res_body = json{{"id", app_id}}.dump();
                            std::string res = "HTTP/1.1 201 Created\r\nContent-Type: application/json\r\nContent-Length: " + std::to_string(res_body.length()) + "\r\n\r\n" + res_body;
                            api::record_raw_response(201, res_body.length());
                            api::send_response(new_socket, res);
                        } catch(...) {
                            api::send_response(new_socket, error_response(400, "Bad Request", "Requisição inválida"));
                        }
                    } else if (method == "DELETE") {
                        // Very simple path parsing for id: /api/applications/123
                        try {
                            int app_id = std::stoi(path.substr(18));
                            if (is_admin) {
                                db.remove<Application>(app_id);
                            } else {
                                auto apps = db.get_all<Application>(sqlite_orm::where(sqlite_orm::c(&Application::id) == app_id && sqlite_orm::c(&Application::user_id) == user_id));
                                if (!apps.empty()) {
                                    db.remove<Application>(app_id);
                                }
                            }
                            std::string res = "HTTP/1.1 200 OK\r\nContent-Length: 0\r\n\r\n";
                            api::record_raw_response(200, 0);
                            api::send_response(new_socket, res);
                        } catch(...) {
                            api::send_response(new_socket, error_response(400, "Bad Request", "Requisição inválida"));
                        }
                    }
                }
            } else if (routes::handle_api(db, new_socket, method, path, body, auth_token, client_ip, user_agent, req.header("content-type"), req.header("stripe-signature"), req.header("origin"), req.header("referer"), req.header("accept"))) {
                // handled by the API router
            } else if (growth::marketing_path(path) && method == "GET" && !growth::host_serves_own_site(db, host_hdr, engine_dir)) {
                // Public marketing pages (openspec: add-segment-seo-pages): built into output/.marketing, served as files.
                std::string dir = growth::marketing_dir();
                std::string rel = path;
                if (!rel.empty() && rel.back() == '/') rel += "index.html";
                else if (rel.find('.') == std::string::npos) rel += "/index.html";
                if (dir.empty()) {
                    api::send_response(new_socket, not_found_response());
                } else {
                    if (!std::filesystem::is_directory(dir)) {
                        jobs::Db conn;
                        if (conn) growth::rebuild_marketing(conn.db);
                    }
                    serve_static_file(new_socket, api::safe_join(dir, rel), req.header("accept-encoding"), req.header("if-none-match"));
                }
            } else if (path == "/privacy") {
                serve_static_file(new_socket, admin_dir + "/privacy.html");
            } else if (path == "/abuse/report" && method == "GET") {
                // Public report form (openspec: add-compliance-and-abuse, 5.2). The POST is handled by the API.
                serve_static_file(new_socket, admin_dir + "/report.html");
            } else if (path == "/report.js" && method == "GET") {
                serve_static_file(new_socket, admin_dir + "/report.js");
            } else if (path.rfind("/site-preview/", 0) == 0) {
                // Unsaved content preview (task 2.1): the token is the capability, and it expires.
                std::string rest = path.substr(14);
                size_t slash = rest.find('/');
                std::string token = (slash == std::string::npos) ? rest : rest.substr(0, slash);
                std::string sub = (slash == std::string::npos) ? "/index.html" : rest.substr(slash);
                std::string dir = routes::live_preview_dir(token);
                if (dir.empty()) {
                    serve_static_file(new_socket, "");
                } else {
                    serve_static_file(new_socket, api::safe_join(dir + "/site", sub));
                }
            } else if (path.rfind("/site/", 0) == 0) {
                // Serve a generated user site by path (/site/<domain>/<rest>) so
                // it can be embedded in the dashboard iframe without Host tricks.
                std::string rest = path.substr(6);
                size_t slash = rest.find('/');
                std::string domain = (slash == std::string::npos) ? rest : rest.substr(0, slash);
                std::string sub = (slash == std::string::npos) ? "/index.html" : rest.substr(slash);
                if (engine_dir.empty() || !api::valid_domain(domain)) {
                    api::send_response(new_socket, not_found_response());
                } else {
                    api::set_request_is_site(true);
                    std::string resolved = api::safe_join(engine_dir + "/output", domain + sub);
                    if (site_blocked(domain, sub)) {
                        serve_gone(new_socket);
                    } else {
                        serve_static_file(new_socket, resolved, req.header("accept-encoding"), req.header("if-none-match"));
                        track_view(method, domain, sub, req.header("referer"), user_agent, client_ip);
                    }
                }
            } else if (path.find("/admin") == 0) {
                // "/admin" and "/admin/" both open the panel (the guides use the trailing slash).
                if (path == "/admin" || path == "/admin/") path = "/admin/index.html";
                std::string rel_path = path.substr(6); // remove /admin
                serve_static_file(new_socket, api::safe_join(admin_dir, rel_path));
            } else {
                // Host was normalized above: no port, lower case, header name
                // matched case-insensitively by the parser.
                std::string host = host_hdr;

                if (path == "/") path = "/index.html";

                // Resolve a user-bound custom domain to its site's generated output.
                // A bound domain is served only when it is verified, or is a legacy
                // binding still inside its grace period (task 1.6). Anything else gets
                // the same neutral 404 as an unknown host.
                std::string serve_domain = host;
                if (!host.empty()) {
                    auto bindings = db.get_all<CustomDomain>(
                        sqlite_orm::where(sqlite_orm::c(&CustomDomain::domain) == host));
                    if (!bindings.empty()) {
                        const CustomDomain& bound = bindings.front();
                        serve_domain = "";
                        if (domain_verify::servable(bound.verification_status, bound.grace_until,
                                                    api::now_epoch())) {
                            try {
                                serve_domain = db.get<UserSite>(bound.site_id).domain;
                            } catch (...) {
                            }
                        }
                    }
                }

                api::set_request_is_site(true);
                std::string base_dir = engine_dir.empty()
                    ? std::string("/tmp/superserver_deploy/current/ai-landing-engine/output")
                    : engine_dir + "/output";
                std::string resolved = serve_domain.empty()
                    ? std::string("")
                    : api::safe_join(base_dir, serve_domain + path);
                if (site_blocked(host, path) || site_blocked(serve_domain, path)) {
                    serve_gone(new_socket);
                } else {
                    serve_static_file(new_socket, resolved, req.header("accept-encoding"), req.header("if-none-match"));
                    track_view(method, serve_domain, path, req.header("referer"), user_agent, client_ip);
                }
            }

            long latency_ms = std::chrono::duration_cast<std::chrono::milliseconds>(
                                  std::chrono::steady_clock::now() - req_start).count();
            api::log_access(method, path, host_hdr, latency_ms);
            api::metrics_record(api::last_response().status);
            api::metrics_observe(host_hdr, api::last_response().status, latency_ms);
        }
        
        close(new_socket);
        } catch (const std::exception& e) {
            std::cerr << "request failed: " << e.what() << std::endl;
            api::error(new_socket, 500, "internal error");
            close(new_socket);
        }
    }
}


int main() {
    // A child process that exits before reading its stdin must not kill the server with SIGPIPE.
    signal(SIGPIPE, SIG_IGN);
    load_dotenv("../../.env");

    // WAL lets readers and writers in different processes (master, workers, runners) overlap
    // instead of failing with 'database is locked'. The mode persists in the database file.
    if (jobs::Db wal = jobs::Db()) {
        sqlite3_exec(wal.db, "PRAGMA journal_mode=WAL", nullptr, nullptr, nullptr);
    }
    // Task 1.2: Establish initial SQLite connection
    auto db = init_db();
    db.sync_schema();
    
    // Task 2.1: Run migrations
    std::string mig_dir = api::migrations_dir();
    if (!mig_dir.empty()) run_migrations(db, mig_dir);
    else std::cerr << "Warning: migrations directory not found" << std::endl;

    // Task 2.4: Run seeds
    std::string seed_dir = api::seeds_dir();
    if (!seed_dir.empty()) run_seeds(db, seed_dir);
    else std::cerr << "Warning: seeds directory not found" << std::endl;

    // LGPD retention: purge expired single-use password reset tokens.
    routes::run_retention(db);

    // Domain verification grace period for bindings that predate it (task 1.6).
    routes::start_legacy_grace(db);
    routes::migrate_platform_domains(db);
    
    // Task 3.2: Implement super user seeding logic.
    // Task 6.2: credentials come only from the environment and there is no
    // default password. Missing or weak values fail closed: no admin is created.
    const char* admin_user = getenv("ADMIN_USERNAME");
    const char* admin_pass = getenv("ADMIN_PASSWORD");
    if (!admin_user || !admin_pass || !api::valid_username(admin_user) || !api::valid_password(admin_pass)) {
        std::cerr << "super user not seeded: set ADMIN_USERNAME (3-32 chars) and ADMIN_PASSWORD (at least 8 chars)"
                  << std::endl;
    } else {
        // Ensure 'admin' role exists
        auto roles = db.get_all<Role>(sqlite_orm::where(sqlite_orm::c(&Role::name) == "admin"));
        int admin_role_id = -1;
        if (roles.empty()) {
            admin_role_id = db.insert(Role{-1, "admin"});
        } else {
            admin_role_id = roles.front().id;
        }

        auto users = db.get_all<User>(sqlite_orm::where(sqlite_orm::c(&User::username) == std::string(admin_user)));
        if (users.empty()) {
            std::cout << "Seeding super user: " << admin_user << std::endl;
            std::string admin_salt = api::random_salt();
            User u{-1, admin_user, hash_password(admin_pass, admin_salt), admin_salt, admin_role_id, "",
                   api::now_string()};
            db.insert(u);
        } else {
            // Optional: update password if it changed?
        }
    }

    std::cout << "SQLite database connection established, schema synced, migrations and seeds run." << std::endl;

    int server_fd;
    struct sockaddr_in address;

    if ((server_fd = socket(AF_INET, SOCK_STREAM, 0)) == 0) {
        perror("socket failed");
        exit(EXIT_FAILURE);
    }

    int opt = 1;
    if (setsockopt(server_fd, SOL_SOCKET, SO_REUSEADDR | SO_REUSEPORT, &opt, sizeof(opt))) {
        perror("setsockopt");
        exit(EXIT_FAILURE);
    }

    // Allow the port to be overridden (useful for tests / multiple instances).
    int listen_port = PORT;
    if (const char* env_port = getenv("EDGE_PORT")) {
        int parsed = atoi(env_port);
        if (parsed > 0 && parsed < 65536) listen_port = parsed;
    }

    // Allow bind address to be configured (default 0.0.0.0 for transition; use
    // 127.0.0.1 behind TLS terminator). Task 5.1 (ops-foundation).
    std::string bind_addr = "0.0.0.0";
    if (const char* env_bind = getenv("EDGE_BIND")) {
        if (env_bind && env_bind[0] != '\0') {
            bind_addr = env_bind;
        }
    }

    address.sin_family = AF_INET;
    if (bind_addr == "127.0.0.1" || bind_addr == "localhost") {
        address.sin_addr.s_addr = inet_addr("127.0.0.1");
    } else {
        address.sin_addr.s_addr = INADDR_ANY;
    }
    address.sin_port = htons(listen_port);

    if (bind(server_fd, (struct sockaddr *)&address, sizeof(address)) < 0) {
        perror("bind failed");
        exit(EXIT_FAILURE);
    }

    if (listen(server_fd, 1024) < 0) {
        perror("listen");
        exit(EXIT_FAILURE);
    }

    // Workers wait with poll() and then accept(). The listening socket is shared, so another worker may take the
    // connection first; a blocking accept() would then hold this worker (and a drain) until the next connection.
    fcntl(server_fd, F_SETFL, fcntl(server_fd, F_GETFL, 0) | O_NONBLOCK);

    std::cout << "Master listening on port " << listen_port << std::endl;

    // Shared metrics segment (Task 2.4): allocated before the fork so the
    // workers inherit the same mapping and increment the same counters.
    api::MetricsShared* metrics = api::metrics_create();
    // Daily visitor salt for analytics (openspec: add-growth-features, 2.2). Shared by every worker.
    analytics::g_salt = analytics::salt_create();
    analytics::rotate_salt_if_needed(analytics::g_salt);
    api::metrics_bind(metrics);
    // Global rate-limit table, shared by all workers (productionize-runtime-p1, 3.1).
    api::rate_limit_bind(api::rate_limit_create());
    // Backends (openspec: plan-scale-out, 5.1). Only the embedded database is implemented; asking for another one
    // stops the start instead of silently running on SQLite.
    {
        const char* backend = getenv("METADATA_BACKEND");
        if (backend && *backend && std::string(backend) != "sqlite") {
            std::cerr << "METADATA_BACKEND=" << backend << " is not implemented: only sqlite is supported (see docs/cluster.md)" << std::endl;
            return EXIT_FAILURE;
        }
        const char* limiter = getenv("RATE_LIMIT_BACKEND");
        if (limiter && std::string(limiter) == "db") {
            // Nodes that share this database share the limit. Each process opens its own connection on first use.
            api::rate_limit_hook() = [](const std::string& key, double capacity, double window) -> int {
                jobs::Db& conn = jobs::process_connection();
                return conn ? locks::rate_allow(conn.db, key, capacity, window) : -1;
            };
            std::cout << "Rate limit is shared through the database (RATE_LIMIT_BACKEND=db)" << std::endl;
        } else if (limiter && *limiter && std::string(limiter) != "local") {
            std::cerr << "RATE_LIMIT_BACKEND must be local or db" << std::endl;
            return EXIT_FAILURE;
        }
    }
    // CRM (openspec: add-crm-module): needs a valid master key; without one only the CRM stays off.
    if (api::env_flag("CRM_ENABLED", true)) {
        if (!crm::master().ok) std::cerr << "CRM is off: " << crm::master().error << std::endl;
        else if (!crm::ensure_data_dir()) std::cerr << "CRM is off: cannot create the data directory " << crm::data_dir() << std::endl;
        else std::cout << "CRM is on (master key version " << crm::master().cur_ver << ")" << std::endl;
    }

    pid_t worker_pids[NUM_WORKERS];
    // Generation runners (productionize-runtime-p1, 4.3): supervised like the workers, so a
    // crashed runner is replaced. Their number is the concurrency limit of the job queue.
    const int max_runners = 8;
    pid_t runner_pids[max_runners] = {};
    // At least one runner always exists: it sends lead notices and runs lead retention (see routes::lead_worker_tick),
    // even when ASYNC_GENERATION is off.
    int runner_count = api::env_flag("ASYNC_GENERATION", true) ? static_cast<int>(std::min<long>(jobs::runner_count(), max_runners)) : 0;
    runner_count = std::max(runner_count, 1);
    for (int i = 0; i < runner_count; ++i) {
        pid_t pid = fork();
        if (pid == 0) {
            jobs::runner_loop(routes::lead_worker_tick);
            exit(0);
        }
        runner_pids[i] = pid;
    }
    for (int i = 0; i < NUM_WORKERS; ++i) {
        pid_t pid = fork();
        if (pid == 0) {
            worker_process(server_fd, i);
            exit(0);
        }
        worker_pids[i] = pid;
    }

    // Rotates the analytics salt when the UTC day changes. Only writes shared memory; never forks.
    std::thread([]() {
        while (true) {
            std::this_thread::sleep_for(std::chrono::seconds(analytics::salt_check_seconds()));
            analytics::rotate_salt_if_needed(analytics::g_salt);
        }
    }).detach();

    // Periodic ownership re-check of verified domains (task 1.5). It runs in a
    // thread of the master, started after the fork so workers do not inherit it.
    // Each pass opens its own storage handle and resolver state.
    std::thread([]() {
        // One storage handle for the life of this thread. Reopening it on every pass makes SQLite
        // checkpoint the WAL each time, and that competes with the workers and runners for the lock.
        std::optional<decltype(init_db())> recheck_db;
        while (true) {
            long interval = domain_verify::recheck_interval_seconds();
            // Up to 10% jitter so restarts do not align every deployment's checks.
            long jitter = static_cast<long>(std::chrono::steady_clock::now().time_since_epoch().count() %
                                            (interval / 10 + 1));
            std::this_thread::sleep_for(std::chrono::seconds(interval + jitter));
            try {
                if (!recheck_db) recheck_db.emplace(init_db());
                int checked = routes::recheck_verified_domains(*recheck_db);
                std::cout << "domain re-check: " << checked << " verified domain(s) checked" << std::endl;
            } catch (const std::exception& e) {
                std::cerr << "domain re-check failed: " << e.what() << std::endl;
            }
        }
    }).detach();

    // Stripe reconciliation (openspec: add-stripe-subscriptions, 2.5): once a day, only when STRIPE_ENABLED=true.
    std::thread([]() {
        while (true) {
            std::this_thread::sleep_for(std::chrono::hours(24));
            try {
                jobs::Db conn;
                if (!conn || !stripe::enabled()) continue;
                int n = stripe::reconcile_all(conn.db);
                std::cout << "stripe reconciliation: " << n << " subscription(s) refreshed" << std::endl;
            } catch (const std::exception& e) {
                std::cerr << "stripe reconciliation failed: " << e.what() << std::endl;
            }
        }
    }).detach();

    // Monthly site reports (openspec: add-monthly-site-report): checked every 6 hours; one report per site and
    // month is guaranteed by report_sends, so running often is harmless.
    std::thread([]() {
        while (true) {
            std::this_thread::sleep_for(std::chrono::hours(6));
            try {
                jobs::Db conn;
                if (!conn || !reports::enabled()) continue;
                reports::RunCounts c = reports::run_monthly(conn.db, api::now_epoch());
                if (c.sent || c.failed) std::cout << "site reports: " << c.sent << " sent, " << c.failed << " failed" << std::endl;
            } catch (const std::exception& e) {
                std::cerr << "site reports failed: " << e.what() << std::endl;
            }
        }
    }).detach();

    // Retention (openspec: add-compliance-and-abuse, group 4): once a day. Purges only when
    // RETENTION_MODE=enforce; the default report mode changes nothing.
    std::thread([]() {
        while (true) {
            std::this_thread::sleep_for(std::chrono::hours(24));
            try {
                jobs::Db conn;
                if (!conn) continue;
                abuse::RetentionCounts counts = abuse::retention_apply(conn.db);
                std::cout << "retention: " << counts.cases << " case(s), " << counts.notifications
                          << " notification(s) " << (abuse::retention_enforced() ? "purged" : "eligible (report mode)")
                          << std::endl;
            } catch (const std::exception& e) {
                std::cerr << "retention failed: " << e.what() << std::endl;
            }
        }
    }).detach();

    // Drain (openspec: plan-scale-out, 4.4). The handler is installed here, after the first workers and runners were
    // forked, so they keep their own dispositions.
    struct sigaction stop;
    stop.sa_flags = 0;  // no SA_RESTART: waitpid must return so the loop below sees the flag
    stop.sa_handler = [](int) { g_master_stop = 1; api::draining_flag() = 1; };
    sigemptyset(&stop.sa_mask);
    sigaction(SIGTERM, &stop, NULL);
    sigaction(SIGINT, &stop, NULL);

    while (true) {
        if (g_master_stop) {
            std::cout << "Draining: " << NUM_WORKERS << " worker(s) finish their requests and exit" << std::endl;
            for (int i = 0; i < NUM_WORKERS; ++i) if (worker_pids[i] > 0) kill(worker_pids[i], SIGTERM);
            for (int r = 0; r < runner_count; ++r) if (runner_pids[r] > 0) kill(runner_pids[r], SIGTERM);
            time_t deadline = time(nullptr) + drain_grace_seconds() + drain_timeout_seconds();
            int status2;
            while (time(nullptr) < deadline) {
                pid_t gone = waitpid(-1, &status2, WNOHANG);
                if (gone < 0 && errno == ECHILD) break;  // everyone has left
                if (gone == 0) usleep(100000);
            }
            for (int i = 0; i < NUM_WORKERS; ++i) if (worker_pids[i] > 0) kill(worker_pids[i], SIGKILL);
            for (int r = 0; r < runner_count; ++r) if (runner_pids[r] > 0) kill(runner_pids[r], SIGKILL);
            return 0;
        }
        int status;
        // Not a blocking wait: a SIGTERM can be delivered to one of the master's other threads, and then waitpid would
        // not return. Polling lets the loop see the drain flag within a tenth of a second whichever thread got it.
        pid_t wpid = waitpid(-1, &status, WNOHANG);
        if (g_master_stop) continue;
        if (wpid <= 0) { usleep(100000); continue; }
        if (wpid > 0) {
            for (int r = 0; r < runner_count; ++r) {
                if (runner_pids[r] != wpid) continue;
                std::cerr << "Runner " << wpid << " exited. Spawning a replacement." << std::endl;
                pid_t replacement = fork();
                if (replacement == 0) {
                    signal(SIGTERM, SIG_DFL);  // the master's drain handler is not the runner's
                    signal(SIGINT, SIG_DFL);
                    jobs::runner_loop(routes::lead_worker_tick);
                    exit(0);
                }
                runner_pids[r] = replacement;
                wpid = 0;
                break;
            }
        }
        if (wpid > 0) {
            std::cerr << "Worker " << wpid << " crashed/exited";
            if (WIFSIGNALED(status)) std::cerr << " (signal " << WTERMSIG(status) << ")";
            else if (WIFEXITED(status)) std::cerr << " (exit code " << WEXITSTATUS(status) << ")";
            std::cerr << ". Spawning new worker..." << std::endl;
            int slot = 0;
            for (int i = 0; i < NUM_WORKERS; ++i) {
                if (worker_pids[i] == wpid) { slot = i; break; }
            }
            api::metrics_set_worker(slot, 0);
            __atomic_add_fetch(&metrics->worker_restarts, 1ULL, __ATOMIC_RELAXED);
            pid_t pid = fork();
            if (pid == 0) {
                worker_process(server_fd, slot);
                exit(0);
            }
            worker_pids[slot] = pid;
        }
    }

    return 0;
}
