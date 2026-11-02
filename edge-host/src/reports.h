#pragma once

// Monthly site report e-mail (openspec: add-monthly-site-report).
//
// For each published site, once per calendar month, the owner gets visits, top pages and contact requests of the
// previous month compared with the month before. A report_sends row per (site, month) makes the job idempotent;
// failed deliveries are retried on the next run, up to 5 attempts. Sites with no activity get a short message,
// at most once every three months. The owner can opt out by site, and every report carries a one-click link.

#include <openssl/crypto.h>
#include <openssl/evp.h>
#include <openssl/hmac.h>

#include <ctime>
#include <filesystem>
#include <string>
#include <vector>

#include "analytics.h"
#include "api.h"
#include "jobs.h"
#include "stripe.h"

namespace reports {

inline bool enabled() { return stripe::env_or("SITE_REPORT_ENABLED") == "true"; }
inline int batch_size() { int n = std::atoi(stripe::env_or("SITE_REPORT_BATCH", "50").c_str()); return n > 0 ? n : 50; }
inline std::string platform_url() { return stripe::env_or("PLATFORM_URL", "https://ideiasemacao.com.br"); }

// Unsubscribe token: HMAC of the site under a key derived from DEPLOY_SECRET. No login needed to use it.
inline std::string unsubscribe_token(const std::string& site) {
    const char* secret = std::getenv("DEPLOY_SECRET");
    if (!secret || !*secret) return "";
    static const char* label = "report-unsubscribe-v1";
    unsigned char key[EVP_MAX_MD_SIZE], mac[EVP_MAX_MD_SIZE];
    unsigned int key_len = 0, mac_len = 0;
    HMAC(EVP_sha256(), secret, static_cast<int>(std::strlen(secret)), reinterpret_cast<const unsigned char*>(label), std::strlen(label), key, &key_len);
    HMAC(EVP_sha256(), key, static_cast<int>(key_len), reinterpret_cast<const unsigned char*>(site.data()), site.size(), mac, &mac_len);
    return stripe::hex(mac, mac_len);
}

inline bool token_valid(const std::string& site, const std::string& given) {
    std::string expected = unsubscribe_token(site);
    return !expected.empty() && given.size() == expected.size() && CRYPTO_memcmp(given.data(), expected.data(), given.size()) == 0;
}

struct Month {
    std::string label;        // YYYY-MM
    long long from_day = 0;   // UTC day numbers, inclusive
    long long to_day = 0;
    std::string from_text, to_text;  // 'YYYY-MM-DD' bounds for created_at comparisons (to exclusive)
};

// The calendar month that is `back` months before the month of `now` (back = 1: the previous month).
inline Month month_before(long long now, int back) {
    std::time_t t = static_cast<std::time_t>(now);
    std::tm tm{};
    gmtime_r(&t, &tm);
    int year = tm.tm_year + 1900, mon = tm.tm_mon + 1 - back;
    while (mon < 1) { mon += 12; --year; }
    auto first = [](int y, int m) {
        std::tm c{}; c.tm_year = y - 1900; c.tm_mon = m - 1; c.tm_mday = 1;
        return static_cast<long long>(timegm(&c));
    };
    int ny = year, nm = mon + 1;
    if (nm > 12) { nm = 1; ++ny; }
    Month m;
    char buf[16];
    std::snprintf(buf, sizeof(buf), "%04d-%02d", year, mon); m.label = buf;
    m.from_day = first(year, mon) / 86400;
    m.to_day = first(ny, nm) / 86400 - 1;
    std::snprintf(buf, sizeof(buf), "%04d-%02d-01", year, mon); m.from_text = buf;
    std::snprintf(buf, sizeof(buf), "%04d-%02d-01", ny, nm); m.to_text = buf;
    return m;
}

struct Summary {
    long long views = 0, visitors = 0, contacts = 0;
    std::vector<std::pair<std::string, long long>> top_pages;
};

// Daily rows win for the days they cover. Days not consolidated yet are counted from the raw events, so the last day of
// the month is never missing when the job runs on the first (the raw events are kept for 48 hours).
inline Summary summarize(sqlite3* db, const std::string& site, const Month& m) {
    Summary s;
    sqlite3_stmt* st = nullptr;
    const char* not_rolled = " AND day NOT IN (SELECT DISTINCT day FROM analytics_daily WHERE site_domain = ?)";
    sqlite3_prepare_v2(db, "SELECT COALESCE(SUM(views), 0), COALESCE(SUM(visitors), 0) FROM analytics_daily WHERE site_domain = ? AND day BETWEEN ? AND ?", -1, &st, nullptr);
    stripe::bind_text(st, 1, site); sqlite3_bind_int64(st, 2, m.from_day); sqlite3_bind_int64(st, 3, m.to_day);
    if (sqlite3_step(st) == SQLITE_ROW) { s.views = sqlite3_column_int64(st, 0); s.visitors = sqlite3_column_int64(st, 1); }
    sqlite3_finalize(st);
    sqlite3_prepare_v2(db, (std::string("SELECT COUNT(*) FROM analytics_events WHERE site_domain = ? AND day BETWEEN ? AND ?") + not_rolled).c_str(), -1, &st, nullptr);
    stripe::bind_text(st, 1, site); sqlite3_bind_int64(st, 2, m.from_day); sqlite3_bind_int64(st, 3, m.to_day); stripe::bind_text(st, 4, site);
    if (sqlite3_step(st) == SQLITE_ROW) s.views += sqlite3_column_int64(st, 0);
    sqlite3_finalize(st);
    sqlite3_prepare_v2(db, (std::string("SELECT COALESCE(SUM(v), 0) FROM (SELECT COUNT(DISTINCT visitor_hash) v FROM analytics_events"
                                        " WHERE site_domain = ? AND day BETWEEN ? AND ?") + not_rolled + " GROUP BY day)").c_str(), -1, &st, nullptr);
    stripe::bind_text(st, 1, site); sqlite3_bind_int64(st, 2, m.from_day); sqlite3_bind_int64(st, 3, m.to_day); stripe::bind_text(st, 4, site);
    if (sqlite3_step(st) == SQLITE_ROW) s.visitors += sqlite3_column_int64(st, 0);
    sqlite3_finalize(st);
    sqlite3_prepare_v2(db, (std::string("SELECT path, SUM(n) v FROM (SELECT path, views n FROM analytics_daily WHERE site_domain = ? AND day BETWEEN ? AND ?"
                                        " UNION ALL SELECT path, 1 FROM analytics_events WHERE site_domain = ? AND day BETWEEN ? AND ?") + not_rolled +
                            ") GROUP BY path ORDER BY v DESC LIMIT 3").c_str(), -1, &st, nullptr);
    stripe::bind_text(st, 1, site); sqlite3_bind_int64(st, 2, m.from_day); sqlite3_bind_int64(st, 3, m.to_day);
    stripe::bind_text(st, 4, site); sqlite3_bind_int64(st, 5, m.from_day); sqlite3_bind_int64(st, 6, m.to_day); stripe::bind_text(st, 7, site);
    while (sqlite3_step(st) == SQLITE_ROW) s.top_pages.emplace_back(stripe::text(st, 0), sqlite3_column_int64(st, 1));
    sqlite3_finalize(st);
    sqlite3_prepare_v2(db, "SELECT COUNT(*) FROM leads WHERE site_domain = ? AND created_at >= ? AND created_at < ?", -1, &st, nullptr);
    stripe::bind_text(st, 1, site); stripe::bind_text(st, 2, m.from_text); stripe::bind_text(st, 3, m.to_text);
    if (sqlite3_step(st) == SQLITE_ROW) s.contacts = sqlite3_column_int64(st, 0);
    sqlite3_finalize(st);
    return s;
}

inline std::string change_text(long long now_value, long long before) {
    if (before <= 0) return now_value > 0 ? "(sem dados no mês anterior)" : "";
    long long pct = (now_value - before) * 100 / before;
    return std::string("(") + (pct >= 0 ? "+" : "") + std::to_string(pct) + "% em relação ao mês anterior)";
}

inline std::string month_name_pt(const std::string& label) {
    static const char* names[] = {"janeiro", "fevereiro", "março", "abril", "maio", "junho", "julho", "agosto", "setembro", "outubro", "novembro", "dezembro"};
    int mon = std::atoi(label.substr(5, 2).c_str());
    return std::string(names[(mon + 11) % 12]) + " de " + label.substr(0, 4);
}

inline std::string unsubscribe_url(const std::string& site) {
    return platform_url() + "/api/reports/unsubscribe/" + site + "/" + unsubscribe_token(site);
}

inline std::string build_body(const std::string& site_name, const std::string& site, const Month& month, const Summary& now_s,
                              const Summary& before, bool brief) {
    std::string link = unsubscribe_url(site);
    std::string body = "Olá!\n\n";
    if (brief) {
        body += "Seu site \"" + site_name + "\" não teve visitas nem contatos em " + month_name_pt(month.label) + ".\n"
                "Dica: divulgue o endereço do site no WhatsApp, no Instagram e no Perfil da Empresa no Google para atrair visitantes.\n";
    } else {
        body += "Resumo de " + month_name_pt(month.label) + " do site \"" + site_name + "\":\n\n"
                "- Visualizações: " + std::to_string(now_s.views) + " " + change_text(now_s.views, before.views) + "\n"
                "- Visitantes: " + std::to_string(now_s.visitors) + " " + change_text(now_s.visitors, before.visitors) + "\n"
                "- Contatos recebidos pelo formulário: " + std::to_string(now_s.contacts) + " " + change_text(now_s.contacts, before.contacts) + "\n";
        if (!now_s.top_pages.empty()) {
            body += "\nPáginas mais vistas:\n";
            for (const auto& p : now_s.top_pages) body += "- " + p.first + ": " + std::to_string(p.second) + "\n";
        }
    }
    body += "\nPara parar de receber este relatório deste site, abra: " + link + "\n";
    return body;
}

inline bool owner_opted_out(sqlite3* db, const std::string& site) {
    sqlite3_stmt* st = nullptr;
    sqlite3_prepare_v2(db, "SELECT 1 FROM site_report_optout WHERE site_domain = ?", -1, &st, nullptr);
    stripe::bind_text(st, 1, site);
    bool yes = sqlite3_step(st) == SQLITE_ROW;
    sqlite3_finalize(st);
    return yes;
}

struct RunCounts { int sent = 0, skipped = 0, failed = 0; };

// One pass for the month before `now`. Safe to run any number of times.
inline RunCounts run_monthly(sqlite3* db, long long now) {
    RunCounts counts;
    if (!enabled()) return counts;
    std::string engine = api::engine_dir();
    if (engine.empty()) return counts;
    Month month = month_before(now, 1), previous = month_before(now, 2);
    struct Site { std::string domain, name, email; };
    std::vector<Site> sites;
    sqlite3_stmt* st = nullptr;
    sqlite3_prepare_v2(db,
        "SELECT s.domain, s.name, u.email FROM user_sites s JOIN users u ON u.id = s.user_id"
        " WHERE COALESCE(u.email, '') <> '' AND NOT EXISTS (SELECT 1 FROM report_sends r WHERE r.site_domain = s.domain AND r.month = ?"
        " AND (r.status IN ('sent', 'skipped') OR r.attempts >= 5)) ORDER BY s.id LIMIT ?", -1, &st, nullptr);
    stripe::bind_text(st, 1, month.label); sqlite3_bind_int(st, 2, batch_size());
    while (sqlite3_step(st) == SQLITE_ROW) sites.push_back({stripe::text(st, 0), stripe::text(st, 1), stripe::text(st, 2)});
    sqlite3_finalize(st);
    std::string stamp = api::now_string();
    for (const auto& site : sites) {
        auto record = [&](const std::string& status, const std::string& kind, bool attempt) {
            sqlite3_prepare_v2(db, "INSERT INTO report_sends (site_domain, month, status, kind, attempts, sent_at, created_at) VALUES (?, ?, ?, ?, ?, ?, ?)"
                                   " ON CONFLICT (site_domain, month) DO UPDATE SET status = excluded.status, kind = excluded.kind,"
                                   " attempts = attempts + ?, sent_at = excluded.sent_at", -1, &st, nullptr);
            stripe::bind_text(st, 1, site.domain); stripe::bind_text(st, 2, month.label); stripe::bind_text(st, 3, status);
            stripe::bind_text(st, 4, kind); sqlite3_bind_int(st, 5, attempt ? 1 : 0);
            stripe::bind_text(st, 6, status == "sent" ? stamp : ""); stripe::bind_text(st, 7, stamp); sqlite3_bind_int(st, 8, attempt ? 1 : 0);
            sqlite3_step(st); sqlite3_finalize(st);
        };
        if (owner_opted_out(db, site.domain) || !std::filesystem::is_directory(engine + "/output/" + site.domain)) {
            record("skipped", "full", false); ++counts.skipped; continue;
        }
        Summary current = summarize(db, site.domain, month), before = summarize(db, site.domain, previous);
        bool brief = current.views == 0 && current.contacts == 0;
        if (brief) {
            // A short message at most once every three months.
            sqlite3_prepare_v2(db, "SELECT 1 FROM report_sends WHERE site_domain = ? AND status = 'sent' AND sent_at >= datetime(?, '-90 days')", -1, &st, nullptr);
            stripe::bind_text(st, 1, site.domain); stripe::bind_text(st, 2, stamp);
            bool recent = sqlite3_step(st) == SQLITE_ROW;
            sqlite3_finalize(st);
            if (recent) { record("skipped", "short", false); ++counts.skipped; continue; }
        }
        std::string subject = "Relatório de " + month_name_pt(month.label) + ": " + site.name;
        int rc = -1;
        api::run_process({"python3", engine + "/mailer.py", "--to", site.email, "--subject", subject,
                          "--body", build_body(site.name, site.domain, month, current, before, brief),
                          "--header", "List-Unsubscribe: <" + unsubscribe_url(site.domain) + ">",
                          "--header", "List-Unsubscribe-Post: List-Unsubscribe=One-Click"}, 20, rc);
        if (rc == 0) { record("sent", brief ? "short" : "full", true); ++counts.sent; api::flow_add(api::kReportsSent); }
        else { record("pending", brief ? "short" : "full", true); ++counts.failed; api::flow_add(api::kReportsFailed); }
    }
    api::flow_stamp_report_pass();
    return counts;
}

}  // namespace reports
