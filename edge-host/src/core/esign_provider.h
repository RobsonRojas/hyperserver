#pragma once
// Pure parts of the signature-provider adapters (openspec: add-e-signature-providers): state mapping, webhook parsing and
// URL encoding. No I/O, so they are unit-tested alone; the HTTP side is in esign_http.h / esign_providers.h.
#include <cctype>
#include <string>
#include <vector>

#include "../../vendor/nlohmann/json.hpp"
#include "multipart.h"

namespace core::esign_provider {

using json = nlohmann::json;

// Percent-encodes everything but unreserved characters, for one path segment.
inline std::string pct_encode(const std::string& in) {
    static const char* hex = "0123456789ABCDEF";
    std::string out;
    for (unsigned char c : in) {
        if (std::isalnum(c) || c == '-' || c == '.' || c == '_' || c == '~') out += static_cast<char>(c);
        else { out += '%'; out += hex[c >> 4]; out += hex[c & 15]; }
    }
    return out;
}

inline std::string lower(std::string s) {
    for (auto& c : s) c = static_cast<char>(std::tolower(static_cast<unsigned char>(c)));
    return s;
}

// The string at `key`, or "" when the key is missing or not a string (never throws).
inline std::string str_at(const json& j, const char* key) {
    if (!j.is_object()) return "";
    auto it = j.find(key);
    return it != j.end() && it->is_string() ? it->get<std::string>() : "";
}

// ZapSign document -> request state. Seen in the real sandbox: "pending", "signed" and, after a refusal or a cancellation,
// "recusado" (Portuguese, with `rejected_reason` filled in) while the signer stays "link-opened". The English spellings and a
// refusing signer are kept as well. Anything unknown stays pending, the safe side: a pending request is asked about again, a
// wrong final state never comes back.
inline std::string zapsign_state(const json& doc) {
    std::string raw = lower(str_at(doc, "status"));
    std::string state = "pending";
    if (raw == "signed" || raw == "assinado") state = "signed";
    else if (raw == "refused" || raw == "recusado" || raw == "canceled" || raw == "cancelled" || raw == "cancelado") state = "refused";
    else if (raw == "expired" || raw == "expirado") state = "expired";
    if (state == "pending" && doc.contains("signers") && doc["signers"].is_array()) {
        for (const json& s : doc["signers"]) {
            std::string st = lower(str_at(s, "status"));
            if (st == "refused" || st == "rejected") { state = "refused"; break; }
        }
    }
    return state;
}

// ZapSign webhook body (JSON with "token") -> the provider's document id; empty when the body is not usable.
inline std::string zapsign_webhook_document(const json& payload_body) {
    json body = payload_body;
    if (body.is_string()) body = json::parse(body.get<std::string>(), nullptr, false);
    if (!body.is_object() || !body.contains("token") || !body["token"].is_string()) return "";
    std::string token = body["token"].get<std::string>();
    return token.size() <= 200 ? token : "";
}

// ---- Clicksign (API v3, envelopes) ----
// An id Clicksign hands out: a UUID. Anything else is refused before it is put in a URL or a LIKE pattern.
inline bool is_uuid(const std::string& s) {
    if (s.size() != 36) return false;
    for (size_t i = 0; i < s.size(); ++i) {
        char c = s[i];
        bool dash = i == 8 || i == 13 || i == 18 || i == 23;
        if (dash ? c != '-' : !std::isxdigit(static_cast<unsigned char>(c))) return false;
    }
    return true;
}

// The webhook names the DOCUMENT (document.key) and carries no envelope id, while the status lives on the envelope.
// The request therefore keeps both: "<document>.<envelope>". Lookups by the document alone use a prefix match.
inline std::string clicksign_pack(const std::string& envelope, const std::string& document) {
    return is_uuid(envelope) && is_uuid(document) ? document + "." + envelope : "";
}
inline bool clicksign_unpack(const std::string& packed, std::string& envelope, std::string& document) {
    if (packed.size() != 73 || packed[36] != '.') return false;
    document = packed.substr(0, 36);
    envelope = packed.substr(37);
    return is_uuid(document) && is_uuid(envelope);
}
// "doc.%" for a provider whose webhook names only part of the stored id; empty means an exact match. UUIDs hold no % or _.
inline std::string external_like(const std::string& provider, const std::string& id) {
    return provider == "clicksign" && is_uuid(id) ? id + ".%" : "";
}

// Envelope status (docs: draft, running, closed, canceled) -> request state. "closed" is only trusted as signed when a
// signed file exists: an envelope can also close at its deadline with the signatures collected so far (possibly none).
// Unknown values stay pending, the safe side.
inline std::string clicksign_state(const json& envelope, bool signed_file_available) {
    std::string raw = lower(str_at(envelope, "status"));
    if (raw == "closed") return signed_file_available ? "signed" : "pending";
    if (raw == "canceled" || raw == "cancelled") return "refused";
    return "pending";
}

// Webhook body {"event": {...}, "document": {"key": "<uuid>", ...}} -> the document id; empty when not usable.
inline std::string clicksign_webhook_document(const json& payload_body) {
    json body = payload_body;
    if (body.is_string()) body = json::parse(body.get<std::string>(), nullptr, false);
    if (!body.is_object() || !body.contains("document") || !body["document"].is_object()) return "";
    std::string key = str_at(body["document"], "key");
    return is_uuid(key) ? key : "";
}

// ---- D4Sign (API v1) ----
// Document status ids (docs): 1 processing, 2 waiting signers, 3 waiting signatures, 4 finalized, 5 archived, 6 canceled,
// 7 editing. Only 4 is signed and only 6 is refused; everything else, archived included, stays pending: a finalized document
// is already signed (final states never change), and an unknown value must never end a request.
inline std::string d4sign_state(const json& doc_in) {
    const json* doc = &doc_in;
    if (doc_in.is_array() && !doc_in.empty()) doc = &doc_in[0];     // the API answers a list with one document
    if (!doc->is_object()) return "pending";
    std::string id;
    auto it = doc->find("statusId");
    if (it != doc->end()) id = it->is_string() ? it->get<std::string>() : (it->is_number_integer() ? std::to_string(it->get<long long>()) : "");
    if (id == "4") return "signed";
    if (id == "6") return "refused";
    return "pending";
}

// The webhook is form-data (or a JSON body) with the document uuid in `uuid` and an event in `type_post` (1 finalized,
// 2 e-mail not delivered, 3 canceled, 4 signed). Only the uuid matters: the state is read back from the API.
inline std::string d4sign_webhook_document(const json& payload_body) {
    json body = payload_body;
    if (body.is_string()) body = json::parse(body.get<std::string>(), nullptr, false);
    if (!body.is_object()) return "";
    std::string uuid = str_at(body, "uuid");
    return is_uuid(uuid) ? uuid : "";
}

// ---- webhook bodies ----
inline std::string percent_decode(const std::string& in) {
    std::string out;
    for (size_t i = 0; i < in.size(); ++i) {
        if (in[i] == '+') out += ' ';
        else if (in[i] == '%' && i + 2 < in.size() && std::isxdigit(static_cast<unsigned char>(in[i + 1])) && std::isxdigit(static_cast<unsigned char>(in[i + 2]))) {
            out += static_cast<char>(std::stoi(in.substr(i + 1, 2), nullptr, 16));
            i += 2;
        } else out += in[i];
    }
    return out;
}

// A webhook body as a JSON object: JSON as is, or the text fields of a form (urlencoded or multipart, which is what D4Sign
// sends). Null when the body is none of those. Bounded by the HTTP body cap and by the number of fields.
inline json webhook_fields(const std::string& body, const std::string& content_type) {
    std::string type = lower(content_type.substr(0, content_type.find(';')));
    json out = json::object();
    if (type == "application/x-www-form-urlencoded") {
        size_t start = 0;
        int n = 0;
        while (start <= body.size() && n++ < 64) {
            size_t amp = body.find('&', start);
            std::string pair = body.substr(start, amp == std::string::npos ? std::string::npos : amp - start);
            size_t eq = pair.find('=');
            if (!pair.empty()) out[percent_decode(pair.substr(0, eq))] = eq == std::string::npos ? "" : percent_decode(pair.substr(eq + 1));
            if (amp == std::string::npos) break;
            start = amp + 1;
        }
        return out;
    }
    if (type == "multipart/form-data") {
        std::vector<multipart::Part> parts;
        if (multipart::parse(body, content_type, parts, 64, 0, 4096) != multipart::Status::Ok) return json();
        for (const auto& part : parts)
            if (!part.is_file && !part.name.empty()) out[part.name] = part.data;
        return out;
    }
    json j = json::parse(body, nullptr, false);
    return j.is_object() ? j : json();
}

// ---- Autentique (GraphQL v2) ----
// An id Autentique hands out is not a UUID; it is inlined into a GraphQL document, so it is restricted to a safe alphabet.
inline bool autentique_id(const std::string& s) {
    if (s.empty() || s.size() > 80) return false;
    for (char c : s)
        if (!std::isalnum(static_cast<unsigned char>(c)) && c != '-' && c != '_') return false;
    return true;
}

// The API has no document-level status, only per-signature events. Refused when any signature was rejected; signed when there
// is at least one signature and every one has been signed (a signature waiting for a biometric check carries `signed_unapproved`,
// not `signed`, so it stays pending). Accepts the whole {"data": {"document": ...}} answer or the document itself.
inline std::string autentique_state(const json& answer) {
    const json* doc = &answer;
    if (answer.is_object() && answer.contains("data") && answer["data"].is_object() && answer["data"].contains("document")) doc = &answer["data"]["document"];
    if (!doc->is_object() || !doc->contains("signatures") || !(*doc)["signatures"].is_array() || (*doc)["signatures"].empty()) return "pending";
    bool all_signed = true;
    for (const json& sig : (*doc)["signatures"]) {
        if (!sig.is_object()) { all_signed = false; continue; }
        auto set = [&](const char* key) { auto it = sig.find(key); return it != sig.end() && !it->is_null(); };
        if (set("rejected")) return "refused";
        if (!set("signed")) all_signed = false;
    }
    return all_signed ? "signed" : "pending";
}

// Webhook {"event": {"type": "document.finished", "data": {"object": "document", "id": "..."}}} names the document in
// data.id; a signature event ("signature.accepted", "signature.rejected", ...) names it in data.document (an id or an object).
inline std::string autentique_webhook_document(const json& payload_body) {
    json body = payload_body;
    if (body.is_string()) body = json::parse(body.get<std::string>(), nullptr, false);
    if (!body.is_object() || !body.contains("event") || !body["event"].is_object() || !body["event"].contains("data") || !body["event"]["data"].is_object()) return "";
    const json& data = body["event"]["data"];
    std::string id;
    if (str_at(data, "object") == "signature") {
        if (data.contains("document") && data["document"].is_string()) id = data["document"].get<std::string>();
        else if (data.contains("document") && data["document"].is_object()) id = str_at(data["document"], "id");
    } else {
        id = str_at(data, "id");
    }
    return autentique_id(id) ? id : "";
}

// Host of a link Autentique itself serves: only there is the API token ever sent along with a download.
inline bool autentique_host(const std::string& url) {
    size_t scheme = url.find("://");
    if (scheme == std::string::npos) return false;
    size_t start = scheme + 3, end = url.find_first_of("/:?#", start);
    std::string host = lower(url.substr(start, end == std::string::npos ? std::string::npos : end - start));
    const std::string suffix = ".autentique.com.br";
    return url.rfind("https://", 0) == 0 && host.size() > suffix.size() && host.compare(host.size() - suffix.size(), suffix.size(), suffix) == 0;
}

// ---- DocuSign (eSignature REST API v2.1) ----
// base64url without padding (JWT segments). `std_b64` is standard base64 of the same bytes.
inline std::string base64url_from_standard(std::string std_b64) {
    for (char& c : std_b64) { if (c == '+') c = '-'; else if (c == '/') c = '_'; }
    while (!std_b64.empty() && std_b64.back() == '=') std_b64.pop_back();
    return std_b64;
}

// Envelope status (docs): completed, declined, voided (sender voided it, or it expired); sent, delivered, created, signed
// (a transient state while it completes), processing and the rest stay pending, the safe side.
inline std::string docusign_state(const json& envelope) {
    std::string raw = lower(str_at(envelope, "status"));
    if (raw == "completed") return "signed";
    if (raw == "declined") return "refused";
    if (raw == "voided") return "expired";
    return "pending";
}

// A Connect notification (JSON) names the envelope in data.envelopeId, or at the top level, or at the end of `uri`
// (".../envelopes/<id>"). Only a UUID is accepted. The payload shape comes from DocuSign's Connect JSON format, which the
// pages read for this adapter do not show: the state is read back from the API anyway.
inline std::string docusign_webhook_envelope(const json& payload_body) {
    json body = payload_body;
    if (body.is_string()) body = json::parse(body.get<std::string>(), nullptr, false);
    if (!body.is_object()) return "";
    std::string id;
    if (body.contains("data") && body["data"].is_object()) id = str_at(body["data"], "envelopeId");
    if (id.empty()) id = str_at(body, "envelopeId");
    if (id.empty()) {
        std::string uri = str_at(body, "uri");
        size_t at = uri.rfind("/envelopes/");
        if (at != std::string::npos) id = uri.substr(at + 11, 36);
    }
    return is_uuid(id) ? id : "";
}

// The API host DocuSign returns for an account (userinfo `base_uri`). The access token is sent there, so it must be https on a
// docusign.net host (https://demo.docusign.net, https://na3.docusign.net, ...); anything else is refused.
inline bool docusign_base_ok(const std::string& url) {
    if (url.rfind("https://", 0) != 0) return false;
    size_t start = 8, end = url.find_first_of("/:?#", start);
    std::string host = lower(url.substr(start, end == std::string::npos ? std::string::npos : end - start));
    const std::string suffix = ".docusign.net";
    if (end != std::string::npos && url[end] == ':') return false;          // no explicit port
    if (host.size() <= suffix.size() || host.compare(host.size() - suffix.size(), suffix.size(), suffix) != 0) return false;
    for (char c : host) if (!std::isalnum(static_cast<unsigned char>(c)) && c != '.' && c != '-') return false;
    return host.find("..") == std::string::npos;
}

// ---- gov.br (manual mode) ----
// Structural check that a PDF carries a digital signature: some /ByteRange [0 a c d] whose numbers fit the file and whose gap
// (a .. c) is a hex string "<...>" holding more than zeros. A placeholder left by a tool that did not sign has only zeros, and
// the signature dictionary cannot live in a compressed object stream, so a plain scan of the bytes is enough. This is NOT
// a cryptographic verification (it does not check the certificate chain or the digest): the owner is told so, and the
// official validator is https://validar.iti.gov.br.
inline bool pdf_has_digital_signature(const std::string& pdf) {
    if (pdf.compare(0, 5, "%PDF-") != 0) return false;
    size_t at = 0;
    int seen = 0;
    while (seen++ < 64 && (at = pdf.find("/ByteRange", at)) != std::string::npos) {
        size_t i = at + 10;
        at = i;
        auto skip = [&]() { while (i < pdf.size() && std::isspace(static_cast<unsigned char>(pdf[i]))) ++i; };
        skip();
        if (i >= pdf.size() || pdf[i] != '[') continue;
        ++i;
        long long n[4];
        bool ok = true;
        for (int k = 0; k < 4 && ok; ++k) {
            skip();
            size_t start = i;
            while (i < pdf.size() && std::isdigit(static_cast<unsigned char>(pdf[i])) && i - start < 12) ++i;
            if (i == start) { ok = false; break; }
            n[k] = std::stoll(pdf.substr(start, i - start));
        }
        if (!ok) continue;
        skip();
        if (i >= pdf.size() || pdf[i] != ']') continue;
        long long size = static_cast<long long>(pdf.size());
        if (n[0] != 0 || n[1] <= 0 || n[2] <= n[1] + 2 || n[3] < 0 || n[2] + n[3] > size) continue;
        size_t gap_start = static_cast<size_t>(n[1]), gap_end = static_cast<size_t>(n[2]);
        if (pdf[gap_start] != '<' || pdf[gap_end - 1] != '>') continue;
        bool hex = true, nonzero = false;
        for (size_t k = gap_start + 1; k + 1 < gap_end; ++k) {
            char c = pdf[k];
            if (!std::isxdigit(static_cast<unsigned char>(c)) && !std::isspace(static_cast<unsigned char>(c))) { hex = false; break; }
            if (c != '0' && !std::isspace(static_cast<unsigned char>(c))) nonzero = true;
        }
        if (hex && nonzero) return true;
    }
    return false;
}

// True when `signed_pdf` starts with every byte of `original`: a signature added as an incremental update keeps the file it signs.
// Reported to the owner, never used to refuse (a tool may rewrite the file).
inline bool pdf_extends(const std::string& signed_pdf, const std::string& original) {
    return !original.empty() && signed_pdf.size() > original.size() && signed_pdf.compare(0, original.size(), original) == 0;
}

// The upload key of a gov.br request is stored hashed; the visitor holds the raw key.
inline bool govbr_key_ok(const std::string& key) {
    if (key.size() != 64) return false;
    for (char c : key) if (!std::isxdigit(static_cast<unsigned char>(c))) return false;
    return true;
}

}  // namespace core::esign_provider
