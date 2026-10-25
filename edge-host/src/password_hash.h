#pragma once

// Versioned password hashing (add-harden-edge-security-p0, task 2.1).
//
// Stored format: "$6$rounds=<n>$<salt>$<hash>" (SHA-512 crypt(3)). The rounds
// count travels with the hash, so a later change of cost is detected by reading
// the stored string, and an account is re-hashed the next time its password is
// verified (see verify_and_needs_rehash). A future switch to Argon2id can reuse
// the same column with a new prefix and no bulk migration.
//
// Cost floor: the minimum is enforced here in code, not only by configuration.
// PASSWORD_HASH_ROUNDS can raise the cost but never lower it below kMinRounds.

#include <crypt.h>

#include <cstdlib>
#include <stdexcept>
#include <string>

namespace password_hash {

// Hashes written before rounds were recorded used crypt's default of 5000.
constexpr unsigned kLegacyRounds = 5000;
// Floor from the security analysis (S3): below this, offline cracking is cheap.
constexpr unsigned kMinRounds = 12000;
constexpr unsigned kDefaultRounds = 20000;

// Rounds used for new hashes: PASSWORD_HASH_ROUNDS when it is a valid number,
// otherwise the default. Always at least kMinRounds.
inline unsigned configured_rounds() {
    unsigned rounds = kDefaultRounds;
    if (const char* value = std::getenv("PASSWORD_HASH_ROUNDS")) {
        char* end = nullptr;
        long parsed = std::strtol(value, &end, 10);
        if (end != value && *end == '\0' && parsed > 0 && parsed <= 10000000) {
            rounds = static_cast<unsigned>(parsed);
        }
    }
    return rounds < kMinRounds ? kMinRounds : rounds;
}

// Reads the rounds recorded in a stored hash. Hashes without an explicit
// "rounds=" token were produced with crypt's default, kLegacyRounds.
inline unsigned rounds_of(const std::string& stored) {
    static const std::string prefix = "$6$rounds=";
    if (stored.compare(0, prefix.size(), prefix) != 0) return kLegacyRounds;
    size_t start = prefix.size();
    size_t end = stored.find('$', start);
    if (end == std::string::npos || end == start || end - start > 9) return 0;
    unsigned value = 0;
    for (size_t i = start; i < end; ++i) {
        if (stored[i] < '0' || stored[i] > '9') return 0;
        value = value * 10 + static_cast<unsigned>(stored[i] - '0');
    }
    return value;
}

// Hashes `password` with the per-account salt and the configured cost.
inline std::string hash(const std::string& password, const std::string& salt_hex) {
    if (salt_hex.empty()) {
        throw std::runtime_error("password hash requires a per-account salt");
    }
    // crypt(3) salts are at most 16 characters.
    std::string setting = "$6$rounds=" + std::to_string(configured_rounds()) + "$" +
                          salt_hex.substr(0, 16) + "$";
    char* out = crypt(password.c_str(), setting.c_str());
    if (!out) {
        throw std::runtime_error("crypt() failed to hash password");
    }
    return std::string(out);
}

// Checks `password` against `stored`. The crypt setting, including its salt, is
// read back from `stored`, so legacy and current hashes both verify. When the
// password is right but the hash uses fewer rounds than configured, `needs_rehash`
// is set so the caller can store a fresh hash from the plaintext it has.
inline bool verify_and_needs_rehash(const std::string& password, const std::string& stored,
                                    bool& needs_rehash) {
    needs_rehash = false;
    if (stored.empty()) return false;
    char* check = crypt(password.c_str(), stored.c_str());
    if (!check || std::string(check) != stored) return false;
    needs_rehash = rounds_of(stored) < configured_rounds();
    return true;
}

}  // namespace password_hash
