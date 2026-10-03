#pragma once
#include <string>
#include <unistd.h>
#include <crypt.h>
#include <stdexcept>

inline std::string hash_password(const std::string& password) {
    // Generate a simple salt for SHA-512 crypt
    // In production, you'd use random bytes, here we use a simple salt for demonstration.
    // Format: $6$rounds=5000$salt$
    const char* salt = "$6$rounds=5000$superserversalt$";
    char* hash = crypt(password.c_str(), salt);
    if (!hash) {
        throw std::runtime_error("crypt() failed to hash password");
    }
    return std::string(hash);
}

inline bool verify_password(const std::string& password, const std::string& hash) {
    char* check = crypt(password.c_str(), hash.c_str());
    if (!check) return false;
    return std::string(check) == hash;
}
