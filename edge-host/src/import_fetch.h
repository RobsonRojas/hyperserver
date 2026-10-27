#pragma once

// Outbound fetch for site import (openspec: add-site-migration-import, groups 1 and 5.1).
//
// The edge fetches a page the user named, so every step is a safety check: http or https only,
// ports 80 and 443 only, no credentials in the URL, every resolved address checked before a
// connection, redirects followed one hop at a time with the same checks, a 2 MB body cap, a 10 s
// total limit, no cookies and no Authorization header. The socket connects to the address that
// passed the check (no second lookup), so DNS rebinding between check and connect does not help.
//
// Loopback is refused unless EDGE_DEV_MODE=1 and IMPORT_ALLOW_LOOPBACK=1 are both set. The test
// suite uses that to reach a local stub; production never sets it.

#include <arpa/inet.h>
#include <netdb.h>
#include <netinet/in.h>
#include <openssl/ssl.h>
#include <poll.h>
#include <sys/socket.h>
#include <unistd.h>

#include <cctype>
#include <chrono>
#include <cstdint>
#include <cstdlib>
#include <cstring>
#include <string>

namespace import_fetch {

constexpr size_t kMaxBody = 2 * 1024 * 1024;
constexpr size_t kMaxHeaders = 64 * 1024;
constexpr int kTotalSeconds = 10;
constexpr int kMaxRedirects = 3;
constexpr size_t kMaxUrl = 2048;

struct Target {
    std::string scheme;  // "http" or "https"
    std::string host;    // lower case
    int port = 80;
    std::string path = "/";
};

struct Result {
    int code = 0;            // 0 on success; otherwise the HTTP status to answer the user with
    std::string error;       // plain-language reason, shown to the user
    std::string body;
    std::string final_url;
};

inline bool loopback_allowed() {
    const char* dev = std::getenv("EDGE_DEV_MODE");
    const char* allow = std::getenv("IMPORT_ALLOW_LOOPBACK");
    return dev && allow && std::string(dev) == "1" && std::string(allow) == "1";
}

// Host names: letters, digits, dots and hyphens; IP literals are allowed and checked like any address.
inline bool valid_host(const std::string& host) {
    if (host.empty() || host.size() > 253) return false;
    for (char c : host) {
        bool ok = std::isalnum(static_cast<unsigned char>(c)) || c == '.' || c == '-' || c == ':' || c == '[' || c == ']';
        if (!ok) return false;
    }
    return host.front() != '.' && host.back() != '.';
}

// Parses an absolute http(s) URL. Returns false with a reason for anything else.
inline bool parse_url(const std::string& url, Target& t, std::string& error) {
    if (url.empty() || url.size() > kMaxUrl) { error = "o endereço é obrigatório e deve ter até 2048 caracteres"; return false; }
    size_t sep = url.find("://");
    if (sep == std::string::npos) { error = "informe o endereço completo, começando com http:// ou https://"; return false; }
    std::string scheme = url.substr(0, sep);
    for (auto& c : scheme) c = static_cast<char>(std::tolower(static_cast<unsigned char>(c)));
    if (scheme != "http" && scheme != "https") { error = "só são aceitos endereços http ou https"; return false; }
    std::string rest = url.substr(sep + 3);
    size_t slash = rest.find('/');
    std::string authority = slash == std::string::npos ? rest : rest.substr(0, slash);
    std::string path = slash == std::string::npos ? "/" : rest.substr(slash);
    if (authority.find('@') != std::string::npos) { error = "endereços com usuário e senha não são aceitos"; return false; }
    if (path.find('#') != std::string::npos) path = path.substr(0, path.find('#'));
    if (path.find("..") != std::string::npos || path.find('\\') != std::string::npos) {
        error = "o caminho do endereço não é válido";
        return false;
    }
    std::string host = authority;
    int port = scheme == "https" ? 443 : 80;
    size_t colon = authority.rfind(':');
    if (colon != std::string::npos && authority.find(']') == std::string::npos) {
        host = authority.substr(0, colon);
        std::string port_text = authority.substr(colon + 1);
        if (port_text.empty() || port_text.size() > 5) { error = "porta inválida"; return false; }
        for (char c : port_text) if (!std::isdigit(static_cast<unsigned char>(c))) { error = "porta inválida"; return false; }
        port = std::atoi(port_text.c_str());
        // Other ports exist only for the dev stub in the test suite (see loopback_allowed).
        if (port != 80 && port != 443 && !loopback_allowed()) { error = "só são aceitas as portas 80 e 443"; return false; }
        if (port <= 0 || port > 65535) { error = "porta inválida"; return false; }
    }
    for (auto& c : host) c = static_cast<char>(std::tolower(static_cast<unsigned char>(c)));
    if (!valid_host(host)) { error = "o nome do site não é válido"; return false; }
    t.scheme = scheme;
    t.host = host;
    t.port = port;
    t.path = path;
    return true;
}

// IPv4 in host byte order. Covers loopback, private, link-local (including the cloud metadata
// address), carrier-grade NAT, benchmark, documentation, multicast and reserved ranges.
inline bool blocked_v4(uint32_t ip) {
    auto in = [&](uint32_t base, int bits) {
        uint32_t mask = bits == 0 ? 0 : (0xFFFFFFFFu << (32 - bits));
        return (ip & mask) == (base & mask);
    };
    return in(0x00000000, 8) ||    // 0.0.0.0/8 "this network"
           in(0x0A000000, 8) ||    // 10.0.0.0/8
           in(0x64400000, 10) ||   // 100.64.0.0/10 carrier-grade NAT
           in(0x7F000000, 8) ||    // 127.0.0.0/8 loopback
           in(0xA9FE0000, 16) ||   // 169.254.0.0/16 link-local, metadata 169.254.169.254
           in(0xAC100000, 12) ||   // 172.16.0.0/12
           in(0xC0000000, 24) ||   // 192.0.0.0/24
           in(0xC0000200, 24) ||   // 192.0.2.0/24 documentation
           in(0xC0A80000, 16) ||   // 192.168.0.0/16
           in(0xC6120000, 15) ||   // 198.18.0.0/15 benchmarking
           in(0xC6336400, 24) ||   // 198.51.100.0/24 documentation
           in(0xCB007100, 24) ||   // 203.0.113.0/24 documentation
           in(0xE0000000, 4) ||    // 224.0.0.0/4 multicast
           in(0xF0000000, 4);      // 240.0.0.0/4 reserved, includes 255.255.255.255
}

inline bool blocked_v6(const unsigned char b[16]) {
    static const unsigned char zero[16] = {0};
    static const unsigned char loopback[16] = {0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 1};
    if (std::memcmp(b, zero, 16) == 0 || std::memcmp(b, loopback, 16) == 0) return true;
    bool v4_mapped = true;
    for (int i = 0; i < 10; ++i) if (b[i] != 0) { v4_mapped = false; break; }
    if (v4_mapped && b[10] == 0xFF && b[11] == 0xFF) {
        uint32_t v4 = (uint32_t(b[12]) << 24) | (uint32_t(b[13]) << 16) | (uint32_t(b[14]) << 8) | uint32_t(b[15]);
        return blocked_v4(v4);
    }
    if ((b[0] & 0xFE) == 0xFC) return true;               // fc00::/7 unique local
    if (b[0] == 0xFE && (b[1] & 0xC0) == 0x80) return true; // fe80::/10 link-local
    if (b[0] == 0xFF) return true;                        // ff00::/8 multicast
    return false;
}

inline bool is_loopback(const sockaddr* sa) {
    if (sa->sa_family == AF_INET) {
        return (ntohl(reinterpret_cast<const sockaddr_in*>(sa)->sin_addr.s_addr) >> 24) == 127;
    }
    if (sa->sa_family == AF_INET6) {
        const unsigned char* b = reinterpret_cast<const sockaddr_in6*>(sa)->sin6_addr.s6_addr;
        static const unsigned char loopback[16] = {0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 1};
        return std::memcmp(b, loopback, 16) == 0;
    }
    return false;
}

// True when a connection to this address must not be made.
inline bool address_blocked(const sockaddr* sa) {
    if (sa->sa_family == AF_INET) {
        if (is_loopback(sa) && loopback_allowed()) return false;
        return blocked_v4(ntohl(reinterpret_cast<const sockaddr_in*>(sa)->sin_addr.s_addr));
    }
    if (sa->sa_family == AF_INET6) {
        if (is_loopback(sa) && loopback_allowed()) return false;
        return blocked_v6(reinterpret_cast<const sockaddr_in6*>(sa)->sin6_addr.s6_addr);
    }
    return true;  // unknown families are refused
}

// Resolves the host once and returns the first address that passed the check, as a copy.
inline bool resolve_checked(const std::string& host, int port, sockaddr_storage& out, socklen_t& out_len) {
    addrinfo hints{};
    hints.ai_family = AF_UNSPEC;
    hints.ai_socktype = SOCK_STREAM;
    addrinfo* list = nullptr;
    std::string port_text = std::to_string(port);
    if (getaddrinfo(host.c_str(), port_text.c_str(), &hints, &list) != 0 || !list) return false;
    bool found = false;
    for (addrinfo* ai = list; ai; ai = ai->ai_next) {
        if (address_blocked(ai->ai_addr)) continue;
        std::memcpy(&out, ai->ai_addr, ai->ai_addrlen);
        out_len = ai->ai_addrlen;
        found = true;
        break;
    }
    freeaddrinfo(list);
    return found;
}

inline long long remaining_ms(const std::chrono::steady_clock::time_point& deadline) {
    return std::chrono::duration_cast<std::chrono::milliseconds>(deadline - std::chrono::steady_clock::now()).count();
}

// Reads until the server closes or the deadline passes. Returns false on timeout or read error.
template <class ReadFn>
inline bool read_all(ReadFn&& read_some, std::string& raw, const std::chrono::steady_clock::time_point& deadline) {
    char buf[8192];
    while (true) {
        if (remaining_ms(deadline) <= 0) return false;
        long n = read_some(buf, sizeof(buf));
        if (n == 0) return true;
        if (n < 0) return false;
        raw.append(buf, static_cast<size_t>(n));
        if (raw.size() > kMaxBody + kMaxHeaders) return true;  // caller reports "too large"
    }
}

// Decodes a chunked body. Returns false on malformed framing.
inline bool dechunk(const std::string& in, std::string& out) {
    size_t pos = 0;
    while (true) {
        size_t eol = in.find("\r\n", pos);
        if (eol == std::string::npos) return false;
        size_t size = std::strtoul(in.substr(pos, eol - pos).c_str(), nullptr, 16);
        pos = eol + 2;
        if (size == 0) return true;
        if (pos + size > in.size() || out.size() + size > kMaxBody) return false;
        out.append(in, pos, size);
        pos += size + 2;
    }
}

inline std::string lower(std::string s) {
    for (auto& c : s) c = static_cast<char>(std::tolower(static_cast<unsigned char>(c)));
    return s;
}

// Header value by lower-case name from the header block (no folded lines in what we accept).
inline std::string header_value(const std::string& head, const std::string& name) {
    size_t pos = 0;
    while (pos < head.size()) {
        size_t eol = head.find("\r\n", pos);
        if (eol == std::string::npos) eol = head.size();
        std::string line = head.substr(pos, eol - pos);
        size_t colon = line.find(':');
        if (colon != std::string::npos && lower(line.substr(0, colon)) == name) {
            std::string value = line.substr(colon + 1);
            size_t start = value.find_first_not_of(" \t");
            return start == std::string::npos ? "" : value.substr(start);
        }
        pos = eol + 2;
    }
    return "";
}

// Fetches one page. Each redirect is parsed and checked again before any connection is made.
inline Result fetch_page(const std::string& url) {
    Result result;
    auto deadline = std::chrono::steady_clock::now() + std::chrono::seconds(kTotalSeconds);
    std::string current = url;
    for (int hop = 0; hop <= kMaxRedirects; ++hop) {
        Target t;
        std::string why;
        if (!parse_url(current, t, why)) { result.code = 400; result.error = why; return result; }

        sockaddr_storage addr{};
        socklen_t addr_len = 0;
        if (!resolve_checked(t.host, t.port, addr, addr_len)) {
            result.code = 400;
            result.error = "não foi possível usar este endereço: ele não resolve para um servidor público";
            return result;
        }

        int fd = socket(addr.ss_family, SOCK_STREAM, 0);
        if (fd < 0) { result.code = 500; result.error = "não foi possível abrir a conexão"; return result; }
        long long left = remaining_ms(deadline);
        timeval tv{};
        tv.tv_sec = left / 1000;
        tv.tv_usec = (left % 1000) * 1000;
        setsockopt(fd, SOL_SOCKET, SO_SNDTIMEO, &tv, sizeof(tv));
        setsockopt(fd, SOL_SOCKET, SO_RCVTIMEO, &tv, sizeof(tv));
        if (connect(fd, reinterpret_cast<sockaddr*>(&addr), addr_len) != 0) {
            close(fd);
            result.code = 504;
            result.error = "o site não respondeu a tempo";
            return result;
        }

        std::string raw;
        bool ok = false;
        if (t.scheme == "https") {
            SSL_CTX* ctx = SSL_CTX_new(TLS_client_method());
            SSL* ssl = ctx ? SSL_new(ctx) : nullptr;
            bool handshake = false;
            if (ssl) {
                SSL_CTX_set_default_verify_paths(ctx);
                SSL_CTX_set_verify(ctx, SSL_VERIFY_PEER, nullptr);
                SSL_set_tlsext_host_name(ssl, t.host.c_str());
                SSL_set1_host(ssl, t.host.c_str());
                SSL_set_fd(ssl, fd);
                handshake = SSL_connect(ssl) == 1;
            }
            if (!handshake) {
                if (ssl) SSL_free(ssl);
                if (ctx) SSL_CTX_free(ctx);
                close(fd);
                result.code = 422;
                result.error = "não foi possível verificar o certificado HTTPS do site";
                return result;
            }
            std::string request = "GET " + t.path + " HTTP/1.1\r\nHost: " + t.host +
                                  "\r\nUser-Agent: SuperServerImport/1.0\r\nAccept: text/html\r\n"
                                  "Accept-Encoding: identity\r\nConnection: close\r\n\r\n";
            SSL_write(ssl, request.data(), static_cast<int>(request.size()));
            ok = read_all([&](char* buf, size_t n) -> long {
                     int got = SSL_read(ssl, buf, static_cast<int>(n));
                     return got > 0 ? got : 0;
                 }, raw, deadline);
            SSL_shutdown(ssl);
            SSL_free(ssl);
            SSL_CTX_free(ctx);
        } else {
            std::string request = "GET " + t.path + " HTTP/1.1\r\nHost: " + t.host +
                                  "\r\nUser-Agent: SuperServerImport/1.0\r\nAccept: text/html\r\n"
                                  "Accept-Encoding: identity\r\nConnection: close\r\n\r\n";
            send(fd, request.data(), request.size(), MSG_NOSIGNAL);
            ok = read_all([&](char* buf, size_t n) -> long {
                     ssize_t got = recv(fd, buf, n, 0);
                     return got < 0 ? -1 : static_cast<long>(got);
                 }, raw, deadline);
        }
        close(fd);

        if (!ok && raw.size() <= kMaxBody + kMaxHeaders) {
            result.code = 504;
            result.error = "o site não respondeu a tempo";
            return result;
        }
        if (raw.size() > kMaxBody + kMaxHeaders) {
            result.code = 413;
            result.error = "a página é grande demais para importar (limite de 2 MB)";
            return result;
        }
        size_t split = raw.find("\r\n\r\n");
        if (split == std::string::npos) {
            result.code = 422;
            result.error = "o site não devolveu uma resposta HTTP válida";
            return result;
        }
        std::string head = raw.substr(0, split);
        std::string payload = raw.substr(split + 4);
        int status = std::atoi(head.substr(head.find(' ') + 1, 3).c_str());

        if (status >= 300 && status < 400) {
            std::string location = header_value(head, "location");
            if (location.empty()) { result.code = 422; result.error = "redirecionamento sem destino"; return result; }
            if (location.rfind("//", 0) == 0) location = t.scheme + ":" + location;
            if (location[0] == '/') location = t.scheme + "://" + t.host + (t.port == 80 || t.port == 443 ? "" : ":" + std::to_string(t.port)) + location;
            if (location.find("://") == std::string::npos) { result.code = 422; result.error = "redirecionamento para um endereço não suportado"; return result; }
            current = location;
            continue;
        }
        if (status != 200) {
            result.code = 422;
            result.error = "o site respondeu com status " + std::to_string(status);
            return result;
        }
        std::string type = lower(header_value(head, "content-type"));
        if (type.find("text/html") == std::string::npos && type.find("application/xhtml") == std::string::npos) {
            result.code = 422;
            result.error = "o endereço não é uma página HTML";
            return result;
        }
        if (lower(header_value(head, "transfer-encoding")).find("chunked") != std::string::npos) {
            std::string decoded;
            if (!dechunk(payload, decoded)) { result.code = 422; result.error = "a resposta do site está malformada"; return result; }
            payload = decoded;
        }
        if (payload.size() > kMaxBody) {
            result.code = 413;
            result.error = "a página é grande demais para importar (limite de 2 MB)";
            return result;
        }
        result.code = 0;
        result.body = payload;
        result.final_url = current;
        return result;
    }
    result.code = 422;
    result.error = "o site redireciona demais";
    return result;
}

}  // namespace import_fetch
