// What the AI agent did to a site, kept on the server (openspec: site-agent-history-and-progress). The edge writes one row when a change is
// applied, undone or discarded, from the result the engine printed; the panel reads the list and, per item, the passages before and after.
#pragma once

#include <algorithm>
#include <chrono>
#include <cstdio>
#include <string>
#include <vector>

#include "api.h"
#include "crm.h"
#include "store.h"

namespace agent_history {

using json = nlohmann::json;

constexpr int KEEP_PER_SITE = 200;
constexpr size_t MAX_HUNKS_JSON = 64 * 1024;

inline std::string cut(const json& v, size_t n) {
    if (!v.is_string()) return "";
    std::string s = v.get<std::string>();
    if (s.size() > n) { s.resize(n); while (!s.empty() && (static_cast<unsigned char>(s.back()) & 0xC0) == 0x80) s.pop_back(); }
    return s;
}

// The kind of event an engine result stands for, "" when it is not one to record (a preview or a question).
inline std::string kind_of(const std::vector<std::string>& head, const json& result) {
    std::string status = result.value("status", "applied");
    if (status == "applied" && !head.empty() && (head[0] == "apply" || head[0] == "agent")) return "applied";
    if (status == "undone") return "undone";
    if (status == "discarded") return "discarded";
    return "";
}

// Keeps the passages within a size the table can hold: whole hunks while they fit, never a broken JSON.
inline json bounded_hunks(const json& changes) {
    json out = json::array();
    if (!changes.is_array()) return out;
    size_t used = 2;
    for (const json& h : changes) {
        if (!h.is_object()) continue;
        json item = {{"file", cut(h.value("file", json()), 200)}, {"kind", cut(h.value("kind", json()), 20)},
                     {"before", cut(h.value("before", json()), 1500)}, {"after", cut(h.value("after", json()), 1500)}};
        size_t size = item.dump().size() + 1;
        if (used + size > MAX_HUNKS_JSON || out.size() >= 30) break;
        used += size;
        out.push_back(item);
    }
    return out;
}

inline void record(store::Handle db, const std::string& domain, long long user_id, const std::string& kind, const json& r) {
    json files = json::array();
    if (r.value("files", json()).is_array())
        for (const json& f : r["files"]) if (f.is_string() && files.size() < 30) files.push_back(cut(f, 200));
    if (files.empty() && r.value("changes", json()).is_array())
        for (const json& h : r["changes"]) {
            std::string f = cut(h.value("file", json()), 200);
            if (!f.empty() && f != "…" && files.size() < 30 && std::find(files.begin(), files.end(), json(f)) == files.end()) files.push_back(f);
        }
    json warnings = json::array();
    if (r.value("warnings", json()).is_array())
        for (const json& w : r["warnings"]) if (w.is_string() && warnings.size() < 6) warnings.push_back(cut(w, 300));
    std::string source = cut(r.value("source", json("ai")), 10);
    if (source != "ai" && source != "simple") source = "ai";
    std::string summary = cut(r.value("ai_summary", json()), 300);
    if (summary.empty()) summary = cut(r.value("summary", json()), 300);
    std::string undoes;
    if (kind == "undone") {   // the latest applied change that no undo has taken back yet
        crm::Stmt last(db, "SELECT a.id FROM agent_history a WHERE a.site_domain = ? AND a.kind = 'applied' AND NOT EXISTS "
                           "(SELECT 1 FROM agent_history u WHERE u.site_domain = a.site_domain AND u.undoes_id = a.id) ORDER BY a.ts_epoch DESC, a.id DESC LIMIT 1");
        if (last) { last.text(1, domain); if (last.row()) undoes = last.col_text(0); }
    }
    // Time-ordered id (12 hex digits of the millisecond clock, then random ones): two events in the same second still sort in the order they happened.
    char stamp[16];
    auto ms = std::chrono::duration_cast<std::chrono::milliseconds>(std::chrono::system_clock::now().time_since_epoch()).count();
    std::snprintf(stamp, sizeof stamp, "%012llx", static_cast<unsigned long long>(ms));
    std::string rnd = crm::random_id();
    std::string id = rnd.size() == 32 ? std::string(stamp) + rnd.substr(12) : "";
    crm::Stmt ins(db, "INSERT INTO agent_history (site_domain, id, ts_epoch, user_id, kind, source, request, summary, files_json, hunks_json, warnings_json, steps, cost_micros, undoes_id)"
                      " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)");
    if (!ins || id.size() != 32) return;
    long long micros = static_cast<long long>(r.value("cost_usd", 0.0) * 1000000.0 + 0.5);
    ins.text(1, domain); ins.text(2, id); ins.i64(3, api::now_epoch()); ins.i64(4, user_id); ins.text(5, kind); ins.text(6, source);
    ins.text(7, cut(r.value("request", json()), 500)); ins.text(8, summary); ins.text(9, files.dump());
    ins.text(10, bounded_hunks(r.value("changes", json::array())).dump()); ins.text(11, warnings.dump());
    ins.i64(12, r.value("steps", 0)); ins.i64(13, micros < 0 ? 0 : micros); ins.text(14, undoes);
    ins.run();
    // Older than the KEEP_PER_SITE-th newest row (portable: no LIMIT without a count).
    crm::Stmt trim(db, "DELETE FROM agent_history WHERE site_domain = ? AND ts_epoch < (SELECT ts_epoch FROM agent_history WHERE site_domain = ? ORDER BY ts_epoch DESC LIMIT 1 OFFSET " + std::to_string(KEEP_PER_SITE - 1) + ")");
    if (trim) { trim.text(1, domain); trim.text(2, domain); trim.run(); }
}

inline json row_json(crm::Stmt& s, bool with_hunks) {
    json files = json::parse(s.col_text(8), nullptr, false);
    json warnings = json::parse(s.col_text(10), nullptr, false);
    json out = {{"id", s.col_text(0)}, {"ts", s.col_i64(1)}, {"kind", s.col_text(2)}, {"source", s.col_text(3)}, {"request", s.col_text(4)},
                {"summary", s.col_text(5)}, {"steps", s.col_i64(6)}, {"cost_usd", static_cast<double>(s.col_i64(7)) / 1000000.0},
                {"files", files.is_array() ? files : json::array()}, {"undoes", s.col_text(11)},
                {"warnings", warnings.is_array() ? warnings : json::array()}};
    if (with_hunks) {
        json hunks = json::parse(s.col_text(9), nullptr, false);
        out["changes"] = hunks.is_array() ? hunks : json::array();
    }
    return out;
}

inline const char* SELECT_COLUMNS = "id, ts_epoch, kind, source, request, summary, steps, cost_micros, files_json, hunks_json, warnings_json, undoes_id";

inline json list(store::Handle db, const std::string& domain, int limit, long long before_ts) {
    json items = json::array();
    crm::Stmt s(db, std::string("SELECT ") + SELECT_COLUMNS + " FROM agent_history WHERE site_domain = ? AND ts_epoch < ? ORDER BY ts_epoch DESC, id DESC LIMIT ?");
    if (!s) return items;
    s.text(1, domain); s.i64(2, before_ts > 0 ? before_ts : 9000000000000LL); s.i64(3, limit);
    while (s.row()) items.push_back(row_json(s, false));
    return items;
}

inline bool get(store::Handle db, const std::string& domain, const std::string& id, json& out) {
    crm::Stmt s(db, std::string("SELECT ") + SELECT_COLUMNS + " FROM agent_history WHERE site_domain = ? AND id = ?");
    if (!s) return false;
    s.text(1, domain); s.text(2, id);
    if (!s.row()) return false;
    out = row_json(s, true);
    return true;
}

} // namespace agent_history
