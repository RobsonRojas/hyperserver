#pragma once

// Growth programs that hang off sign-up and payments (openspec: add-referral-program).
//
// A referral is created when an account registers with a referral code. The reward is released only when
// the invited account's first invoice is paid, exactly once, and never for a self-referral.

#include <openssl/rand.h>
#include <openssl/sha.h>

#include <algorithm>
#include <array>
#include <filesystem>
#include <vector>
#include <cctype>
#include <string>

#include "abuse.h"
#include "domain_verify.h"
#include "api.h"
#include "store.h"
#include "billing.h"
#include "jobs.h"
#include "models.h"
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
inline std::string code_for(store::Handle db, long long user) {
    store::Stmt st;
    st.prepare(db, "SELECT code FROM referral_codes WHERE user_id = ?");
    st.bind(1, user);
    std::string code = st.row() ? stripe::text(st, 0) : "";
    st.finalize();
    for (int attempt = 0; code.empty() && attempt < 5; ++attempt) {
        std::string candidate = random_code();
        st.prepare(db, store::sql::insert_ignore("referral_codes (user_id, code, created_at) VALUES (?, ?, ?)"));
        st.bind(1, user); stripe::bind_text(st, 2, candidate); stripe::bind_text(st, 3, api::now_string());
        st.run(); st.finalize();
        st.prepare(db, "SELECT code FROM referral_codes WHERE user_id = ?");
        st.bind(1, user);
        code = st.row() ? stripe::text(st, 0) : "";
        st.finalize();
    }
    return code;
}

inline long long user_for_code(store::Handle db, const std::string& code) {
    if (code.empty() || code.size() > 32) return 0;
    store::Stmt st;
    st.prepare(db, "SELECT user_id FROM referral_codes WHERE code = ?");
    stripe::bind_text(st, 1, lower(code));
    long long id = st.row() ? st.i64(0) : 0;
    st.finalize();
    return id;
}

// Called at registration. An unknown code, or the program being off, leaves the account unattributed.
inline void attribute_signup(store::Handle db, long long new_user, const std::string& email, const std::string& code) {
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
    store::Stmt st;
    st.prepare(db, store::sql::insert_ignore("referrals (referrer_id, referred_id, code, status, reason, created_at)"
                           " VALUES (?, ?, ?, ?, ?, ?)"));
    st.bind(1, referrer); st.bind(2, new_user);
    stripe::bind_text(st, 3, lower(code)); stripe::bind_text(st, 4, status); stripe::bind_text(st, 5, reason);
    stripe::bind_text(st, 6, api::now_string());
    st.run(); st.finalize();
    if (status == "review") abuse::append_audit(db, 0, "referral_flagged", "account-" + std::to_string(new_user), reason);
}

inline bool has_pending_referral(store::Handle db, long long account) {
    store::Stmt st;
    st.prepare(db, "SELECT 1 FROM referrals WHERE referred_id = ? AND status = 'pending'");
    st.bind(1, account);
    bool yes = st.row();
    st.finalize();
    return yes;
}

inline long long balance_cents(store::Handle db, long long account) {
    store::Stmt st;
    st.prepare(db, "SELECT COALESCE(SUM(amount_cents), 0) FROM credits WHERE account_id = ?");
    st.bind(1, account);
    long long v = st.row() ? st.i64(0) : 0;
    st.finalize();
    return v;
}

inline int rewarded_this_month(store::Handle db, long long referrer) {
    store::Stmt st;
    st.prepare(db, "SELECT COUNT(*) FROM referrals WHERE referrer_id = ? AND status = 'rewarded' AND rewarded_at >= ?");
    st.bind(1, referrer);
    stripe::bind_text(st, 2, billing::cycle_start(api::now_epoch()));
    int n = st.row() ? st.i32(0) : 0;
    st.finalize();
    return n;
}

inline void reward_referral(store::Handle db, long long account, const std::string& invoice = "");

// ---- Card fingerprint as a fraud signal (openspec: complete-referral-lifecycle) ----
// One provider call per paying account, ever: the hash of the fingerprint of its first charge is kept, never the fingerprint.
inline std::string sha256_hex(const std::string& in) {
    unsigned char out[SHA256_DIGEST_LENGTH];
    SHA256(reinterpret_cast<const unsigned char*>(in.data()), in.size(), out);
    return stripe::hex(out, sizeof(out));
}

inline std::string card_hash_of(store::Handle db, long long account) {
    store::Stmt st;
    st.prepare(db, "SELECT card_hash FROM account_cards WHERE account_id = ?");
    st.bind(1, account);
    std::string h = st.row() ? stripe::text(st, 0) : "";
    st.finalize();
    return h;
}

inline std::string ensure_card_hash(store::Handle db, long long account, const std::string& charge_id) {
    std::string known = card_hash_of(db, account);
    if (!known.empty() || charge_id.empty() || !stripe::enabled()) return known;
    std::string error;
    json charge = stripe::call("get-charge", json{{"id", charge_id}}, error);
    std::string fingerprint = charge.value("fingerprint", "");
    if (fingerprint.empty()) return "";
    known = sha256_hex(fingerprint);
    store::Stmt st;
    st.prepare(db, store::sql::insert_ignore("account_cards (account_id, card_hash, created_at) VALUES (?, ?, ?)"));
    st.bind(1, account); stripe::bind_text(st, 2, known); stripe::bind_text(st, 3, api::now_string());
    st.run(); st.finalize();
    return known;
}

// A pending referral whose invited account pays with the referrer's card goes to review instead of being rewarded.
inline bool flag_shared_card(store::Handle db, long long account) {
    store::Stmt st;
    st.prepare(db, "SELECT id, referrer_id FROM referrals WHERE referred_id = ? AND status = 'pending'");
    st.bind(1, account);
    long long id = 0, referrer = 0;
    if (st.row()) { id = st.i64(0); referrer = st.i64(1); }
    st.finalize();
    if (!id) return false;
    std::string mine = card_hash_of(db, account), theirs = card_hash_of(db, referrer);
    if (mine.empty() || theirs.empty() || mine != theirs) return false;
    st.prepare(db, "UPDATE referrals SET status = 'review', reason = 'same card' WHERE id = ? AND status = 'pending'");
    st.bind(1, id);
    st.run(); st.finalize();
    abuse::append_audit(db, 0, "referral_flagged", "account-" + std::to_string(account), "same card");
    return true;
}

// The refunded invoice is the one that triggered a reward: offset it once, with a ledger entry.
inline void reverse_referral(store::Handle db, const std::string& invoice) {
    if (invoice.empty()) return;
    store::Stmt st;
    st.prepare(db, "SELECT id, referrer_id FROM referrals WHERE reward_invoice = ? AND status = 'rewarded'");
    stripe::bind_text(st, 1, invoice);
    long long id = 0, referrer = 0;
    if (st.row()) { id = st.i64(0); referrer = st.i64(1); }
    st.finalize();
    if (!id) return;
    std::string now = api::now_string();
    store::begin_write(db);
    st.prepare(db, store::sql::insert_ignore("credits (account_id, amount_cents, reason, referral_id, created_at)"
                           " SELECT account_id, -amount_cents, 'referral_reversal', referral_id, ? FROM credits WHERE referral_id = ? AND reason = 'referral'"));
    stripe::bind_text(st, 1, now); st.bind(2, id);
    st.run();
    bool wrote = store::changes(db) == 1;
    st.finalize();
    st.prepare(db, "UPDATE referrals SET status = 'reversed', reason = 'invoice refunded' WHERE id = ? AND status = 'rewarded'");
    st.bind(1, id);
    st.run(); st.finalize();
    store::commit(db);
    if (wrote) abuse::append_audit(db, 0, "referral_reversed", "referral-" + std::to_string(id), "referrer " + std::to_string(referrer));
}

// Releases a referral that was held in review. Approving grants the reward at once when the invited account paid.
inline bool resolve_review(store::Handle db, long long referral_id, bool approve) {
    store::Stmt st;
    st.prepare(db, "SELECT referred_id FROM referrals WHERE id = ? AND status = 'review'");
    st.bind(1, referral_id);
    long long referred = st.row() ? st.i64(0) : 0;
    st.finalize();
    if (!referred) return false;
    st.prepare(db, "UPDATE referrals SET status = ?, reason = ? WHERE id = ? AND status = 'review'");
    stripe::bind_text(st, 1, approve ? "pending" : "rejected"); stripe::bind_text(st, 2, approve ? "approved by an administrator" : "rejected by an administrator");
    st.bind(3, referral_id);
    st.run(); st.finalize();
    if (approve) {
        std::string invoice;
        st.prepare(db, "SELECT provider_invoice_id FROM invoices WHERE account_id = ? AND status = 'paid' ORDER BY id LIMIT 1");
        st.bind(1, referred);
        if (st.row()) invoice = stripe::text(st, 0);
        st.finalize();
        if (!invoice.empty()) reward_referral(db, referred, invoice);
    }
    return true;
}

// The invited account's first paid invoice: release the reward once.
inline void reward_referral(store::Handle db, long long account, const std::string& invoice) {
    store::Stmt st;
    st.prepare(db, "SELECT id, referrer_id FROM referrals WHERE referred_id = ? AND status = 'pending'");
    st.bind(1, account);
    long long id = 0, referrer = 0;
    if (st.row()) { id = st.i64(0); referrer = st.i64(1); }
    st.finalize();
    if (!id) return;
    std::string now = api::now_string();
    bool capped = rewarded_this_month(db, referrer) >= monthly_cap();
    store::begin_write(db);
    st.prepare(db, "UPDATE referrals SET status = ?, reason = ?, rewarded_at = ?, reward_invoice = ? WHERE id = ? AND status = 'pending'");
    stripe::bind_text(st, 1, capped ? "capped" : "rewarded"); stripe::bind_text(st, 2, capped ? "monthly cap reached" : "");
    stripe::bind_text(st, 3, now); stripe::bind_text(st, 4, invoice); st.bind(5, id);
    st.run();
    bool won = store::changes(db) == 1;  // a repeated event changes nothing
    st.finalize();
    if (won && !capped) {
        st.prepare(db, "INSERT INTO credits (account_id, amount_cents, reason, referral_id, created_at) VALUES (?, ?, 'referral', ?, ?)");
        st.bind(1, referrer); st.bind(2, reward_cents()); st.bind(3, id);
        stripe::bind_text(st, 4, now);
        st.run(); st.finalize();
    }
    store::commit(db);
    if (!won) return;
    abuse::append_audit(db, 0, capped ? "referral_capped" : "referral_rewarded", "account-" + std::to_string(account), "referrer " + std::to_string(referrer));
    if (capped) return;
    // Best effort: also put the credit on the referrer's Stripe balance so the next invoice uses it.
    std::string customer;
    st.prepare(db, "SELECT provider_customer_id FROM subscriptions WHERE account_id = ? AND provider_customer_id <> '' ORDER BY id DESC LIMIT 1");
    st.bind(1, referrer);
    if (st.row()) customer = stripe::text(st, 0);
    st.finalize();
    if (!customer.empty() && stripe::enabled()) {
        std::string error;
        stripe::call("credit-customer", json{{"customer", customer}, {"amount_cents", reward_cents()}, {"description", "Crédito de indicação"}}, error);
    }
}

// ---- Platform badge (openspec: add-powered-by-badge) ----
inline bool badge_enabled() { return stripe::env_or("BADGE_ENABLED") == "true"; }

// The badge is shown on every paid-catalogue plan that does not include remove_badge. The internal legacy plan
// (existing accounts, no charge) never shows it.
inline bool badge_required(store::Handle db, long long account) {
    billing::Entitlements e = billing::load_entitlements(db, account);
    if (!badge_enabled() || !e.has_subscription || e.plan_code == "legacy") return false;
    json features = json::parse(e.features_json, nullptr, false);
    return !(features.is_object() && features.value("remove_badge", false));
}

// Queues a re-render of each of the account's sites so the badge matches the current plan.
inline void queue_badge_refresh(store::Handle db, long long account) {
    if (!badge_enabled()) return;
    store::Stmt st;
    st.prepare(db, "SELECT domain FROM user_sites WHERE user_id = ?");
    st.bind(1, account);
    std::vector<std::string> sites;
    while (st.row()) sites.push_back(stripe::text(st, 0));
    st.finalize();
    for (const auto& site : sites) {
        st.prepare(db, "INSERT INTO site_refresh (site_domain, custom_domain, action, created_at)"
                               " SELECT ?, '', 'badge', ? WHERE NOT EXISTS"
                               " (SELECT 1 FROM site_refresh WHERE site_domain = ? AND action = 'badge' AND status = 'pending')");
        stripe::bind_text(st, 1, site); stripe::bind_text(st, 2, api::now_string()); stripe::bind_text(st, 3, site);
        st.run(); st.finalize();
    }
}

// The payload the engine stores in site.badge for this site's owner.
inline json badge_payload(store::Handle db, const std::string& site_domain) {
    store::Stmt st;
    st.prepare(db, "SELECT user_id FROM user_sites WHERE domain = ? LIMIT 1");
    stripe::bind_text(st, 1, site_domain);
    long long owner = st.row() ? st.i64(0) : 0;
    st.finalize();
    if (!owner) return json{{"show", false}, {"ref", ""}};
    return json{{"show", badge_required(db, owner)}, {"ref", referrals_enabled() ? code_for(db, owner) : ""}};
}

// ---- Affiliates (openspec: add-affiliate-program) ----
inline bool affiliates_enabled() { return stripe::env_or("AFFILIATES_ENABLED") == "true"; }
inline int affiliate_percent() { int n = std::atoi(stripe::env_or("AFFILIATE_PERCENT", "20").c_str()); return n > 0 && n <= 100 ? n : 20; }
inline int affiliate_months() { int n = std::atoi(stripe::env_or("AFFILIATE_MONTHS", "12").c_str()); return n > 0 ? n : 12; }

inline long long affiliate_for_code(store::Handle db, const std::string& code) {
    if (code.empty() || code.size() > 32) return 0;
    store::Stmt st;
    st.prepare(db, "SELECT user_id FROM affiliates WHERE code = ? AND status = 'approved'");
    stripe::bind_text(st, 1, lower(code));
    long long id = st.row() ? st.i64(0) : 0;
    st.finalize();
    return id;
}

// At registration: the first attribution wins (a referral link already used counts as the first), and an
// affiliate cannot be attributed their own account.
inline void attribute_affiliate(store::Handle db, long long new_user, const std::string& email, const std::string& code) {
    if (!affiliates_enabled() || code.empty()) return;
    store::Stmt st;
    st.prepare(db, "SELECT 1 FROM referrals WHERE referred_id = ?");
    st.bind(1, new_user);
    bool already = st.row();
    st.finalize();
    long long affiliate = affiliate_for_code(db, code);
    if (already || !affiliate || affiliate == new_user) return;
    std::string other = stripe::account_email(db, affiliate);
    if (!email.empty() && !other.empty() && normalize_email(email) == normalize_email(other)) return;
    st.prepare(db, store::sql::insert_ignore("affiliate_attributions (referred_id, affiliate_id, created_at) VALUES (?, ?, ?)"));
    st.bind(1, new_user); st.bind(2, affiliate); stripe::bind_text(st, 3, api::now_string());
    st.run(); st.finalize();
}

// A paid invoice of an attributed account earns one commission, while inside the commission period.
inline void accrue_commission(store::Handle db, long long account, const std::string& invoice, long long amount_cents) {
    if (!affiliates_enabled() || invoice.empty()) return;
    store::Stmt st;
    st.prepare(db, "SELECT a.affiliate_id FROM affiliate_attributions a JOIN affiliates f ON f.user_id = a.affiliate_id"
                           " WHERE a.referred_id = ? AND f.status = 'approved' AND " + store::sql::now() + " <= " + store::sql::plus_months("a.created_at", "?") + "");
    st.bind(1, account); st.bind(2, affiliate_months());
    long long affiliate = st.row() ? st.i64(0) : 0;
    st.finalize();
    if (!affiliate) return;
    std::string now = api::now_string();
    st.prepare(db, store::sql::insert_ignore("commissions (affiliate_id, referred_id, provider_invoice_id, kind, amount_cents, month, created_at)"
                           " VALUES (?, ?, ?, 'commission', ?, ?, ?)"));
    st.bind(1, affiliate); st.bind(2, account); stripe::bind_text(st, 3, invoice);
    st.bind(4, amount_cents * affiliate_percent() / 100); stripe::bind_text(st, 5, now.substr(0, 7)); stripe::bind_text(st, 6, now);
    st.run(); st.finalize();
}

// A refund offsets the commission of that invoice, once.
inline void reverse_commission(store::Handle db, const std::string& invoice) {
    if (!affiliates_enabled() || invoice.empty()) return;
    std::string now = api::now_string();
    store::Stmt st;
    st.prepare(db, store::sql::insert_ignore("commissions (affiliate_id, referred_id, provider_invoice_id, kind, amount_cents, month, created_at)"
                           " SELECT affiliate_id, referred_id, provider_invoice_id, 'reversal', -amount_cents, ?, ? FROM commissions"
                           " WHERE provider_invoice_id = ? AND kind = 'commission'"));
    stripe::bind_text(st, 1, now.substr(0, 7)); stripe::bind_text(st, 2, now); stripe::bind_text(st, 3, invoice);
    st.run(); st.finalize();
}

inline void on_invoice_refunded(store::Handle db, const std::string& invoice) {
    reverse_referral(db, invoice);
    reverse_commission(db, invoice);
}

inline void on_invoice_paid(store::Handle db, long long account, const std::string& provider_invoice_id, long long amount_cents,
                            const std::string& charge_id) {
    if (referrals_enabled()) {
        ensure_card_hash(db, account, charge_id);
        if (!flag_shared_card(db, account)) reward_referral(db, account, provider_invoice_id);
    }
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

// A host with its own site (a verified custom domain, or a platform subdomain with an output folder) keeps every
// path for that site, so the platform's marketing pages are never served over a customer's pages.
template <class Storage>
inline bool host_serves_own_site(Storage& db, const std::string& host, const std::string& engine_dir) {
    if (host.empty()) return false;
    if (!db.template get_all<CustomDomain>(orm::where(orm::c(&CustomDomain::domain) == host)).empty()) return true;
    std::string apex = domain_verify::www_alias_apex(host);
    if (!apex.empty() &&
        !db.template get_all<CustomDomain>(orm::where(orm::c(&CustomDomain::domain) == apex)).empty()) return true;
    return api::valid_domain(host) && !engine_dir.empty() && std::filesystem::is_directory(engine_dir + "/output/" + host);
}

// Rebuilds the pages. The gallery lists only sites whose owner opted in, that exist on disk and are not suspended.
inline bool rebuild_marketing(store::Handle db) {
    std::string engine = api::engine_dir(), out = marketing_dir();
    if (engine.empty()) return false;
    json gallery = json::array();
    store::Stmt st;
    st.prepare(db, "SELECT g.site_domain, s.name, s.template FROM site_gallery g JOIN user_sites s ON s.domain = g.site_domain"
                           " WHERE g.optin = 1 ORDER BY g.updated_at DESC LIMIT 200");
    std::vector<std::array<std::string, 3>> rows;
    while (st.row()) rows.push_back({stripe::text(st, 0), stripe::text(st, 1), stripe::text(st, 2)});
    st.finalize();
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
