#pragma once
// Routes of the e-signature module (openspec: add-e-signature-providers, group 2). Included by crm_routes.h after its
// helpers (CrmActor, crm_json, crm_not_found); the owner routes live under /api/sites/{domain}/crm/...
#include "esign.h"
#include "esign_automation.h"

// Webhook path the owner pastes in the provider's panel. The token is derived from the site's index key, so it can be
// recomputed (nothing extra is stored) and cannot be guessed from the domain.
inline std::string esign_webhook_token(const crm::SiteKeys& k, const std::string& domain) {
    return crm::hmac_hex(k.ikey, 32, "esign-webhook|" + domain).substr(0, 32);
}

inline bool esign_id_ok(const std::string& id) { return id.size() == 32 && id.find_first_not_of("0123456789abcdef") == std::string::npos; }

// Tells the site engine whether the button is usable and where it goes, and re-renders the site. `known_pages` is the
// last configured list, kept when the provider is removed so the button stays on the page, disabled.
inline bool esign_publish(store::Handle main, const crm::SiteKeys& keys, const std::string& domain, const json& pages) {
    std::string engine = api::engine_dir();
    if (engine.empty()) return false;
    bool provider_ready = esign::get_provider(main, domain).configured;
    // "available" is the platform's own button (it signs the site's fixed document); "provider_ready" is what the page's own document
    // route needs (openspec: esign-sign-page-document), which works without a fixed document.
    bool available = provider_ready && esign::load_document(main, keys, domain, false).found;
    int rc = -1;
    std::string out = api::run_process({"python3", engine + "/site_render.py", "esign-set", "--site-dir", engine + "/output/" + domain}, 60, rc,
                                       256 * 1024, json{{"available", available}, {"provider_ready", provider_ready}, {"pages", pages}}.dump());
    json result = json::parse(out, nullptr, false);
    return rc == 0 && result.is_object() && result.contains("esign");
}

// Last webhook delivery seen for the site, and how many requests have been waiting for an answer for more than an hour:
// together they tell the owner whether the provider's webhook is registered at all.
inline json esign_webhook_status(store::Handle main, const std::string& domain) {
    json out = {{"last_epoch", nullptr}, {"last_result", nullptr}, {"total", 0}, {"stale_pending", 0}};
    {
        crm::Stmt s(main, "SELECT last_epoch, last_result, total_count FROM esign_webhook_stats WHERE site_domain = ?");
        if (s) { s.text(1, domain); if (s.row()) { out["last_epoch"] = s.col_i64(0); out["last_result"] = s.col_text(1); out["total"] = s.col_i64(2); } }
    }
    crm::Stmt c(main, "SELECT COUNT(*) FROM esign_requests WHERE site_domain = ? AND state = 'pending' AND external_id <> '' AND created_epoch < ?");
    if (c) { c.text(1, domain); c.i64(2, api::now_epoch() - 3600); if (c.row()) out["stale_pending"] = c.col_i64(0); }
    return out;
}

inline json esign_config_json(store::Handle main, const crm::SiteKeys& keys, const std::string& domain) {
    esign::Provider p = esign::get_provider(main, domain);
    return json{{"webhook", esign_webhook_status(main, domain)}, {"can_register_webhook", p.configured && p.provider == "zapsign"}, {"configured", p.configured}, {"provider", p.configured ? json(p.provider) : json(nullptr)}, {"env", p.configured ? json(p.env) : json(nullptr)},
                {"has_credentials", p.configured}, {"pages", p.pages},
                {"webhook_path", "/api/esign/webhook/" + domain + "/" + esign_webhook_token(keys, domain)},
                {"providers", json::array({"zapsign", "clicksign", "d4sign", "autentique", "docusign", "govbr"})}};
}

// ---- automations: owner routes -----------------------------------------------------------------------------------------------
// GET/POST .../crm/esign/automations, PUT/DELETE .../crm/esign/automations/<id>, GET .../crm/esign/automations/runs[/<request id>].
inline json esign_automation_json(const esign_auto::Automation& a) {
    return json{{"id", a.id}, {"event", a.event}, {"action", a.action}, {"params", a.params}, {"enabled", a.enabled}};
}

inline void esign_automations_route(int sock, store::Handle main, const CrmActor& who, const std::string& domain, const std::string& tail,
                                    const std::string& method, const json& p, const std::string& ip) {
    crm::SiteKeys keys;
    if (!crm::load_site_keys(main, domain, keys)) { crm_not_found(sock); return; }
    auto bad = [&](const std::string& why) { crm_json(sock, "422 Unprocessable Entity", json{{"error", why}, {"code", "invalid_automation"}}); };
    if (tail.rfind("/runs", 0) == 0 && method == "GET") {
        const std::string only = tail.size() > 6 ? tail.substr(6) : "";
        json rows = json::array();
        crm::Stmt s(main, only.empty() ? "SELECT request_id, automation_id, event, action, ts_epoch, outcome FROM esign_automation_runs WHERE site_domain = ? ORDER BY ts_epoch DESC LIMIT 30"
                                       : "SELECT request_id, automation_id, event, action, ts_epoch, outcome FROM esign_automation_runs WHERE site_domain = ? AND request_id = ? ORDER BY ts_epoch DESC LIMIT 30");
        if (s) {
            s.text(1, domain);
            if (!only.empty()) s.text(2, only);
            while (s.row()) rows.push_back({{"request", s.col_text(0)}, {"automation", s.col_text(1)}, {"event", s.col_text(2)}, {"action", s.col_text(3)}, {"at", s.col_i64(4)}, {"outcome", s.col_text(5)}});
        }
        crm_json(sock, "200 OK", json{{"runs", rows}});
        return;
    }
    if (tail.empty() && method == "GET") {
        json list = json::array();
        for (const auto& a : esign_auto::list(main, domain)) list.push_back(esign_automation_json(a));
        // Whether the server can send e-mail at all: the owner should not set up an e-mail that can never leave.
        const char* smtp = std::getenv("SMTP_HOST");
        crm_json(sock, "200 OK", json{{"automations", list}, {"call_secret", esign_auto::call_secret(keys, domain)}, {"email_ready", smtp && *smtp}});
        return;
    }
    if (tail.empty() && method == "POST") {
        if (!p.is_object()) { bad("a JSON body is required"); return; }
        std::string event = p.value("event", json()).is_string() ? p["event"].get<std::string>() : "", action = p.value("action", json()).is_string() ? p["action"].get<std::string>() : "";
        json params;
        std::string why = esign_auto::validate(event, action, p.value("params", json::object()), params);
        if (!why.empty()) { bad(why); return; }
        auto existing = esign_auto::list(main, domain);
        if (existing.size() >= 20) { crm_json(sock, "409 Conflict", json{{"error", "at most 20 automations per site"}, {"code", "esign_automation_limit"}}); return; }
        if (action == "reminder") for (const auto& a : existing) if (a.action == "reminder") { crm_json(sock, "409 Conflict", json{{"error", "the site already has a reminder"}, {"code", "esign_automation_duplicate"}}); return; }
        std::string id = crm::random_id();
        crm::Stmt ins(main, "INSERT INTO esign_automations (site_domain, id, event, action, params_json, enabled, updated_epoch) VALUES (?,?,?,?,?,1,?)");
        if (!ins || id.size() != 32) { api::error(sock, 503, "storage is busy, try again"); return; }
        ins.text(1, domain); ins.text(2, id); ins.text(3, event); ins.text(4, action); ins.text(5, params.dump()); ins.i64(6, api::now_epoch());
        if (!ins.run()) { api::error(sock, 503, "storage is busy, try again"); return; }
        crm::audit(main, who.id_text(), who.role, "esign_automation_config", domain, id, "created", ip, "action=" + action + " event=" + event);
        crm_json(sock, "201 Created", json{{"id", id}});
        return;
    }
    std::string id = tail.rfind("/", 0) == 0 ? tail.substr(1) : "";
    if (!esign_id_ok(id)) { crm_not_found(sock); return; }
    esign_auto::Automation found;
    bool have = false;
    for (const auto& a : esign_auto::list(main, domain)) if (a.id == id) { found = a; have = true; }
    if (!have) { crm_not_found(sock); return; }
    if (method == "DELETE") {
        crm::Stmt d(main, "DELETE FROM esign_automations WHERE site_domain = ? AND id = ?");
        if (!d) { api::error(sock, 503, "storage is busy, try again"); return; }
        d.text(1, domain); d.text(2, id); d.run();
        crm::audit(main, who.id_text(), who.role, "esign_automation_config", domain, id, "removed", ip, "");
        crm_json(sock, "200 OK", json{{"ok", true}});
        return;
    }
    if (method == "PUT") {
        if (!p.is_object()) { bad("a JSON body is required"); return; }
        json params = found.params;
        if (p.contains("params")) {
            std::string why = esign_auto::validate(found.event, found.action, p["params"], params);
            if (!why.empty()) { bad(why); return; }
        }
        bool enabled = p.value("enabled", json()).is_boolean() ? p["enabled"].get<bool>() : found.enabled;
        crm::Stmt u(main, "UPDATE esign_automations SET params_json = ?, enabled = ?, updated_epoch = ? WHERE site_domain = ? AND id = ?");
        if (!u) { api::error(sock, 503, "storage is busy, try again"); return; }
        u.text(1, params.dump()); u.i64(2, enabled ? 1 : 0); u.i64(3, api::now_epoch()); u.text(4, domain); u.text(5, id);
        if (!u.run()) { api::error(sock, 503, "storage is busy, try again"); return; }
        crm::audit(main, who.id_text(), who.role, "esign_automation_config", domain, id, "updated", ip, enabled ? "enabled" : "disabled");
        crm_json(sock, "200 OK", json{{"ok", true}});
        return;
    }
    crm_not_found(sock);
}

// Public: GET /api/esign/<domain>/unsubscribe.<request>.<mac> (the link of a reminder e-mail; no Origin, the mac is the guard).
inline void esign_unsubscribe(int sock, store::Handle main, const crm::SiteKeys& keys, const std::string& domain, const std::string& action) {
    std::string rest = action.substr(12), id, mac;
    size_t dot = rest.find('.');
    if (dot != std::string::npos) { id = rest.substr(0, dot); mac = rest.substr(dot + 1); }
    const std::string want = esign_id_ok(id) ? esign_auto::unsubscribe_mac(keys, domain, id) : std::string();
    if (want.empty() || mac.size() != want.size() || CRYPTO_memcmp(mac.data(), want.data(), want.size()) != 0) { crm_not_found(sock); return; }
    crm::Stmt u(main, "UPDATE esign_requests SET unsubscribed = 1 WHERE site_domain = ? AND id = ?");
    if (u) { u.text(1, domain); u.text(2, id); u.run(); }
    crm::audit(main, "visitor", "visitor", "esign_unsubscribe", domain, id, "ok", "", "");
    crm_html_page(sock, "200 OK", "Lembretes cancelados", "<p>Você não receberá mais lembretes sobre este documento.</p>");
}

// ---- document templates (openspec: esign-document-templates-and-automations) -------------------------------------------------
// The check of the Word file and of the field list is done by the engine (esign_templates.py): it opens the zip with bounded reads,
// refuses macros and finds the {{KEY}} markers. The edge only stores what that check accepted.
inline json esign_templates_engine(const std::string& command, const json& input, int timeout = 30, size_t max_out = 1024 * 1024) {
    std::string engine = api::engine_dir();
    if (engine.empty()) return json();
    int rc = -1;
    std::string out = api::run_process({"python3", engine + "/esign_templates.py", command}, timeout, rc, max_out, input.dump());
    json r = json::parse(out, nullptr, false);
    return rc == 0 && r.is_object() ? r : json();
}

inline bool esign_template_ok_id(const std::string& id) {
    return id.size() == 32 && id.find_first_not_of("0123456789abcdef") == std::string::npos;
}

inline json esign_template_list(store::Handle main, const std::string& domain) {
    json out = json::array();
    crm::Stmt s(main, "SELECT id, name, fields_json, length(docx), updated_epoch FROM esign_templates WHERE site_domain = ? ORDER BY updated_epoch DESC");
    if (!s) return out;
    s.text(1, domain);
    while (s.row()) {
        json f = json::parse(s.col_text(2), nullptr, false);
        out.push_back({{"id", s.col_text(0)}, {"name", s.col_text(1)}, {"fields", f.is_array() ? f.size() : 0}, {"size", s.col_i64(3)}, {"updated", s.col_i64(4)}});
    }
    return out;
}

inline bool esign_template_load(store::Handle main, const std::string& domain, const std::string& id, json& meta, std::string& docx) {
    crm::Stmt s(main, "SELECT name, fields_json, docx FROM esign_templates WHERE site_domain = ? AND id = ?");
    if (!s) return false;
    s.text(1, domain); s.text(2, id);
    if (!s.row()) return false;
    json f = json::parse(s.col_text(1), nullptr, false);
    meta = {{"id", id}, {"name", s.col_text(0)}, {"fields", f.is_array() ? f : json::array()}};
    docx = s.col_blob(2);
    return true;
}

// Owner routes: GET/POST .../crm/esign/templates and GET/PUT/DELETE .../crm/esign/templates/<id>. POST takes {name, fields, docx_b64} or
// {library: "<key>"} to copy a starter template (an independent copy). GET .../crm/esign/templates/library lists the starter ones.
inline void esign_templates_route(int sock, store::Handle main, const CrmActor& who, const std::string& domain, const std::string& tail,
                                  const std::string& method, const json& p, const std::string& ip) {
    auto bad = [&](const char* code, const json& detail) { crm_json(sock, "422 Unprocessable Entity", json{{"error", "the template was refused"}, {"code", code}, {"detail", detail}}); };
    if (tail == "/library" && method == "GET") {
        json r = esign_templates_engine("library", json::object());
        if (r.empty()) { api::error(sock, 503, "the template library is not available"); return; }
        crm_json(sock, "200 OK", r);
        return;
    }
    if (tail.empty() && method == "GET") { crm_json(sock, "200 OK", json{{"templates", esign_template_list(main, domain)}}); return; }
    std::string id = tail.rfind("/", 0) == 0 ? tail.substr(1) : "";
    if (tail.empty() && method == "POST") {
        std::string name, docx_b64;
        json fields;
        if (!p.is_object()) { bad("invalid_template", "a JSON body is required"); return; }
        if (p.value("library", json()).is_string()) {
            json got = esign_templates_engine("library-get", json{{"key", p["library"]}});
            if (got.empty() || got.contains("error")) { bad("unknown_library_template", "no such starter template"); return; }
            name = got.value("name", ""); fields = got["fields"]; docx_b64 = got.value("docx_b64", "");
        } else {
            name = p.value("name", json()).is_string() ? p["name"].get<std::string>() : "";
            fields = p.value("fields", json::array());
            docx_b64 = p.value("docx_b64", json()).is_string() ? p["docx_b64"].get<std::string>() : "";
        }
        for (char& c : name) if (static_cast<unsigned char>(c) < 32) c = ' ';
        if (name.find_first_not_of(' ') == std::string::npos || name.size() > 100) { bad("invalid_template", "the name is required (up to 100 characters)"); return; }
        if (docx_b64.size() > 2u * 1024u * 1024u * 4u / 3u + 16u) { bad("invalid_template", "the Word file is over 2 MB"); return; }
        json checked = esign_templates_engine("check", json{{"docx_b64", docx_b64}, {"fields", fields}});
        if (checked.empty()) { api::error(sock, 503, "the template check is not available"); return; }
        if (!checked.value("ok", false)) { bad("invalid_template", json{{"errors", checked.value("errors", json::array())}, {"missing", checked.value("missing", json::array())}}); return; }
        std::string docx;
        if (!core::base64::decode(docx_b64, docx) || docx.empty()) { bad("invalid_template", "the Word file is corrupted"); return; }
        int count = 0;
        { crm::Stmt c(main, "SELECT COUNT(*) FROM esign_templates WHERE site_domain = ?"); if (c) { c.text(1, domain); if (c.row()) count = static_cast<int>(c.col_i64(0)); } }
        if (count >= 20) { crm_json(sock, "409 Conflict", json{{"error", "at most 20 templates per site"}, {"code", "esign_template_limit"}}); return; }
        std::string new_id = crm::random_id();
        crm::Stmt ins(main, "INSERT INTO esign_templates (site_domain, id, name, fields_json, docx, updated_epoch) VALUES (?,?,?,?,?,?)");
        if (!ins || new_id.size() != 32) { api::error(sock, 503, "storage is busy, try again"); return; }
        ins.text(1, domain); ins.text(2, new_id); ins.text(3, name); ins.text(4, checked["fields"].dump()); ins.blob(5, docx); ins.i64(6, api::now_epoch());
        if (!ins.run()) { api::error(sock, 503, "storage is busy, try again"); return; }
        crm::audit(main, who.id_text(), who.role, "esign_template", domain, new_id, "created", ip, p.value("library", json()).is_string() ? "library=" + p["library"].get<std::string>() : "upload");
        crm_json(sock, "201 Created", json{{"id", new_id}, {"name", name}, {"placeholders", checked["placeholders"]}});
        return;
    }
    if (!esign_template_ok_id(id)) { crm_not_found(sock); return; }
    json meta;
    std::string docx;
    if (!esign_template_load(main, domain, id, meta, docx)) { crm_not_found(sock); return; }
    if (method == "GET") { meta["docx_b64"] = core::base64::encode(docx); crm_json(sock, "200 OK", meta); return; }
    if (method == "DELETE") {
        crm::Stmt d(main, "DELETE FROM esign_templates WHERE site_domain = ? AND id = ?");
        if (!d) { api::error(sock, 503, "storage is busy, try again"); return; }
        d.text(1, domain); d.text(2, id); d.run();
        crm::audit(main, who.id_text(), who.role, "esign_template", domain, id, "removed", ip, "");
        crm_json(sock, "200 OK", json{{"ok", true}});
        return;
    }
    if (method == "PUT") {
        if (!p.is_object()) { bad("invalid_template", "a JSON body is required"); return; }
        std::string name = p.value("name", json()).is_string() ? p["name"].get<std::string>() : meta.value("name", "");
        json fields = p.contains("fields") ? p["fields"] : meta["fields"];
        std::string b64 = p.value("docx_b64", json()).is_string() ? p["docx_b64"].get<std::string>() : core::base64::encode(docx);
        for (char& c : name) if (static_cast<unsigned char>(c) < 32) c = ' ';
        if (name.find_first_not_of(' ') == std::string::npos || name.size() > 100) { bad("invalid_template", "the name is required (up to 100 characters)"); return; }
        if (b64.size() > 2u * 1024u * 1024u * 4u / 3u + 16u) { bad("invalid_template", "the Word file is over 2 MB"); return; }
        json checked = esign_templates_engine("check", json{{"docx_b64", b64}, {"fields", fields}});
        if (checked.empty()) { api::error(sock, 503, "the template check is not available"); return; }
        if (!checked.value("ok", false)) { bad("invalid_template", json{{"errors", checked.value("errors", json::array())}, {"missing", checked.value("missing", json::array())}}); return; }
        std::string bytes;
        if (!core::base64::decode(b64, bytes) || bytes.empty()) { bad("invalid_template", "the Word file is corrupted"); return; }
        crm::Stmt u(main, "UPDATE esign_templates SET name = ?, fields_json = ?, docx = ?, updated_epoch = ? WHERE site_domain = ? AND id = ?");
        if (!u) { api::error(sock, 503, "storage is busy, try again"); return; }
        u.text(1, name); u.text(2, checked["fields"].dump()); u.blob(3, bytes); u.i64(4, api::now_epoch()); u.text(5, domain); u.text(6, id);
        if (!u.run()) { api::error(sock, 503, "storage is busy, try again"); return; }
        crm::audit(main, who.id_text(), who.role, "esign_template", domain, id, "updated", ip, "");
        crm_json(sock, "200 OK", json{{"id", id}, {"name", name}, {"placeholders", checked["placeholders"]}});
        return;
    }
    crm_not_found(sock);
}

// Public: GET /api/esign/<domain>/template.<id> (same origin rule as the document route). A template has no personal data.
inline void esign_template_public(int sock, store::Handle main, const std::string& domain, const std::string& id) {
    json meta;
    std::string docx;
    if (!esign_template_ok_id(id) || !esign_template_load(main, domain, id, meta, docx)) { crm_not_found(sock); return; }
    meta["docx_b64"] = core::base64::encode(docx);
    crm_json(sock, "200 OK", meta);
}

// POST .../crm/esign/webhook: registers the site's webhook address at ZapSign through its API, so the owner does not have to do it in the
// provider's panel. The address must be https and end with this site's own secret path; nothing else is ever sent.
inline void esign_register_webhook(int sock, store::Handle main, const CrmActor& who, const std::string& domain, const json& p, const std::string& ip) {
    crm::SiteKeys keys;
    if (!crm::load_site_keys(main, domain, keys)) { crm_not_found(sock); return; }
    esign::Provider prov = esign::get_provider(main, domain);
    if (!prov.configured || prov.provider != "zapsign") { crm_json(sock, "409 Conflict", json{{"error", "only ZapSign webhooks can be registered from here"}, {"code", "esign_webhook_unsupported"}}); return; }
    std::string url = p.is_object() && p.value("url", json()).is_string() ? p["url"].get<std::string>() : "";
    const std::string path = "/api/esign/webhook/" + domain + "/" + esign_webhook_token(keys, domain);
    if (url.rfind("https://", 0) != 0 || url.size() <= path.size() || url.compare(url.size() - path.size(), path.size(), path) != 0 ||
        url.find_first_of(" \r\n\"'<>?#", 0) != std::string::npos) {
        crm_json(sock, "422 Unprocessable Entity", json{{"error", "the address must be https and end with this site's webhook path"}, {"code", "invalid_webhook_url"}});
        return;
    }
    json creds;
    if (!esign::load_credentials(main, keys, domain, creds)) { api::error(sock, 500, "the provider credentials could not be read"); return; }
    std::string error;
    json out = esign::call("register-webhook", json{{"provider", prov.provider}, {"env", prov.env}, {"creds", creds}, {"url", url}}, error);
    crm::audit(main, who.id_text(), who.role, "esign_webhook_register", domain, "", out.empty() ? "failed" : "ok", ip, out.empty() ? "reason=" + error.substr(0, 120) : "provider=zapsign");
    if (out.empty()) { crm_json(sock, "502 Bad Gateway", json{{"error", "the provider refused the webhook"}, {"code", "esign_webhook_register_failed"}}); return; }
    crm_json(sock, "200 OK", json{{"ok", true}});
}

inline void esign_put_config(int sock, store::Handle main, const CrmActor& who, const std::string& domain, const json& p) {
    crm::SiteKeys keys;
    if (!crm::load_site_keys(main, domain, keys)) { crm_not_found(sock); return; }
    std::string provider = p.is_object() && p.value("provider", json()).is_string() ? p["provider"].get<std::string>() : "";
    std::string env = p.is_object() && p.value("env", json()).is_string() ? p["env"].get<std::string>() : "";
    if (!esign::valid_provider(provider)) { crm_json(sock, "422 Unprocessable Entity", json{{"error", "unknown provider"}, {"code", "invalid_provider"}}); return; }
    if (!esign::valid_env(env)) { crm_json(sock, "422 Unprocessable Entity", json{{"error", "env must be sandbox or production"}, {"code", "invalid_env"}}); return; }
    json creds = p.contains("credentials") ? p["credentials"] : json::object();
    bool shape_ok = creds.is_object() && creds.size() <= 8;
    if (shape_ok)
        for (auto& [k, v] : creds.items())
            if (k.empty() || k.size() > 64 || !v.is_string() || v.get<std::string>().size() > 4096) shape_ok = false;
    if (!shape_ok) { crm_json(sock, "422 Unprocessable Entity", json{{"error", "credentials must be an object of short strings"}, {"code", "invalid_credentials"}}); return; }
    // Manual gov.br needs no secret; DocuSign signs a JWT with its own key set; every other provider needs an API token.
    if (provider != "govbr" && provider != "docusign" && creds.value("api_token", "").empty()) {
        crm_json(sock, "422 Unprocessable Entity", json{{"error", "api_token is required"}, {"code", "invalid_credentials"}});
        return;
    }
    if (provider == "docusign") {   // integration key + user id (+ account id) + RSA private key of the integration key
        bool ok = true;
        for (auto& [k, v] : creds.items()) if (k != "integration_key" && k != "user_id" && k != "account_id" && k != "private_key") ok = false;
        std::string account = creds.value("account_id", "");
        ok = ok && core::esign_provider::is_uuid(creds.value("integration_key", "")) && core::esign_provider::is_uuid(creds.value("user_id", "")) &&
             (account.empty() || core::esign_provider::is_uuid(account)) && esign::docusign_key_ok(creds.value("private_key", ""));
        if (!ok) {
            crm_json(sock, "422 Unprocessable Entity", json{{"error", "integration_key, user_id and an RSA private_key (2048 bits or more) are required"}, {"code", "invalid_credentials"}});
            return;
        }
    }
    if (provider == "d4sign") {   // the document goes into a safe the owner names; cryptKey is optional (accounts that enable it)
        std::string safe = creds.value("safe_uuid", "");
        for (auto& [k, v] : creds.items())
            if (k != "api_token" && k != "crypt_key" && k != "safe_uuid") { safe.clear(); break; }
        if (!core::esign_provider::is_uuid(safe)) {
            crm_json(sock, "422 Unprocessable Entity", json{{"error", "safe_uuid (the D4Sign safe) is required"}, {"code", "invalid_credentials"}});
            return;
        }
    }
    json pages = esign::get_provider(main, domain).pages;
    if (p.contains("pages")) {
        pages = p["pages"];
        bool ok = pages.is_array() && !pages.empty() && pages.size() <= 20;
        if (ok) for (const json& pg : pages) {
            std::string n = pg.is_string() ? pg.get<std::string>() : "";
            if (n.size() < 6 || n.size() > 100 || n.compare(n.size() - 5, 5, ".html") != 0 || n.find("..") != std::string::npos || n[0] == '/' ||
                n.find_first_not_of("ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789._/-") != std::string::npos) ok = false;
        }
        if (!ok) { crm_json(sock, "422 Unprocessable Entity", json{{"error", "pages must be a list of .html page names"}, {"code", "invalid_pages"}}); return; }
    }
    if (!esign::save_provider(main, keys, domain, provider, env, creds, pages)) { api::error(sock, 500, "could not save the provider"); return; }
    // The audit entry names the provider and environment only; credentials never reach it.
    crm::audit(main, who.id_text(), who.role, "esign_config", domain, provider, "ok", who.ip, "env=" + env);
    if (!esign_publish(main, keys, domain, pages)) { api::error(sock, 500, "saved, but the site could not be published"); return; }
    crm_json(sock, "200 OK", esign_config_json(main, keys, domain));
}

struct EsignReply {
    std::string status;
    json body;
};

// Starts a request at the provider for an existing record. The provider call can fail: the request is then kept as
// "error" (no document data, no provider body) and the answer is 502. `actor` is who is asked for in the audit.
inline EsignReply esign_start(store::Handle main, const crm::SiteKeys& keys, const std::string& domain, const crm::Rec& rec,
                              const std::string& pdf, const std::string& name, const json& signer,
                              const std::string& actor, const std::string& role, const std::string& ip,
                              const std::string& doc_type = "pdf") {   // `pdf` holds the document's bytes, whatever its type
    esign::Provider prov = esign::get_provider(main, domain);
    if (!prov.configured) return {"409 Conflict", json{{"error", "no signature provider is configured for this site"}, {"code", "esign_provider_missing"}}};
    json creds;
    if (!esign::load_credentials(main, keys, domain, creds)) return {"500 Internal Server Error", json{{"error", "the provider credentials could not be read"}}};
    std::string error;
    json out = esign::call("create", json{{"provider", prov.provider}, {"env", prov.env}, {"creds", creds}, {"pdf_b64", core::base64::encode(pdf)}, {"doc_type", doc_type}, {"name", name}, {"signer", signer}, {"site_url", "https://" + domain + "/"}}, error);
    std::string id;
    if (out.empty()) {
        if (esign::create_request(main, keys, domain, rec.id, rec.form_id, prov.provider, "", signer, id)) esign::set_state(main, domain, id, "error");
        crm::audit(main, actor, role, "esign_request", domain, id, "failed", ip, "provider=" + prov.provider + " reason=" + error.substr(0, 120));
        std::cerr << "esign: provider " << prov.provider << " create failed: " << error.substr(0, 120) << std::endl;  // fixed phrases only, never a token or a body
        return {"502 Bad Gateway", json{{"error", "the signature provider could not create the document"}, {"code", "esign_provider_failed"}, {"request_id", id}}};
    }
    std::string external = out.value("external_id", ""), url = out.value("sign_url", "");
    json embed = out.contains("embed") && out["embed"].is_object() ? out["embed"] : json();
    if (external.empty() || !esign::create_request(main, keys, domain, rec.id, rec.form_id, prov.provider, external, signer, id))
        return {"500 Internal Server Error", json{{"error", "could not store the request"}}};
    crm::audit(main, actor, role, "esign_request", domain, id, "ok", ip, "provider=" + prov.provider + " record=" + rec.id);
    esign_auto::keep_sign_url(main, keys, domain, id, rec.id, rec.form_id, url);
    json reply = {{"id", id}, {"state", "pending"}, {"provider", prov.provider}, {"sign_url", url}};
    if (!embed.is_null()) reply["embed"] = embed;  // providers without a signing link are signed in an embedded widget
    return {"201 Created", reply};
}

inline bool esign_signer(const json& p, json& signer) {
    json s = p.is_object() ? p.value("signer", json::object()) : json::object();
    std::string name = s.is_object() && s.value("name", json()).is_string() ? s["name"].get<std::string>() : "";
    std::string email = s.is_object() && s.value("email", json()).is_string() ? s["email"].get<std::string>() : "";
    if (name.empty() || name.size() > 200 || email.size() < 3 || email.size() > 254 || email.find('@') == std::string::npos) return false;
    signer = json{{"name", name}, {"email", email}};
    return true;
}

// Owner route: sign an uploaded PDF (base64) for a record of the CRM.
inline void esign_create_request(int sock, store::Handle main, const CrmActor& who, const std::string& domain,
                                 const std::string& record_id, const json& p) {
    crm::SiteKeys keys;
    if (!crm::load_site_keys(main, domain, keys)) { crm_not_found(sock); return; }
    crm::Rec rec;
    bool found = false;
    if (!crm::read_record(main, keys, domain, record_id, rec, found, false) || !found) { crm_not_found(sock); return; }
    esign::Provider owner_prov = esign::get_provider(main, domain);
    if (!owner_prov.configured) { crm_json(sock, "409 Conflict", json{{"error", "no signature provider is configured for this site"}, {"code", "esign_provider_missing"}}); return; }
    if (owner_prov.provider == "govbr") { crm_json(sock, "409 Conflict", json{{"error", "gov.br signs through the site's button only"}, {"code", "esign_govbr_button_only"}}); return; }
    auto bad = [&](const std::string& msg) { crm_json(sock, "422 Unprocessable Entity", json{{"error", msg}, {"code", "invalid_document"}}); };
    if (!p.is_object() || !p.value("pdf_b64", json()).is_string()) { bad("pdf_b64 is required"); return; }
    const std::string& b64 = p["pdf_b64"].get_ref<const std::string&>();
    std::string pdf;
    if (b64.size() > crm::max_upload_bytes() * 4 / 3 + 8 || !core::base64::decode(b64, pdf) || pdf.size() > crm::max_upload_bytes()) { bad("the document is not valid or is too large"); return; }
    if (pdf.compare(0, 5, "%PDF-") != 0) { bad("the document must be a PDF"); return; }
    json signer;
    if (!esign_signer(p, signer)) { crm_json(sock, "422 Unprocessable Entity", json{{"error", "signer name and e-mail are required"}, {"code", "invalid_signer"}}); return; }
    std::string name = p.value("name", json()).is_string() ? p["name"].get<std::string>().substr(0, 120) : "Documento";
    EsignReply r = esign_start(main, keys, domain, rec, pdf, name, signer, who.id_text(), who.role, who.ip);
    crm_json(sock, r.status, r.body);
}

// The document the site's button signs: PUT {name, pdf_b64} / GET (metadata only) / DELETE.
inline void esign_document_route(int sock, store::Handle main, const CrmActor& who, const std::string& domain, const std::string& method, const json& p) {
    crm::SiteKeys keys;
    if (!crm::load_site_keys(main, domain, keys)) { crm_not_found(sock); return; }
    auto meta = [&]() {
        esign::Document d = esign::load_document(main, keys, domain, false);
        return json{{"configured", d.found}, {"name", d.found ? json(d.name) : json(nullptr)}, {"size", d.found ? json(d.size) : json(nullptr)}};
    };
    if (method == "GET") { crm_json(sock, "200 OK", meta()); return; }
    if (method == "DELETE") {
        esign::delete_document(main, domain);
        crm::audit(main, who.id_text(), who.role, "esign_document", domain, "", "removed", who.ip, "");
        if (esign::get_provider(main, domain).configured && !esign_publish(main, keys, domain, esign::get_provider(main, domain).pages)) { api::error(sock, 500, "removed, but the site could not be published"); return; }
        crm_json(sock, "200 OK", meta());
        return;
    }
    if (method != "PUT") { api::error(sock, 405, "method not allowed"); return; }
    auto bad = [&](const std::string& msg) { crm_json(sock, "422 Unprocessable Entity", json{{"error", msg}, {"code", "invalid_document"}}); };
    if (!p.is_object() || !p.value("pdf_b64", json()).is_string()) { bad("pdf_b64 is required"); return; }
    const std::string& b64 = p["pdf_b64"].get_ref<const std::string&>();
    std::string pdf;
    if (b64.size() > crm::max_upload_bytes() * 4 / 3 + 8 || !core::base64::decode(b64, pdf) || pdf.empty() || pdf.size() > crm::max_upload_bytes()) { bad("the document is not valid or is too large"); return; }
    if (pdf.compare(0, 5, "%PDF-") != 0) { bad("the document must be a PDF"); return; }
    std::string name = p.value("name", json()).is_string() ? p["name"].get<std::string>().substr(0, 120) : "";
    if (name.empty()) name = "Documento";
    if (!esign::save_document(main, keys, domain, name, pdf)) { api::error(sock, 500, "could not save the document"); return; }
    crm::audit(main, who.id_text(), who.role, "esign_document", domain, "", "ok", who.ip, "size=" + std::to_string(pdf.size()) + " sha256=" + crm::sha256_hex(pdf));
    if (esign::get_provider(main, domain).configured && !esign_publish(main, keys, domain, esign::get_provider(main, domain).pages)) { api::error(sock, 500, "saved, but the site could not be published"); return; }
    crm_json(sock, "200 OK", meta());
}

// ---- public button endpoints (4.0) ----
// GET  /api/esign/<domain>/token   -> {"t": "<ts>.<nonce>.<mac>"}, valid for ESIGN_TOKEN_SECONDS (600), single use
// POST /api/esign/<domain>/request -> {t, signer:{name,email}, consent:true}; creates a CRM record "esign" for the visitor
// (the consent is stored with it) and starts the request. Protected by: same-site origin, the per-IP limit of the
// router, a single-use token, and a per-site hourly cap so a visitor cannot spend the owner's provider quota.

inline std::string esign_token_mac(const std::string& domain, const std::string& ts, const std::string& nonce) {
    unsigned char key[32];
    const char* secret = std::getenv("DEPLOY_SECRET");
    if (!secret || !*secret) return "";
    crm::hmac_raw(reinterpret_cast<const unsigned char*>(secret), std::strlen(secret), "esign-token-v1", key);
    return crm::hmac_hex(key, 32, domain + "|" + ts + "|" + nonce);
}

inline long long esign_env_int(const char* name, long long fallback) {
    const char* v = std::getenv(name);
    long long n = v && *v ? std::atoll(v) : fallback;
    return n >= 1 ? n : fallback;
}

// gov.br manual mode, public steps keyed by the request's upload key: GET document.<key> serves the document to sign, POST
// upload.<key> {pdf_b64} receives the signed PDF. The key is checked, the request must be gov.br, pending and recent; the file
// must be a PDF with a digital signature (a structural check, not a cryptographic one). The signed PDF and the state change
// commit together, so two uploads at once store one file.
inline void esign_govbr_step(int sock, store::Handle main, const crm::SiteKeys& keys, const std::string& domain, bool download,
                             const std::string& key, const json& p, const std::string& client_ip) {
    auto fail = [&](const std::string& status, const std::string& code, const std::string& msg) { crm_json(sock, status, json{{"error", msg}, {"code", code}}); };
    esign::Provider prov = esign::get_provider(main, domain);
    std::string site, id;
    if (!prov.configured || prov.provider != "govbr" || !core::esign_provider::govbr_key_ok(key) ||
        !esign::find_by_external(main, "govbr", esign::govbr_key_hash(key), site, id) || site != domain) { crm_not_found(sock); return; }
    esign::Request req = esign::get_request(main, keys, domain, id);
    if (!req.found || req.provider != "govbr") { crm_not_found(sock); return; }
    if (req.state != "pending") { fail("409 Conflict", "esign_already_done", "this document was already sent"); return; }
    if (api::now_epoch() - req.created > esign_env_int("ESIGN_GOVBR_HOURS", 72) * 3600) { fail("410 Gone", "esign_key_expired", "this request expired, start again"); return; }
    esign::Document doc = esign::load_document(main, keys, domain, true);
    if (!doc.found) { fail("409 Conflict", "esign_document_missing", "signing is not available on this site"); return; }
    if (download) {
        std::string ascii;
        for (unsigned char c : doc.name) ascii += (std::isalnum(c) || c == '-' || c == '_' || c == '.') ? static_cast<char>(c) : '_';
        if (ascii.empty()) ascii = "documento";
        crm_reply(sock, "200 OK", "application/pdf", doc.pdf,
                  "Content-Disposition: attachment; filename=\"" + ascii + ".pdf\"\r\n"   // nosniff comes with the edge's security headers
                  "Content-Security-Policy: sandbox; default-src 'none'\r\nCache-Control: no-store\r\n");
        return;
    }
    std::string b64 = p.is_object() && p.value("pdf_b64", json()).is_string() ? p["pdf_b64"].get<std::string>() : "";
    std::string pdf;
    if (b64.empty() || b64.size() > crm::max_upload_bytes() * 4 / 3 + 8 || !core::base64::decode(b64, pdf) || pdf.empty() || pdf.size() > crm::max_upload_bytes()) {
        fail("422 Unprocessable Entity", "esign_file_invalid", "the file is not valid or is too large");
        return;
    }
    if (pdf.compare(0, 5, "%PDF-") != 0) { fail("422 Unprocessable Entity", "esign_not_pdf", "the file must be a PDF"); return; }
    if (!core::esign_provider::pdf_has_digital_signature(pdf)) {
        crm::audit(main, "visitor", "visitor", "esign_signed", domain, id, "denied", client_ip, "govbr no digital signature");
        fail("422 Unprocessable Entity", "esign_signature_missing", "the file has no digital signature");
        return;
    }
    if (crm::attachment_bytes(main, domain) + static_cast<long long>(pdf.size()) > crm::site_storage_limit()) {
        fail("413 Payload Too Large", "esign_storage_full", "this site cannot store more files");
        return;
    }
    bool same = core::esign_provider::pdf_extends(pdf, doc.pdf);
    int rc = 0;
    crm::Tx tx(main);
    bool ok = tx.ok && crm::insert_attachment(main, keys, domain, req.form_id, req.record_id, "esign", "signed", "documento-assinado.pdf", pdf, rc);
    esign::Move m = ok ? esign::set_state(main, domain, id, "signed") : esign::Move::Error;
    if (m == esign::Move::Same || m == esign::Move::Refused) { fail("409 Conflict", "esign_already_done", "this document was already sent"); return; }  // the Tx rolls back
    if (!ok || m != esign::Move::Changed) { api::error(sock, 503, "storage is busy, try again"); return; }
    esign::set_attach_pending(main, domain, id, false);
    if (!tx.commit()) { api::error(sock, 503, "storage is busy, try again"); return; }
    crm::audit(main, "visitor", "visitor", "esign_signed", domain, id, "ok", client_ip,
               "govbr structure-only same_document=" + std::string(same ? "yes" : "no") + " sha256=" + crm::sha256_hex(pdf));
    crm_json(sock, "200 OK", json{{"state", "signed"}});
}

// ---- shared by the button's /request and the page's /document (openspec: esign-sign-page-document) ----

// A page token is "<ts>.<nonce>.<mac>", valid for ESIGN_TOKEN_SECONDS.
inline bool esign_token_ok(const std::string& domain, const std::string& token, long long now) {
    size_t d1 = token.find('.'), d2 = d1 == std::string::npos ? d1 : token.find('.', d1 + 1);
    bool valid = d2 != std::string::npos && d1 > 0 && d1 <= 12 && token.find_first_not_of("0123456789", 0) == d1;
    if (!valid) return false;
    std::string ts = token.substr(0, d1), nonce = token.substr(d1 + 1, d2 - d1 - 1), given = token.substr(d2 + 1), want = esign_token_mac(domain, ts, nonce);
    long long issued = std::atoll(ts.c_str());
    return !want.empty() && given.size() == want.size() && CRYPTO_memcmp(given.data(), want.data(), want.size()) == 0 &&
           now - issued <= esign_env_int("ESIGN_TOKEN_SECONDS", 600) && issued - now <= 5;
}

// Answers 429 and returns true when the site already reached its hourly cap, so a visitor cannot spend the owner's provider quota.
inline bool esign_hourly_capped(int sock, store::Handle main, const std::string& domain, const std::string& client_ip, long long now) {
    crm::Stmt c(main, "SELECT COUNT(*) FROM esign_requests WHERE site_domain = ? AND created_epoch > ?");
    if (!c) return false;
    c.text(1, domain); c.i64(2, now - 3600);
    if (c.row() && c.col_i64(0) >= esign_env_int("ESIGN_SITE_HOURLY", 30)) {
        crm::audit(main, "visitor", "visitor", "esign_request", domain, "", "denied", client_ip, "hourly limit");
        crm_json(sock, "429 Too Many Requests", json{{"error", "too many signature requests, try again later"}, {"code", "esign_rate_limited"}});
        return true;
    }
    return false;
}

// Single use: the token digest is remembered until it would have expired anyway. Answers 409 and returns false when it was used.
inline bool esign_token_spend(int sock, store::Handle main, const std::string& domain, const std::string& token, long long now) {
    crm::Stmt rec(main, store::sql::insert_ignore("crm_recent (digest, expires_at) VALUES (?, ?)"));
    if (!rec) return true;
    rec.text(1, "esign|" + domain + "|" + token); rec.i64(2, now + esign_env_int("ESIGN_TOKEN_SECONDS", 600) + 10);
    rec.step();
    if (store::changes(main) == 0) { crm_json(sock, "409 Conflict", json{{"error", "this request was already sent"}, {"code", "esign_token_used"}}); return false; }
    return true;
}

// A Word file is a zip with word/document.xml and [Content_Types].xml. This reads only the zip's central directory (the list of
// names and sizes at the end of the file): nothing is decompressed, so a zip bomb costs nothing here. The declared sizes are capped.
inline bool esign_docx_looks_valid(const std::string& b) {
    auto u16 = [&](size_t o) { return static_cast<size_t>(static_cast<unsigned char>(b[o])) | (static_cast<size_t>(static_cast<unsigned char>(b[o + 1])) << 8); };
    auto u32 = [&](size_t o) { return u16(o) | (u16(o + 2) << 16); };
    if (b.size() < 22 || b.compare(0, 4, std::string("PK\x03\x04", 4)) != 0) return false;
    size_t lowest = b.size() > 22 + 65535 ? b.size() - 22 - 65535 : 0, eocd = std::string::npos;
    for (size_t i = b.size() - 22 + 1; i-- > lowest;) {
        if (b.compare(i, 4, std::string("PK\x05\x06", 4)) == 0) { eocd = i; break; }
    }
    if (eocd == std::string::npos) return false;
    size_t entries = u16(eocd + 10), dir_size = u32(eocd + 12), dir_at = u32(eocd + 16);
    if (entries == 0 || entries == 0xFFFF || dir_at == 0xFFFFFFFFu || dir_at > b.size() || dir_size > b.size() - dir_at || entries > 5000) return false;
    size_t pos = dir_at, end = dir_at + dir_size, declared = 0;
    bool has_document = false, has_types = false;
    for (size_t n = 0; n < entries; ++n) {
        if (pos + 46 > end || b.compare(pos, 4, std::string("PK\x01\x02", 4)) != 0) return false;
        size_t name_len = u16(pos + 28), extra_len = u16(pos + 30), comment_len = u16(pos + 32);
        if (pos + 46 + name_len + extra_len + comment_len > end) return false;
        std::string name = b.substr(pos + 46, name_len);
        if (name == "word/document.xml") has_document = true;
        if (name == "[Content_Types].xml") has_types = true;
        declared += u32(pos + 24);
        if (declared > 256u * 1024u * 1024u) return false;
        pos += 46 + name_len + extra_len + comment_len;
    }
    return has_document && has_types;
}

// The fields of the page's own form, as lines of text for the owner to read in the CRM ("chave: valor"). Only flat text values; limited.
inline std::string esign_page_data_text(const json& dados) {
    if (!dados.is_object()) return "";
    std::string out;
    size_t count = 0;
    for (auto it = dados.begin(); it != dados.end() && count < 200; ++it, ++count) {
        std::string value;
        if (it.value().is_string()) value = it.value().get<std::string>();
        else if (it.value().is_number() || it.value().is_boolean()) value = it.value().dump();
        else continue;
        std::string key = it.key().substr(0, 60);
        for (char& c : key) if (static_cast<unsigned char>(c) < 32) c = ' ';
        for (char& c : value) if (static_cast<unsigned char>(c) < 32 && c != '\n') c = ' ';
        out += key + ": " + value.substr(0, 500) + "\n";
        if (out.size() > 32 * 1024) { out.resize(32 * 1024); break; }
    }
    return out;
}

// POST /api/esign/<domain>/document: the page sends the document it built ({document:{name, docx_b64|pdf_b64}, signer, consent,
// dados?, t?}); it is signed at the provider; the answer is {sign_url, state} (or embed). Needs no fixed document on the site.
// The `dados` of the page stay in the site's CRM record and are never sent to the provider.
// Files the visitor attaches on the page (ID photos, vehicle papers): at most 5, 8 MiB each and 20 MiB together, and the type is
// decided from the bytes (PDF, PNG, JPEG or Word), never from the name. They are stored sealed on the record and are never sent to
// the provider. A bad file refuses the whole request, so no record is ever left half done.
struct EsignAttachment { std::string field, kind, name, content; };

inline bool esign_page_attachments(const json& p, std::vector<EsignAttachment>& out, std::string& why) {
    const json att = p.value("attachments", json::array());
    if (att.is_null() || (att.is_array() && att.empty())) return true;
    if (!att.is_array() || att.size() > 5) { why = "at most 5 attachments"; return false; }
    size_t total = 0;
    for (const json& a : att) {
        if (!a.is_object() || !a.value("b64", json()).is_string()) { why = "an attachment is not valid"; return false; }
        EsignAttachment f;
        f.field = a.value("field", json()).is_string() ? a["field"].get<std::string>() : "";
        if (f.field.empty() || f.field.size() > 40 || f.field.find_first_not_of("abcdefghijklmnopqrstuvwxyz0123456789_-") != std::string::npos) { why = "an attachment has no valid field"; return false; }
        const std::string& b64 = a["b64"].get_ref<const std::string&>();
        if (b64.empty() || b64.size() > 8u * 1024u * 1024u * 4u / 3u + 8u || !core::base64::decode(b64, f.content) || f.content.empty() || f.content.size() > 8u * 1024u * 1024u) { why = "an attachment is empty or too large"; return false; }
        total += f.content.size();
        if (total > 20u * 1024u * 1024u) { why = "the attachments are too large together"; return false; }
        const std::string kind = core::multipart::detect(f.content).kind;
        if (kind != "pdf" && kind != "png" && kind != "jpeg" && kind != "docx") { why = "an attachment is not a PDF, image or Word file"; return false; }
        f.kind = kind;
        f.name = a.value("name", json()).is_string() ? a["name"].get<std::string>() : f.field + "." + kind;
        for (char& c : f.name) if (static_cast<unsigned char>(c) < 32 || c == '/' || c == '\\') c = '_';
        if (f.name.size() > 120) f.name.resize(120);
        out.push_back(std::move(f));
    }
    return true;
}

// ---- reading of personal documents (openspec: ai-edit-reaches-desmultado-quality, platform-document-reading) ---------------------
// POST /api/esign/<site>/read {type, consent, file: {mime, b64}} -> {fields}. The engine (document_reader.py) asks the AI provider to read the
// CNH, CRLV, cartão CNPJ or QSA and gives back one short checked text per field. The image and the values are never stored or logged
// here: the audit has the site, the type, the result and the cost; the table keeps how many reads were made this month.
inline bool esign_reading_enabled(store::Handle main, const std::string& domain) {
    crm::Stmt s(main, "SELECT enabled FROM esign_reading WHERE site_domain = ?");
    if (!s) return false;
    s.text(1, domain);
    return s.row() && s.col_i64(0) != 0;
}

inline json esign_reading_json(store::Handle main, const std::string& domain) {
    const std::string month = api::now_string().substr(0, 7);
    json out = {{"enabled", false}, {"month", month}, {"reads", 0}, {"cost_usd", 0.0}};
    crm::Stmt s(main, "SELECT enabled, month, reads, cost_micros FROM esign_reading WHERE site_domain = ?");
    if (s) {
        s.text(1, domain);
        if (s.row()) {
            out["enabled"] = s.col_i64(0) != 0;
            if (s.col_text(1) == month) { out["reads"] = s.col_i64(2); out["cost_usd"] = static_cast<double>(s.col_i64(3)) / 1e6; }
        }
    }
    const char* llm = std::getenv("LLM_ENABLED");
    out["ai_enabled"] = !(llm && (std::string(llm) == "false" || std::string(llm) == "0" || std::string(llm) == "no" || std::string(llm) == "off"));
    return out;
}

// Owner: GET .../crm/esign/wiring. What the site's pages declare about the document (bound fields, attachments, reading, send button) and what is
// still missing, read from the published files by the engine. Read only: it is how the owner sees what the AI wired.
inline void esign_wiring_route(int sock, store::Handle main, const std::string& domain) {
    std::string engine = api::engine_dir();
    if (engine.empty()) { api::error(sock, 503, "the wiring view is not available"); return; }
    int rc = -1;
    json input = json{{"site_dir", engine + "/output/" + domain}, {"templates", esign::templates_for_engine(main, domain)}};
    std::string out = api::run_process({"python3", engine + "/esign_templates.py", "wiring"}, 20, rc, 256 * 1024, input.dump());
    json r = json::parse(out, nullptr, false);
    if (rc != 0 || !r.is_object() || !r.value("pages", json()).is_object()) { api::error(sock, 503, "the wiring view is not available"); return; }
    crm_json(sock, "200 OK", json{{"pages", r["pages"]}, {"open", r.value("open", json::array())}});
}

// Owner: GET/PUT .../crm/esign/reading ({enabled}). Off until the owner turns it on; turning it on is audited.
inline void esign_reading_route(int sock, store::Handle main, const CrmActor& who, const std::string& domain, const std::string& method, const json& p, const std::string& ip) {
    if (method == "GET") { crm_json(sock, "200 OK", esign_reading_json(main, domain)); return; }
    if (method != "PUT" || !p.is_object() || !p.value("enabled", json()).is_boolean()) {
        crm_json(sock, "422 Unprocessable Entity", json{{"error", "enabled must be true or false"}, {"code", "invalid_reading"}});
        return;
    }
    const bool on = p["enabled"].get<bool>();
    crm::Stmt ins(main, store::sql::insert_ignore("esign_reading (site_domain, enabled) VALUES (?, 0)"));
    if (ins) { ins.text(1, domain); ins.step(); }
    crm::Stmt u(main, "UPDATE esign_reading SET enabled = ? WHERE site_domain = ?");
    if (!u) { api::error(sock, 500, "could not save"); return; }
    u.i64(1, on ? 1 : 0); u.text(2, domain); u.run();
    crm::audit(main, who.id_text(), who.role, "esign_reading_config", domain, "", on ? "enabled" : "disabled", ip, "");
    crm_json(sock, "200 OK", esign_reading_json(main, domain));
}

inline bool esign_read_magic_ok(const std::string& mime, const std::string& b) {
    if (mime == "image/jpeg") return b.size() > 3 && b.compare(0, 3, "\xff\xd8\xff") == 0;
    if (mime == "image/png") return b.size() > 8 && b.compare(0, 8, "\x89PNG\r\n\x1a\n") == 0;
    if (mime == "application/pdf") return b.compare(0, 5, "%PDF-") == 0;
    return esign_docx_looks_valid(b);
}

inline void esign_page_read(int sock, store::Handle main, const std::string& domain, const json& p, const std::string& client_ip) {
    auto reject = [&](const char* status, const char* code, const char* msg) { crm_json(sock, status, json{{"error", msg}, {"code", code}}); };
    if (!p.is_object()) { reject("422 Unprocessable Entity", "esign_read_file_invalid", "a JSON body is required"); return; }
    if (!(p.value("consent", json()).is_boolean() && p["consent"].get<bool>())) { reject("422 Unprocessable Entity", "esign_read_consent_required", "the visitor must agree to the reading"); return; }
    const std::string type = p.value("type", json()).is_string() ? p["type"].get<std::string>() : "";
    if (type != "cnh" && type != "crlv" && type != "cnpj" && type != "qsa") { reject("422 Unprocessable Entity", "esign_read_type_invalid", "unknown document type"); return; }
    if (!esign_reading_enabled(main, domain)) { reject("409 Conflict", "esign_read_off", "reading documents is not turned on for this site"); return; }
    const json file = p.value("file", json());
    const std::string mime = file.is_object() && file.value("mime", json()).is_string() ? file["mime"].get<std::string>() : "";
    const std::string b64 = file.is_object() && file.value("b64", json()).is_string() ? file["b64"].get<std::string>() : "";
    static const size_t kMax = 8u * 1024u * 1024u;
    std::string bytes;
    const bool mime_ok = mime == "image/jpeg" || mime == "image/png" || mime == "application/pdf" ||
                         mime == "application/vnd.openxmlformats-officedocument.wordprocessingml.document";
    if (!mime_ok || b64.empty() || b64.size() > kMax * 4 / 3 + 8 || !core::base64::decode(b64, bytes) || bytes.empty() || bytes.size() > kMax || !esign_read_magic_ok(mime, bytes)) {
        reject("422 Unprocessable Entity", "esign_read_file_invalid", "send a JPG, PNG, PDF or Word file of up to 8 MB");
        return;
    }
    // Limits: one visitor (a hash of the address) and the whole site. The attempt is counted before the provider is asked, so failures count too.
    const long long now = api::now_epoch();
    const std::string who = crm::audit_ip_hash(client_ip);
    {
        crm::Stmt old(main, "DELETE FROM esign_read_log WHERE ts_epoch < ?");
        if (old) { old.i64(1, now - 86400); old.run(); }
        crm::Stmt a(main, "SELECT COUNT(*) FROM esign_read_log WHERE site_domain = ? AND ip_hash = ? AND ts_epoch > ?");
        crm::Stmt b(main, "SELECT COUNT(*) FROM esign_read_log WHERE site_domain = ? AND ts_epoch > ?");
        bool capped = false;
        if (a) { a.text(1, domain); a.text(2, who); a.i64(3, now - 3600); capped = a.row() && a.col_i64(0) >= esign_env_int("ESIGN_READ_HOURLY", 12); }
        if (!capped && b) { b.text(1, domain); b.i64(2, now - 86400); capped = b.row() && b.col_i64(0) >= esign_env_int("ESIGN_READ_SITE_DAILY", 300); }
        if (capped) {
            crm::audit(main, "visitor", "visitor", "esign_read", domain, "", "denied", client_ip, "type=" + type + " limit");
            reject("429 Too Many Requests", "esign_read_rate_limited", "too many readings, try again later");
            return;
        }
        crm::Stmt ins(main, "INSERT INTO esign_read_log (site_domain, ip_hash, ts_epoch) VALUES (?, ?, ?)");
        if (ins) { ins.text(1, domain); ins.text(2, who); ins.i64(3, now); ins.run(); }
    }
    std::string engine = api::engine_dir();
    if (engine.empty()) { reject("503 Service Unavailable", "esign_reading_unavailable", "reading documents is not available right now"); return; }
    int rc = -1;
    std::string out = api::run_process({"python3", engine + "/document_reader.py", "read"}, 75, rc, 64 * 1024,
                                       json{{"type", type}, {"mime", mime}, {"b64", b64}, {"site", domain}}.dump());
    json result = json::parse(out, nullptr, false);
    if (rc == 0 && result.is_object() && result.value("fields", json()).is_object()) {
        const double cost = result.value("cost_usd", 0.0);
        const std::string month = api::now_string().substr(0, 7);
        crm::Stmt ins(main, store::sql::insert_ignore("esign_reading (site_domain, enabled) VALUES (?, 1)"));
        if (ins) { ins.text(1, domain); ins.step(); }
        crm::Stmt u(main, "UPDATE esign_reading SET reads = CASE WHEN month = ? THEN reads + 1 ELSE 1 END, "
                          "cost_micros = CASE WHEN month = ? THEN cost_micros + ? ELSE ? END, month = ? WHERE site_domain = ?");
        if (u) { const long long micros = static_cast<long long>(cost * 1e6 + 0.5); u.text(1, month); u.text(2, month); u.i64(3, micros); u.i64(4, micros); u.text(5, month); u.text(6, domain); u.run(); }
        char buf[32];
        std::snprintf(buf, sizeof(buf), "%.6f", cost);
        crm::audit(main, "visitor", "visitor", "esign_read", domain, "", "ok", client_ip, "type=" + type + " cost=" + buf);
        crm_json(sock, "200 OK", json{{"fields", result["fields"]}});
        return;
    }
    // Only a fixed word about what went wrong: never the engine's or the provider's text, which could carry part of the document.
    if (rc == 10) {
        crm::audit(main, "visitor", "visitor", "esign_read", domain, "", "failed", client_ip, "type=" + type + " ai unavailable");
        reject("503 Service Unavailable", "esign_reading_unavailable", "reading documents is not available right now");
    } else if (rc == 11) {
        reject("422 Unprocessable Entity", "esign_read_file_invalid", "send a JPG, PNG, PDF or Word file of up to 8 MB");
    } else {
        crm::audit(main, "visitor", "visitor", "esign_read", domain, "", "failed", client_ip, "type=" + type + " provider failed");
        reject("502 Bad Gateway", "esign_reading_failed", "the document could not be read, fill the form by hand");
    }
}

inline void esign_page_document(int sock, store::Handle main, const crm::SiteKeys& keys, const std::string& domain, const json& p,
                                const std::string& client_ip, const std::string& user_agent) {
    auto reject = [&](const char* status, const char* code, const char* msg) { crm_json(sock, status, json{{"error", msg}, {"code", code}}); };
    if (!p.is_object()) { reject("422 Unprocessable Entity", "esign_file_invalid", "a JSON body is required"); return; }
    long long now = api::now_epoch();
    std::string token = p.value("t", json()).is_string() ? p["t"].get<std::string>() : "";
    if (!token.empty() && !esign_token_ok(domain, token, now)) { reject("403 Forbidden", "esign_token_invalid", "the page expired, reload it and try again"); return; }
    json signer;
    if (!esign_signer(p, signer)) { reject("422 Unprocessable Entity", "invalid_signer", "signer name and e-mail are required"); return; }
    if (!(p.value("consent", json()).is_boolean() && p["consent"].get<bool>())) { reject("422 Unprocessable Entity", "consent_required", "consent is required"); return; }

    // The page sends either a finished document ("document") or the values of one of the site's templates ("template"): the edge then
    // swaps the markers itself, so the page needs neither a Word library nor a copy of the template.
    json docj = p.value("document", json());
    const json tplj = p.value("template", json());
    const bool from_template = tplj.is_object();
    if (from_template == docj.is_object()) { reject("422 Unprocessable Entity", "esign_file_invalid", "send exactly one of document or template"); return; }
    std::string doc_type, bytes, template_docx, template_id;
    json template_meta, template_values = json::object();
    if (from_template) {
        template_id = tplj.value("id", json()).is_string() ? tplj["id"].get<std::string>() : "";
        const json given = tplj.value("values", json());
        bool shape = esign_template_ok_id(template_id) && given.is_object() && given.size() <= 60;
        if (shape) for (auto& [k, v] : given.items()) if (!v.is_string()) shape = false;
        if (!shape || !esign_template_load(main, domain, template_id, template_meta, template_docx)) {
            reject("422 Unprocessable Entity", "esign_template_invalid", "the template or its values are not valid");
            return;
        }
        for (const json& f : template_meta["fields"])   // only the template's own fields are read; anything else is dropped
            if (f.is_object() && f.value("key", json()).is_string() && given.contains(f["key"].get<std::string>()))
                template_values[f["key"].get<std::string>()] = given[f["key"].get<std::string>()];
        doc_type = "docx";
    } else {
        bool has_docx = docj.value("docx_b64", json()).is_string(), has_pdf = docj.value("pdf_b64", json()).is_string();
        if (has_docx == has_pdf) { reject("422 Unprocessable Entity", "esign_file_invalid", "send exactly one of docx_b64 or pdf_b64"); return; }
        doc_type = has_docx ? "docx" : "pdf";
        const std::string& b64 = docj[has_docx ? "docx_b64" : "pdf_b64"].get_ref<const std::string&>();
        if (b64.empty() || b64.size() > crm::max_upload_bytes() * 4 / 3 + 8 || !core::base64::decode(b64, bytes) || bytes.empty() || bytes.size() > crm::max_upload_bytes()) {
            reject("422 Unprocessable Entity", "esign_file_invalid", "the document is not valid or is too large");
            return;
        }
        // The first bytes must say what the document claims to be; nothing is sent to the provider otherwise.
        bool genuine = doc_type == "pdf" ? bytes.compare(0, 5, "%PDF-") == 0 : esign_docx_looks_valid(bytes);
        if (!genuine) { reject("422 Unprocessable Entity", "esign_file_invalid", doc_type == "pdf" ? "the document is not a PDF" : "the document is not a Word file"); return; }
    }

    esign::Provider prov = esign::get_provider(main, domain);
    // gov.br signs the site's fixed document by download; Word is only accepted where the provider's API takes it.
    if (prov.provider == "govbr" || (doc_type == "docx" && prov.provider != "zapsign")) {
        crm_json(sock, prov.provider == "govbr" ? "409 Conflict" : "422 Unprocessable Entity",
                 json{{"error", "this signature provider does not accept that kind of document from the page"}, {"code", "esign_document_type_unsupported"}});
        return;
    }
    std::vector<EsignAttachment> files;
    std::string why;
    if (!esign_page_attachments(p, files, why)) { crm_json(sock, "422 Unprocessable Entity", json{{"error", why}, {"code", "esign_attachment_invalid"}}); return; }
    if (!files.empty()) {
        long long incoming = 0;
        for (const EsignAttachment& f : files) incoming += static_cast<long long>(f.content.size());
        if (crm::attachment_bytes(main, domain) + incoming > crm::site_storage_limit()) {
            crm::audit(main, "visitor", "visitor", "esign_request", domain, "", "failed", client_ip, "attachment storage limit");
            crm_json(sock, "507 Insufficient Storage", json{{"error", "this site cannot accept files right now"}, {"code", "esign_attachment_storage"}});
            return;
        }
    }
    if (esign_hourly_capped(sock, main, domain, client_ip, now)) return;
    if (!token.empty() && !esign_token_spend(sock, main, domain, token, now)) return;

    if (from_template) {
        json upper = json::array();
        if (tplj.value("upper", json()).is_array())
            for (const json& k : tplj["upper"]) if (k.is_string() && upper.size() < 60) upper.push_back(k);
        json filled = esign_templates_engine("fill", json{{"docx_b64", core::base64::encode(template_docx)}, {"values", template_values}, {"upper", upper}}, 30, 8 * 1024 * 1024);
        std::string docx_out;
        if (!filled.contains("docx_b64") || !filled["docx_b64"].is_string() || !core::base64::decode(filled["docx_b64"].get<std::string>(), docx_out) ||
            docx_out.empty() || docx_out.size() > crm::max_upload_bytes()) {
            crm::audit(main, "visitor", "visitor", "esign_request", domain, template_id, "failed", client_ip, "template fill failed");
            crm_json(sock, "503 Service Unavailable", json{{"error", "signing is not available right now, try again later"}, {"code", "esign_unavailable"}});
            return;
        }
        bytes = docx_out;
        // Markers that stayed empty are for the owner: field names only, no values.
        std::string missing;
        if (filled.value("missing", json()).is_array())
            for (const json& k : filled["missing"]) if (k.is_string()) missing += (missing.empty() ? "" : ",") + k.get<std::string>();
        crm::audit(main, "visitor", "visitor", "esign_template_fill", domain, template_id, "ok", client_ip, missing.empty() ? "all markers filled" : "empty=" + missing.substr(0, 300));
    }

    std::string name = from_template ? (tplj.value("name", json()).is_string() ? tplj["name"].get<std::string>() : template_meta.value("name", ""))
                                     : (docj.value("name", json()).is_string() ? docj["name"].get<std::string>() : "");
    for (char& c : name) if (static_cast<unsigned char>(c) < 32) c = ' ';
    if (name.size() > 120) name.resize(120);
    if (name.find_first_not_of(' ') == std::string::npos) name = "Documento - " + signer["name"].get<std::string>().substr(0, 80);

    json values = {{"name", signer["name"]}, {"email", signer["email"]}, {"documento", name}};
    std::string dados = esign_page_data_text(p.value("dados", json()));
    if (!dados.empty()) values["dados"] = dados;
    json consent = {{"text", "Autorizo o uso dos meus dados para assinar o documento."}, {"version", "esign-v1"}, {"at", api::now_string()}};
    json meta = {{"source", "esign-page"}, {"user_agent", user_agent.substr(0, 120)}};
    std::string record_id;
    int rc = 0;
    {   // the record and its attachments are stored together or not at all
        crm::Tx tx(main);
        bool stored = tx.ok && crm::insert_record(main, keys, domain, "esign", 1, values, consent, meta, {}, 365, record_id, rc);
        for (size_t i = 0; stored && i < files.size(); ++i)
            stored = crm::insert_attachment(main, keys, domain, "esign", record_id, files[i].field, files[i].kind, files[i].name, files[i].content, rc);
        if (!stored || !tx.commit()) { api::error(sock, 503, "storage is busy, try again"); return; }
    }
    crm::Rec rec;
    bool found = false;
    if (!crm::read_record(main, keys, domain, record_id, rec, found, false) || !found) { api::error(sock, 500, "could not store the request"); return; }
    EsignReply r = esign_start(main, keys, domain, rec, bytes, name, signer, "visitor", "visitor", client_ip, doc_type);
    if (r.status.rfind("201", 0) == 0) {
        json reply = {{"sign_url", r.body.value("sign_url", "")}, {"state", "pending"}};
        if (r.body.contains("embed")) reply["embed"] = r.body["embed"];
        crm_json(sock, r.status, reply);
    }
    else crm_json(sock, r.status == "502 Bad Gateway" ? r.status : "503 Service Unavailable", json{{"error", "signing is not available right now, try again later"}, {"code", "esign_unavailable"}});
}

inline void handle_esign_public(int sock, const std::string& raw_domain, const std::string& action, const std::string& method, const json& p,
                                const std::string& client_ip, const std::string& origin, const std::string& referer, const std::string& user_agent) {
    std::string domain = lowercase(raw_domain);
    jobs::Db queue;
    if (!queue || !crm::active() || !api::valid_domain(domain)) { crm_not_found(sock); return; }
    store::Handle main = queue.db;
    crm::SiteKeys keys;
    // The document download of a gov.br request is a plain link: the unguessable key is its guard, not the Origin header.
    bool download = method == "GET" && action.rfind("document.", 0) == 0;
    const bool unsubscribe = method == "GET" && action.rfind("unsubscribe.", 0) == 0;   // a link in an e-mail: no Origin, the mac in the link is the guard
    if (!crm::load_site_keys(main, domain, keys) || !keys.enabled || (!download && !unsubscribe && !crm_origin_ok(main, domain, origin, referer))) { crm_not_found(sock); return; }
    if (unsubscribe) { esign_unsubscribe(sock, main, keys, domain, action); return; }
    auto unavailable = [&](const std::string& code) {
        crm_json(sock, "409 Conflict", json{{"error", "signing is not available on this site"}, {"code", code}});
    };
    if (!esign::get_provider(main, domain).configured) { unavailable("esign_provider_missing"); return; }
    if (method == "POST" && action == "document") { esign_page_document(sock, main, keys, domain, p, client_ip, user_agent); return; }
    if (method == "POST" && action == "read") { esign_page_read(sock, main, domain, p, client_ip); return; }
    if (method == "GET" && action.rfind("template.", 0) == 0) { esign_template_public(sock, main, domain, action.substr(9)); return; }
    if (!esign::load_document(main, keys, domain, false).found) { unavailable("esign_document_missing"); return; }
    if (download || (method == "POST" && action.rfind("upload.", 0) == 0)) {
        esign_govbr_step(sock, main, keys, domain, download, action.substr(download ? 9 : 7), p, client_ip);
        return;
    }
    if (action == "token" && method == "GET") {
        std::string ts = std::to_string(api::now_epoch()), nonce = crm::random_id().substr(0, 16), mac = esign_token_mac(domain, ts, nonce);
        if (mac.empty() || nonce.empty()) { api::error(sock, 503, "signing is not available"); return; }
        crm_json(sock, "200 OK", json{{"t", ts + "." + nonce + "." + mac}});
        return;
    }
    if (action != "request" || method != "POST") { crm_not_found(sock); return; }
    std::string token = p.is_object() && p.value("t", json()).is_string() ? p["t"].get<std::string>() : "";
    long long now = api::now_epoch();
    bool valid = esign_token_ok(domain, token, now);
    if (!valid) { crm_json(sock, "403 Forbidden", json{{"error", "the page expired, reload it and try again"}, {"code", "esign_token_invalid"}}); return; }
    json signer;
    if (!esign_signer(p, signer)) { crm_json(sock, "422 Unprocessable Entity", json{{"error", "signer name and e-mail are required"}, {"code", "invalid_signer"}}); return; }
    if (!(p.value("consent", json()).is_boolean() && p["consent"].get<bool>())) {
        crm_json(sock, "422 Unprocessable Entity", json{{"error", "consent is required"}, {"code", "consent_required"}});
        return;
    }
    if (esign_hourly_capped(sock, main, domain, client_ip, now)) return;
    if (!esign_token_spend(sock, main, domain, token, now)) return;

    esign::Document doc = esign::load_document(main, keys, domain, true);
    if (!doc.found) { unavailable("esign_document_missing"); return; }
    json values = {{"name", signer["name"]}, {"email", signer["email"]}, {"documento", doc.name}};
    json consent = {{"text", "Autorizo o uso dos meus dados para assinar o documento."}, {"version", "esign-v1"}, {"at", api::now_string()}};
    json meta = {{"source", "esign"}, {"user_agent", user_agent.substr(0, 120)}};
    std::string record_id;
    int rc = 0;
    if (!crm::insert_record(main, keys, domain, "esign", 1, values, consent, meta, {}, 365, record_id, rc)) { api::error(sock, 503, "storage is busy, try again"); return; }
    crm::Rec rec;
    bool found = false;
    if (!crm::read_record(main, keys, domain, record_id, rec, found, false) || !found) { api::error(sock, 500, "could not store the request"); return; }
    EsignReply r = esign_start(main, keys, domain, rec, doc.pdf, doc.name, signer, "visitor", "visitor", client_ip);
    // The visitor gets the link and the state, never ids of internal records.
    if (r.status.rfind("201", 0) == 0) {
        json reply = {{"sign_url", r.body.value("sign_url", "")}, {"state", "pending"}};
        if (r.body.contains("embed")) reply["embed"] = r.body["embed"];
        crm_json(sock, r.status, reply);
    }
    else crm_json(sock, r.status == "502 Bad Gateway" ? r.status : "503 Service Unavailable", json{{"error", "signing is not available right now, try again later"}, {"code", "esign_unavailable"}});
}

// Pulls the signed PDF (and the evidence report when the provider has one) into the record's attachments. A download
// that fails leaves attach_pending set so the reconciliation retries; the quota is respected and a refusal is audited.
inline void esign_collect(store::Handle main, const crm::SiteKeys& keys, const std::string& domain, const esign::Request& req) {
    if (!esign::claim_attach(main, domain, req.id)) return;  // another writer is collecting (or already did)
    esign::Provider prov = esign::get_provider(main, domain);
    json creds;
    std::string error;
    json out;
    if (prov.configured && prov.provider == req.provider && esign::load_credentials(main, keys, domain, creds))
        out = esign::call("fetch", json{{"provider", req.provider}, {"env", prov.env}, {"creds", creds}, {"external_id", req.external_id}}, error);
    std::string pdf, report;
    if (out.empty() || !core::base64::decode(out.value("pdf_b64", ""), pdf) || pdf.empty()) { esign::set_attach_pending(main, domain, req.id, true); return; }
    bool has_report = out.contains("report_b64") && core::base64::decode(out.value("report_b64", ""), report) && !report.empty();
    long long need = static_cast<long long>(pdf.size() + (has_report ? report.size() : 0));
    if (crm::attachment_bytes(main, domain) + need > crm::site_storage_limit()) {
        crm::audit(main, "system", "system", "esign_attachment", domain, req.id, "failed", "", "attachment storage limit");
        esign::set_attach_pending(main, domain, req.id, false);
        return;
    }
    crm::Tx tx(main);
    int rc = 0;
    bool ok = tx.ok && crm::insert_attachment(main, keys, domain, req.form_id, req.record_id, "esign", "signed", "documento-assinado.pdf", pdf, rc);
    if (ok && has_report) ok = crm::insert_attachment(main, keys, domain, req.form_id, req.record_id, "esign", "evidence", "relatorio-evidencias.pdf", report, rc);
    if (!ok || !tx.commit()) { esign::set_attach_pending(main, domain, req.id, true); return; }
    esign::set_attach_pending(main, domain, req.id, false);
    crm::audit(main, "system", "system", "esign_signed", domain, req.id, "ok", "", "sha256=" + crm::sha256_hex(pdf));
}

// Records one webhook delivery: the result (never the body or the token) goes to the audit, and the site's last-delivery row is
// updated for the panel. Past ESIGN_WEBHOOK_AUDIT_PER_MINUTE deliveries in a minute they are only counted, so a flood of bad
// deliveries cannot fill the audit.
inline void esign_webhook_note(store::Handle main, const std::string& domain, const std::string& provider, const std::string& result, const std::string& id = "") {
    const long long now = api::now_epoch(), minute = now / 60;
    long long in_minute = 0;
    {
        crm::Stmt s(main, "SELECT minute_epoch, minute_count FROM esign_webhook_stats WHERE site_domain = ?");
        if (s) { s.text(1, domain); if (s.row() && s.col_i64(0) == minute) in_minute = s.col_i64(1); }
    }
    crm::Stmt u(main, "INSERT INTO esign_webhook_stats (site_domain, provider, last_epoch, last_result, minute_epoch, minute_count, total_count)"
                      " VALUES (?,?,?,?,?,1,1) ON CONFLICT(site_domain) DO UPDATE SET provider = excluded.provider, last_epoch = excluded.last_epoch,"
                      " last_result = excluded.last_result, minute_count = CASE WHEN minute_epoch = excluded.minute_epoch THEN minute_count + 1 ELSE 1 END,"
                      " minute_epoch = excluded.minute_epoch, total_count = total_count + 1");
    if (u) { u.text(1, domain); u.text(2, provider); u.i64(3, now); u.text(4, result); u.i64(5, minute); u.row(); }
    if (in_minute < 20) crm::audit(main, "webhook", "public", "esign_webhook", domain, id, result == "accepted" || result == "ignored" ? "ok" : result == "denied" ? "denied" : "failed", "", "provider=" + provider + " result=" + result);
}

// ZapSign repeats a delivery whenever the answer is not 200 (docs.zapsign.com.br/webhooks/como-funciona). A delivery about a document
// that is not ours, or an event with nothing to do, is therefore answered 200 and ignored; the other providers keep their own rules.
inline bool esign_webhook_retries_on_error(const std::string& provider) { return provider == "zapsign"; }

// Public webhook: POST /api/esign/webhook/<domain>/<token>. The token proves the sender knows the site's secret path; the
// body is only a hint of which document changed, and the state is read back from the provider.
inline void handle_esign_webhook(int sock, const std::string& raw_domain, const std::string& token, const std::string& body, const std::string& content_type) {
    std::string domain = lowercase(raw_domain);
    jobs::Db queue;
    if (!queue || !crm::active() || !api::valid_domain(domain)) { crm_not_found(sock); return; }
    store::Handle main = queue.db;
    crm::SiteKeys keys;
    if (!crm::load_site_keys(main, domain, keys)) { crm_not_found(sock); return; }
    std::string want = esign_webhook_token(keys, domain);
    if (token.size() != want.size() || CRYPTO_memcmp(token.data(), want.data(), want.size()) != 0) {
        esign_webhook_note(main, domain, "", "denied");
        api::error(sock, 401, "unauthorized");
        return;
    }
    esign::Provider prov = esign::get_provider(main, domain);
    if (!prov.configured) { esign_webhook_note(main, domain, "", "ignored"); crm_not_found(sock); return; }
    json fields = core::esign_provider::webhook_fields(body, content_type);
    if (fields.is_null()) { esign_webhook_note(main, domain, prov.provider, "invalid"); api::error(sock, 400, "invalid webhook body"); return; }
    std::string error;
    json hint = esign::call("parse-webhook", json{{"provider", prov.provider}, {"body", fields}}, error);
    std::string site, id;
    auto not_ours = [&]() {
        esign_webhook_note(main, domain, prov.provider, "unknown_document");
        if (esign_webhook_retries_on_error(prov.provider)) crm_json(sock, "200 OK", json{{"ok", true}, {"ignored", true}});
        else crm_not_found(sock);
    };
    if (hint.empty() || !esign::find_by_external(main, prov.provider, hint.value("external_id", ""), site, id) || site != domain) { not_ours(); return; }
    esign::Request req = esign::get_request(main, keys, domain, id);
    json creds;
    if (!req.found || !esign::load_credentials(main, keys, domain, creds)) { not_ours(); return; }
    json st = esign::call("status", json{{"provider", prov.provider}, {"env", prov.env}, {"creds", creds}, {"external_id", req.external_id}}, error);
    if (st.empty()) { esign_webhook_note(main, domain, prov.provider, "provider_unconfirmed", id); api::error(sock, 502, "could not confirm the state with the provider"); return; }
    std::string to = st.value("state", "pending");
    esign::Move m = esign::set_state(main, domain, id, to);
    esign_webhook_note(main, domain, prov.provider, m == esign::Move::Changed ? "accepted" : "ignored", id);
    if (m == esign::Move::Changed) {
        crm::audit(main, "webhook", "public", "esign_state", domain, id, "ok", "", "state=" + to);
        req.state = to;
    }
    // A signed request whose files are not stored yet (first event, or an earlier download failed) is collected here;
    // a repeated event finds nothing pending and does nothing.
    if (to == "signed" && (m == esign::Move::Changed || req.attach_pending)) esign_collect(main, keys, domain, req);
    crm_json(sock, "200 OK", json{{"ok", true}});
    // After the answer, so the provider is not kept waiting: what the owner asked for when the state changed (once per change).
    if (m == esign::Move::Changed) esign_auto::run(main, keys, domain, req, to);
}

// Clicksign is not polled: its documentation forbids periodic document queries without the support's permission, so a pending
// Clicksign request moves only on a webhook; signed ones whose files are still owed are still collected here.
// Safety net for a lost webhook (openspec: add-e-signature-providers, 2.5): pending requests older than
// ESIGN_RECONCILE_SECONDS (default 600) are asked about again, and signed ones whose files are still owed are collected.
// A few rows per tick, so a slow provider cannot stall the loop for long.
inline void esign_reconcile(store::Handle db) {
    const char* raw = std::getenv("ESIGN_RECONCILE_SECONDS");
    long long interval = raw && *raw ? std::atoll(raw) : 600;
    if (interval < 1) interval = 600;
    struct Row { std::string domain, id; };
    std::vector<Row> rows;
    {
        crm::Stmt s(db, "SELECT site_domain, id FROM esign_requests WHERE (state = 'pending' AND external_id <> '' AND provider NOT IN ('clicksign', 'govbr') AND updated_epoch < ?)"
                        " OR (state = 'signed' AND attach_pending <> 0) ORDER BY updated_epoch LIMIT 5");
        if (!s) return;
        s.i64(1, api::now_epoch() - interval);
        while (s.row()) rows.push_back({s.col_text(0), s.col_text(1)});
    }
    for (const Row& row : rows) {
        crm::SiteKeys keys;
        if (!crm::load_site_keys(db, row.domain, keys)) continue;
        esign::Request req = esign::get_request(db, keys, row.domain, row.id);
        esign::Provider prov = esign::get_provider(db, row.domain);
        json creds;
        if (!req.found || !prov.configured || prov.provider != req.provider || !esign::load_credentials(db, keys, row.domain, creds)) continue;
        std::string to = req.state;
        bool changed = false;
        if (req.state == "pending") {
            std::string error;
            json st = esign::call("status", json{{"provider", prov.provider}, {"env", prov.env}, {"creds", creds}, {"external_id", req.external_id}}, error);
            if (st.empty()) { esign::touch(db, row.domain, row.id); continue; }  // retry after another interval
            to = st.value("state", "pending");
            changed = esign::set_state(db, row.domain, row.id, to) == esign::Move::Changed;
            if (changed) crm::audit(db, "system", "system", "esign_state", row.domain, row.id, "ok", "", "state=" + to + " via=reconcile");
            else esign::touch(db, row.domain, row.id);
        }
        if (to == "signed" && (changed || req.attach_pending)) esign_collect(db, keys, row.domain, req);
        if (changed) { req.state = to; esign_auto::run(db, keys, row.domain, req, to); }
    }
    esign_auto::remind_due(db);
}
