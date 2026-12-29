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

#include <sys/file.h>
#include <fstream>
#include "repo.h"

#include "api.h"
#include "store.h"
#include "auth.h"
#include "domain_verify.h"
#include "import_fetch.h"
#include "analytics.h"
#include <openssl/crypto.h>
#include <openssl/hmac.h>
#include <algorithm>
#include <filesystem>
#include <cstring>
#include <netdb.h>
#include <arpa/inet.h>
#include <map>
#include "jobs.h"
#include "abuse.h"
#include "billing.h"
#include "stripe.h"
#include "growth.h"
#include "reports.h"
#include "crm.h"
#include "agent_history.h"
#include "esign.h"
#include "models.h"
#include "core/host_routing.h"
#include "core/multipart.h"

namespace routes {

// Defined in crm_routes.h (included before handle_api); used earlier by the site delete handler and the runner tick.
inline void crm_erase_site_data(const std::string& domain, const std::string& actor, const std::string& role);
inline void crm_tick(store::Handle db);

// The agent's history belongs to the site: it goes with the site (and is not handed to a new owner on a transfer).
inline void agent_history_erase(const std::string& domain) {
    jobs::Db conn;
    if (!conn) return;
    crm::Stmt d(conn.db, "DELETE FROM agent_history WHERE site_domain = ?");
    if (d) { d.text(1, domain); d.run(); }
}
inline void esign_tick(store::Handle db);

using api::json;

constexpr long RESET_TOKEN_TTL_SECONDS = 15 * 60; // 15 minutes (task 2.3)
constexpr long SESSION_TTL_SECONDS = 7 * 24 * 60 * 60; // 7 days

// A valid-looking crypt string used to equalise the work done on a failed login
// when the account does not exist, so login timing does not reveal existence.
// It uses the configured cost, so it takes as long as a real verification.
inline std::string dummy_password_hash() {
    return "$6$rounds=" + std::to_string(password_hash::configured_rounds()) + "$dummyunknownaccount$"
           "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa";
}

// --------------------------------------------------------------------------- //
// Lookups
// --------------------------------------------------------------------------- //
template <class Storage>
bool auth_user(Storage& db, const std::string& token, User& out) {
    if (token.empty()) return false;
    // Sessions are stored hashed, so look up by the hash of the presented token.
    std::string hashed = hash_session_token(token);
    auto sessions = db.template get_all<Session>(
        orm::where(orm::c(&Session::token_hash) == hashed));
    if (sessions.empty()) return false;
    // Expired sessions (and legacy rows with no expires_at) are rejected.
    if (sessions.front().expires_at <= api::now_epoch()) return false;
    // A token works only on the surface that issued it; older tokens (no surface) stay valid.
    if (!host_routing::token_surface_ok(sessions.front().surface)) return false;
    try {
        out = db.template get<User>(sessions.front().user_id);
    } catch (...) {
        return false;
    }
    return !out.username.empty();
}

// Creates a session for `user_id` and returns the plaintext token to hand to
// the client. Only the hash of the token is persisted.
template <class Storage>
std::string issue_session(Storage& db, int user_id) {
    std::string token = api::random_token("tok_");
    db.template replace(Session{hash_session_token(token), user_id,
                                api::now_epoch() + SESSION_TTL_SECONDS,
                                host_routing::request_surface()});
    return token;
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
        orm::where(orm::c(&Role::name) == name));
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
        orm::where(orm::c(&User::username) == login));
    if (!by_name.empty()) {
        out = by_name.front();
        return true;
    }
    if (login.find('@') != std::string::npos) {
        auto by_email = db.template get_all<User>(
            orm::where(orm::c(&User::email) == login));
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

inline std::string customization_mode(const UserSite& s) {
    return s.template_name == "custom" ? "uploaded-static" : "template";
}

inline json site_json(const UserSite& s) {
    return json{{"id", s.id},
                {"name", s.name},
                {"domain", s.domain},
                {"template", s.template_name},
                {"customization_mode", customization_mode(s)},
                {"created_at", s.created_at},
                {"view_url", "/site/" + s.domain + "/index.html"}};
}

template <class Storage>
bool find_site(Storage& db, const std::string& domain, UserSite& out) {
    auto sites = db.template get_all<UserSite>(
        orm::where(orm::c(&UserSite::domain) == domain));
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

// The www alias of a custom domain: served and certified automatically, the owner only has to point DNS.
inline json www_json(const CustomDomain& d) {
    bool applies = d.verification_method != "platform" && domain_verify::www_alias_apex(d.domain).empty();
    return json{{"enabled", applies}, {"host", applies ? "www." + d.domain : std::string()}};
}

inline json custom_domain_json(const CustomDomain& d, const std::string& site_domain) {
    // The TXT record the owner must publish, and the verification state.
    json verification{{"status", d.verification_status},
                      {"method", d.verification_method},
                      {"verified_at", d.verified_at},
                      {"last_checked_at", d.last_checked_at},
                      {"record", {{"name", domain_verify::record_name(d.domain)},
                                  {"type", "TXT"},
                                  {"value", d.verification_token}}}};
    return json{{"id", d.id},
                {"domain", d.domain},
                {"site_id", d.site_id},
                {"site_domain", site_domain},
                {"created_at", d.created_at},
                {"served", domain_verify::servable(d.verification_status, d.grace_until, api::now_epoch())},
                {"verification", verification},
                {"www", www_json(d)}};
}

// --------------------------------------------------------------------------- //
// Handlers
// --------------------------------------------------------------------------- //
// Every account gets a subscription. Until billing is switched on, new accounts stay on the internal legacy
// plan (openspec: add-billing-and-reseller, 1.2), so entitlements always have a plan to read.
inline void assign_legacy_subscription(long long account_id) {
    jobs::Db queue;
    if (!queue) return;
    store::Stmt st;
    st.prepare(queue.db, "INSERT INTO subscriptions (account_id, plan_version_id, status, period_start, period_end, provider, created_at, updated_at)"
        " SELECT ?, v.id, 'active', " + store::sql::now() + ", '9999-12-31 23:59:59', 'none', " + store::sql::now() + ", " + store::sql::now() + ""
        " FROM plans p JOIN plan_versions v ON v.plan_id = p.id AND v.version = 1"
        " WHERE p.code = 'legacy' AND NOT EXISTS (SELECT 1 FROM subscriptions WHERE account_id = ?)");
    st.bind(1, account_id);
    st.bind(2, account_id);
    st.run();
    st.finalize();
}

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
        orm::where(orm::c(&User::username) == username));
    if (!existing.empty()) {
        api::error(sock, 409, "username already taken");
        return;
    }
    if (!email.empty()) {
        auto by_email = db.template get_all<User>(
            orm::where(orm::c(&User::email) == email));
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

    std::string salt = api::random_salt();
    User user{-1, username, hash_password(password, salt), salt, role_id, email, api::now_string()};
    int user_id = 0;
    try {
        user_id = db.insert(user);
    } catch (const orm::Conflict&) {
        // A concurrent request registered the same username or email between the check above and this insert.
        api::error(sock, 409, "username or email already registered");
        return;
    }
    assign_legacy_subscription(user_id);
    {
        jobs::Db growth_db;
        if (growth_db) {
            growth::attribute_signup(growth_db.db, user_id, email, payload.value("ref", ""));
            growth::attribute_affiliate(growth_db.db, user_id, email, payload.value("aff", ""));
        }
    }

    // LGPD: record the consent given at registration.
    db.insert(Consent{-1, user_id, "terms_privacy", api::now_string(), client_ip, user_agent});

    std::string token = issue_session(db, user_id);

    api::send_json(sock, "201 Created",
                   json{{"token", token},
                        {"user", user_json(User{user_id, username, "", "", role_id, email, user.created_at}, false)}});
}

template <class Storage>
void handle_login(Storage& db, int sock, const json& payload) {
    std::string login = payload.value("username", payload.value("email", ""));
    std::string password = payload.value("password", "");

    User user{};
    if (!find_user_by_login(db, login, user)) {
        // Do the same hashing work as a real verify so a missing account is not
        // distinguishable from a wrong password by timing, and reply uniformly.
        verify_password(password, dummy_password_hash());
        api::error(sock, 401, "invalid credentials");
        return;
    }
    bool needs_rehash = false;
    if (!password_hash::verify_and_needs_rehash(password, user.password_hash, needs_rehash)) {
        api::error(sock, 401, "invalid credentials");
        return;
    }

    // Transparently upgrade accounts still on the legacy shared salt: we now
    // have the plaintext password, so re-hash it with a fresh per-account salt.
    if (!user.password_salt.has_value()) {
        std::string salt = api::random_salt();
        user.password_hash = hash_password(password, salt);
        user.password_salt = salt;
        db.update(user);
    } else if (needs_rehash) {
        // Task 2.2: the password was right but the hash was made with fewer
        // rounds than configured. Store the stronger hash now, while the
        // plaintext is at hand. Done once per account, on success only.
        user.password_hash = hash_password(password, *user.password_salt);
        db.update(user);
    }

    std::string token = issue_session(db, user.id);
    api::ok_json(sock, json{{"token", token},
                            {"user", user_json(user, user_is_admin(db, user))}});
}

template <class Storage>
void handle_logout(Storage& db, int sock, const std::string& token) {
    if (!token.empty()) {
        db.template remove_all<Session>(
            orm::where(orm::c(&Session::token_hash) == hash_session_token(token)));
    }
    api::ok_json(sock, json{{"message", "logged out"}});
}

template <class Storage>
void handle_password_recovery(Storage& db, int sock, const json& payload) {
    std::string login = payload.value("username", payload.value("email", ""));
    const char* generic = "if the account exists, a recovery link was issued";

    User user{};
    if (!find_user_by_login(db, login, user)) {
        // Uniform reply: never reveal whether the account exists.
        api::ok_json(sock, json{{"message", generic}});
        return;
    }

    std::string token = api::random_token("rst_");

    // Issuing a new token invalidates every earlier unused token for the account,
    // so only the most recent link works (task 2.3).
    auto outstanding = db.template get_all<PasswordReset>(
        orm::where(orm::c(&PasswordReset::user_id) == user.id &&
                          orm::c(&PasswordReset::used) == 0));
    for (auto& old : outstanding) {
        old.used = 1;
        old.used_at = api::now_string();
        db.update(old);
    }

    // Only the hash of the token is persisted; the plaintext leaves this function
    // through the mailer or the dev-mode response and nowhere else.
    db.insert(PasswordReset{-1, user.id, "", hash_reset_token(token), api::now_epoch() + RESET_TOKEN_TTL_SECONDS,
                            0, api::now_string(), ""});

    json response = {{"message", generic}};
    const std::string reset_path = "/admin/index.html#/reset/" + token;

    if (api::dev_mode()) {
        response["token"] = token;
        response["reset_path"] = reset_path;
    } else {
        // Try to send recovery email via SMTP if the account has an email address.
        // Never leak the token in logs or response. Failures are logged generically.
        if (!user.email.empty()) {
            std::string engine = api::engine_dir();
            if (!engine.empty()) {
                std::string mailer = engine + "/mailer.py";
                std::string body = "Use o link abaixo para redefinir sua senha (válido por 15 minutos):\n"
                                   + reset_path + "\n\nSe você não solicitou esta recuperação, ignore este e-mail.";
                int rc = -1;
                api::run_process({"python3", mailer, "--to", user.email,
                                  "--subject", "Recuperação de senha", "--body", body},
                                 10, rc);
                if (rc != 0) {
                    std::cerr << "password recovery email delivery failed (code " << rc << ")" << std::endl;
                }
            } else {
                std::cerr << "password recovery email delivery failed (engine dir unavailable)" << std::endl;
            }
        } else {
            // No email configured on the account; cannot deliver out-of-band.
            std::cerr << "password recovery email delivery skipped (no email for user)" << std::endl;
        }
    }

    api::ok_json(sock, response);
}

template <class Storage>
void handle_password_reset(Storage& db, int sock, const json& payload) {
    std::string token = payload.value("token", "");
    std::string password = payload.value("password", "");
    if (token.empty() || !api::valid_password(password)) {
        api::error(sock, 400, "token and a password of at least 8 characters are required");
        return;
    }
    // Unknown, expired and already-used tokens get the same answer, so the reply
    // does not reveal which case applied (task 2.5).
    const char* rejected = "invalid or expired recovery token";
    auto resets = db.template get_all<PasswordReset>(
        orm::where(orm::c(&PasswordReset::token_hash) == hash_reset_token(token)));
    if (resets.empty()) {
        api::error(sock, 400, rejected);
        return;
    }
    PasswordReset reset = resets.front();
    if (reset.used || reset.expires_at < api::now_epoch()) {
        api::error(sock, 400, rejected);
        return;
    }
    User user{};
    try {
        user = db.template get<User>(reset.user_id);
    } catch (...) {
        api::error(sock, 400, rejected);
        return;
    }

    // Spend the token atomically. The UPDATE only matches while the token is
    // unused, and it records a unique claim value. Two concurrent requests may
    // both run the UPDATE, but only one claim value ends up stored, so only the
    // request whose claim is in the row proceeds.
    const std::string claim = api::now_string() + " " + api::random_salt();
    db.template update_all(
        orm::set(orm::c(&PasswordReset::used) = 1,
                        orm::c(&PasswordReset::used_at) = claim),
        orm::where(orm::c(&PasswordReset::id) == reset.id &&
                          orm::c(&PasswordReset::used) == 0));
    PasswordReset claimed = db.template get<PasswordReset>(reset.id);
    if (claimed.used_at != claim) {
        api::error(sock, 400, rejected);
        return;
    }

    std::string new_salt = api::random_salt();
    user.password_hash = hash_password(password, new_salt);
    user.password_salt = new_salt;
    db.update(user);

    // Invalidate every existing session for that account.
    db.template remove_all<Session>(orm::where(orm::c(&Session::user_id) == reset.user_id));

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
    std::string new_salt = api::random_salt();
    updated.password_hash = hash_password(next, new_salt);
    updated.password_salt = new_salt;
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
            orm::where(orm::c(&User::username) == username));
        if (!clash.empty()) {
            api::error(sock, 409, "username already taken");
            return;
        }
    }
    if (!email.empty() && email != user.email) {
        auto clash = db.template get_all<User>(
            orm::where(orm::c(&User::email) == email));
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

inline void send_refusal(int sock, const billing::Refusal& r) {
    std::string status = r.status == 402 ? "402 Payment Required" : "403 Forbidden";
    api::send_json(sock, status, json{{"error", r.message}, {"code", r.code}});
}

// Runs one limit check against the account's plan. Writes the refusal and returns false when blocked.
inline bool billing_gate(store::Handle db, int sock, long long account, const std::string& metric, long long current,
                         long long amount = 1) {
    billing::Refusal refusal;
    if (billing::allowed(db, account, metric, current, amount, refusal)) return true;
    send_refusal(sock, refusal);
    return false;
}

template <class Storage>
long long owned_sites(Storage& db, const User& user) {
    return static_cast<long long>(db.template count<UserSite>(orm::where(orm::c(&UserSite::user_id) == user.id)));
}

template <class Storage>
long long owned_domains(Storage& db, const User& user) {
    // Free platform subdomains do not count against the custom-domain limit.
    return static_cast<long long>(db.template count<CustomDomain>(orm::where(
        orm::c(&CustomDomain::user_id) == user.id &&
        orm::c(&CustomDomain::verification_method) != "platform")));
}

// Picks a free domain for `site` and inserts its row in one step: the unique index on user_sites.domain settles a
// race between concurrent requests, so two sites never share a domain. A name already used (in the table or as a
// leftover directory of a deleted site) moves on to "-2", "-3", ... On success site.domain and site.id are set.
template <class Storage>
bool reserve_site(Storage& db, UserSite& site, const std::string& base, const std::string& engine) {
    std::string domain = base;
    for (int i = 2; i < 200; ++i) {
        std::error_code ec;
        if (!std::filesystem::exists(engine + "/output/" + domain, ec)) {
            site.domain = domain;
            try {
                site.id = db.insert(site);
                return true;
            } catch (const orm::Conflict&) {
                // taken by a concurrent request (or already in use): try the next name
            }
        }
        domain = base + "-" + std::to_string(i);
    }
    return false;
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

    {
        // Plan limit for sites (openspec: add-billing-and-reseller, 3.2).
        jobs::Db queue;
        if (!queue) { api::error(sock, 500, "billing is not available"); return; }
        if (!billing_gate(queue.db, sock, user.id, "sites", owned_sites(db, user))) return;
    }

    // Derive a unique, DNS-safe domain owned by this user. The row is inserted first: the unique index, not a
    // check followed by an insert, decides between concurrent requests for the same name.
    std::string base = api::slugify(name) + "-u" + std::to_string(user.id);
    UserSite site{-1, user.id, name, base, tpl, api::now_string(), 1};
    if (!reserve_site(db, site, base, engine)) {
        api::error(sock, 409, "could not reserve a domain for this site, try again");
        return;
    }
    const std::string domain = site.domain;

    int rc = -1;
    std::string out = api::run_process({"python3", engine + "/site_render.py", "instantiate",
                                        "--template", tpl, "--domain", domain,
                                        "--output", engine + "/output"},
                                       60, rc);
    if (rc != 0 || !std::filesystem::exists(engine + "/output/" + domain + "/index.html")) {
        db.template remove<UserSite>(site.id);   // release the reserved domain
        api::error(sock, 500, "failed to instantiate template: " + out);
        return;
    }

    { jobs::Db badge_db; if (badge_db) growth::queue_badge_refresh(badge_db.db, user.id); }

    api::send_json(sock, "201 Created", json{{"site", site_json(site)}});
}

// POST /api/sites/upload — create a static site with uploaded HTML/CSS/JS and optional custom domain
template <class Storage>
void handle_upload_site(Storage& db, int sock, const User& user, const json& payload) {
    std::string name = payload.value("name", "");
    std::string custom_domain = lowercase(payload.value("custom_domain", ""));
    if (name.empty() || name.size() > 64) {
        api::error(sock, 400, "site name is required (max 64 characters)");
        return;
    }
    if (!payload.contains("files") || !payload["files"].is_array() || payload["files"].empty()) {
        api::error(sock, 400, "files array is required and must not be empty");
        return;
    }

    std::string engine = api::engine_dir();
    if (engine.empty()) {
        api::error(sock, 500, "site engine is not available");
        return;
    }

    // Check plan limits
    {
        jobs::Db queue;
        if (!queue) { api::error(sock, 500, "billing is not available"); return; }
        if (!billing_gate(queue.db, sock, user.id, "sites", owned_sites(db, user))) return;

        if (!custom_domain.empty()) {
            billing::Entitlements e = billing::load_entitlements(queue.db, user.id);
            if (!billing::feature_enabled(e, "custom_domains") && billing::enforcing()) {
                api::send_json(sock, "403 Forbidden", json{{"error", "custom domains are not part of this plan"},
                                                           {"code", "plan_feature_unavailable"}});
                return;
            }
            if (!billing_gate(queue.db, sock, user.id, "custom_domains", owned_domains(db, user))) return;
        }
    }

    // If custom domain is requested, validate it early
    if (!custom_domain.empty()) {
        if (custom_domain.find('.') == std::string::npos || !api::valid_domain(custom_domain)) {
            api::error(sock, 400, "invalid custom domain");
            return;
        }
        auto clash = db.template get_all<CustomDomain>(
            orm::where(orm::c(&CustomDomain::domain) == custom_domain));
        if (!clash.empty()) {
            api::error(sock, 409, "custom domain already bound");
            return;
        }
        auto site_clash = db.template get_all<UserSite>(
            orm::where(orm::c(&UserSite::domain) == custom_domain));
        if (!site_clash.empty()) {
            api::error(sock, 409, "custom domain already bound");
            return;
        }
    }

    // Run security validator script
    int val_rc = -1;
    json val_in = json{{"files", payload["files"]}};
    std::string val_out = api::run_process({"python3", engine + "/site_upload_validator.py"},
                                          30, val_rc, 5 * 1024 * 1024, val_in.dump());
    if (val_rc != 0 || val_out.empty()) {
        std::string err_msg = "validation failed";
        try {
            json resp = json::parse(val_out);
            if (resp.contains("error")) err_msg = resp["error"].get<std::string>();
        } catch (...) {
            if (!val_out.empty()) err_msg = val_out;
        }
        api::error(sock, 400, err_msg);
        return;
    }

    json val_result;
    try {
        val_result = json::parse(val_out);
    } catch (...) {
        api::error(sock, 500, "failed to parse validator response");
        return;
    }

    if (!val_result.value("valid", false) || !val_result.contains("sanitized_files")) {
        api::error(sock, 400, val_result.value("error", "invalid files"));
        return;
    }

    // Reserve site domain
    std::string base = api::slugify(name) + "-u" + std::to_string(user.id);
    UserSite site{-1, user.id, name, base, "custom", api::now_string(), 1};
    if (!reserve_site(db, site, base, engine)) {
        api::error(sock, 409, "could not reserve a domain for this site, try again");
        return;
    }
    const std::string domain = site.domain;

    // One publisher per site across processes and nodes (openspec: publish-uploaded-sites-as-releases, D3).
    jobs::Db lock_conn;
    locks::Lease lease;
    if (lock_conn) {
        lease = locks::acquire(lock_conn.db, "site:" + domain, locks::owner_id(), jobs::lease_seconds());
        if (!lease.held && !lease.error) {
            db.template remove<UserSite>(site.id);  // release the reserved domain
            api::error(sock, 409, "site is being published by another node");
            return;
        }
    }
    jobs::export_fence(lease);

    // The engine writes the sanitized files to staging, swaps them in atomically and, when releases
    // are enabled, publishes them as a release so every node serves the same site.
    int write_rc = -1;
    std::string target_dir = engine + "/output/" + domain;
    json write_in = json{{"output_root", engine + "/output"}, {"domain", domain},
                         {"files", val_result["sanitized_files"]}};
    std::string write_out = api::run_process({"python3", engine + "/site_agent.py", "publish-static"},
                                             120, write_rc, 512 * 1024, write_in.dump());
    jobs::clear_fence();
    if (lease.held) locks::release(lock_conn.db, lease);

    json write_result = json::object();
    try { write_result = json::parse(write_out); } catch (...) {}
    bool write_ok = write_rc == 0 && write_result.value("ok", false) &&
                    std::filesystem::exists(target_dir + "/index.html");
    if (!write_ok) {
        std::error_code ec;
        std::filesystem::remove_all(target_dir, ec);
        db.template remove<UserSite>(site.id);
        std::string err = write_result.value("error", write_out.empty() ? "failed to write site files" : write_out);
        api::error(sock, 500, err);
        return;
    }

    // Handle custom domain binding if requested
    json domain_resp = nullptr;
    if (!custom_domain.empty()) {
        CustomDomain binding{};
        binding.id = -1;
        binding.user_id = user.id;
        binding.site_id = site.id;
        binding.domain = custom_domain;
        binding.created_at = api::now_string();
        binding.verification_status = domain_verify::kStatusPending;
        binding.verification_token = api::random_token("");
        binding.verification_method = "dns_txt";
        binding.verified_at = "";
        binding.last_checked_at = "";
        binding.grace_until = 0;
        binding.id = db.insert(binding);
        domain_resp = custom_domain_json(binding, site.domain);
    }

    { jobs::Db badge_db; if (badge_db) growth::queue_badge_refresh(badge_db.db, user.id); }

    json res = json{{"site", site_json(site)}};
    if (write_result.contains("release_id")) res["release_id"] = write_result["release_id"];
    if (write_result.contains("release_error")) res["release_error"] = write_result["release_error"];
    if (domain_resp != nullptr) {
        res["domain"] = domain_resp;
    }
    api::send_json(sock, "201 Created", res);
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
    // With releases enabled, remove the pointer and releases first: otherwise a node that syncs
    // afterwards would materialize the deleted site again (openspec: publish-uploaded-sites-as-releases, D5).
    if (!engine.empty() && api::valid_domain(site.domain) && api::env_flag("RELEASES_ENABLED", false)) {
        int rc = -1;
        std::string out = api::run_process({"python3", engine + "/release_store.py", "--output", engine + "/output",
                                            "remove", "--site", site.domain}, 60, rc, 256 * 1024);
        if (rc != 0) {
            api::error(sock, 500, "could not remove the site releases: " + out);
            return;
        }
    }
    if (!engine.empty() && api::valid_domain(site.domain)) {
        std::error_code ec;
        std::filesystem::remove_all(engine + "/output/" + site.domain, ec);
    }
    db.template remove_all<CustomDomain>(
        orm::where(orm::c(&CustomDomain::site_id) == site.id));
    db.template remove<UserSite>(site.id);
    crm_erase_site_data(site.domain, std::to_string(user.id), user_is_admin(db, user) ? "admin" : "owner");
    agent_history_erase(site.domain);
    api::ok_json(sock, json{{"message", "site deleted"}});
}

// GET /api/domains — the caller's custom-domain bindings plus the DNS targets
// the panel needs to render the A/CNAME instructions.
template <class Storage>
void handle_domains_list(Storage& db, int sock, const User& user) {
    auto bindings = db.template get_all<CustomDomain>(
        orm::where(orm::c(&CustomDomain::user_id) == user.id));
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
// Claims <label>.<platform base domain> for a site (openspec: add-host-based-routing, 3.1-3.2). The
// platform controls that zone, so the binding is verified at once and never checked through DNS.
template <class Storage>
void handle_platform_subdomain_claim(Storage& db, int sock, const User& user, const std::string& domain,
                                     const std::string& label, const std::string& site_domain) {
    if (!host_routing::valid_label(label) || host_routing::is_reserved_label(label)) {
        api::error(sock, 400, "subdomain is not available");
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
        orm::where(orm::c(&CustomDomain::domain) == domain));
    if (!clash.empty()) {
        api::error(sock, 409, "subdomain already in use");
        return;
    }
    // One free subdomain per site: release the current one before claiming another.
    auto existing = db.template get_all<CustomDomain>(orm::where(
        orm::c(&CustomDomain::site_id) == site.id &&
        orm::c(&CustomDomain::verification_method) == "platform"));
    if (!existing.empty()) {
        api::error(sock, 409, "this site already has a platform subdomain");
        return;
    }
    CustomDomain binding{};
    binding.id = -1;
    binding.user_id = site.user_id;
    binding.site_id = site.id;
    binding.domain = domain;
    binding.created_at = api::now_string();
    binding.verification_status = domain_verify::kStatusVerified;
    binding.verification_token = "";
    binding.verification_method = "platform";
    binding.verified_at = api::now_string();
    binding.last_checked_at = "";
    binding.grace_until = 0;
    binding.id = db.insert(binding);
    api::send_json(sock, "201 Created", json{{"domain", custom_domain_json(binding, site.domain)}});
}

// POST /api/domains — bind a domain/subdomain to a site the caller owns.
template <class Storage>
void handle_domain_create(Storage& db, int sock, const User& user, const json& payload) {
    {
        // Free platform subdomains are handled before the custom-domain plan checks.
        std::string requested = lowercase(payload.value("domain", ""));
        std::string suffix = "." + host_routing::base_domain();
        bool under_base = requested.size() > suffix.size() &&
                          requested.compare(requested.size() - suffix.size(), suffix.size(), suffix) == 0;
        if (requested == host_routing::base_domain() || under_base) {
            std::string label = host_routing::platform_label(requested);
            if (label.empty()) {
                api::error(sock, 400, "invalid domain");  // the base itself or a nested name
                return;
            }
            handle_platform_subdomain_claim(db, sock, user, requested, label, payload.value("site_domain", ""));
            return;
        }
    }
    {
        // Plan limit and feature for custom domains (openspec: add-billing-and-reseller, 3.2).
        jobs::Db queue;
        if (!queue) { api::error(sock, 500, "billing is not available"); return; }
        billing::Entitlements e = billing::load_entitlements(queue.db, user.id);
        if (!billing::feature_enabled(e, "custom_domains") && billing::enforcing()) {
            api::send_json(sock, "403 Forbidden", json{{"error", "custom domains are not part of this plan"},
                                                       {"code", "plan_feature_unavailable"}});
            return;
        }
        if (!billing_gate(queue.db, sock, user.id, "custom_domains", owned_domains(db, user))) return;
    }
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
        orm::where(orm::c(&CustomDomain::domain) == domain));
    if (!clash.empty()) {
        api::error(sock, 409, "domain already bound");
        return;
    }

    // A new binding is pending until the owner publishes the TXT token. It is not
    // served before that, whatever DNS says (task 1.2).
    CustomDomain binding{};
    binding.id = -1;
    binding.user_id = user.id;
    binding.site_id = site.id;
    binding.domain = domain;
    binding.created_at = api::now_string();
    binding.verification_status = domain_verify::kStatusPending;
    binding.verification_token = api::random_token("");
    binding.verification_method = "dns_txt";
    binding.verified_at = "";
    binding.last_checked_at = "";
    binding.grace_until = 0;
    binding.id = db.insert(binding);
    api::send_json(sock, "201 Created",
                   json{{"domain", custom_domain_json(binding, site.domain)}});
}

// DELETE /api/domains/{domain} — remove a binding the caller owns.
template <class Storage>
void handle_domain_delete(Storage& db, int sock, const User& user, const std::string& raw_domain) {
    std::string domain = lowercase(raw_domain);
    auto bindings = db.template get_all<CustomDomain>(
        orm::where(orm::c(&CustomDomain::domain) == domain));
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

// --------------------------------------------------------------------------- //
// Domain ownership verification (domain_verify.h)
// --------------------------------------------------------------------------- //
template <class Storage>
void record_domain_audit(Storage& db, const std::string& domain, const std::string& action,
                         int actor_user_id, const std::string& reason) {
    db.insert(DomainAudit{-1, domain, action, actor_user_id, reason, api::now_string()});
}

// Queues a re-render of the site that owns this custom domain (openspec: add-growth-features, 3.5). The
// runner processes the queue; nothing here forks, so the master can call it from its re-check thread.
template <class Storage>
void queue_site_refresh(Storage& db, const CustomDomain& d, const std::string& action) {
    std::string site_domain;
    try {
        site_domain = db.template get<UserSite>(d.site_id).domain;
    } catch (...) {
        return;  // the site is gone; nothing to refresh
    }
    jobs::Db queue;
    if (!queue) return;
    store::Stmt st;
    st.prepare(queue.db, "INSERT INTO site_refresh (site_domain, custom_domain, action, created_at) VALUES (?,?,?,?)");
    std::string now = api::now_string();
    st.bind(1, site_domain);
    st.bind(2, d.domain);
    st.bind(3, action);
    st.bind(4, now);
    st.run();
    st.finalize();
}

// Runs one TXT check and applies the outcome to the binding. A verified domain
// whose record disappears becomes failed (lost ownership). A pending domain stays
// pending until the record appears. A DNS failure keeps the previous state.
// Returns the coarse result for the caller: published, missing or unavailable.
template <class Storage>
std::string apply_dns_check(Storage& db, CustomDomain& d) {
    // The platform zone is ours: a platform subdomain has no TXT record to check.
    if (d.verification_method == "platform") return "published";
    d.last_checked_at = api::now_string();
    const std::string before = d.verification_status;
    domain_verify::Check result = domain_verify::check_token(d.domain, d.verification_token);
    std::string outcome;
    switch (result) {
        case domain_verify::Check::Published:
            outcome = "published";
            if (d.verification_status != domain_verify::kStatusVerified) {
                d.verification_status = domain_verify::kStatusVerified;
                d.verification_method = "dns_txt";
                d.verified_at = api::now_string();
                record_domain_audit(db, d.domain, "dns_verified", 0, "");
            }
            break;
        case domain_verify::Check::Missing:
            outcome = "missing";
            if (d.verification_status == domain_verify::kStatusVerified) {
                d.verification_status = domain_verify::kStatusFailed;
                record_domain_audit(db, d.domain, "dns_lost", 0, "token no longer published");
            }
            break;
        case domain_verify::Check::Unavailable:
            outcome = "unavailable";
            break;
    }
    db.update(d);
    if (before != d.verification_status) {
        if (d.verification_status == domain_verify::kStatusVerified) queue_site_refresh(db, d, "verified");
        else if (before == domain_verify::kStatusVerified) queue_site_refresh(db, d, "revoked");
    }
    return outcome;
}

// POST /api/domains/{domain}/verify — the owner (or an admin) asks for an
// immediate check. Answered with 202 and the current state; the lookup itself is
// bounded by the resolver timeout and rate-limited per domain.
template <class Storage>
void handle_domain_verify(Storage& db, int sock, const User& user, const std::string& raw_domain) {
    std::string domain = lowercase(raw_domain);
    auto bindings = db.template get_all<CustomDomain>(
        orm::where(orm::c(&CustomDomain::domain) == domain));
    if (bindings.empty()) {
        api::error(sock, 404, "domain not found");
        return;
    }
    CustomDomain d = bindings.front();
    if (d.user_id != user.id && !user_is_admin(db, user)) {
        api::error(sock, 403, "you do not own this domain");
        return;
    }
    if (!api::rate_limit_allow("domain-verify:" + domain)) {
        api::send_json(sock, "429 Too Many Requests", json{{"error", "too many verification attempts"}});
        return;
    }
    std::string outcome = apply_dns_check(db, d);
    std::string site_domain;
    try {
        site_domain = db.template get<UserSite>(d.site_id).domain;
    } catch (...) {
    }
    api::send_json(sock, "202 Accepted",
                   json{{"result", outcome}, {"domain", custom_domain_json(d, site_domain)}});
}

// POST /api/domains/{domain}/www-check — tells the owner whether www.<domain> already points to the platform.
// Only DNS is looked at: the certificate is issued by the proxy on the first HTTPS request.
template <class Storage>
void handle_domain_www_check(Storage& db, int sock, const User& user, const std::string& raw_domain) {
    std::string domain = lowercase(raw_domain);
    auto bindings = db.template get_all<CustomDomain>(orm::where(orm::c(&CustomDomain::domain) == domain));
    if (bindings.empty()) {
        api::error(sock, 404, "domain not found");
        return;
    }
    const CustomDomain& d = bindings.front();
    if (d.user_id != user.id && !user_is_admin(db, user)) {
        api::error(sock, 403, "you do not own this domain");
        return;
    }
    if (!www_json(d)["enabled"].get<bool>()) {
        api::error(sock, 400, "www is not available for this domain");
        return;
    }
    if (!api::rate_limit_allow("www-check:" + domain)) {
        api::send_json(sock, "429 Too Many Requests", json{{"error", "too many verification attempts"}});
        return;
    }
    const std::string host = "www." + domain;
    const char* target_ip = std::getenv("EDGE_PUBLIC_IP");
    std::string expected = target_ip ? target_ip : "";
    std::string result = "missing";
    addrinfo hints{};
    hints.ai_family = AF_INET;
    hints.ai_socktype = SOCK_STREAM;
    addrinfo* found = nullptr;
    int rc = getaddrinfo(host.c_str(), nullptr, &hints, &found);
    if (rc == 0) {
        result = expected.empty() ? "dns_ok" : "wrong_target";
        for (addrinfo* a = found; a; a = a->ai_next) {
            char buf[INET_ADDRSTRLEN] = {0};
            auto* in = reinterpret_cast<sockaddr_in*>(a->ai_addr);
            if (inet_ntop(AF_INET, &in->sin_addr, buf, sizeof(buf)) && !expected.empty() && expected == buf) {
                result = "dns_ok";
                break;
            }
        }
        freeaddrinfo(found);
    } else if (rc == EAI_AGAIN || rc == EAI_SYSTEM) {
        result = "unavailable";
    }
    bool served = domain_verify::servable(d.verification_status, d.grace_until, api::now_epoch());
    api::send_json(sock, "200 OK",
                   json{{"result", result}, {"host", host}, {"domain_served", served},
                        {"expected", {{"a_record", expected}, {"cname", std::getenv("EDGE_PUBLIC_HOST") ? std::getenv("EDGE_PUBLIC_HOST") : ""}}}});
}

// POST /api/admin/domains/{domain}/verify|revoke — administrative override. A
// reason is required and every override is written to the audit trail. The
// one-site-per-domain rule still holds: the binding itself is not changed.
template <class Storage>
void handle_domain_override(Storage& db, int sock, const User& user, const std::string& raw_domain,
                            const std::string& action, const json& payload) {
    if (!user_is_admin(db, user)) {
        api::error(sock, 403, "administrator required");
        return;
    }
    std::string reason = payload.value("reason", "");
    if (reason.empty()) {
        api::error(sock, 400, "reason is required");
        return;
    }
    std::string domain = lowercase(raw_domain);
    auto bindings = db.template get_all<CustomDomain>(
        orm::where(orm::c(&CustomDomain::domain) == domain));
    if (bindings.empty()) {
        api::error(sock, 404, "domain not found");
        return;
    }
    CustomDomain d = bindings.front();
    const std::string before = d.verification_status;
    d.verification_method = "admin";
    if (action == "verify") {
        d.verification_status = domain_verify::kStatusVerified;
        d.verified_at = api::now_string();
        record_domain_audit(db, domain, "verify_override", user.id, reason);
    } else {
        d.verification_status = domain_verify::kStatusFailed;
        record_domain_audit(db, domain, "revoke", user.id, reason);
    }
    db.update(d);
    if (before != d.verification_status) {
        if (d.verification_status == domain_verify::kStatusVerified) queue_site_refresh(db, d, "verified");
        else if (before == domain_verify::kStatusVerified) queue_site_refresh(db, d, "revoked");
    }
    std::string site_domain;
    try {
        site_domain = db.template get<UserSite>(d.site_id).domain;
    } catch (...) {
    }
    api::ok_json(sock, json{{"domain", custom_domain_json(d, site_domain)}});
}

// Periodic re-check of verified domains, run by the master (task 1.5). Only
// verified bindings are touched; a missing record marks them failed.
template <class Storage>
int recheck_verified_domains(Storage& db) {
    auto verified = db.template get_all<CustomDomain>(
        orm::where(orm::c(&CustomDomain::verification_status) == domain_verify::kStatusVerified));
    int checked = 0;
    for (auto& d : verified) {
        apply_dns_check(db, d);
        ++checked;
    }
    return checked;
}

// Gives legacy bindings (sentinel grace_until = 1, set by migration 012) their
// real deadline. Runs at boot, so the grace period is measured from this deploy.
template <class Storage>
void start_legacy_grace(Storage& db) {
    auto legacy = db.template get_all<CustomDomain>(
        orm::where(orm::c(&CustomDomain::grace_until) == 1));
    long deadline = api::now_epoch() + domain_verify::grace_seconds();
    for (auto& d : legacy) {
        d.grace_until = deadline;
        db.update(d);
    }
}

// Answer for Caddy's on-demand TLS "ask" (openspec: add-host-based-routing, 5.1): a certificate may be
// issued only for the panel hosts, an assigned platform subdomain, or a custom domain that is served.
template <class Storage>
bool tls_ask_allowed(Storage& db, const std::string& raw_host) {
    std::string host = host_routing::normalize_host(raw_host);
    if (host.empty() || !api::valid_domain(host)) return false;
    if (host == host_routing::admin_host() || host == host_routing::user_host()) return true;
    auto bindings = db.template get_all<CustomDomain>(
        orm::where(orm::c(&CustomDomain::domain) == host));
    if (bindings.empty()) {
        // www.<domain> follows the binding of <domain>.
        std::string apex = domain_verify::www_alias_apex(host);
        if (!apex.empty()) {
            bindings = db.template get_all<CustomDomain>(orm::where(orm::c(&CustomDomain::domain) == apex));
        }
    }
    if (bindings.empty()) return false;
    const CustomDomain& b = bindings.front();
    return domain_verify::servable(b.verification_status, b.grace_until, api::now_epoch());
}

// Boot-time clean-up of bindings under the platform base domain (openspec: add-host-based-routing, 3.4).
// Before platform subdomains existed, such a binding went through the TXT flow and could never verify.
// A valid, unreserved single label becomes a platform subdomain (verified, no DNS check); a reserved
// or malformed one is marked failed so it stops being served, and is reported for the operator.
// Returns the number of bindings changed. Bindings already marked "platform" are left alone.
template <class Storage>
int migrate_platform_domains(Storage& db) {
    std::string suffix = "." + host_routing::base_domain();
    int changed = 0;
    for (auto& d : db.template get_all<CustomDomain>()) {
        if (d.verification_method == "platform") continue;
        if (d.domain.size() <= suffix.size() ||
            d.domain.compare(d.domain.size() - suffix.size(), suffix.size(), suffix) != 0) continue;
        std::string label = host_routing::platform_label(d.domain);
        if (!label.empty() && !host_routing::is_reserved_label(label)) {
            d.verification_status = domain_verify::kStatusVerified;
            d.verification_method = "platform";
            d.verification_token = "";
            d.verified_at = api::now_string();
            d.grace_until = 0;
            record_domain_audit(db, d.domain, "platform_backfill", 0, "moved to platform subdomain");
        } else {
            d.verification_status = domain_verify::kStatusFailed;
            d.grace_until = 0;
            std::cerr << "host-routing: binding '" << d.domain << "' (site " << d.site_id
                      << ") uses a reserved or invalid label under the platform domain; rename it\n";
            record_domain_audit(db, d.domain, "platform_reserved", 0, "reserved or invalid label");
        }
        db.update(d);
        ++changed;
    }
    return changed;
}

// --------------------------------------------------------------------------- //
// Structured content editor (openspec: add-site-content-editor)
// --------------------------------------------------------------------------- //
// Engine call for the editor: argv is fixed, the payload travels on stdin.
inline int content_engine_timeout_seconds() { return 60; }

// Owner (or admin) check shared by both editor endpoints. Returns false after
// writing the error response.
template <class Storage>
bool content_site_for(Storage& db, int sock, const User& user, const std::string& domain, UserSite& site) {
    if (!find_site(db, domain, site)) {
        api::error(sock, 404, "site not found");
        return false;
    }
    if (site.user_id != user.id && !user_is_admin(db, user)) {
        api::error(sock, 403, "you do not own this site");
        return false;
    }
    return true;
}

// A site created by uploading files has no structured content (the editor's data block lives only in template pages).
// That is a state of the site, not a server failure: answer 409 with a fixed message (openspec: fix-content-editor-on-uploaded-sites).
inline void reply_no_structured_content(int sock) {
    api::send_json(sock, "409 Conflict",
                   json{{"error", "this site has no structured content to edit (it was uploaded as files); edit it through its files or the AI"},
                        {"code", "no-structured-content"}});
}

template <class Storage>
void handle_content_get(Storage& db, int sock, const User& user, const std::string& domain) {
    UserSite site{};
    if (!content_site_for(db, sock, user, domain, site)) return;
    if (customization_mode(site) != "template") {
        reply_no_structured_content(sock);
        return;
    }
    std::string engine = api::engine_dir();
    if (engine.empty()) {
        api::error(sock, 500, "site engine is not available");
        return;
    }
    int rc = -1;
    std::string out = api::run_process({"python3", engine + "/content_api.py", "read",
                                        engine + "/output/" + site.domain},
                                       content_engine_timeout_seconds(), rc);
    json result;
    try {
        result = json::parse(out);
    } catch (...) {
        rc = -1;
    }
    if (rc == 3) {  // the page carries no embedded data: not applicable, not a failure
        reply_no_structured_content(sock);
        return;
    }
    if (rc != 0) {
        api::error(sock, 500, "content is not available");
        return;
    }
    result["version"] = site.content_version;
    api::ok_json(sock, result);
}

// PUT /api/sites/{domain}/content  body: {"version": N, "content": {...}}
// The save is applied only when N is the current version (otherwise 409). The
// per-site lock serialises it with other writers and with the agent.
template <class Storage>
void handle_content_put(Storage& db, int sock, const User& user, const std::string& domain,
                        const json& payload) {
    if (!payload.contains("version") || !payload["version"].is_number_integer()) {
        api::error(sock, 400, "version is required");
        return;
    }
    long expected = payload["version"].get<long>();
    if (!payload.contains("content") || !payload["content"].is_object()) {
        api::error(sock, 400, "content is required");
        return;
    }
    UserSite site{};
    if (!content_site_for(db, sock, user, domain, site)) return;
    if (customization_mode(site) != "template") {
        reply_no_structured_content(sock);
        return;
    }
    if (!api::rate_limit_allow("content-write:" + std::to_string(user.id))) {
        api::send_json(sock, "429 Too Many Requests", json{{"error", "too many content changes, slow down"}});
        return;
    }

    std::string engine = api::engine_dir();
    if (engine.empty()) {
        api::error(sock, 500, "site engine is not available");
        return;
    }

    // Serialise writers for this site. The lock file lives outside the site directory.
    std::string lock_dir = engine + "/output/.locks";
    std::error_code ec;
    std::filesystem::create_directories(lock_dir, ec);
    int lock_fd = open((lock_dir + "/" + site.domain + ".lock").c_str(), O_CREAT | O_RDWR, 0600);
    if (lock_fd < 0) {
        api::error(sock, 500, "content update failed");
        return;
    }
    bool locked = false;
    for (int attempt = 0; attempt < 100 && !locked; ++attempt) {
        locked = flock(lock_fd, LOCK_EX | LOCK_NB) == 0;
        if (!locked) usleep(50 * 1000);
    }
    if (!locked) {
        close(lock_fd);
        api::send_json(sock, "409 Conflict", json{{"error", "site is being updated, try again"}});
        return;
    }

    // Re-read the version under the lock: another writer may have finished first.
    UserSite current{};
    if (!content_site_for(db, sock, user, domain, current)) {
        close(lock_fd);
        return;
    }
    if (current.content_version != expected) {
        close(lock_fd);
        api::send_json(sock, "409 Conflict",
                       json{{"error", "content changed since you loaded it; reload and try again"},
                            {"current_version", current.content_version}});
        return;
    }

    int rc = -1;
    std::string out = api::run_process({"python3", engine + "/content_api.py", "apply",
                                        engine + "/output/" + current.domain},
                                       content_engine_timeout_seconds(), rc, 256 * 1024,
                                       json{{"content", payload["content"]}}.dump());
    close(lock_fd);  // releases the flock

    json result;
    try {
        result = json::parse(out);
    } catch (...) {
        result = json::object();
    }
    if (rc == 2 && result.contains("errors")) {
        api::send_json(sock, "422 Unprocessable Entity", json{{"errors", result["errors"]}});
        return;
    }
    if (rc == 3) {
        reply_no_structured_content(sock);
        return;
    }
    if (rc != 0) {
        api::error(sock, 500, "content update failed");
        return;
    }

    json changed = result.value("changed", json::array());
    if (changed.empty()) {
        // Nothing differed from the stored content: no new version, nothing audited.
        api::ok_json(sock, json{{"version", current.content_version}, {"changed", changed}, {"files", json::array()}});
        return;
    }
    current.content_version += 1;
    db.update(current);
    db.insert(ContentAudit{-1, current.id, user.id, changed.dump(), current.content_version,
                           "editor", api::now_string()});
    api::ok_json(sock, json{{"version", current.content_version}, {"changed", changed},
                            {"pages", result.value("pages", json::array())},
                            {"files", result.value("files", json::array())}});
}

// --------------------------------------------------------------------------- //
// Preview of unsaved content (openspec: add-site-content-editor, task 2.1)
// --------------------------------------------------------------------------- //
// The change is applied to a private copy of the site, which is served under an
// unguessable token for a short time. The public site is never touched. The token
// is the capability: an iframe cannot send the Bearer header, and the owner is the
// only user who receives the URL.
constexpr long CONTENT_PREVIEW_TTL_SECONDS = 10 * 60;

// Automatic previews run while the owner types, so they have their own bucket, separate from the one that
// protects saving, and a larger burst: CONTENT_PREVIEW_RATE_SCALE times the default (openspec:
// add-automatic-editor-preview). Saving is never starved by previews.
inline double content_preview_rate_scale() {
    return static_cast<double>(api::env_size("CONTENT_PREVIEW_RATE_SCALE", 4));
}

inline std::string previews_root() {
    std::string engine = api::engine_dir();
    return engine.empty() ? std::string() : engine + "/output/.previews";
}

inline bool valid_preview_token(const std::string& token) {
    if (token.size() != 64) return false;
    for (char c : token) {
        if (!std::isxdigit(static_cast<unsigned char>(c))) return false;
    }
    return true;
}

// Removes preview copies whose time is up. Called on every preview request.
inline void sweep_expired_previews() {
    std::string root = previews_root();
    std::error_code ec;
    if (root.empty() || !std::filesystem::is_directory(root, ec)) return;
    long now = api::now_epoch();
    for (auto& entry : std::filesystem::directory_iterator(root, ec)) {
        std::ifstream meta(entry.path() / ".expires");
        long expires = 0;
        if (!(meta >> expires) || expires < now) std::filesystem::remove_all(entry.path(), ec);
    }
}

// One preview copy per user and site: once a new preview is ready, the owner's earlier copies of the same
// site are removed, so automatic previews do not pile up a copy of the site per refresh until they expire.
// The owner is recorded in <dir>/.owner as "<user id>:<domain>".
inline void remove_previous_previews(const std::string& owner, const std::string& keep_token) {
    std::string root = previews_root();
    std::error_code ec;
    if (root.empty() || !std::filesystem::is_directory(root, ec)) return;
    for (auto& entry : std::filesystem::directory_iterator(root, ec)) {
        if (entry.path().filename().string() == keep_token) continue;
        std::ifstream meta(entry.path() / ".owner");
        std::string recorded;
        if (std::getline(meta, recorded) && recorded == owner) std::filesystem::remove_all(entry.path(), ec);
    }
}

// Returns the directory of a live preview, or "" when the token is unknown or expired.
inline std::string live_preview_dir(const std::string& token) {
    if (!valid_preview_token(token)) return "";
    std::string root = previews_root();
    if (root.empty()) return "";
    std::filesystem::path dir = std::filesystem::path(root) / token;
    std::ifstream meta(dir / ".expires");
    long expires = 0;
    if (!(meta >> expires) || expires < api::now_epoch()) return "";
    return dir.string();
}

// POST /api/sites/{domain}/content/preview  body: {"version": N, "content": {...}}
template <class Storage>
void handle_content_preview(Storage& db, int sock, const User& user, const std::string& domain,
                            const json& payload) {
    if (!payload.contains("version") || !payload["version"].is_number_integer() ||
        !payload.contains("content") || !payload["content"].is_object()) {
        api::error(sock, 400, "version and content are required");
        return;
    }
    UserSite site{};
    if (!content_site_for(db, sock, user, domain, site)) return;
    if (customization_mode(site) != "template") {
        reply_no_structured_content(sock);
        return;
    }
    if (!api::rate_limit_allow("content-preview:" + std::to_string(user.id), content_preview_rate_scale())) {
        api::send_json(sock, "429 Too Many Requests", json{{"error", "too many content changes, slow down"}});
        return;
    }
    if (site.content_version != payload["version"].get<long>()) {
        api::send_json(sock, "409 Conflict",
                       json{{"error", "content changed since you loaded it; reload and try again"},
                            {"current_version", site.content_version}});
        return;
    }
    std::string engine = api::engine_dir();
    std::string root = previews_root();
    if (engine.empty() || root.empty()) {
        api::error(sock, 500, "site engine is not available");
        return;
    }
    sweep_expired_previews();

    std::string token = api::random_token("");
    std::filesystem::path dir = std::filesystem::path(root) / token;
    std::error_code ec;
    std::filesystem::create_directories(dir, ec);
    std::filesystem::copy(engine + "/output/" + site.domain, dir / "site",
                          std::filesystem::copy_options::recursive, ec);
    if (ec) {
        std::filesystem::remove_all(dir, ec);
        api::error(sock, 500, "preview is not available");
        return;
    }

    int rc = -1;
    std::string out = api::run_process({"python3", engine + "/content_api.py", "apply",
                                        (dir / "site").string()},
                                       content_engine_timeout_seconds(), rc, 256 * 1024,
                                       json{{"content", payload["content"]}}.dump());
    json result;
    try {
        result = json::parse(out);
    } catch (...) {
        result = json::object();
    }
    if (rc == 2 && result.contains("errors")) {
        std::filesystem::remove_all(dir, ec);
        api::send_json(sock, "422 Unprocessable Entity", json{{"errors", result["errors"]}});
        return;
    }
    if (rc == 3) {
        std::filesystem::remove_all(dir, ec);
        reply_no_structured_content(sock);
        return;
    }
    if (rc != 0) {
        std::filesystem::remove_all(dir, ec);
        api::error(sock, 500, "preview failed");
        return;
    }

    long expires = api::now_epoch() + CONTENT_PREVIEW_TTL_SECONDS;
    {
        std::ofstream owner_file(dir / ".owner");
        owner_file << user.id << ":" << site.domain << "\n";
    }
    {
        std::ofstream meta(dir / ".expires");
        meta << expires << "\n";
    }
    remove_previous_previews(std::to_string(user.id) + ":" + site.domain, token);
    api::send_json(sock, "201 Created",
                   json{{"url", "/site-preview/" + token + "/index.html"},
                        {"expires_at", expires},
                        {"changed", result.value("changed", json::array())}});
}

// --------------------------------------------------------------------------- //
// Asynchronous site generation (openspec: productionize-runtime-p1, 4.2-4.6)
// --------------------------------------------------------------------------- //
// Raw response with extra headers (Location, Retry-After).
inline void send_json_with_headers(int sock, const std::string& status, const json& body,
                                   const std::string& extra_headers) {
    std::string text = body.dump();
    std::string res = "HTTP/1.1 " + status + "\r\nContent-Type: application/json\r\n" + extra_headers +
                      "Content-Length: " + std::to_string(text.size()) + "\r\nConnection: close\r\n\r\n" + text;
    api::record_raw_response(std::atoi(status.c_str()), text.size());
    api::send_response(sock, res);
}

// POST /api/sites/{domain}/generation — queue a re-render of the site. Answers 202 with the
// job's Location. A repeated request while a job is waiting, or with the same idempotency key,
// returns the existing job. A full queue answers 503 with Retry-After.
template <class Storage>
void handle_generation_enqueue(Storage& db, int sock, const User& user, const std::string& domain,
                               const json& payload, const std::string& idem_header) {
    UserSite site{};
    if (!content_site_for(db, sock, user, domain, site)) return;
    if (!api::rate_limit_allow("generation:" + std::to_string(user.id))) {
        api::send_json(sock, "429 Too Many Requests", json{{"error", "too many generation requests, slow down"}});
        return;
    }
    std::string engine = api::engine_dir();
    if (engine.empty()) {
        api::error(sock, 500, "site engine is not available");
        return;
    }
    if (!jobs::async_enabled()) {
        // Rollback path (ASYNC_GENERATION=false): render inline, the way the edge did before.
        int rc = -1;
        api::run_process({"python3", engine + "/site_render.py", "rerender", "--site-dir",
                          engine + "/output/" + site.domain}, 120, rc);
        if (rc != 0) {
            api::error(sock, 500, "generation failed");
            return;
        }
        api::ok_json(sock, json{{"status", "done"}, {"mode", "sync"}});
        return;
    }
    std::string key = payload.is_object() ? payload.value("idempotency_key", idem_header) : idem_header;
    if (key.size() > 128) {
        api::error(sock, 400, "idempotency key is too long");
        return;
    }
    jobs::Db queue;
    if (!queue) {
        api::error(sock, 500, "job queue is not available");
        return;
    }
    jobs::Enqueued queued = jobs::enqueue(queue.db, site.id, key);
    if (queued.rejected) {
        send_json_with_headers(sock, "503 Service Unavailable", json{{"error", "generation queue is full, retry later"}},
                               "Retry-After: 30\r\n");
        return;
    }
    if (queued.id == 0) {
        api::error(sock, 500, "could not queue generation");
        return;
    }
    send_json_with_headers(sock, "202 Accepted",
                           json{{"id", queued.id}, {"status", "queued"}, {"created", queued.created}},
                           "Location: /api/jobs/" + std::to_string(queued.id) + "\r\n");
}

// GET /api/jobs/{id} — status of a job. Only the site's owner (or an admin) may read it.
template <class Storage>
void handle_job_status(Storage& db, int sock, const User& user, const std::string& raw_id) {
    long long id = 0;
    try {
        id = std::stoll(raw_id);
    } catch (...) {
        api::error(sock, 404, "job not found");
        return;
    }
    jobs::Db queue;
    if (!queue) {
        api::error(sock, 500, "job queue is not available");
        return;
    }
    store::Stmt st;
    st.prepare(queue.db, "SELECT j.status, j.attempts, j.max_attempts, j.error, j.release, j.created_at, j.updated_at, "
        "s.user_id, s.domain FROM generation_jobs j JOIN user_sites s ON s.id = j.site_id WHERE j.id = ?");
    st.bind(1, id);
    if (!st.row()) {
        st.finalize();
        api::error(sock, 404, "job not found");
        return;
    }
    auto text = [&](int col) {
        return st.text(col);
    };
    long long owner = st.i64(7);
    json result{{"id", id}, {"status", text(0)}, {"attempts", st.i64(1)},
                {"max_attempts", st.i64(2)}, {"error", text(3)}, {"release", text(4)},
                {"domain", text(8)}, {"created_at", text(5)}, {"updated_at", text(6)}};
    st.finalize();
    if (owner != user.id && !user_is_admin(db, user)) {
        api::error(sock, 403, "you do not own this job");
        return;
    }
    api::ok_json(sock, result);
}

// --------------------------------------------------------------------------- //
// Abuse reports and moderation (openspec: add-compliance-and-abuse, groups 1-2)
// --------------------------------------------------------------------------- //
// Moderators and admins work the queue. Both roles share the same rights here.
template <class Storage>
bool user_can_moderate(Storage& db, const User& user) {
    if (user_is_admin(db, user)) return true;
    try {
        return db.template get<Role>(user.role_id).name == "moderator";
    } catch (...) {
        return false;
    }
}

// Sends one e-mail through the mailer and records the attempt. Best effort: a failure is logged
// and recorded, never returned to the caller, so a moderation action is not undone by mail trouble.
// NOTIFY_MAILER overrides the mailer script (tests use a stub).
inline void notify_by_email(store::Handle db, const std::string& kind, const std::string& recipient,
                            const std::string& ref, const std::string& subject, const std::string& body) {
    std::string status = "skipped";
    if (recipient.find('@') != std::string::npos && recipient.size() <= 254) {
        std::string engine = api::engine_dir();
        const char* override_path = std::getenv("NOTIFY_MAILER");
        std::string mailer = override_path && *override_path ? std::string(override_path) : engine + "/mailer.py";
        int rc = -1;
        api::run_process({"python3", mailer, "--to", recipient, "--subject", subject, "--body", body}, 10, rc);
        status = rc == 0 ? "sent" : "failed";
        if (rc != 0) std::cerr << "notification " << kind << " not delivered (code " << rc << ")" << std::endl;
    }
    store::Stmt st;
    st.prepare(db, "INSERT INTO notifications (kind, recipient, subject_ref, status, created_at) VALUES (?,?,?,?,?)");
    std::string now = api::now_string();
    st.bind(1, kind);
    st.bind(2, recipient);
    st.bind(3, ref);
    st.bind(4, status);
    st.bind(5, now);
    st.run();
    st.finalize();
}

// The e-mail of the account that owns a site, or "" when the site has none.
inline std::string owner_email(store::Handle db, const std::string& domain) {
    store::Stmt st;
    std::string email;
    st.prepare(db, "SELECT u.email FROM users u JOIN user_sites s ON s.user_id = u.id WHERE s.domain = ? LIMIT 1");
    st.bind(1, domain);
    if (st.row() && !st.is_null(0)) {
        email = st.text(0);
    }
    st.finalize();
    return email;
}

// POST /abuse/report — public and anonymous. Answers with the case code the reporter keeps.
inline void handle_abuse_report(int sock, const std::string& client_ip, const json& payload) {
    if (!api::rate_limit_allow("abuse-report:" + client_ip)) {
        api::send_json(sock, "429 Too Many Requests", json{{"error", "too many reports, try again later"}});
        return;
    }
    std::string category = payload.is_object() ? payload.value("category", "") : "";
    std::string target = lowercase(payload.is_object() ? payload.value("target", "") : "");
    std::string description = payload.is_object() ? payload.value("description", "") : "";
    std::string contact = payload.is_object() ? payload.value("contact", "") : "";
    if (!abuse::valid_category(category)) {
        api::error(sock, 400, "category must be one of illegal, fraud, impersonation, malware, copyright, harassment, other");
        return;
    }
    if (target.empty() || target.size() > 253) {
        api::error(sock, 400, "target is required (a domain or site name, up to 253 characters)");
        return;
    }
    if (description.empty() || description.size() > 4000) {
        api::error(sock, 400, "description is required (up to 4000 characters)");
        return;
    }
    if (contact.size() > 200) {
        api::error(sock, 400, "contact is too long");
        return;
    }
    jobs::Db queue;
    if (!queue) {
        api::error(sock, 500, "reports are not available");
        return;
    }
    long long now = jobs::now_seconds();
    std::string code = abuse::new_case_code();
    std::string now_text = api::now_string();
    store::Stmt st;
    st.prepare(queue.db, "INSERT INTO abuse_cases (code, category, target, description, contact, priority, due_at, created_at, updated_at)"
        " VALUES (?,?,?,?,?,?,?,?,?)");
    st.bind(1, code);
    st.bind(2, category);
    st.bind(3, target);
    st.bind(4, description);
    st.bind(5, contact);
    std::string priority = abuse::is_urgent(category) ? "urgent" : "normal";
    st.bind(6, priority);
    st.bind(7, abuse::due_seconds(category, now));
    st.bind(8, now_text);
    st.bind(9, now_text);
    bool stored = st.run();
    st.finalize();
    if (!stored) {
        api::error(sock, 500, "report could not be stored");
        return;
    }
    abuse::append_audit(queue.db, 0, "report", code, category);
    notify_by_email(queue.db, "report_received", contact, code,
                    "Recebemos sua denúncia " + code,
                    "Sua denúncia foi registrada com o código " + code + ". Prazo de análise: "
                    + (priority == "urgent" ? "24 horas" : "72 horas") + ".");
    api::send_json(sock, "201 Created",
                   json{{"code", code}, {"priority", priority}, {"due_at", abuse::due_seconds(category, now)},
                        {"message", "Guarde o código para acompanhar a denúncia."}});
}

// GET /api/moderation/cases — the open queue, most urgent first.
template <class Storage>
void handle_moderation_cases(Storage& db, int sock, const User& user) {
    if (!user_can_moderate(db, user)) {
        api::error(sock, 403, "moderator access required");
        return;
    }
    jobs::Db queue;
    if (!queue) {
        api::error(sock, 500, "reports are not available");
        return;
    }
    store::Stmt st;
    st.prepare(queue.db, "SELECT code, category, target, description, contact, status, priority, due_at, created_at, assignee_id"
        " FROM abuse_cases WHERE status IN ('open','in_review') ORDER BY (priority = 'urgent') DESC, due_at ASC LIMIT 200");
    json cases = json::array();
    auto text = [&](int c) {
        return st.text(c);
    };
    while (st.row()) {
        cases.push_back(json{{"code", text(0)}, {"category", text(1)}, {"target", text(2)},
                             {"description", text(3)}, {"contact", text(4)}, {"status", text(5)},
                             {"priority", text(6)}, {"due_at", st.i64(7)},
                             {"created_at", text(8)}, {"assignee_id", st.i64(9)}});
    }
    st.finalize();
    api::ok_json(sock, json{{"cases", cases}});
}

// POST /api/moderation/cases/{code}/suspend — suspends a domain for the case. The domain then
// answers 410 Gone to visitors. Recorded in the audit chain.
template <class Storage>
void handle_moderation_suspend(Storage& db, int sock, const User& user, const std::string& code, const json& payload) {
    if (!user_can_moderate(db, user)) {
        api::error(sock, 403, "moderator access required");
        return;
    }
    std::string domain = lowercase(payload.is_object() ? payload.value("domain", "") : "");
    std::string reason = payload.is_object() ? payload.value("reason", "") : "";
    if (!api::valid_domain(domain)) {
        api::error(sock, 400, "domain is required");
        return;
    }
    if (reason.empty() || reason.size() > 1000) {
        api::error(sock, 400, "reason is required (up to 1000 characters)");
        return;
    }
    jobs::Db queue;
    if (!queue) {
        api::error(sock, 500, "moderation is not available");
        return;
    }
    store::Stmt find;
    find.prepare(queue.db, "SELECT id FROM abuse_cases WHERE code = ? AND status = 'open'");
    find.bind(1, code);
    long long case_id = find.row() ? find.i64(0) : 0;
    find.finalize();
    if (case_id == 0) {
        api::error(sock, 404, "open case not found");
        return;
    }
    std::string now_text = api::now_string();
    store::Stmt ins;
    ins.prepare(queue.db, "INSERT INTO site_suspensions (domain, reason, case_id, actor_id, active, created_at) VALUES (?,?,?,?,1,?)");
    ins.bind(1, domain);
    ins.bind(2, reason);
    ins.bind(3, case_id);
    ins.bind(4, user.id);
    ins.bind(5, now_text);
    ins.run();
    ins.finalize();
    store::begin_write(queue.db);
    store::Stmt upd;
    upd.prepare(queue.db, "UPDATE abuse_cases SET status = 'actioned', updated_at = ?, closed_at = ? WHERE id = ?");
    upd.bind(1, now_text);
    upd.bind(2, now_text);
    upd.bind(3, case_id);
    upd.run();
    upd.finalize();
    abuse::append_audit(queue.db, user.id, "suspend", domain, code + ": " + reason);
    store::commit(queue.db);
    notify_by_email(queue.db, "site_suspended", owner_email(queue.db, domain), domain,
                    "Seu site foi suspenso",
                    "O site " + domain + " foi suspenso. Motivo: " + reason + ". Você pode enviar uma apelação "
                    "pelo painel (POST /api/sites/" + domain + "/appeal).");
    api::ok_json(sock, json{{"domain", domain}, {"status", "suspended"}, {"case", code}});
}

// GET /api/moderation/audit — whether the audit chain is intact, and how many rows it holds.
template <class Storage>
void handle_moderation_audit(Storage& db, int sock, const User& user) {
    if (!user_can_moderate(db, user)) {
        api::error(sock, 403, "moderator access required");
        return;
    }
    jobs::Db queue;
    if (!queue) {
        api::error(sock, 500, "audit is not available");
        return;
    }
    store::Stmt st;
    st.prepare(queue.db, "SELECT COUNT(*) FROM admin_audit");
    long long rows = st.row() ? st.i64(0) : 0;
    st.finalize();
    api::ok_json(sock, json{{"rows", rows}, {"intact", abuse::verify_chain(queue.db)}});
}

// Current version of the data processing agreement that tenants accept (openspec: 3.3).
inline const char* kDpaVersion = "1.0";
// Set when a new DPA version is published, with the date it takes effect. Users who accepted the
// current version see it under "upcoming" until then; leave empty when nothing is scheduled.
inline const char* kDpaUpcomingVersion = "";
inline const char* kDpaUpcomingEffective = "";

// The active suspension of a domain, if any: its id and the moderator who applied it.
inline bool active_suspension(store::Handle db, const std::string& domain, long long& id, long long& actor) {
    store::Stmt st;
    bool found = false;
    st.prepare(db, "SELECT id, actor_id FROM site_suspensions WHERE domain = ? AND active = 1 ORDER BY id DESC LIMIT 1");
    st.bind(1, domain);
    if (st.row()) {
        id = st.i64(0);
        actor = st.i64(1);
        found = true;
    }
    st.finalize();
    return found;
}

// POST /api/moderation/suspensions/{domain}/lift — a moderator restores a site, with a reason.
template <class Storage>
void handle_suspension_lift(Storage& db, int sock, const User& user, const std::string& raw_domain, const json& payload) {
    if (!user_can_moderate(db, user)) {
        api::error(sock, 403, "moderator access required");
        return;
    }
    std::string domain = lowercase(raw_domain);
    std::string reason = payload.is_object() ? payload.value("reason", "") : "";
    if (reason.empty() || reason.size() > 1000) {
        api::error(sock, 400, "reason is required (up to 1000 characters)");
        return;
    }
    jobs::Db queue;
    long long suspension = 0, actor = 0;
    if (!queue || !active_suspension(queue.db, domain, suspension, actor)) {
        api::error(sock, 404, "no active suspension for this domain");
        return;
    }
    store::begin_write(queue.db);
    store::Stmt st;
    st.prepare(queue.db, "UPDATE site_suspensions SET active = 0, lifted_at = ? WHERE id = ?");
    std::string now = api::now_string();
    st.bind(1, now);
    st.bind(2, suspension);
    st.run();
    st.finalize();
    abuse::append_audit(queue.db, user.id, "lift", domain, reason);
    store::commit(queue.db);
    api::ok_json(sock, json{{"domain", domain}, {"status", "restored"}});
}

// POST /api/sites/{domain}/appeal — the owner of a suspended site asks for a review (one pending at a time).
template <class Storage>
void handle_appeal_create(Storage& db, int sock, const User& user, const std::string& domain, const json& payload) {
    UserSite site{};
    if (!content_site_for(db, sock, user, domain, site)) return;
    std::string text = payload.is_object() ? payload.value("text", "") : "";
    if (text.empty() || text.size() > 4000) {
        api::error(sock, 400, "text is required (up to 4000 characters)");
        return;
    }
    jobs::Db queue;
    long long suspension = 0, actor = 0;
    if (!queue || !active_suspension(queue.db, domain, suspension, actor)) {
        api::error(sock, 409, "this site is not suspended");
        return;
    }
    store::Stmt st;
    st.prepare(queue.db, "SELECT COUNT(*) FROM appeals WHERE suspension_id = ? AND status = 'pending'");
    st.bind(1, suspension);
    bool pending = st.row() && st.i64(0) > 0;
    st.finalize();
    if (pending) {
        api::error(sock, 409, "an appeal is already pending for this suspension");
        return;
    }
    std::string now = api::now_string();
    st.prepare(queue.db, "INSERT INTO appeals (suspension_id, domain, owner_id, text, created_at) VALUES (?,?,?,?,?)");
    st.bind(1, suspension);
    st.bind(2, domain);
    st.bind(3, user.id);
    st.bind(4, text);
    st.bind(5, now);
    st.run();
    long long id = store::last_insert_id(queue.db);
    st.finalize();
    api::send_json(sock, "201 Created", json{{"id", id}, {"status", "pending"}});
}

// POST /api/moderation/appeals/{id}/decide — decision: "restore" or "uphold". The reviewer must not be
// the moderator who applied the suspension.
template <class Storage>
void handle_appeal_decide(Storage& db, int sock, const User& user, const std::string& raw_id, const json& payload) {
    if (!user_can_moderate(db, user)) {
        api::error(sock, 403, "moderator access required");
        return;
    }
    long long id = 0;
    try { id = std::stoll(raw_id); } catch (...) { api::error(sock, 404, "appeal not found"); return; }
    std::string decision = payload.is_object() ? payload.value("decision", "") : "";
    std::string note = payload.is_object() ? payload.value("note", "") : "";
    if (decision != "restore" && decision != "uphold") {
        api::error(sock, 400, "decision must be restore or uphold");
        return;
    }
    jobs::Db queue;
    if (!queue) { api::error(sock, 500, "appeals are not available"); return; }
    store::Stmt st;
    st.prepare(queue.db, "SELECT a.domain, a.status, a.suspension_id, s.actor_id FROM appeals a JOIN site_suspensions s ON s.id = a.suspension_id WHERE a.id = ?");
    st.bind(1, id);
    if (!st.row()) { st.finalize(); api::error(sock, 404, "appeal not found"); return; }
    std::string domain = st.text(0);
    std::string status = st.text(1);
    long long suspension = st.i64(2);
    long long suspended_by = st.i64(3);
    st.finalize();
    if (status != "pending") { api::error(sock, 409, "appeal already decided"); return; }
    if (suspended_by == user.id) {
        api::error(sock, 403, "an independent reviewer is required: the moderator who suspended cannot decide");
        return;
    }
    store::begin_write(queue.db);
    std::string now = api::now_string();
    std::string new_status = decision == "restore" ? "restored" : "upheld";
    st.prepare(queue.db, "UPDATE appeals SET status = ?, decided_by = ?, decision_note = ?, decided_at = ? WHERE id = ?");
    st.bind(1, new_status);
    st.bind(2, user.id);
    st.bind(3, note);
    st.bind(4, now);
    st.bind(5, id);
    st.run();
    st.finalize();
    if (decision == "restore") {
        st.prepare(queue.db, "UPDATE site_suspensions SET active = 0, lifted_at = ? WHERE id = ?");
        st.bind(1, now);
        st.bind(2, suspension);
        st.run();
        st.finalize();
    }
    abuse::append_audit(queue.db, user.id, "appeal_" + new_status, domain, note);
    store::commit(queue.db);
    notify_by_email(queue.db, "appeal_decided", owner_email(queue.db, domain), domain,
                    "Resultado da sua apelação",
                    "Sua apelação sobre " + domain + " foi decidida: " +
                    (decision == "restore" ? "o site foi restaurado." : "a suspensão foi mantida.") +
                    (note.empty() ? "" : " Nota: " + note));
    api::ok_json(sock, json{{"id", id}, {"status", new_status}, {"domain", domain}});
}

// POST /api/dpa/accept — the caller accepts the current DPA version (3.3). GET /api/dpa/status shows it.
template <class Storage>
void handle_dpa_accept(Storage& db, int sock, const User& user, const json& payload) {
    std::string version = payload.is_object() ? payload.value("version", "") : "";
    if (version != kDpaVersion) {
        api::error(sock, 400, std::string("version must be the current DPA version: ") + kDpaVersion);
        return;
    }
    jobs::Db queue;
    if (!queue) { api::error(sock, 500, "DPA is not available"); return; }
    store::Stmt st;
    st.prepare(queue.db, "INSERT INTO dpa_acceptances (user_id, dpa_version, accepted_at) VALUES (?,?,?)");
    st.bind(1, user.id);
    st.bind(2, kDpaVersion);
    std::string now = api::now_string();
    st.bind(3, now);
    st.run();
    st.finalize();
    api::send_json(sock, "201 Created", json{{"version", kDpaVersion}, {"accepted_at", now}});
}

template <class Storage>
void handle_dpa_status(Storage& db, int sock, const User& user) {
    (void)db;
    jobs::Db queue;
    if (!queue) { api::error(sock, 500, "DPA is not available"); return; }
    store::Stmt st;
    st.prepare(queue.db, "SELECT dpa_version, accepted_at FROM dpa_acceptances WHERE user_id = ? ORDER BY id DESC LIMIT 1");
    st.bind(1, user.id);
    json result{{"current_version", kDpaVersion}, {"accepted", false}, {"required", true}};
    if (kDpaUpcomingVersion[0] != '\0') {
        // Prior notice (task 3.3): customers see the upcoming version and its date before it applies.
        result["upcoming"] = json{{"version", kDpaUpcomingVersion}, {"effective_at", kDpaUpcomingEffective}};
    }
    if (st.row()) {
        result["accepted"] = std::string(st.text(0)) == kDpaVersion;
        result["accepted_version"] = st.text(0);
        result["accepted_at"] = st.text(1);
        result["required"] = !result["accepted"].get<bool>();
    }
    st.finalize();
    api::ok_json(sock, result);
}

// POST /api/moderation/incidents — registers an incident (severity, scope, summary); GET lists them.
template <class Storage>
void handle_incident_create(Storage& db, int sock, const User& user, const json& payload) {
    if (!user_can_moderate(db, user)) {
        api::error(sock, 403, "moderator access required");
        return;
    }
    std::string severity = payload.is_object() ? payload.value("severity", "") : "";
    std::string scope = payload.is_object() ? payload.value("scope", "") : "";
    std::string summary = payload.is_object() ? payload.value("summary", "") : "";
    if (severity != "low" && severity != "medium" && severity != "high" && severity != "critical") {
        api::error(sock, 400, "severity must be low, medium, high or critical");
        return;
    }
    if (scope.empty() || summary.empty()) {
        api::error(sock, 400, "scope and summary are required");
        return;
    }
    jobs::Db queue;
    if (!queue) { api::error(sock, 500, "incidents are not available"); return; }
    store::Stmt st;
    std::string now = api::now_string();
    st.prepare(queue.db, "INSERT INTO incidents (severity, scope, summary, opened_by, opened_at) VALUES (?,?,?,?,?)");
    st.bind(1, severity);
    st.bind(2, scope);
    st.bind(3, summary);
    st.bind(4, user.id);
    st.bind(5, now);
    st.run();
    long long id = store::last_insert_id(queue.db);
    st.finalize();
    abuse::append_audit(queue.db, user.id, "incident_open", "incident-" + std::to_string(id), severity + ": " + scope);
    api::send_json(sock, "201 Created", json{{"id", id}, {"severity", severity}});
}

// The engine's own ceiling for one AI request is 200 s (LLM_AGENT_WIRING_MAX_SECONDS, the composite task) plus its last model turn: the edge
// must not cut the process before the engine can answer, or the owner gets "no output" instead of the engine's own message.
constexpr int AGENT_LOOP_TIMEOUT_SECONDS = 240;

// Runs `site_agent.py <head...> --site-dir <dir> <tail...>` for a site the user owns and answers the request with what the engine
// printed. Returns true when the call APPLIED a change (a preview, a question, a discard or an undo do not count against the quota).
template <class Storage>
bool run_site_agent(Storage& db, int sock, const User& user, const std::string& domain,
                    const std::vector<std::string>& head, const std::vector<std::string>& tail, int timeout_seconds) {
    UserSite site{};
    if (!find_site(db, domain, site)) {
        api::error(sock, 404, "site not found");
        return false;
    }
    // Ownership check: only the owner (or an admin) may customize a site.
    if (site.user_id != user.id && !user_is_admin(db, user)) {
        api::error(sock, 403, "you do not own this site");
        return false;
    }
    std::string engine = api::engine_dir();
    if (engine.empty()) {
        api::error(sock, 500, "site engine is not available");
        return false;
    }
    std::string site_dir = engine + "/output/" + site.domain;
    // A concurrent upload, edit or render must not publish this site at the same time; the engine
    // checks the lease again right before the swap and before moving the release pointer.
    jobs::Db lock_conn;
    locks::Lease lease;
    if (lock_conn) {
        lease = locks::acquire(lock_conn.db, "site:" + site.domain, locks::owner_id(), jobs::lease_seconds());
        if (!lease.held && !lease.error) {
            api::error(sock, 409, "site is being published by another node");
            return false;
        }
    }
    jobs::export_fence(lease);
    std::vector<std::string> argv = {"python3", engine + "/site_agent.py"};
    argv.insert(argv.end(), head.begin(), head.end());
    argv.push_back("--site-dir");
    argv.push_back(site_dir);
    argv.insert(argv.end(), tail.begin(), tail.end());
    // What the database knows and the page may not (its signature block is only rewritten when the owner saves the provider again):
    // whether this site has a signature provider. The AI is told so and given the site's own signature address
    // (openspec: esign-sign-page-document).
    if (!head.empty() && head[0] == "apply" && lock_conn)
        argv.push_back(esign::get_provider(lock_conn.db, site.domain).configured ? "--esign-ready" : "--esign-not-ready");
    // The site's document templates, so an edit that breaks the page's document wiring is refused before anything is written
    // (openspec: ai-edit-reaches-desmultado-quality).
    if (!head.empty() && (head[0] == "apply" || head[0] == "agent") && lock_conn) {
        argv.push_back("--esign-templates");
        argv.push_back(esign::templates_for_engine(lock_conn.db, site.domain).dump());
    }
    int rc = -1;
    std::string out = api::run_process(argv, timeout_seconds, rc);
    jobs::clear_fence();
    if (lease.held) locks::release(lock_conn.db, lease);
    if (out.empty()) {
        api::error(sock, 500, "agent produced no output");
        return false;
    }
    json result;
    try {
        result = json::parse(out);
    } catch (...) {
        api::error(sock, 500, "agent output was not valid JSON: " + out);
        return false;
    }
    if (rc != 0) {
        // An object on purpose: json{{"error", x}, "result", r} would be built as an array.
        json body = json::object();
        body["error"] = result.value("error", "could not apply instruction");
        body["code"] = result.value("code", "invalid");
        // Why the AI could not help (fixed values from the engine: disabled, no_key, budget, auth, config, server, unreachable).
        if (result.contains("reason") && result["reason"].is_string()) body["reason"] = result["reason"];
        body["result"] = result;
        api::send_json(sock, "422 Unprocessable Entity", body);
        return false;
    }
    // The history is written here, from what the engine printed, so it does not depend on the browser (openspec: site-agent-history-and-progress).
    std::string history_kind = agent_history::kind_of(head, result);
    if (lock_conn && !history_kind.empty()) agent_history::record(lock_conn.db, site.domain, user.id, history_kind, result);
    json shown = result;   // the passages go to the history; the answer keeps its old shape plus the warnings of a preview
    api::ok_json(sock, json{{"result", shown},
                            {"view_url", "/site/" + site.domain + "/index.html"}});
    return result.value("status", "applied") == "applied";
}

// GET /api/sites/{domain}/agent/history[?before=<ts>] and /agent/history/<id>: what the agent did to the site, for its owner (or an admin).
template <class Storage>
void handle_agent_history(Storage& db, int sock, const User& user, const std::string& domain, const std::string& tail, const std::string& before_param) {
    UserSite site{};
    if (!find_site(db, domain, site)) { api::error(sock, 404, "site not found"); return; }
    if (site.user_id != user.id && !user_is_admin(db, user)) { api::error(sock, 403, "you do not own this site"); return; }
    jobs::Db conn;
    if (!conn) { api::error(sock, 503, "the history is not available"); return; }
    if (!tail.empty()) {
        json item;
        if (tail.size() != 32 || !agent_history::get(conn.db, site.domain, tail, item)) { api::error(sock, 404, "no such history item"); return; }
        api::ok_json(sock, json{{"item", item}});
        return;
    }
    long long before = before_param.empty() ? 0 : std::atoll(before_param.c_str());
    api::ok_json(sock, json{{"items", agent_history::list(conn.db, site.domain, 50, before)}});
}

// POST /api/agent: a natural-language instruction. The engine answers with `status`: "applied" (the simple interpreter understood it
// and it is live), "preview" (the AI prepared changes that wait for the owner's confirmation) or "question".
template <class Storage>
bool handle_agent(Storage& db, int sock, const User& user, const json& payload) {
    std::string domain = payload.value("domain", "");
    std::string instruction = payload.value("instruction", "");
    if (domain.empty() || instruction.empty()) {
        api::error(sock, 400, "domain and instruction are required");
        return false;
    }
    UserSite site{};
    std::string mode = find_site(db, domain, site) ? customization_mode(site) : "template";
    return run_site_agent(db, sock, user, domain, {"apply"}, {"--instruction=" + instruction, "--customization-mode", mode}, AGENT_LOOP_TIMEOUT_SECONDS);
}

// POST /api/agent/{answer,apply,discard,undo}: the next steps of a request that stopped at a question or a preview.
template <class Storage>
bool handle_agent_step(Storage& db, int sock, const User& user, const std::string& action, const json& payload) {
    std::string domain = payload.value("domain", "");
    std::string session = payload.value("session", "");
    if (domain.empty() || (action != "undo" && session.empty())) {
        api::error(sock, 400, action == "undo" ? "domain is required" : "domain and session are required");
        return false;
    }
    std::vector<std::string> tail;
    if (action != "undo") {
        tail = {"--session=" + session};
        if (action == "answer") {
            std::string answer = payload.value("answer", "");
            if (answer.empty() || answer.size() > 200) {
                api::error(sock, 400, "answer is required (up to 200 characters)");
                return false;
            }
            tail.push_back("--answer=" + answer);   // one argument: a value starting with "-" is not taken for an option
        }
    }
    // An answer goes on with the loop; confirming, discarding and undoing only replay or move files.
    return run_site_agent(db, sock, user, domain, {"agent", action}, tail, action == "answer" ? AGENT_LOOP_TIMEOUT_SECONDS : 120);
}

template <class Storage>
void handle_consents_list(Storage& db, int sock, const User& user) {
    auto consents = db.template get_all<Consent>(
        orm::where(orm::c(&Consent::user_id) == user.id));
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
        orm::where(orm::c(&UserSite::user_id) == user.id));
    auto consents = db.template get_all<Consent>(
        orm::where(orm::c(&Consent::user_id) == user.id));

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
        orm::where(orm::c(&UserSite::user_id) == user.id));
    std::string engine = api::engine_dir();
    for (auto& s : sites) {
        if (!engine.empty() && api::valid_domain(s.domain)) {
            std::error_code ec;
            std::filesystem::remove_all(engine + "/output/" + s.domain, ec);
        }
        agent_history_erase(s.domain);
        db.template remove<UserSite>(s.id);
    }
    db.template remove_all<Consent>(orm::where(orm::c(&Consent::user_id) == user.id));
    db.template remove_all<CustomDomain>(
        orm::where(orm::c(&CustomDomain::user_id) == user.id));
    db.template remove_all<PasswordReset>(orm::where(orm::c(&PasswordReset::user_id) == user.id));
    db.template remove_all<Session>(orm::where(orm::c(&Session::user_id) == user.id));
    db.template remove<User>(user.id);
    api::ok_json(sock, json{{"message", "account and personal data deleted"}});
}

// --------------------------------------------------------------------------- //
// Router
// --------------------------------------------------------------------------- //
// ---- Moderation workflow (openspec: add-compliance-and-abuse, groups 1-4) ----
// Every read of a case and every change to it is recorded: moderation_events for the case
// timeline, admin_audit for the operator trail. Case states: open -> in_review -> actioned | dismissed.

inline bool case_state(store::Handle db, const std::string& code, std::string& status, long long& id) {
    store::Stmt st;
    bool found = false;
    st.prepare(db, "SELECT id, status FROM abuse_cases WHERE code = ?");
    st.bind(1, code);
    if (st.row()) {
        found = true;
        id = st.i64(0);
        status = st.text(1);
    }
    st.finalize();
    return found;
}

inline void record_case_event(store::Handle db, const std::string& code, long long actor, const std::string& event,
                              const std::string& detail) {
    store::Stmt st;
    st.prepare(db, "INSERT INTO moderation_events (case_code, actor_id, event, detail, created_at) VALUES (?,?,?,?,?)");
    std::string now = api::now_string();
    st.bind(1, code);
    st.bind(2, actor);
    st.bind(3, event);
    st.bind(4, detail);
    st.bind(5, now);
    st.run();
    st.finalize();
}

inline bool case_on_hold(store::Handle db, const std::string& code) {
    store::Stmt st;
    bool held = false;
    st.prepare(db, "SELECT 1 FROM legal_holds WHERE case_code = ? AND active = 1 LIMIT 1");
    st.bind(1, code);
    held = st.row();
    st.finalize();
    return held;
}

// Closes a case with a terminal state and sets closed_at (the retention clock starts here).
inline void close_case(store::Handle db, const std::string& code, const std::string& status) {
    store::Stmt st;
    std::string now = api::now_string();
    st.prepare(db, "UPDATE abuse_cases SET status = ?, updated_at = ?, closed_at = ? WHERE code = ?");
    st.bind(1, status);
    st.bind(2, now);
    st.bind(3, now);
    st.bind(4, code);
    st.run();
    st.finalize();
}

// GET /api/moderation/cases/{code} — one case with its timeline. The read itself is audited.
template <class Storage>
void handle_case_detail(Storage& db, int sock, const User& user, const std::string& code) {
    if (!user_can_moderate(db, user)) { api::error(sock, 403, "moderator access required"); return; }
    jobs::Db queue;
    if (!queue) { api::error(sock, 500, "reports are not available"); return; }
    store::Stmt st;
    st.prepare(queue.db, "SELECT code, category, target, description, contact, status, priority, due_at, created_at, assignee_id, notes, closed_at"
        " FROM abuse_cases WHERE code = ?");
    st.bind(1, code);
    if (!st.row()) { st.finalize(); api::error(sock, 404, "case not found"); return; }
    auto text = [&](int c) {
        return st.text(c);
    };
    json result{{"code", text(0)}, {"category", text(1)}, {"target", text(2)}, {"description", text(3)},
                {"contact", text(4)}, {"status", text(5)}, {"priority", text(6)},
                {"due_at", st.i64(7)}, {"created_at", text(8)},
                {"assignee_id", st.i64(9)}, {"notes", text(10)}, {"closed_at", text(11)}};
    st.finalize();
    result["on_hold"] = case_on_hold(queue.db, code);
    json events = json::array();
    st.prepare(queue.db, "SELECT actor_id, event, detail, created_at FROM moderation_events WHERE case_code = ? ORDER BY id");
    st.bind(1, code);
    while (st.row()) {
        events.push_back(json{{"actor_id", st.i64(0)},
                              {"event", st.text(1)},
                              {"detail", st.text(2)},
                              {"created_at", st.text(3)}});
    }
    st.finalize();
    result["events"] = events;
    abuse::append_audit(queue.db, user.id, "view_case", code, "");
    api::ok_json(sock, result);
}

// POST /api/moderation/cases/{code}/assign — who is working the case. Body: {"assignee_id": n}.
template <class Storage>
void handle_case_assign(Storage& db, int sock, const User& user, const std::string& code, const json& payload) {
    if (!user_can_moderate(db, user)) { api::error(sock, 403, "moderator access required"); return; }
    long long assignee = payload.is_object() && payload.contains("assignee_id") && payload["assignee_id"].is_number_integer()
        ? payload["assignee_id"].get<long long>() : -1;
    if (assignee < 0) { api::error(sock, 400, "assignee_id is required"); return; }
    jobs::Db queue;
    if (!queue) { api::error(sock, 500, "reports are not available"); return; }
    std::string status;
    long long id = 0;
    if (!case_state(queue.db, code, status, id)) { api::error(sock, 404, "case not found"); return; }
    if (assignee > 0 && db.template count<User>(orm::where(orm::c(&User::id) == assignee)) == 0) {
        api::error(sock, 400, "assignee does not exist");
        return;
    }
    store::Stmt st;
    st.prepare(queue.db, "UPDATE abuse_cases SET assignee_id = ?, updated_at = ? WHERE code = ?");
    std::string now = api::now_string();
    st.bind(1, assignee);
    st.bind(2, now);
    st.bind(3, code);
    st.run();
    st.finalize();
    record_case_event(queue.db, code, user.id, "assigned", std::to_string(assignee));
    api::ok_json(sock, json{{"code", code}, {"assignee_id", assignee}});
}

// POST /api/moderation/cases/{code}/notes — appends an internal note. Body: {"text": "..."}.
template <class Storage>
void handle_case_note(Storage& db, int sock, const User& user, const std::string& code, const json& payload) {
    if (!user_can_moderate(db, user)) { api::error(sock, 403, "moderator access required"); return; }
    std::string text = payload.is_object() ? payload.value("text", "") : "";
    if (text.empty() || text.size() > 2000) { api::error(sock, 400, "text is required (up to 2000 characters)"); return; }
    jobs::Db queue;
    if (!queue) { api::error(sock, 500, "reports are not available"); return; }
    std::string status;
    long long id = 0;
    if (!case_state(queue.db, code, status, id)) { api::error(sock, 404, "case not found"); return; }
    store::Stmt st;
    st.prepare(queue.db, "UPDATE abuse_cases SET notes = CASE WHEN notes = '' THEN ? ELSE notes || " + store::sql::newline() + " || ? END, updated_at = ? WHERE code = ?");
    std::string line = api::now_string() + " " + user.username + ": " + text;
    st.bind(1, line);
    st.bind(2, line);
    st.bind(3, api::now_string());
    st.bind(4, code);
    st.run();
    st.finalize();
    record_case_event(queue.db, code, user.id, "note", "");
    api::ok_json(sock, json{{"code", code}, {"added", true}});
}

// POST /api/moderation/cases/{code}/state — "in_review" or "open". Closing a case goes through
// warn, dismiss, path-block or suspend, which record the reason.
template <class Storage>
void handle_case_state(Storage& db, int sock, const User& user, const std::string& code, const json& payload) {
    if (!user_can_moderate(db, user)) { api::error(sock, 403, "moderator access required"); return; }
    std::string next = payload.is_object() ? payload.value("status", "") : "";
    if (next != "in_review" && next != "open") { api::error(sock, 400, "status must be in_review or open"); return; }
    jobs::Db queue;
    if (!queue) { api::error(sock, 500, "reports are not available"); return; }
    std::string status;
    long long id = 0;
    if (!case_state(queue.db, code, status, id)) { api::error(sock, 404, "case not found"); return; }
    if (status == "actioned" || status == "dismissed") { api::error(sock, 409, "case is already closed"); return; }
    store::Stmt st;
    st.prepare(queue.db, "UPDATE abuse_cases SET status = ?, updated_at = ? WHERE code = ?");
    std::string now = api::now_string();
    st.bind(1, next);
    st.bind(2, now);
    st.bind(3, code);
    st.run();
    st.finalize();
    record_case_event(queue.db, code, user.id, "state", next);
    api::ok_json(sock, json{{"code", code}, {"status", next}});
}

// Shared shape of the closing actions: an open case, a reason, then the state change.
inline bool open_case_for_action(store::Handle db, int sock, const std::string& code, std::string& status, long long& id) {
    if (!case_state(db, code, status, id)) { api::error(sock, 404, "case not found"); return false; }
    if (status == "actioned" || status == "dismissed") { api::error(sock, 409, "case is already closed"); return false; }
    return true;
}

// POST /api/moderation/cases/{code}/warn — a warning to the site owner; the case is actioned.
template <class Storage>
void handle_case_warn(Storage& db, int sock, const User& user, const std::string& code, const json& payload) {
    if (!user_can_moderate(db, user)) { api::error(sock, 403, "moderator access required"); return; }
    std::string domain = lowercase(payload.is_object() ? payload.value("domain", "") : "");
    std::string reason = payload.is_object() ? payload.value("reason", "") : "";
    if (!api::valid_domain(domain)) { api::error(sock, 400, "domain is required"); return; }
    if (reason.empty() || reason.size() > 1000) { api::error(sock, 400, "reason is required (up to 1000 characters)"); return; }
    jobs::Db queue;
    if (!queue) { api::error(sock, 500, "moderation is not available"); return; }
    std::string status;
    long long id = 0;
    if (!open_case_for_action(queue.db, sock, code, status, id)) return;
    record_case_event(queue.db, code, user.id, "warning", domain + ": " + reason);
    abuse::append_audit(queue.db, user.id, "warning", domain, code + ": " + reason);
    close_case(queue.db, code, "actioned");
    notify_by_email(queue.db, "site_warned", owner_email(queue.db, domain), domain,
                    "Aviso sobre o seu site",
                    "Recebemos uma denúncia sobre " + domain + " e registramos um aviso. Motivo: " + reason +
                    ". Você pode responder pelo painel.");
    api::ok_json(sock, json{{"code", code}, {"status", "actioned"}, {"domain", domain}});
}

// POST /api/moderation/cases/{code}/dismiss — the report is not upheld; the reporter is told when they left a contact.
template <class Storage>
void handle_case_dismiss(Storage& db, int sock, const User& user, const std::string& code, const json& payload) {
    if (!user_can_moderate(db, user)) { api::error(sock, 403, "moderator access required"); return; }
    std::string reason = payload.is_object() ? payload.value("reason", "") : "";
    if (reason.empty() || reason.size() > 1000) { api::error(sock, 400, "reason is required (up to 1000 characters)"); return; }
    jobs::Db queue;
    if (!queue) { api::error(sock, 500, "moderation is not available"); return; }
    std::string status;
    long long id = 0;
    if (!open_case_for_action(queue.db, sock, code, status, id)) return;
    store::Stmt st;
    st.prepare(queue.db, "SELECT target, contact FROM abuse_cases WHERE code = ?");
    st.bind(1, code);
    std::string target, contact;
    if (st.row()) {
        target = st.text(0);
        contact = st.text(1);
    }
    st.finalize();
    record_case_event(queue.db, code, user.id, "dismissed", reason);
    abuse::append_audit(queue.db, user.id, "dismiss", code, reason);
    close_case(queue.db, code, "dismissed");
    notify_by_email(queue.db, "report_dismissed", contact, code,
                    "Resultado da sua denúncia " + code,
                    "A denúncia " + code + " sobre " + target + " foi analisada e não foi confirmada. Motivo: " + reason + ".");
    api::ok_json(sock, json{{"code", code}, {"status", "dismissed"}});
}

// POST /api/moderation/cases/{code}/path-block — blocks one path of a domain (410 for that path only).
template <class Storage>
void handle_case_path_block(Storage& db, int sock, const User& user, const std::string& code, const json& payload) {
    if (!user_can_moderate(db, user)) { api::error(sock, 403, "moderator access required"); return; }
    std::string domain = lowercase(payload.is_object() ? payload.value("domain", "") : "");
    std::string path = abuse::normalise_path(payload.is_object() ? payload.value("path", "") : "");
    std::string reason = payload.is_object() ? payload.value("reason", "") : "";
    if (!api::valid_domain(domain)) { api::error(sock, 400, "domain is required"); return; }
    if (path.empty()) { api::error(sock, 400, "path must start with / and must not contain .. or a query string"); return; }
    if (reason.empty() || reason.size() > 1000) { api::error(sock, 400, "reason is required (up to 1000 characters)"); return; }
    jobs::Db queue;
    if (!queue) { api::error(sock, 500, "moderation is not available"); return; }
    std::string status;
    long long case_id = 0;
    if (!open_case_for_action(queue.db, sock, code, status, case_id)) return;
    store::Stmt st;
    st.prepare(queue.db, "INSERT INTO path_blocks (domain, path, case_id, actor_id, reason, created_at) VALUES (?,?,?,?,?,?)");
    std::string now = api::now_string();
    st.bind(1, domain);
    st.bind(2, path);
    st.bind(3, case_id);
    st.bind(4, user.id);
    st.bind(5, reason);
    st.bind(6, now);
    st.run();
    long long block_id = store::last_insert_id(queue.db);
    st.finalize();
    record_case_event(queue.db, code, user.id, "path_blocked", domain + path);
    abuse::append_audit(queue.db, user.id, "path_block", domain + path, code + ": " + reason);
    close_case(queue.db, code, "actioned");
    notify_by_email(queue.db, "path_blocked", owner_email(queue.db, domain), domain,
                    "Um conteúdo do seu site foi bloqueado",
                    "O endereço " + path + " de " + domain + " foi bloqueado. Motivo: " + reason +
                    ". O restante do site continua no ar. Você pode enviar uma apelação pelo painel.");
    api::send_json(sock, "201 Created", json{{"id", block_id}, {"domain", domain}, {"path", path}, {"case", code}});
}

// POST /api/moderation/path-blocks/{id}/lift — removes a path block, with a reason.
template <class Storage>
void handle_path_block_lift(Storage& db, int sock, const User& user, const std::string& raw_id, const json& payload) {
    if (!user_can_moderate(db, user)) { api::error(sock, 403, "moderator access required"); return; }
    std::string reason = payload.is_object() ? payload.value("reason", "") : "";
    if (reason.empty()) { api::error(sock, 400, "reason is required"); return; }
    long long id = 0;
    try { id = std::stoll(raw_id); } catch (...) { api::error(sock, 404, "path block not found"); return; }
    jobs::Db queue;
    if (!queue) { api::error(sock, 500, "moderation is not available"); return; }
    store::Stmt st;
    st.prepare(queue.db, "SELECT domain, path FROM path_blocks WHERE id = ? AND active = 1");
    st.bind(1, id);
    if (!st.row()) { st.finalize(); api::error(sock, 404, "no active path block with that id"); return; }
    std::string subject = st.text(0);
    subject += st.text(1);
    st.finalize();
    st.prepare(queue.db, "UPDATE path_blocks SET active = 0, lifted_at = ? WHERE id = ?");
    std::string now = api::now_string();
    st.bind(1, now);
    st.bind(2, id);
    st.run();
    st.finalize();
    abuse::append_audit(queue.db, user.id, "path_unblock", subject, reason);
    api::ok_json(sock, json{{"id", id}, {"status", "lifted"}});
}

// POST /api/moderation/cases/{code}/hold and .../hold/release — a legal hold keeps the case's
// personal data out of the retention purge.
template <class Storage>
void handle_case_hold(Storage& db, int sock, const User& user, const std::string& code, const json& payload, bool release) {
    if (!user_can_moderate(db, user)) { api::error(sock, 403, "moderator access required"); return; }
    std::string reason = payload.is_object() ? payload.value("reason", "") : "";
    if (reason.empty() || reason.size() > 1000) { api::error(sock, 400, "reason is required (up to 1000 characters)"); return; }
    jobs::Db queue;
    if (!queue) { api::error(sock, 500, "moderation is not available"); return; }
    std::string status;
    long long id = 0;
    if (!case_state(queue.db, code, status, id)) { api::error(sock, 404, "case not found"); return; }
    store::Stmt st;
    if (release) {
        if (!case_on_hold(queue.db, code)) { api::error(sock, 404, "no active hold on this case"); return; }
        st.prepare(queue.db, "UPDATE legal_holds SET active = 0, released_at = ? WHERE case_code = ? AND active = 1");
        std::string now = api::now_string();
        st.bind(1, now);
        st.bind(2, code);
    } else {
        st.prepare(queue.db, "INSERT INTO legal_holds (case_code, reason, actor_id, created_at) VALUES (?,?,?,?)");
        std::string now = api::now_string();
        st.bind(1, code);
        st.bind(2, reason);
        st.bind(3, user.id);
        st.bind(4, now);
    }
    st.run();
    st.finalize();
    record_case_event(queue.db, code, user.id, release ? "hold_released" : "hold", reason);
    abuse::append_audit(queue.db, user.id, release ? "hold_release" : "hold", code, reason);
    api::ok_json(sock, json{{"code", code}, {"on_hold", !release}});
}

// POST /api/moderation/retention — {"apply": true} purges, otherwise counts only. The purge needs
// RETENTION_MODE=enforce as well; in the default report mode the answer is the same count without changes.
template <class Storage>
void handle_retention(Storage& db, int sock, const User& user, const json& payload) {
    if (!user_can_moderate(db, user)) { api::error(sock, 403, "moderator access required"); return; }
    bool apply = payload.is_object() && payload.value("apply", false);
    jobs::Db queue;
    if (!queue) { api::error(sock, 500, "retention is not available"); return; }
    abuse::RetentionCounts counts = apply ? abuse::retention_apply(queue.db) : abuse::retention_report(queue.db);
    std::string mode = abuse::retention_enforced() ? "enforce" : "report";
    abuse::append_audit(queue.db, user.id, apply ? "retention_apply" : "retention_report", "retention",
                        "mode=" + mode + " cases=" + std::to_string(counts.cases) +
                        " notifications=" + std::to_string(counts.notifications));
    api::ok_json(sock, json{{"mode", mode}, {"applied", apply && abuse::retention_enforced()},
                            {"cases", counts.cases}, {"notifications", counts.notifications}, {"held", counts.held}});
}

// GET /api/privacy/subprocessors — the public list, read from ops/privacy/subprocessors.yaml.
inline void handle_subprocessors(int sock) {
    std::string engine = api::engine_dir();
    std::string file = engine + "/../ops/privacy/subprocessors.yaml";
    int rc = -1;
    std::string out = api::run_process({"python3", "-c",
        "import json,sys,yaml; print(json.dumps(yaml.safe_load(open(sys.argv[1], encoding='utf-8'))))", file}, 10, rc);
    if (rc != 0) { api::error(sock, 500, "subprocessor list is not available"); return; }
    try {
        api::ok_json(sock, json::parse(out));
    } catch (...) {
        api::error(sock, 500, "subprocessor list is not available");
    }
}

// GET /api/moderation/incidents — incidents with their timeline and actions.
template <class Storage>
void handle_incident_list(Storage& db, int sock, const User& user) {
    if (!user_can_moderate(db, user)) { api::error(sock, 403, "moderator access required"); return; }
    jobs::Db queue;
    if (!queue) { api::error(sock, 500, "incidents are not available"); return; }
    store::Stmt st;
    st.prepare(queue.db, "SELECT id, severity, scope, summary, timeline, actions, opened_at, closed_at FROM incidents ORDER BY id DESC LIMIT 200");
    json incidents = json::array();
    auto text = [&](int c) {
        return st.text(c);
    };
    auto list = [](const std::string& raw) {
        try { return raw.empty() ? json::array() : json::parse(raw); } catch (...) { return json::array(); }
    };
    while (st.row()) {
        incidents.push_back(json{{"id", st.i64(0)}, {"severity", text(1)}, {"scope", text(2)},
                                 {"summary", text(3)}, {"timeline", list(text(4))}, {"actions", list(text(5))},
                                 {"opened_at", text(6)}, {"closed_at", text(7)}});
    }
    st.finalize();
    api::ok_json(sock, json{{"incidents", incidents}});
}

// POST /api/moderation/incidents/{id}/entries — adds a timeline entry or an action. Body: {"kind": "timeline"|"action", "text": "..."}.
template <class Storage>
void handle_incident_entry(Storage& db, int sock, const User& user, const std::string& raw_id, const json& payload) {
    if (!user_can_moderate(db, user)) { api::error(sock, 403, "moderator access required"); return; }
    std::string kind = payload.is_object() ? payload.value("kind", "") : "";
    std::string text = payload.is_object() ? payload.value("text", "") : "";
    if (kind != "timeline" && kind != "action") { api::error(sock, 400, "kind must be timeline or action"); return; }
    if (text.empty() || text.size() > 2000) { api::error(sock, 400, "text is required (up to 2000 characters)"); return; }
    long long id = 0;
    try { id = std::stoll(raw_id); } catch (...) { api::error(sock, 404, "incident not found"); return; }
    jobs::Db queue;
    if (!queue) { api::error(sock, 500, "incidents are not available"); return; }
    store::Stmt st;
    st.prepare(queue.db, "SELECT timeline, actions, closed_at FROM incidents WHERE id = ?");
    st.bind(1, id);
    if (!st.row()) { st.finalize(); api::error(sock, 404, "incident not found"); return; }
    std::string column = kind == "timeline" ? "timeline" : "actions";
    std::string raw = st.text(kind == "timeline" ? 0 : 1);
    bool closed = std::string(st.text(2)) != "";
    st.finalize();
    if (closed) { api::error(sock, 409, "incident is closed"); return; }
    json entries = json::array();
    try { if (!raw.empty()) entries = json::parse(raw); } catch (...) { entries = json::array(); }
    std::string now = api::now_string();
    entries.push_back(json{{"at", now}, {"by", user.id}, {"text", text}});
    st.prepare(queue.db, ("UPDATE incidents SET " + column + " = ? WHERE id = ?").c_str());
    std::string dumped = entries.dump();
    st.bind(1, dumped);
    st.bind(2, id);
    st.run();
    st.finalize();
    abuse::append_audit(queue.db, user.id, "incident_" + kind, "incident-" + std::to_string(id), text);
    api::ok_json(sock, json{{"id", id}, {"kind", kind}, {"count", entries.size()}});
}

// POST /api/moderation/incidents/{id}/close — closes the incident; further entries are refused.
template <class Storage>
void handle_incident_close(Storage& db, int sock, const User& user, const std::string& raw_id) {
    if (!user_can_moderate(db, user)) { api::error(sock, 403, "moderator access required"); return; }
    long long id = 0;
    try { id = std::stoll(raw_id); } catch (...) { api::error(sock, 404, "incident not found"); return; }
    jobs::Db queue;
    if (!queue) { api::error(sock, 500, "incidents are not available"); return; }
    store::Stmt st;
    st.prepare(queue.db, "UPDATE incidents SET closed_at = ? WHERE id = ? AND closed_at = ''");
    std::string now = api::now_string();
    st.bind(1, now);
    st.bind(2, id);
    st.run();
    bool changed = store::changes(queue.db) > 0;
    st.finalize();
    if (!changed) { api::error(sock, 404, "no open incident with that id"); return; }
    abuse::append_audit(queue.db, user.id, "incident_close", "incident-" + std::to_string(id), "");
    api::ok_json(sock, json{{"id", id}, {"closed_at", now}});
}

// GET /api/moderation/suspensions — active suspensions and path blocks, most recent first.
template <class Storage>
void handle_suspension_list(Storage& db, int sock, const User& user) {
    if (!user_can_moderate(db, user)) { api::error(sock, 403, "moderator access required"); return; }
    jobs::Db queue;
    if (!queue) { api::error(sock, 500, "moderation is not available"); return; }
    json suspensions = json::array();
    store::Stmt st;
    st.prepare(queue.db, "SELECT id, domain, reason, case_id, actor_id, created_at FROM site_suspensions WHERE active = 1 ORDER BY id DESC LIMIT 200");
    while (st.row()) {
        suspensions.push_back(json{{"id", st.i64(0)},
                                   {"domain", st.text(1)},
                                   {"reason", st.text(2)},
                                   {"case_id", st.i64(3)},
                                   {"actor_id", st.i64(4)},
                                   {"created_at", st.text(5)}});
    }
    st.finalize();
    json paths = json::array();
    st.prepare(queue.db, "SELECT id, domain, path, reason, actor_id, created_at FROM path_blocks WHERE active = 1 ORDER BY id DESC LIMIT 200");
    while (st.row()) {
        paths.push_back(json{{"id", st.i64(0)},
                             {"domain", st.text(1)},
                             {"path", st.text(2)},
                             {"reason", st.text(3)},
                             {"actor_id", st.i64(4)},
                             {"created_at", st.text(5)}});
    }
    st.finalize();
    api::ok_json(sock, json{{"suspensions", suspensions}, {"path_blocks", paths}});
}

// ---- Site import (openspec: add-site-migration-import, groups 3 and 4) ----
// Preview: fetch the page (import_fetch.h), extract facts and map them. Create: consume the preview
// token, map the stored facts for the chosen template, write the site and record the ownership
// statement. The engine does the parsing; the edge does the fetch and the bookkeeping.
constexpr int kImportPreviewSeconds = 1800;
constexpr const char* kImportStatementVersion = "v1";

inline std::string engine_stdin(const std::string& arg, const json& payload, int timeout, int& rc, const std::string& engine) {
    return api::run_process({"python3", engine + "/site_import.py", arg}, timeout, rc, 512 * 1024, payload.dump());
}

// Removes previews past their expiry. Cheap; runs on every import request.
template <class Storage>
void purge_import_previews(Storage& db) {
    (void)db;
    jobs::Db queue;
    if (!queue) return;
    store::Stmt st;
    st.prepare(queue.db, "DELETE FROM import_previews WHERE expires_at < ?");
    st.bind(1, api::now_epoch());
    st.run();
    st.finalize();
}

// Loads a preview owned by this user. Returns 0 when found, otherwise the HTTP status to answer with.
inline int load_import_preview(store::Handle db, const User& user, const std::string& token, std::string& facts_text,
                               std::string& source_host, std::string& error) {
    store::Stmt st;
    st.prepare(db, "SELECT user_id, facts_json, source_host, expires_at FROM import_previews WHERE token = ?");
    st.bind(1, token);
    int status = 0;
    if (!st.row()) {
        status = 404;
        error = "a prévia não existe ou já foi usada";
    } else if (st.i64(0) != user.id) {
        status = 403;
        error = "esta prévia pertence a outra conta";
    } else if (st.i64(3) < api::now_epoch()) {
        status = 410;
        error = "a prévia expirou; envie o endereço de novo";
    } else {
        facts_text = st.text(1);
        source_host = st.text(2);
    }
    st.finalize();
    return status;
}

// POST /api/sites/import/preview — body: {"url": "https://..."}. Answers with the mapping report and a token.
template <class Storage>
void handle_import_preview(Storage& db, int sock, const User& user, const json& payload) {
    purge_import_previews(db);
    if (!api::rate_limit_allow("site-import:" + std::to_string(user.id))) {
        api::send_json(sock, "429 Too Many Requests", json{{"error", "too many imports, try again later"}});
        return;
    }
    std::string url = payload.is_object() ? payload.value("url", "") : "";
    auto fetched = import_fetch::fetch_page(url);
    if (fetched.code != 0) {
        api::error(sock, fetched.code, fetched.error);
        return;
    }
    std::string engine = api::engine_dir();
    if (engine.empty()) { api::error(sock, 500, "site engine is not available"); return; }

    int rc = -1;
    std::string out = engine_stdin("extract", json{{"html", fetched.body}, {"url", fetched.final_url}}, 20, rc, engine);
    json facts;
    try { facts = json::parse(out); } catch (...) { rc = -1; }
    if (rc != 0 || !facts.is_object()) { api::error(sock, 500, "não foi possível analisar a página"); return; }

    out = engine_stdin("map", json{{"facts", facts}}, 20, rc, engine);
    json report;
    try { report = json::parse(out); } catch (...) { rc = -1; }
    if (rc != 0 || !report.is_object()) { api::error(sock, 500, "não foi possível analisar a página"); return; }
    if (!report.value("usable", false)) {
        api::error(sock, 422, report.value("reason", "A página não tem conteúdo que possamos importar."));
        return;
    }

    std::string token = api::random_token("imp_");
    std::string host = facts.value("source_host", "");
    jobs::Db queue;
    if (!queue) { api::error(sock, 500, "site import is not available"); return; }
    store::Stmt st;
    st.prepare(queue.db, "INSERT INTO import_previews (token, user_id, source_url, source_host, facts_json, expires_at, created_at) VALUES (?,?,?,?,?,?,?)");
    std::string now = api::now_string();
    std::string facts_text = facts.dump();
    st.bind(1, token);
    st.bind(2, user.id);
    st.bind(3, fetched.final_url);
    st.bind(4, host);
    st.bind(5, facts_text);
    st.bind(6, api::now_epoch() + kImportPreviewSeconds);
    st.bind(7, now);
    st.run();
    st.finalize();

    api::send_json(sock, "201 Created", json{
        {"token", token}, {"expires_in", kImportPreviewSeconds}, {"source_host", host},
        {"template", report["template"]}, {"data", report["data"]}, {"mapped", report["mapped"]},
        {"unmapped", report["unmapped"]}, {"errors", report["errors"]}});
}

// POST /api/sites/import/map — body: {"token": "...", "template": "..."}. Maps the same facts onto another template.
template <class Storage>
void handle_import_map(Storage& db, int sock, const User& user, const json& payload) {
    (void)db;
    std::string token = payload.is_object() ? payload.value("token", "") : "";
    std::string tpl = payload.is_object() ? payload.value("template", "") : "";
    if (!api::valid_template_name(tpl)) { api::error(sock, 400, "invalid template name"); return; }
    jobs::Db queue;
    if (!queue) { api::error(sock, 500, "site import is not available"); return; }
    std::string facts_text, host, why;
    int status = load_import_preview(queue.db, user, token, facts_text, host, why);
    if (status) { api::error(sock, status, why); return; }
    std::string engine = api::engine_dir();
    int rc = -1;
    std::string out = engine_stdin("map", json{{"facts", json::parse(facts_text)}, {"template", tpl}}, 20, rc, engine);
    json report;
    try { report = json::parse(out); } catch (...) { rc = -1; }
    if (rc != 0 || !report.is_object()) { api::error(sock, 500, "não foi possível mapear a página"); return; }
    api::ok_json(sock, report);
}

// POST /api/sites/import — body: {"token", "template", "owner_statement": true}. Creates the site.
template <class Storage>
void handle_import_create(Storage& db, int sock, const User& user, const json& payload) {
    std::string token = payload.is_object() ? payload.value("token", "") : "";
    std::string tpl = payload.is_object() ? payload.value("template", "") : "";
    bool statement = payload.is_object() && payload.value("owner_statement", false);
    if (!statement) {
        api::error(sock, 400, "confirme que você é o dono do site ou tem permissão para copiá-lo");
        return;
    }
    if (!api::valid_template_name(tpl)) { api::error(sock, 400, "invalid template name"); return; }
    jobs::Db queue;
    if (!queue) { api::error(sock, 500, "site import is not available"); return; }
    std::string facts_text, host, why;
    int status = load_import_preview(queue.db, user, token, facts_text, host, why);
    if (status) { api::error(sock, status, why); return; }

    // Single use: the row goes before the site is written, so a repeated confirm cannot create twice.
    store::Stmt st;
    st.prepare(queue.db, "DELETE FROM import_previews WHERE token = ? AND user_id = ?");
    st.bind(1, token);
    st.bind(2, user.id);
    st.run();
    bool consumed = store::changes(queue.db) > 0;
    st.finalize();
    if (!consumed) { api::error(sock, 409, "a prévia já foi usada"); return; }

    std::string engine = api::engine_dir();
    int rc = -1;
    std::string out = engine_stdin("map", json{{"facts", json::parse(facts_text)}, {"template", tpl}}, 20, rc, engine);
    json report;
    try { report = json::parse(out); } catch (...) { rc = -1; }
    if (rc != 0 || !report.is_object() || !report.value("usable", false)) {
        api::error(sock, 422, "não foi possível mapear a página para este template");
        return;
    }
    if (!report["errors"].empty()) {
        api::send_json(sock, "422 Unprocessable Entity", json{{"error", "o conteúdo importado não passou na validação"},
                                                             {"errors", report["errors"]}});
        return;
    }

    std::string name = report["data"]["site"]["title"].get<std::string>();
    if (name.size() > 64) name = name.substr(0, 64);
    std::string base = api::slugify(name.empty() ? host : name) + "-u" + std::to_string(user.id);
    UserSite site{-1, user.id, name.empty() ? host : name, base, tpl, api::now_string(), 1};
    if (!reserve_site(db, site, base, engine)) {
        api::error(sock, 409, "could not reserve a domain for this site, try again");
        return;
    }
    const std::string domain = site.domain;

    out = engine_stdin("create", json{{"template", tpl}, {"domain", domain}, {"data", report["data"]}}, 60, rc, engine);
    if (rc != 0 || !std::filesystem::exists(engine + "/output/" + domain + "/index.html")) {
        db.template remove<UserSite>(site.id);   // release the reserved domain
        api::error(sock, 500, "não foi possível criar o site importado");
        return;
    }

    abuse::append_audit(queue.db, user.id, "site_import", domain,
                        std::string("statement=") + kImportStatementVersion + " source=" + host);
    api::send_json(sock, "201 Created", json{{"site", site_json(site)}, {"unmapped", report["unmapped"]}});
}

// ---- Lead forms (openspec: add-growth-features, group 1) ----
// Submission is public and answers the same 404 for unknown, disabled and suspended sites, so it does not
// reveal which hosts exist. A honeypot submission is accepted and discarded silently. The time token is an
// HMAC the engine signed into the page (ai-landing-engine/lead_form.py); the key is derived from DEPLOY_SECRET.
constexpr size_t kFormMaxBody = 16 * 1024;
constexpr long long kFormMinAgeSeconds = 2;
constexpr long long kFormClockSkewSeconds = 60;
constexpr const char* kFormTokenLabel = "form-token-v1";

inline std::string percent_decode(const std::string& in) {
    std::string out;
    for (size_t i = 0; i < in.size(); ++i) {
        char c = in[i];
        if (c == '+') {
            out += ' ';
        } else if (c == '%' && i + 2 < in.size() && std::isxdigit(static_cast<unsigned char>(in[i + 1])) &&
                   std::isxdigit(static_cast<unsigned char>(in[i + 2]))) {
            out += static_cast<char>(std::stoi(in.substr(i + 1, 2), nullptr, 16));
            i += 2;
        } else {
            out += c;
        }
    }
    return out;
}

// Fields of a form post. Returns false for a content type the form does not accept.
inline bool parse_form_fields(const std::string& body, const std::string& content_type,
                              std::map<std::string, std::string>& fields) {
    std::string type = lowercase(content_type.substr(0, content_type.find(';')));
    if (type == "application/x-www-form-urlencoded") {
        size_t start = 0;
        while (start <= body.size()) {
            size_t amp = body.find('&', start);
            std::string pair = body.substr(start, amp == std::string::npos ? std::string::npos : amp - start);
            size_t eq = pair.find('=');
            if (!pair.empty()) {
                fields[percent_decode(pair.substr(0, eq))] =
                    eq == std::string::npos ? "" : percent_decode(pair.substr(eq + 1));
            }
            if (amp == std::string::npos) break;
            start = amp + 1;
        }
        return true;
    }
    if (type == "application/json") {
        try {
            json parsed = json::parse(body);
            if (!parsed.is_object()) return false;
            for (auto& [key, value] : parsed.items()) {
                if (value.is_string()) fields[key] = value.get<std::string>();
                else if (value.is_boolean()) fields[key] = value.get<bool>() ? "on" : "";
            }
            return true;
        } catch (...) {
            return false;
        }
    }
    return false;
}

inline std::string hex_of(const unsigned char* bytes, unsigned int n) {
    static const char* digits = "0123456789abcdef";
    std::string out;
    for (unsigned int i = 0; i < n; ++i) { out += digits[bytes[i] >> 4]; out += digits[bytes[i] & 0x0f]; }
    return out;
}

// True when the token was issued for this domain, is signed with the current key, and is old enough.
inline bool form_token_valid(const std::string& domain, const std::string& token) {
    const char* secret = std::getenv("DEPLOY_SECRET");
    if (!secret || !*secret) return false;
    unsigned char key[EVP_MAX_MD_SIZE];
    unsigned int key_len = 0;
    HMAC(EVP_sha256(), secret, static_cast<int>(std::strlen(secret)),
         reinterpret_cast<const unsigned char*>(kFormTokenLabel), std::strlen(kFormTokenLabel), key, &key_len);

    size_t dot = token.find('.');
    if (dot == std::string::npos || dot == 0 || dot > 12) return false;
    std::string ts_text = token.substr(0, dot), given = token.substr(dot + 1);
    for (char c : ts_text) if (!std::isdigit(static_cast<unsigned char>(c))) return false;
    long long issued = std::stoll(ts_text);
    long long now = api::now_epoch();
    if (now - issued < kFormMinAgeSeconds || issued - now > kFormClockSkewSeconds) return false;

    std::string message = domain + "|" + ts_text;
    unsigned char mac[EVP_MAX_MD_SIZE];
    unsigned int mac_len = 0;
    HMAC(EVP_sha256(), key, static_cast<int>(key_len), reinterpret_cast<const unsigned char*>(message.data()),
         message.size(), mac, &mac_len);
    std::string expected = hex_of(mac, mac_len);
    return given.size() == expected.size() && CRYPTO_memcmp(given.data(), expected.data(), given.size()) == 0;
}

struct FormSettings {
    bool enabled = false;
    std::vector<std::string> fields;
    std::vector<std::string> required;
    std::string consent_text;
    std::string consent_version;
    std::string notify_email;
    int retention_days = 365;
};

inline json form_settings_json(const FormSettings& f) {
    return json{{"enabled", f.enabled}, {"fields", f.fields}, {"required", f.required},
                {"consent_text", f.consent_text}, {"consent_version", f.consent_version},
                {"notify_email", f.notify_email}, {"retention_days", f.retention_days}};
}

inline bool load_form_settings(store::Handle db, const std::string& domain, FormSettings& out) {
    store::Stmt st;
    st.prepare(db, "SELECT enabled, fields_json, required_json, consent_text, consent_version, notify_email, retention_days"
                           " FROM form_settings WHERE site_domain = ?");
    st.bind(1, domain);
    bool found = st.row();
    if (found) {
        auto text = [&](int c) {
            return st.text(c);
        };
        out.enabled = st.i32(0) != 0;
        out.fields = json::parse(text(1)).get<std::vector<std::string>>();
        out.required = json::parse(text(2)).get<std::vector<std::string>>();
        out.consent_text = text(3);
        out.consent_version = text(4);
        out.notify_email = text(5);
        out.retention_days = st.i32(6);
    }
    st.finalize();
    return found;
}

inline bool plausible_email(const std::string& e) {
    if (e.size() < 6 || e.size() > 254) return false;
    size_t at = e.find('@');
    if (at == std::string::npos || at == 0 || e.find('@', at + 1) != std::string::npos) return false;
    std::string domain = e.substr(at + 1);
    size_t dot = domain.rfind('.');
    if (dot == std::string::npos || dot == 0 || domain.size() - dot < 3) return false;
    for (char c : e) {
        if (std::isspace(static_cast<unsigned char>(c)) || c == '<' || c == '>' || c == '"' || c == '\'') return false;
    }
    return true;
}

inline bool plausible_phone(const std::string& p) {
    int digits = 0;
    for (char c : p) {
        if (std::isdigit(static_cast<unsigned char>(c))) ++digits;
        else if (!(c == ' ' || c == '+' || c == '(' || c == ')' || c == '-')) return false;
    }
    return digits >= 6 && p.size() <= 30;
}

// Control bytes other than tab and newline are not allowed in any field.
inline bool has_control(const std::string& text, bool allow_newlines) {
    for (char c : text) {
        unsigned char u = static_cast<unsigned char>(c);
        if (u == '\t' || (allow_newlines && (u == '\n' || u == '\r'))) continue;
        if (u < 0x20 || u == 0x7f) return true;
    }
    return false;
}

inline std::string trimmed(const std::map<std::string, std::string>& fields, const std::string& key) {
    auto it = fields.find(key);
    if (it == fields.end()) return "";
    size_t start = it->second.find_first_not_of(" \t\r\n");
    if (start == std::string::npos) return "";
    size_t end = it->second.find_last_not_of(" \t\r\n");
    return it->second.substr(start, end - start + 1);
}

// Spam score (openspec: add-growth-features, 1.4). Links, a name without letters and shouting are the
// usual signs. A score of kSpamThreshold or more quarantines the lead: it is stored for the owner to look at,
// but no notice is sent. The visitor is answered the same way either way.
constexpr int kSpamThreshold = 3;

inline int spam_score(const std::string& name, const std::string& message) {
    int score = 0;
    size_t links = 0;
    for (const char* marker : {"http://", "https://", "www."}) {
        size_t pos = 0;
        while ((pos = message.find(marker, pos)) != std::string::npos) { ++links; pos += std::strlen(marker); }
    }
    if (links >= 4) score += 3;
    else if (links >= 2) score += 2;
    bool name_has_letter = false;
    for (char c : name) if (std::isalpha(static_cast<unsigned char>(c))) { name_has_letter = true; break; }
    if (!name.empty() && !name_has_letter) score += 2;
    int run = 1, longest = 1;
    for (size_t i = 1; i < message.size(); ++i) {
        run = message[i] == message[i - 1] ? run + 1 : 1;
        longest = std::max(longest, run);
    }
    if (longest >= 8) score += 1;
    size_t letters = 0, upper = 0;
    for (char c : message) {
        if (std::isalpha(static_cast<unsigned char>(c))) { ++letters; if (std::isupper(static_cast<unsigned char>(c))) ++upper; }
    }
    if (letters >= 20 && upper * 10 >= letters * 9) score += 1;
    return score;
}

// POST /forms/{host} — the public submission. Accepts the lead and its owner notice in one transaction.
inline void handle_form_submit(int sock, const std::string& raw_domain, const std::string& body,
                               const std::string& content_type, const std::string& client_ip) {
    // Rollback switch (openspec: add-growth-features, 4.3): with LEAD_FORMS_ENABLED=false nothing is accepted.
    if (!api::env_flag("LEAD_FORMS_ENABLED", true)) { api::error(sock, 404, "not found"); return; }
    std::string domain = lowercase(raw_domain);
    if (!api::valid_domain(domain)) { api::error(sock, 404, "not found"); return; }
    if (body.size() > kFormMaxBody) { api::error(sock, 413, "form is too large"); return; }
    jobs::Db queue;
    if (!queue) { api::error(sock, 500, "forms are not available"); return; }

    std::map<std::string, std::string> fields;
    if (!parse_form_fields(body, content_type, fields)) {
        api::error(sock, 415, "unsupported content type");
        return;
    }
    FormSettings settings;
    if (abuse::access_blocked(queue.db, domain, "/") || !load_form_settings(queue.db, domain, settings) ||
        !settings.enabled) {
        api::error(sock, 404, "not found");
        return;
    }
    // Honeypot: a filled hidden field means a bot. Answer as if it worked and store nothing.
    if (!trimmed(fields, "website").empty()) {
        api::send_json(sock, "202 Accepted", json{{"status", "received"}});
        return;
    }
    if (!api::rate_limit_allow("form-site:" + domain) || !api::rate_limit_allow("form-ip:" + client_ip + "|" + domain)) {
        api::send_json(sock, "429 Too Many Requests", json{{"error", "too many submissions, try again later"}});
        return;
    }
    if (!form_token_valid(domain, trimmed(fields, "t"))) {
        api::error(sock, 403, "this form expired; reload the page and send it again");
        return;
    }

    json errors = json::object();
    auto enabled = [&](const std::string& f) {
        return std::find(settings.fields.begin(), settings.fields.end(), f) != settings.fields.end();
    };
    auto is_required = [&](const std::string& f) {
        return std::find(settings.required.begin(), settings.required.end(), f) != settings.required.end();
    };
    std::string name = trimmed(fields, "name"), email = trimmed(fields, "email"),
                phone = trimmed(fields, "phone"), message = trimmed(fields, "message");
    if (enabled("name")) {
        if (name.empty() && is_required("name")) errors["name"] = "é obrigatório";
        else if (!name.empty() && (name.size() < 2 || name.size() > 120 || has_control(name, false)))
            errors["name"] = "deve ter de 2 a 120 caracteres";
    }
    if (enabled("email")) {
        if (email.empty() && is_required("email")) errors["email"] = "é obrigatório";
        else if (!email.empty() && !plausible_email(email)) errors["email"] = "e-mail inválido";
    }
    if (enabled("phone")) {
        if (phone.empty() && is_required("phone")) errors["phone"] = "é obrigatório";
        else if (!phone.empty() && !plausible_phone(phone)) errors["phone"] = "telefone inválido";
    }
    if (enabled("message")) {
        if (message.empty() && is_required("message")) errors["message"] = "é obrigatório";
        else if (!message.empty() && (message.size() < 10 || message.size() > 2000 || has_control(message, true)))
            errors["message"] = "deve ter de 10 a 2000 caracteres";
    }
    if (trimmed(fields, "consent") != "on") errors["consent"] = "é necessário aceitar o uso dos dados";
    if (!errors.empty()) {
        api::send_json(sock, "422 Unprocessable Entity", json{{"errors", errors}});
        return;
    }

    long long now = api::now_epoch();
    std::string timestamp = api::now_string();
    bool quarantined = spam_score(name, message) >= kSpamThreshold;
    store::Stmt st;
    store::begin_write(queue.db);
    st.prepare(queue.db, "INSERT INTO leads (site_domain, name, email, phone, message, consent_text, consent_version, source_page, status, created_at, expires_at)"
        " VALUES (?,?,?,?,?,?,?,'/',?,?,?)");
    st.bind(1, domain);
    st.bind(2, name);
    st.bind(3, email);
    st.bind(4, phone);
    st.bind(5, message);
    st.bind(6, settings.consent_text);
    st.bind(7, settings.consent_version);
    std::string state = quarantined ? "quarantine" : "new";
    st.bind(8, state);
    st.bind(9, timestamp);
    st.bind(10, now + static_cast<long long>(settings.retention_days) * 86400);
    st.run();
    long long lead_id = store::last_insert_id(queue.db);
    st.finalize();

    // The notice carries no lead data: it says a lead arrived and where to read it. Quarantined leads get none.
    if (quarantined) {
        store::commit(queue.db);
        api::send_json(sock, "202 Accepted", json{{"status", "received"}});
        return;
    }
    st.prepare(queue.db, "INSERT INTO email_outbox (lead_id, recipient, subject, body, status, attempts, next_attempt_at, created_at)"
        " VALUES (?,?,?,?,'pending',0,?,?)");
    std::string subject = "Novo contato pelo seu site " + domain;
    std::string notice = "Você recebeu um novo contato pelo formulário de " + domain +
                         ". Entre no painel para ver os detalhes.";
    st.bind(1, lead_id);
    st.bind(2, settings.notify_email);
    st.bind(3, subject);
    st.bind(4, notice);
    st.bind(5, now);
    st.bind(6, timestamp);
    st.run();
    st.finalize();
    store::commit(queue.db);

    api::send_json(sock, "202 Accepted", json{{"status", "received"}});
}

// Owner check shared by the form and lead routes. Admins may act on any site.
template <class Storage>
bool owns_site(Storage& db, const User& user, const std::string& domain) {
    if (user_is_admin(db, user)) return true;
    auto sites = db.template get_all<UserSite>(orm::where(orm::c(&UserSite::domain) == domain));
    return !sites.empty() && sites.front().user_id == user.id;
}

// GET /api/sites/{domain}/form — the owner's current settings (defaults when none were saved).
template <class Storage>
void handle_form_get(Storage& db, int sock, const User& user, const std::string& domain) {
    if (!owns_site(db, user, domain)) { api::error(sock, 403, "you do not own this site"); return; }
    jobs::Db queue;
    if (!queue) { api::error(sock, 500, "forms are not available"); return; }
    FormSettings settings;
    if (!load_form_settings(queue.db, domain, settings)) {
        settings.fields = {"name", "email", "phone", "message"};
        settings.required = {"name", "email", "message"};
        settings.retention_days = 365;
    }
    api::ok_json(sock, form_settings_json(settings));
}

// PUT /api/sites/{domain}/form — the engine validates the settings and publishes the site with the form.
template <class Storage>
void handle_form_put(Storage& db, int sock, const User& user, const std::string& domain, const json& payload) {
    if (!owns_site(db, user, domain)) { api::error(sock, 403, "you do not own this site"); return; }
    if (payload.is_object() && payload.value("enabled", false) && billing::enforcing()) {
        // Lead forms are a plan feature (openspec: add-billing-and-reseller, 3.2).
        jobs::Db queue;
        if (!queue) { api::error(sock, 500, "billing is not available"); return; }
        if (!billing::feature_enabled(billing::load_entitlements(queue.db, user.id), "form_leads")) {
            api::send_json(sock, "403 Forbidden", json{{"error", "lead forms are not part of this plan"},
                                                       {"code", "plan_feature_unavailable"}});
            return;
        }
    }
    std::string engine = api::engine_dir();
    if (engine.empty()) { api::error(sock, 500, "site engine is not available"); return; }
    int rc = -1;
    std::string out = api::run_process({"python3", engine + "/site_render.py", "form-set", "--site-dir",
                                        engine + "/output/" + domain}, 60, rc, 256 * 1024, payload.dump());
    json result;
    try { result = json::parse(out); } catch (...) { result = json::object(); }
    if (rc == 3) { api::send_json(sock, "422 Unprocessable Entity", json{{"error", result.value("error", "invalid settings")}}); return; }
    if (rc != 0 || !result.contains("form")) { api::error(sock, 500, "could not publish the form"); return; }

    const json& f = result["form"];
    jobs::Db queue;
    if (!queue) { api::error(sock, 500, "forms are not available"); return; }
    store::Stmt st;
    st.prepare(queue.db, store::sql::upsert("form_settings (site_domain, enabled, fields_json, required_json, consent_text, consent_version,"
        " notify_email, retention_days, updated_at) VALUES (?,?,?,?,?,?,?,?,?)", "site_domain", "enabled, fields_json, required_json, consent_text, consent_version, notify_email, retention_days, updated_at"));
    std::string fields = f["fields"].dump(), required = f["required"].dump(), consent = f["consent_text"].get<std::string>(),
                version = f["consent_version"].get<std::string>(), notify = f["notify_email"].get<std::string>(),
                now = api::now_string();
    st.bind(1, domain);
    st.bind(2, f["enabled"].get<bool>() ? 1 : 0);
    st.bind(3, fields);
    st.bind(4, required);
    st.bind(5, consent);
    st.bind(6, version);
    st.bind(7, notify);
    st.bind(8, f["retention_days"].get<int>());
    st.bind(9, now);
    st.run();
    st.finalize();
    abuse::append_audit(queue.db, user.id, "form_settings", domain, f["enabled"].get<bool>() ? "enabled" : "disabled");
    api::ok_json(sock, json{{"form", f}});
}

// GET /api/sites/{domain}/leads — the owner's leads, newest first.
// Lead states the owner can filter by. "all" leaves out quarantined leads; "quarantine" shows only those.
inline bool lead_filter_ok(const std::string& f) {
    return f == "all" || f == "new" || f == "read" || f == "archived" || f == "quarantine";
}

template <class Storage>
void handle_leads_list(Storage& db, int sock, const User& user, const std::string& domain,
                       const std::string& filter = "all") {
    if (!owns_site(db, user, domain)) { api::error(sock, 403, "you do not own this site"); return; }
    if (!lead_filter_ok(filter)) { api::error(sock, 404, "unknown lead state"); return; }
    jobs::Db queue;
    if (!queue) { api::error(sock, 500, "leads are not available"); return; }
    json leads = json::array();
    store::Stmt st;
    std::string where = filter == "all" ? "status <> 'quarantine'" : "status = ?";
    st.prepare(queue.db, ("SELECT id, name, email, phone, message, consent_version, status, created_at FROM leads"
         " WHERE site_domain = ? AND " + where + " ORDER BY id DESC LIMIT 500").c_str());
    st.bind(1, domain);
    if (filter != "all") st.bind(2, filter);
    auto text = [&](int c) {
        return st.text(c);
    };
    while (st.row()) {
        leads.push_back(json{{"id", st.i64(0)}, {"name", text(1)}, {"email", text(2)},
                             {"phone", text(3)}, {"message", text(4)}, {"consent_version", text(5)},
                             {"status", text(6)}, {"created_at", text(7)}});
    }
    st.finalize();
    api::ok_json(sock, json{{"leads", leads}});
}

// CSV cell: quoted, and a leading formula character is neutralised so a spreadsheet cannot run it.
inline std::string csv_cell(std::string value) {
    if (!value.empty() && std::string("=+-@\t\r").find(value[0]) != std::string::npos) value = "'" + value;
    std::string out = "\"";
    for (char c : value) {
        if (c == '"') out += "\"\"";
        else out += c;
    }
    return out + "\"";
}

// GET /api/sites/{domain}/leads.csv — export for the owner.
template <class Storage>
void handle_leads_export(Storage& db, int sock, const User& user, const std::string& domain) {
    if (!owns_site(db, user, domain)) { api::error(sock, 403, "you do not own this site"); return; }
    jobs::Db queue;
    if (!queue) { api::error(sock, 500, "leads are not available"); return; }
    std::string csv = "id,created_at,status,name,email,phone,message,consent_version\n";
    store::Stmt st;
    st.prepare(queue.db, "SELECT id, created_at, status, name, email, phone, message, consent_version FROM leads"
        " WHERE site_domain = ? ORDER BY id");
    st.bind(1, domain);
    auto text = [&](int c) {
        return st.text(c);
    };
    while (st.row()) {
        csv += std::to_string(st.i64(0)) + "," + csv_cell(text(1)) + "," + csv_cell(text(2)) + "," +
               csv_cell(text(3)) + "," + csv_cell(text(4)) + "," + csv_cell(text(5)) + "," + csv_cell(text(6)) + "," +
               csv_cell(text(7)) + "\n";
    }
    st.finalize();
    api::send_raw(sock, "200 OK", csv, "text/csv; charset=utf-8");
}

// DELETE /api/leads/{id} — deletes one lead and its pending notices, on request from the owner.
template <class Storage>
void handle_lead_delete(Storage& db, int sock, const User& user, const std::string& raw_id) {
    long long id = 0;
    try { id = std::stoll(raw_id); } catch (...) { api::error(sock, 404, "lead not found"); return; }
    jobs::Db queue;
    if (!queue) { api::error(sock, 500, "leads are not available"); return; }
    store::Stmt st;
    st.prepare(queue.db, "SELECT site_domain FROM leads WHERE id = ?");
    st.bind(1, id);
    if (!st.row()) { st.finalize(); api::error(sock, 404, "lead not found"); return; }
    std::string domain = st.text(0);
    st.finalize();
    if (!owns_site(db, user, domain)) { api::error(sock, 403, "you do not own this site"); return; }
    store::begin_write(queue.db);
    st.prepare(queue.db, "DELETE FROM email_outbox WHERE lead_id = ?");
    st.bind(1, id);
    st.run();
    st.finalize();
    st.prepare(queue.db, "DELETE FROM leads WHERE id = ?");
    st.bind(1, id);
    st.run();
    st.finalize();
    abuse::append_audit(queue.db, user.id, "lead_delete", domain, "lead " + std::to_string(id));
    store::commit(queue.db);
    api::ok_json(sock, json{{"id", id}, {"deleted", true}});
}

// Owner notices for new leads (openspec: add-growth-features, 1.5). Runs in the master, so a slow or failing
// mailer never holds a request. A failed notice is retried with backoff and marked failed after 6 attempts;
// the lead itself is never touched by mail trouble.
constexpr int kOutboxMaxAttempts = 6;

inline void run_outbox_once(store::Handle db) {
    const char* override_path = std::getenv("NOTIFY_MAILER");
    std::string engine = api::engine_dir();
    std::string mailer = override_path && *override_path ? std::string(override_path) : engine + "/mailer.py";
    long long now = api::now_epoch();
    store::Stmt st;
    st.prepare(db, "SELECT id, recipient, subject, body, attempts FROM email_outbox WHERE status = 'pending' AND next_attempt_at <= ?"
        " ORDER BY id LIMIT 20");
    st.bind(1, now);
    struct Due { long long id; std::string recipient, subject, body; long long attempts; };
    std::vector<Due> due;
    while (st.row()) {
        due.push_back(Due{st.i64(0),
                          st.text(1),
                          st.text(2),
                          st.text(3),
                          st.i64(4)});
    }
    st.finalize();
    for (const auto& item : due) {
        int rc = -1;
        api::run_process({"python3", mailer, "--to", item.recipient, "--subject", item.subject, "--body", item.body}, 10, rc);
        long long attempts = item.attempts + 1;
        bool sent = rc == 0;
        bool give_up = !sent && attempts >= kOutboxMaxAttempts;
        long long next = now + std::min<long long>(3600, 30LL << std::min<long long>(attempts, 10));
        st.prepare(db, "UPDATE email_outbox SET status = ?, attempts = ?, next_attempt_at = ?, sent_at = ? WHERE id = ?");
        std::string status = sent ? "sent" : (give_up ? "failed" : "pending");
        std::string sent_at = sent ? api::now_string() : "";
        st.bind(1, status);
        st.bind(2, attempts);
        st.bind(3, next);
        st.bind(4, sent_at);
        st.bind(5, item.id);
        st.run();
        st.finalize();
        if (!sent) std::cerr << "lead notice " << item.id << " not delivered (code " << rc << ")" << std::endl;
    }
}

// Lead retention (openspec: add-growth-features, 1.7): leads past their retention time are deleted with
// their pending notices. Sent notices older than 30 days are removed as well.
inline long long run_lead_retention(store::Handle db) {
    long long now = api::now_epoch();
    store::begin_write(db);
    store::Stmt st;
    st.prepare(db, "DELETE FROM email_outbox WHERE lead_id IN (SELECT id FROM leads WHERE expires_at < ?)");
    st.bind(1, now);
    st.run();
    st.finalize();
    st.prepare(db, "DELETE FROM leads WHERE expires_at < ?");
    st.bind(1, now);
    st.run();
    long long removed = store::changes(db);
    st.finalize();
    st.prepare(db, "DELETE FROM email_outbox WHERE status = 'sent' AND sent_at < " + store::sql::ago("30 days") + "");
    st.run();
    st.finalize();
    store::commit(db);
    return removed;
}

inline void write_entitlements_snapshot(store::Handle db, long long account);

// Ends grace periods (openspec: add-billing-and-reseller, 1.4): a past_due subscription whose grace ended is
// suspended. Returns the accounts it suspended.
inline std::vector<long long> run_grace_once(store::Handle db) {
    std::string now = api::now_string();
    std::vector<long long> accounts;
    store::Stmt st;
    st.prepare(db, "SELECT id, account_id FROM subscriptions WHERE status = 'past_due' AND grace_until <> ''"
                           " AND grace_until < ?");
    st.bind(1, now);
    std::vector<std::pair<long long, long long>> due;
    while (st.row()) due.emplace_back(st.i64(0), st.i64(1));
    st.finalize();
    for (const auto& [sub, account] : due) {
        st.prepare(db, "UPDATE subscriptions SET status = 'suspended', updated_at = ?, grace_until = ''"
                               " WHERE id = ? AND status = 'past_due'");
        st.bind(1, now);
        st.bind(2, sub);
        st.run();
        st.finalize();
        abuse::append_audit(db, 0, "subscription_suspended", "account-" + std::to_string(account), "grace period ended");
        accounts.push_back(account);
    }
    return accounts;
}

// Processes queued re-renders. Sets the canonical to the verified custom domain when the owner has none, and
// clears it again when that domain is revoked. The engine publishes the site, which refreshes the sitemap too.
inline void run_site_refresh_once(store::Handle db) {
    std::string engine = api::engine_dir();
    if (engine.empty()) return;
    store::Stmt st;
    st.prepare(db, "SELECT id, site_domain, custom_domain, action, attempts FROM site_refresh"
        " WHERE status = 'pending' AND attempts < 5 ORDER BY id LIMIT 10");
    struct Item { long long id; std::string site, custom, action; long long attempts; };
    std::vector<Item> items;
    while (st.row()) {
        items.push_back(Item{st.i64(0),
                             st.text(1),
                             st.text(2),
                             st.text(3),
                             st.i64(4)});
    }
    st.finalize();
    for (const auto& item : items) {
        bool ok = false;
        std::string dir = engine + "/output/" + item.site;
        if (item.action == "badge") {
            // Platform badge (openspec: add-powered-by-badge): the owner's plan decides, the engine obeys.
            if (api::valid_domain(item.site) && std::filesystem::is_directory(dir)) {
                int rc = -1;
                api::run_process({"python3", engine + "/site_render.py", "badge-set", "--site-dir", dir}, 60, rc,
                                 256 * 1024, growth::badge_payload(db, item.site).dump());
                ok = rc == 0;
            }
        } else if (api::valid_domain(item.site) && api::valid_domain(item.custom) && std::filesystem::is_directory(dir)) {
            int rc = -1;
            std::string out = api::run_process({"python3", engine + "/site_render.py", "settings-get", "--site-dir", dir}, 30, rc);
            json settings;
            try { settings = json::parse(out); } catch (...) { rc = -1; }
            if (rc == 0 && settings.is_object()) {
                json seo = settings.value("seo", json::object());
                std::string canonical = seo.value("canonical", "");
                std::string own = "https://" + item.custom;
                if (item.action == "verified" && canonical.empty()) canonical = own;
                if (item.action == "revoked" && canonical == own) canonical = "";
                json payload{{"verification", seo.value("verification", "")}, {"canonical", canonical},
                             {"robots", seo.value("robots", "")}};
                out = api::run_process({"python3", engine + "/site_render.py", "seo-set", "--site-dir", dir}, 60, rc,
                                       256 * 1024, payload.dump());
                ok = rc == 0;
            }
        }
        store::Stmt up;
        std::string status = ok ? "done" : (item.attempts + 1 >= 5 ? "failed" : "pending");
        up.prepare(db, "UPDATE site_refresh SET status = ?, attempts = attempts + 1 WHERE id = ?");
        up.bind(1, status);
        up.bind(2, item.id);
        up.run();
        up.finalize();
    }
}

// Called by an idle runner (jobs::runner_loop). Sends due lead notices every few seconds and runs lead
// retention hourly. Runs in a runner, not in the master, so its child processes are never reaped by the
// master's waitpid loop.
inline void lead_worker_tick(store::Handle db) {
    static long long last_outbox = 0;
    static long long last_retention = 0;
    long long now = api::now_epoch();
    try {
        run_site_refresh_once(db);
        for (long long account : run_grace_once(db)) write_entitlements_snapshot(db, account);
        if (now - last_outbox >= 5) {
            last_outbox = now;
            run_outbox_once(db);
        }
        static long long last_rollup = 0;
        static const long long rollup_every = [] {  // every five minutes; ANALYTICS_ROLLUP_SECONDS for tests
            const char* v = std::getenv("ANALYTICS_ROLLUP_SECONDS");
            long long n = v ? std::atoll(v) : 300;
            return n > 0 ? n : 300LL;
        }();
        if (now - last_rollup >= rollup_every) {
            last_rollup = now;
            analytics::rollup_once(db);
        }
        static const long long retention_every = [] {
            const char* v = std::getenv("LEAD_RETENTION_INTERVAL_SECONDS");
            long long n = v ? std::atoll(v) : 3600;
            return n > 0 ? n : 3600LL;
        }();
        esign_tick(db);  // lost-webhook safety net of the e-signature module, on its own short cadence
        if (now - last_retention >= retention_every) {
            last_retention = now;
            long long removed = run_lead_retention(db);
            if (removed > 0) std::cout << "lead retention: " << removed << " lead(s) removed" << std::endl;
            crm_tick(db);  // expired CRM records and old submission digests (openspec: add-crm-module)
        }
    } catch (const std::exception& e) {
        std::cerr << "lead worker failed: " << e.what() << std::endl;
    }
}

// GET /api/sites/{domain}/analytics — the last 30 days: views and visitors per day, top pages, referrers
// and devices. Visitors are counted per day; a visitor who returns on another day counts again.
template <class Storage>
void handle_analytics_report(Storage& db, int sock, const User& user, const std::string& domain) {
    if (!owns_site(db, user, domain)) { api::error(sock, 403, "you do not own this site"); return; }
    jobs::Db queue;
    if (!queue) { api::error(sock, 500, "analytics are not available"); return; }
    long long today = analytics::utc_day(api::now_epoch());
    long long from = today - 29;
    json per_day = json::array(), pages = json::array(), referrers = json::array(), devices = json::array();
    long long views = 0, visitors = 0;
    store::Stmt st;
    // Completed days come from the rollup; today comes from the raw events.
    st.prepare(queue.db, "SELECT day, SUM(views), SUM(visitors) FROM analytics_daily WHERE site_domain = ? AND day >= ? AND day < ?"
        " GROUP BY day ORDER BY day");
    st.bind(1, domain);
    st.bind(2, from);
    st.bind(3, today);
    while (st.row()) {
        long long d_views = st.i64(1), d_visitors = st.i64(2);
        per_day.push_back(json{{"day", st.i64(0)}, {"views", d_views}, {"visitors", d_visitors}});
        views += d_views;
        visitors += d_visitors;
    }
    st.finalize();
    st.prepare(queue.db, "SELECT COUNT(*), COUNT(DISTINCT visitor_hash) FROM analytics_events WHERE site_domain = ? AND day = ?");
    st.bind(1, domain);
    st.bind(2, today);
    if (st.row() && st.i64(0) > 0) {
        long long t_views = st.i64(0), t_visitors = st.i64(1);
        per_day.push_back(json{{"day", today}, {"views", t_views}, {"visitors", t_visitors}});
        views += t_views;
        visitors += t_visitors;
    }
    st.finalize();

    auto grouped = [&](const char* column, json& out) {
        std::string sql = std::string("SELECT ") + column + ", SUM(views) AS v FROM (SELECT " + column +
                          ", views FROM analytics_daily WHERE site_domain = ? AND day >= ? UNION ALL SELECT " + column +
                          ", 1 FROM analytics_events WHERE site_domain = ? AND day >= ?) AS u GROUP BY " + column +
                          " ORDER BY v DESC LIMIT 10";
        store::Stmt g;
        g.prepare(queue.db, sql.c_str());
        g.bind(1, domain);
        g.bind(2, from);
        g.bind(3, domain);
        g.bind(4, from);
        while (g.row()) {
            out.push_back(json{{"name", g.text(0)}, {"views", g.i64(1)}});
        }
        g.finalize();
    };
    grouped("path", pages);
    grouped("referrer_class", referrers);
    grouped("device_class", devices);
    api::ok_json(sock, json{{"from_day", from}, {"to_day", today}, {"views", views}, {"visitors", visitors},
                            {"per_day", per_day}, {"top_pages", pages}, {"referrers", referrers}, {"devices", devices}});
}

// Per-user limits for the routes that call the payment provider or re-render a site (openspec:
// limit-rate-on-billing-and-settings-endpoints). The bucket capacity is EDGE_RATE_LIMIT_MAX times the scale.
inline double scale_from_env(const char* name, double fallback) {
    const char* v = std::getenv(name);
    double n = v && *v ? std::atof(v) : 0.0;
    return n > 0.0 ? n : fallback;
}

inline bool user_rate_ok(int sock, const std::string& bucket, long long user_id, const char* env, double fallback) {
    if (api::rate_limit_allow(bucket + ":" + std::to_string(user_id), scale_from_env(env, fallback))) return true;
    std::string body = "{\"error\":\"too many requests, try again shortly\"}";
    api::record_raw_response(429, body.size());
    api::send_response(sock, "HTTP/1.1 429 Too Many Requests\r\nContent-Type: application/json\r\nRetry-After: 30\r\nContent-Length: " +
                                 std::to_string(body.size()) + "\r\nConnection: close\r\n\r\n" + body);
    return false;
}
inline bool billing_rate_ok(int sock, long long user_id) { return user_rate_ok(sock, "billing", user_id, "BILLING_RATE_SCALE", 0.3); }
inline bool settings_rate_ok(int sock, long long user_id) { return user_rate_ok(sock, "site-settings", user_id, "SETTINGS_RATE_SCALE", 0.5); }

// GET /api/sites/{domain}/seo — the owner's SEO settings and whether the verification tag is served.
template <class Storage>
void handle_seo_get(Storage& db, int sock, const User& user, const std::string& domain) {
    if (!owns_site(db, user, domain)) { api::error(sock, 403, "you do not own this site"); return; }
    std::string engine = api::engine_dir();
    int rc = -1;
    std::string out = api::run_process({"python3", engine + "/site_render.py", "settings-get", "--site-dir",
                                        engine + "/output/" + domain}, 30, rc);
    json stored;
    try { stored = json::parse(out); } catch (...) { rc = -1; }
    if (rc != 0 || !stored.is_object()) { api::error(sock, 500, "could not read the site settings"); return; }
    json seo = stored.value("seo", json::object());
    std::string verification = seo.value("verification", "");
    api::ok_json(sock, json{{"seo", seo},
                            {"verification_served", !verification.empty()},
                            {"verification_method", verification.empty() ? "" : "meta"}});
}

// PUT /api/sites/{domain}/seo — the engine validates and publishes the site with the new SEO settings.
template <class Storage>
void handle_seo_put(Storage& db, int sock, const User& user, const std::string& domain, const json& payload) {
    if (!owns_site(db, user, domain)) { api::error(sock, 403, "you do not own this site"); return; }
    if (!settings_rate_ok(sock, user.id)) return;
    std::string engine = api::engine_dir();
    if (engine.empty()) { api::error(sock, 500, "site engine is not available"); return; }
    int rc = -1;
    std::string out = api::run_process({"python3", engine + "/site_render.py", "seo-set", "--site-dir",
                                        engine + "/output/" + domain}, 60, rc, 256 * 1024, payload.dump());
    json result;
    try { result = json::parse(out); } catch (...) { result = json::object(); }
    if (rc == 3) { api::send_json(sock, "422 Unprocessable Entity", json{{"error", result.value("error", "invalid settings")}}); return; }
    if (rc != 0 || !result.contains("seo")) { api::error(sock, 500, "could not publish the SEO settings"); return; }
    jobs::Db queue;
    if (queue) abuse::append_audit(queue.db, user.id, "seo_settings", domain, "updated");
    api::ok_json(sock, json{{"seo", result["seo"]}});
}

// GET /api/leads/{id} — one lead, owner only.
template <class Storage>
void handle_lead_detail(Storage& db, int sock, const User& user, const std::string& raw_id) {
    long long id = 0;
    try { id = std::stoll(raw_id); } catch (...) { api::error(sock, 404, "lead not found"); return; }
    jobs::Db queue;
    if (!queue) { api::error(sock, 500, "leads are not available"); return; }
    store::Stmt st;
    st.prepare(queue.db, "SELECT site_domain, name, email, phone, message, consent_text, consent_version, source_page, status, created_at, expires_at"
        " FROM leads WHERE id = ?");
    st.bind(1, id);
    if (!st.row()) { st.finalize(); api::error(sock, 404, "lead not found"); return; }
    auto text = [&](int c) {
        return st.text(c);
    };
    std::string domain = text(0);
    if (!owns_site(db, user, domain)) { st.finalize(); api::error(sock, 403, "you do not own this site"); return; }
    json lead{{"id", id}, {"site_domain", domain}, {"name", text(1)}, {"email", text(2)}, {"phone", text(3)},
              {"message", text(4)}, {"consent_text", text(5)}, {"consent_version", text(6)},
              {"source_page", text(7)}, {"status", text(8)}, {"created_at", text(9)},
              {"expires_at", st.i64(10)}};
    st.finalize();
    api::ok_json(sock, lead);
}

// PUT /api/leads/{id}/status — body {"status": "new" | "read" | "archived"}. Quarantined leads are released
// to "new" by the owner when they are not spam after all.
template <class Storage>
void handle_lead_status(Storage& db, int sock, const User& user, const std::string& raw_id, const json& payload) {
    long long id = 0;
    try { id = std::stoll(raw_id); } catch (...) { api::error(sock, 404, "lead not found"); return; }
    std::string next = payload.is_object() ? payload.value("status", "") : "";
    if (next != "new" && next != "read" && next != "archived") {
        api::error(sock, 400, "status must be new, read or archived");
        return;
    }
    jobs::Db queue;
    if (!queue) { api::error(sock, 500, "leads are not available"); return; }
    store::Stmt st;
    st.prepare(queue.db, "SELECT site_domain FROM leads WHERE id = ?");
    st.bind(1, id);
    if (!st.row()) { st.finalize(); api::error(sock, 404, "lead not found"); return; }
    std::string domain = st.text(0);
    st.finalize();
    if (!owns_site(db, user, domain)) { api::error(sock, 403, "you do not own this site"); return; }
    st.prepare(queue.db, "UPDATE leads SET status = ? WHERE id = ?");
    st.bind(1, next);
    st.bind(2, id);
    st.run();
    st.finalize();
    api::ok_json(sock, json{{"id", id}, {"status", next}});
}

// GET /api/sites/{domain}/analytics.csv — the last 30 days as rows: day, page, referrer class, device class,
// views and visitors. Completed days come from the rollup, today from the raw events.
template <class Storage>
void handle_analytics_export(Storage& db, int sock, const User& user, const std::string& domain) {
    if (!owns_site(db, user, domain)) { api::error(sock, 403, "you do not own this site"); return; }
    jobs::Db queue;
    if (!queue) { api::error(sock, 500, "analytics are not available"); return; }
    long long today = analytics::utc_day(api::now_epoch());
    std::string csv = "day,path,referrer,device,views,visitors\n";
    store::Stmt st;
    st.prepare(queue.db, "SELECT day, path, referrer_class, device_class, views, visitors FROM analytics_daily"
        " WHERE site_domain = ? AND day >= ? AND day < ?"
        " UNION ALL"
        " SELECT day, path, referrer_class, device_class, COUNT(*), COUNT(DISTINCT visitor_hash) FROM analytics_events"
        " WHERE site_domain = ? AND day >= ? AND day = ? GROUP BY day, path, referrer_class, device_class"
        " ORDER BY 1, 2, 3, 4");
    st.bind(1, domain);
    st.bind(2, today - 29);
    st.bind(3, today);
    st.bind(4, domain);
    st.bind(5, today - 29);
    st.bind(6, today);
    auto text = [&](int c) {
        return st.text(c);
    };
    while (st.row()) {
        csv += std::to_string(st.i64(0)) + "," + csv_cell(text(1)) + "," + csv_cell(text(2)) + "," +
               csv_cell(text(3)) + "," + std::to_string(st.i64(4)) + "," +
               std::to_string(st.i64(5)) + "\n";
    }
    st.finalize();
    api::send_raw(sock, "200 OK", csv, "text/csv; charset=utf-8");
}

// ---- Plans, limits and subscriptions (openspec: add-billing-and-reseller, groups 1.3-1.4 and 3) ----
// Writes what the engine computes for the account's plan. Read on demand; this row is for operators.
inline void write_entitlements_snapshot(store::Handle db, long long account) {
    billing::Entitlements e = billing::load_entitlements(db, account);
    json snapshot{{"plan", e.plan_code}, {"status", e.status}, {"limits", json::parse(e.limits_json)},
                  {"features", json::parse(e.features_json)}};
    std::string source = "sub:" + std::to_string(e.subscription_id) + "/pv:" + std::to_string(e.plan_version_id);
    std::string dumped = snapshot.dump(), now = api::now_string();
    store::Stmt st;
    st.prepare(db, store::sql::upsert("entitlements_snapshot (account_id, snapshot_json, source_version, computed_at)"
                           " VALUES (?, ?, ?, ?)", "account_id", "snapshot_json, source_version, computed_at"));
    st.bind(1, account);
    st.bind(2, dumped);
    st.bind(3, source);
    st.bind(4, now);
    st.run();
    st.finalize();
}

inline bool plan_code_ok(const std::string& c) {
    if (c.size() < 2 || c.size() > 32) return false;
    for (char ch : c) if (!(std::islower(static_cast<unsigned char>(ch)) || std::isdigit(static_cast<unsigned char>(ch)) || ch == '-')) return false;
    return true;
}

inline const std::vector<std::string>& known_limits() {
    static const std::vector<std::string> keys = {"sites", "custom_domains", "ai_customizations"};
    return keys;
}

inline const std::vector<std::string>& known_features() {
    static const std::vector<std::string> keys = {"custom_domains", "form_leads", "ai_customizations", "remove_badge", "crm"};
    return keys;
}

// POST /api/admin/plans — {"code": "pro", "name": "Pro"}.
template <class Storage>
void handle_plan_create(Storage& db, int sock, const User& user, const json& payload) {
    if (!user_is_admin(db, user)) { api::error(sock, 403, "administrator access required"); return; }
    std::string code = payload.is_object() ? payload.value("code", "") : "";
    std::string name = payload.is_object() ? payload.value("name", "") : "";
    if (!plan_code_ok(code)) { api::error(sock, 400, "code: 2 to 32 lowercase letters, digits or '-'"); return; }
    if (name.empty() || name.size() > 120) { api::error(sock, 400, "name: 1 to 120 characters"); return; }
    jobs::Db queue;
    if (!queue) { api::error(sock, 500, "billing is not available"); return; }
    store::Stmt st;
    st.prepare(queue.db, "INSERT INTO plans (code, name, created_at) VALUES (?, ?, ?)");
    std::string now = api::now_string();
    st.bind(1, code);
    st.bind(2, name);
    st.bind(3, now);
    bool created = st.run();
    st.finalize();
    if (!created) { api::error(sock, 409, "a plan with this code already exists"); return; }
    abuse::append_audit(queue.db, user.id, "plan_create", code, name);
    api::send_json(sock, "201 Created", json{{"code", code}, {"name", name}});
}

// POST /api/admin/plans/{code}/versions — publishes the next version. Versions never change afterwards.
template <class Storage>
void handle_plan_publish(Storage& db, int sock, const User& user, const std::string& code, const json& payload) {
    if (!user_is_admin(db, user)) { api::error(sock, 403, "administrator access required"); return; }
    if (!payload.is_object() || !payload.contains("price_cents") || !payload["price_cents"].is_number_integer() ||
        payload["price_cents"].get<long long>() < 0) {
        api::error(sock, 400, "price_cents: a non-negative integer, in cents");
        return;
    }
    std::string currency = payload.value("currency", "BRL");
    if (currency.size() != 3) { api::error(sock, 400, "currency: three letters"); return; }
    long long period_days = payload.value("period_days", 30LL);
    if (period_days < 0 || period_days > 3660) { api::error(sock, 400, "period_days: 0 to 3660"); return; }
    json limits = payload.value("limits", json::object()), features = payload.value("features", json::object());
    if (!limits.is_object() || !features.is_object()) { api::error(sock, 400, "limits and features are objects"); return; }
    for (auto& [key, value] : limits.items()) {
        if (std::find(known_limits().begin(), known_limits().end(), key) == known_limits().end() ||
            !value.is_number_integer() || value.get<long long>() < 0) {
            api::error(sock, 400, "limits: " + key + " is not a known limit or is not a non-negative integer");
            return;
        }
    }
    for (auto& [key, value] : features.items()) {
        if (std::find(known_features().begin(), known_features().end(), key) == known_features().end() || !value.is_boolean()) {
            api::error(sock, 400, "features: " + key + " is not a known feature or is not true/false");
            return;
        }
    }
    jobs::Db queue;
    if (!queue) { api::error(sock, 500, "billing is not available"); return; }
    store::Stmt st;
    st.prepare(queue.db, "SELECT id FROM plans WHERE code = ?");
    st.bind(1, code);
    bool found = st.row();
    long long plan_id = found ? st.i64(0) : 0;
    st.finalize();
    if (!found) { api::error(sock, 404, "plan not found"); return; }
    st.prepare(queue.db, "SELECT COALESCE(MAX(version), 0) + 1 FROM plan_versions WHERE plan_id = ?");
    st.bind(1, plan_id);
    st.run();
    long long version = st.i64(0);
    st.finalize();
    std::string limits_text = limits.dump(), features_text = features.dump(), now = api::now_string();
    st.prepare(queue.db, "INSERT INTO plan_versions (plan_id, version, price_cents, currency, period_days, limits_json, features_json, published_at)"
        " VALUES (?, ?, ?, ?, ?, ?, ?, ?)");
    st.bind(1, plan_id);
    st.bind(2, version);
    st.bind(3, payload["price_cents"].get<long long>());
    st.bind(4, currency);
    st.bind(5, period_days);
    st.bind(6, limits_text);
    st.bind(7, features_text);
    st.bind(8, now);
    st.run();
    st.finalize();
    abuse::append_audit(queue.db, user.id, "plan_publish", code, "version " + std::to_string(version));
    api::send_json(sock, "201 Created", json{{"code", code}, {"version", version}});
}

// GET /api/plans — the current version of each plan, for the catalogue.
template <class Storage>
void handle_plans_list(Storage& db, int sock) {
    (void)db;
    jobs::Db queue;
    if (!queue) { api::error(sock, 500, "billing is not available"); return; }
    json plans = json::array();
    store::Stmt st;
    st.prepare(queue.db, "SELECT p.code, p.name, v.version, v.price_cents, v.currency, v.period_days, v.limits_json, v.features_json"
        " FROM plans p JOIN plan_versions v ON v.plan_id = p.id"
        " WHERE v.version = (SELECT MAX(version) FROM plan_versions WHERE plan_id = p.id) AND p.code <> 'legacy'"
        " ORDER BY v.price_cents");
    auto text = [&](int c) {
        return st.text(c);
    };
    while (st.row()) {
        plans.push_back(json{{"code", text(0)}, {"name", text(1)}, {"version", st.i64(2)},
                             {"price_cents", st.i64(3)}, {"currency", text(4)},
                             {"period_days", st.i64(5)}, {"limits", json::parse(text(6))},
                             {"features", json::parse(text(7))}});
    }
    st.finalize();
    api::ok_json(sock, json{{"plans", plans}});
}

// POST /api/admin/accounts/{id}/subscription — {"plan": "pro", "trial": false}. Ends the current subscription and
// starts one on the plan's current version. Pró-rata is not computed yet.
template <class Storage>
void handle_subscribe(Storage& db, int sock, const User& user, const std::string& raw_id, const json& payload) {
    if (!user_is_admin(db, user)) { api::error(sock, 403, "administrator access required"); return; }
    long long account = 0;
    try { account = std::stoll(raw_id); } catch (...) { api::error(sock, 404, "account not found"); return; }
    if (db.template count<User>(orm::where(orm::c(&User::id) == static_cast<int>(account))) == 0) {
        api::error(sock, 404, "account not found");
        return;
    }
    std::string plan = payload.is_object() ? payload.value("plan", "") : "";
    bool trial = payload.is_object() && payload.value("trial", false);
    jobs::Db queue;
    if (!queue) { api::error(sock, 500, "billing is not available"); return; }
    {
        std::string live_provider;
        if (stripe::local_subscription(queue.db, account, &live_provider) && !live_provider.empty()) {
            api::send_json(sock, "409 Conflict", json{{"error", "this account has a Stripe subscription; change it through Stripe"}, {"code", "stripe_managed"}});
            return;
        }
    }
    store::Stmt st;
    st.prepare(queue.db, "SELECT v.id, v.period_days FROM plans p JOIN plan_versions v ON v.plan_id = p.id"
        " WHERE p.code = ? AND v.version = (SELECT MAX(version) FROM plan_versions WHERE plan_id = p.id)");
    st.bind(1, plan);
    bool found = st.row() && plan != "legacy";
    long long version_id = found ? st.i64(0) : 0;
    long long period_days = found ? st.i64(1) : 0;
    st.finalize();
    if (!found) { api::error(sock, 404, "plan not found"); return; }

    long long now = api::now_epoch();
    std::string start = api::now_string();
    std::string end = period_days == 0 ? "9999-12-31 23:59:59" : api::format_epoch(now + period_days * 86400);
    std::string status = trial ? "trialing" : "active";
    store::begin_write(queue.db);
    st.prepare(queue.db, "UPDATE subscriptions SET status = 'canceled', updated_at = ? WHERE account_id = ? AND status <> 'canceled'");
    st.bind(1, start);
    st.bind(2, account);
    st.run();
    st.finalize();
    st.prepare(queue.db, "INSERT INTO subscriptions (account_id, plan_version_id, status, period_start, period_end, provider, created_at, updated_at)"
        " VALUES (?, ?, ?, ?, ?, 'none', ?, ?)");
    st.bind(1, account);
    st.bind(2, version_id);
    st.bind(3, status);
    st.bind(4, start);
    st.bind(5, end);
    st.bind(6, start);
    st.bind(7, start);
    st.run();
    st.finalize();
    write_entitlements_snapshot(queue.db, account);
    growth::queue_badge_refresh(queue.db, account);
    abuse::append_audit(queue.db, user.id, "subscription_start", "account-" + std::to_string(account), plan + " " + status);
    store::commit(queue.db);
    api::ok_json(sock, json{{"account", account}, {"plan", plan}, {"status", status}});
}

// POST /api/admin/accounts/{id}/subscription/state — {"to": "past_due"}. Moves the state along the allowed edges only.
template <class Storage>
void handle_subscription_state(Storage& db, int sock, const User& user, const std::string& raw_id, const json& payload) {
    if (!user_is_admin(db, user)) { api::error(sock, 403, "administrator access required"); return; }
    long long account = 0;
    try { account = std::stoll(raw_id); } catch (...) { api::error(sock, 404, "account not found"); return; }
    std::string to = payload.is_object() ? payload.value("to", "") : "";
    if (!billing::valid_status(to)) { api::error(sock, 400, "to: trialing, active, past_due, suspended or canceled"); return; }
    jobs::Db queue;
    if (!queue) { api::error(sock, 500, "billing is not available"); return; }
    billing::Entitlements e = billing::load_entitlements(queue.db, account);
    if (!e.has_subscription) {
        // A canceled subscription is terminal: say so, rather than claiming the account has none.
        store::Stmt st;
        st.prepare(queue.db, "SELECT 1 FROM subscriptions WHERE account_id = ? LIMIT 1");
        st.bind(1, account);
        bool ever = st.row();
        st.finalize();
        if (ever) api::error(sock, 409, "the subscription is canceled and cannot change");
        else api::error(sock, 404, "account has no subscription");
        return;
    }
    if (!billing::transition_allowed(e.status, to)) {
        api::error(sock, 409, "transition from " + e.status + " to " + to + " is not allowed");
        return;
    }
    store::Stmt st;
    std::string now = api::now_string();
    // Entering past_due starts the grace period; regularising clears it.
    std::string grace = to == "past_due" ? api::format_epoch(api::now_epoch() + billing::grace_seconds()) : "";
    st.prepare(queue.db, "UPDATE subscriptions SET status = ?, updated_at = ?, grace_until = ? WHERE id = ?");
    st.bind(1, to);
    st.bind(2, now);
    st.bind(3, grace);
    st.bind(4, e.subscription_id);
    st.run();
    st.finalize();
    write_entitlements_snapshot(queue.db, account);
    abuse::append_audit(queue.db, user.id, "subscription_state", "account-" + std::to_string(account), e.status + " -> " + to);
    api::ok_json(sock, json{{"account", account}, {"from", e.status}, {"to", to}});
}

// GET /api/billing/usage — the caller's plan, usage per metric and whether each one passed 80%.
template <class Storage>
void handle_billing_usage(Storage& db, int sock, const User& user) {
    jobs::Db queue;
    if (!queue) { api::error(sock, 500, "billing is not available"); return; }
    api::ok_json(sock, billing::usage_report(queue.db, user.id, owned_sites(db, user), owned_domains(db, user)));
}

// ---- Stripe subscriptions (openspec: add-stripe-subscriptions) ----
inline std::string panel_url() { return stripe::env_or("PANEL_URL", "https://usuario.ideiasemacao.com.br/admin/"); }

inline std::string stripe_customer_of(store::Handle db, long long account) {
    store::Stmt st;
    st.prepare(db, "SELECT provider_customer_id FROM subscriptions WHERE account_id = ? AND provider_customer_id <> ''"
                           " ORDER BY id DESC LIMIT 1");
    st.bind(1, account);
    std::string c = st.row() ? stripe::text(st, 0) : "";
    st.finalize();
    return c;
}

// Refuses with 503 when the integration is off, so plans and limits stay exactly as they are.
inline bool stripe_available(int sock) {
    if (!stripe::enabled()) { api::send_json(sock, "503 Service Unavailable", json{{"error", "payments are not enabled"}, {"code", "payments_disabled"}}); return false; }
    return true;
}

// POST /api/stripe webhook: /api/webhooks/stripe. Verified, recorded, applied once.
inline void handle_stripe_webhook(int sock, const std::string& body, const std::string& signature) {
    std::string secret = stripe::env_or("STRIPE_WEBHOOK_SECRET");
    if (!stripe::enabled() || !stripe::verify_signature(body, signature, secret, api::now_epoch())) {
        api::flow_add(api::kWebhookInvalid);
        api::error(sock, 400, "invalid signature");
        return;
    }
    json event = json::parse(body, nullptr, false);
    if (event.is_discarded() || !event.is_object() || event.value("id", "").empty()) { api::flow_add(api::kWebhookInvalid); api::error(sock, 400, "invalid event"); return; }
    jobs::Db queue;
    if (!queue) { api::error(sock, 500, "billing is not available"); return; }
    std::string id = event.value("id", "");
    int seen = stripe::record_event(queue.db, id, event.value("type", ""), body);
    if (seen == 1) { api::flow_add(api::kWebhookDuplicate); api::ok_json(sock, json{{"received", true}, {"duplicate", true}}); return; }
    if (!stripe::process_event(queue.db, event)) {
        // Unresolved or provider unreachable: stays pending and Stripe retries. After kMaxEventAttempts it is closed.
        api::flow_add(api::kWebhookPending);
        if (stripe::note_failure(queue.db, id)) { api::ok_json(sock, json{{"received", true}, {"abandoned", true}}); return; }
        api::error(sock, 503, "could not apply the event yet");
        return;
    }
    stripe::mark_applied(queue.db, id);
    api::flow_add(api::kWebhookApplied);
    api::ok_json(sock, json{{"received", true}});
}

// POST /api/billing/checkout — {"plan": "pro"}.
template <class Storage>
void handle_billing_checkout(Storage& db, int sock, const User& user, const json& payload) {
    if (!stripe_available(sock)) return;
    if (!billing_rate_ok(sock, user.id)) return;
    std::string plan = payload.is_object() ? payload.value("plan", "") : "";
    std::string price = plan == "legacy" ? "" : stripe::price_for_plan(plan);
    jobs::Db queue;
    if (!queue) { api::error(sock, 500, "billing is not available"); return; }
    store::Stmt st;
    st.prepare(queue.db, "SELECT 1 FROM plans WHERE code = ?");
    stripe::bind_text(st, 1, plan);
    bool exists = st.row();
    st.finalize();
    if (!exists) { api::error(sock, 404, "plan not found"); return; }
    if (price.empty()) { api::send_json(sock, "400 Bad Request", json{{"error", "this plan cannot be purchased online"}, {"code", "plan_not_purchasable"}}); return; }
    std::string provider;
    long long current = stripe::local_subscription(queue.db, user.id, &provider);
    if (current && !provider.empty()) { api::send_json(sock, "409 Conflict", json{{"error", "you already have a subscription; change the plan instead"}, {"code", "already_subscribed"}}); return; }
    std::string error;
    std::string coupon = growth::referrals_enabled() && growth::has_pending_referral(queue.db, user.id) ? stripe::env_or("STRIPE_REFERRAL_COUPON") : "";
    json out = stripe::call("checkout", json{{"price", price}, {"account_id", user.id}, {"email", user.email}, {"coupon", coupon},
                                             {"customer", stripe_customer_of(queue.db, user.id)},
                                             {"success_url", panel_url() + "?billing=success"}, {"cancel_url", panel_url() + "?billing=cancel"}}, error);
    if (out.empty() || out.value("url", "").empty()) { api::error(sock, 502, error.empty() ? "could not start the checkout" : error); return; }
    api::ok_json(sock, json{{"url", out["url"]}});
}

// POST /api/billing/portal — the hosted portal for the card and invoices.
template <class Storage>
void handle_billing_portal(Storage& db, int sock, const User& user) {
    if (!stripe_available(sock)) return;
    if (!billing_rate_ok(sock, user.id)) return;
    jobs::Db queue;
    if (!queue) { api::error(sock, 500, "billing is not available"); return; }
    std::string customer = stripe_customer_of(queue.db, user.id), error;
    if (customer.empty()) { api::error(sock, 409, "no payment method on file yet"); return; }
    json out = stripe::call("portal", json{{"customer", customer}, {"return_url", panel_url()}}, error);
    if (out.empty() || out.value("url", "").empty()) { api::error(sock, 502, error.empty() ? "could not open the portal" : error); return; }
    api::ok_json(sock, json{{"url", out["url"]}});
}

inline json subscription_json(store::Handle db, long long account) {
    store::Stmt st;
    st.prepare(db, "SELECT p.code, p.name, s.status, s.period_end, s.grace_until, s.provider, s.cancel_at_period_end, v.price_cents, v.currency"
        " FROM subscriptions s JOIN plan_versions v ON v.id = s.plan_version_id JOIN plans p ON p.id = v.plan_id"
        " WHERE s.account_id = ? AND s.status <> 'canceled' ORDER BY s.id DESC LIMIT 1");
    st.bind(1, account);
    json out = {{"plan", nullptr}, {"status", "none"}};
    if (st.row()) {
        std::string end = stripe::text(st, 3);
        out = {{"plan", stripe::text(st, 0)}, {"plan_name", stripe::text(st, 1)}, {"status", stripe::text(st, 2)},
               {"period_end", end.rfind("9999", 0) == 0 ? json(nullptr) : json(end)}, {"grace_until", stripe::text(st, 4)},
               {"provider", stripe::text(st, 5)}, {"cancel_at_period_end", st.i32(6) != 0},
               {"price_cents", st.i64(7)}, {"currency", stripe::text(st, 8)}};
    }
    st.finalize();
    return out;
}

inline json invoices_json(store::Handle db, long long account) {
    store::Stmt st;
    st.prepare(db, "SELECT amount_cents, currency, status, period_start, period_end, issued_at, receipt_url FROM invoices"
                           " WHERE account_id = ? ORDER BY id DESC LIMIT 50");
    st.bind(1, account);
    json list = json::array();
    while (st.row())
        list.push_back({{"amount_cents", st.i64(0)}, {"currency", stripe::text(st, 1)}, {"status", stripe::text(st, 2)},
                        {"period_start", stripe::text(st, 3)}, {"period_end", stripe::text(st, 4)}, {"issued_at", stripe::text(st, 5)},
                        {"receipt_url", stripe::text(st, 6)}});
    st.finalize();
    return list;
}

// GET /api/billing/subscription — the caller's own plan, usage, invoices and the plans they could pick.
template <class Storage>
void handle_billing_subscription(Storage& db, int sock, const User& user) {
    jobs::Db queue;
    if (!queue) { api::error(sock, 500, "billing is not available"); return; }
    json out = subscription_json(queue.db, user.id);
    out["stripe_enabled"] = stripe::enabled();
    out["has_payment_method"] = !stripe_customer_of(queue.db, user.id).empty();
    out["usage"] = billing::usage_report(queue.db, user.id, owned_sites(db, user), owned_domains(db, user));
    out["invoices"] = invoices_json(queue.db, user.id);
    json plans = json::array();
    store::Stmt st;
    st.prepare(queue.db, "SELECT p.code, p.name, v.price_cents, v.currency, v.limits_json, v.features_json FROM plans p JOIN plan_versions v ON v.plan_id = p.id"
        " WHERE p.code <> 'legacy' AND v.version = (SELECT MAX(version) FROM plan_versions WHERE plan_id = p.id) ORDER BY v.price_cents");
    while (st.row()) {
        std::string code = stripe::text(st, 0);
        plans.push_back({{"code", code}, {"name", stripe::text(st, 1)}, {"price_cents", st.i64(2)},
                         {"currency", stripe::text(st, 3)}, {"limits", json::parse(stripe::text(st, 4), nullptr, false)},
                         {"features", json::parse(stripe::text(st, 5), nullptr, false)},
                         {"purchasable", stripe::enabled() && !stripe::price_for_plan(code).empty()}});
    }
    st.finalize();
    out["plans"] = plans;
    api::ok_json(sock, out);
}

template <class Storage>
void handle_billing_invoices(Storage& db, int sock, const User& user) {
    jobs::Db queue;
    if (!queue) { api::error(sock, 500, "billing is not available"); return; }
    api::ok_json(sock, json{{"invoices", invoices_json(queue.db, user.id)}});
}

// POST /api/billing/subscription/{change|cancel|resume}
template <class Storage>
void handle_billing_change(Storage& db, int sock, const User& user, const std::string& action, const json& payload) {
    if (!stripe_available(sock)) return;
    if (!billing_rate_ok(sock, user.id)) return;
    jobs::Db queue;
    if (!queue) { api::error(sock, 500, "billing is not available"); return; }
    std::string stripe_id;
    long long current = stripe::local_subscription(queue.db, user.id, &stripe_id);
    if (!current || stripe_id.empty()) { api::send_json(sock, "409 Conflict", json{{"error", "no Stripe subscription to change"}, {"code", "no_subscription"}}); return; }
    json request = {{"id", stripe_id}};
    if (action == "change") {
        std::string plan = payload.is_object() ? payload.value("plan", "") : "";
        std::string price = plan == "legacy" ? "" : stripe::price_for_plan(plan);
        if (price.empty()) { api::send_json(sock, "400 Bad Request", json{{"error", "this plan cannot be purchased online"}, {"code", "plan_not_purchasable"}}); return; }
        request["price"] = price;
    } else if (action == "cancel") request["cancel_at_period_end"] = true;
    else if (action == "resume") request["cancel_at_period_end"] = false;
    else { api::error(sock, 404, "not found"); return; }
    std::string error;
    json remote = stripe::call("update-subscription", request, error);
    if (remote.empty()) { api::error(sock, 502, error.empty() ? "could not update the subscription" : error); return; }
    stripe::sync_subscription(queue.db, user.id, remote);
    abuse::append_audit(queue.db, user.id, "billing_" + action, "account-" + std::to_string(user.id), "");
    api::ok_json(sock, subscription_json(queue.db, user.id));
}

// GET /api/admin/subscriptions?q=&status=&page=
template <class Storage>
void handle_admin_subscriptions(Storage& db, int sock, const User& user) {
    if (!user_is_admin(db, user)) { api::error(sock, 403, "administrator access required"); return; }
    jobs::Db queue;
    if (!queue) { api::error(sock, 500, "billing is not available"); return; }
    std::string q = api::query_param("q"), status = api::query_param("status");
    int page = 1;
    try { page = std::max(1, std::stoi(api::query_param("page"))); } catch (...) {}
    std::string like = "%" + q + "%";
    const std::string from =
        " FROM users u LEFT JOIN subscriptions s ON s.id = (SELECT MAX(id) FROM subscriptions WHERE account_id = u.id AND status <> 'canceled')"
        " LEFT JOIN plan_versions v ON v.id = s.plan_version_id LEFT JOIN plans p ON p.id = v.plan_id"
        " WHERE (? = '' OR u.username " + store::sql::like() + " ? OR COALESCE(u.email, '') " + store::sql::like() + " ?) AND (? = '' OR COALESCE(s.status, 'none') = ?)";
    auto bind_filters = [&](store::Stmt& st) {
        stripe::bind_text(st, 1, q); stripe::bind_text(st, 2, like); stripe::bind_text(st, 3, like);
        stripe::bind_text(st, 4, status); stripe::bind_text(st, 5, status);
    };
    store::Stmt st;
    st.prepare(queue.db, (std::string("SELECT COUNT(*)") + from).c_str());
    bind_filters(st);
    long long total = st.row() ? st.i64(0) : 0;
    st.finalize();
    const int per_page = 25;
    std::string sql = std::string("SELECT u.id, u.username, COALESCE(u.email, ''), COALESCE(p.code, ''), COALESCE(s.status, 'none'),"
        " COALESCE(s.period_end, ''), COALESCE(s.provider, ''), COALESCE(s.cancel_at_period_end, 0), COALESCE(s.grace_until, ''),"
        " COALESCE((SELECT status FROM invoices WHERE account_id = u.id ORDER BY id DESC LIMIT 1), '')") + from +
        " ORDER BY u.id LIMIT 25 OFFSET ?";
    st.prepare(queue.db, sql.c_str());
    bind_filters(st);
    st.bind(6, (page - 1) * per_page);
    json rows = json::array();
    while (st.row()) {
        std::string end = stripe::text(st, 5);
        rows.push_back({{"account", st.i64(0)}, {"username", stripe::text(st, 1)}, {"email", stripe::text(st, 2)},
                        {"plan", stripe::text(st, 3)}, {"status", stripe::text(st, 4)},
                        {"period_end", end.rfind("9999", 0) == 0 ? json("") : json(end)}, {"provider", stripe::text(st, 6)},
                        {"cancel_at_period_end", st.i32(7) != 0}, {"grace_until", stripe::text(st, 8)},
                        {"last_invoice", stripe::text(st, 9)}});
    }
    st.finalize();
    api::ok_json(sock, json{{"subscriptions", rows}, {"total", total}, {"page", page}, {"per_page", per_page}});
}

// GET /api/admin/subscriptions/{account}
template <class Storage>
void handle_admin_subscription_detail(Storage& db, int sock, const User& user, const std::string& raw_id) {
    if (!user_is_admin(db, user)) { api::error(sock, 403, "administrator access required"); return; }
    long long account = 0;
    try { account = std::stoll(raw_id); } catch (...) { api::error(sock, 404, "account not found"); return; }
    jobs::Db queue;
    if (!queue) { api::error(sock, 500, "billing is not available"); return; }
    store::Stmt st;
    st.prepare(queue.db, "SELECT username, COALESCE(email, ''), COALESCE(created_at, '') FROM users WHERE id = ?");
    st.bind(1, account);
    if (!st.row()) { st.finalize(); api::error(sock, 404, "account not found"); return; }
    json out = {{"account", account}, {"username", stripe::text(st, 0)}, {"email", stripe::text(st, 1)}, {"created_at", stripe::text(st, 2)}};
    st.finalize();
    out["subscription"] = subscription_json(queue.db, account);
    out["invoices"] = invoices_json(queue.db, account);
    std::string stripe_id;
    stripe::local_subscription(queue.db, account, &stripe_id);
    json events = json::array();
    if (!stripe_id.empty()) {
        st.prepare(queue.db, "SELECT event_type, received_at, applied_at FROM billing_events WHERE payload_json " + store::sql::like() + " ?"
                                     " ORDER BY id DESC LIMIT 20");
        stripe::bind_text(st, 1, "%\"" + stripe_id + "\"%");
        while (st.row())
            events.push_back({{"type", stripe::text(st, 0)}, {"received_at", stripe::text(st, 1)}, {"applied_at", stripe::text(st, 2)}});
        st.finalize();
    }
    out["events"] = events;
    api::ok_json(sock, out);
}

// POST /api/admin/subscriptions/{account}/{cancel|sync}
template <class Storage>
void handle_admin_subscription_action(Storage& db, int sock, const User& user, const std::string& raw_id, const std::string& action) {
    if (!user_is_admin(db, user)) { api::error(sock, 403, "administrator access required"); return; }
    long long account = 0;
    try { account = std::stoll(raw_id); } catch (...) { api::error(sock, 404, "account not found"); return; }
    jobs::Db queue;
    if (!queue) { api::error(sock, 500, "billing is not available"); return; }
    std::string stripe_id;
    long long current = stripe::local_subscription(queue.db, account, &stripe_id);
    if (db.template count<User>(orm::where(orm::c(&User::id) == static_cast<int>(account))) == 0) { api::error(sock, 404, "account not found"); return; }
    std::string error;
    if (action == "sync") {
        if (!stripe_available(sock)) return;
        std::string status = stripe::sync_account(queue.db, account, error);
        if (status.empty()) { api::error(sock, error.find("no Stripe") != std::string::npos ? 409 : 502, error); return; }
        abuse::append_audit(queue.db, user.id, "admin_subscription_sync", "account-" + std::to_string(account), status);
        api::ok_json(sock, json{{"account", account}, {"status", status}, {"subscription", subscription_json(queue.db, account)}});
        return;
    }
    if (action != "cancel") { api::error(sock, 404, "not found"); return; }
    if (!current) { api::error(sock, 409, "the account has no active subscription"); return; }
    if (!stripe_id.empty()) {
        if (!stripe_available(sock)) return;
        json remote = stripe::call("cancel-subscription", json{{"id", stripe_id}}, error);
        if (remote.empty()) { api::error(sock, 502, error.empty() ? "could not cancel at Stripe" : error); return; }
        remote["status"] = "canceled";
        stripe::sync_subscription(queue.db, account, remote);
    } else {
        store::Stmt st;
        st.prepare(queue.db, "UPDATE subscriptions SET status = 'canceled', updated_at = ? WHERE id = ?");
        stripe::bind_text(st, 1, api::now_string()); st.bind(2, current);
        st.run(); st.finalize();
        stripe::assign_fallback(queue.db, account);
        write_entitlements_snapshot(queue.db, account);
        growth::queue_badge_refresh(queue.db, account);
    }
    abuse::append_audit(queue.db, user.id, "admin_subscription_cancel", "account-" + std::to_string(account), "");
    stripe::notify(queue.db, account, "Assinatura cancelada", "A sua assinatura foi cancelada por um administrador.");
    api::ok_json(sock, json{{"account", account}, {"subscription", subscription_json(queue.db, account)}});
}

// GET /api/referrals — the caller's code, link, invitations (names masked) and credit balance.
template <class Storage>
void handle_referrals(Storage& db, int sock, const User& user) {
    jobs::Db queue;
    if (!queue) { api::error(sock, 500, "referrals are not available"); return; }
    if (!growth::referrals_enabled()) { api::ok_json(sock, json{{"enabled", false}}); return; }
    std::string code = growth::code_for(queue.db, user.id);
    json invitations = json::array();
    store::Stmt st;
    st.prepare(queue.db, "SELECT u.username, r.status, r.created_at FROM referrals r JOIN users u ON u.id = r.referred_id"
                                 " WHERE r.referrer_id = ? ORDER BY r.id DESC LIMIT 100");
    st.bind(1, user.id);
    while (st.row()) {
        std::string name = stripe::text(st, 0);
        invitations.push_back({{"name", name.substr(0, 2) + "***"}, {"status", stripe::text(st, 1)}, {"created_at", stripe::text(st, 2)}});
    }
    st.finalize();
    api::ok_json(sock, json{{"enabled", true}, {"code", code}, {"link", panel_url() + "?ref=" + code},
                            {"invitations", invitations}, {"balance_cents", growth::balance_cents(queue.db, user.id)},
                            {"reward_cents", growth::reward_cents()}, {"monthly_cap", growth::monthly_cap()},
                            {"rewarded_this_month", growth::rewarded_this_month(queue.db, user.id)}});
}

// GET /api/admin/referrals?status= — every referral, flagged ones included.
template <class Storage>
void handle_admin_referrals(Storage& db, int sock, const User& user) {
    if (!user_is_admin(db, user)) { api::error(sock, 403, "administrator access required"); return; }
    jobs::Db queue;
    if (!queue) { api::error(sock, 500, "referrals are not available"); return; }
    std::string status = api::query_param("status");
    store::Stmt st;
    st.prepare(queue.db, "SELECT r.id, a.username, b.username, r.status, r.reason, r.created_at, r.rewarded_at FROM referrals r"
                                 " JOIN users a ON a.id = r.referrer_id JOIN users b ON b.id = r.referred_id"
                                 " WHERE (? = '' OR r.status = ?) ORDER BY r.id DESC LIMIT 200");
    stripe::bind_text(st, 1, status); stripe::bind_text(st, 2, status);
    json rows = json::array();
    while (st.row())
        rows.push_back({{"id", st.i64(0)}, {"referrer", stripe::text(st, 1)}, {"referred", stripe::text(st, 2)},
                        {"status", stripe::text(st, 3)}, {"reason", stripe::text(st, 4)}, {"created_at", stripe::text(st, 5)},
                        {"rewarded_at", stripe::text(st, 6)}});
    st.finalize();
    api::ok_json(sock, json{{"referrals", rows}});
}

// POST /api/admin/badge/refresh — queues the badge update for every site (after turning BADGE_ENABLED on).
template <class Storage>
void handle_admin_badge_refresh(Storage& db, int sock, const User& user) {
    if (!user_is_admin(db, user)) { api::error(sock, 403, "administrator access required"); return; }
    jobs::Db queue;
    if (!queue) { api::error(sock, 500, "badge refresh is not available"); return; }
    if (!growth::badge_enabled()) { api::error(sock, 409, "BADGE_ENABLED is off"); return; }
    store::Stmt st;
    st.prepare(queue.db, "SELECT DISTINCT user_id FROM user_sites");
    std::vector<long long> owners;
    while (st.row()) owners.push_back(st.i64(0));
    st.finalize();
    for (long long owner : owners) growth::queue_badge_refresh(queue.db, owner);
    abuse::append_audit(queue.db, user.id, "badge_refresh_all", "sites", std::to_string(owners.size()) + " owners");
    api::ok_json(sock, json{{"owners", owners.size()}});
}

// GET/POST /api/sites/{domain}/gallery — the owner's opt-in to the public gallery (off by default).
template <class Storage>
void handle_site_gallery(Storage& db, int sock, const User& user, const std::string& domain, const std::string& method, const json& payload) {
    auto sites = db.template get_all<UserSite>(orm::where(orm::c(&UserSite::domain) == domain));
    if (sites.empty() || (sites.front().user_id != user.id && !user_is_admin(db, user))) { api::error(sock, 404, "site not found"); return; }
    jobs::Db queue;
    if (!queue) { api::error(sock, 500, "gallery is not available"); return; }
    if (method == "POST") {
        if (!settings_rate_ok(sock, user.id)) return;
        if (!payload.is_object() || !payload.contains("optin") || !payload["optin"].is_boolean()) { api::error(sock, 400, "optin must be true or false"); return; }
        bool optin = payload["optin"].get<bool>();
        store::Stmt st;
        st.prepare(queue.db, "INSERT INTO site_gallery (site_domain, user_id, optin, updated_at) VALUES (?, ?, ?, ?)"
                                     " ON CONFLICT (site_domain) DO UPDATE SET optin = excluded.optin, updated_at = excluded.updated_at");
        stripe::bind_text(st, 1, domain); st.bind(2, sites.front().user_id); st.bind(3, optin ? 1 : 0);
        stripe::bind_text(st, 4, api::now_string());
        st.run(); st.finalize();
        abuse::append_audit(queue.db, user.id, optin ? "gallery_optin" : "gallery_optout", domain, "");
        growth::rebuild_marketing(queue.db);
        api::ok_json(sock, json{{"domain", domain}, {"optin", optin}});
        return;
    }
    store::Stmt st;
    st.prepare(queue.db, "SELECT optin FROM site_gallery WHERE site_domain = ?");
    stripe::bind_text(st, 1, domain);
    bool optin = st.row() && st.i32(0) == 1;
    st.finalize();
    api::ok_json(sock, json{{"domain", domain}, {"optin", optin}});
}

// ---- Affiliates (openspec: add-affiliate-program) ----
inline json affiliate_statement(store::Handle db, long long affiliate) {
    store::Stmt st;
    st.prepare(db, "SELECT c.month, SUM(c.amount_cents), MAX(p.id), COALESCE(MAX(p.amount_cents), -1), COALESCE(MAX(p.paid_at), ''), COALESCE(MAX(p.reference), '')"
                           " FROM commissions c LEFT JOIN affiliate_payouts p ON p.affiliate_id = c.affiliate_id AND p.month = c.month"
                           " WHERE c.affiliate_id = ? GROUP BY c.month ORDER BY c.month DESC LIMIT 36");
    st.bind(1, affiliate);
    json months = json::array();
    while (st.row()) {
        bool closed = !st.is_null(2);
        std::string paid_at = stripe::text(st, 4);
        months.push_back({{"month", stripe::text(st, 0)}, {"amount_cents", st.i64(1)},
                          {"state", !closed ? "open" : (paid_at.empty() ? "closed" : "paid")},
                          {"paid_at", paid_at}, {"reference", stripe::text(st, 5)}});
    }
    st.finalize();
    return months;
}

// GET /api/affiliate — the caller's application, link, referrals, conversions and statement.
template <class Storage>
void handle_affiliate(Storage& db, int sock, const User& user) {
    jobs::Db queue;
    if (!queue) { api::error(sock, 500, "affiliates are not available"); return; }
    if (!growth::affiliates_enabled()) { api::ok_json(sock, json{{"enabled", false}}); return; }
    store::Stmt st;
    st.prepare(queue.db, "SELECT status, code FROM affiliates WHERE user_id = ?");
    st.bind(1, user.id);
    json out = {{"enabled", true}, {"status", "none"}, {"percent", growth::affiliate_percent()}, {"months", growth::affiliate_months()}};
    if (st.row()) {
        out["status"] = stripe::text(st, 0);
        if (stripe::text(st, 0) == "approved") { out["code"] = stripe::text(st, 1); out["link"] = panel_url() + "?aff=" + stripe::text(st, 1); }
    }
    st.finalize();
    if (out["status"] == "approved") {
        st.prepare(queue.db, "SELECT COUNT(*), (SELECT COUNT(DISTINCT referred_id) FROM commissions WHERE affiliate_id = ? AND kind = 'commission')"
                                     " FROM affiliate_attributions WHERE affiliate_id = ?");
        st.bind(1, user.id); st.bind(2, user.id);
        if (st.row()) { out["referrals"] = st.i64(0); out["conversions"] = st.i64(1); }
        st.finalize();
        out["statement"] = affiliate_statement(queue.db, user.id);
    }
    api::ok_json(sock, out);
}

// POST /api/affiliate/apply
template <class Storage>
void handle_affiliate_apply(Storage& db, int sock, const User& user) {
    if (!growth::affiliates_enabled()) { api::error(sock, 404, "affiliate program is not active"); return; }
    jobs::Db queue;
    if (!queue) { api::error(sock, 500, "affiliates are not available"); return; }
    store::Stmt st;
    st.prepare(queue.db, store::sql::insert_ignore("affiliates (user_id, status, applied_at) VALUES (?, 'pending', ?)"));
    st.bind(1, user.id); stripe::bind_text(st, 2, api::now_string());
    st.run(); st.finalize();
    handle_affiliate(db, sock, user);
}

// GET /api/admin/affiliates — applications and affiliates with their referrals and balance.
template <class Storage>
void handle_admin_affiliates(Storage& db, int sock, const User& user) {
    if (!user_is_admin(db, user)) { api::error(sock, 403, "administrator access required"); return; }
    jobs::Db queue;
    if (!queue) { api::error(sock, 500, "affiliates are not available"); return; }
    store::Stmt st;
    st.prepare(queue.db, "SELECT f.user_id, u.username, COALESCE(u.email, ''), f.status, f.code, f.applied_at,"
        " (SELECT COUNT(*) FROM affiliate_attributions WHERE affiliate_id = f.user_id),"
        " COALESCE((SELECT SUM(amount_cents) FROM commissions WHERE affiliate_id = f.user_id), 0)"
        " FROM affiliates f JOIN users u ON u.id = f.user_id ORDER BY (f.status = 'pending') DESC, f.user_id DESC LIMIT 200");
    json rows = json::array();
    while (st.row())
        rows.push_back({{"user", st.i64(0)}, {"username", stripe::text(st, 1)}, {"email", stripe::text(st, 2)},
                        {"status", stripe::text(st, 3)}, {"code", stripe::text(st, 4)}, {"applied_at", stripe::text(st, 5)},
                        {"referrals", st.i64(6)}, {"balance_cents", st.i64(7)}});
    st.finalize();
    json payouts = json::array();
    st.prepare(queue.db, "SELECT p.id, u.username, p.month, p.amount_cents, p.paid_at, p.reference FROM affiliate_payouts p"
                                 " JOIN users u ON u.id = p.affiliate_id ORDER BY p.id DESC LIMIT 100");
    while (st.row())
        payouts.push_back({{"id", st.i64(0)}, {"username", stripe::text(st, 1)}, {"month", stripe::text(st, 2)},
                           {"amount_cents", st.i64(3)}, {"paid_at", stripe::text(st, 4)}, {"reference", stripe::text(st, 5)}});
    st.finalize();
    api::ok_json(sock, json{{"affiliates", rows}, {"payouts", payouts}, {"percent", growth::affiliate_percent()}, {"months", growth::affiliate_months()}});
}

// POST /api/admin/affiliates/{user}/{approve|reject}, /api/admin/affiliates/close {"month"}, /api/admin/affiliates/payouts/{id}/paid {"reference"}
template <class Storage>
void handle_admin_affiliate_action(Storage& db, int sock, const User& user, const std::string& rest, const json& payload) {
    if (!user_is_admin(db, user)) { api::error(sock, 403, "administrator access required"); return; }
    jobs::Db queue;
    if (!queue) { api::error(sock, 500, "affiliates are not available"); return; }
    store::Stmt st;
    std::string now = api::now_string();
    if (rest == "close") {
        std::string month = payload.is_object() ? payload.value("month", "") : "";
        if (month.size() != 7 || month[4] != '-' || month.substr(0, 4).find_first_not_of("0123456789") != std::string::npos ||
            month.substr(5).find_first_not_of("0123456789") != std::string::npos) { api::error(sock, 400, "month must be YYYY-MM"); return; }
        if (month >= now.substr(0, 7)) { api::error(sock, 409, "only a finished month can be closed"); return; }
        st.prepare(queue.db, store::sql::insert_ignore("affiliate_payouts (affiliate_id, month, amount_cents, closed_at)"
                                     " SELECT affiliate_id, month, SUM(amount_cents), ? FROM commissions WHERE month = ?"
                                     " GROUP BY affiliate_id, month HAVING SUM(amount_cents) > 0"));
        stripe::bind_text(st, 1, now); stripe::bind_text(st, 2, month);
        st.run();
        int closed = store::changes(queue.db);
        st.finalize();
        abuse::append_audit(queue.db, user.id, "affiliate_close_month", month, std::to_string(closed) + " payouts");
        api::ok_json(sock, json{{"month", month}, {"closed", closed}});
        return;
    }
    if (rest.rfind("payouts/", 0) == 0 && rest.size() > 13 && rest.compare(rest.size() - 5, 5, "/paid") == 0) {
        long long id = 0;
        try { id = std::stoll(rest.substr(8, rest.size() - 8 - 5)); } catch (...) { api::error(sock, 404, "payout not found"); return; }
        std::string reference = payload.is_object() ? payload.value("reference", "") : "";
        if (reference.empty() || reference.size() > 120) { api::error(sock, 400, "a payment reference is required"); return; }
        st.prepare(queue.db, "UPDATE affiliate_payouts SET paid_at = ?, reference = ? WHERE id = ? AND paid_at = ''");
        stripe::bind_text(st, 1, now); stripe::bind_text(st, 2, reference); st.bind(3, id);
        st.run();
        bool changed = store::changes(queue.db) == 1;
        st.finalize();
        if (!changed) { api::error(sock, 409, "payout not found or already paid"); return; }
        abuse::append_audit(queue.db, user.id, "affiliate_payout_paid", "payout-" + std::to_string(id), reference);
        api::ok_json(sock, json{{"id", id}, {"paid", true}});
        return;
    }
    size_t slash = rest.find('/');
    if (slash == std::string::npos) { api::error(sock, 404, "not found"); return; }
    long long target = 0;
    std::string action = rest.substr(slash + 1);
    try { target = std::stoll(rest.substr(0, slash)); } catch (...) { api::error(sock, 404, "affiliate not found"); return; }
    if (action != "approve" && action != "reject") { api::error(sock, 404, "not found"); return; }
    std::string code = action == "approve" ? growth::random_code(8) : "";
    st.prepare(queue.db, "UPDATE affiliates SET status = ?, code = CASE WHEN ? = 'approved' AND code = '' THEN ? WHEN ? = 'rejected' THEN '' ELSE code END,"
                                 " decided_at = ?, decided_by = ? WHERE user_id = ?");
    std::string status = action == "approve" ? "approved" : "rejected";
    stripe::bind_text(st, 1, status); stripe::bind_text(st, 2, status); stripe::bind_text(st, 3, code); stripe::bind_text(st, 4, status);
    stripe::bind_text(st, 5, now); st.bind(6, user.id); st.bind(7, target);
    st.run();
    bool changed = store::changes(queue.db) == 1;
    st.finalize();
    if (!changed) { api::error(sock, 404, "affiliate not found"); return; }
    abuse::append_audit(queue.db, user.id, "affiliate_" + action, "account-" + std::to_string(target), "");
    api::ok_json(sock, json{{"user", target}, {"status", status}});
}

// ---- Monthly site report (openspec: add-monthly-site-report) ----
// /api/reports/unsubscribe/{site}/{token}[/resume]. GET only shows a confirmation page, because mail scanners open
// links. POST acts: it is what the button submits and what a mail client sends for one-click unsubscribe.
inline void unsubscribe_page(int sock, const std::string& status, const std::string& title, const std::string& message, const std::string& action_url, const std::string& label) {
    std::string html = "<!doctype html><meta charset=utf-8><meta name=viewport content=\"width=device-width,initial-scale=1\"><title>" + title + "</title>"
                       "<main style=\"max-width:32rem;margin:2rem auto;padding:0 1rem;font:16px/1.5 system-ui,sans-serif\"><h1>" + title + "</h1><p>" + message + "</p>";
    if (!action_url.empty()) html += "<form method=post action=\"" + action_url + "\"><button type=submit style=\"min-height:44px;padding:0 1rem\">" + label + "</button></form>";
    html += "</main>";
    api::send_raw(sock, status, html, "text/html; charset=utf-8");
}

inline void handle_report_unsubscribe(int sock, const std::string& rest, const std::string& method) {
    std::vector<std::string> parts;
    size_t pos = 0;
    while (pos <= rest.size()) { size_t s = rest.find('/', pos); parts.push_back(rest.substr(pos, s == std::string::npos ? std::string::npos : s - pos)); if (s == std::string::npos) break; pos = s + 1; }
    std::string site = parts.size() > 0 ? parts[0] : "", token = parts.size() > 1 ? parts[1] : "";
    bool resume = parts.size() == 3 && parts[2] == "resume";
    if (parts.size() < 2 || parts.size() > 3 || (parts.size() == 3 && !resume) || !api::valid_domain(site) || !reports::token_valid(site, token)) {
        unsubscribe_page(sock, "400 Bad Request", "Link inválido", "Este link é inválido ou expirou.", "", "");
        return;
    }
    std::string base = "/api/reports/unsubscribe/" + site + "/" + token;
    jobs::Db queue;
    if (!queue) { unsubscribe_page(sock, "500 Internal Server Error", "Indisponível", "Tente de novo em instantes.", "", ""); return; }
    if (method == "GET") {
        if (resume || reports::owner_opted_out(queue.db, site))
            unsubscribe_page(sock, "200 OK", "Voltar a receber o relatório?", "O relatório mensal deste site está desativado.", base + "/resume", "Voltar a receber");
        else
            unsubscribe_page(sock, "200 OK", "Cancelar o relatório mensal?", "Você deixará de receber o relatório mensal deste site.", base, "Cancelar relatório");
        return;
    }
    store::Stmt st;
    if (resume) st.prepare(queue.db, "DELETE FROM site_report_optout WHERE site_domain = ?");
    else st.prepare(queue.db, store::sql::insert_ignore("site_report_optout (site_domain, optout_at) VALUES (?, " + store::sql::now() + ")"));
    stripe::bind_text(st, 1, site);
    st.run(); st.finalize();
    if (resume) unsubscribe_page(sock, "200 OK", "Relatório reativado", "Você voltará a receber o relatório mensal deste site.", "", "");
    else unsubscribe_page(sock, "200 OK", "Relatório cancelado", "Pronto: você não receberá mais o relatório mensal deste site.", base + "/resume", "Voltar a receber");
}

// GET/POST /api/sites/{domain}/report — the owner's switch for the monthly report ({"enabled": bool}).
template <class Storage>
void handle_site_report(Storage& db, int sock, const User& user, const std::string& domain, const std::string& method, const json& payload) {
    auto sites = db.template get_all<UserSite>(orm::where(orm::c(&UserSite::domain) == domain));
    if (sites.empty() || (sites.front().user_id != user.id && !user_is_admin(db, user))) { api::error(sock, 404, "site not found"); return; }
    jobs::Db queue;
    if (!queue) { api::error(sock, 500, "reports are not available"); return; }
    if (method == "POST") {
        if (!settings_rate_ok(sock, user.id)) return;
        if (!payload.is_object() || !payload.contains("enabled") || !payload["enabled"].is_boolean()) { api::error(sock, 400, "enabled must be true or false"); return; }
        store::Stmt st;
        if (payload["enabled"].get<bool>()) st.prepare(queue.db, "DELETE FROM site_report_optout WHERE site_domain = ?");
        else st.prepare(queue.db, store::sql::insert_ignore("site_report_optout (site_domain, optout_at) VALUES (?, " + store::sql::now() + ")"));
        stripe::bind_text(st, 1, domain);
        st.run(); st.finalize();
    }
    api::ok_json(sock, json{{"domain", domain}, {"enabled", !reports::owner_opted_out(queue.db, domain)}});
}

// ---- Site ownership transfer (openspec: add-site-transfer) ----
// POST   /api/sites/{domain}/transfer          {"recipient_email": "..."} — e-mails a confirmation token to the owner.
// POST   /api/sites/{domain}/transfer/confirm  {"token": "..."}           — owner types the token; the site moves.
// DELETE /api/sites/{domain}/transfer                                      — cancels the pending transfer.
constexpr long SITE_TRANSFER_TTL_SECONDS = 15 * 60;
constexpr int SITE_TRANSFER_MAX_ATTEMPTS = 5;

template <class Storage>
void site_transfer_close_pending(Storage& db, int site_id, const std::string& status) {
    db.template update_all(
        orm::set(orm::c(&SiteTransfer::status) = status),
        orm::where(orm::c(&SiteTransfer::site_id) == site_id && orm::c(&SiteTransfer::status) == std::string("pending")));
}

template <class Storage>
void handle_site_transfer(Storage& db, int sock, const User& user, const std::string& domain,
                          const std::string& action, const std::string& method, const json& payload) {
    UserSite site{};
    // Only the owner can transfer; anyone else gets the same answer as for a missing site.
    if (!find_site(db, domain, site) || site.user_id != user.id) { api::error(sock, 404, "site not found"); return; }
    if (!api::rate_limit_allow("site-transfer:" + std::to_string(user.id))) {
        api::send_json(sock, "429 Too Many Requests", json{{"error", "too many transfer requests, slow down"}});
        return;
    }

    if (action.empty() && method == "DELETE") {
        site_transfer_close_pending(db, site.id, "cancelled");
        api::ok_json(sock, json{{"message", "transfer cancelled"}});
        return;
    }

    if (action.empty() && method == "POST") {
        std::string email = lowercase(payload.is_object() ? payload.value("recipient_email", "") : "");
        if (email.size() < 3 || email.size() > 254 || email.find('@') == std::string::npos) {
            api::error(sock, 400, "a valid recipient e-mail is required");
            return;
        }
        if (user.email.empty()) {
            api::error(sock, 400, "add an e-mail to your account to transfer a site");
            return;
        }
        auto recipients = db.template get_all<User>(orm::where(orm::c(&User::email) == email));
        if (recipients.empty() || recipients.front().id == user.id) {
            api::error(sock, 400, "no other account uses this e-mail");
            return;
        }
        std::string token = api::random_token("stf_");
        json response = {{"message", "a confirmation token was sent to your e-mail"},
                         {"expires_in_seconds", SITE_TRANSFER_TTL_SECONDS}};
        if (api::dev_mode()) {
            response["token"] = token; // same dev-mode convenience as password recovery
        } else {
            std::string engine = api::engine_dir();
            const char* override_path = std::getenv("NOTIFY_MAILER");
            std::string mailer = override_path && *override_path ? std::string(override_path) : engine + "/mailer.py";
            int rc = -1;
            if (!engine.empty() || (override_path && *override_path)) {
                std::string body = "Você pediu para transferir o site " + site.domain + " para outra conta.\n"
                                   "Informe o código abaixo no formulário de transferência para confirmar (válido por " +
                                   std::to_string(SITE_TRANSFER_TTL_SECONDS / 60) + " minutos):\n\n" + token +
                                   "\n\nSe você não fez esse pedido, ignore este e-mail e altere sua senha.";
                api::run_process({"python3", mailer, "--to", user.email, "--subject", "Confirmação de transferência de site",
                                  "--body", body}, 10, rc);
            }
            if (rc != 0) {
                // Nothing was stored yet, so a failed send leaves no pending transfer behind.
                std::cerr << "site transfer email delivery failed (code " << rc << ")" << std::endl;
                api::error(sock, 503, "could not send the confirmation e-mail, try again later");
                return;
            }
        }
        site_transfer_close_pending(db, site.id, "superseded");
        db.insert(SiteTransfer{-1, site.id, user.id, recipients.front().id, hash_reset_token(token),
                               api::now_epoch() + SITE_TRANSFER_TTL_SECONDS, 0, "pending", api::now_string(), ""});
        api::ok_json(sock, response);
        return;
    }

    if (action == "confirm" && method == "POST") {
        std::string token = payload.is_object() ? payload.value("token", "") : "";
        const char* rejected = "invalid or expired transfer token";
        auto pending = db.template get_all<SiteTransfer>(
            orm::where(orm::c(&SiteTransfer::site_id) == site.id && orm::c(&SiteTransfer::status) == std::string("pending")));
        if (token.empty() || pending.empty()) { api::error(sock, 400, rejected); return; }
        SiteTransfer t = pending.front();
        if (t.expires_at < api::now_epoch()) {
            site_transfer_close_pending(db, site.id, "superseded");
            api::error(sock, 400, rejected);
            return;
        }
        if (hash_reset_token(token) != t.token_hash) {
            t.attempts += 1;
            if (t.attempts >= SITE_TRANSFER_MAX_ATTEMPTS) t.status = "locked";
            db.update(t);
            api::error(sock, 400, rejected);
            return;
        }
        // Spend the token atomically (same claim pattern as password reset): only one request keeps its claim.
        const std::string claim = api::now_string() + " " + api::random_salt();
        db.template update_all(
            orm::set(orm::c(&SiteTransfer::status) = std::string("completed"), orm::c(&SiteTransfer::completed_at) = claim),
            orm::where(orm::c(&SiteTransfer::id) == t.id && orm::c(&SiteTransfer::status) == std::string("pending")));
        if (db.template get<SiteTransfer>(t.id).completed_at != claim) { api::error(sock, 400, rejected); return; }

        site.user_id = t.to_user_id;
        db.update(site);
        // Custom domains follow the site to its new owner.
        db.template update_all(orm::set(orm::c(&CustomDomain::user_id) = t.to_user_id),
                               orm::where(orm::c(&CustomDomain::site_id) == site.id));
        try {
            User to = db.template get<User>(t.to_user_id);
            jobs::Db queue;
            if (queue) {
                // The gallery opt-in was the previous owner's choice; the new owner starts opted out.
                store::Stmt g;
                agent_history_erase(site.domain);
                g.prepare(queue.db, "DELETE FROM site_gallery WHERE site_domain = ?");
                stripe::bind_text(g, 1, site.domain);
                g.run(); g.finalize();
            }
            if (queue && !to.email.empty()) {
                notify_by_email(queue.db, "site_transferred", to.email, site.domain,
                                "Você recebeu um site",
                                "O site " + site.domain + " foi transferido para a sua conta.");
            }
        } catch (...) {}
        api::ok_json(sock, json{{"message", "site transferred"}, {"domain", site.domain}});
        return;
    }
    api::error(sock, 404, "not found");
}

// POST /api/admin/reports/run — runs the monthly pass now (also how the first send is tested).
template <class Storage>
void handle_admin_reports_run(Storage& db, int sock, const User& user) {
    if (!user_is_admin(db, user)) { api::error(sock, 403, "administrator access required"); return; }
    if (!reports::enabled()) { api::error(sock, 409, "SITE_REPORT_ENABLED is off"); return; }
    jobs::Db queue;
    if (!queue) { api::error(sock, 500, "reports are not available"); return; }
    reports::RunCounts c = reports::run_monthly(queue.db, api::now_epoch());
    abuse::append_audit(queue.db, user.id, "reports_run", "monthly", std::to_string(c.sent) + " sent");
    api::ok_json(sock, json{{"sent", c.sent}, {"skipped", c.skipped}, {"failed", c.failed}});
}

// ---- WhatsApp share button on the site (openspec: add-whatsapp-share) ----
// GET/POST /api/sites/{domain}/share — {"whatsapp": bool}. Off by default; the engine stores and renders it.
template <class Storage>
void handle_site_share(Storage& db, int sock, const User& user, const std::string& domain, const std::string& method, const json& payload) {
    auto sites = db.template get_all<UserSite>(orm::where(orm::c(&UserSite::domain) == domain));
    if (sites.empty() || (sites.front().user_id != user.id && !user_is_admin(db, user))) { api::error(sock, 404, "site not found"); return; }
    std::string engine = api::engine_dir(), dir = engine + "/output/" + domain;
    if (engine.empty() || !api::valid_domain(domain) || !std::filesystem::is_directory(dir)) { api::error(sock, 404, "site not found"); return; }
    int rc = -1;
    if (method == "POST") {
        if (!settings_rate_ok(sock, user.id)) return;
        if (!payload.is_object() || !payload.contains("whatsapp") || !payload["whatsapp"].is_boolean()) { api::error(sock, 400, "whatsapp must be true or false"); return; }
        std::string out = api::run_process({"python3", engine + "/site_render.py", "share-set", "--site-dir", dir}, 60, rc, 256 * 1024, json{{"whatsapp", payload["whatsapp"]}}.dump());
        if (rc != 0) { api::error(sock, 500, "could not update the site"); return; }
        api::ok_json(sock, json{{"domain", domain}, {"whatsapp", payload["whatsapp"]}});
        return;
    }
    std::string out = api::run_process({"python3", engine + "/site_render.py", "settings-get", "--site-dir", dir}, 30, rc);
    json settings = json::parse(out, nullptr, false);
    if (rc != 0 || !settings.is_object()) { api::error(sock, 500, "could not read the site settings"); return; }
    api::ok_json(sock, json{{"domain", domain}, {"whatsapp", settings.value("share", json::object()).value("whatsapp", false)}});
}

inline bool tracking_enabled() { return api::env_flag("TRACKING_ENABLED", true); }

// ---- GTM and Meta Pixel (openspec: add-tracking-integrations-and-seo) ----
// GET/POST /api/sites/{domain}/tracking — {"gtm": "GTM-XXXXXXX", "pixel": "1234567890"}; the engine validates and re-renders.
template <class Storage>
void handle_site_tracking(Storage& db, int sock, const User& user, const std::string& domain, const std::string& method, const json& payload) {
    std::string engine = api::engine_dir(), dir = engine + "/output/" + domain;
    if (!api::valid_domain(domain) || engine.empty()) { api::error(sock, 404, "site not found"); return; }
    if (!owns_site(db, user, domain)) { api::error(sock, 403, "you do not own this site"); return; }
    if (!std::filesystem::is_directory(dir)) { api::error(sock, 404, "site not found"); return; }
    int rc = -1;
    if (method == "POST") {
        if (!settings_rate_ok(sock, user.id)) return;
        if (!payload.is_object()) { api::error(sock, 400, "expected an object with gtm and/or pixel"); return; }
        json body{{"gtm", payload.value("gtm", "")}, {"pixel", payload.value("pixel", "")}};
        std::string out = api::run_process({"python3", engine + "/site_render.py", "tracking-set", "--site-dir", dir}, 60, rc, 256 * 1024, body.dump());
        json result = json::parse(out, nullptr, false);
        if (rc == 3) { api::send_json(sock, "422 Unprocessable Entity", json{{"error", result.is_object() ? result.value("error", "invalid identifiers") : "invalid identifiers"}}); return; }
        if (rc != 0 || !result.is_object()) { api::error(sock, 500, "could not update the site"); return; }
        { jobs::Db audit; if (audit) abuse::append_audit(audit.db, user.id, "tracking_set", domain, ""); }
        api::ok_json(sock, json{{"domain", domain}, {"tracking", result.value("tracking", json::object())}, {"enabled", tracking_enabled()}});
        return;
    }
    std::string out = api::run_process({"python3", engine + "/site_render.py", "settings-get", "--site-dir", dir}, 30, rc);
    json settings = json::parse(out, nullptr, false);
    if (rc != 0 || !settings.is_object()) { api::error(sock, 500, "could not read the site settings"); return; }
    json t = settings.value("tracking", json::object());
    api::ok_json(sock, json{{"domain", domain}, {"tracking", json{{"gtm", t.value("gtm", "")}, {"pixel", t.value("pixel", "")}}}, {"enabled", tracking_enabled()}});
}

// GET /api/sites/{domain}/seo/pages — each page with the title, description, image and noindex it uses now.
template <class Storage>
void handle_seo_pages(Storage& db, int sock, const User& user, const std::string& domain) {
    if (!owns_site(db, user, domain)) { api::error(sock, 403, "you do not own this site"); return; }
    std::string engine = api::engine_dir();
    if (!api::valid_domain(domain) || engine.empty()) { api::error(sock, 404, "site not found"); return; }
    int rc = -1;
    std::string out = api::run_process({"python3", engine + "/site_render.py", "seo-pages", "--site-dir", engine + "/output/" + domain}, 60, rc);
    json result = json::parse(out, nullptr, false);
    if (rc != 0 || !result.is_object()) { api::error(sock, 500, "could not read the pages"); return; }
    api::ok_json(sock, result);
}

// POST /api/admin/referrals/{id}/approve|reject — resolves a referral held in review, with an audit entry.
template <class Storage>
void handle_admin_referral_resolve(Storage& db, int sock, const User& user, const std::string& rest) {
    if (!user_is_admin(db, user)) { api::error(sock, 403, "administrator access required"); return; }
    size_t slash = rest.find('/');
    if (slash == std::string::npos) { api::error(sock, 404, "not found"); return; }
    long long id = 0;
    std::string action = rest.substr(slash + 1);
    try { id = std::stoll(rest.substr(0, slash)); } catch (...) { api::error(sock, 404, "referral not found"); return; }
    if (action != "approve" && action != "reject") { api::error(sock, 404, "not found"); return; }
    jobs::Db queue;
    if (!queue) { api::error(sock, 500, "referrals are not available"); return; }
    if (!growth::resolve_review(queue.db, id, action == "approve")) { api::error(sock, 409, "the referral is not in review"); return; }
    abuse::append_audit(queue.db, user.id, "referral_" + action, "referral-" + std::to_string(id), "");
    api::ok_json(sock, json{{"id", id}, {"status", action == "approve" ? "approved" : "rejected"}});
}

// GET /api/sites/{domain}/settings — everything the site screen needs in one answer. The engine summary (tracking,
// share, per-page SEO) is kept in site_settings_cache and reused while the site's index page keeps the same mtime,
// so reopening the screen starts no process. Report, gallery and platform flags come straight from the database.
template <class Storage>
void handle_site_settings(Storage& db, int sock, const User& user, const std::string& domain) {
    if (!api::valid_domain(domain)) { api::error(sock, 404, "site not found"); return; }
    if (!owns_site(db, user, domain)) { api::error(sock, 403, "you do not own this site"); return; }
    std::string engine = api::engine_dir(), dir = engine + "/output/" + domain, index = dir + "/index.html";
    std::error_code ec;
    if (engine.empty() || !std::filesystem::is_regular_file(index, ec)) { api::error(sock, 404, "site not found"); return; }
    long long mtime = static_cast<long long>(std::filesystem::last_write_time(index, ec).time_since_epoch().count());
    jobs::Db queue;
    if (!queue) { api::error(sock, 500, "settings are not available"); return; }
    json summary;
    store::Stmt st;
    st.prepare(queue.db, "SELECT json FROM site_settings_cache WHERE site_domain = ? AND data_mtime = ?");
    stripe::bind_text(st, 1, domain); st.bind(2, mtime);
    if (st.row()) summary = json::parse(stripe::text(st, 0), nullptr, false);
    st.finalize();
    if (!summary.is_object()) {
        int rc = -1;
        std::string out = api::run_process({"python3", engine + "/site_render.py", "settings-all", "--site-dir", dir}, 60, rc);
        summary = json::parse(out, nullptr, false);
        if (rc != 0 || !summary.is_object()) { api::error(sock, 500, "could not read the site settings"); return; }
        std::string dumped = summary.dump();
        st.prepare(queue.db, store::sql::upsert("site_settings_cache (site_domain, data_mtime, json, updated_at) VALUES (?, ?, ?, ?)", "site_domain", "data_mtime, json, updated_at"));
        stripe::bind_text(st, 1, domain); st.bind(2, mtime); stripe::bind_text(st, 3, dumped); stripe::bind_text(st, 4, api::now_string());
        st.run(); st.finalize();
    }
    json t = summary.value("tracking", json::object());
    st.prepare(queue.db, "SELECT optin FROM site_gallery WHERE site_domain = ?");
    stripe::bind_text(st, 1, domain);
    bool gallery = st.row() && st.i32(0) == 1;
    st.finalize();
    api::ok_json(sock, json{{"domain", domain},
                            {"tracking", json{{"gtm", t.value("gtm", "")}, {"pixel", t.value("pixel", "")}}},
                            {"tracking_enabled", tracking_enabled()},
                            {"whatsapp", summary.value("share", json::object()).value("whatsapp", false)},
                            {"seo_pages", summary.value("seo_pages", json::array())},
                            {"report_enabled", !reports::owner_opted_out(queue.db, domain)},
                            {"gallery_optin", gallery}});
}

// POST /api/csp-report — browsers send violation reports here. Only aggregate counts per directive and blocked origin
// are kept: no URL, user agent or address. Public, rate limited, and the table is capped.
inline void handle_csp_report(int sock, const json& payload, const std::string& client_ip) {
    if (!api::rate_limit_allow("csp-report:" + client_ip, 2.0)) { api::send_raw(sock, "429 Too Many Requests", "", "text/plain"); return; }
    std::string directive, origin = "other";
    try {
        json report = payload;
        if (report.is_array() && !report.empty() && report[0].is_object()) report = report[0].contains("body") ? report[0]["body"] : report[0];
        if (report.is_object() && report.contains("csp-report")) report = report["csp-report"];
        if (!report.is_object()) throw std::runtime_error("not an object");
        auto str = [&](const char* key) { return report.contains(key) && report[key].is_string() ? report[key].get<std::string>() : std::string(); };
        directive = str("effective-directive");
        if (directive.empty()) directive = str("effectiveDirective");
        if (directive.empty()) directive = str("violated-directive");
        directive = directive.substr(0, directive.find(' '));
        bool ok = !directive.empty() && directive.size() <= 40;
        for (char c : directive) if (!(std::islower(static_cast<unsigned char>(c)) || c == '-')) ok = false;
        if (!ok) throw std::runtime_error("bad directive");
        std::string blocked = str("blocked-uri");
        if (blocked.empty()) blocked = str("blockedURL");
        if (blocked == "inline" || blocked == "eval" || blocked == "data" || blocked == "self" || blocked.empty()) origin = blocked.empty() ? "self" : blocked;
        else if (blocked.rfind("https://", 0) == 0 || blocked.rfind("http://", 0) == 0) {
            size_t start = blocked.find("://") + 3, end = blocked.find_first_of("/?#", start);
            origin = blocked.substr(0, end == std::string::npos ? std::string::npos : end);
            if (origin.size() > 100) origin = "other";
        }
    } catch (...) {
        api::send_raw(sock, "400 Bad Request", "", "text/plain");
        return;
    }
    jobs::Db queue;
    if (!queue) { api::send_raw(sock, "204 No Content", "", "text/plain"); return; }
    store::Stmt st;
    st.prepare(queue.db, "SELECT (SELECT COUNT(*) FROM csp_reports), EXISTS (SELECT 1 FROM csp_reports WHERE directive = ? AND origin = ?)");
    stripe::bind_text(st, 1, directive); stripe::bind_text(st, 2, origin);
    int rows = 0, exists = 0;
    if (st.row()) { rows = st.i32(0); exists = st.i32(1); }
    st.finalize();
    if (exists || rows < 500) {
        std::string now = api::now_string();
        st.prepare(queue.db, "INSERT INTO csp_reports (directive, origin, count, first_seen, last_seen) VALUES (?, ?, 1, ?, ?)"
                                     " ON CONFLICT (directive, origin) DO UPDATE SET count = csp_reports.count + 1, last_seen = excluded.last_seen");
        stripe::bind_text(st, 1, directive); stripe::bind_text(st, 2, origin); stripe::bind_text(st, 3, now); stripe::bind_text(st, 4, now);
        st.run(); st.finalize();
    }
    api::flow_add(api::kCspReports);
    api::send_raw(sock, "204 No Content", "", "text/plain");
}

// GET /api/admin/csp-reports — counts per directive and blocked origin, most frequent first.
template <class Storage>
void handle_admin_csp_reports(Storage& db, int sock, const User& user) {
    if (!user_is_admin(db, user)) { api::error(sock, 403, "administrator access required"); return; }
    jobs::Db queue;
    if (!queue) { api::error(sock, 500, "reports are not available"); return; }
    store::Stmt st;
    st.prepare(queue.db, "SELECT directive, origin, count, first_seen, last_seen FROM csp_reports ORDER BY count DESC LIMIT 100");
    json rows = json::array();
    while (st.row())
        rows.push_back({{"directive", stripe::text(st, 0)}, {"origin", stripe::text(st, 1)}, {"count", st.i64(2)},
                        {"first_seen", stripe::text(st, 3)}, {"last_seen", stripe::text(st, 4)}});
    st.finalize();
    api::ok_json(sock, json{{"reports", rows}});
}

// POST /api/admin/billing/reconcile — runs the Stripe reconciliation and the pending-event sweep now.
template <class Storage>
void handle_admin_reconcile(Storage& db, int sock, const User& user) {
    if (!user_is_admin(db, user)) { api::error(sock, 403, "administrator access required"); return; }
    if (!stripe_available(sock)) return;
    jobs::Db queue;
    if (!queue) { api::error(sock, 500, "billing is not available"); return; }
    int refreshed = stripe::reconcile_all(queue.db);
    abuse::append_audit(queue.db, user.id, "billing_reconcile", "stripe", std::to_string(refreshed) + " refreshed");
    api::ok_json(sock, json{{"refreshed", refreshed}});
}

#include "crm_routes.h"

template <class Storage>
bool handle_api(Storage& db, int sock, const std::string& method, const std::string& path,
                const std::string& body, const std::string& auth_token,
                const std::string& client_ip, const std::string& user_agent,
                const std::string& content_type = "", const std::string& stripe_signature = "",
                const std::string& origin = "", const std::string& referer = "", const std::string& accept = "") {
    // The public abuse report is the one route outside /api/ (openspec: add-compliance-and-abuse, 1.2).
    if (path.rfind("/api/", 0) != 0 && !(path == "/abuse/report" && method == "POST") &&
        !(path.rfind("/forms/", 0) == 0 && method == "POST") && !(path.rfind("/crm/", 0) == 0 && method == "POST")) return false;

    json payload = json::object();
    // Form posts are not JSON; handle_form_submit reads the body in its own format.
    // Provider webhooks come in the provider's own format (D4Sign posts form-data): that handler reads the body itself.
    if (!body.empty() && path.rfind("/forms/", 0) != 0 && path.rfind("/crm/", 0) != 0 && path.rfind("/api/reports/unsubscribe/", 0) != 0 &&
        path.rfind("/api/esign/webhook/", 0) != 0) {
        try {
            payload = json::parse(body);
        } catch (...) {
            api::error(sock, 400, "invalid JSON body");
            return true;
        }
    }

    // Abuse protection for the unauthenticated endpoints (Tasks 5.1/5.2). The
    // limit is per client IP and per operation, and shared by all workers (productionize-runtime-p1, 3.1).
    auto limited = [&](const std::string& operation) {
        return !api::rate_limit_allow(client_ip + ":" + operation);
    };

    if (path == "/api/register" && method == "POST") {
        if (limited("register")) {
            api::error(sock, 429, "too many registration attempts, try again later");
            return true;
        }
        handle_register(db, sock, payload, client_ip, user_agent);
        return true;
    }
    if (path == "/api/login" && method == "POST") {
        if (limited("login")) {
            api::error(sock, 429, "too many login attempts, try again later");
            return true;
        }
        handle_login(db, sock, payload);
        return true;
    }
    if (path == "/api/password/recovery" && method == "POST") {
        if (limited("recovery")) {
            api::error(sock, 429, "too many recovery attempts, try again later");
            return true;
        }
        handle_password_recovery(db, sock, payload);
        return true;
    }
    if (path == "/api/password/reset" && method == "POST") {
        if (limited("reset")) {
            api::error(sock, 429, "too many reset attempts, try again later");
            return true;
        }
        handle_password_reset(db, sock, payload);
        return true;
    }
    if (path == "/api/templates" && method == "GET") {
        handle_templates<Storage>(sock);
        return true;
    }

    // Public routes that take no session (the abuse report, openspec: add-compliance-and-abuse, 1.2).
    // Lead form submission (openspec: add-growth-features, 1.3): public, answered per site.
    if (path.rfind("/forms/", 0) == 0 && method == "POST") {
        handle_form_submit(sock, path.substr(7), body, content_type, client_ip);
        return true;
    }
    // CRM form submission (openspec: add-crm-module): public, answered per site, always the same 404 for what it cannot serve.
    if (path.rfind("/crm/", 0) == 0 && method == "POST") {
        std::string rest = path.substr(5);
        size_t slash = rest.find('/');
        if (slash == std::string::npos || rest.find('/', slash + 1) != std::string::npos) { crm_not_found(sock); return true; }
        handle_crm_submit(sock, rest.substr(0, slash), rest.substr(slash + 1), body, content_type, client_ip, origin, referer, accept, user_agent);
        return true;
    }
    // Public button endpoints of the e-signature module: /api/esign/<domain>/{token,request}.
    if (path.rfind("/api/esign/", 0) == 0 && path.rfind("/api/esign/webhook/", 0) != 0 && (method == "GET" || method == "POST")) {
        std::string rest = path.substr(11);
        size_t slash = rest.find('/');
        if (slash == std::string::npos || rest.find('/', slash + 1) != std::string::npos) { crm_not_found(sock); return true; }
        if (limited("esign")) { api::error(sock, 429, "too many requests, try again later"); return true; }
        handle_esign_public(sock, rest.substr(0, slash), rest.substr(slash + 1), method, payload, client_ip, origin, referer, user_agent);
        return true;
    }
    // E-signature provider webhook (openspec: add-e-signature-providers): public, guarded by the site's secret path.
    if (path.rfind("/api/esign/webhook/", 0) == 0 && method == "POST") {
        std::string rest = path.substr(19);
        size_t slash = rest.find('/');
        if (slash == std::string::npos || rest.find('/', slash + 1) != std::string::npos) { crm_not_found(sock); return true; }
        handle_esign_webhook(sock, rest.substr(0, slash), rest.substr(slash + 1), body, content_type);
        return true;
    }
    // CSP violation reports (openspec: enforce-csp-policy): public, aggregate counts only.
    if (path == "/api/csp-report" && method == "POST") {
        handle_csp_report(sock, payload, client_ip);
        return true;
    }
    // Public abuse report (no account needed).
    if (path == "/abuse/report" && method == "POST") {
        handle_abuse_report(sock, client_ip, payload);
        return true;
    }
    // Stripe webhook: public, authenticated by its signature (openspec: add-stripe-subscriptions, 2.2).
    if (path == "/api/webhooks/stripe" && method == "POST") {
        handle_stripe_webhook(sock, body, stripe_signature);
        return true;
    }
    // One-click unsubscribe from the monthly report (openspec: add-monthly-site-report, 2.3): public, signed link.
    if (path.rfind("/api/reports/unsubscribe/", 0) == 0 && (method == "GET" || method == "POST")) {
        handle_report_unsubscribe(sock, path.substr(25), method);
        return true;
    }
    // Public list of data processors (openspec: add-compliance-and-abuse, 3.2).
    if (path == "/api/privacy/subprocessors" && method == "GET") {
        handle_subprocessors(sock);
        return true;
    }

    // ---- Everything below requires an authenticated session. ----
    User user{};
    if (!auth_user(db, auth_token, user)) {
        api::error(sock, 401, "authentication required");
        return true;
    }

    if (handle_crm_api(db, sock, method, path, payload, user, client_ip)) return true;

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
    if (path.rfind("/api/sites/", 0) == 0 && (method == "POST" || method == "DELETE")) {
        const std::string rest = path.substr(11);
        const std::string kT = "/transfer", kC = "/transfer/confirm";
        auto ends = [&](const std::string& suf) { return rest.size() > suf.size() && rest.compare(rest.size() - suf.size(), suf.size(), suf) == 0; };
        if (ends(kC) && method == "POST") {
            handle_site_transfer(db, sock, user, rest.substr(0, rest.size() - kC.size()), "confirm", method, payload);
            return true;
        }
        if (ends(kT)) {
            handle_site_transfer(db, sock, user, rest.substr(0, rest.size() - kT.size()), "", method, payload);
            return true;
        }
    }
    if (path == "/api/sites" && method == "GET") {
        auto sites = db.template get_all<UserSite>(
            orm::where(orm::c(&UserSite::user_id) == user.id));
        json arr = json::array();
        for (auto& s : sites) arr.push_back(site_json(s));
        api::ok_json(sock, arr);
        return true;
    }
    if (path.rfind("/api/sites/", 0) == 0 && path.size() > 21 && path.compare(path.size() - 9, 9, "/tracking") == 0 &&
        (method == "GET" || method == "POST")) {
        handle_site_tracking(db, sock, user, path.substr(11, path.size() - 11 - 9), method, payload);
        return true;
    }
    if (path.rfind("/api/sites/", 0) == 0 && path.size() > 20 && path.compare(path.size() - 10, 10, "/seo/pages") == 0 && method == "GET") {
        handle_seo_pages(db, sock, user, path.substr(11, path.size() - 11 - 10));
        return true;
    }
    if (path.rfind("/api/sites/", 0) == 0 && path.size() > 15 && path.compare(path.size() - 4, 4, "/seo") == 0 &&
        (method == "GET" || method == "PUT")) {
        std::string domain = path.substr(11, path.size() - 11 - 4);
        if (method == "GET") handle_seo_get(db, sock, user, domain);
        else handle_seo_put(db, sock, user, domain, payload);
        return true;
    }
    if (path.rfind("/api/sites/", 0) == 0 && method == "GET" && path.size() > 25 &&
        path.compare(path.size() - 14, 14, "/analytics.csv") == 0) {
        handle_analytics_export(db, sock, user, path.substr(11, path.size() - 11 - 14));
        return true;
    }
    if (path.rfind("/api/sites/", 0) == 0 && method == "GET" && path.size() > 21 &&
        path.compare(path.size() - 10, 10, "/analytics") == 0) {
        handle_analytics_report(db, sock, user, path.substr(11, path.size() - 11 - 10));
        return true;
    }
    // Lead forms, owner side (openspec: add-growth-features, 1.6).
    if (path.rfind("/api/sites/", 0) == 0 && path.size() > 11 && path.find("/form") != std::string::npos &&
        path.compare(path.size() - 5, 5, "/form") == 0 && (method == "GET" || method == "PUT")) {
        std::string domain = path.substr(11, path.size() - 11 - 5);
        if (method == "GET") handle_form_get(db, sock, user, domain);
        else handle_form_put(db, sock, user, domain, payload);
        return true;
    }
    if (path.rfind("/api/sites/", 0) == 0 && method == "GET" && path.size() > 11 &&
        path.compare(path.size() - 10, 10, "/leads.csv") == 0) {
        handle_leads_export(db, sock, user, path.substr(11, path.size() - 11 - 10));
        return true;
    }
    if (path.rfind("/api/sites/", 0) == 0 && method == "GET" && path.size() > 17 &&
        path.compare(path.size() - 6, 6, "/leads") == 0) {
        handle_leads_list(db, sock, user, path.substr(11, path.size() - 11 - 6));
        return true;
    }
    if (path.rfind("/api/leads/", 0) == 0 && method == "GET" && path.find('/', 11) == std::string::npos) {
        handle_lead_detail(db, sock, user, path.substr(11));
        return true;
    }
    if (path.rfind("/api/leads/", 0) == 0 && method == "PUT" && path.size() > 18 &&
        path.compare(path.size() - 7, 7, "/status") == 0) {
        handle_lead_status(db, sock, user, path.substr(11, path.size() - 11 - 7), payload);
        return true;
    }
    if (path.rfind("/api/sites/", 0) == 0 && method == "GET" && path.find("/leads/") != std::string::npos) {
        size_t cut = path.find("/leads/");
        std::string domain = path.substr(11, cut - 11);
        std::string filter = path.substr(cut + 7);
        if (filter.find('/') == std::string::npos && !domain.empty()) {
            handle_leads_list(db, sock, user, domain, filter);
            return true;
        }
    }
    if (path.rfind("/api/leads/", 0) == 0 && method == "DELETE") {
        handle_lead_delete(db, sock, user, path.substr(11));
        return true;
    }
    // Plans and subscriptions (openspec: add-billing-and-reseller, 1.3-1.4 and 3.2).
    if (path == "/api/plans" && method == "GET") {
        handle_plans_list(db, sock);
        return true;
    }
    if (path == "/api/affiliate" && method == "GET") {
        handle_affiliate(db, sock, user);
        return true;
    }
    if (path == "/api/affiliate/apply" && method == "POST") {
        handle_affiliate_apply(db, sock, user);
        return true;
    }
    if (path == "/api/admin/affiliates" && method == "GET") {
        handle_admin_affiliates(db, sock, user);
        return true;
    }
    if (path.rfind("/api/admin/affiliates/", 0) == 0 && method == "POST") {
        handle_admin_affiliate_action(db, sock, user, path.substr(22), payload);
        return true;
    }
    if (path.rfind("/api/admin/referrals/", 0) == 0 && method == "POST") {
        handle_admin_referral_resolve(db, sock, user, path.substr(21));
        return true;
    }
    if (path == "/api/admin/billing/reconcile" && method == "POST") {
        handle_admin_reconcile(db, sock, user);
        return true;
    }
    if (path == "/api/admin/csp-reports" && method == "GET") {
        handle_admin_csp_reports(db, sock, user);
        return true;
    }
    if (path.rfind("/api/sites/", 0) == 0 && path.size() > 19 && path.compare(path.size() - 9, 9, "/settings") == 0 && method == "GET") {
        handle_site_settings(db, sock, user, path.substr(11, path.size() - 11 - 9));
        return true;
    }
    if (path == "/api/admin/badge/refresh" && method == "POST") {
        handle_admin_badge_refresh(db, sock, user);
        return true;
    }
    if (path == "/api/referrals" && method == "GET") {
        handle_referrals(db, sock, user);
        return true;
    }
    if (path == "/api/admin/referrals" && method == "GET") {
        handle_admin_referrals(db, sock, user);
        return true;
    }
    if (path == "/api/billing/subscription" && method == "GET") {
        handle_billing_subscription(db, sock, user);
        return true;
    }
    if (path == "/api/billing/invoices" && method == "GET") {
        handle_billing_invoices(db, sock, user);
        return true;
    }
    if (path == "/api/billing/checkout" && method == "POST") {
        handle_billing_checkout(db, sock, user, payload);
        return true;
    }
    if (path == "/api/billing/portal" && method == "POST") {
        handle_billing_portal(db, sock, user);
        return true;
    }
    if (path.rfind("/api/billing/subscription/", 0) == 0 && method == "POST") {
        handle_billing_change(db, sock, user, path.substr(26), payload);
        return true;
    }
    if (path == "/api/admin/subscriptions" && method == "GET") {
        handle_admin_subscriptions(db, sock, user);
        return true;
    }
    if (path.rfind("/api/admin/subscriptions/", 0) == 0) {
        std::string rest = path.substr(25);
        size_t slash = rest.find('/');
        if (slash == std::string::npos && method == "GET") {
            handle_admin_subscription_detail(db, sock, user, rest);
            return true;
        }
        if (slash != std::string::npos && method == "POST") {
            handle_admin_subscription_action(db, sock, user, rest.substr(0, slash), rest.substr(slash + 1));
            return true;
        }
    }
    if (path == "/api/billing/usage" && method == "GET") {
        handle_billing_usage(db, sock, user);
        return true;
    }
    if (path == "/api/admin/plans" && method == "POST") {
        handle_plan_create(db, sock, user, payload);
        return true;
    }
    if (path.rfind("/api/admin/plans/", 0) == 0 && method == "POST" && path.size() > 26 &&
        path.compare(path.size() - 9, 9, "/versions") == 0) {
        handle_plan_publish(db, sock, user, path.substr(17, path.size() - 17 - 9), payload);
        return true;
    }
    if (path.rfind("/api/admin/accounts/", 0) == 0 && method == "POST" && path.size() > 31 &&
        path.compare(path.size() - 13, 13, "/subscription") == 0) {
        handle_subscribe(db, sock, user, path.substr(20, path.size() - 20 - 13), payload);
        return true;
    }
    if (path.rfind("/api/admin/accounts/", 0) == 0 && method == "POST" && path.size() > 38 &&
        path.compare(path.size() - 19, 19, "/subscription/state") == 0) {
        handle_subscription_state(db, sock, user, path.substr(20, path.size() - 20 - 19), payload);
        return true;
    }
    if (path == "/api/sites/import/preview" && method == "POST") {
        handle_import_preview(db, sock, user, payload);
        return true;
    }
    if (path == "/api/sites/import/map" && method == "POST") {
        handle_import_map(db, sock, user, payload);
        return true;
    }
    if (path == "/api/sites/import" && method == "POST") {
        handle_import_create(db, sock, user, payload);
        return true;
    }
    if (path.rfind("/api/sites/", 0) == 0 && method == "GET") {
        size_t marker = path.find("/agent/history");
        if (marker != std::string::npos && marker > 11) {
            std::string tail = path.substr(marker + 14);
            if (tail.empty() || (tail[0] == '/' && tail.find('/', 1) == std::string::npos)) {
                handle_agent_history(db, sock, user, path.substr(11, marker - 11), tail.empty() ? "" : tail.substr(1), api::query_param("before"));
                return true;
            }
        }
    }
    if (path.rfind("/api/sites/", 0) == 0 && path.size() > 18 && path.compare(path.size() - 8, 8, "/gallery") == 0 &&
        (method == "GET" || method == "POST")) {
        handle_site_gallery(db, sock, user, path.substr(11, path.size() - 11 - 8), method, payload);
        return true;
    }
    if (path.rfind("/api/sites/", 0) == 0 && path.size() > 18 && path.compare(path.size() - 7, 7, "/report") == 0 &&
        (method == "GET" || method == "POST")) {
        handle_site_report(db, sock, user, path.substr(11, path.size() - 11 - 7), method, payload);
        return true;
    }
    if (path == "/api/admin/reports/run" && method == "POST") {
        handle_admin_reports_run(db, sock, user);
        return true;
    }
    if (path.rfind("/api/sites/", 0) == 0 && path.size() > 17 && path.compare(path.size() - 6, 6, "/share") == 0 &&
        (method == "GET" || method == "POST")) {
        handle_site_share(db, sock, user, path.substr(11, path.size() - 11 - 6), method, payload);
        return true;
    }
    if (path == "/api/sites" && method == "POST") {
        handle_create_site(db, sock, user, payload);
        return true;
    }
    if (path == "/api/sites/upload" && method == "POST") {
        handle_upload_site(db, sock, user, payload);
        return true;
    }
    if (path.rfind("/api/sites/", 0) == 0 && method == "DELETE") {
        handle_delete_site(db, sock, user, path.substr(11));
        return true;
    }
    if (path == "/api/moderation/cases" && method == "GET") {
        handle_moderation_cases(db, sock, user);
        return true;
    }
    if (path == "/api/moderation/audit" && method == "GET") {
        handle_moderation_audit(db, sock, user);
        return true;
    }
    if (path.rfind("/api/moderation/cases/", 0) == 0 && method == "POST" && path.size() > 31 &&
        path.compare(path.size() - 8, 8, "/suspend") == 0) {
        handle_moderation_suspend(db, sock, user, path.substr(22, path.size() - 22 - 8), payload);
        return true;
    }
    // Suspension lift, appeals, DPA acceptance and incidents (openspec: add-compliance-and-abuse).
    if (path.rfind("/api/moderation/suspensions/", 0) == 0 && method == "POST" && path.size() > 36 &&
        path.compare(path.size() - 5, 5, "/lift") == 0) {
        handle_suspension_lift(db, sock, user, path.substr(28, path.size() - 28 - 5), payload);
        return true;
    }
    if (path.rfind("/api/moderation/appeals/", 0) == 0 && method == "POST" && path.size() > 31 &&
        path.compare(path.size() - 7, 7, "/decide") == 0) {
        handle_appeal_decide(db, sock, user, path.substr(24, path.size() - 24 - 7), payload);
        return true;
    }
    if (path.rfind("/api/sites/", 0) == 0 && method == "POST" && path.size() > 18 &&
        path.compare(path.size() - 7, 7, "/appeal") == 0) {
        handle_appeal_create(db, sock, user, path.substr(11, path.size() - 11 - 7), payload);
        return true;
    }
    if (path == "/api/dpa/accept" && method == "POST") {
        handle_dpa_accept(db, sock, user, payload);
        return true;
    }
    if (path == "/api/dpa/status" && method == "GET") {
        handle_dpa_status(db, sock, user);
        return true;
    }
    // Moderation workflow (openspec: add-compliance-and-abuse, groups 1-4).
    if (path == "/api/moderation/retention" && method == "POST") {
        handle_retention(db, sock, user, payload);
        return true;
    }
    if (path == "/api/moderation/suspensions" && method == "GET") {
        handle_suspension_list(db, sock, user);
        return true;
    }
    if (path == "/api/moderation/incidents" && method == "GET") {
        handle_incident_list(db, sock, user);
        return true;
    }
    if (path.rfind("/api/moderation/path-blocks/", 0) == 0 && method == "POST" &&
        path.size() > 28 && path.compare(path.size() - 5, 5, "/lift") == 0) {
        handle_path_block_lift(db, sock, user, path.substr(28, path.size() - 28 - 5), payload);
        return true;
    }
    if (path.rfind("/api/moderation/incidents/", 0) == 0 && method == "POST") {
        std::string rest = path.substr(26);
        size_t slash = rest.find('/');
        std::string id = slash == std::string::npos ? "" : rest.substr(0, slash);
        std::string action = slash == std::string::npos ? "" : rest.substr(slash + 1);
        if (!id.empty() && action == "entries") { handle_incident_entry(db, sock, user, id, payload); return true; }
        if (!id.empty() && action == "close") { handle_incident_close(db, sock, user, id); return true; }
    }
    if (path.rfind("/api/moderation/cases/", 0) == 0) {
        std::string rest = path.substr(22);
        size_t slash = rest.find('/');
        std::string code = slash == std::string::npos ? rest : rest.substr(0, slash);
        std::string action = slash == std::string::npos ? "" : rest.substr(slash + 1);
        if (!code.empty() && method == "GET" && action.empty()) {
            handle_case_detail(db, sock, user, code);
            return true;
        }
        if (!code.empty() && method == "POST") {
            if (action == "assign") { handle_case_assign(db, sock, user, code, payload); return true; }
            if (action == "notes") { handle_case_note(db, sock, user, code, payload); return true; }
            if (action == "state") { handle_case_state(db, sock, user, code, payload); return true; }
            if (action == "warn") { handle_case_warn(db, sock, user, code, payload); return true; }
            if (action == "dismiss") { handle_case_dismiss(db, sock, user, code, payload); return true; }
            if (action == "path-block") { handle_case_path_block(db, sock, user, code, payload); return true; }
            if (action == "hold") { handle_case_hold(db, sock, user, code, payload, false); return true; }
            if (action == "hold/release") { handle_case_hold(db, sock, user, code, payload, true); return true; }
        }
    }
    if (path == "/api/moderation/incidents" && method == "POST") {
        handle_incident_create(db, sock, user, payload);
        return true;
    }
    // /api/sites/{domain}/generation
    if (path.rfind("/api/sites/", 0) == 0 && method == "POST" && path.size() > 22 &&
        path.compare(path.size() - 11, 11, "/generation") == 0) {
        std::string domain = path.substr(11, path.size() - 11 - 11);
        if (!domain.empty() && domain.find('/') == std::string::npos) {
            handle_generation_enqueue(db, sock, user, domain, payload, api::request_idempotency_key());
            return true;
        }
    }
    // /api/jobs/{id}
    if (path.rfind("/api/jobs/", 0) == 0 && method == "GET" && path.size() > 10) {
        handle_job_status(db, sock, user, path.substr(10));
        return true;
    }
    // /api/sites/{domain}/content/preview
    if (path.rfind("/api/sites/", 0) == 0 && method == "POST" && path.size() > 27 &&
        path.compare(path.size() - 16, 16, "/content/preview") == 0) {
        std::string domain = path.substr(11, path.size() - 11 - 16);
        if (!domain.empty() && domain.find('/') == std::string::npos) {
            handle_content_preview(db, sock, user, domain, payload);
            return true;
        }
    }
    // /api/sites/{domain}/content
    if (path.rfind("/api/sites/", 0) == 0 && path.size() > 19 &&
        path.compare(path.size() - 8, 8, "/content") == 0) {
        std::string domain = path.substr(11, path.size() - 11 - 8);
        if (!domain.empty() && domain.find('/') == std::string::npos) {
            if (method == "GET") {
                handle_content_get(db, sock, user, domain);
                return true;
            }
            if (method == "PUT") {
                handle_content_put(db, sock, user, domain, payload);
                return true;
            }
        }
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
    if (path.rfind("/api/domains/", 0) == 0 && method == "POST" &&
        path.size() > 7 && path.compare(path.size() - 7, 7, "/verify") == 0) {
        handle_domain_verify(db, sock, user, path.substr(13, path.size() - 13 - 7));
        return true;
    }
    if (path.rfind("/api/domains/", 0) == 0 && method == "POST" &&
        path.size() > 10 && path.compare(path.size() - 10, 10, "/www-check") == 0) {
        handle_domain_www_check(db, sock, user, path.substr(13, path.size() - 13 - 10));
        return true;
    }
    if (path.rfind("/api/admin/domains/", 0) == 0 && method == "POST") {
        // Path: /api/admin/domains/{domain}/{verify|revoke}
        std::string rest = path.substr(19);
        size_t slash = rest.rfind('/');
        if (slash != std::string::npos) {
            std::string action = rest.substr(slash + 1);
            if (action == "verify" || action == "revoke") {
                handle_domain_override(db, sock, user, rest.substr(0, slash), action, payload);
                return true;
            }
        }
    }
    if (method == "POST" && (path == "/api/agent/answer" || path == "/api/agent/apply" || path == "/api/agent/discard" || path == "/api/agent/undo")) {
        std::string action = path.substr(11);
        if (action == "apply") {
            // Confirming is the moment a change goes live: it is gated and counted like an applied instruction.
            jobs::Db queue;
            if (!queue) { api::error(sock, 500, "billing is not available"); return true; }
            if (!billing_gate(queue.db, sock, user.id, "ai_customizations", billing::counter_value(queue.db, user.id, "ai_customizations"))) return true;
            if (handle_agent_step(db, sock, user, action, payload)) billing::counter_add(queue.db, user.id, "ai_customizations", 1);
            return true;
        }
        handle_agent_step(db, sock, user, action, payload);
        return true;
    }
    if (path == "/api/agent" && method == "POST") {
        // AI customisations per cycle (openspec: add-billing-and-reseller, 3.2 and 3.3). Attempts are counted.
        jobs::Db queue;
        if (!queue) { api::error(sock, 500, "billing is not available"); return true; }
        if (!billing_gate(queue.db, sock, user.id, "ai_customizations", billing::counter_value(queue.db, user.id, "ai_customizations"))) return true;
        // Only an applied change counts against the quota (openspec: fix-agent-apply-error).
        if (handle_agent(db, sock, user, payload)) billing::counter_add(queue.db, user.id, "ai_customizations", 1);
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

// Removes expired, single-use password-reset tokens and expired sessions
// (LGPD retention rule and session hygiene).
template <class Storage>
void run_retention(Storage& db) {
    db.template remove_all<PasswordReset>(
        orm::where(orm::c(&PasswordReset::expires_at) < api::now_epoch()));
    db.template remove_all<Session>(
        orm::where(orm::c(&Session::expires_at) <= api::now_epoch()));
}

} // namespace routes
