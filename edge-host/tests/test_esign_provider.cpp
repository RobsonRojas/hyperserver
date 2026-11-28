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
    // Clicksign
    const std::string D = "11111111-2222-3333-4444-555555555555", E = "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee";
    EXPECT_TRUE(is_uuid(D) && is_uuid(E));
    EXPECT_TRUE(!is_uuid("") && !is_uuid("x") && !is_uuid(D + "0") && !is_uuid("1111111122223333444455555555555555"));
    EXPECT_TRUE(!is_uuid("1111111g-2222-3333-4444-555555555555") && !is_uuid("11111111_2222-3333-4444-555555555555"));
    EXPECT_TRUE(clicksign_pack(E, D) == D + "." + E);
    EXPECT_TRUE(clicksign_pack("bad", D).empty() && clicksign_pack(E, "bad").empty());
    std::string env, doc;
    EXPECT_TRUE(clicksign_unpack(D + "." + E, env, doc) && env == E && doc == D);
    EXPECT_TRUE(!clicksign_unpack(D + "-" + E, env, doc) && !clicksign_unpack("short", env, doc) && !clicksign_unpack(D + "." + D.substr(1) + "x", env, doc));
    EXPECT_TRUE(external_like("clicksign", D) == D + ".%");
    EXPECT_TRUE(external_like("clicksign", "50%_off").empty());   // not a uuid: exact match, never a wildcard
    EXPECT_TRUE(external_like("zapsign", D).empty());
    EXPECT_TRUE(clicksign_state(json{{"status", "running"}}, false) == "pending");
    EXPECT_TRUE(clicksign_state(json{{"status", "draft"}}, true) == "pending");
    EXPECT_TRUE(clicksign_state(json{{"status", "closed"}}, true) == "signed");
    EXPECT_TRUE(clicksign_state(json{{"status", "closed"}}, false) == "pending");  // closed at the deadline with no file
    EXPECT_TRUE(clicksign_state(json{{"status", "CLOSED"}}, true) == "signed");
    EXPECT_TRUE(clicksign_state(json{{"status", "canceled"}}, false) == "refused");
    EXPECT_TRUE(clicksign_state(json{{"status", "weird"}}, true) == "pending");
    EXPECT_TRUE(clicksign_state(json::object(), true) == "pending");
    EXPECT_TRUE(clicksign_webhook_document(json("{\"event\":{\"name\":\"document_closed\"},\"document\":{\"key\":\"" + D + "\"}}")) == D);
    EXPECT_TRUE(clicksign_webhook_document(json{{"document", json{{"key", D}}}}) == D);
    EXPECT_TRUE(clicksign_webhook_document(json{{"document", json{{"key", "not-a-uuid"}}}}).empty());
    EXPECT_TRUE(clicksign_webhook_document(json{{"document", "x"}}).empty());
    EXPECT_TRUE(clicksign_webhook_document(json("{}")).empty() && clicksign_webhook_document(json("nope")).empty());
    if (failures) { std::fprintf(stderr, "%d failure(s)\n", failures); return 1; }
    std::puts("ok");
    return 0;
}
