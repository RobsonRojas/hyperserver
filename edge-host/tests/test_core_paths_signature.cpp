// Unit tests for core/paths.h and core/signature.h (openspec: productionize-runtime-p1, 1.1).
#include <cstdio>
#include <cstdlib>
#include <filesystem>
#include <fstream>
#include <string>

#include "api.h"
#include "core/signature.h"

namespace {

int failures = 0;

#define EXPECT_TRUE(cond)                                                \
    do {                                                                 \
        if (!(cond)) {                                                   \
            std::fprintf(stderr, "%s:%d: expected true: %s\n", __FILE__, \
                         __LINE__, #cond);                               \
            ++failures;                                                  \
        }                                                                \
    } while (0)

void touch(const std::filesystem::path& p) {
    std::filesystem::create_directories(p.parent_path());
    std::ofstream(p) << "x";
}

void safe_join_stays_inside_root() {
    auto root = std::filesystem::temp_directory_path() / "core-paths-test";
    std::filesystem::remove_all(root);
    touch(root / "site" / "index.html");
    touch(root / "secret.txt");
    std::string base = (root / "site").string();

    EXPECT_TRUE(api::safe_join(base, "index.html") == (root / "site" / "index.html").string());
    EXPECT_TRUE(api::safe_join(base, "/index.html") == (root / "site" / "index.html").string());
    EXPECT_TRUE(api::safe_join(base, "../secret.txt").empty());          // traversal
    // Existence is checked by the caller (open): a missing name stays inside the root.
    EXPECT_TRUE(api::safe_join(base, "missing.html").rfind(base, 0) == 0);
    EXPECT_TRUE(api::safe_join("", "index.html").empty());              // no root
    EXPECT_TRUE(api::safe_join(base, "").empty());                      // the root itself

    std::filesystem::create_directory_symlink(root / "secret.txt", root / "site" / "link.txt");
    EXPECT_TRUE(api::safe_join(base, "link.txt").empty());             // symlink escape
    std::filesystem::remove_all(root);
}

void valid_domain_rules() {
    EXPECT_TRUE(api::valid_domain("shop.example.com"));
    EXPECT_TRUE(api::valid_domain("a-b.example.com"));
    EXPECT_TRUE(!api::valid_domain(""));
    EXPECT_TRUE(!api::valid_domain(".example.com"));
    EXPECT_TRUE(!api::valid_domain("-example.com"));
    EXPECT_TRUE(!api::valid_domain("a..b.com"));
    EXPECT_TRUE(!api::valid_domain("a/b.com"));
    EXPECT_TRUE(!api::valid_domain("a b.com"));
    EXPECT_TRUE(!api::valid_domain(std::string(101, 'a')));
}

void signature_round_trip() {
    std::string secret = "s3cret";
    std::string body = "payload";
    std::string sig = hmac_sha256_hex(secret, "1700000000." + body);
    EXPECT_TRUE(sig.size() == 64);
    EXPECT_TRUE(verify_signature(secret, "1700000000", body, sig));
    EXPECT_TRUE(!verify_signature(secret, "1700000001", body, sig));   // other timestamp
    EXPECT_TRUE(!verify_signature(secret, "1700000000", "tampered", sig));
    EXPECT_TRUE(!verify_signature("wrong", "1700000000", body, sig));
    EXPECT_TRUE(!verify_signature(secret, "1700000000", body, ""));
    EXPECT_TRUE(!verify_signature("", "1700000000", body, sig));
}

}  // namespace

int main() {
    safe_join_stays_inside_root();
    valid_domain_rules();
    signature_round_trip();
    if (failures == 0) {
        std::printf("test_core_paths_signature: all checks passed\n");
        return 0;
    }
    std::fprintf(stderr, "test_core_paths_signature: %d failure(s)\n", failures);
    return 1;
}
