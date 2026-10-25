#pragma once
//
// Signed deploy webhook support.
//
// Verifies an HMAC-SHA256 signature over "<timestamp>.<body>", extracts an
// uploaded release tarball into a staging directory (rejecting entries that
// would escape it) and atomically replaces the target site's output directory.
//
// See openspec/changes/implement-signed-deploy-protocol/design.md.
//
#include <cctype>
#include <cstdint>
#include <cstdlib>
#include <cstring>
#include <filesystem>
#include <fstream>
#include <map>
#include <memory>
#include <mutex>
#include <stdexcept>
#include <string>
#include <sys/syscall.h>
#include <unistd.h>
#include <fcntl.h>
#include <vector>

#include <openssl/crypto.h>
#include <openssl/evp.h>
#include <openssl/hmac.h>

#include "api.h"

#ifndef RENAME_EXCHANGE
#define RENAME_EXCHANGE (1 << 1)
#endif

namespace deploy {

// --------------------------------------------------------------------------- //
// HMAC-SHA256
// --------------------------------------------------------------------------- //
inline std::string lowercase(std::string s) {
    for (char& c : s) c = static_cast<char>(std::tolower(static_cast<unsigned char>(c)));
    return s;
}

// Hex-encoded HMAC-SHA256 of `message` under `secret`.
inline std::string hmac_sha256_hex(const std::string& secret, const std::string& message) {
    unsigned char digest[EVP_MAX_MD_SIZE];
    unsigned int len = 0;
    if (HMAC(EVP_sha256(), secret.data(), static_cast<int>(secret.size()),
             reinterpret_cast<const unsigned char*>(message.data()), message.size(),
             digest, &len) == nullptr) {
        throw std::runtime_error("HMAC-SHA256 failed");
    }
    static const char* hex = "0123456789abcdef";
    std::string out;
    out.reserve(static_cast<size_t>(len) * 2);
    for (unsigned int i = 0; i < len; ++i) {
        out.push_back(hex[digest[i] >> 4]);
        out.push_back(hex[digest[i] & 0x0f]);
    }
    return out;
}

// Constant-time comparison of two hex digests (length is not secret).
inline bool constant_time_equal_hex(const std::string& a, const std::string& b) {
    if (a.size() != b.size() || a.empty()) return false;
    return CRYPTO_memcmp(a.data(), b.data(), a.size()) == 0;
}

// Verify the client signature over "<timestamp>.<body>".
inline bool verify_signature(const std::string& secret, const std::string& timestamp,
                             const std::string& body, const std::string& signature_hex) {
    if (secret.empty() || timestamp.empty() || signature_hex.empty()) return false;
    std::string expected = hmac_sha256_hex(secret, timestamp + "." + body);
    return constant_time_equal_hex(expected, lowercase(signature_hex));
}

// --------------------------------------------------------------------------- //
// Configuration (environment)
// --------------------------------------------------------------------------- //
inline std::string deploy_secret() {
    const char* value = std::getenv("DEPLOY_SECRET");
    return value ? std::string(value) : std::string();
}

// Accepted clock skew / replay window, in seconds. Defaults to 300.
inline long deploy_window_seconds() {
    const char* value = std::getenv("DEPLOY_WINDOW_SECONDS");
    if (!value) return 300;
    char* end = nullptr;
    long parsed = std::strtol(value, &end, 10);
    if (end == value || *end != '\0' || parsed <= 0) return 300;
    return parsed;
}

// Largest amount a signed timestamp may run ahead of the server clock, in
// seconds. Clock skew is small; a future timestamp widens the replay window.
inline int64_t deploy_max_future_skew_seconds() {
    const char* value = std::getenv("DEPLOY_MAX_FUTURE_SKEW");
    if (!value) return 60;
    char* end = nullptr;
    long parsed = std::strtol(value, &end, 10);
    if (end == value || *end != '\0' || parsed < 0) return 60;
    return parsed;
}

// A timestamp is a decimal epoch-seconds value inside the replay window. It may
// lag the server clock by up to DEPLOY_WINDOW_SECONDS, but may lead it by no
// more than DEPLOY_MAX_FUTURE_SKEW.
inline bool timestamp_within_window(const std::string& timestamp) {
    if (timestamp.empty() || timestamp.size() > 20) return false;
    for (char c : timestamp) {
        if (!std::isdigit(static_cast<unsigned char>(c))) return false;
    }
    int64_t value = std::strtoll(timestamp.c_str(), nullptr, 10);
    int64_t now = static_cast<int64_t>(api::now_epoch());
    if (value > now) return value - now <= deploy_max_future_skew_seconds();
    return now - value <= deploy_window_seconds();
}

// --------------------------------------------------------------------------- //
// HTTP helpers
// --------------------------------------------------------------------------- //
// Case-insensitive lookup of a header value in a raw HTTP request.
inline std::string header_value(const std::string& request, const std::string& name) {
    std::string needle = lowercase(name) + ":";
    std::string haystack = lowercase(request);
    size_t start;
    size_t pos = haystack.find("\r\n" + needle);
    if (pos != std::string::npos) {
        start = pos + 2 + needle.size();
    } else if (haystack.rfind(needle, 0) == 0) {
        start = needle.size();
    } else {
        return "";
    }
    while (start < request.size() && (request[start] == ' ' || request[start] == '\t')) ++start;
    size_t end = request.find('\r', start);
    if (end == std::string::npos) end = request.size();
    return request.substr(start, end - start);
}

// --------------------------------------------------------------------------- //
// Tar extraction (uncompressed ustar / GNU / pax)
// --------------------------------------------------------------------------- //
namespace detail {

constexpr size_t TAR_BLOCK = 512;
constexpr unsigned long long MAX_TOTAL_BYTES = 64ull * 1024 * 1024; // 64 MiB
constexpr size_t MAX_ENTRIES = 100000;

inline unsigned long long parse_octal(const char* p, size_t n) {
    unsigned long long value = 0;
    size_t i = 0;
    while (i < n && (p[i] == ' ' || p[i] == '\0')) ++i;
    for (; i < n && p[i] >= '0' && p[i] <= '7'; ++i) {
        value = value * 8 + static_cast<unsigned long long>(p[i] - '0');
    }
    return value;
}

inline bool header_checksum_ok(const char* block) {
    long stored = static_cast<long>(parse_octal(block + 148, 8));
    unsigned long sum = 0;
    for (size_t i = 0; i < TAR_BLOCK; ++i) {
        unsigned char c = (i >= 148 && i < 156) ? static_cast<unsigned char>(' ')
                                                : static_cast<unsigned char>(block[i]);
        sum += c;
    }
    return sum == static_cast<unsigned long>(stored);
}

inline std::string field(const char* block, size_t offset, size_t max_len) {
    size_t len = 0;
    while (len < max_len && block[offset + len] != '\0') ++len;
    return std::string(block + offset, len);
}

// Extract a `path=` record from a pax extended header payload.
inline std::string pax_path(const std::string& data) {
    std::string path;
    size_t pos = 0;
    while (pos < data.size()) {
        size_t space = data.find(' ', pos);
        if (space == std::string::npos) break;
        long len = std::strtol(data.c_str() + pos, nullptr, 10);
        if (len <= 0 || pos + static_cast<size_t>(len) > data.size()) break;
        std::string record = data.substr(pos, static_cast<size_t>(len));
        size_t eq = record.find('=');
        if (eq != std::string::npos && eq > space - pos) {
            std::string key = record.substr(space - pos + 1, eq - (space - pos + 1));
            std::string value = record.substr(eq + 1);
            if (!value.empty() && value.back() == '\n') value.pop_back();
            if (key == "path") path = value;
        }
        pos += static_cast<size_t>(len);
    }
    return path;
}

// Normalise a tar entry name, rejecting anything that escapes the root.
inline bool safe_relative_path(const std::string& name, std::string& cleaned) {
    if (name.empty() || name[0] == '/') return false;
    if (name.find('\0') != std::string::npos) return false;
    std::vector<std::string> parts;
    std::string current;
    for (size_t i = 0; i <= name.size(); ++i) {
        if (i == name.size() || name[i] == '/') {
            if (current == "..") return false;
            if (!current.empty() && current != ".") parts.push_back(current);
            current.clear();
        } else {
            current.push_back(name[i]);
        }
    }
    if (parts.empty()) return false;
    cleaned.clear();
    for (size_t i = 0; i < parts.size(); ++i) {
        if (i) cleaned.push_back('/');
        cleaned += parts[i];
    }
    return true;
}

inline bool is_zero_block(const char* block) {
    for (size_t i = 0; i < TAR_BLOCK; ++i) {
        if (block[i] != 0) return false;
    }
    return true;
}

} // namespace detail

// Extract an uncompressed tar archive into `dest`. Returns false with a
// human-readable `error` on any unsafe or malformed entry.
inline bool extract_tar(const std::string& body, const std::string& dest, std::string& error) {
    namespace fs = std::filesystem;
    std::error_code ec;
    fs::create_directories(dest, ec);

    size_t pos = 0;
    size_t entries = 0;
    unsigned long long total_bytes = 0;
    std::string pending_long_name;
    std::string pending_pax_name;

    while (pos + detail::TAR_BLOCK <= body.size()) {
        const char* block = body.data() + pos;
        if (detail::is_zero_block(block)) break; // end-of-archive marker
        if (!detail::header_checksum_ok(block)) {
            error = "invalid tar header checksum";
            return false;
        }

        char type = block[156];
        unsigned long long size = detail::parse_octal(block + 124, 12);
        std::string name = detail::field(block, 0, 100);
        std::string prefix = detail::field(block, 345, 155);
        if (!prefix.empty()) name = prefix + "/" + name;

        pos += detail::TAR_BLOCK;
        if (size > detail::MAX_TOTAL_BYTES || pos + size > body.size()) {
            error = "truncated or oversized tar entry";
            return false;
        }
        total_bytes += size;
        if (total_bytes > detail::MAX_TOTAL_BYTES) {
            error = "archive too large";
            return false;
        }
        std::string data(body.data() + pos, static_cast<size_t>(size));
        pos += ((static_cast<size_t>(size) + detail::TAR_BLOCK - 1) / detail::TAR_BLOCK) *
               detail::TAR_BLOCK;

        // Metadata entries that apply to the following entry.
        if (type == 'L') {
            while (!data.empty() && data.back() == '\0') data.pop_back();
            pending_long_name = data;
            continue;
        }
        if (type == 'K') continue; // GNU long link target: ignored
        if (type == 'x') {
            std::string p = detail::pax_path(data);
            if (!p.empty()) pending_pax_name = p;
            continue;
        }
        if (type == 'g') continue; // global pax header: ignored

        if (!pending_pax_name.empty()) {
            name = pending_pax_name;
        } else if (!pending_long_name.empty()) {
            name = pending_long_name;
        }
        pending_pax_name.clear();
        pending_long_name.clear();

        if (type == '1' || type == '2') {
            error = "archive contains a link entry: " + name;
            return false;
        }
        if (!(type == '\0' || type == '0' || type == '5' || type == '7')) {
            error = "unsupported archive entry type for: " + name;
            return false;
        }

        std::string cleaned;
        if (!detail::safe_relative_path(name, cleaned)) {
            error = "archive entry escapes the staging directory: " + name;
            return false;
        }

        fs::path out = fs::path(dest) / cleaned;
        if (type == '5') {
            fs::create_directories(out, ec);
            continue;
        }
        fs::create_directories(out.parent_path(), ec);
        std::ofstream ofs(out, std::ios::binary | std::ios::trunc);
        if (!ofs) {
            error = "cannot write archive entry: " + cleaned;
            return false;
        }
        ofs.write(data.data(), static_cast<std::streamsize>(data.size()));
        ofs.close();
        if (!ofs) {
            error = "failed writing archive entry: " + cleaned;
            return false;
        }
        ++entries;
    }

    if (entries == 0) {
        error = "archive contains no files";
        return false;
    }
    return true;
}

// --------------------------------------------------------------------------- //
// Atomic directory replacement
// --------------------------------------------------------------------------- //
// Replace `target` with `staging`, consuming `staging`. Uses
// renameat2(RENAME_EXCHANGE) when the platform supports it and falls back to a
// rename-aside dance otherwise.
inline bool atomic_replace(const std::string& staging, const std::string& target,
                           std::string& error) {
    namespace fs = std::filesystem;
    std::error_code ec;

    bool target_exists = fs::exists(target, ec) || fs::is_symlink(target, ec);
    if (!target_exists) {
        fs::rename(staging, target, ec);
        if (ec) {
            error = "rename into place failed: " + ec.message();
            return false;
        }
        return true;
    }

    // Atomic swap: the old directory ends up at the staging path.
    long rc = ::syscall(SYS_renameat2, AT_FDCWD, staging.c_str(), AT_FDCWD, target.c_str(),
                        static_cast<unsigned int>(RENAME_EXCHANGE));
    if (rc == 0) {
        fs::remove_all(staging, ec);
        return true;
    }

    // Fallback: move the old directory aside, move the new one in, delete old.
    std::string aside = target + ".old-" + std::to_string(api::now_epoch());
    fs::remove_all(aside, ec);
    fs::rename(target, aside, ec);
    if (ec) {
        error = "could not move the current release aside: " + ec.message();
        return false;
    }
    fs::rename(staging, target, ec);
    if (ec) {
        std::error_code restore_ec;
        fs::rename(aside, target, restore_ec);
        error = "could not move the new release into place: " + ec.message();
        return false;
    }
    fs::remove_all(aside, ec);
    return true;
}

// --------------------------------------------------------------------------- //
// Per-domain serialisation
// --------------------------------------------------------------------------- //
inline std::mutex& domain_mutex(const std::string& domain) {
    static std::mutex map_mutex;
    static std::map<std::string, std::shared_ptr<std::mutex>> mutexes;
    std::lock_guard<std::mutex> guard(map_mutex);
    auto& slot = mutexes[domain];
    if (!slot) slot = std::make_shared<std::mutex>();
    return *slot;
}

// --------------------------------------------------------------------------- //
// Route handler
// --------------------------------------------------------------------------- //
// Handles POST /deploy. `request` is the raw HTTP request (for headers), `body`
// the raw uploaded tarball and `output_root` the directory holding the sites
// (usually `<engine>/output`).
inline void handle_deploy(int sock, const std::string& request, const std::string& body,
                          const std::string& output_root) {
    std::string secret = deploy_secret();
    if (secret.empty()) {
        api::error(sock, 500, "deploy is not configured (DEPLOY_SECRET unset)");
        return;
    }
    if (output_root.empty()) {
        api::error(sock, 500, "site engine is not available");
        return;
    }

    std::string signature = header_value(request, "X-Tenant-Signature");
    std::string timestamp = header_value(request, "X-Tenant-Timestamp");

    if (signature.empty() || timestamp.empty()) {
        api::error(sock, 401, "missing deploy signature or timestamp");
        return;
    }
    if (!timestamp_within_window(timestamp)) {
        api::error(sock, 401, "deploy timestamp is malformed or outside the replay window");
        return;
    }
    if (!verify_signature(secret, timestamp, body, signature)) {
        api::error(sock, 401, "invalid deploy signature");
        return;
    }

    std::string domain = lowercase(header_value(request, "X-Tenant-Domain"));
    if (domain.empty() || !api::valid_domain(domain)) {
        api::error(sock, 400, "missing or invalid X-Tenant-Domain");
        return;
    }

    namespace fs = std::filesystem;
    std::error_code ec;
    std::string staging_root = output_root + "/.staging";
    std::string staging = staging_root + "/" + domain + "-" + timestamp;
    std::string target = output_root + "/" + domain;

    std::lock_guard<std::mutex> lock(domain_mutex(domain));

    fs::create_directories(staging_root, ec);
    fs::remove_all(staging, ec);
    fs::create_directories(staging, ec);

    std::string error;
    if (!extract_tar(body, staging, error)) {
        fs::remove_all(staging, ec); // roll back
        api::error(sock, 400, "deploy rejected: " + error);
        return;
    }
    if (!atomic_replace(staging, target, error)) {
        fs::remove_all(staging, ec); // roll back
        api::error(sock, 500, "deploy failed: " + error);
        return;
    }

    api::ok_json(sock, api::json{{"message", "deployed"},
                                 {"domain", domain},
                                 {"timestamp", timestamp}});
}

} // namespace deploy
