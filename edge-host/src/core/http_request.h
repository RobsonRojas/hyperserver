#pragma once

// Pure HTTP/1.x request parser: no sockets, no globals, so it can be unit tested
// in isolation (see tests/test_http_request.cpp).
//
// Compatibility rules (add-harden-edge-security-p0, spec "HTTP Request Parsing
// Compatibility"):
//   - header names are matched case-insensitively (stored lower case);
//   - CRLF and bare LF are both accepted as line terminators;
//   - optional whitespace around header values is trimmed;
//   - a header repeated with different values is combined with ", ", except
//     Content-Length (values must agree) and Host (first wins; a conflicting
//     Host is rejected);
//   - control characters in names or values and obs-fold continuation lines
//     are rejected.

#include <cctype>
#include <cstddef>
#include <cstdint>
#include <map>
#include <string>
#include <utility>
#include <vector>

namespace http {

struct Request {
    std::string method;
    std::string target;       // raw request target, query included
    std::string path;         // target without the query string
    std::string version;      // "HTTP/1.0" or "HTTP/1.1"
    std::map<std::string, std::string> headers;  // lower-case names
    std::string body;

    // Case-insensitive header lookup; returns "" when absent.
    std::string header(const std::string& lower_name) const {
        auto it = headers.find(lower_name);
        return it == headers.end() ? std::string() : it->second;
    }
};

enum class ParseStatus {
    Ok,          // a complete request was parsed into the output
    Incomplete,  // more bytes are needed (headers or body still arriving)
    Malformed,   // syntactically invalid: answer 400
    TooLarge,    // header block or declared body exceeds the limits: answer 413
};

namespace detail {

inline std::string trim(const std::string& s) {
    size_t b = 0;
    size_t e = s.size();
    while (b < e && (s[b] == ' ' || s[b] == '\t')) ++b;
    while (e > b && (s[e - 1] == ' ' || s[e - 1] == '\t')) --e;
    return s.substr(b, e - b);
}

inline std::string to_lower(std::string s) {
    for (char& c : s) c = static_cast<char>(std::tolower(static_cast<unsigned char>(c)));
    return s;
}

// RFC 9110 token characters, used for method and header names.
inline bool is_token(const std::string& s) {
    if (s.empty()) return false;
    for (char c : s) {
        unsigned char u = static_cast<unsigned char>(c);
        if (std::isalnum(u)) continue;
        if (std::string("!#$%&'*+-.^_`|~").find(c) != std::string::npos) continue;
        return false;
    }
    return true;
}

// Rejects bytes that must never appear in a field value (C0 controls except
// horizontal tab, and DEL).
inline bool has_control_chars(const std::string& s) {
    for (char c : s) {
        unsigned char u = static_cast<unsigned char>(c);
        if ((u < 0x20 && u != '\t') || u == 0x7f) return true;
    }
    return false;
}

// Finds the end of the header block. Returns the offset of the blank line and
// its length (4 for CRLF CRLF, 2 for LF LF). Mixed endings are handled by
// looking for whichever blank line comes first.
inline bool find_header_end(const std::string& buf, size_t& end, size_t& delim) {
    size_t crlf = buf.find("\r\n\r\n");
    size_t lf = buf.find("\n\n");
    if (crlf == std::string::npos && lf == std::string::npos) return false;
    if (crlf != std::string::npos && (lf == std::string::npos || crlf <= lf)) {
        end = crlf;
        delim = 4;
    } else {
        end = lf;
        delim = 2;
    }
    return true;
}

// Parses an unsigned decimal value. Returns false for empty input, non-digits
// or values that overflow size_t.
inline bool parse_decimal(const std::string& s, size_t& out) {
    if (s.empty() || s.size() > 19) return false;
    size_t v = 0;
    for (char c : s) {
        if (!std::isdigit(static_cast<unsigned char>(c))) return false;
        v = v * 10 + static_cast<size_t>(c - '0');
    }
    out = v;
    return true;
}

}  // namespace detail

// Parses `raw` (everything received so far). `max_header` bounds the header
// block and `max_body` bounds the declared body. On Ok, `out` holds the full
// request. On Incomplete, the caller should read more bytes and call again.
inline ParseStatus parse(const std::string& raw, Request& out, size_t max_header, size_t max_body) {
    size_t header_end = 0;
    size_t delim = 0;
    if (!detail::find_header_end(raw, header_end, delim)) {
        return raw.size() > max_header ? ParseStatus::TooLarge : ParseStatus::Incomplete;
    }
    if (header_end > max_header) return ParseStatus::TooLarge;

    // Split the header block into lines, accepting CRLF or LF terminators.
    std::string block = raw.substr(0, header_end);
    std::vector<std::string> lines;
    size_t start = 0;
    while (start <= block.size()) {
        size_t nl = block.find('\n', start);
        std::string line = block.substr(start, nl == std::string::npos ? std::string::npos : nl - start);
        if (!line.empty() && line.back() == '\r') line.pop_back();
        lines.push_back(line);
        if (nl == std::string::npos) break;
        start = nl + 1;
    }
    if (lines.empty() || lines.front().empty()) return ParseStatus::Malformed;

    // Request line: METHOD SP target SP HTTP-version, single spaces.
    const std::string& request_line = lines.front();
    size_t sp1 = request_line.find(' ');
    size_t sp2 = sp1 == std::string::npos ? std::string::npos : request_line.find(' ', sp1 + 1);
    if (sp1 == std::string::npos || sp2 == std::string::npos) return ParseStatus::Malformed;
    std::string method = request_line.substr(0, sp1);
    std::string target = request_line.substr(sp1 + 1, sp2 - sp1 - 1);
    std::string version = request_line.substr(sp2 + 1);
    if (!detail::is_token(method)) return ParseStatus::Malformed;
    if (target.empty() || target[0] != '/' || detail::has_control_chars(target)) return ParseStatus::Malformed;
    if (target.find(' ') != std::string::npos) return ParseStatus::Malformed;
    if (version != "HTTP/1.0" && version != "HTTP/1.1") return ParseStatus::Malformed;

    std::map<std::string, std::string> headers;
    for (size_t i = 1; i < lines.size(); ++i) {
        const std::string& line = lines[i];
        if (line.empty()) continue;  // only reachable with a stray blank line inside the block
        // obs-fold (continuation line) is ambiguous; reject it.
        if (line[0] == ' ' || line[0] == '\t') return ParseStatus::Malformed;
        size_t colon = line.find(':');
        if (colon == std::string::npos) return ParseStatus::Malformed;
        std::string name = line.substr(0, colon);
        if (!detail::is_token(name)) return ParseStatus::Malformed;
        std::string value = detail::trim(line.substr(colon + 1));
        if (detail::has_control_chars(value)) return ParseStatus::Malformed;

        std::string key = detail::to_lower(name);
        auto existing = headers.find(key);
        if (existing == headers.end()) {
            headers.emplace(key, value);
        } else if (key == "host") {
            // First Host wins; a conflicting one is an attack or a broken client.
            if (existing->second != value) return ParseStatus::Malformed;
        } else if (key == "content-length") {
            if (existing->second != value) return ParseStatus::Malformed;
        } else {
            existing->second += ", " + value;
        }
    }

    // Body length from Content-Length. Without it, whatever arrived after the
    // headers is the body, as the edge host has always treated it.
    size_t body_start = header_end + delim;
    size_t body_have = raw.size() > body_start ? raw.size() - body_start : 0;
    size_t content_length = body_have;
    auto cl = headers.find("content-length");
    if (cl != headers.end()) {
        if (!detail::parse_decimal(cl->second, content_length)) return ParseStatus::Malformed;
        if (content_length > max_body) return ParseStatus::TooLarge;
        if (body_have < content_length) return ParseStatus::Incomplete;
    } else if (body_have > max_body) {
        return ParseStatus::TooLarge;
    }

    out.method = method;
    out.target = target;
    out.version = version;
    size_t q = target.find('?');
    out.path = q == std::string::npos ? target : target.substr(0, q);
    out.headers = std::move(headers);
    out.body = raw.substr(body_start, content_length);
    return ParseStatus::Ok;
}

}  // namespace http
