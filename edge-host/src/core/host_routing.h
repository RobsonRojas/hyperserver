#pragma once

// Host-based surface routing (openspec: add-host-based-routing, group 1-2).
//
// Every request is classified by its normalized Host into one surface: the admin
// panel, the user panel, or a hosted site. Each surface owns a fixed set of routes.

#include <algorithm>
#include <cctype>
#include <cstdlib>
#include <string>
#include <vector>

namespace host_routing {

enum class Surface { Admin, User, Site };

inline std::string lower(std::string s) {
    for (char& c : s) c = static_cast<char>(std::tolower(static_cast<unsigned char>(c)));
    return s;
}

inline std::string env_or(const char* name, const std::string& fallback) {
    const char* v = std::getenv(name);
    if (!v || !*v) return fallback;
    return lower(v);
}

inline bool env_flag(const char* name) {
    const char* v = std::getenv(name);
    if (!v) return false;
    std::string s(v);
    return s == "1" || s == "true" || s == "yes" || s == "on";
}

// Platform base domain, default ideiasemacao.com.br (PLATFORM_BASE_DOMAIN).
inline std::string base_domain() { return env_or("PLATFORM_BASE_DOMAIN", "ideiasemacao.com.br"); }
inline std::string admin_host() { return env_or("ADMIN_HOST", "admin." + base_domain()); }
inline std::string user_host() { return env_or("USER_HOST", "usuario." + base_domain()); }

// When off (default), dispatch stays path-based so dev and legacy setups keep working.
inline bool enforce_enabled() { return env_flag("HOST_ROUTING_ENFORCE"); }

inline const char* surface_name(Surface s) {
    switch (s) {
        case Surface::Admin: return "admin";
        case Surface::User: return "user";
        case Surface::Site: return "site";
    }
    return "site";
}

// Surface of the request being handled ("" while host routing is off). Workers handle one request at a
// time, like the other per-request state in api.h.
inline std::string& request_surface() {
    static std::string value;
    return value;
}
inline void set_request_surface(const std::string& v) { request_surface() = v; }

// Whether a token issued on `issued` ("" = before binding) may be used on the current surface.
inline bool token_surface_ok(const std::string& issued) {
    const std::string& current = request_surface();
    return current.empty() || issued.empty() || issued == current;
}

// Strip the port and lower-case: the form used to compare hosts and store domains.
inline std::string normalize_host(const std::string& raw) {
    std::string h = raw;
    size_t colon = h.find(':');
    if (colon != std::string::npos) h = h.substr(0, colon);
    while (!h.empty() && h.back() == '.') h.pop_back();
    return lower(h);
}

inline Surface classify(const std::string& host) {
    std::string h = normalize_host(host);
    if (!h.empty() && h == admin_host()) return Surface::Admin;
    if (!h.empty() && h == user_host()) return Surface::User;
    return Surface::Site;
}

// Labels that can never be claimed as a site subdomain.
inline const std::vector<std::string>& builtin_reserved_labels() {
    static const std::vector<std::string> labels = {
        "admin", "usuario", "www", "api", "mail", "static", "app", "painel", "dashboard",
        "ftp", "smtp", "imap", "pop", "ns1", "ns2", "cdn", "assets", "status", "webmail"};
    return labels;
}

inline bool is_reserved_label(const std::string& label_in) {
    std::string label = lower(label_in);
    const auto& builtin = builtin_reserved_labels();
    if (std::find(builtin.begin(), builtin.end(), label) != builtin.end()) return true;
    const char* extra = std::getenv("RESERVED_LABELS");  // comma separated
    if (!extra) return false;
    std::string cur;
    for (const char* p = extra;; ++p) {
        if (*p == ',' || *p == '\0') {
            if (lower(cur) == label) return true;
            cur.clear();
            if (*p == '\0') break;
        } else if (!std::isspace(static_cast<unsigned char>(*p))) {
            cur += *p;
        }
    }
    return false;
}

// A single valid DNS label: 1-63 chars, [a-z0-9-], no leading/trailing hyphen.
inline bool valid_label(const std::string& label) {
    if (label.empty() || label.size() > 63) return false;
    if (label.front() == '-' || label.back() == '-') return false;
    for (char c : label) {
        if (!(std::islower(static_cast<unsigned char>(c)) || std::isdigit(static_cast<unsigned char>(c)) || c == '-'))
            return false;
    }
    return true;
}

// "<label>.<base>" for a platform subdomain; "" when the host is not exactly one label under base.
inline std::string platform_label(const std::string& host) {
    std::string h = normalize_host(host);
    std::string suffix = "." + base_domain();
    if (h.size() <= suffix.size() || h.compare(h.size() - suffix.size(), suffix.size(), suffix) != 0) return "";
    std::string label = h.substr(0, h.size() - suffix.size());
    return valid_label(label) ? label : "";
}

inline std::string platform_domain(const std::string& label) { return lower(label) + "." + base_domain(); }

// Route ownership. Returns true when `path` belongs to `surface`.
// The panel is one static app used by both roles, so the panel surfaces share its pages and the
// session API; the server still checks roles. Admin-only API is reachable on the admin host only.
inline bool starts(const std::string& p, const char* prefix) { return p.rfind(prefix, 0) == 0; }

inline bool is_admin_api(const std::string& p) { return p == "/api/admin" || starts(p, "/api/admin/"); }

inline bool is_panel_page(const std::string& p) { return p == "/" || p == "/admin" || starts(p, "/admin/"); }

// Compliance pages are public on every host (the panels link to them too); lead forms are site-only.
inline bool is_compliance_route(const std::string& p) {
    return p == "/abuse/report" || p == "/report.js" || p == "/privacy";
}
// The e-signature button of a site calls /api/esign/<domain>/... (token, request, document and upload of the gov.br steps) from the
// site's own host. The provider webhook (/api/esign/webhook/...) is NOT a site route: it is called on the platform's user host.
inline bool is_esign_button_route(const std::string& p) {
    return starts(p, "/api/esign/") && !starts(p, "/api/esign/webhook/") && p.find("..") == std::string::npos;
}
inline bool is_public_site_route(const std::string& p) {
    return starts(p, "/forms/") || starts(p, "/crm/") || is_esign_button_route(p) || is_compliance_route(p);
}

inline bool route_allowed(Surface s, const std::string& path) {
    switch (s) {
        case Surface::Admin:
            return is_panel_page(path) || starts(path, "/api/") || starts(path, "/site/") ||
                   starts(path, "/site-preview/") || is_compliance_route(path);
        case Surface::User:
            return is_panel_page(path) || (starts(path, "/api/") && !is_admin_api(path)) ||
                   starts(path, "/site/") || starts(path, "/site-preview/") || is_compliance_route(path);
        case Surface::Site:
            if (is_public_site_route(path)) return true;
            if (path == "/") return true;
            return !is_panel_page(path) && !starts(path, "/api/") && !starts(path, "/site/") &&
                   !starts(path, "/site-preview/");
    }
    return false;
}

// Site content is served for "/" and unknown paths; the other two surfaces never serve it.
inline bool serves_site_content(Surface s) { return s == Surface::Site; }

}  // namespace host_routing
