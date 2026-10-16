#pragma once
//
// Small helpers shared by the HTTP routes: response encoding, path
// resolution, tokens, time and running the Python engine CLI.
//
#include <array>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <ctime>
#include <filesystem>
#include <fstream>
#include <limits.h>
#include <random>
#include <stdexcept>
#include <string>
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
        case 409: status = "409 Conflict"; break;
        case 422: status = "422 Unprocessable Entity"; break;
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

inline std::string random_token(const std::string& prefix = "") {
    return prefix + random_hex(40);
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
