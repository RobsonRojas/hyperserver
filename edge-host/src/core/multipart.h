#pragma once

// Minimal multipart/form-data parser and file type detection (openspec: add-two-screen-intake-template, 2.1 and 2.3).
//
// Works on a body that is already fully in memory (the HTTP layer bounds it first). No heap tricks and no I/O:
// the input is never trusted, every offset is checked, and every limit is explicit.
//   - parse():   splits the body into parts; a part with a filename is a file, otherwise a text field.
//   - detect():  decides the file type from its first bytes. The type the client declares is never used.

#include <cstddef>
#include <cstdint>
#include <string>
#include <vector>

namespace core {
namespace multipart {

struct Part {
    std::string name;
    std::string filename;      // empty for text fields
    bool is_file = false;      // true when the part carries a filename (even an empty one)
    std::string data;
};

enum class Status { Ok, NotMultipart, BadBoundary, Malformed, TooManyParts, PartTooLarge };

constexpr size_t kMaxPartHeaderBytes = 4096;
constexpr size_t kMaxNameBytes = 200;

inline std::string lower(std::string s) {
    for (char& c : s) if (c >= 'A' && c <= 'Z') c = static_cast<char>(c - 'A' + 'a');
    return s;
}

// Extracts and validates the boundary from a Content-Type value. Empty when the type is not multipart/form-data or the
// boundary is not acceptable (RFC 2046: 1 to 70 characters from a restricted set).
inline std::string boundary_of(const std::string& content_type) {
    size_t semi = content_type.find(';');
    std::string type = lower(content_type.substr(0, semi));
    while (!type.empty() && (type.back() == ' ' || type.back() == '\t')) type.pop_back();
    while (!type.empty() && (type.front() == ' ' || type.front() == '\t')) type.erase(type.begin());
    if (type != "multipart/form-data" || semi == std::string::npos) return "";
    std::string rest = content_type.substr(semi + 1);
    size_t pos = 0;
    while (pos < rest.size()) {
        while (pos < rest.size() && (rest[pos] == ' ' || rest[pos] == '\t' || rest[pos] == ';')) ++pos;
        size_t eq = rest.find('=', pos);
        if (eq == std::string::npos) return "";
        std::string key = lower(rest.substr(pos, eq - pos));
        pos = eq + 1;
        std::string value;
        if (pos < rest.size() && rest[pos] == '"') {
            size_t end = rest.find('"', pos + 1);
            if (end == std::string::npos) return "";
            value = rest.substr(pos + 1, end - pos - 1);
            pos = end + 1;
        } else {
            size_t end = rest.find(';', pos);
            value = rest.substr(pos, end == std::string::npos ? std::string::npos : end - pos);
            while (!value.empty() && (value.back() == ' ' || value.back() == '\t')) value.pop_back();
            pos = end == std::string::npos ? rest.size() : end;
        }
        if (key != "boundary") continue;
        if (value.empty() || value.size() > 70) return "";
        for (char c : value) {
            bool ok = (c >= '0' && c <= '9') || (c >= 'a' && c <= 'z') || (c >= 'A' && c <= 'Z') ||
                      std::string("'()+_,-./:=? ").find(c) != std::string::npos;
            if (!ok) return "";
        }
        if (value.back() == ' ') return "";
        return value;
    }
    return "";
}

// Reads one parameter of a header value, for example name="x" in a Content-Disposition. Quoted values may hold \" and
// \\ escapes. Returns false when the parameter is absent or its quoting is broken.
inline bool header_param(const std::string& value, const std::string& param, std::string& out, bool& present) {
    present = false;
    size_t pos = 0;
    while (pos < value.size()) {
        size_t semi = value.find(';', pos);
        if (semi == std::string::npos) return true;
        pos = semi + 1;
        while (pos < value.size() && (value[pos] == ' ' || value[pos] == '\t')) ++pos;
        size_t eq = value.find('=', pos);
        if (eq == std::string::npos) return true;
        std::string key = lower(value.substr(pos, eq - pos));
        pos = eq + 1;
        std::string v;
        if (pos < value.size() && value[pos] == '"') {
            ++pos;
            bool closed = false;
            while (pos < value.size()) {
                char c = value[pos++];
                if (c == '\\' && pos < value.size()) { v.push_back(value[pos++]); continue; }
                if (c == '"') { closed = true; break; }
                v.push_back(c);
            }
            if (!closed) return false;
        } else {
            size_t end = value.find(';', pos);
            v = value.substr(pos, end == std::string::npos ? std::string::npos : end - pos);
            pos = end == std::string::npos ? value.size() : end;
            while (!v.empty() && (v.back() == ' ' || v.back() == '\t')) v.pop_back();
        }
        if (key == param) { out = v; present = true; return true; }
    }
    return true;
}

// Splits the body into parts. `max_parts` bounds the number of parts and `max_part_bytes` the size of one file part.
// Text parts are bounded by `max_text_bytes`. Nothing is returned on any failure.
inline Status parse(const std::string& body, const std::string& content_type, std::vector<Part>& out,
                    size_t max_parts, size_t max_part_bytes, size_t max_text_bytes = 8192) {
    out.clear();
    if (lower(content_type.substr(0, 19)) != "multipart/form-data") return Status::NotMultipart;
    std::string boundary = boundary_of(content_type);
    if (boundary.empty()) return Status::BadBoundary;
    const std::string delim = "--" + boundary;
    const std::string next = "\r\n" + delim;

    // The body must open with the delimiter (a preamble is not accepted).
    if (body.compare(0, delim.size(), delim) != 0) return Status::Malformed;
    size_t pos = delim.size();
    while (true) {
        if (body.compare(pos, 2, "--") == 0) {
            // Closing delimiter. Anything after it must be only a line break.
            std::string tail = body.substr(pos + 2);
            if (tail.empty() || tail == "\r\n") return Status::Ok;
            out.clear();
            return Status::Malformed;
        }
        if (body.compare(pos, 2, "\r\n") != 0) { out.clear(); return Status::Malformed; }
        pos += 2;
        size_t header_end = body.find("\r\n\r\n", pos);
        if (header_end == std::string::npos || header_end - pos > kMaxPartHeaderBytes) { out.clear(); return Status::Malformed; }
        std::string headers = body.substr(pos, header_end - pos);
        pos = header_end + 4;

        Part part;
        bool have_disposition = false;
        size_t line_start = 0;
        while (line_start <= headers.size()) {
            size_t line_end = headers.find("\r\n", line_start);
            std::string line = headers.substr(line_start, line_end == std::string::npos ? std::string::npos : line_end - line_start);
            size_t colon = line.find(':');
            if (colon == std::string::npos) { out.clear(); return Status::Malformed; }
            std::string header = lower(line.substr(0, colon));
            std::string value = line.substr(colon + 1);
            while (!value.empty() && (value.front() == ' ' || value.front() == '\t')) value.erase(value.begin());
            if (header == "content-disposition") {
                if (have_disposition) { out.clear(); return Status::Malformed; }
                have_disposition = true;
                std::string kind = lower(value.substr(0, value.find(';')));
                while (!kind.empty() && kind.back() == ' ') kind.pop_back();
                if (kind != "form-data") { out.clear(); return Status::Malformed; }
                bool present = false;
                if (!header_param(value, "name", part.name, present) || !present || part.name.empty() ||
                    part.name.size() > kMaxNameBytes) { out.clear(); return Status::Malformed; }
                if (!header_param(value, "filename", part.filename, present)) { out.clear(); return Status::Malformed; }
                part.is_file = present;
            }
            if (line_end == std::string::npos) break;
            line_start = line_end + 2;
        }
        if (!have_disposition) { out.clear(); return Status::Malformed; }

        size_t end = body.find(next, pos);
        if (end == std::string::npos) { out.clear(); return Status::Malformed; }
        size_t length = end - pos;
        if (length > (part.is_file ? max_part_bytes : max_text_bytes)) { out.clear(); return Status::PartTooLarge; }
        part.data = body.substr(pos, length);
        if (out.size() >= max_parts) { out.clear(); return Status::TooManyParts; }
        out.push_back(std::move(part));
        pos = end + next.size();
    }
}

// ---- file type detection ----

struct Detected {
    std::string kind;   // "pdf", "png", "jpeg", "docx", "xlsx", "txt" or "" when unknown or not allowed
    std::string mime;
};

inline bool starts_with(const std::string& s, const char* prefix, size_t n) {
    return s.size() >= n && s.compare(0, n, prefix, n) == 0;
}

// Looks for a zip entry name in the local file headers and the central directory (enough for OOXML packages).
inline bool zip_has_entry(const std::string& data, const std::string& entry) {
    return data.find(entry) != std::string::npos;
}

// Text is accepted only when every byte is printable ASCII, tab, line break or valid UTF-8. A NUL byte or a stray
// control character means the file is not plain text.
inline bool looks_like_text(const std::string& data) {
    size_t i = 0;
    while (i < data.size()) {
        unsigned char c = static_cast<unsigned char>(data[i]);
        if (c < 0x80) {
            if (c < 0x20 && c != '\t' && c != '\n' && c != '\r') return false;
            if (c == 0x7f) return false;
            ++i;
            continue;
        }
        size_t extra = (c >= 0xC2 && c <= 0xDF) ? 1 : (c >= 0xE0 && c <= 0xEF) ? 2 : (c >= 0xF0 && c <= 0xF4) ? 3 : 0;
        if (extra == 0 || i + extra >= data.size()) return false;
        for (size_t k = 1; k <= extra; ++k) {
            if ((static_cast<unsigned char>(data[i + k]) & 0xC0) != 0x80) return false;
        }
        i += extra + 1;
    }
    return true;
}

inline Detected detect(const std::string& data) {
    if (starts_with(data, "%PDF-", 5)) return {"pdf", "application/pdf"};
    if (starts_with(data, "\x89PNG\r\n\x1a\n", 8)) return {"png", "image/png"};
    if (starts_with(data, "\xff\xd8\xff", 3)) return {"jpeg", "image/jpeg"};
    if (starts_with(data, "PK\x03\x04", 4)) {
        if (zip_has_entry(data, "word/")) return {"docx", "application/vnd.openxmlformats-officedocument.wordprocessingml.document"};
        if (zip_has_entry(data, "xl/")) return {"xlsx", "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"};
        return {"", ""};
    }
    if (!data.empty() && looks_like_text(data)) return {"txt", "text/plain"};
    return {"", ""};
}

}  // namespace multipart
}  // namespace core
