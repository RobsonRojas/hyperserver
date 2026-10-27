#pragma once

// Path confinement and host-name validation (openspec: productionize-runtime-p1, 1.1).
// Pure functions: no sockets, no globals.

#include <filesystem>
#include <string>
#include <system_error>

namespace api {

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

inline bool valid_domain(const std::string& s) {
    if (s.empty() || s.size() > 100) return false;
    for (char c : s) {
        bool ok = (c >= 'a' && c <= 'z') || (c >= 'A' && c <= 'Z') || (c >= '0' && c <= '9') ||
                  c == '.' || c == '-';
        if (!ok) return false;
    }
    return s.front() != '.' && s.front() != '-' && s.find("..") == std::string::npos;
}

}  // namespace api
