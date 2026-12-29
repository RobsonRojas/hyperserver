#pragma once
//
// Small helpers shared by the HTTP routes: response encoding, path
// resolution, tokens, time and running the Python engine CLI.
//
#include <algorithm>
#include <cctype>
#include <array>
#include <cerrno>
#include <chrono>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <ctime>
#include <filesystem>
#include <fcntl.h>
#include <functional>
#include <csignal>
#include <sys/statvfs.h>
#include <fstream>
#include <limits.h>
#include <map>
#include <mutex>
#include <poll.h>
#include <random>
#include <signal.h>
#include <stdexcept>
#include <string>
#include <sys/mman.h>
#include <sys/random.h>
#include <sys/socket.h>
#include <sys/types.h>
#include <sys/wait.h>
#include <pthread.h>
#include <chrono>
#include <cmath>

#include "core/rate_table.h"
#include "core/metrics.h"
#include <unistd.h>
#include <vector>

#include "core/paths.h"

#include "../vendor/nlohmann/json.hpp"

namespace api {

using json = nlohmann::json;

// --------------------------------------------------------------------------- //
// Response state (access logging)
//
// State of the response just sent to the current client. Workers are
// single-threaded processes, so a plain global is safe.
// --------------------------------------------------------------------------- //
struct ResponseState {
    int status = 0;
    size_t bytes = 0;
};

inline ResponseState& last_response() {
    static ResponseState s;
    return s;
}

// Records the status/body size of a response sent through the raw send()
// paths (static files, /healthz, /metrics, legacy routes). Responses sent via
// send_raw()/send_json()/error() are recorded automatically.
inline void record_raw_response(int status, size_t body_bytes) {
    last_response().status = status;
    last_response().bytes = body_bytes;
}

inline void reset_response() {
    last_response().status = 0;
    last_response().bytes = 0;
}

// --------------------------------------------------------------------------- //
// HTTP responses
// --------------------------------------------------------------------------- //
// Boolean environment flag: "1/true/yes/on" and "0/false/no/off" (any case).
// Anything else, or an unset variable, yields `default_value`.
inline bool env_flag(const char* name, bool default_value) {
    const char* v = std::getenv(name);
    if (!v || !*v) return default_value;
    std::string s;
    for (const char* p = v; *p; ++p) s += static_cast<char>(std::tolower(static_cast<unsigned char>(*p)));
    if (s == "1" || s == "true" || s == "yes" || s == "on") return true;
    if (s == "0" || s == "false" || s == "no" || s == "off") return false;
    return default_value;
}

// Whether the request currently being answered arrived over HTTPS. Each worker
// handles one request at a time, so a process-wide flag is set per request.
inline bool& request_is_https() {
    static bool https = false;
    return https;
}
inline void set_request_is_https(bool value) { request_is_https() = value; }

// Idempotency-Key header of the request being answered (productionize-runtime-p1, 4.2).
inline std::string& request_idempotency_key() {
    static std::string key;
    return key;
}
inline void set_request_idempotency_key(const std::string& key) { request_idempotency_key() = key; }

// Query string of the current request (the router sees the path without it). Set per request by the worker.
inline std::string& request_query() {
    static std::string q;
    return q;
}
inline void set_request_query(const std::string& target) {
    size_t i = target.find('?');
    request_query() = i == std::string::npos ? "" : target.substr(i + 1);
}
inline std::string query_param(const std::string& name) {
    const std::string& q = request_query();
    size_t pos = 0;
    while (pos <= q.size()) {
        size_t amp = q.find('&', pos);
        std::string part = q.substr(pos, amp == std::string::npos ? std::string::npos : amp - pos);
        size_t eq = part.find('=');
        if (part.substr(0, eq) == name) {
            std::string v = eq == std::string::npos ? "" : part.substr(eq + 1), out;
            for (size_t i = 0; i < v.size(); ++i) {
                if (v[i] == '+') out += ' ';
                else if (v[i] == '%' && i + 2 < v.size() + 0 && std::isxdigit(static_cast<unsigned char>(v[i + 1])) &&
                         std::isxdigit(static_cast<unsigned char>(v[i + 2]))) {
                    out += static_cast<char>(std::stoi(v.substr(i + 1, 2), nullptr, 16));
                    i += 2;
                } else out += v[i];
            }
            return out;
        }
        if (amp == std::string::npos) break;
        pos = amp + 1;
    }
    return "";
}

// Whether the request being answered is for the admin panel (/admin). The panel
// loads its libraries from a CDN and compiles templates at runtime, so it gets a
// wider CSP than the rest of the edge; see security_header_lines.
inline bool& request_is_panel() {
    static bool panel = false;
    return panel;
}
inline void set_request_is_panel(bool value) { request_is_panel() = value; }

// Whether the response is a generated site page (by path or by custom domain). Only those may load the tracking
// origins the owner enabled; the API and every other response keep the strict policy.
inline bool& request_is_site() {
    static bool site = false;
    return site;
}
inline void set_request_is_site(bool value) { request_is_site() = value; }

// True when the request reached us over HTTPS. TLS_TERMINATED=true declares
// that a TLS terminator sits in front of us. X-Forwarded-Proto is honoured only
// when the edge listens on loopback, which means only a local terminator can
// reach it and set that header.
inline bool forwarded_proto_is_https(const std::string& raw_request) {
    if (env_flag("TLS_TERMINATED", false)) return true;
    const char* bind = std::getenv("EDGE_BIND");
    bool loopback = bind && (std::strcmp(bind, "127.0.0.1") == 0 || std::strcmp(bind, "localhost") == 0);
    if (!loopback) return false;
    std::string lower;
    lower.reserve(raw_request.size());
    for (char c : raw_request) lower += static_cast<char>(std::tolower(static_cast<unsigned char>(c)));
    size_t pos = lower.find("\nx-forwarded-proto:");
    if (pos == std::string::npos) return false;
    size_t start = pos + 19;
    size_t end = lower.find('\n', start);
    std::string value = lower.substr(start, end == std::string::npos ? std::string::npos : end - start);
    while (!value.empty() && (value.back() == '\r' || value.back() == ' ' || value.back() == '\t')) value.pop_back();
    while (!value.empty() && (value.front() == ' ' || value.front() == '\t')) value.erase(value.begin());
    return value == "https";
}

// Security headers applied to every response (add-harden-edge-security-p0,
// tasks 3.1–3.4). SECURITY_HEADERS_ENABLED=false turns them all off. CSP_ENFORCE
// selects enforcing CSP; by default it is sent as Report-Only during rollout.
// HSTS is sent only over HTTPS and never with `preload`.
inline std::string security_header_lines() {
    if (!env_flag("SECURITY_HEADERS_ENABLED", true)) return "";
    // Generated sites and the API: no external origins at all.
    // With TRACKING_ENABLED (the default) the site policy also allows the Tag Manager and Meta Pixel origins, which the
    // consent loader contacts only after the visitor accepts. The policy is per platform, not per site: the
    // headers are written before the site is known. TRACKING_ENABLED=false keeps the strict policy.
    // The site policy also allows Clicksign's embedded signing widget (script from its CDN, frame from its app hosts): the
    // e-signature button loads it only on a site whose owner chose Clicksign (openspec: add-e-signature-providers). D4Sign's signing
    // page is a frame of secure.d4sign.com.br / sandbox.d4sign.com.br, allowed the same way (no script of theirs is loaded).
    static const std::string strict_csp =
        "default-src 'self'; script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline'; "
        "img-src 'self' data:; object-src 'none'; base-uri 'self'; form-action 'self'; frame-ancestors 'self'";
    static const std::string csp = env_flag("TRACKING_ENABLED", true)
        ? std::string("default-src 'self'; script-src 'self' 'unsafe-inline' https://www.googletagmanager.com https://connect.facebook.net https://cdn-public-library.clicksign.com; "
                      "style-src 'self' 'unsafe-inline'; img-src 'self' data: https://www.google-analytics.com https://www.googletagmanager.com https://www.facebook.com; "
                      "connect-src 'self' https://www.google-analytics.com https://region1.google-analytics.com https://www.facebook.com https://connect.facebook.net; "
                      "frame-src https://www.googletagmanager.com https://app.clicksign.com https://sandbox.clicksign.com https://secure.d4sign.com.br https://sandbox.d4sign.com.br; object-src 'none'; base-uri 'self'; form-action 'self'; frame-ancestors 'self'")
        : std::string("default-src 'self'; script-src 'self' 'unsafe-inline' https://cdn-public-library.clicksign.com; style-src 'self' 'unsafe-inline'; "
                      "img-src 'self' data:; frame-src https://app.clicksign.com https://sandbox.clicksign.com https://secure.d4sign.com.br https://sandbox.d4sign.com.br; object-src 'none'; base-uri 'self'; form-action 'self'; "
                      "frame-ancestors 'self'");
    // Admin panel: Vue (global build, runtime template compilation, hence 'unsafe-eval') and the built Tailwind CSS,
    // both served from its own origin (admin-panel/vendor, see admin-panel/build/build.sh). No third-party host.
    static const char* csp_panel =
        "default-src 'self'; script-src 'self' 'unsafe-inline' 'unsafe-eval'; "
        "style-src 'self' 'unsafe-inline'; "
        "img-src 'self' data:; connect-src 'self'; object-src 'none'; base-uri 'self'; "
        "form-action 'self'; frame-ancestors 'self'";
    std::string out =
        "X-Content-Type-Options: nosniff\r\n"
        "X-Frame-Options: SAMEORIGIN\r\n"
        "Referrer-Policy: strict-origin-when-cross-origin\r\n"
        "Permissions-Policy: camera=(), microphone=(), geolocation=()\r\n";
    out += env_flag("CSP_ENFORCE", false) ? "Content-Security-Policy: " : "Content-Security-Policy-Report-Only: ";
    out += request_is_panel() ? std::string(csp_panel) : (request_is_site() ? csp : strict_csp);
    out += "; report-uri /api/csp-report";
    out += "\r\n";
    if (request_is_https()) out += "Strict-Transport-Security: max-age=15552000\r\n";
    return out;
}

// Single write path for every HTTP response. Inserts the security headers after
// the status line, so it works for CRLF and LF responses alike.
inline void send_response(int fd, const std::string& response) {
    std::string out = response;
    std::string lines = security_header_lines();
    if (!lines.empty()) {
        size_t status_end = out.find('\n');
        if (status_end != std::string::npos) out.insert(status_end + 1, lines);
    }
    send(fd, out.data(), out.size(), 0);
}

inline void send_raw(int fd, const std::string& status, const std::string& body,
                     const std::string& content_type = "application/json") {
    std::string res = "HTTP/1.1 " + status + "\r\nContent-Type: " + content_type +
                      "\r\nContent-Length: " + std::to_string(body.size()) +
                      "\r\nConnection: close\r\n\r\n" + body;
    record_raw_response(status.empty() ? 0 : std::atoi(status.c_str()), body.size());
    send_response(fd, res);
}

inline void send_json(int fd, const std::string& status, const json& body) {
    send_raw(fd, status, body.dump());
}

inline void ok_json(int fd, const json& body) { send_json(fd, "200 OK", body); }

inline void error(int fd, int code, const std::string& message) {
    std::string status;
    switch (code) {
        case 400: status = "400 Bad Request"; break;
        case 401: status = "401 Unauthorized"; break;
        case 403: status = "403 Forbidden"; break;
        case 404: status = "404 Not Found"; break;
        case 408: status = "408 Request Timeout"; break;
        case 409: status = "409 Conflict"; break;
        case 410: status = "410 Gone"; break;
        case 413: status = "413 Payload Too Large"; break;
        case 415: status = "415 Unsupported Media Type"; break;
        case 422: status = "422 Unprocessable Entity"; break;
        case 429: status = "429 Too Many Requests"; break;
        case 431: status = "431 Request Header Fields Too Large"; break;
        case 500: status = "500 Internal Server Error"; break;
        case 502: status = "502 Bad Gateway"; break;
        case 503: status = "503 Service Unavailable"; break;
        case 504: status = "504 Gateway Timeout"; break;
        default: status = "500 Internal Server Error"; break;
    }
    send_json(fd, status, json{{"error", message}});
}

// --------------------------------------------------------------------------- //
// Path resolution
//
// The binary can be launched from the repository (edge-host/) or from a
// deployment root (current/edge-host/). Resolve sibling resource directories
// relative to the executable first, then fall back to the working directory.
// --------------------------------------------------------------------------- //
inline std::string exe_dir() {
    char buf[PATH_MAX];
    ssize_t n = readlink("/proc/self/exe", buf, sizeof(buf) - 1);
    if (n <= 0) return ".";
    buf[n] = '\0';
    std::filesystem::path p(buf);
    return p.parent_path().string();
}

inline std::string first_existing_dir(const std::vector<std::string>& candidates) {
    for (const auto& c : candidates) {
        if (c.empty()) continue;
        std::error_code ec;
        if (std::filesystem::is_directory(c, ec)) return c;
    }
    return "";
}

inline std::string engine_dir() {
    std::string exe = exe_dir();
    return first_existing_dir({
        exe + "/../ai-landing-engine",
        exe + "/ai-landing-engine",
        "../ai-landing-engine",
        "ai-landing-engine",
    });
}

inline std::string admin_dir() {
    std::string exe = exe_dir();
    return first_existing_dir({
        exe + "/../admin-panel",
        exe + "/admin-panel",
        "../admin-panel",
        "admin-panel",
    });
}

inline std::string migrations_dir() {
    std::string exe = exe_dir();
    return first_existing_dir({
        exe + "/migrations",
        exe + "/../migrations",
        "../migrations",
        "migrations",
    });
}

inline std::string seeds_dir() {
    std::string exe = exe_dir();
    return first_existing_dir({
        exe + "/seeds",
        exe + "/../seeds",
        "../seeds",
        "seeds",
    });
}

inline std::string read_file(const std::string& path) {
    std::ifstream ifs(path);
    if (!ifs) return "";
    return std::string((std::istreambuf_iterator<char>(ifs)), std::istreambuf_iterator<char>());
}

// --------------------------------------------------------------------------- //
// Time & tokens
// --------------------------------------------------------------------------- //
inline long now_epoch() { return static_cast<long>(std::time(nullptr)); }

// UTC timestamp for a unix time, same format as now_string.
inline std::string format_epoch(long long epoch) {
    std::time_t t = static_cast<std::time_t>(epoch);
    std::tm tm{};
    gmtime_r(&t, &tm);
    char buf[32];
    std::strftime(buf, sizeof(buf), "%Y-%m-%d %H:%M:%S", &tm);
    return std::string(buf);
}

inline std::string now_string() {
    std::time_t t = std::time(nullptr);
    std::tm tm{};
    gmtime_r(&t, &tm);
    char buf[32];
    std::strftime(buf, sizeof(buf), "%Y-%m-%d %H:%M:%S", &tm);
    return std::string(buf);
}

inline std::string random_hex(int length) {
    static const char* hex = "0123456789abcdef";
    std::random_device rd;
    std::uniform_int_distribution<int> dist(0, 15);
    std::string out;
    out.reserve(length);
    for (int i = 0; i < length; ++i) out.push_back(hex[dist(rd)]);
    return out;
}

// `nbytes` cryptographically secure random bytes, hex-encoded (2n characters).
// Uses getrandom(2) and falls back to std::random_device only if the kernel
// call is unavailable, so salts and session tokens are unpredictable.
inline std::string random_bytes_hex(size_t nbytes) {
    std::string raw(nbytes, '\0');
    size_t filled = 0;
    while (filled < nbytes) {
        ssize_t got = getrandom(&raw[filled], nbytes - filled, 0);
        if (got < 0) {
            if (errno == EINTR) continue;
            break;
        }
        filled += static_cast<size_t>(got);
    }
    if (filled < nbytes) {
        std::random_device rd;
        std::uniform_int_distribution<int> dist(0, 255);
        for (size_t i = 0; i < nbytes; ++i) raw[i] = static_cast<char>(dist(rd));
    }
    static const char* hex = "0123456789abcdef";
    std::string out;
    out.reserve(nbytes * 2);
    for (unsigned char c : raw) {
        out.push_back(hex[c >> 4]);
        out.push_back(hex[c & 0x0f]);
    }
    return out;
}

// A fresh 128-bit per-account password salt, hex-encoded.
inline std::string random_salt() { return random_bytes_hex(16); }

// A 256-bit session token.
inline std::string random_token(const std::string& prefix = "") {
    return prefix + random_bytes_hex(32);
}

// --------------------------------------------------------------------------- //
// Configuration (environment with safe defaults)
// --------------------------------------------------------------------------- //
inline size_t env_size(const char* name, size_t fallback) {
    const char* v = std::getenv(name);
    if (!v || !*v) return fallback;
    char* end = nullptr;
    unsigned long long parsed = std::strtoull(v, &end, 10);
    if (end == v || parsed == 0) return fallback;
    return static_cast<size_t>(parsed);
}

inline std::string env_string(const char* name, const std::string& fallback) {
    const char* v = std::getenv(name);
    if (!v || !*v) return fallback;
    return std::string(v);
}

// Development mode: enables affordances that must never be on in production
// (for example returning a password-reset token in the HTTP response).
inline bool dev_mode() {
    const char* v = std::getenv("EDGE_DEV_MODE");
    return v && std::string(v) == "1";
}

inline std::string access_log_path() {
    return env_string("ACCESS_LOG_PATH", "");
}

inline size_t max_header_bytes() {
    return env_size("EDGE_MAX_HEADER_BYTES", 16u * 1024u);
}

inline size_t max_body_bytes() {
    return env_size("EDGE_MAX_BODY_BYTES", 8u * 1024u * 1024u);
}

// The page that signs its own document sends the Word file and the signer's attachments (ID photos) in one JSON body, which is
// larger than any other public request. Only that route gets the bigger limit (ESIGN_PAGE_MAX_BODY_BYTES, 32 MiB by default);
// every other route keeps EDGE_MAX_BODY_BYTES. `request` is what has been read so far: the decision needs only its first line.
inline size_t max_body_bytes_for(const std::string& request) {
    size_t eol = request.find("\r\n");
    if (eol == std::string::npos) return max_body_bytes();
    const std::string line = request.substr(0, eol);
    if (line.rfind("POST /api/esign/", 0) == 0 && (line.find("/document ") != std::string::npos || line.find("/read ") != std::string::npos) &&
        line.find("/webhook/") == std::string::npos)
        return std::max(max_body_bytes(), env_size("ESIGN_PAGE_MAX_BODY_BYTES", 32u * 1024u * 1024u));
    return max_body_bytes();
}

inline long read_timeout_seconds() {
    return static_cast<long>(env_size("EDGE_READ_TIMEOUT_SECONDS", 10));
}

// --------------------------------------------------------------------------- //
// Per-worker rate limiting (token bucket keyed by client IP + operation)
//
// Each request-handling process has its own bucket map; the server is forked
// into independent workers with no shared memory, so the effective limit is
// per worker. That is a deliberate, bounded approximation (see design).
// `EDGE_RATE_LIMIT_MAX` is the burst size and `EDGE_RATE_LIMIT_WINDOW_SECONDS`
// the refill period; a value of 0 disables limiting.
// --------------------------------------------------------------------------- //
struct RateBucket {
    double tokens;
    std::chrono::steady_clock::time_point last;
};

inline double rate_limit_max() {
    return static_cast<double>(env_size("EDGE_RATE_LIMIT_MAX", 30));
}

inline double rate_limit_window() {
    const char* v = std::getenv("EDGE_RATE_LIMIT_WINDOW_SECONDS");
    if (v && std::string(v) == "0") return 0.0;
    return static_cast<double>(env_size("EDGE_RATE_LIMIT_WINDOW_SECONDS", 60));
}

// Returns true when the operation is allowed, consuming one token.
// `scale` multiplies the burst size (and so the refill rate) for operations that are meant to run more
// often than the default, such as the automatic editor preview; the bucket is still keyed by `key`.
inline bool rate_limit_local_allow(const std::string& key, double scale = 1.0) {
    double capacity = rate_limit_max() * scale;
    double window = rate_limit_window();
    if (capacity <= 0.0 || window <= 0.0) return true; // disabled
    double refill = capacity / window;

    static std::mutex mtx;
    static std::map<std::string, RateBucket> buckets;
    std::lock_guard<std::mutex> lock(mtx);

    auto now = std::chrono::steady_clock::now();
    auto it = buckets.find(key);
    if (it == buckets.end()) {
        // Opportunistic cleanup so a flood of distinct keys cannot grow the
        // map without bound: drop buckets that have fully refilled.
        if (buckets.size() > 4096) {
            for (auto b = buckets.begin(); b != buckets.end();) {
                double elapsed = std::chrono::duration<double>(now - b->second.last).count();
                if (b->second.tokens + elapsed * refill >= capacity) b = buckets.erase(b);
                else ++b;
            }
        }
        buckets[key] = RateBucket{capacity - 1.0, now};
        return true;
    }
    double elapsed = std::chrono::duration<double>(now - it->second.last).count();
    it->second.tokens = std::min(capacity, it->second.tokens + elapsed * refill);
    it->second.last = now;
    if (it->second.tokens >= 1.0) {
        it->second.tokens -= 1.0;
        return true;
    }
    return false;
}

// --------------------------------------------------------------------------- //
// Static file confinement
//

// --------------------------------------------------------------------------- //
// Running the Python engine CLI
// --------------------------------------------------------------------------- //
// Runs a program directly, without a shell: `argv[0]` is looked up on PATH and
// every other element is passed as one literal argument, so user-controlled
// values can never inject additional commands. stdout and stderr are captured
// combined, up to `max_output` bytes. The child is killed after
// `timeout_seconds`. `rc` receives the exit status, or -1 when the program
// could not be started, timed out, was killed or exceeded the output limit.
// The command line is never returned to callers.
inline std::string run_process(const std::vector<std::string>& argv, int timeout_seconds, int& rc,
                               size_t max_output = 256 * 1024, const std::string& input = "") {
    rc = -1;
    if (argv.empty()) return "failed to start command";

    // Build the C argument vector before fork() so the child does no allocation.
    std::vector<char*> args;
    args.reserve(argv.size() + 1);
    for (const auto& a : argv) args.push_back(const_cast<char*>(a.c_str()));
    args.push_back(nullptr);

    int pipe_fd[2];
    if (pipe(pipe_fd) != 0) return "failed to start command";
    // stdin carries the payload, never argv: user text must not appear in the process table.
    int stdin_fd[2];
    if (pipe(stdin_fd) != 0) {
        close(pipe_fd[0]);
        close(pipe_fd[1]);
        return "failed to start command";
    }

    pid_t pid = fork();
    if (pid < 0) {
        close(pipe_fd[0]);
        close(pipe_fd[1]);
        return "failed to start command";
    }
    if (pid == 0) {
        // Child: wire stdout/stderr to the pipe, drop every other inherited
        // descriptor (listening and client sockets, sqlite handles), then exec.
        dup2(stdin_fd[0], STDIN_FILENO);
        dup2(pipe_fd[1], STDOUT_FILENO);
        dup2(pipe_fd[1], STDERR_FILENO);
        long open_max = sysconf(_SC_OPEN_MAX);
        int limit = static_cast<int>(open_max > 0 && open_max < 4096 ? open_max : 4096);
        for (int fd = STDERR_FILENO + 1; fd < limit; ++fd) close(fd);
        execvp(args[0], args.data());
        _exit(127);
    }

    close(pipe_fd[1]);
    close(stdin_fd[0]);
    // The child reads its whole input before producing output, so this write cannot
    // deadlock on the pipe buffer. A child that died gets EPIPE, not a signal (SIGPIPE is ignored).
    size_t written = 0;
    while (written < input.size()) {
        ssize_t n = write(stdin_fd[1], input.data() + written, input.size() - written);
        if (n < 0 && errno == EINTR) continue;
        if (n <= 0) break;
        written += static_cast<size_t>(n);
    }
    close(stdin_fd[1]);
    std::string out;
    std::array<char, 4096> buf{};
    bool timed_out = false;
    bool truncated = false;
    auto deadline = std::chrono::steady_clock::now() + std::chrono::seconds(timeout_seconds);
    while (true) {
        auto left = std::chrono::duration_cast<std::chrono::milliseconds>(
                        deadline - std::chrono::steady_clock::now()).count();
        if (left <= 0) {
            timed_out = true;
            break;
        }
        struct pollfd pfd{pipe_fd[0], POLLIN, 0};
        int ready = poll(&pfd, 1, static_cast<int>(left));
        if (ready < 0) {
            if (errno == EINTR) continue;
            break;
        }
        if (ready == 0) continue;
        ssize_t n = read(pipe_fd[0], buf.data(), buf.size());
        if (n < 0) {
            if (errno == EINTR) continue;
            break;
        }
        if (n == 0) break; // EOF: the child closed its end of the pipe
        out.append(buf.data(), static_cast<size_t>(n));
        if (out.size() > max_output) {
            truncated = true;
            break;
        }
    }
    close(pipe_fd[0]);

    if (timed_out || truncated) kill(pid, SIGKILL);
    int status = 0;
    while (waitpid(pid, &status, 0) < 0 && errno == EINTR) {
    }
    rc = (!timed_out && !truncated && WIFEXITED(status)) ? WEXITSTATUS(status) : -1;
    if (out.size() > max_output) out.resize(max_output);
    while (!out.empty() && (out.back() == '\n' || out.back() == '\r')) out.pop_back();
    return out;
}

// --------------------------------------------------------------------------- //
// Validation helpers
// --------------------------------------------------------------------------- //
inline bool valid_username(const std::string& s) {
    if (s.size() < 3 || s.size() > 32) return false;
    for (char c : s) {
        bool ok = (c >= 'a' && c <= 'z') || (c >= 'A' && c <= 'Z') ||
                  (c >= '0' && c <= '9') || c == '.' || c == '_' || c == '-';
        if (!ok) return false;
    }
    return true;
}

inline bool valid_email(const std::string& s) {
    if (s.empty()) return true; // email is optional
    if (s.size() > 254) return false;
    size_t at = s.find('@');
    if (at == std::string::npos || at == 0 || at + 1 >= s.size()) return false;
    if (s.find(' ') != std::string::npos) return false;
    std::string domain = s.substr(at + 1);
    return domain.find('.') != std::string::npos && domain.front() != '.' &&
           domain.back() != '.';
}

inline bool valid_password(const std::string& s) { return s.size() >= 8 && s.size() <= 200; }


inline bool valid_template_name(const std::string& s) {
    if (s.empty() || s.size() > 60) return false;
    for (char c : s) {
        bool ok = (c >= 'a' && c <= 'z') || (c >= '0' && c <= '9') ||
                  c == '-' || c == '_';
        if (!ok) return false;
    }
    return true;
}

// Turns a human site name into a DNS-safe label.
inline std::string slugify(const std::string& s) {
    std::string out;
    for (char c : s) {
        if ((c >= 'a' && c <= 'z') || (c >= '0' && c <= '9')) out.push_back(c);
        else if (c >= 'A' && c <= 'Z') out.push_back(static_cast<char>(c - 'A' + 'a'));
        else if (c == ' ' || c == '-' || c == '_' || c == '.') {
            if (!out.empty() && out.back() != '-') out.push_back('-');
        }
    }
    while (!out.empty() && out.back() == '-') out.pop_back();
    if (out.empty()) out = "site";
    if (out.size() > 40) out.resize(40);
    return out;
}

// --------------------------------------------------------------------------- //
// Access logging
//
// Each request is logged as one JSON line: ts, method, path, status, bytes,
// latency_ms and host. Credentials never appear: the query string is dropped
// by the caller, the Authorization header is not part of any field, and paths
// are length-capped. Records are appended with a single write() on an
// O_APPEND fd, so concurrent workers cannot interleave partial lines and
// logrotate can rename the file between requests without loss (the file is
// opened per write; no persistent fd, no signal needed).
// --------------------------------------------------------------------------- //
inline std::string json_escape(const std::string& s) {
    std::string out;
    out.reserve(s.size());
    for (char c : s) {
        if (c == '\\' || c == '"') {
            out += '\\';
            out += c;
        } else if (static_cast<unsigned char>(c) < 0x20) {
            out += ' ';
        } else {
            out += c;
        }
    }
    return out;
}

inline size_t access_log_max_record() {
    return env_size("ACCESS_LOG_MAX_RECORD_BYTES", 4096);
}

inline void log_access(const std::string& method, const std::string& path,
                       const std::string& host, long latency_ms) {
    std::string file = access_log_path();
    if (file.empty()) return;
    const ResponseState& r = last_response();
    if (r.status == 0) return; // no response was produced; nothing to log

    std::string m = method.empty() ? "-" : method;
    std::string p = path.empty() ? "-" : path;
    if (p.size() > 256) p = p.substr(0, 256);

    std::string line = "{\"ts\":" + std::to_string(now_epoch()) +
                       ",\"method\":\"" + json_escape(m) +
                       "\",\"path\":\"" + json_escape(p) +
                       "\",\"status\":" + std::to_string(r.status) +
                       ",\"bytes\":" + std::to_string(r.bytes) +
                       ",\"latency_ms\":" + std::to_string(latency_ms) +
                       ",\"host\":\"" + json_escape(host) + "\"}";

    size_t max_record = access_log_max_record();
    if (line.size() + 1 > max_record) {
        // Oversized record: keep every required field (method, path, status,
        // bytes, latency, host), tighten the path/host, and mark truncation.
        line = "{\"ts\":" + std::to_string(now_epoch()) +
               ",\"method\":\"" + json_escape(m.substr(0, 16)) +
               "\",\"path\":\"" + json_escape(p.substr(0, 64)) +
               "\",\"status\":" + std::to_string(r.status) +
               ",\"bytes\":" + std::to_string(r.bytes) +
               ",\"latency_ms\":" + std::to_string(latency_ms) +
               ",\"host\":\"" + json_escape(host.substr(0, 64)) +
               "\",\"truncated\":true}";
    }
    line += "\n";

    int fd = open(file.c_str(), O_WRONLY | O_APPEND | O_CREAT, 0644);
    if (fd < 0) return;
    ssize_t ignored = write(fd, line.c_str(), line.size());
    (void)ignored;
    close(fd);
}

// --------------------------------------------------------------------------- //
// Metrics (shared counters, master + workers)
//
// The master allocates one MAP_SHARED|MAP_ANONYMOUS segment before forking,
// so every worker increments the same counters (relaxed atomics — lost
// updates under extreme concurrency are acceptable for monitoring). Worker
// liveness is reported by pid slots: each worker stores its pid on start, the
// master updates the slot when it respawns a dead worker.
// --------------------------------------------------------------------------- //
constexpr int kMetricsWorkerSlots = 16;

// Per-host request counters. The table has a fixed number of slots; once it is full, new
// hosts are counted under the last slot, "_other", so label cardinality stays bounded.
inline constexpr int kMetricsHostSlots = 1025;  // 1024 hosts + "_other"
struct HostCounter {
    char host[64];
    unsigned long long total;
    unsigned long long status[5];  // 2xx, 3xx, 4xx, 5xx, other
};

struct MetricsShared {
    long start_epoch;
    unsigned long long total_requests;
    unsigned long long status_2xx;
    unsigned long long status_3xx;
    unsigned long long status_4xx;
    unsigned long long status_5xx;
    unsigned long long status_other;
    unsigned long long worker_restarts;
    pid_t workers[kMetricsWorkerSlots];
    unsigned long long latency[core::kLatencyBuckets];  // request latency histogram, fixed buckets
    unsigned long long latency_sum_ms;
    unsigned long long latency_count;
    pthread_mutex_t host_mtx;   // guards the host table (process-shared)
    HostCounter hosts[kMetricsHostSlots];
    unsigned long long flow[16];   // billing and growth flows, see Flow below
    long long last_reconcile_ts;   // last successful Stripe reconciliation (epoch)
    long long last_report_pass_ts; // last monthly report pass (epoch)
};

inline MetricsShared* metrics_create() {
    void* mem = mmap(nullptr, sizeof(MetricsShared), PROT_READ | PROT_WRITE,
                     MAP_SHARED | MAP_ANONYMOUS, -1, 0);
    if (mem == MAP_FAILED) return nullptr;
    auto* m = static_cast<MetricsShared*>(mem);
    std::memset(m, 0, sizeof(MetricsShared));
    m->start_epoch = now_epoch();
    pthread_mutexattr_t attr;
    pthread_mutexattr_init(&attr);
    pthread_mutexattr_setpshared(&attr, PTHREAD_PROCESS_SHARED);
    pthread_mutex_init(&m->host_mtx, &attr);
    pthread_mutexattr_destroy(&attr);
    return m;
}

inline MetricsShared* g_metrics = nullptr;

// Counters for billing and growth flows (openspec: add-billing-and-growth-observability). Outcome classes only:
// never an account, site or event identifier.
enum Flow { kWebhookApplied = 0, kWebhookDuplicate, kWebhookInvalid, kWebhookPending, kProviderOk, kProviderError,
            kReportsSent, kReportsFailed, kCspReports, kFlowCount };
inline void flow_add(int f) {
    if (g_metrics && f >= 0 && f < kFlowCount) __atomic_add_fetch(&g_metrics->flow[f], 1ULL, __ATOMIC_RELAXED);
}
inline void flow_stamp_reconcile() { if (g_metrics) __atomic_store_n(&g_metrics->last_reconcile_ts, static_cast<long long>(now_epoch()), __ATOMIC_RELAXED); }
inline void flow_stamp_report_pass() { if (g_metrics) __atomic_store_n(&g_metrics->last_report_pass_ts, static_cast<long long>(now_epoch()), __ATOMIC_RELAXED); }

inline void metrics_bind(MetricsShared* m) { g_metrics = m; }

inline void metrics_set_worker(int slot, pid_t pid) {
    if (!g_metrics || slot < 0 || slot >= kMetricsWorkerSlots) return;
    __atomic_store_n(&g_metrics->workers[slot], pid, __ATOMIC_RELAXED);
}

// Records one finished request: status class, latency histogram and the per-host counter.
// `host` is the lower-case Host header without port; invalid hosts are not counted per host.
inline void metrics_observe(const std::string& host, int status, long latency_ms) {
    if (!g_metrics) return;
    size_t bucket = core::latency_bucket(latency_ms < 0 ? 0 : latency_ms);
    __atomic_add_fetch(&g_metrics->latency[bucket], 1ULL, __ATOMIC_RELAXED);
    __atomic_add_fetch(&g_metrics->latency_sum_ms, static_cast<unsigned long long>(latency_ms < 0 ? 0 : latency_ms), __ATOMIC_RELAXED);
    __atomic_add_fetch(&g_metrics->latency_count, 1ULL, __ATOMIC_RELAXED);
    if (!core::metric_host_ok(host)) return;
    pthread_mutex_lock(&g_metrics->host_mtx);
    HostCounter* slot = nullptr;
    for (int i = 0; i < kMetricsHostSlots - 1 && !slot; ++i) {
        HostCounter& h = g_metrics->hosts[i];
        if (h.host[0] == '\0') {
            std::strncpy(h.host, host.c_str(), sizeof(h.host) - 1);
            slot = &h;
        } else if (host == h.host) {
            slot = &h;
        }
    }
    if (!slot) {
        slot = &g_metrics->hosts[kMetricsHostSlots - 1];
        if (slot->host[0] == '\0') std::strncpy(slot->host, "_other", sizeof(slot->host) - 1);
    }
    slot->total += 1;
    slot->status[core::status_class(status)] += 1;
    pthread_mutex_unlock(&g_metrics->host_mtx);
}

inline void metrics_record(int status) {
    if (!g_metrics || status <= 0) return;
    __atomic_add_fetch(&g_metrics->total_requests, 1ULL, __ATOMIC_RELAXED);
    if (status >= 200 && status < 300)
        __atomic_add_fetch(&g_metrics->status_2xx, 1ULL, __ATOMIC_RELAXED);
    else if (status >= 300 && status < 400)
        __atomic_add_fetch(&g_metrics->status_3xx, 1ULL, __ATOMIC_RELAXED);
    else if (status >= 400 && status < 500)
        __atomic_add_fetch(&g_metrics->status_4xx, 1ULL, __ATOMIC_RELAXED);
    else if (status >= 500)
        __atomic_add_fetch(&g_metrics->status_5xx, 1ULL, __ATOMIC_RELAXED);
    else
        __atomic_add_fetch(&g_metrics->status_other, 1ULL, __ATOMIC_RELAXED);
}

// Global rate limit (openspec: productionize-runtime-p1, 3.1-3.4). One table lives in
// shared memory, created by the master before the workers fork, so every worker draws
// from the same buckets and the limit no longer multiplies by the number of workers.
// RATE_LIMIT_GLOBAL=false falls back to the per-process buckets above (rollback path).
struct RateLimitShared {
    pthread_mutex_t mtx;
    core::RateTable<4096> table;
};

inline RateLimitShared* rate_limit_create() {
    void* mem = mmap(nullptr, sizeof(RateLimitShared), PROT_READ | PROT_WRITE,
                     MAP_SHARED | MAP_ANONYMOUS, -1, 0);
    if (mem == MAP_FAILED) return nullptr;
    auto* r = static_cast<RateLimitShared*>(mem);
    std::memset(r, 0, sizeof(RateLimitShared));
    pthread_mutexattr_t attr;
    pthread_mutexattr_init(&attr);
    pthread_mutexattr_setpshared(&attr, PTHREAD_PROCESS_SHARED);
    pthread_mutex_init(&r->mtx, &attr);
    pthread_mutexattr_destroy(&attr);
    return r;
}

inline RateLimitShared* g_rate_shared = nullptr;

inline void rate_limit_bind(RateLimitShared* r) { g_rate_shared = r; }

inline int64_t monotonic_ms() {
    return std::chrono::duration_cast<std::chrono::milliseconds>(
               std::chrono::steady_clock::now().time_since_epoch()).count();
}

// Shared limiter for several nodes (openspec: plan-scale-out, 4.3). Returns 1 allowed, 0 refused, -1 unavailable
// (then the limit falls back to this node's table). Installed by main when RATE_LIMIT_BACKEND=db.
inline std::function<int(const std::string&, double, double)>& rate_limit_hook() {
    static std::function<int(const std::string&, double, double)> hook;
    return hook;
}

// Set by the SIGTERM handler. A draining node answers /healthz with 503 so a balancer takes it out of rotation,
// finishes the request in hand and then exits (openspec: plan-scale-out, 4.4).
inline volatile std::sig_atomic_t& draining_flag() {
    static volatile std::sig_atomic_t flag = 0;
    return flag;
}

inline bool rate_limit_allow(const std::string& key, double scale = 1.0) {
    double capacity = rate_limit_max() * scale;
    double window = rate_limit_window();
    if (capacity <= 0.0 || window <= 0.0) return true; // disabled
    if (auto& hook = rate_limit_hook()) {
        int verdict = hook(key, capacity, window);
        if (verdict >= 0) return verdict == 1;
    }
    if (!g_rate_shared || !env_flag("RATE_LIMIT_GLOBAL", true)) return rate_limit_local_allow(key, scale);

    auto tokens = static_cast<int64_t>(capacity);
    // Refill rate in micro-tokens per second: capacity tokens every `window` seconds.
    auto refill = static_cast<int64_t>(std::llround(capacity * 1000000.0 / window));
    uint64_t hash = core::rate_key_hash(key.data(), key.size());
    pthread_mutex_lock(&g_rate_shared->mtx);
    bool allowed = core::rate_table_allow(g_rate_shared->table, hash, tokens, refill, monotonic_ms());
    pthread_mutex_unlock(&g_rate_shared->mtx);
    return allowed;
}

// Requests refused by the global limiter since start (telemetry, 3.4).
inline uint64_t rate_limit_rejections() {
    if (!g_rate_shared) return 0;
    pthread_mutex_lock(&g_rate_shared->mtx);
    uint64_t n = g_rate_shared->table.rejected;
    pthread_mutex_unlock(&g_rate_shared->mtx);
    return n;
}

inline std::string metrics_json() {
    json m = json::object();
    if (!g_metrics) {
        m["uptime_seconds"] = 0;
        m["total_requests"] = 0;
        m["status_by_class"] = json{{"2xx", 0}, {"3xx", 0}, {"4xx", 0}, {"5xx", 0}};
        m["workers_total"] = 0;
        m["workers_alive"] = 0;
        m["worker_restarts"] = 0;
        m["rate_limit_rejections"] = 0;
        return m.dump();
    }
    m["uptime_seconds"] = static_cast<long long>(now_epoch() - g_metrics->start_epoch);
    m["rate_limit_rejections"] = rate_limit_rejections();
    m["total_requests"] = g_metrics->total_requests;
    json by_class = json::object();
    by_class["2xx"] = g_metrics->status_2xx;
    by_class["3xx"] = g_metrics->status_3xx;
    by_class["4xx"] = g_metrics->status_4xx;
    by_class["5xx"] = g_metrics->status_5xx;
    m["status_by_class"] = by_class;

    int total = 0;
    int alive = 0;
    for (int i = 0; i < kMetricsWorkerSlots; ++i) {
        pid_t pid = __atomic_load_n(&g_metrics->workers[i], __ATOMIC_RELAXED);
        if (pid <= 0) continue;
        ++total;
        if (::kill(pid, 0) == 0) ++alive;
    }
    m["workers_total"] = total;
    m["workers_alive"] = alive;
    m["worker_restarts"] = g_metrics->worker_restarts;

    uint64_t buckets[core::kLatencyBuckets];
    for (size_t i = 0; i < core::kLatencyBuckets; ++i) {
        buckets[i] = __atomic_load_n(&g_metrics->latency[i], __ATOMIC_RELAXED);
    }
    json latency = json::object();
    latency["count"] = __atomic_load_n(&g_metrics->latency_count, __ATOMIC_RELAXED);
    latency["sum_ms"] = __atomic_load_n(&g_metrics->latency_sum_ms, __ATOMIC_RELAXED);
    latency["p50"] = core::latency_percentile(buckets, 0.50);
    latency["p95"] = core::latency_percentile(buckets, 0.95);
    latency["p99"] = core::latency_percentile(buckets, 0.99);
    m["latency_ms"] = latency;

    json hosts = json::object();
    pthread_mutex_lock(&g_metrics->host_mtx);
    for (int i = 0; i < kMetricsHostSlots; ++i) {
        const HostCounter& h = g_metrics->hosts[i];
        if (h.host[0] == '\0') continue;
        hosts[h.host] = json{{"total", h.total}, {"2xx", h.status[0]}, {"3xx", h.status[1]},
                             {"4xx", h.status[2]}, {"5xx", h.status[3]}};
    }
    pthread_mutex_unlock(&g_metrics->host_mtx);
    m["hosts"] = hosts;
    return m.dump();
}

// Prometheus text exposition of the same counters (GET /metrics?format=prometheus).
// Saturation indicators (openspec: plan-scale-out, 1.3): each is a ratio of the resource to its ceiling, so one
// alert rule (70, 85 and 95 percent) fits all of them. Scraped by Prometheus; see ops/alerts/capacity.rules.yml.
inline std::string saturation_prometheus(long long jobs_queued, long queue_max) {
    std::string out;
    auto gauge = [&](const std::string& resource, double ratio) {
        char buf[96];
        std::snprintf(buf, sizeof(buf), "superserver_saturation_ratio{resource=\"%s\"} %.4f\n", resource.c_str(), ratio < 0 ? 0.0 : ratio);
        out += buf;
    };
    out += "# TYPE superserver_saturation_ratio gauge\n";
    gauge("generation_queue", queue_max > 0 ? static_cast<double>(jobs_queued) / static_cast<double>(queue_max) : 0.0);
    struct statvfs vfs;
    if (statvfs(".", &vfs) == 0 && vfs.f_blocks > 0) gauge("disk", 1.0 - static_cast<double>(vfs.f_bavail) / static_cast<double>(vfs.f_blocks));
    double load = 0;
    if (FILE* f = std::fopen("/proc/loadavg", "r")) { if (std::fscanf(f, "%lf", &load) != 1) load = 0; std::fclose(f); }
    long cores = sysconf(_SC_NPROCESSORS_ONLN);
    gauge("cpu", cores > 0 ? load / static_cast<double>(cores) : 0.0);
    if (FILE* f = std::fopen("/proc/meminfo", "r")) {
        char key[64]; long long kb = 0, total = 0, avail = 0; char unit[16];
        while (std::fscanf(f, "%63s %lld %15s", key, &kb, unit) >= 2) {
            if (std::strcmp(key, "MemTotal:") == 0) total = kb;
            else if (std::strcmp(key, "MemAvailable:") == 0) avail = kb;
        }
        std::fclose(f);
        if (total > 0) gauge("memory", 1.0 - static_cast<double>(avail) / static_cast<double>(total));
    }
    out += "# TYPE superserver_draining gauge\n";
    out += std::string("superserver_draining ") + (draining_flag() ? "1" : "0") + "\n";
    return out;
}

inline std::string metrics_prometheus(long long jobs_queued) {
    std::string out;
    auto line = [&](const std::string& text) { out += text + "\n"; };
    if (!g_metrics) return out;
    line("# TYPE superserver_requests_total counter");
    line("superserver_requests_total " + std::to_string(g_metrics->total_requests));
    line("# TYPE superserver_responses_total counter");
    const char* classes[] = {"2xx", "3xx", "4xx", "5xx"};
    unsigned long long values[] = {g_metrics->status_2xx, g_metrics->status_3xx, g_metrics->status_4xx, g_metrics->status_5xx};
    for (int i = 0; i < 4; ++i) {
        line(std::string("superserver_responses_total{class=\"") + classes[i] + "\"} " + std::to_string(values[i]));
    }
    line("# TYPE superserver_request_duration_ms histogram");
    unsigned long long cumulative = 0;
    for (size_t i = 0; i < core::kLatencyBuckets; ++i) {
        cumulative += __atomic_load_n(&g_metrics->latency[i], __ATOMIC_RELAXED);
        std::string le = i < core::kLatencyBuckets - 1 ? std::to_string(core::kLatencyBoundsMs[i]) : "+Inf";
        line("superserver_request_duration_ms_bucket{le=\"" + le + "\"} " + std::to_string(cumulative));
    }
    line("superserver_request_duration_ms_sum " + std::to_string(__atomic_load_n(&g_metrics->latency_sum_ms, __ATOMIC_RELAXED)));
    line("superserver_request_duration_ms_count " + std::to_string(__atomic_load_n(&g_metrics->latency_count, __ATOMIC_RELAXED)));
    line("# TYPE superserver_host_requests_total counter");
    pthread_mutex_lock(&g_metrics->host_mtx);
    for (int i = 0; i < kMetricsHostSlots; ++i) {
        const HostCounter& h = g_metrics->hosts[i];
        if (h.host[0] == '\0') continue;
        for (int c = 0; c < 5; ++c) {
            if (h.status[c] == 0) continue;
            const char* name = c == 0 ? "2xx" : c == 1 ? "3xx" : c == 2 ? "4xx" : c == 3 ? "5xx" : "other";
            line(std::string("superserver_host_requests_total{host=\"") + h.host + "\",class=\"" + name + "\"} " +
                 std::to_string(h.status[c]));
        }
    }
    pthread_mutex_unlock(&g_metrics->host_mtx);
    line("# TYPE superserver_rate_limit_rejections_total counter");
    line("superserver_rate_limit_rejections_total " + std::to_string(rate_limit_rejections()));
    auto flow = [&](int f) { return std::to_string(__atomic_load_n(&g_metrics->flow[f], __ATOMIC_RELAXED)); };
    line("# TYPE superserver_billing_events_total counter");
    line("superserver_billing_events_total{result=\"applied\"} " + flow(kWebhookApplied));
    line("superserver_billing_events_total{result=\"duplicate\"} " + flow(kWebhookDuplicate));
    line("superserver_billing_events_total{result=\"invalid\"} " + flow(kWebhookInvalid));
    line("superserver_billing_events_total{result=\"pending\"} " + flow(kWebhookPending));
    line("# TYPE superserver_provider_calls_total counter");
    line("superserver_provider_calls_total{result=\"ok\"} " + flow(kProviderOk));
    line("superserver_provider_calls_total{result=\"error\"} " + flow(kProviderError));
    line("# TYPE superserver_site_reports_total counter");
    line("superserver_site_reports_total{result=\"sent\"} " + flow(kReportsSent));
    line("superserver_site_reports_total{result=\"failed\"} " + flow(kReportsFailed));
    line("# TYPE superserver_csp_reports_total counter");
    line("superserver_csp_reports_total " + flow(kCspReports));
    line("# TYPE superserver_last_reconcile_timestamp_seconds gauge");
    line("superserver_last_reconcile_timestamp_seconds " + std::to_string(__atomic_load_n(&g_metrics->last_reconcile_ts, __ATOMIC_RELAXED)));
    line("# TYPE superserver_last_report_pass_timestamp_seconds gauge");
    line("superserver_last_report_pass_timestamp_seconds " + std::to_string(__atomic_load_n(&g_metrics->last_report_pass_ts, __ATOMIC_RELAXED)));
    line("# TYPE superserver_jobs_queued gauge");
    line("superserver_jobs_queued " + std::to_string(jobs_queued));
    return out;
}

} // namespace api
