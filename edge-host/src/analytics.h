#pragma once

// Privacy-friendly page analytics (openspec: add-growth-features, group 2).
//
// No cookies, no scripts in the site, no raw IP stored. A visitor is a salted hash of the IP: the salt is
// random, kept in shared memory only, and replaced every day by the master, so yesterday's visitors cannot
// be linked to today's and the salt itself is never written to disk. Raw events are kept for 48 hours and
// then summarised into analytics_daily, which holds counts only.

#include <openssl/evp.h>
#include <openssl/rand.h>
#include <openssl/sha.h>
#include <sys/mman.h>

#include <algorithm>
#include <cctype>
#include <cstdlib>
#include <cstring>
#include <initializer_list>
#include <string>

#include "api.h"
#include "jobs.h"

namespace analytics {

struct SaltShared {
    unsigned char salt[32];
    long long day;  // UTC day number the salt belongs to
};

inline SaltShared* g_salt = nullptr;

inline SaltShared* salt_create() {
    void* mem = mmap(nullptr, sizeof(SaltShared), PROT_READ | PROT_WRITE, MAP_SHARED | MAP_ANONYMOUS, -1, 0);
    if (mem == MAP_FAILED) return nullptr;
    auto* s = static_cast<SaltShared*>(mem);
    std::memset(s, 0, sizeof(SaltShared));
    return s;
}

inline long long utc_day(long long epoch) { return epoch / 86400; }

// The salt lives for one period, a UTC day by default. ANALYTICS_SALT_PERIOD_SECONDS shortens it for tests.
inline long long salt_period_seconds() {
    const char* v = std::getenv("ANALYTICS_SALT_PERIOD_SECONDS");
    long long n = v ? std::atoll(v) : 86400;
    return n > 0 ? n : 86400LL;
}

// How often the master checks whether the period changed: at most once a minute.
inline long long salt_check_seconds() { return std::min<long long>(60, salt_period_seconds()); }

// Called by the master's rotation thread, and once at start. Only the master writes the salt.
inline void rotate_salt_if_needed(SaltShared* s) {
    if (!s) return;
    long long period = api::now_epoch() / salt_period_seconds();
    if (s->day == period) return;
    RAND_bytes(s->salt, sizeof(s->salt));
    s->day = period;
}

// Visitor key for one IP today: SHA-256(salt || ip), truncated. Empty when analytics is not running.
inline std::string visitor_hash(const std::string& ip) {
    if (!g_salt) return "";
    unsigned char digest[SHA256_DIGEST_LENGTH];
    SHA256_CTX ctx;
    SHA256_Init(&ctx);
    SHA256_Update(&ctx, g_salt->salt, sizeof(g_salt->salt));
    SHA256_Update(&ctx, ip.data(), ip.size());
    SHA256_Final(digest, &ctx);
    static const char* digits = "0123456789abcdef";
    std::string out;
    for (int i = 0; i < 16; ++i) { out += digits[digest[i] >> 4]; out += digits[digest[i] & 0x0f]; }
    return out;
}

inline std::string lower(std::string s) {
    for (auto& c : s) c = static_cast<char>(std::tolower(static_cast<unsigned char>(c)));
    return s;
}

inline bool contains_any(const std::string& text, std::initializer_list<const char*> needles) {
    for (const char* n : needles) if (text.find(n) != std::string::npos) return true;
    return false;
}

// Referrer class: none, internal (the same site), search, social or other. The host is not stored.
inline std::string referrer_class(const std::string& referer, const std::string& site_domain) {
    if (referer.empty()) return "none";
    std::string r = lower(referer);
    size_t start = r.find("://");
    std::string host = start == std::string::npos ? r : r.substr(start + 3);
    host = host.substr(0, host.find_first_of("/?#"));
    if (host.find(site_domain) != std::string::npos) return "internal";
    if (contains_any(host, {"google.", "bing.", "duckduckgo.", "yahoo.", "yandex.", "baidu."})) return "search";
    if (contains_any(host, {"facebook.", "instagram.", "twitter.", "t.co", "x.com", "linkedin.", "tiktok.", "youtube.", "whatsapp."}))
        return "social";
    return "other";
}

// Device class from the user agent. Empty or crawler-like agents are "bot" and are excluded from counts.
inline std::string device_class(const std::string& user_agent) {
    if (user_agent.empty()) return "bot";
    std::string ua = lower(user_agent);
    if (contains_any(ua, {"bot", "crawl", "spider", "slurp", "headless", "curl", "wget", "python", "httpclient", "preview"}))
        return "bot";
    if (contains_any(ua, {"mobile", "android", "iphone", "ipad"})) return "mobile";
    return "desktop";
}

// Only HTML page views count: assets, API paths and admin paths do not.
inline bool countable_path(const std::string& path) {
    if (path.rfind("/api/", 0) == 0 || path.rfind("/admin", 0) == 0 || path.rfind("/forms/", 0) == 0 || path.rfind("/crm/", 0) == 0) return false;
    std::string p = lower(path.substr(0, path.find('?')));
    static const char* assets[] = {".css", ".js", ".png", ".jpg", ".jpeg", ".gif", ".webp", ".svg", ".ico",
                                   ".woff", ".woff2", ".txt", ".xml", ".json", ".gz", ".br", ".map"};
    for (const char* a : assets) {
        size_t n = std::strlen(a);
        if (p.size() >= n && p.compare(p.size() - n, n, a) == 0) return false;
    }
    return true;
}

// Records one page view. Called after a GET of site HTML answered 200 or 304.
inline void record_view(const std::string& domain, const std::string& path, const std::string& referer,
                        const std::string& user_agent, const std::string& client_ip) {
    // Rollback switch (openspec: add-growth-features, 4.3): ANALYTICS_ENABLED=false stops collection.
    if (!api::env_flag("ANALYTICS_ENABLED", true)) return;
    if (!g_salt || !countable_path(path) || !api::valid_domain(domain)) return;
    std::string device = device_class(user_agent);
    if (device == "bot") return;  // not stored at all
    jobs::Db& conn = jobs::process_connection();
    if (!conn) return;
    std::string norm_path = path.substr(0, path.find('?'));
    // "/index.html" is the page at the site's root: count it as "/".
    if (norm_path.size() >= 11 && norm_path.compare(norm_path.size() - 11, 11, "/index.html") == 0) {
        norm_path = norm_path.substr(0, norm_path.size() - 10);
    }
    if (norm_path.size() > 256) norm_path = norm_path.substr(0, 256);
    std::string ref = referrer_class(referer, domain);
    std::string visitor = visitor_hash(client_ip);
    sqlite3_stmt* st = nullptr;
    sqlite3_prepare_v2(conn.db,
        "INSERT INTO analytics_events (site_domain, path, referrer_class, device_class, visitor_hash, day, created_at)"
        " VALUES (?,?,?,?,?,?,?)", -1, &st, nullptr);
    std::string now = api::now_string();
    sqlite3_bind_text(st, 1, domain.c_str(), -1, SQLITE_TRANSIENT);
    sqlite3_bind_text(st, 2, norm_path.c_str(), -1, SQLITE_TRANSIENT);
    sqlite3_bind_text(st, 3, ref.c_str(), -1, SQLITE_TRANSIENT);
    sqlite3_bind_text(st, 4, device.c_str(), -1, SQLITE_TRANSIENT);
    sqlite3_bind_text(st, 5, visitor.c_str(), -1, SQLITE_TRANSIENT);
    sqlite3_bind_int64(st, 6, utc_day(api::now_epoch()));
    sqlite3_bind_text(st, 7, now.c_str(), -1, SQLITE_TRANSIENT);
    sqlite3_step(st);
    sqlite3_finalize(st);
}

// Summarises completed days into analytics_daily and removes raw events older than 48 hours. Runs in a
// runner (routes::lead_worker_tick), so it never forks from the master. Counts only: no visitor hash is kept.
inline void rollup_once(sqlite3* db) {
    long long today = utc_day(api::now_epoch());
    jobs::exec(db, "BEGIN IMMEDIATE");
    sqlite3_stmt* st = nullptr;
    sqlite3_prepare_v2(db,
        "INSERT OR REPLACE INTO analytics_daily (site_domain, day, path, referrer_class, device_class, views, visitors)"
        " SELECT site_domain, day, path, referrer_class, device_class, COUNT(*), COUNT(DISTINCT visitor_hash)"
        " FROM analytics_events WHERE day < ? GROUP BY site_domain, day, path, referrer_class, device_class", -1, &st, nullptr);
    sqlite3_bind_int64(st, 1, today);
    sqlite3_step(st);
    sqlite3_finalize(st);
    sqlite3_prepare_v2(db, "DELETE FROM analytics_events WHERE created_at < datetime('now', '-48 hours')", -1, &st, nullptr);
    sqlite3_step(st);
    sqlite3_finalize(st);
    jobs::exec(db, "COMMIT");
}

}  // namespace analytics
