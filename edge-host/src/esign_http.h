#pragma once
// Outbound HTTP(S) for the signature providers (openspec: add-e-signature-providers). Built on the safety checks of
// import_fetch.h (address check before connecting, no second lookup, certificate verified) with what a provider call
// needs and an import does not: a method and body, an Authorization header, answers up to 20 MB, and no redirects.
// Errors never carry the request, the response body or a header, so a credential cannot reach a log through them.
#include <string>
#include <strings.h>
#include <utility>
#include <vector>

#include "import_fetch.h"

namespace esign_http {

constexpr size_t kMaxResponse = 20 * 1024 * 1024;
constexpr int kSeconds = 20;

struct Response {
    int status = 0;          // HTTP status; 0 when no answer was obtained
    std::string body;
    std::string error;       // set when status is 0
};

using Headers = std::vector<std::pair<std::string, std::string>>;

inline bool decode_chunked(const std::string& in, std::string& out) {
    size_t pos = 0;
    while (true) {
        size_t eol = in.find("\r\n", pos);
        if (eol == std::string::npos) return false;
        size_t size = std::strtoul(in.substr(pos, eol - pos).c_str(), nullptr, 16);
        pos = eol + 2;
        if (size == 0) return true;
        if (pos + size > in.size() || out.size() + size > kMaxResponse) return false;
        out.append(in, pos, size);
        pos += size + 2;
    }
}

// https only; plain http solely for the loopback stub of the test suite (see import_fetch::loopback_allowed).
inline Response request(const std::string& method, const std::string& url, const Headers& headers, const std::string& body) {
    Response r;
    import_fetch::Target t;
    std::string why;
    if (!import_fetch::parse_url(url, t, why)) { r.error = "invalid provider address"; return r; }
    if (t.scheme != "https" && !import_fetch::loopback_allowed()) { r.error = "provider address must be https"; return r; }
    auto deadline = std::chrono::steady_clock::now() + std::chrono::seconds(kSeconds);
    sockaddr_storage addr{};
    socklen_t addr_len = 0;
    if (!import_fetch::resolve_checked(t.host, t.port, addr, addr_len)) { r.error = "provider unreachable"; return r; }
    int fd = socket(addr.ss_family, SOCK_STREAM, 0);
    if (fd < 0) { r.error = "provider unreachable"; return r; }
    long long left = std::max<long long>(import_fetch::remaining_ms(deadline), 1);
    timeval tv{};
    tv.tv_sec = left / 1000;
    tv.tv_usec = (left % 1000) * 1000;
    setsockopt(fd, SOL_SOCKET, SO_SNDTIMEO, &tv, sizeof(tv));
    setsockopt(fd, SOL_SOCKET, SO_RCVTIMEO, &tv, sizeof(tv));
    if (connect(fd, reinterpret_cast<sockaddr*>(&addr), addr_len) != 0) { close(fd); r.error = "provider unreachable"; return r; }

    std::string head = method + " " + t.path + " HTTP/1.1\r\nHost: " + t.host +
                       ((t.scheme == "https" ? t.port != 443 : t.port != 80) ? ":" + std::to_string(t.port) : "") +
                       "\r\nUser-Agent: SuperServerEsign/1.0\r\nAccept-Encoding: identity\r\nConnection: close\r\n";
    bool has_accept = false;
    for (const auto& h : headers) has_accept = has_accept || strcasecmp(h.first.c_str(), "Accept") == 0;
    if (!has_accept) head += "Accept: application/json, */*\r\n";
    for (const auto& h : headers) {
        // Header names and values come from code, never from a visitor; refuse line breaks anyway.
        if (h.first.find_first_of("\r\n") != std::string::npos || h.second.find_first_of("\r\n") != std::string::npos) { close(fd); r.error = "invalid header"; return r; }
        head += h.first + ": " + h.second + "\r\n";
    }
    if (!body.empty() || method == "POST" || method == "PUT") head += "Content-Length: " + std::to_string(body.size()) + "\r\n";
    head += "\r\n";

    std::string raw;
    bool ok = false;
    SSL_CTX* ctx = nullptr;
    SSL* ssl = nullptr;
    if (t.scheme == "https") {
        ctx = SSL_CTX_new(TLS_client_method());
        ssl = ctx ? SSL_new(ctx) : nullptr;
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
            r.error = "provider certificate could not be verified";
            return r;
        }
    }
    auto write_all = [&](const std::string& data) {
        size_t off = 0;
        while (off < data.size()) {
            long n = ssl ? SSL_write(ssl, data.data() + off, static_cast<int>(std::min<size_t>(data.size() - off, 1 << 20)))
                         : static_cast<long>(send(fd, data.data() + off, data.size() - off, MSG_NOSIGNAL));
            if (n <= 0) return false;
            off += static_cast<size_t>(n);
        }
        return true;
    };
    bool sent = write_all(head) && write_all(body);
    if (sent) {
        char buf[16384];
        ok = true;
        while (true) {
            if (import_fetch::remaining_ms(deadline) <= 0) { ok = false; break; }
            long n = ssl ? SSL_read(ssl, buf, sizeof(buf)) : static_cast<long>(recv(fd, buf, sizeof(buf), 0));
            if (n == 0) break;
            if (n < 0) { ok = ssl ? SSL_get_error(ssl, static_cast<int>(n)) == SSL_ERROR_ZERO_RETURN : false; break; }
            raw.append(buf, static_cast<size_t>(n));
            if (raw.size() > kMaxResponse + import_fetch::kMaxHeaders) { ok = false; break; }
        }
    }
    if (ssl) { SSL_shutdown(ssl); SSL_free(ssl); SSL_CTX_free(ctx); }
    close(fd);
    if (!sent || (!ok && raw.empty())) { r.error = "provider unreachable"; return r; }
    if (raw.size() > kMaxResponse + import_fetch::kMaxHeaders) { r.error = "provider answer too large"; return r; }
    size_t split = raw.find("\r\n\r\n");
    if (split == std::string::npos || raw.compare(0, 5, "HTTP/") != 0) { r.error = "provider returned an invalid answer"; return r; }
    std::string rhead = raw.substr(0, split), payload = raw.substr(split + 4);
    size_t sp = rhead.find(' ');
    r.status = sp == std::string::npos ? 0 : std::atoi(rhead.substr(sp + 1, 3).c_str());
    if (r.status < 100) { r.status = 0; r.error = "provider returned an invalid answer"; return r; }
    if (import_fetch::lower(import_fetch::header_value(rhead, "transfer-encoding")).find("chunked") != std::string::npos) {
        std::string decoded;
        if (!decode_chunked(payload, decoded)) { r.status = 0; r.error = "provider returned an invalid answer"; return r; }
        payload = decoded;
    }
    if (payload.size() > kMaxResponse) { r.status = 0; r.error = "provider answer too large"; return r; }
    r.body = payload;
    return r;
}

}  // namespace esign_http
