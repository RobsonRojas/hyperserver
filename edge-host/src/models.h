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
