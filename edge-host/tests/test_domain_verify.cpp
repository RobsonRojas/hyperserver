// Unit tests for the serving rule and configuration of domain verification.
// Build and run from edge-host/ (DNS itself is covered by the E2E suite):
//   g++ -std=c++23 -Wall -Wextra -I src -o <scratch>/test_domain_verify tests/test_domain_verify.cpp -lresolv

#include <cstdio>
#include <cstdlib>
#include <string>

#include "domain_verify.h"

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

constexpr long kNow = 1000000;
constexpr long kFuture = kNow + 3600;
constexpr long kPast = kNow - 3600;

void verified_is_always_served() {
    unsetenv("DOMAIN_VERIFICATION_ENFORCE");
    EXPECT_TRUE(domain_verify::servable("verified", 0, kNow));
    setenv("DOMAIN_VERIFICATION_ENFORCE", "true", 1);
    EXPECT_TRUE(domain_verify::servable("verified", 0, kNow));
    unsetenv("DOMAIN_VERIFICATION_ENFORCE");
}

void failed_is_never_served() {
    unsetenv("DOMAIN_VERIFICATION_ENFORCE");
    EXPECT_TRUE(!domain_verify::servable("failed", kFuture, kNow));
}

void new_pending_binding_is_never_served() {
    // grace_until 0 marks a binding created after verification existed.
    unsetenv("DOMAIN_VERIFICATION_ENFORCE");
    EXPECT_TRUE(!domain_verify::servable("pending", 0, kNow));
    setenv("DOMAIN_VERIFICATION_ENFORCE", "true", 1);
    EXPECT_TRUE(!domain_verify::servable("pending", 0, kNow));
    unsetenv("DOMAIN_VERIFICATION_ENFORCE");
}

void legacy_binding_follows_the_flag_and_grace() {
    // Flag off (default, rollback): legacy bindings keep being served.
    unsetenv("DOMAIN_VERIFICATION_ENFORCE");
    EXPECT_TRUE(domain_verify::servable("pending", kPast, kNow));
    // Flag on: served only until the grace deadline.
    setenv("DOMAIN_VERIFICATION_ENFORCE", "1", 1);
    EXPECT_TRUE(domain_verify::servable("pending", kFuture, kNow));
    EXPECT_TRUE(!domain_verify::servable("pending", kPast, kNow));
    unsetenv("DOMAIN_VERIFICATION_ENFORCE");
}

void grace_days_parse_with_default() {
    unsetenv("DOMAIN_VERIFICATION_GRACE_DAYS");
    EXPECT_TRUE(domain_verify::grace_seconds() == 7L * 24 * 60 * 60);
    setenv("DOMAIN_VERIFICATION_GRACE_DAYS", "3", 1);
    EXPECT_TRUE(domain_verify::grace_seconds() == 3L * 24 * 60 * 60);
    setenv("DOMAIN_VERIFICATION_GRACE_DAYS", "not-a-number", 1);
    EXPECT_TRUE(domain_verify::grace_seconds() == 7L * 24 * 60 * 60);
    unsetenv("DOMAIN_VERIFICATION_GRACE_DAYS");
}

void record_name_uses_the_dedicated_prefix() {
    EXPECT_TRUE(domain_verify::record_name("shop.example.com") == "_superserver.shop.example.com");
}

void www_alias_maps_to_the_apex() {
    EXPECT_TRUE(domain_verify::www_alias_apex("www.samarqand.org") == "samarqand.org");
    EXPECT_TRUE(domain_verify::www_alias_apex("samarqand.org").empty());
    EXPECT_TRUE(domain_verify::www_alias_apex("www.com").empty());
    EXPECT_TRUE(domain_verify::www_alias_apex("wwwx.example.com").empty());
}

}  // namespace

int main() {
    www_alias_maps_to_the_apex();
    verified_is_always_served();
    failed_is_never_served();
    new_pending_binding_is_never_served();
    legacy_binding_follows_the_flag_and_grace();
    grace_days_parse_with_default();
    record_name_uses_the_dedicated_prefix();
    if (failures == 0) {
        std::printf("test_domain_verify: all checks passed\n");
        return 0;
    }
    std::fprintf(stderr, "test_domain_verify: %d failure(s)\n", failures);
    return 1;
}
