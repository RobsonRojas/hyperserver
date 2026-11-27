// Unit tests for core/base64.h (openspec: add-e-signature-providers, 2.2 and 2.4).
#include <cstdio>
#include <string>

#include "core/base64.h"

namespace {
int failures = 0;
#define EXPECT_TRUE(cond)                                                              \
    do {                                                                               \
        if (!(cond)) {                                                                 \
            std::fprintf(stderr, "%s:%d: expected true: %s\n", __FILE__, __LINE__, #cond); \
            ++failures;                                                                \
        }                                                                              \
    } while (0)
}  // namespace

int main() {
    using namespace core::base64;
    std::string out;
    for (const char* s : {"", "f", "fo", "foo", "foob", "fooba", "foobar"}) {
        EXPECT_TRUE(decode(encode(s), out) && out == s);
    }
    EXPECT_TRUE(encode("foobar") == "Zm9vYmFy" && encode("fo") == "Zm8=");
    EXPECT_TRUE(decode("JVBERi0=", out) && out == "%PDF-");
    std::string bin("\0\xff\x80\x01", 4);
    EXPECT_TRUE(decode(encode(bin), out) && out == bin);
    EXPECT_TRUE(!decode("Zm9", out) && out.empty());        // bad length
    EXPECT_TRUE(!decode("Zm9v\n", out));                      // whitespace
    EXPECT_TRUE(!decode("Zm=v", out));                        // padding in the middle
    EXPECT_TRUE(!decode("Zm9=Zm9v", out));                    // padding before the end
    EXPECT_TRUE(!decode("Zm$v", out));                        // bad character
    if (failures) { std::fprintf(stderr, "%d failure(s)\n", failures); return 1; }
    std::puts("ok");
    return 0;
}
