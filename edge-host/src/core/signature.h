#pragma once

// HMAC-SHA256 deploy signatures (openspec: productionize-runtime-p1, 1.1).
// Pure functions over OpenSSL; the replay window and timestamp checks stay in deploy.h.

#include <cctype>
#include <stdexcept>
#include <string>

#include <openssl/crypto.h>
#include <openssl/evp.h>
#include <openssl/hmac.h>

inline std::string lowercase(std::string s) {
    for (char& c : s) c = static_cast<char>(std::tolower(static_cast<unsigned char>(c)));
    return s;
}

// Hex-encoded HMAC-SHA256 of `message` under `secret`.
inline std::string hmac_sha256_hex(const std::string& secret, const std::string& message) {
    unsigned char digest[EVP_MAX_MD_SIZE];
    unsigned int len = 0;
    if (HMAC(EVP_sha256(), secret.data(), static_cast<int>(secret.size()),
             reinterpret_cast<const unsigned char*>(message.data()), message.size(),
             digest, &len) == nullptr) {
        throw std::runtime_error("HMAC-SHA256 failed");
    }
    static const char* hex = "0123456789abcdef";
    std::string out;
    out.reserve(static_cast<size_t>(len) * 2);
    for (unsigned int i = 0; i < len; ++i) {
        out.push_back(hex[digest[i] >> 4]);
        out.push_back(hex[digest[i] & 0x0f]);
    }
    return out;
}

// Constant-time comparison of two hex digests (length is not secret).
inline bool constant_time_equal_hex(const std::string& a, const std::string& b) {
    if (a.size() != b.size() || a.empty()) return false;
    return CRYPTO_memcmp(a.data(), b.data(), a.size()) == 0;
}

// Verify the client signature over "<timestamp>.<body>".
inline bool verify_signature(const std::string& secret, const std::string& timestamp,
                             const std::string& body, const std::string& signature_hex) {
    if (secret.empty() || timestamp.empty() || signature_hex.empty()) return false;
    std::string expected = hmac_sha256_hex(secret, timestamp + "." + body);
    return constant_time_equal_hex(expected, lowercase(signature_hex));
}

