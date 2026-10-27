// Unit tests for the site-import fetch rules (openspec: add-site-migration-import, 5.1): URL shape,
// address classes, and chunked framing. Network behaviour is covered by tests/test_site_import.py.
// Build and run from edge-host/ with ctest, or:
//   g++ -std=c++23 -Wall -Wextra -I src -o <scratch>/test_import_fetch tests/test_import_fetch.cpp -lssl -lcrypto

#include <arpa/inet.h>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <string>

#include "import_fetch.h"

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

#define EXPECT_FALSE(cond) EXPECT_TRUE(!(cond))

bool url_ok(const std::string& url) {
    import_fetch::Target t;
    std::string why;
    return import_fetch::parse_url(url, t, why);
}

bool v4_blocked(const char* text) {
    in_addr a{};
    inet_pton(AF_INET, text, &a);
    return import_fetch::blocked_v4(ntohl(a.s_addr));
}

bool v6_blocked(const char* text) {
    in6_addr a{};
    inet_pton(AF_INET6, text, &a);
    return import_fetch::blocked_v6(a.s6_addr);
}

void test_url_shape() {
    EXPECT_TRUE(url_ok("https://exemplo.com.br/"));
    EXPECT_TRUE(url_ok("http://exemplo.com"));
    EXPECT_TRUE(url_ok("HTTPS://Exemplo.com/sobre.html"));
    EXPECT_TRUE(url_ok("http://exemplo.com:80/x"));
    EXPECT_FALSE(url_ok("ftp://exemplo.com/"));
    EXPECT_FALSE(url_ok("file:///etc/passwd"));
    EXPECT_FALSE(url_ok("exemplo.com"));
    EXPECT_FALSE(url_ok("https://user:senha@exemplo.com/"));
    EXPECT_FALSE(url_ok("http://exemplo.com:8080/"));
    EXPECT_FALSE(url_ok("http://exemplo.com:22/"));
    EXPECT_FALSE(url_ok("http://exemplo.com/../etc"));
    EXPECT_FALSE(url_ok("http://exe mplo.com/"));
    EXPECT_FALSE(url_ok(""));
    EXPECT_FALSE(url_ok("http://" + std::string(3000, 'a') + ".com/"));
}

void test_parse_defaults_and_fragment() {
    import_fetch::Target t;
    std::string why;
    EXPECT_TRUE(import_fetch::parse_url("https://exemplo.com", t, why));
    EXPECT_TRUE(t.port == 443 && t.path == "/");
    EXPECT_TRUE(import_fetch::parse_url("http://exemplo.com/a.html#topo", t, why));
    EXPECT_TRUE(t.path == "/a.html" && t.port == 80);
}

void test_v4_ranges() {
    EXPECT_TRUE(v4_blocked("127.0.0.1"));
    EXPECT_TRUE(v4_blocked("10.1.2.3"));
    EXPECT_TRUE(v4_blocked("172.16.0.1"));
    EXPECT_TRUE(v4_blocked("172.31.255.255"));
    EXPECT_FALSE(v4_blocked("172.32.0.1"));
    EXPECT_TRUE(v4_blocked("192.168.1.1"));
    EXPECT_TRUE(v4_blocked("169.254.169.254"));
    EXPECT_TRUE(v4_blocked("100.64.0.1"));
    EXPECT_TRUE(v4_blocked("0.0.0.0"));
    EXPECT_TRUE(v4_blocked("224.0.0.1"));
    EXPECT_TRUE(v4_blocked("255.255.255.255"));
    EXPECT_FALSE(v4_blocked("8.8.8.8"));
    EXPECT_FALSE(v4_blocked("1.1.1.1"));
    EXPECT_FALSE(v4_blocked("200.1.2.3"));
}

void test_v6_ranges() {
    EXPECT_TRUE(v6_blocked("::1"));
    EXPECT_TRUE(v6_blocked("::"));
    EXPECT_TRUE(v6_blocked("fc00::1"));
    EXPECT_TRUE(v6_blocked("fd12:3456::1"));
    EXPECT_TRUE(v6_blocked("fe80::1"));
    EXPECT_TRUE(v6_blocked("ff02::1"));
    EXPECT_TRUE(v6_blocked("::ffff:10.0.0.5"));    // v4-mapped private
    EXPECT_TRUE(v6_blocked("::ffff:127.0.0.1"));
    EXPECT_FALSE(v6_blocked("::ffff:8.8.8.8"));    // v4-mapped public
    EXPECT_FALSE(v6_blocked("2001:4860:4860::8888"));
}

void test_chunked_decoding() {
    std::string out;
    EXPECT_TRUE(import_fetch::dechunk("5\r\nhello\r\n6\r\n world\r\n0\r\n\r\n", out));
    EXPECT_TRUE(out == "hello world");
    out.clear();
    EXPECT_FALSE(import_fetch::dechunk("5\r\nhel", out));      // truncated
    out.clear();
    out.clear();
    EXPECT_FALSE(import_fetch::dechunk("ff\r\nabc\r\n0\r\n\r\n", out));  // declares more bytes than follow
}

void test_header_lookup() {
    std::string head = "HTTP/1.1 200 OK\r\nContent-Type: text/html; charset=utf-8\r\nLocation: /x\r\n";
    EXPECT_TRUE(import_fetch::header_value(head, "content-type") == "text/html; charset=utf-8");
    EXPECT_TRUE(import_fetch::header_value(head, "location") == "/x");
    EXPECT_TRUE(import_fetch::header_value(head, "set-cookie").empty());
}

void test_loopback_needs_dev_flags() {
    sockaddr_in loopback{};
    loopback.sin_family = AF_INET;
    loopback.sin_addr.s_addr = htonl(0x7F000001);
    unsetenv("IMPORT_ALLOW_LOOPBACK");
    unsetenv("EDGE_DEV_MODE");
    EXPECT_TRUE(import_fetch::address_blocked(reinterpret_cast<sockaddr*>(&loopback)));
    setenv("EDGE_DEV_MODE", "1", 1);
    EXPECT_TRUE(import_fetch::address_blocked(reinterpret_cast<sockaddr*>(&loopback)));  // still needs the second flag
    setenv("IMPORT_ALLOW_LOOPBACK", "1", 1);
    EXPECT_FALSE(import_fetch::address_blocked(reinterpret_cast<sockaddr*>(&loopback)));
    setenv("EDGE_DEV_MODE", "0", 1);
    EXPECT_TRUE(import_fetch::address_blocked(reinterpret_cast<sockaddr*>(&loopback)));
    unsetenv("IMPORT_ALLOW_LOOPBACK");
    unsetenv("EDGE_DEV_MODE");
}

}  // namespace

int main() {
    test_url_shape();
    test_parse_defaults_and_fragment();
    test_v4_ranges();
    test_v6_ranges();
    test_chunked_decoding();
    test_header_lookup();
    test_loopback_needs_dev_flags();
    if (failures) {
        std::fprintf(stderr, "%d failure(s)\n", failures);
        return 1;
    }
    std::printf("test_import_fetch: all checks passed\n");
    return 0;
}
