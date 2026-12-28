#pragma once
// Automations of the e-signature module (openspec: esign-document-templates-and-automations, esign-automations). Included by
// esign_routes.h. An automation is "when a request becomes <event>, do <action>": e-mail the signer or the office, move the CRM record
// forward, call an address of the owner, or (event "pending") remind the signer. Rules that hold everywhere:
//   - one run per (request, automation, event): the row is claimed first, so a webhook and the periodic check cannot both act;
//   - one action failing never stops the others or the storing of the signed PDF (the callers run this after both);
//   - nothing personal goes out: e-mails carry the document's name, the state and a date; the call carries identifiers only.
#include <algorithm>
#include <sstream>
#include <vector>

#include "esign.h"

namespace esign_auto {

inline const std::vector<std::string>& events() { static const std::vector<std::string> v = {"signed", "refused", "expired", "pending"}; return v; }
inline const std::vector<std::string>& actions() { static const std::vector<std::string> v = {"email", "stage", "call", "reminder"}; return v; }
inline bool has(const std::vector<std::string>& v, const std::string& x) { return std::find(v.begin(), v.end(), x) != v.end(); }

// Stages a record may be moved to, in order. "lost" and "archived" are the owner's decisions and are never touched or left by an automation.
inline int stage_rank(const std::string& s) {
    static const std::vector<std::string> order = {"new", "contacted", "qualified", "won"};
    auto it = std::find(order.begin(), order.end(), s);
    return it == order.end() ? -1 : static_cast<int>(it - order.begin());
}

// The secret the owner's receiver uses to check the signature of a call; derived from the site key, never stored.
inline std::string call_secret(const crm::SiteKeys& k, const std::string& domain) {
    return crm::hmac_hex(k.ikey, 32, "esign-automation-call|" + domain).substr(0, 40);
}
inline std::string unsubscribe_mac(const crm::SiteKeys& k, const std::string& domain, const std::string& id) {
    return crm::hmac_hex(k.ikey, 32, "esign-unsubscribe|" + domain + "|" + id).substr(0, 24);
}

// Checks and normalises one automation. Returns "" when fine, else a reason fit to show the owner.
inline std::string validate(const std::string& event, const std::string& action, const json& in, json& out) {
    if (!has(events(), event)) return "unknown event";
    if (!has(actions(), action)) return "unknown action";
    if (!in.is_object()) return "params must be an object";
    out = json::object();
    auto str = [&](const char* k) { return in.value(k, json()).is_string() ? in[k].get<std::string>() : std::string(); };
    if (action == "email") {
        if (event != "signed" && event != "refused") return "e-mail is sent when a request is signed or refused";
        json to = json::array();
        bool signer = false, office = false;
        if (in.value("to", json()).is_array()) for (const json& t : in["to"]) {
            if (t == "signer") signer = true;
            else if (t == "office") office = true;
            else return "to accepts signer and office";
        }
        if (!signer && !office) return "choose who receives the e-mail";
        if (signer) to.push_back("signer");
        if (office) {
            std::string addr = str("office_email");
            if (addr.size() > 254 || !plausible_email(addr)) return "a valid office e-mail is required";
            to.push_back("office"); out["office_email"] = addr;
        }
        out["to"] = to;
        return "";
    }
    if (action == "stage") {
        if (event == "pending") return "the stage changes when a request is signed, refused or expired";
        std::string status = str("status"), tag = str("tag");
        if (status.empty() && tag.empty()) return "choose a stage or a tag";
        if (!status.empty()) {
            if (stage_rank(status) < 1) return "the stage must be contacted, qualified or won";
            out["status"] = status;
        }
        if (!tag.empty()) {
            if (!crm_tag_ok(tag)) return "the tag must be lowercase letters, numbers and hyphens (up to 24)";
            out["tag"] = tag;
        }
        return "";
    }
    if (action == "call") {
        if (event == "pending") return "the call happens when a request is signed, refused or expired";
        std::string url = str("url");
        import_fetch::Target t;
        std::string why;
        const bool plain_ok = import_fetch::loopback_allowed() && url.rfind("http://", 0) == 0;   // the test receiver only; production never takes http
        if (url.size() > 300 || (url.rfind("https://", 0) != 0 && !plain_ok) || !import_fetch::parse_url(url, t, why)) return "the address must be a valid https address";
        sockaddr_storage addr{};
        socklen_t len = 0;
        if (!import_fetch::loopback_allowed() && !import_fetch::resolve_checked(t.host, t.port, addr, len)) return "the address is not reachable or points to a private network";
        out["url"] = url;
        return "";
    }
    // reminder
    if (event != "pending") return "reminders are for requests still waiting";
    long long days = in.value("after_days", json()).is_number_integer() ? in["after_days"].get<long long>() : 0;
    long long max = in.value("max", json()).is_number_integer() ? in["max"].get<long long>() : 0;
    if (days < 1 || days > 30) return "after_days must be between 1 and 30";
    if (max < 1 || max > 5) return "max must be between 1 and 5";
    out["after_days"] = days; out["max"] = max;
    return "";
}

struct Automation { std::string id, event, action; json params; bool enabled = true; };

inline std::vector<Automation> list(store::Handle db, const std::string& domain, const std::string& event = "") {
    std::vector<Automation> out;
    crm::Stmt s(db, event.empty() ? "SELECT id, event, action, params_json, enabled FROM esign_automations WHERE site_domain = ? ORDER BY updated_epoch, id"
                                  : "SELECT id, event, action, params_json, enabled FROM esign_automations WHERE site_domain = ? AND enabled <> 0 AND event = ? ORDER BY updated_epoch, id");
    if (!s) return out;
    s.text(1, domain);
    if (!event.empty()) s.text(2, event);
    while (s.row()) {
        json p = json::parse(s.col_text(3), nullptr, false);
        out.push_back({s.col_text(0), s.col_text(1), s.col_text(2), p.is_object() ? p : json::object(), s.col_i64(4) != 0});
    }
    return out;
}

// Claims the (request, automation, event) triple; false when another writer already did.
inline bool claim(store::Handle db, const std::string& domain, const std::string& request, const Automation& a, const std::string& event) {
    crm::Stmt c(db, store::sql::insert_ignore("esign_automation_runs (site_domain, request_id, automation_id, event, action, ts_epoch, outcome) VALUES (?,?,?,?,?,?,'running')"));
    if (!c) return false;
    c.text(1, domain); c.text(2, request); c.text(3, a.id); c.text(4, event); c.text(5, a.action); c.i64(6, api::now_epoch());
    c.step();
    return store::changes(db) == 1;
}
inline void finish(store::Handle db, const std::string& domain, const std::string& request, const Automation& a, const std::string& event, const std::string& outcome) {
    crm::Stmt u(db, "UPDATE esign_automation_runs SET outcome = ?, ts_epoch = ? WHERE site_domain = ? AND request_id = ? AND automation_id = ? AND event = ?");
    if (!u) return;
    u.text(1, outcome.substr(0, 80)); u.i64(2, api::now_epoch()); u.text(3, domain); u.text(4, request); u.text(5, a.id); u.text(6, event);
    u.run();
}

// E-mail through the platform's own mailer (SMTP settings of the server). Exit 10 means the server has no SMTP configured.
inline std::string send_mail(const std::string& to, const std::string& subject, const std::string& body) {
    std::string engine = api::engine_dir();
    if (engine.empty()) return "failed: engine unavailable";
    int rc = -1;
    api::run_process({"python3", engine + "/mailer.py", "--to", to, "--subject", subject, "--body", body}, 20, rc);
    return rc == 0 ? "ok" : rc == 10 ? "failed: smtp not configured" : "failed: delivery";
}

inline std::string document_name(store::Handle db, const crm::SiteKeys& k, const std::string& domain, const esign::Request& req) {
    crm::Rec rec;
    bool found = false;
    if (crm::read_record(db, k, domain, req.record_id, rec, found, true) && found && rec.values.value("documento", json()).is_string()) {
        std::string n = rec.values["documento"].get<std::string>();
        for (char& c : n) if (static_cast<unsigned char>(c) < 32 || c == '"') c = ' ';
        return n.substr(0, 120);
    }
    return "Documento";
}

inline std::string do_email(store::Handle db, const crm::SiteKeys& k, const std::string& domain, const esign::Request& req, const std::string& event, const Automation& a) {
    const std::string name = document_name(db, k, domain, req);
    const std::string what = event == "signed" ? "foi assinado" : "foi recusado";
    const std::string when = api::now_string();
    std::string worst = "ok";
    auto one = [&](const std::string& to, const std::string& intro) {
        std::string r = send_mail(to, event == "signed" ? "Documento assinado" : "Documento recusado", intro + "\"" + name + "\" " + what + " em " + when + ".");
        if (r != "ok") worst = r;
    };
    for (const json& t : a.params.value("to", json::array())) {
        if (t == "signer") {
            std::string mail = req.signer.value("email", json()).is_string() ? req.signer["email"].get<std::string>() : "";
            if (mail.empty()) worst = "failed: no signer e-mail"; else one(mail, "O documento ");
        } else if (t == "office") one(a.params.value("office_email", ""), "O documento ");
    }
    return worst;
}

inline std::string do_stage(store::Handle db, const crm::SiteKeys& k, const std::string& domain, const esign::Request& req, const Automation& a) {
    crm::Rec rec;
    bool found = false;
    if (!crm::read_record(db, k, domain, req.record_id, rec, found, false) || !found) return "failed: record missing";
    std::string status = rec.status, tags = rec.tags;
    const std::string want = a.params.value("status", ""), tag = a.params.value("tag", "");
    if (!want.empty() && stage_rank(rec.status) >= 0 && stage_rank(want) > stage_rank(rec.status)) status = want;   // forward only; lost/archived stay as the owner left them
    if (!tag.empty()) {
        bool present = false;
        std::stringstream ss(tags);
        std::string item;
        while (std::getline(ss, item, ',')) if (item == tag) present = true;
        size_t count = tags.empty() ? 0 : static_cast<size_t>(std::count(tags.begin(), tags.end(), ',')) + 1;
        if (!present && count < 10) tags += (tags.empty() ? "" : ",") + tag;
    }
    if (status == rec.status && tags == rec.tags) return "ok: nothing to change";
    crm::Tx tx(db);
    crm::Stmt u(db, "UPDATE crm_records SET status = ?, tags = ?, revision = revision + 1 WHERE site_domain = ? AND id = ?");
    if (!tx.ok || !u) return "failed: storage";
    u.text(1, status); u.text(2, tags); u.text(3, domain); u.text(4, req.record_id);
    bool ok = u.run() && crm::audit(db, "system", "system", "crm_edit", domain, req.record_id, "ok", "", "fields=status,tags via=esign status=" + rec.status + ">" + status);
    return ok && tx.commit() ? "ok" : "failed: storage";
}

inline std::string do_call(const crm::SiteKeys& k, const std::string& domain, const esign::Request& req, const std::string& event, const Automation& a) {
    const std::string body = json{{"event", event}, {"site", domain}, {"record", req.record_id}, {"request", req.id}, {"state", req.state}, {"at", api::now_string()}}.dump();
    const std::string sig = "sha256=" + crm::hmac_hex(reinterpret_cast<const unsigned char*>(call_secret(k, domain).data()), call_secret(k, domain).size(), body);
    esign_http::Headers h = {{"Content-Type", "application/json"}, {"X-Signature", sig}};
    int wait[] = {0, 2, 6};   // three tries, then give up and say so
    for (int i = 0; i < 3; ++i) {
        if (wait[i]) sleep(wait[i]);
        esign_http::Response r = esign_http::request("POST", a.params.value("url", ""), h, body);
        if (r.status >= 200 && r.status < 300) return "ok";
        if (r.status >= 300 && r.status < 500 && r.status != 429) return "failed: receiver answered " + std::to_string(r.status);   // retrying would not help
    }
    return "failed: receiver unavailable";
}

// Runs the automations of `event` for a request whose state has just changed (never for a repeat: the claim sees to that).
inline void run(store::Handle db, const crm::SiteKeys& k, const std::string& domain, const esign::Request& req, const std::string& event) {
    for (const Automation& a : list(db, domain, event)) {
        if (!claim(db, domain, req.id, a, event)) continue;
        std::string outcome = "failed: unknown";
        if (a.action == "email") outcome = do_email(db, k, domain, req, event, a);
        else if (a.action == "stage") outcome = do_stage(db, k, domain, req, a);
        else if (a.action == "call") outcome = do_call(k, domain, req, event, a);
        finish(db, domain, req.id, a, event, outcome);
        crm::audit(db, "system", "system", "esign_automation", domain, req.id, outcome.rfind("ok", 0) == 0 ? "ok" : "failed", "", "action=" + a.action + " event=" + event);
    }
}

// The signing link is kept sealed, only so a reminder can carry it.
inline void keep_sign_url(store::Handle db, const crm::SiteKeys& k, const std::string& domain, const std::string& id, const std::string& record_id,
                          const std::string& form_id, const std::string& url) {
    std::string blob;
    if (url.empty() || !crm::seal_part(k, domain, form_id, record_id, "esign-signurl:" + id, url, blob)) return;
    crm::Stmt u(db, "UPDATE esign_requests SET sign_url = ? WHERE site_domain = ? AND id = ?");
    if (!u) return;
    u.blob(1, blob); u.text(2, domain); u.text(3, id);
    u.run();
}

// Reminders for requests still waiting. Called from the periodic check. At most three per site per tick; the counter is bumped first
// (compare-and-set), so two workers never send the same reminder.
inline void remind_due(store::Handle db) {
    const char* host_env = std::getenv("EDGE_PUBLIC_HOST");
    struct Rule { std::string domain; Automation a; };
    std::vector<Rule> rules;
    {
        crm::Stmt s(db, "SELECT site_domain, id, params_json FROM esign_automations WHERE action = 'reminder' AND enabled <> 0 AND event = 'pending'");
        if (!s) return;
        while (s.row()) {
            json p = json::parse(s.col_text(2), nullptr, false);
            if (p.is_object()) rules.push_back({s.col_text(0), {s.col_text(1), "pending", "reminder", p, true}});
        }
    }
    for (const Rule& r : rules) {
        crm::SiteKeys k;
        if (!crm::load_site_keys(db, r.domain, k)) continue;
        const long long days = r.a.params.value("after_days", 3), max = r.a.params.value("max", 1), now = api::now_epoch();
        struct Due { std::string id; long long sent; };
        std::vector<Due> due;
        {
            crm::Stmt s(db, "SELECT id, reminders_sent FROM esign_requests WHERE site_domain = ? AND state = 'pending' AND unsubscribed = 0 AND sign_url IS NOT NULL"
                            " AND reminders_sent < ? AND (CASE WHEN last_reminder_epoch > 0 THEN last_reminder_epoch ELSE created_epoch END) < ? ORDER BY created_epoch LIMIT 3");
            if (!s) continue;
            s.text(1, r.domain); s.i64(2, max); s.i64(3, now - days * 86400);
            while (s.row()) due.push_back({s.col_text(0), s.col_i64(1)});
        }
        for (const Due& d : due) {
            crm::Stmt cas(db, "UPDATE esign_requests SET reminders_sent = reminders_sent + 1, last_reminder_epoch = ? WHERE site_domain = ? AND id = ? AND reminders_sent = ? AND state = 'pending'");
            if (!cas) continue;
            cas.i64(1, now); cas.text(2, r.domain); cas.text(3, d.id); cas.i64(4, d.sent);
            if (!cas.run() || store::changes(db) != 1) continue;
            esign::Request req = esign::get_request(db, k, r.domain, d.id);
            std::string outcome = "failed: unavailable", link;
            crm::Stmt q(db, "SELECT sign_url FROM esign_requests WHERE site_domain = ? AND id = ?");
            if (req.found && q) { q.text(1, r.domain); q.text(2, d.id); if (q.row()) crm::open_part(k, r.domain, req.form_id, req.record_id, "esign-signurl:" + d.id, q.col_blob(0), link); }
            std::string mail = req.signer.value("email", json()).is_string() ? req.signer["email"].get<std::string>() : "";
            if (link.empty() || mail.empty() || link.rfind("https://", 0) != 0) outcome = "failed: no link or e-mail";
            else if (!host_env || !*host_env) outcome = "failed: public host not configured";
            else {
                const std::string unsub = std::string("https://") + host_env + "/api/esign/" + r.domain + "/unsubscribe." + d.id + "." + unsubscribe_mac(k, r.domain, d.id);
                outcome = send_mail(mail, "Lembrete: documento aguardando assinatura",
                                    "O documento \"" + document_name(db, k, r.domain, req) + "\" ainda aguarda a sua assinatura:\n" + link +
                                    "\n\nPara não receber mais lembretes deste documento: " + unsub);
            }
            const std::string ev = "reminder-" + std::to_string(d.sent + 1);
            if (claim(db, r.domain, d.id, r.a, ev)) finish(db, r.domain, d.id, r.a, ev, outcome);
            crm::audit(db, "system", "system", "esign_automation", r.domain, d.id, outcome == "ok" ? "ok" : "failed", "", "action=reminder n=" + std::to_string(d.sent + 1));
        }
    }
}

}  // namespace esign_auto
