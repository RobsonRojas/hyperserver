#pragma once
#include <string>

struct Role {
    int id;
    std::string name;
};

struct User {
    int id;
    std::string username;
    std::string password_hash;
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

struct Session {
    std::string token;
    int user_id;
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
