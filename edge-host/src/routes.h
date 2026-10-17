#pragma once
//
// HTTP API routes for authentication, dashboard, sites and LGPD/GDPR flows.
//
// `handle_api` returns true when the request was handled. It is intentionally a
// template so it can reuse the storage type returned by init_db() in main.cpp.
//
#include <iostream>
#include <cctype>
#include <cstdlib>
#include <string>
#include <vector>

#include <sqlite_orm/sqlite_orm.h>

#include "api.h"
#include "auth.h"
#include "models.h"

namespace routes {

using api::json;

constexpr long RESET_TOKEN_TTL_SECONDS = 60 * 60; // 1 hour

// --------------------------------------------------------------------------- //
// Lookups
// --------------------------------------------------------------------------- //
template <class Storage>
bool auth_user(Storage& db, const std::string& token, User& out) {
    if (token.empty()) return false;
    auto sessions = db.template get_all<Session>(
        sqlite_orm::where(sqlite_orm::c(&Session::token) == token));
    if (sessions.empty()) return false;
    try {
        out = db.template get<User>(sessions.front().user_id);
    } catch (...) {
        return false;
    }
    return !out.username.empty();
}

template <class Storage>
bool user_is_admin(Storage& db, const User& user) {
    try {
        return db.template get<Role>(user.role_id).name == "admin";
    } catch (...) {
        return false;
    }
}

template <class Storage>
bool ensure_role(Storage& db, const std::string& name, int& role_id) {
    auto roles = db.template get_all<Role>(
        sqlite_orm::where(sqlite_orm::c(&Role::name) == name));
    if (!roles.empty()) {
        role_id = roles.front().id;
        return true;
    }
    try {
        role_id = db.template insert(Role{-1, name});
        return true;
    } catch (...) {
        return false;
    }
}

template <class Storage>
bool find_user_by_login(Storage& db, const std::string& login, User& out) {
    auto by_name = db.template get_all<User>(
        sqlite_orm::where(sqlite_orm::c(&User::username) == login));
    if (!by_name.empty()) {
        out = by_name.front();
        return true;
    }
    if (login.find('@') != std::string::npos) {
        auto by_email = db.template get_all<User>(
            sqlite_orm::where(sqlite_orm::c(&User::email) == login));
        if (!by_email.empty()) {
            out = by_email.front();
            return true;
        }
    }
    return false;
}

inline json user_json(const User& u, bool admin) {
    return json{{"id", u.id},
                {"username", u.username},
                {"email", u.email},
                {"created_at", u.created_at},
                {"role_id", u.role_id},
                {"is_admin", admin}};
}

inline json site_json(const UserSite& s) {
    return json{{"id", s.id},
                {"name", s.name},
                {"domain", s.domain},
                {"template", s.template_name},
                {"created_at", s.created_at},
                {"view_url", "/site/" + s.domain + "/index.html"}};
}

template <class Storage>
bool find_site(Storage& db, const std::string& domain, UserSite& out) {
    auto sites = db.template get_all<UserSite>(
        sqlite_orm::where(sqlite_orm::c(&UserSite::domain) == domain));
    if (sites.empty()) return false;
    out = sites.front();
    return true;
}

inline std::string lowercase(std::string s) {
    for (char& c : s) c = static_cast<char>(std::tolower(static_cast<unsigned char>(c)));
    return s;
}

// The platform's DNS target address, surfaced to the panel so it can build the
// A/CNAME instructions. Configured through the environment.
inline json dns_targets_json() {
    const char* ip = std::getenv("EDGE_PUBLIC_IP");
    const char* host = std::getenv("EDGE_PUBLIC_HOST");
    return json{{"a_record", ip ? ip : ""}, {"cname", host ? host : ""}};
}

inline json custom_domain_json(const CustomDomain& d, const std::string& site_domain) {
    return json{{"id", d.id},
                {"domain", d.domain},
                {"site_id", d.site_id},
                {"site_domain", site_domain},
                {"created_at", d.created_at}};
}

// --------------------------------------------------------------------------- //
// Handlers
// --------------------------------------------------------------------------- //
template <class Storage>
void handle_register(Storage& db, int sock, const json& payload,
                     const std::string& client_ip, const std::string& user_agent) {
    std::string username = payload.value("username", "");
    std::string password = payload.value("password", "");
    std::string email = payload.value("email", "");

    if (!api::valid_username(username)) {
        api::error(sock, 400, "username must be 3-32 characters (letters, digits, . _ -)");
        return;
    }
    if (!api::valid_password(password)) {
        api::error(sock, 400, "password must be at least 8 characters");
        return;
    }
    if (!api::valid_email(email)) {
        api::error(sock, 400, "invalid email address");
        return;
    }
    if (!payload.value("consent", false)) {
        api::error(sock, 400, "consent to the privacy policy is required (LGPD)");
        return;
    }

    auto existing = db.template get_all<User>(
        sqlite_orm::where(sqlite_orm::c(&User::username) == username));
    if (!existing.empty()) {
        api::error(sock, 409, "username already taken");
        return;
    }
    if (!email.empty()) {
        auto by_email = db.template get_all<User>(
            sqlite_orm::where(sqlite_orm::c(&User::email) == email));
        if (!by_email.empty()) {
            api::error(sock, 409, "email already registered");
            return;
        }
    }

    int role_id = -1;
    if (!ensure_role(db, "user", role_id)) {
        api::error(sock, 500, "could not resolve user role");
        return;
    }

    User user{-1, username, hash_password(password), role_id, email, api::now_string()};
    int user_id = db.insert(user);

    // LGPD: record the consent given at registration.
    db.insert(Consent{-1, user_id, "terms_privacy", api::now_string(), client_ip, user_agent});

    std::string token = api::random_token("tok_");
    db.replace(Session{token, user_id});

    api::send_json(sock, "201 Created",
                   json{{"token", token},
                        {"user", user_json(User{user_id, username, "", role_id, email, user.created_at}, false)}});
}

template <class Storage>
void handle_login(Storage& db, int sock, const json& payload) {
    std::string login = payload.value("username", payload.value("email", ""));
    std::string password = payload.value("password", "");

    User user{};
    if (!find_user_by_login(db, login, user) || !verify_password(password, user.password_hash)) {
        api::error(sock, 401, "invalid credentials");
        return;
    }
    std::string token = api::random_token("tok_");
    db.replace(Session{token, user.id});
    api::ok_json(sock, json{{"token", token},
                            {"user", user_json(user, user_is_admin(db, user))}});
}

template <class Storage>
void handle_logout(Storage& db, int sock, const std::string& token) {
    if (!token.empty()) db.template remove_all<Session>(sqlite_orm::where(sqlite_orm::c(&Session::token) == token));
    api::ok_json(sock, json{{"message", "logged out"}});
}

template <class Storage>
void handle_password_recovery(Storage& db, int sock, const json& payload) {
    std::string login = payload.value("username", payload.value("email", ""));

    User user{};
    if (!find_user_by_login(db, login, user)) {
        // Do not reveal whether the account exists.
        api::ok_json(sock, json{{"message", "if the account exists, a recovery link was issued"}});
        return;
    }

    std::string token = api::random_token("rst_");
    db.insert(PasswordReset{-1, user.id, token, api::now_epoch() + RESET_TOKEN_TTL_SECONDS, 0,
                            api::now_string()});

    // NOTE: no mailer is configured in this environment, so the token is
    // returned directly. Wire this to an email provider in production.
    api::ok_json(sock, json{{"message", "recovery token issued"},
                            {"token", token},
                            {"reset_path", "/admin/index.html#/reset/" + token}});
}

template <class Storage>
void handle_password_reset(Storage& db, int sock, const json& payload) {
    std::string token = payload.value("token", "");
    std::string password = payload.value("password", "");
    if (token.empty() || !api::valid_password(password)) {
        api::error(sock, 400, "token and a password of at least 8 characters are required");
        return;
    }
    auto resets = db.template get_all<PasswordReset>(
        sqlite_orm::where(sqlite_orm::c(&PasswordReset::token) == token));
    if (resets.empty()) {
        api::error(sock, 400, "invalid recovery token");
        return;
    }
    PasswordReset reset = resets.front();
    if (reset.used || reset.expires_at < api::now_epoch()) {
        api::error(sock, 400, "recovery token expired or already used");
        return;
    }
    User user{};
    try {
        user = db.template get<User>(reset.user_id);
    } catch (...) {
        api::error(sock, 400, "invalid recovery token");
        return;
    }
    user.password_hash = hash_password(password);
    db.update(user);

    reset.used = 1;
    db.update(reset);

    // Invalidate every existing session for that account.
    db.template remove_all<Session>(sqlite_orm::where(sqlite_orm::c(&Session::user_id) == reset.user_id));

    api::ok_json(sock, json{{"message", "password updated"}});
}

template <class Storage>
void handle_password_change(Storage& db, int sock, const User& user, const json& payload) {
    std::string current = payload.value("current_password", "");
    std::string next = payload.value("new_password", "");
    if (!verify_password(current, user.password_hash)) {
        api::error(sock, 403, "current password is incorrect");
        return;
    }
    if (!api::valid_password(next)) {
        api::error(sock, 400, "new password must be at least 8 characters");
        return;
    }
    User updated = user;
    updated.password_hash = hash_password(next);
    db.update(updated);
    api::ok_json(sock, json{{"message", "password updated"}});
}

template <class Storage>
void handle_profile_update(Storage& db, int sock, User& user, const json& payload) {
    std::string username = payload.value("username", user.username);
    std::string email = payload.value("email", user.email);

    if (!api::valid_username(username)) {
        api::error(sock, 400, "username must be 3-32 characters (letters, digits, . _ -)");
        return;
    }
    if (!api::valid_email(email)) {
        api::error(sock, 400, "invalid email address");
        return;
    }
    if (username != user.username) {
        auto clash = db.template get_all<User>(
            sqlite_orm::where(sqlite_orm::c(&User::username) == username));
        if (!clash.empty()) {
            api::error(sock, 409, "username already taken");
            return;
        }
    }
    if (!email.empty() && email != user.email) {
        auto clash = db.template get_all<User>(
            sqlite_orm::where(sqlite_orm::c(&User::email) == email));
        if (!clash.empty()) {
            api::error(sock, 409, "email already registered");
            return;
        }
    }
    user.username = username;
    user.email = email;
    db.update(user);
    api::ok_json(sock, json{{"message", "profile updated"}, {"user", user_json(user, user_is_admin(db, user))}});
}

template <class Storage>
void handle_templates(int sock) {
    std::string path = api::engine_dir() + "/templates/catalog.json";
    std::string raw = api::read_file(path);
    if (raw.empty()) {
        api::error(sock, 500, "template catalog not found");
        return;
    }
    try {
        auto catalog = json::parse(raw);
        api::ok_json(sock, catalog.at("templates"));
    } catch (...) {
        api::error(sock, 500, "template catalog is malformed");
        return;
    }
}

template <class Storage>
void handle_create_site(Storage& db, int sock, const User& user, const json& payload) {
    std::string name = payload.value("name", "");
    std::string tpl = payload.value("template", "");
    if (name.empty() || name.size() > 64) {
        api::error(sock, 400, "site name is required (max 64 characters)");
        return;
    }
    if (!api::valid_template_name(tpl)) {
        api::error(sock, 400, "invalid template name");
        return;
    }

    std::string catalog_path = api::engine_dir() + "/templates/catalog.json";
    std::string raw = api::read_file(catalog_path);
    bool known = false;
    if (!raw.empty()) {
        try {
            json catalog = json::parse(raw);
            for (const auto& t : catalog.at("templates")) {
                if (t.at("name") == tpl) { known = true; break; }
            }
        } catch (...) {}
    }
    if (!known) {
        api::error(sock, 400, "unknown template: " + tpl);
        return;
    }

    std::string engine = api::engine_dir();
    if (engine.empty()) {
        api::error(sock, 500, "site engine is not available");
        return;
    }

    // Derive a unique, DNS-safe domain owned by this user.
    std::string base = api::slugify(name) + "-u" + std::to_string(user.id);
    std::string domain = base;
    for (int i = 2; i < 200; ++i) {
        auto clash = db.template get_all<UserSite>(
            sqlite_orm::where(sqlite_orm::c(&UserSite::domain) == domain));
        std::error_code ec;
        bool dir_exists = std::filesystem::exists(engine + "/output/" + domain, ec);
        if (clash.empty() && !dir_exists) break;
        domain = base + "-" + std::to_string(i);
    }

    std::string cmd = "python3 " + api::shell_quote(engine + "/site_render.py") +
                      " instantiate --template " + api::shell_quote(tpl) +
                      " --domain " + api::shell_quote(domain) +
                      " --output " + api::shell_quote(engine + "/output");
    int rc = -1;
    std::string out = api::run_command(cmd, rc);
    if (rc != 0 || !std::filesystem::exists(engine + "/output/" + domain + "/index.html")) {
        api::error(sock, 500, "failed to instantiate template: " + out);
        return;
    }

    UserSite site{-1, user.id, name, domain, tpl, api::now_string()};
    int site_id = db.insert(site);
    site.id = site_id;

    api::send_json(sock, "201 Created", json{{"site", site_json(site)}});
}

template <class Storage>
void handle_delete_site(Storage& db, int sock, const User& user, const std::string& domain) {
    UserSite site{};
    if (!find_site(db, domain, site)) {
        api::error(sock, 404, "site not found");
        return;
    }
    if (site.user_id != user.id && !user_is_admin(db, user)) {
        api::error(sock, 403, "you do not own this site");
        return;
    }
    std::string engine = api::engine_dir();
    if (!engine.empty() && api::valid_domain(site.domain)) {
        std::error_code ec;
        std::filesystem::remove_all(engine + "/output/" + site.domain, ec);
    }
    db.template remove_all<CustomDomain>(
        sqlite_orm::where(sqlite_orm::c(&CustomDomain::site_id) == site.id));
    db.template remove<UserSite>(site.id);
    api::ok_json(sock, json{{"message", "site deleted"}});
}

// GET /api/domains — the caller's custom-domain bindings plus the DNS targets
// the panel needs to render the A/CNAME instructions.
template <class Storage>
void handle_domains_list(Storage& db, int sock, const User& user) {
    auto bindings = db.template get_all<CustomDomain>(
        sqlite_orm::where(sqlite_orm::c(&CustomDomain::user_id) == user.id));
    json arr = json::array();
    for (auto& d : bindings) {
        std::string site_domain;
        try {
            site_domain = db.template get<UserSite>(d.site_id).domain;
        } catch (...) {
        }
        arr.push_back(custom_domain_json(d, site_domain));
    }
    api::ok_json(sock, json{{"domains", arr}, {"dns", dns_targets_json()}});
}

// POST /api/domains — bind a domain/subdomain to a site the caller owns.
template <class Storage>
void handle_domain_create(Storage& db, int sock, const User& user, const json& payload) {
    std::string domain = lowercase(payload.value("domain", ""));
    std::string site_domain = payload.value("site_domain", "");

    // A custom domain must look like a DNS name with at least one dot.
    if (domain.empty() || domain.find('.') == std::string::npos || !api::valid_domain(domain)) {
        api::error(sock, 400, "invalid domain");
        return;
    }
    if (site_domain.empty()) {
        api::error(sock, 400, "site_domain is required");
        return;
    }

    UserSite site{};
    if (!find_site(db, site_domain, site)) {
        api::error(sock, 404, "site not found");
        return;
    }
    if (site.user_id != user.id && !user_is_admin(db, user)) {
        api::error(sock, 403, "you do not own this site");
        return;
    }

    auto clash = db.template get_all<CustomDomain>(
        sqlite_orm::where(sqlite_orm::c(&CustomDomain::domain) == domain));
    if (!clash.empty()) {
        api::error(sock, 409, "domain already bound");
        return;
    }

    CustomDomain binding{-1, user.id, site.id, domain, api::now_string()};
    binding.id = db.insert(binding);
    api::send_json(sock, "201 Created",
                   json{{"domain", custom_domain_json(binding, site.domain)}});
}

// DELETE /api/domains/{domain} — remove a binding the caller owns.
template <class Storage>
void handle_domain_delete(Storage& db, int sock, const User& user, const std::string& raw_domain) {
    std::string domain = lowercase(raw_domain);
    auto bindings = db.template get_all<CustomDomain>(
        sqlite_orm::where(sqlite_orm::c(&CustomDomain::domain) == domain));
    if (bindings.empty()) {
        api::error(sock, 404, "domain not found");
        return;
    }
    CustomDomain binding = bindings.front();
    if (binding.user_id != user.id && !user_is_admin(db, user)) {
        api::error(sock, 403, "you do not own this domain");
        return;
    }
    db.template remove<CustomDomain>(binding.id);
    api::ok_json(sock, json{{"message", "domain removed"}});
}

template <class Storage>
void handle_agent(Storage& db, int sock, const User& user, const json& payload) {
    std::string domain = payload.value("domain", "");
    std::string instruction = payload.value("instruction", "");
    if (domain.empty() || instruction.empty()) {
        api::error(sock, 400, "domain and instruction are required");
        return;
    }
    UserSite site{};
    if (!find_site(db, domain, site)) {
        api::error(sock, 404, "site not found");
        return;
    }
    // Ownership check: only the owner (or an admin) may customize a site.
    if (site.user_id != user.id && !user_is_admin(db, user)) {
        api::error(sock, 403, "you do not own this site");
        return;
    }
    std::string engine = api::engine_dir();
    if (engine.empty()) {
        api::error(sock, 500, "site engine is not available");
        return;
    }
    std::string site_dir = engine + "/output/" + site.domain;
    std::string cmd = "python3 " + api::shell_quote(engine + "/site_agent.py") +
                      " apply --site-dir " + api::shell_quote(site_dir) +
                      " --instruction " + api::shell_quote(instruction);
    int rc = -1;
    std::string out = api::run_command(cmd, rc);
    if (out.empty()) {
        api::error(sock, 500, "agent produced no output");
        return;
    }
    json result;
    try {
        result = json::parse(out);
    } catch (...) {
        api::error(sock, 500, "agent output was not valid JSON: " + out);
        return;
    }
    if (rc != 0) {
        api::send_json(sock, "422 Unprocessable Entity",
                       json{{"error", result.value("error", "could not apply instruction")},
                            "result", result});
        return;
    }
    api::ok_json(sock, json{{"result", result},
                            {"view_url", "/site/" + site.domain + "/index.html"}});
}

template <class Storage>
void handle_consents_list(Storage& db, int sock, const User& user) {
    auto consents = db.template get_all<Consent>(
        sqlite_orm::where(sqlite_orm::c(&Consent::user_id) == user.id));
    json arr = json::array();
    for (auto& c : consents) {
        arr.push_back({{"id", c.id},
                       {"consent_type", c.consent_type},
                       {"granted_at", c.granted_at}});
    }
    api::ok_json(sock, arr);
}

template <class Storage>
void handle_consent_create(Storage& db, int sock, const User& user, const json& payload,
                           const std::string& client_ip, const std::string& user_agent) {
    std::string type = payload.value("consent_type", "terms_privacy");
    if (type.size() > 60) {
        api::error(sock, 400, "invalid consent type");
        return;
    }
    int id = db.insert(Consent{-1, user.id, type, api::now_string(), client_ip, user_agent});
    api::send_json(sock, "201 Created", json{{"id", id}, {"consent_type", type}});
}

template <class Storage>
void handle_gdpr_export(Storage& db, int sock, const User& user) {
    auto sites = db.template get_all<UserSite>(
        sqlite_orm::where(sqlite_orm::c(&UserSite::user_id) == user.id));
    auto consents = db.template get_all<Consent>(
        sqlite_orm::where(sqlite_orm::c(&Consent::user_id) == user.id));

    json j_sites = json::array();
    for (auto& s : sites) j_sites.push_back(site_json(s));
    json j_consents = json::array();
    for (auto& c : consents) {
        j_consents.push_back({{"consent_type", c.consent_type},
                              {"granted_at", c.granted_at},
                              {"ip", c.ip},
                              {"user_agent", c.user_agent}});
    }
    api::ok_json(sock, json{{"user", user_json(user, user_is_admin(db, user))},
                            {"sites", j_sites},
                            {"consents", j_consents},
                            {"exported_at", api::now_string()}});
}

template <class Storage>
void handle_gdpr_delete(Storage& db, int sock, const User& user, const json& payload) {
    std::string password = payload.value("password", "");
    if (!verify_password(password, user.password_hash)) {
        api::error(sock, 403, "password confirmation failed");
        return;
    }
    auto sites = db.template get_all<UserSite>(
        sqlite_orm::where(sqlite_orm::c(&UserSite::user_id) == user.id));
    std::string engine = api::engine_dir();
    for (auto& s : sites) {
        if (!engine.empty() && api::valid_domain(s.domain)) {
            std::error_code ec;
            std::filesystem::remove_all(engine + "/output/" + s.domain, ec);
        }
        db.template remove<UserSite>(s.id);
    }
    db.template remove_all<Consent>(sqlite_orm::where(sqlite_orm::c(&Consent::user_id) == user.id));
    db.template remove_all<CustomDomain>(
        sqlite_orm::where(sqlite_orm::c(&CustomDomain::user_id) == user.id));
    db.template remove_all<PasswordReset>(sqlite_orm::where(sqlite_orm::c(&PasswordReset::user_id) == user.id));
    db.template remove_all<Session>(sqlite_orm::where(sqlite_orm::c(&Session::user_id) == user.id));
    db.template remove<User>(user.id);
    api::ok_json(sock, json{{"message", "account and personal data deleted"}});
}

// --------------------------------------------------------------------------- //
// Router
// --------------------------------------------------------------------------- //
template <class Storage>
bool handle_api(Storage& db, int sock, const std::string& method, const std::string& path,
                const std::string& body, const std::string& auth_token,
                const std::string& client_ip, const std::string& user_agent) {
    if (path.rfind("/api/", 0) != 0) return false;

    json payload = json::object();
    if (!body.empty()) {
        try {
            payload = json::parse(body);
        } catch (...) {
            api::error(sock, 400, "invalid JSON body");
            return true;
        }
    }

    if (path == "/api/register" && method == "POST") {
        handle_register(db, sock, payload, client_ip, user_agent);
        return true;
    }
    if (path == "/api/login" && method == "POST") {
        handle_login(db, sock, payload);
        return true;
    }
    if (path == "/api/password/recovery" && method == "POST") {
        handle_password_recovery(db, sock, payload);
        return true;
    }
    if (path == "/api/password/reset" && method == "POST") {
        handle_password_reset(db, sock, payload);
        return true;
    }
    if (path == "/api/templates" && method == "GET") {
        handle_templates<Storage>(sock);
        return true;
    }

    // ---- Everything below requires an authenticated session. ----
    User user{};
    if (!auth_user(db, auth_token, user)) {
        api::error(sock, 401, "authentication required");
        return true;
    }

    if (path == "/api/me" && method == "GET") {
        api::ok_json(sock, json{{"user", user_json(user, user_is_admin(db, user))}});
        return true;
    }
    if (path == "/api/me" && (method == "PUT" || method == "PATCH")) {
        handle_profile_update(db, sock, user, payload);
        return true;
    }
    if (path == "/api/logout" && method == "POST") {
        handle_logout(db, sock, auth_token);
        return true;
    }
    if (path == "/api/password/change" && method == "POST") {
        handle_password_change(db, sock, user, payload);
        return true;
    }
    if (path == "/api/sites" && method == "GET") {
        auto sites = db.template get_all<UserSite>(
            sqlite_orm::where(sqlite_orm::c(&UserSite::user_id) == user.id));
        json arr = json::array();
        for (auto& s : sites) arr.push_back(site_json(s));
        api::ok_json(sock, arr);
        return true;
    }
    if (path == "/api/sites" && method == "POST") {
        handle_create_site(db, sock, user, payload);
        return true;
    }
    if (path.rfind("/api/sites/", 0) == 0 && method == "DELETE") {
        handle_delete_site(db, sock, user, path.substr(11));
        return true;
    }
    if (path == "/api/domains" && method == "GET") {
        handle_domains_list(db, sock, user);
        return true;
    }
    if (path == "/api/domains" && method == "POST") {
        handle_domain_create(db, sock, user, payload);
        return true;
    }
    if (path.rfind("/api/domains/", 0) == 0 && method == "DELETE") {
        handle_domain_delete(db, sock, user, path.substr(13));
        return true;
    }
    if (path == "/api/agent" && method == "POST") {
        handle_agent(db, sock, user, payload);
        return true;
    }
    if (path == "/api/consents" && method == "GET") {
        handle_consents_list(db, sock, user);
        return true;
    }
    if (path == "/api/consents" && method == "POST") {
        handle_consent_create(db, sock, user, payload, client_ip, user_agent);
        return true;
    }
    if (path == "/api/gdpr/export" && method == "GET") {
        handle_gdpr_export(db, sock, user);
        return true;
    }
    if (path == "/api/gdpr/account" && method == "DELETE") {
        handle_gdpr_delete(db, sock, user, payload);
        return true;
    }

    api::error(sock, 404, "unknown endpoint");
    return true;
}

// Removes expired, single-use password-reset tokens (LGPD retention rule).
template <class Storage>
void run_retention(Storage& db) {
    db.template remove_all<PasswordReset>(
        sqlite_orm::where(sqlite_orm::c(&PasswordReset::expires_at) < api::now_epoch()));
}

} // namespace routes
