#pragma once
// Pure rules of the e-signature module (openspec: add-e-signature-providers, 1.3): provider names and the request
// state machine. No I/O, so it is unit-tested alone.
#include <string>

namespace core::esign {

inline bool valid_provider(const std::string& p) {
    for (const char* name : {"zapsign", "clicksign", "d4sign", "autentique", "docusign", "govbr"})
        if (p == name) return true;
    return false;
}

inline bool valid_env(const std::string& e) { return e == "sandbox" || e == "production"; }

inline bool valid_state(const std::string& s) {
    for (const char* name : {"pending", "signed", "refused", "expired", "error"})
        if (s == name) return true;
    return false;
}

inline bool final_state(const std::string& s) { return valid_state(s) && s != "pending"; }

// A request leaves "pending" once and never leaves a final state; repeating the current state is a no-op, not an error.
inline bool can_transition(const std::string& from, const std::string& to) {
    if (!valid_state(from) || !valid_state(to)) return false;
    if (from == to) return true;
    return from == "pending";
}

}  // namespace core::esign
