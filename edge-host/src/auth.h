#pragma once
#include <string>
#include <unistd.h>
#include <crypt.h>
#include <stdexcept>

// Password storage uses SHA-512 crypt(3). Each account gets its own random salt
// (generated with the CSPRNG in api.h and persisted in `users.password_salt`);
// the salt is also embedded in the stored hash's crypt setting, so verification
// only needs the stored hash. Two accounts with the same password therefore
// never share a stored hash.
namespace auth_detail {

// Fixed, non-secret settings string used to derive the crypt salt from the
// account's stored salt. The salt itself is what makes the hash unique.
inline std::string setting_for(const std::string& salt_hex) {
    std::string salt = salt_hex.substr(0, 16); // crypt(3) salts are at most 16 chars
    return "$6$rounds=5000$" + salt + "$";
}

} // namespace auth_detail

inline std::string hash_password(const std::string& password, const std::string& salt_hex) {
    if (salt_hex.empty()) {
        throw std::runtime_error("hash_password requires a per-account salt");
    }
    std::string setting = auth_detail::setting_for(salt_hex);
    char* hash = crypt(password.c_str(), setting.c_str());
    if (!hash) {
        throw std::runtime_error("crypt() failed to hash password");
    }
    return std::string(hash);
}

// Verifies `password` against a stored hash. The crypt setting (including the
// salt) is read back out of `hash`, so this works for both current per-account
// hashes and legacy shared-salt hashes.
inline bool verify_password(const std::string& password, const std::string& hash) {
    if (hash.empty()) return false;
    char* check = crypt(password.c_str(), hash.c_str());
    if (!check) return false;
    return std::string(check) == hash;
}

// Hash a high-entropy session token for storage. A fixed, non-secret settings
// string is fine here: unlike a user password, the token is already 256 random
// bits, so there is nothing to brute-force.
inline std::string hash_session_token(const std::string& token) {
    if (token.empty()) return "";
    char* hash = crypt(token.c_str(), "$6$rounds=5000$superservertoken$");
    if (!hash) {
        throw std::runtime_error("crypt() failed to hash session token");
    }
    return std::string(hash);
}
