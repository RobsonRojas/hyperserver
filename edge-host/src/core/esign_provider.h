#pragma once
// Pure parts of the signature-provider adapters (openspec: add-e-signature-providers): state mapping, webhook parsing and
// URL encoding. No I/O, so they are unit-tested alone; the HTTP side is in esign_http.h / esign_providers.h.
#include <cctype>
#include <string>

#include "../../vendor/nlohmann/json.hpp"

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

// ZapSign document -> request state. The docs list only "pending" and "signed" for the document; a refusal (event
// doc_refused) may show up on a signer instead, so a refusing signer also ends the request. Anything unknown stays
// pending, the safe side: a pending request is asked about again, a wrong final state never comes back.
inline std::string zapsign_state(const json& doc) {
    std::string raw = lower(str_at(doc, "status"));
    std::string state = "pending";
    if (raw == "signed") state = "signed";
    else if (raw == "refused" || raw == "canceled" || raw == "cancelled") state = "refused";
    else if (raw == "expired") state = "expired";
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

}  // namespace core::esign_provider
