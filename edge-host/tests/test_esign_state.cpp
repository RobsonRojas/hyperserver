// Unit tests for core/esign_state.h (openspec: add-e-signature-providers, 1.3).
#include <cstdio>

#include "core/esign_state.h"

namespace {
int failures = 0;
#define EXPECT_TRUE(cond)                                                              \
    do {                                                                               \
        if (!(cond)) {                                                                 \
            std::fprintf(stderr, "%s:%d: expected true: %s\n", __FILE__, __LINE__, #cond); \
            ++failures;                                                                \
        }                                                                              \
    } while (0)
using namespace core::esign;
}  // namespace

int main() {
    for (const char* p : {"zapsign", "clicksign", "d4sign", "autentique", "docusign", "govbr"}) EXPECT_TRUE(valid_provider(p));
    EXPECT_TRUE(!valid_provider("ZapSign"));
    EXPECT_TRUE(!valid_provider(""));
    EXPECT_TRUE(!valid_provider("other"));
    EXPECT_TRUE(valid_env("sandbox") && valid_env("production") && !valid_env("prod"));

    for (const char* to : {"signed", "refused", "expired", "error"}) EXPECT_TRUE(can_transition("pending", to));
    for (const char* from : {"signed", "refused", "expired", "error"}) {
        EXPECT_TRUE(final_state(from));
        EXPECT_TRUE(can_transition(from, from));
        EXPECT_TRUE(!can_transition(from, "pending"));
        EXPECT_TRUE(!can_transition(from, from == std::string("signed") ? "refused" : "signed"));
    }
    EXPECT_TRUE(can_transition("pending", "pending"));
    EXPECT_TRUE(!final_state("pending"));
    EXPECT_TRUE(!can_transition("pending", "bogus"));
    EXPECT_TRUE(!can_transition("bogus", "signed"));

    if (failures) { std::fprintf(stderr, "%d failure(s)\n", failures); return 1; }
    std::puts("ok");
    return 0;
}
