// Unit tests for core/esign_provider.h (openspec: add-e-signature-providers, 3.1).
#include <cstdio>

#include "core/esign_provider.h"

namespace {
int failures = 0;
#define EXPECT_TRUE(cond)                                                              \
    do {                                                                               \
        if (!(cond)) {                                                                 \
            std::fprintf(stderr, "%s:%d: expected true: %s\n", __FILE__, __LINE__, #cond); \
            ++failures;                                                                \
        }                                                                              \
    } while (0)
using namespace core::esign_provider;
}  // namespace

int main() {
    EXPECT_TRUE(zapsign_state(json{{"status", "pending"}}) == "pending");
    EXPECT_TRUE(zapsign_state(json{{"status", "signed"}}) == "signed");
    EXPECT_TRUE(zapsign_state(json{{"status", "SIGNED"}}) == "signed");
    EXPECT_TRUE(zapsign_state(json{{"status", "refused"}}) == "refused");
    EXPECT_TRUE(zapsign_state(json{{"status", "canceled"}}) == "refused");
    EXPECT_TRUE(zapsign_state(json{{"status", "expired"}}) == "expired");
    EXPECT_TRUE(zapsign_state(json{{"status", "weird"}}) == "pending");     // unknown stays pending
    EXPECT_TRUE(zapsign_state(json::object()) == "pending");
    EXPECT_TRUE(zapsign_state(json{{"status", 7}}) == "pending");           // wrong type
    EXPECT_TRUE(zapsign_state(json{{"status", "pending"}, {"signers", json::array({json{{"status", "refused"}}})}}) == "refused");
    EXPECT_TRUE(zapsign_state(json{{"status", "pending"}, {"signers", json::array({json{{"status", "new"}}, 3})}}) == "pending");
    EXPECT_TRUE(zapsign_state(json{{"status", "signed"}, {"signers", json::array({json{{"status", "refused"}}})}}) == "signed");  // final stays
    EXPECT_TRUE(zapsign_webhook_document(json("{\"event_type\":\"doc_signed\",\"token\":\"abc\"}")) == "abc");
    EXPECT_TRUE(zapsign_webhook_document(json{{"token", "abc"}}) == "abc");
    EXPECT_TRUE(zapsign_webhook_document(json("{}")).empty());
    EXPECT_TRUE(zapsign_webhook_document(json("not json")).empty());
    EXPECT_TRUE(zapsign_webhook_document(json{{"token", 5}}).empty());
    EXPECT_TRUE(zapsign_webhook_document(json{{"token", std::string(201, 'x')}}).empty());
    EXPECT_TRUE(pct_encode("a/b c?") == "a%2Fb%20c%3F");
    EXPECT_TRUE(pct_encode("AZaz09-._~") == "AZaz09-._~");
    if (failures) { std::fprintf(stderr, "%d failure(s)\n", failures); return 1; }
    std::puts("ok");
    return 0;
}
