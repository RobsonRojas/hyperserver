#pragma once
#include <string>

// Bookkeeping rows written by the migration runner (migrations.h).
struct SchemaMigration {
    std::string version;
};

struct SchemaSeed {
    std::string version;
};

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
    std::string account_type = "direct";  // direct | agency (migration 023)
    int parent_account_id = 0;    // 0 = none (migration 023)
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
    std::string surface;            // admin | user | "" (migration 024)
};

// Password recovery (LGPD: token is single-use and expires quickly). Only the
// SHA-256 hex of the token is stored; the plaintext goes to the user and is
// never persisted or logged. `token` is a legacy column kept empty.
struct PasswordReset {
    int id;
    int user_id;
    std::string token;       // legacy plaintext column: always "" now
    std::string token_hash;  // SHA-256 hex of the token
    long expires_at;         // unix epoch seconds
    int used;
    std::string created_at;
    std::string used_at;     // "" until consumed
};

// A site created by a user from a template.
struct UserSite {
    int id;
    int user_id;
    std::string name;
    std::string domain;
    std::string template_name; // column name: "template"
    std::string created_at;
    long content_version;      // optimistic-concurrency token for the content editor
};

// Pending/finished hand-over of a site to another account (openspec: add-site-transfer).
// status: pending | completed | cancelled | superseded | locked. Only the token digest is stored.
struct SiteTransfer {
    int id;
    int site_id;
    int from_user_id;
    int to_user_id;
    std::string token_hash;
    long expires_at; // unix epoch seconds
    int attempts;
    std::string status;
    std::string created_at;
    std::string completed_at; // "" until completed; holds a claim value while confirming
};

// Audit entry for an accepted content change (field names and version only).
struct ContentAudit {
    int id;
    int site_id;
    int actor_id;
    std::string fields_json;
    long version;
    std::string source;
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
    std::string verification_status;  // pending | verified | failed (domain_verify.h)
    std::string verification_token;   // published as TXT at _superserver.<domain>
    std::string verification_method;  // dns_txt | admin
    std::string verified_at;          // "" until verified
    std::string last_checked_at;      // "" until first check
    long grace_until;                 // legacy bindings only; 0 otherwise
};

// Audit record for administrative actions on a domain (task 1.7).
struct DomainAudit {
    int id;
    std::string domain;
    std::string action;  // verify_override | revoke | dns_verified | dns_failed | ...
    int actor_user_id;
    std::string reason;
    std::string created_at;
};
