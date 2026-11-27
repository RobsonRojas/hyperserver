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

}  // namespace core::esign_provider
