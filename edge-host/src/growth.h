#pragma once

// Growth programs that hang off sign-up and payments (openspec: add-referral-program).
//
// A referral is created when an account registers with a referral code. The reward is released only when
// the invited account's first invoice is paid, exactly once, and never for a self-referral.

#include <openssl/rand.h>

#include <algorithm>
#include <array>
#include <filesystem>
#include <vector>
#include <cctype>
#include <string>

#include "abuse.h"
#include "api.h"
#include "billing.h"
#include "jobs.h"
#include "stripe.h"

namespace growth {

inline bool referrals_enabled() { return stripe::env_or("REFERRALS_ENABLED") == "true"; }
inline long long reward_cents() { long long n = std::atoll(stripe::env_or("REFERRAL_REWARD_CENTS", "1000").c_str()); return n > 0 ? n : 1000; }
inline int monthly_cap() { int n = std::atoi(stripe::env_or("REFERRAL_MONTHLY_CAP", "10").c_str()); return n > 0 ? n : 10; }

inline std::string lower(std::string s) {
    for (auto& c : s) c = static_cast<char>(std::tolower(static_cast<unsigned char>(c)));
    return s;
}

inline std::string email_domain(const std::string& email) {
    size_t at = email.rfind('@');
    return at == std::string::npos ? "" : lower(email.substr(at + 1));
}

// Same mailbox written differently: case, "+tag", and dots at gmail addresses.
inline std::string normalize_email(const std::string& email) {
    size_t at = email.rfind('@');
    if (at == std::string::npos) return lower(email);
    std::string local = lower(email.substr(0, at)), domain = email_domain(email);
    size_t plus = local.find('+');
    if (plus != std::string::npos) local = local.substr(0, plus);
    if (domain == "gmail.com" || domain == "googlemail.com") {
        local.erase(std::remove(local.begin(), local.end(), '.'), local.end());
        domain = "gmail.com";
    }
    return local + "@" + domain;
}

inline bool public_mail_domain(const std::string& d) {
    static const char* known[] = {"gmail.com", "googlemail.com", "outlook.com", "hotmail.com", "live.com", "yahoo.com",
                                  "yahoo.com.br", "icloud.com", "uol.com.br", "bol.com.br", "terra.com.br", "ig.com.br",
                                  "proton.me", "protonmail.com", "msn.com"};
    for (const char* k : known) if (d == k) return true;
    return false;
}

inline std::string random_code(size_t n = 8) {
    static const char* alphabet = "abcdefghjkmnpqrstuvwxyz23456789";  // no look-alike characters
    unsigned char buf[32];
    RAND_bytes(buf, static_cast<int>(std::min<size_t>(n, sizeof(buf))));
    std::string out;
    for (size_t i = 0; i < n && i < sizeof(buf); ++i) out += alphabet[buf[i] % 31];
    return out;
}

// The user's referral code, created on first use (existing accounts need no backfill).
inline std::string code_for(sqlite3* db, long long user) {
    sqlite3_stmt* st = nullptr;
    sqlite3_prepare_v2(db, "SELECT code FROM referral_codes WHERE user_id = ?", -1, &st, nullptr);
    sqlite3_bind_int64(st, 1, user);
    std::string code = sqlite3_step(st) == SQLITE_ROW ? stripe::text(st, 0) : "";
    sqlite3_finalize(st);
    for (int attempt = 0; code.empty() && attempt < 5; ++attempt) {
        std::string candidate = random_code();
        sqlite3_prepare_v2(db, "INSERT OR IGNORE INTO referral_codes (user_id, code, created_at) VALUES (?, ?, ?)", -1, &st, nullptr);
        sqlite3_bind_int64(st, 1, user); stripe::bind_text(st, 2, candidate); stripe::bind_text(st, 3, api::now_string());
        sqlite3_step(st); sqlite3_finalize(st);
        sqlite3_prepare_v2(db, "SELECT code FROM referral_codes WHERE user_id = ?", -1, &st, nullptr);
        sqlite3_bind_int64(st, 1, user);
        code = sqlite3_step(st) == SQLITE_ROW ? stripe::text(st, 0) : "";
        sqlite3_finalize(st);
    }
    return code;
}

inline long long user_for_code(sqlite3* db, const std::string& code) {
    if (code.empty() || code.size() > 32) return 0;
    sqlite3_stmt* st = nullptr;
    sqlite3_prepare_v2(db, "SELECT user_id FROM referral_codes WHERE code = ?", -1, &st, nullptr);
    stripe::bind_text(st, 1, lower(code));
    long long id = sqlite3_step(st) == SQLITE_ROW ? sqlite3_column_int64(st, 0) : 0;
    sqlite3_finalize(st);
    return id;
}

// Called at registration. An unknown code, or the program being off, leaves the account unattributed.
inline void attribute_signup(sqlite3* db, long long new_user, const std::string& email, const std::string& code) {
    if (!referrals_enabled() || code.empty()) return;
    long long referrer = user_for_code(db, code);
    if (!referrer || referrer == new_user) return;
    std::string other = stripe::account_email(db, referrer), status = "pending", reason;
    if (!email.empty() && !other.empty()) {
        if (normalize_email(email) == normalize_email(other)) { status = "review"; reason = "same e-mail identity"; }
        else if (email_domain(email) == email_domain(other) && !public_mail_domain(email_domain(email))) {
            status = "review"; reason = "same e-mail domain";
        }
    }
    sqlite3_stmt* st = nullptr;
    sqlite3_prepare_v2(db, "INSERT OR IGNORE INTO referrals (referrer_id, referred_id, code, status, reason, created_at)"
                           " VALUES (?, ?, ?, ?, ?, ?)", -1, &st, nullptr);
    sqlite3_bind_int64(st, 1, referrer); sqlite3_bind_int64(st, 2, new_user);
    stripe::bind_text(st, 3, lower(code)); stripe::bind_text(st, 4, status); stripe::bind_text(st, 5, reason);
    stripe::bind_text(st, 6, api::now_string());
    sqlite3_step(st); sqlite3_finalize(st);
    if (status == "review") abuse::append_audit(db, 0, "referral_flagged", "account-" + std::to_string(new_user), reason);
}

inline bool has_pending_referral(sqlite3* db, long long account) {
    sqlite3_stmt* st = nullptr;
    sqlite3_prepare_v2(db, "SELECT 1 FROM referrals WHERE referred_id = ? AND status = 'pending'", -1, &st, nullptr);
    sqlite3_bind_int64(st, 1, account);
    bool yes = sqlite3_step(st) == SQLITE_ROW;
    sqlite3_finalize(st);
    return yes;
}

inline long long balance_cents(sqlite3* db, long long account) {
    sqlite3_stmt* st = nullptr;
    sqlite3_prepare_v2(db, "SELECT COALESCE(SUM(amount_cents), 0) FROM credits WHERE account_id = ?", -1, &st, nullptr);
    sqlite3_bind_int64(st, 1, account);
    long long v = sqlite3_step(st) == SQLITE_ROW ? sqlite3_column_int64(st, 0) : 0;
    sqlite3_finalize(st);
    return v;
}

inline int rewarded_this_month(sqlite3* db, long long referrer) {
    sqlite3_stmt* st = nullptr;
    sqlite3_prepare_v2(db, "SELECT COUNT(*) FROM referrals WHERE referrer_id = ? AND status = 'rewarded' AND rewarded_at >= ?", -1, &st, nullptr);
    sqlite3_bind_int64(st, 1, referrer);
    stripe::bind_text(st, 2, billing::cycle_start(api::now_epoch()));
    int n = sqlite3_step(st) == SQLITE_ROW ? sqlite3_column_int(st, 0) : 0;
    sqlite3_finalize(st);
    return n;
}

// The invited account's first paid invoice: release the reward once.
inline void reward_referral(sqlite3* db, long long account) {
    sqlite3_stmt* st = nullptr;
    sqlite3_prepare_v2(db, "SELECT id, referrer_id FROM referrals WHERE referred_id = ? AND status = 'pending'", -1, &st, nullptr);
    sqlite3_bind_int64(st, 1, account);
    long long id = 0, referrer = 0;
    if (sqlite3_step(st) == SQLITE_ROW) { id = sqlite3_column_int64(st, 0); referrer = sqlite3_column_int64(st, 1); }
    sqlite3_finalize(st);
    if (!id) return;
    std::string now = api::now_string();
    bool capped = rewarded_this_month(db, referrer) >= monthly_cap();
    jobs::exec(db, "BEGIN IMMEDIATE");
    sqlite3_prepare_v2(db, "UPDATE referrals SET status = ?, reason = ?, rewarded_at = ? WHERE id = ? AND status = 'pending'", -1, &st, nullptr);
    stripe::bind_text(st, 1, capped ? "capped" : "rewarded"); stripe::bind_text(st, 2, capped ? "monthly cap reached" : "");
    stripe::bind_text(st, 3, now); sqlite3_bind_int64(st, 4, id);
    sqlite3_step(st);
    bool won = sqlite3_changes(db) == 1;  // a repeated event changes nothing
    sqlite3_finalize(st);
    if (won && !capped) {
        sqlite3_prepare_v2(db, "INSERT INTO credits (account_id, amount_cents, reason, referral_id, created_at) VALUES (?, ?, 'referral', ?, ?)", -1, &st, nullptr);
        sqlite3_bind_int64(st, 1, referrer); sqlite3_bind_int64(st, 2, reward_cents()); sqlite3_bind_int64(st, 3, id);
        stripe::bind_text(st, 4, now);
        sqlite3_step(st); sqlite3_finalize(st);
    }
    jobs::exec(db, "COMMIT");
    if (!won) return;
    abuse::append_audit(db, 0, capped ? "referral_capped" : "referral_rewarded", "account-" + std::to_string(account), "referrer " + std::to_string(referrer));
    if (capped) return;
    // Best effort: also put the credit on the referrer's Stripe balance so the next invoice uses it.
    std::string customer;
    sqlite3_prepare_v2(db, "SELECT provider_customer_id FROM subscriptions WHERE account_id = ? AND provider_customer_id <> '' ORDER BY id DESC LIMIT 1", -1, &st, nullptr);
    sqlite3_bind_int64(st, 1, referrer);
    if (sqlite3_step(st) == SQLITE_ROW) customer = stripe::text(st, 0);
    sqlite3_finalize(st);
    if (!customer.empty() && stripe::enabled()) {
        std::string error;
        stripe::call("credit-customer", json{{"customer", customer}, {"amount_cents", reward_cents()}, {"description", "Crédito de indicação"}}, error);
    }
}

// ---- Platform badge (openspec: add-powered-by-badge) ----
inline bool badge_enabled() { return stripe::env_or("BADGE_ENABLED") == "true"; }

// The badge is shown on every paid-catalogue plan that does not include remove_badge. The internal legacy plan
// (existing accounts, no charge) never shows it.
inline bool badge_required(sqlite3* db, long long account) {
    billing::Entitlements e = billing::load_entitlements(db, account);
    if (!badge_enabled() || !e.has_subscription || e.plan_code == "legacy") return false;
    json features = json::parse(e.features_json, nullptr, false);
    return !(features.is_object() && features.value("remove_badge", false));
}

// Queues a re-render of each of the account's sites so the badge matches the current plan.
inline void queue_badge_refresh(sqlite3* db, long long account) {
    if (!badge_enabled()) return;
    sqlite3_stmt* st = nullptr;
    sqlite3_prepare_v2(db, "SELECT domain FROM user_sites WHERE user_id = ?", -1, &st, nullptr);
    sqlite3_bind_int64(st, 1, account);
    std::vector<std::string> sites;
    while (sqlite3_step(st) == SQLITE_ROW) sites.push_back(stripe::text(st, 0));
    sqlite3_finalize(st);
    for (const auto& site : sites) {
        sqlite3_prepare_v2(db, "INSERT INTO site_refresh (site_domain, custom_domain, action, created_at)"
                               " SELECT ?, '', 'badge', ? WHERE NOT EXISTS"
                               " (SELECT 1 FROM site_refresh WHERE site_domain = ? AND action = 'badge' AND status = 'pending')",
                           -1, &st, nullptr);
        stripe::bind_text(st, 1, site); stripe::bind_text(st, 2, api::now_string()); stripe::bind_text(st, 3, site);
        sqlite3_step(st); sqlite3_finalize(st);
    }
}

// The payload the engine stores in site.badge for this site's owner.
inline json badge_payload(sqlite3* db, const std::string& site_domain) {
    sqlite3_stmt* st = nullptr;
    sqlite3_prepare_v2(db, "SELECT user_id FROM user_sites WHERE domain = ? LIMIT 1", -1, &st, nullptr);
    stripe::bind_text(st, 1, site_domain);
    long long owner = sqlite3_step(st) == SQLITE_ROW ? sqlite3_column_int64(st, 0) : 0;
    sqlite3_finalize(st);
    if (!owner) return json{{"show", false}, {"ref", ""}};
    return json{{"show", badge_required(db, owner)}, {"ref", referrals_enabled() ? code_for(db, owner) : ""}};
}

// ---- Affiliates (openspec: add-affiliate-program) ----
inline bool affiliates_enabled() { return stripe::env_or("AFFILIATES_ENABLED") == "true"; }
inline int affiliate_percent() { int n = std::atoi(stripe::env_or("AFFILIATE_PERCENT", "20").c_str()); return n > 0 && n <= 100 ? n : 20; }
inline int affiliate_months() { int n = std::atoi(stripe::env_or("AFFILIATE_MONTHS", "12").c_str()); return n > 0 ? n : 12; }

inline long long affiliate_for_code(sqlite3* db, const std::string& code) {
    if (code.empty() || code.size() > 32) return 0;
    sqlite3_stmt* st = nullptr;
    sqlite3_prepare_v2(db, "SELECT user_id FROM affiliates WHERE code = ? AND status = 'approved'", -1, &st, nullptr);
    stripe::bind_text(st, 1, lower(code));
    long long id = sqlite3_step(st) == SQLITE_ROW ? sqlite3_column_int64(st, 0) : 0;
    sqlite3_finalize(st);
    return id;
}

// At registration: the first attribution wins (a referral link already used counts as the first), and an
// affiliate cannot be attributed their own account.
inline void attribute_affiliate(sqlite3* db, long long new_user, const std::string& email, const std::string& code) {
    if (!affiliates_enabled() || code.empty()) return;
    sqlite3_stmt* st = nullptr;
    sqlite3_prepare_v2(db, "SELECT 1 FROM referrals WHERE referred_id = ?", -1, &st, nullptr);
    sqlite3_bind_int64(st, 1, new_user);
    bool already = sqlite3_step(st) == SQLITE_ROW;
    sqlite3_finalize(st);
    long long affiliate = affiliate_for_code(db, code);
    if (already || !affiliate || affiliate == new_user) return;
    std::string other = stripe::account_email(db, affiliate);
    if (!email.empty() && !other.empty() && normalize_email(email) == normalize_email(other)) return;
    sqlite3_prepare_v2(db, "INSERT OR IGNORE INTO affiliate_attributions (referred_id, affiliate_id, created_at) VALUES (?, ?, ?)", -1, &st, nullptr);
    sqlite3_bind_int64(st, 1, new_user); sqlite3_bind_int64(st, 2, affiliate); stripe::bind_text(st, 3, api::now_string());
    sqlite3_step(st); sqlite3_finalize(st);
}

// A paid invoice of an attributed account earns one commission, while inside the commission period.
inline void accrue_commission(sqlite3* db, long long account, const std::string& invoice, long long amount_cents) {
    if (!affiliates_enabled() || invoice.empty()) return;
    sqlite3_stmt* st = nullptr;
    sqlite3_prepare_v2(db, "SELECT a.affiliate_id FROM affiliate_attributions a JOIN affiliates f ON f.user_id = a.affiliate_id"
                           " WHERE a.referred_id = ? AND f.status = 'approved' AND datetime('now') <= datetime(a.created_at, '+' || ? || ' months')",
                       -1, &st, nullptr);
    sqlite3_bind_int64(st, 1, account); sqlite3_bind_int(st, 2, affiliate_months());
    long long affiliate = sqlite3_step(st) == SQLITE_ROW ? sqlite3_column_int64(st, 0) : 0;
    sqlite3_finalize(st);
    if (!affiliate) return;
    std::string now = api::now_string();
    sqlite3_prepare_v2(db, "INSERT OR IGNORE INTO commissions (affiliate_id, referred_id, provider_invoice_id, kind, amount_cents, month, created_at)"
                           " VALUES (?, ?, ?, 'commission', ?, ?, ?)", -1, &st, nullptr);
    sqlite3_bind_int64(st, 1, affiliate); sqlite3_bind_int64(st, 2, account); stripe::bind_text(st, 3, invoice);
    sqlite3_bind_int64(st, 4, amount_cents * affiliate_percent() / 100); stripe::bind_text(st, 5, now.substr(0, 7)); stripe::bind_text(st, 6, now);
    sqlite3_step(st); sqlite3_finalize(st);
}

// A refund offsets the commission of that invoice, once.
inline void on_invoice_refunded(sqlite3* db, const std::string& invoice) {
    if (!affiliates_enabled() || invoice.empty()) return;
    std::string now = api::now_string();
    sqlite3_stmt* st = nullptr;
    sqlite3_prepare_v2(db, "INSERT OR IGNORE INTO commissions (affiliate_id, referred_id, provider_invoice_id, kind, amount_cents, month, created_at)"
                           " SELECT affiliate_id, referred_id, provider_invoice_id, 'reversal', -amount_cents, ?, ? FROM commissions"
                           " WHERE provider_invoice_id = ? AND kind = 'commission'", -1, &st, nullptr);
    stripe::bind_text(st, 1, now.substr(0, 7)); stripe::bind_text(st, 2, now); stripe::bind_text(st, 3, invoice);
    sqlite3_step(st); sqlite3_finalize(st);
}

inline void on_invoice_paid(sqlite3* db, long long account, const std::string& provider_invoice_id, long long amount_cents) {
    if (referrals_enabled()) reward_referral(db, account);
    accrue_commission(db, account, provider_invoice_id, amount_cents);
}

// ---- Marketing pages and gallery (openspec: add-segment-seo-pages) ----
inline std::string marketing_dir() {
    std::string engine = api::engine_dir();
    return engine.empty() ? "" : engine + "/output/.marketing";
}

// Public paths served from the generated marketing directory.
inline bool marketing_path(const std::string& path) {
    return path == "/segmentos" || path == "/guias" || path == "/galeria" || path == "/sitemap-marketing.xml" ||
           path.rfind("/segmentos/", 0) == 0 || path.rfind("/guias/", 0) == 0 || path.rfind("/galeria/", 0) == 0;
}

// Rebuilds the pages. The gallery lists only sites whose owner opted in, that exist on disk and are not suspended.
inline bool rebuild_marketing(sqlite3* db) {
    std::string engine = api::engine_dir(), out = marketing_dir();
    if (engine.empty()) return false;
    json gallery = json::array();
    sqlite3_stmt* st = nullptr;
    sqlite3_prepare_v2(db, "SELECT g.site_domain, s.name, s.template FROM site_gallery g JOIN user_sites s ON s.domain = g.site_domain"
                           " WHERE g.optin = 1 ORDER BY g.updated_at DESC LIMIT 200", -1, &st, nullptr);
    std::vector<std::array<std::string, 3>> rows;
    while (sqlite3_step(st) == SQLITE_ROW) rows.push_back({stripe::text(st, 0), stripe::text(st, 1), stripe::text(st, 2)});
    sqlite3_finalize(st);
    for (const auto& r : rows) {
        if (abuse::is_suspended(db, r[0]) || !api::valid_domain(r[0]) ||
            !std::filesystem::is_regular_file(engine + "/output/" + r[0] + "/index.html")) continue;
        gallery.push_back({{"domain", r[0]}, {"title", r[1]}, {"template", r[2]}});
    }
    int rc = -1;
    api::run_process({"python3", engine + "/segment_pages.py", "build", "--output", out}, 60, rc, 64 * 1024, json{{"gallery", gallery}}.dump());
    return rc == 0;
}

}  // namespace growth
