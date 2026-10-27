// Unit tests for the pure HTTP request parser (no sockets).
// Build and run from edge-host/:
//   g++ -std=c++23 -Wall -Wextra -o /tmp/... tests/test_http_request.cpp && ./test_http_request
// (or use the path given by your scratch directory for the binary).

#include <cstdio>
#include <cstdlib>
#include <string>

#include "../src/core/http_request.h"

namespace {

int failures = 0;

#define EXPECT_TRUE(cond)                                                     \
    do {                                                                      \
        if (!(cond)) {                                                        \
            std::fprintf(stderr, "%s:%d: expected true: %s\n", __FILE__,      \
                         __LINE__, #cond);                                    \
            ++failures;                                                       \
        }                                                                     \
    } while (0)

#define EXPECT_EQ(actual, expected)                                           \
    do {                                                                      \
        if (!((actual) == (expected))) {                                      \
            std::fprintf(stderr, "%s:%d: %s != %s\n", __FILE__, __LINE__,     \
                         #actual, #expected);                                 \
            ++failures;                                                       \
        }                                                                     \
    } while (0)

constexpr size_t kMaxHeader = 8192;
constexpr size_t kMaxBody = 1024;

http::ParseStatus run(const std::string& raw, http::Request& out) {
    return http::parse(raw, out, kMaxHeader, kMaxBody);
}

void compatible_requests() {
    http::Request r;
    // Lower-case header names route the same as canonical ones.
    EXPECT_EQ(run("GET /index.html HTTP/1.1\r\nhost: example.com\r\n\r\n", r),
              http::ParseStatus::Ok);
    EXPECT_EQ(r.header("host"), std::string("example.com"));
    EXPECT_EQ(r.method, std::string("GET"));
    EXPECT_EQ(r.path, std::string("/index.html"));

    // Bare LF terminators are accepted.
    EXPECT_EQ(run("GET / HTTP/1.1\nHost: a.test\n\n", r), http::ParseStatus::Ok);
    EXPECT_EQ(r.header("host"), std::string("a.test"));

    // Mixed CRLF and LF lines.
    EXPECT_EQ(run("GET / HTTP/1.1\r\nHost: a.test\nUser-Agent: curl\r\n\r\n", r),
              http::ParseStatus::Ok);
    EXPECT_EQ(r.header("user-agent"), std::string("curl"));

    // Whitespace around values is trimmed.
    EXPECT_EQ(run("GET / HTTP/1.1\r\nHost:   a.test \t\r\n\r\n", r), http::ParseStatus::Ok);
    EXPECT_EQ(r.header("host"), std::string("a.test"));

    // Query string is dropped from the path, kept in the target.
    EXPECT_EQ(run("GET /x?token=1 HTTP/1.1\r\nHost: a\r\n\r\n", r), http::ParseStatus::Ok);
    EXPECT_EQ(r.path, std::string("/x"));
    EXPECT_EQ(r.target, std::string("/x?token=1"));

    // Authorization scheme keeps its own header lookup.
    EXPECT_EQ(run("GET / HTTP/1.1\r\nauthorization: Bearer abc\r\n\r\n", r),
              http::ParseStatus::Ok);
    EXPECT_EQ(r.header("authorization"), std::string("Bearer abc"));

    // Body by Content-Length, even when the body arrives in the same read.
    EXPECT_EQ(run("POST /a HTTP/1.1\r\nContent-Length: 5\r\n\r\nhello", r),
              http::ParseStatus::Ok);
    EXPECT_EQ(r.body, std::string("hello"));

    // Duplicate identical Host is fine; first wins.
    EXPECT_EQ(run("GET / HTTP/1.1\r\nHost: a\r\nHost: a\r\n\r\n", r), http::ParseStatus::Ok);

    // Repeated ordinary header is combined with ", ".
    EXPECT_EQ(run("GET / HTTP/1.1\r\nAccept: a\r\nAccept: b\r\n\r\n", r), http::ParseStatus::Ok);
    EXPECT_EQ(r.header("accept"), std::string("a, b"));
}

void incomplete_requests() {
    http::Request r;
    EXPECT_EQ(run("GET / HTTP/1.1\r\nHost: a", r), http::ParseStatus::Incomplete);
    // Without Content-Length, bytes after the headers are the body (as before).
    EXPECT_EQ(run("GET / HTTP/1.1\r\nHost: a\r\n\r\nabc", r), http::ParseStatus::Ok);
    EXPECT_EQ(r.body, std::string("abc"));
    // Declared body not fully received yet.
    EXPECT_EQ(run("POST / HTTP/1.1\r\nContent-Length: 5\r\n\r\nab", r), http::ParseStatus::Incomplete);
    EXPECT_EQ(run("", r), http::ParseStatus::Incomplete);
}

void malformed_requests() {
    http::Request r;
    // Request line problems.
    EXPECT_EQ(run("GET HTTP/1.1\r\nHost: a\r\n\r\n", r), http::ParseStatus::Malformed);
    EXPECT_EQ(run("GET /x HTTP/2\r\nHost: a\r\n\r\n", r), http::ParseStatus::Malformed);
    EXPECT_EQ(run("GET x HTTP/1.1\r\nHost: a\r\n\r\n", r), http::ParseStatus::Malformed);
    EXPECT_EQ(run("G@T / HTTP/1.1\r\nHost: a\r\n\r\n", r), http::ParseStatus::Malformed);
    // Header line without a colon, or with a space before the colon.
    EXPECT_EQ(run("GET / HTTP/1.1\r\nHost a\r\n\r\n", r), http::ParseStatus::Malformed);
    EXPECT_EQ(run("GET / HTTP/1.1\r\nHost : a\r\n\r\n", r), http::ParseStatus::Malformed);
    // Obs-fold continuation line.
    EXPECT_EQ(run("GET / HTTP/1.1\r\nHost: a\r\n  continued\r\n\r\n", r),
              http::ParseStatus::Malformed);
    // Control character in a value.
    EXPECT_EQ(run(std::string("GET / HTTP/1.1\r\nHost: a\x01\r\n\r\n"), r),
              http::ParseStatus::Malformed);
    // Conflicting Host values.
    EXPECT_EQ(run("GET / HTTP/1.1\r\nHost: a\r\nHost: b\r\n\r\n", r), http::ParseStatus::Malformed);
    // Content-Length must be digits and agree when repeated.
    EXPECT_EQ(run("POST / HTTP/1.1\r\nContent-Length: 1x\r\n\r\nh", r), http::ParseStatus::Malformed);
    EXPECT_EQ(run("POST / HTTP/1.1\r\nContent-Length: 1\r\nContent-Length: 2\r\n\r\nhh", r),
              http::ParseStatus::Malformed);
}

void size_limits() {
    http::Request r;
    std::string big_headers = "GET / HTTP/1.1\r\n" + std::string(kMaxHeader, 'a');
    EXPECT_EQ(run(big_headers, r), http::ParseStatus::TooLarge);

    EXPECT_EQ(run("POST / HTTP/1.1\r\nContent-Length: 999999\r\n\r\n", r),
              http::ParseStatus::TooLarge);
    EXPECT_EQ(run("POST / HTTP/1.1\r\n\r\n" + std::string(kMaxBody + 1, 'x'), r),
              http::ParseStatus::TooLarge);
}

}  // namespace

int main() {
    compatible_requests();
    incomplete_requests();
    malformed_requests();
    size_limits();
    if (failures == 0) {
        std::printf("test_http_request: all checks passed\n");
        return 0;
    }
    std::fprintf(stderr, "test_http_request: %d failure(s)\n", failures);
    return 1;
}
