#pragma once
#include <string>

struct Role {
    int id;
    std::string name;
};

// `password_salt` is optional so SQLite declares the column nullable: an
// additive `ALTER TABLE ... ADD COLUMN` then upgrades existing tables in place
// instead of dropping and recreating them. Legacy rows carry no value and are
// treated as saltless.
struct User {
    int id;
    std::string username;
    std::string password_hash;
    std::optional<std::string> password_salt; // per-account random salt (hex)
    int role_id;
    std::string email;
    std::string created_at;
};

struct Application {
    int id;
    std::string name;
    std::string domain;
    int user_id;
    std::string created_at;
};

// An authenticated session. The plaintext token is never stored: `token_hash`
// holds a one-way hash of it and is mapped onto the existing physical `token`
// column so no column rename/rewrite is required. `expires_at` is optional so
// the column stays nullable and upgrades existing tables additively; legacy rows
// carry no value and are therefore treated as already expired.
struct Session {
    std::string token_hash;
    int user_id;
    std::optional<long> expires_at; // unix epoch seconds
};

// Password recovery (LGPD: token is single-use and expires quickly).
struct PasswordReset {
    int id;
    int user_id;
    std::string token;
    long expires_at; // unix epoch seconds
    int used;
    std::string created_at;
};

// A site created by a user from a template.
struct UserSite {
    int id;
    int user_id;
    std::string name;
    std::string domain;
    std::string template_name; // column name: "template"
    std::string created_at;
};

// Recorded LGPD/GDPR consent.
struct Consent {
    int id;
    int user_id;
    std::string consent_type;
    std::string granted_at;
    std::string ip;
    std::string user_agent;
};

// A user-supplied domain or subdomain bound to one of the user's sites.
struct CustomDomain {
    int id;
    int user_id;
    int site_id;
    std::string domain;
    std::string created_at;
};
