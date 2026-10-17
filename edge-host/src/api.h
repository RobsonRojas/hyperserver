#pragma once
//
// Small helpers shared by the HTTP routes: response encoding, path
// resolution, tokens, time and running the Python engine CLI.
//
#include <algorithm>
#include <array>
#include <cerrno>
#include <chrono>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <ctime>
#include <filesystem>
#include <fstream>
#include <limits.h>
#include <map>
#include <mutex>
#include <random>
#include <stdexcept>
#include <string>
#include <sys/random.h>
#include <sys/socket.h>
#include <sys/wait.h>
#include <unistd.h>
#include <vector>

#include "../vendor/nlohmann/json.hpp"

namespace api {

using json = nlohmann::json;

// --------------------------------------------------------------------------- //
// HTTP responses
// --------------------------------------------------------------------------- //
inline void send_raw(int fd, const std::string& status, const std::string& body,
                     const std::string& content_type = "application/json") {
    std::string res = "HTTP/1.1 " + status + "\r\nContent-Type: " + content_type +
                      "\r\nContent-Length: " + std::to_string(body.size()) +
                      "\r\nConnection: close\r\n\r\n" + body;
    send(fd, res.c_str(), res.length(), 0);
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
        case 413: status = "413 Payload Too Large"; break;
        case 422: status = "422 Unprocessable Entity"; break;
        case 429: status = "429 Too Many Requests"; break;
        case 431: status = "431 Request Header Fields Too Large"; break;
        case 500: status = "500 Internal Server Error"; break;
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

// Development mode: enables affordances that must never be on in production
// (for example returning a password-reset token in the HTTP response).
inline bool dev_mode() {
    const char* v = std::getenv("EDGE_DEV_MODE");
    return v && std::string(v) == "1";
}

inline size_t max_header_bytes() {
    return env_size("EDGE_MAX_HEADER_BYTES", 16u * 1024u);
}

inline size_t max_body_bytes() {
    return env_size("EDGE_MAX_BODY_BYTES", 8u * 1024u * 1024u);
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
inline bool rate_limit_allow(const std::string& key) {
    double capacity = rate_limit_max();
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
// Resolves `rel` inside `root` and returns the canonical path only when the
// result stays within `root`. Any attempt to escape (via `..`, an absolute
// path or a symlink) yields an empty string, which callers turn into a 404.
// --------------------------------------------------------------------------- //
inline std::string safe_join(const std::string& root, const std::string& rel) {
    if (root.empty()) return "";
    std::error_code ec;
    std::filesystem::path root_abs = std::filesystem::weakly_canonical(root, ec);
    if (ec || root_abs.empty()) return "";

    std::string rel_str = rel;
    while (!rel_str.empty() && rel_str.front() == '/') rel_str.erase(rel_str.begin());

    std::filesystem::path candidate = root_abs / rel_str;
    std::filesystem::path canon = std::filesystem::weakly_canonical(candidate, ec);
    if (ec) return "";

    std::string root_s = root_abs.generic_string();
    std::string canon_s = canon.generic_string();
    if (canon_s.size() <= root_s.size()) return ""; // the root itself, not a file
    if (canon_s.compare(0, root_s.size(), root_s) != 0) return "";
    if (canon_s[root_s.size()] != '/') return "";   // "/rootXYZ" must not match "/root"
    return canon.string();
}

// --------------------------------------------------------------------------- //
// Running the Python engine CLI
// --------------------------------------------------------------------------- //
inline std::string shell_quote(const std::string& s) {
    std::string out = "'";
    for (char c : s) {
        if (c == '\'') out += "'\\''";
        else out += c;
    }
    out += "'";
    return out;
}

// Runs a shell command capturing stdout+stderr combined. Returns the captured
// text; `rc` receives the process exit status (-1 when it could not be run).
inline std::string run_command(const std::string& cmd, int& rc) {
    std::array<char, 4096> buf{};
    std::string out;
    FILE* pipe = popen((cmd + " 2>&1").c_str(), "r");
    if (!pipe) {
        rc = -1;
        return "failed to start command";
    }
    while (fgets(buf.data(), static_cast<int>(buf.size()), pipe)) out += buf.data();
    int status = pclose(pipe);
    rc = WIFEXITED(status) ? WEXITSTATUS(status) : -1;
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

inline bool valid_domain(const std::string& s) {
    if (s.empty() || s.size() > 100) return false;
    for (char c : s) {
        bool ok = (c >= 'a' && c <= 'z') || (c >= 'A' && c <= 'Z') || (c >= '0' && c <= '9') ||
                  c == '.' || c == '-';
        if (!ok) return false;
    }
    return s.front() != '.' && s.front() != '-' && s.find("..") == std::string::npos;
}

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

} // namespace api
