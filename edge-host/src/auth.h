#pragma once
#include <string>
#include <unistd.h>
#include <crypt.h>
#include <openssl/sha.h>
#include <stdexcept>

#include "password_hash.h"

// Password storage uses SHA-512 crypt(3) through password_hash.h. Each account
// gets its own random salt (generated with the CSPRNG in api.h and persisted in
// `users.password_salt`); the salt is also embedded in the stored hash's crypt
// setting, so verification only needs the stored hash. Two accounts with the
// same password therefore never share a stored hash.
namespace auth_detail {

// Fixed, non-secret settings string used to derive the crypt salt for session
// tokens. The token itself is 256 random bits, so the hash needs no cost.
inline std::string token_setting() { return "$6$rounds=5000$superservertoken$"; }

} // namespace auth_detail

// Hash a new password with the configured cost (see password_hash.h).
inline std::string hash_password(const std::string& password, const std::string& salt_hex) {
    return password_hash::hash(password, salt_hex);
}

// Verifies `password` against a stored hash, for the legacy callers that do not
// need the rehash signal. Login uses password_hash::verify_and_needs_rehash.
inline bool verify_password(const std::string& password, const std::string& hash) {
    bool needs_rehash = false;
    return password_hash::verify_and_needs_rehash(password, hash, needs_rehash);
}

// SHA-256 of a password-reset token, as lowercase hex. The token carries 256
// random bits, so a plain digest is enough: nothing can be brute-forced and no
// server secret needs to be rotated with it.
inline std::string hash_reset_token(const std::string& token) {
    unsigned char digest[SHA256_DIGEST_LENGTH];
    SHA256(reinterpret_cast<const unsigned char*>(token.data()), token.size(), digest);
    static const char* hex = "0123456789abcdef";
    std::string out;
    out.reserve(SHA256_DIGEST_LENGTH * 2);
    for (unsigned char b : digest) {
        out += hex[b >> 4];
        out += hex[b & 0x0f];
    }
    return out;
}

// Hash a high-entropy session token for storage. A fixed, non-secret settings
// string is fine here: unlike a user password, the token is already 256 random
// bits, so there is nothing to brute-force.
inline std::string hash_session_token(const std::string& token) {
    if (token.empty()) return "";
    char* hash = crypt(token.c_str(), auth_detail::token_setting().c_str());
    if (!hash) {
        throw std::runtime_error("crypt() failed to hash session token");
    }
    return std::string(hash);
}
