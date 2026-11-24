#pragma once

// Custom-domain ownership verification (add-harden-edge-security-p0, group 1).
//
// A bound domain is served only after its owner publishes the verification token
// as a DNS TXT record at "_superserver.<domain>". Lookups use the reentrant
// resolver (res_ninit / res_nquery), so the periodic re-check thread in the master
// and the request workers never share resolver state.

#include <arpa/inet.h>
#include <arpa/nameser.h>
#include <netinet/in.h>
#include <resolv.h>
#include <netdb.h>

#include <cstdlib>
#include <cstring>
#include <optional>
#include <string>
#include <vector>

namespace domain_verify {

constexpr const char* kStatusPending = "pending";
constexpr const char* kStatusVerified = "verified";
constexpr const char* kStatusFailed = "failed";

// Prefix of the TXT record name; the full name is kRecordPrefix + domain.
constexpr const char* kRecordPrefix = "_superserver.";

inline std::string record_name(const std::string& domain) { return kRecordPrefix + domain; }

// Whether the verification flag is on. Off (the default) means legacy bindings
// keep being served; on means they stop after their grace period.
inline bool enforce_enabled() {
    const char* v = std::getenv("DOMAIN_VERIFICATION_ENFORCE");
    if (!v) return false;
    std::string s(v);
    return s == "1" || s == "true" || s == "yes" || s == "on";
}

// Grace period for legacy bindings (domains that existed before verification),
// in seconds. DOMAIN_VERIFICATION_GRACE_DAYS, default 7.
inline long grace_seconds() {
    const char* v = std::getenv("DOMAIN_VERIFICATION_GRACE_DAYS");
    long days = 7;
    if (v) {
        char* end = nullptr;
        long parsed = std::strtol(v, &end, 10);
        if (end != v && *end == '\0' && parsed >= 0 && parsed <= 3650) days = parsed;
    }
    return days * 24 * 60 * 60;
}

// Seconds between automatic re-checks of verified domains (default 6 h).
inline long recheck_interval_seconds() {
    const char* v = std::getenv("DOMAIN_RECHECK_INTERVAL_SECONDS");
    if (v) {
        char* end = nullptr;
        long parsed = std::strtol(v, &end, 10);
        if (end != v && *end == '\0' && parsed > 0) return parsed;
    }
    return 6 * 60 * 60;
}

// A domain may be served when it is verified, or when it is a legacy binding
// still inside its grace period (see routes::start_legacy_grace). Unverified new
// bindings and failed domains are never served. `grace_until` is 0 for every
// binding created after verification was introduced.
inline bool servable(const std::string& status, long grace_until, long now) {
    if (status == kStatusVerified) return true;
    if (status == kStatusFailed) return false;
    if (grace_until <= 0) return false;
    if (!enforce_enabled()) return true;
    return now < grace_until;
}

// "www.<apex>" is served automatically for every bound custom domain (and gets its own certificate): this
// returns "<apex>" for such a host, or "" when the host is not a www alias.
inline std::string www_alias_apex(const std::string& host) {
    if (host.size() <= 4 || host.compare(0, 4, "www.") != 0) return "";
    std::string apex = host.substr(4);
    return apex.find('.') == std::string::npos ? "" : apex;
}

// Optional resolver override for tests: DOMAIN_VERIFY_NAMESERVER=ip:port.
inline bool test_nameserver(sockaddr_in& out) {
    const char* v = std::getenv("DOMAIN_VERIFY_NAMESERVER");
    if (!v) return false;
    std::string s(v);
    size_t colon = s.rfind(':');
    if (colon == std::string::npos) return false;
    std::string ip = s.substr(0, colon);
    int port = std::atoi(s.substr(colon + 1).c_str());
    std::memset(&out, 0, sizeof(out));
    out.sin_family = AF_INET;
    out.sin_port = htons(static_cast<uint16_t>(port));
    return inet_pton(AF_INET, ip.c_str(), &out.sin_addr) == 1;
}

// Result of one TXT lookup. `ok` is false when DNS itself failed (timeout,
// SERVFAIL, network). In that case the caller must keep the previous state.
struct TxtLookup {
    bool ok = false;
    std::vector<std::string> values;  // each TXT record, its strings concatenated
};

// Resolves TXT records for `name` with a short timeout and at most two attempts.
inline TxtLookup lookup_txt(const std::string& name) {
    TxtLookup result;
    res_state state = static_cast<res_state>(std::calloc(1, sizeof(*state)));
    if (!state) return result;
    if (res_ninit(state) != 0) {
        std::free(state);
        return result;
    }
    state->retry = 1;     // one retry: two attempts in total
    state->retrans = 2;   // seconds per attempt
    sockaddr_in override{};
    if (test_nameserver(override)) {
        state->nscount = 1;
        state->nsaddr_list[0] = override;
    }

    unsigned char answer[NS_PACKETSZ * 4];
    int len = res_nquery(state, name.c_str(), ns_c_in, ns_t_txt, answer, sizeof(answer));
    if (len < 0) {
        // NXDOMAIN / NODATA mean "no record published": a definitive answer.
        // Anything else is a DNS failure and must not change the domain state.
        result.ok = (h_errno == HOST_NOT_FOUND || h_errno == NO_DATA);
    } else {
        result.ok = true;
        ns_msg msg;
        if (ns_initparse(answer, len, &msg) == 0) {
            int count = ns_msg_count(msg, ns_s_an);
            for (int i = 0; i < count; ++i) {
                ns_rr rr;
                if (ns_parserr(&msg, ns_s_an, i, &rr) != 0) continue;
                if (ns_rr_type(rr) != ns_t_txt) continue;
                const unsigned char* data = ns_rr_rdata(rr);
                int total = ns_rr_rdlen(rr);
                std::string value;
                int pos = 0;
                while (pos < total) {
                    int chunk = data[pos];
                    if (pos + 1 + chunk > total) break;
                    value.append(reinterpret_cast<const char*>(data + pos + 1), static_cast<size_t>(chunk));
                    pos += 1 + chunk;
                }
                result.values.push_back(value);
            }
        }
    }
    res_nclose(state);
    std::free(state);
    return result;
}

// Outcome of checking a token. `Unavailable` means DNS failed: keep the state.
enum class Check { Published, Missing, Unavailable };

// Exact comparison of the record name's TXT values against the expected token.
inline Check check_token(const std::string& domain, const std::string& token) {
    TxtLookup lookup = lookup_txt(record_name(domain));
    if (!lookup.ok) return Check::Unavailable;
    for (const auto& value : lookup.values) {
        if (value == token) return Check::Published;
    }
    return Check::Missing;
}

}  // namespace domain_verify
