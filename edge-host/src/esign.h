#pragma once
// E-signature providers (openspec: add-e-signature-providers). Storage of the per-site provider and its sealed
// credentials, signature requests and their state, and the provider adapters (C++, see "provider adapters" below).
#include <algorithm>
#include <map>
#include <mutex>
#include <string>

#include <openssl/bio.h>
#include <openssl/evp.h>
#include <openssl/pem.h>

#include "api.h"
#include "core/base64.h"
#include "core/esign_provider.h"
#include "core/esign_state.h"
#include "esign_http.h"
#include "crm.h"
#include "store.h"

namespace esign {

using json = nlohmann::json;
using namespace core::esign;

struct Provider {
    bool configured = false;
    std::string provider, env;
    json pages = json::array({"index.html"});  // pages that carry the signature button
};

// Saves the provider and its credentials (a JSON object). The credentials are sealed with the site's CRM key.
inline bool save_provider(store::Handle db, const crm::SiteKeys& k, const std::string& domain, const std::string& provider,
                          const std::string& env, const json& creds, const json& pages) {
    std::string blob;
    if (!valid_provider(provider) || !valid_env(env) || !creds.is_object()) return false;
    if (!crm::seal_part(k, domain, "", "", "esign-creds", creds.dump(), blob)) return false;
    crm::Stmt s(db, "INSERT INTO esign_providers (site_domain, provider, env, creds, pages, updated_epoch) VALUES (?,?,?,?,?,?)"
                    " ON CONFLICT(site_domain) DO UPDATE SET provider = excluded.provider, env = excluded.env,"
                    " creds = excluded.creds, pages = excluded.pages, updated_epoch = excluded.updated_epoch");
    if (!s) return false;
    s.text(1, domain); s.text(2, provider); s.text(3, env); s.blob(4, blob); s.text(5, pages.dump()); s.i64(6, api::now_epoch());
    return s.step() == store::Result::Done;
}

// What the owner may see: never the credentials.
inline Provider get_provider(store::Handle db, const std::string& domain) {
    Provider p;
    crm::Stmt s(db, "SELECT provider, env, pages FROM esign_providers WHERE site_domain = ?");
    if (!s) return p;
    s.text(1, domain);
    if (s.row()) {
        p.configured = true; p.provider = s.col_text(0); p.env = s.col_text(1);
        json pages = json::parse(s.col_text(2), nullptr, false);
        if (pages.is_array() && !pages.empty()) p.pages = pages;
    }
    return p;
}

inline bool load_credentials(store::Handle db, const crm::SiteKeys& k, const std::string& domain, json& creds) {
    crm::Stmt s(db, "SELECT creds FROM esign_providers WHERE site_domain = ?");
    if (!s) return false;
    s.text(1, domain);
    if (!s.row()) return false;
    std::string plain;
    if (!crm::open_part(k, domain, "", "", "esign-creds", s.col_blob(0), plain)) return false;
    creds = json::parse(plain, nullptr, false);
    return creds.is_object();
}

inline bool delete_provider(store::Handle db, const std::string& domain) {
    crm::Stmt s(db, "DELETE FROM esign_providers WHERE site_domain = ?");
    if (!s) return false;
    s.text(1, domain);
    return s.run();
}

struct Document {
    bool found = false;
    std::string name, pdf;
    long long size = 0;
};

inline bool save_document(store::Handle db, const crm::SiteKeys& k, const std::string& domain, const std::string& name, const std::string& pdf) {
    std::string name_blob, data_blob;
    if (!crm::seal_part(k, domain, "", "", "esign-docname", name, name_blob) || !crm::seal_part(k, domain, "", "", "esign-doc", pdf, data_blob)) return false;
    crm::Stmt s(db, "INSERT INTO esign_documents (site_domain, size, name, data, updated_epoch) VALUES (?,?,?,?,?)"
                    " ON CONFLICT(site_domain) DO UPDATE SET size = excluded.size, name = excluded.name, data = excluded.data,"
                    " updated_epoch = excluded.updated_epoch");
    if (!s) return false;
    s.text(1, domain); s.i64(2, static_cast<long long>(pdf.size())); s.blob(3, name_blob); s.blob(4, data_blob); s.i64(5, api::now_epoch());
    return s.step() == store::Result::Done;
}

// `with_content` false reads only the size (what the panel needs); the content is decrypted only to start a request.
// The site's templates as the engine needs them (the wiring check and the AI's inventory): id, name and the fields with their properties.
// No Word file, and nothing of any visitor.
inline json templates_for_engine(store::Handle db, const std::string& domain) {
    json out = json::array();
    crm::Stmt s(db, "SELECT id, name, fields_json FROM esign_templates WHERE site_domain = ? ORDER BY updated_epoch DESC LIMIT 20");
    if (!s) return out;
    s.text(1, domain);
    while (s.row()) {
        json f = json::parse(s.col_text(2), nullptr, false);
        json fields = json::array();
        if (f.is_array())
            for (const json& x : f) {
                if (!x.is_object() || !x.value("key", json()).is_string()) continue;
                fields.push_back({{"key", x["key"]}, {"label", x.value("label", json("")).is_string() ? x["label"] : json("")},
                                  {"type", x.value("type", json("text")).is_string() ? x["type"] : json("text")}, {"required", x.value("required", true)},
                                  {"applies", x.value("applies", json("both")).is_string() ? x["applies"] : json("both")}});
            }
        out.push_back({{"id", s.col_text(0)}, {"name", s.col_text(1)}, {"fields", fields}});
    }
    return out;
}

inline Document load_document(store::Handle db, const crm::SiteKeys& k, const std::string& domain, bool with_content) {
    Document d;
    crm::Stmt s(db, "SELECT size, name, data FROM esign_documents WHERE site_domain = ?");
    if (!s) return d;
    s.text(1, domain);
    if (!s.row()) return d;
    d.size = s.col_i64(0);
    if (!crm::open_part(k, domain, "", "", "esign-docname", s.col_blob(1), d.name)) return d;
    if (with_content && !crm::open_part(k, domain, "", "", "esign-doc", s.col_blob(2), d.pdf)) return d;
    d.found = true;
    return d;
}

inline bool delete_document(store::Handle db, const std::string& domain) {
    crm::Stmt s(db, "DELETE FROM esign_documents WHERE site_domain = ?");
    if (!s) return false;
    s.text(1, domain);
    return s.run();
}

struct Request {
    bool found = false;
    std::string id, record_id, form_id, provider, external_id, state;
    json signer = json::object();
    long long created = 0, updated = 0;
    bool attach_pending = false;
};

inline bool create_request(store::Handle db, const crm::SiteKeys& k, const std::string& domain, const std::string& record_id,
                           const std::string& form_id, const std::string& provider, const std::string& external_id,
                           const json& signer, std::string& id) {
    id = crm::random_id();
    std::string blob;
    if (id.empty() || !crm::seal_part(k, domain, form_id, record_id, "esign-signer:" + id, signer.dump(), blob)) return false;
    long long now = api::now_epoch();
    crm::Stmt s(db, "INSERT INTO esign_requests (site_domain, id, record_id, form_id, provider, external_id, state, signer,"
                    " created_epoch, updated_epoch, attach_pending) VALUES (?,?,?,?,?,?,'pending',?,?,?,0)");
    if (!s) return false;
    s.text(1, domain); s.text(2, id); s.text(3, record_id); s.text(4, form_id); s.text(5, provider); s.text(6, external_id);
    s.blob(7, blob); s.i64(8, now); s.i64(9, now);
    return s.step() == store::Result::Done;
}

inline Request get_request(store::Handle db, const crm::SiteKeys& k, const std::string& domain, const std::string& id) {
    Request r;
    crm::Stmt s(db, "SELECT record_id, form_id, provider, external_id, state, signer, created_epoch, updated_epoch, attach_pending"
                    " FROM esign_requests WHERE site_domain = ? AND id = ?");
    if (!s) return r;
    s.text(1, domain); s.text(2, id);
    if (!s.row()) return r;
    r.found = true; r.id = id; r.record_id = s.col_text(0); r.form_id = s.col_text(1); r.provider = s.col_text(2);
    r.external_id = s.col_text(3); r.state = s.col_text(4); r.created = s.col_i64(6); r.updated = s.col_i64(7);
    r.attach_pending = s.col_i64(8) != 0;
    std::string plain;
    if (crm::open_part(k, domain, r.form_id, r.record_id, "esign-signer:" + id, s.col_blob(5), plain)) {
        json j = json::parse(plain, nullptr, false);
        if (j.is_object()) r.signer = j;
    }
    return r;
}

// Finds the request a provider event is about, by the provider's own document id. Only the site and the id
// are returned: the caller then loads the request with the site's keys.
inline bool find_by_external(store::Handle db, const std::string& provider, const std::string& external_id,
                             std::string& domain, std::string& id) {
    if (external_id.empty()) return false;
    // Most providers name the stored id exactly; Clicksign names only the document half of it (a prefix match).
    std::string like = core::esign_provider::external_like(provider, external_id);
    crm::Stmt s(db, like.empty() ? "SELECT site_domain, id FROM esign_requests WHERE provider = ? AND external_id = ?"
                                 : "SELECT site_domain, id FROM esign_requests WHERE provider = ? AND external_id LIKE ?");
    if (!s) return false;
    s.text(1, provider); s.text(2, like.empty() ? external_id : like);
    if (!s.row()) return false;
    domain = s.col_text(0); id = s.col_text(1);
    return true;
}

inline void set_attach_pending(store::Handle db, const std::string& domain, const std::string& id, bool pending) {
    crm::Stmt u(db, "UPDATE esign_requests SET attach_pending = ?, updated_epoch = ? WHERE site_domain = ? AND id = ?");
    if (!u) return;
    u.i64(1, pending ? 1 : 0); u.i64(2, api::now_epoch()); u.text(3, domain); u.text(4, id);
    u.run();
}

// Claims the right to download and store the files of a signed request. attach_pending is 0 (nothing owed), 1 (owed) or
// 2 (someone is downloading). Only the writer that moves 1 -> 2 collects, so the webhook and the reconciliation, possibly in
// different worker processes, never store the same signed PDF twice. A claim older than ESIGN_CLAIM_SECONDS is taken over:
// the process that held it died. Every outcome of a collection ends in set_attach_pending (0 on success, 1 to retry).
constexpr long long ESIGN_CLAIM_SECONDS = 300;
inline bool claim_attach(store::Handle db, const std::string& domain, const std::string& id) {
    long long now = api::now_epoch();
    crm::Stmt u(db, "UPDATE esign_requests SET attach_pending = 2, updated_epoch = ? WHERE site_domain = ? AND id = ? AND state = 'signed'"
                    " AND (attach_pending = 1 OR (attach_pending = 2 AND updated_epoch < ?))");
    if (!u) return false;
    u.i64(1, now); u.text(2, domain); u.text(3, id); u.i64(4, now - ESIGN_CLAIM_SECONDS);
    if (!u.run()) return false;
    return store::changes(db) == 1;
}

// Moves updated_epoch forward without changing anything else: the request is looked at again after a full interval.
inline void touch(store::Handle db, const std::string& domain, const std::string& id) {
    crm::Stmt u(db, "UPDATE esign_requests SET updated_epoch = ? WHERE site_domain = ? AND id = ?");
    if (!u) return;
    u.i64(1, api::now_epoch()); u.text(2, domain); u.text(3, id);
    u.run();
}

inline json list_requests(store::Handle db, const std::string& domain, const std::string& record_id) {
    json rows = json::array();
    crm::Stmt s(db, "SELECT id, provider, state, created_epoch, updated_epoch, attach_pending FROM esign_requests"
                    " WHERE site_domain = ? AND record_id = ? ORDER BY created_epoch, id");
    if (!s) return rows;
    s.text(1, domain); s.text(2, record_id);
    while (s.row())
        rows.push_back(json{{"id", s.col_text(0)}, {"provider", s.col_text(1)}, {"state", s.col_text(2)}, {"created_epoch", s.col_i64(3)},
                            {"updated_epoch", s.col_i64(4)}, {"attachments_pending", s.col_i64(5) != 0}});
    return rows;
}

enum class Move { Changed, Same, Refused, Missing, Error };

// Single place where the state changes (webhook, reconciliation, gov.br upload). A final state is never left;
// repeating the current state is `Same`, so duplicate events do nothing.
inline Move set_state(store::Handle db, const std::string& domain, const std::string& id, const std::string& to) {
    crm::Stmt cur(db, "SELECT state, attach_pending FROM esign_requests WHERE site_domain = ? AND id = ?");
    if (!cur) return Move::Error;
    cur.text(1, domain); cur.text(2, id);
    if (!cur.row()) return Move::Missing;
    std::string from = cur.col_text(0);
    long long owed = cur.col_i64(1);
    if (!can_transition(from, to)) return Move::Refused;
    if (from == to) return Move::Same;
    // "signed" owes the files until they are stored. The value is computed here and bound as an integer, so the statement has
    // no expression over a bound text (Postgres cannot always infer the type of a parameter used that way). The `state = ?`
    // guard keeps a concurrent writer from being overwritten.
    if (to == "signed") owed = 1;
    crm::Stmt u(db, "UPDATE esign_requests SET state = ?, updated_epoch = ?, attach_pending = ? WHERE site_domain = ? AND id = ? AND state = ?");
    if (!u) return Move::Error;
    u.text(1, to); u.i64(2, api::now_epoch()); u.i64(3, owed); u.text(4, domain); u.text(5, id); u.text(6, from);
    if (!u.run()) return Move::Error;
    return store::changes(db) == 1 ? Move::Changed : Move::Same;  // lost a race: another writer already moved it
}

// ---- provider adapters (C++; replaces the Python client of the first version) ----
// The same contract for every provider: create -> {external_id, sign_url}; status -> {state}; fetch -> {pdf_b64};
// parse-webhook -> {external_id} (no network). Credentials come in `payload["creds"]` and are only ever put in the
// Authorization header of one request; error text is fixed phrases (never a provider body, a header or a credential).

inline json fail(std::string& error, const std::string& message) {
    error = message;
    return json::object();
}

inline std::string zapsign_base(const std::string& env) {
    const char* over = std::getenv("ESIGN_API_BASE_ZAPSIGN");
    if (over && *over && import_fetch::loopback_allowed()) return over;  // the test stub only; production ignores it
    // Verified against docs.zapsign.com.br: production host. The sandbox host is NOT in the documentation (an assumption).
    return env == "sandbox" ? "https://sandbox.api.zapsign.com.br/api/v1" : "https://api.zapsign.com.br/api/v1";
}

inline json zapsign_call(const std::string& command, const json& p, std::string& error) {
    using core::esign_provider::pct_encode;
    if (command == "parse-webhook") {
        std::string doc = core::esign_provider::zapsign_webhook_document(p.value("body", json()));
        if (doc.empty()) return fail(error, "webhook without a document");
        return json{{"external_id", doc}};
    }
    json creds = p.value("creds", json::object());
    std::string token = creds.is_object() && creds.value("api_token", json()).is_string() ? creds["api_token"].get<std::string>() : "";
    std::string env = p.value("env", "");
    if (token.empty() || !valid_env(env)) return fail(error, "invalid provider settings");
    std::string base = zapsign_base(env);
    esign_http::Headers auth = {{"Authorization", "Bearer " + token}};
    auto get_json = [&](const std::string& external, json& doc) {
        esign_http::Response r = esign_http::request("GET", base + "/docs/" + pct_encode(external) + "/", auth, "");
        if (r.status == 0) { error = r.error; return false; }
        if (r.status != 200) { error = "provider answered HTTP " + std::to_string(r.status); return false; }
        doc = json::parse(r.body, nullptr, false);
        if (!doc.is_object()) { error = "provider returned invalid JSON"; return false; }
        return true;
    };
    if (command == "create") {
        json signer = p.value("signer", json::object());
        // allow_refuse_signature: without it the signing page has no way to refuse (seen in the real sandbox), and a visitor who does
        // not want to sign could only leave the request pending forever.
        // A Word file goes in base64_docx and ZapSign converts it to PDF (checked in the real sandbox). Never in base64_pdf: that is accepted
        // too, but the stored file is the raw Word with a .pdf name.
        const bool docx = p.value("doc_type", "pdf") == "docx";
        json body = {{"name", p.value("name", "Documento")}, {docx ? "base64_docx" : "base64_pdf", p.value("pdf_b64", "")}, {"lang", "pt-br"}, {"allow_refuse_signature", true},
                     {"signers", json::array({json{{"name", signer.value("name", "")}, {"email", signer.value("email", "")}, {"auth_mode", "assinaturaTela"}}})}};
        esign_http::Headers h = auth;
        h.push_back({"Content-Type", "application/json"});
        esign_http::Response r = esign_http::request("POST", base + "/docs/", h, body.dump());
        if (r.status == 0) return fail(error, r.error);
        if (r.status != 200 && r.status != 201) return fail(error, "provider answered HTTP " + std::to_string(r.status));
        json doc = json::parse(r.body, nullptr, false);
        std::string external = doc.is_object() && doc.value("token", json()).is_string() ? doc["token"].get<std::string>() : "";
        std::string url;
        if (doc.is_object() && doc.value("signers", json()).is_array() && !doc["signers"].empty() && doc["signers"][0].is_object() &&
            doc["signers"][0].value("sign_url", json()).is_string())
            url = doc["signers"][0]["sign_url"].get<std::string>();
        if (external.empty() || url.rfind("https://", 0) != 0) return fail(error, "provider did not return a signing link");
        return json{{"external_id", external}, {"sign_url", url}};
    }
    if (command == "register-webhook") {
        // docs.zapsign.com.br/webhooks/criar-webhook: POST /user/company/webhook/ {url, type}; type "" is every event the panel's "Todos" covers.
        std::string url = p.value("url", "");
        if (url.rfind("https://", 0) != 0 || url.size() > 400) return fail(error, "invalid webhook address");
        esign_http::Headers h = auth;
        h.push_back({"Content-Type", "application/json"});
        esign_http::Response r = esign_http::request("POST", base + "/user/company/webhook/", h, json{{"url", url}, {"type", ""}}.dump());
        if (r.status == 0) return fail(error, r.error);
        if (r.status != 200 && r.status != 201) return fail(error, "provider answered HTTP " + std::to_string(r.status));
        return json{{"registered", true}};
    }
    std::string external = p.value("external_id", "");
    if (external.empty()) return fail(error, "missing field external_id");
    if (command == "status") {
        json doc;
        if (!get_json(external, doc)) return json::object();
        return json{{"state", core::esign_provider::zapsign_state(doc)}};
    }
    if (command == "fetch") {
        json doc;
        if (!get_json(external, doc)) return json::object();
        // signed_file is a temporary link (60 minutes) and null until signing ends; it is fetched without credentials.
        std::string url = doc.value("signed_file", json()).is_string() ? doc["signed_file"].get<std::string>() : "";
        if (url.empty()) return fail(error, "signed file is not available yet");
        esign_http::Response r = esign_http::request("GET", url, {}, "");
        if (r.status == 0) return fail(error, r.error);
        if (r.status != 200 || r.body.empty()) return fail(error, "signed file is not available yet");
        return json{{"pdf_b64", core::base64::encode(r.body)}};
    }
    return fail(error, "unknown command");
}

// ---- Clicksign (API v3, envelopes) ----
// Facts below come from developers.clicksign.com: the token goes raw in `Authorization` (no Bearer); bodies are JSON:API
// (application/vnd.api+json); an envelope needs a document, a signer and two requirements (qualification "agree"/"sign" and
// authentication "provide_evidence"/"embedded_signature") before it is activated with PATCH status=running. The API returns NO
// signing link: the visitor signs in Clicksign's embedded widget, which needs only the signer id. The production API host is not
// stated in the pages read (assumption: app.clicksign.com, the widget's own host).
inline std::string clicksign_base(const std::string& env) {
    const char* over = std::getenv("ESIGN_API_BASE_CLICKSIGN");
    if (over && *over && import_fetch::loopback_allowed()) return over;  // the test stub only; production ignores it
    return env == "sandbox" ? "https://sandbox.clicksign.com/api/v3" : "https://app.clicksign.com/api/v3";
}
inline std::string clicksign_widget_host(const std::string& env) {
    return env == "sandbox" ? "https://sandbox.clicksign.com" : "https://app.clicksign.com";
}

inline json clicksign_call(const std::string& command, const json& p, std::string& error) {
    namespace ep = core::esign_provider;
    if (command == "parse-webhook") {
        std::string doc = ep::clicksign_webhook_document(p.value("body", json()));
        if (doc.empty()) return fail(error, "webhook without a document");
        return json{{"external_id", doc}};
    }
    json creds = p.value("creds", json::object());
    std::string token = creds.is_object() && creds.value("api_token", json()).is_string() ? creds["api_token"].get<std::string>() : "";
    std::string env = p.value("env", "");
    if (token.empty() || !valid_env(env)) return fail(error, "invalid provider settings");
    std::string base = clicksign_base(env);
    esign_http::Headers h = {{"Authorization", token}, {"Accept", "application/vnd.api+json"}, {"Content-Type", "application/vnd.api+json"}};
    // One JSON:API call. Success is the expected status; the body (when any) must be a JSON object.
    auto api = [&](const char* method, const std::string& path, const json& body, int want, json& out) {
        esign_http::Response r = esign_http::request(method, base + path, h, body.is_null() ? "" : body.dump());
        if (r.status == 0) { error = r.error; return false; }
        if (r.status != want) { error = "provider answered HTTP " + std::to_string(r.status); return false; }
        out = r.body.empty() ? json::object() : json::parse(r.body, nullptr, false);
        if (!out.is_object()) { error = "provider returned invalid JSON"; return false; }
        return true;
    };
    auto id_of = [](const json& r) {
        return r.contains("data") && r["data"].is_object() ? ep::str_at(r["data"], "id") : std::string();
    };
    auto rel = [](const char* type, const std::string& id) { return json{{"data", json{{"type", type}, {"id", id}}}}; };

    if (command == "create") {
        json signer = p.value("signer", json::object());
        json r;
        std::string name = p.value("name", "Documento");
        if (!api("POST", "/envelopes", json{{"data", json{{"type", "envelopes"}, {"attributes", json{{"name", name.substr(0, 120)}}}}}}, 201, r)) return json::object();
        std::string envelope = id_of(r);
        if (!ep::is_uuid(envelope)) return fail(error, "provider did not return an envelope");
        // Whatever fails after this point leaves a draft envelope behind: remove it (best effort, never an error of its own).
        auto abandon = [&]() { json ignore; std::string keep = error; api("DELETE", "/envelopes/" + envelope, json(), 204, ignore); error = keep; return json::object(); };
        std::string dpath = "/envelopes/" + envelope;
        std::string b64 = p.value("pdf_b64", "");
        if (!api("POST", dpath + "/documents", json{{"data", json{{"type", "documents"}, {"attributes", json{{"filename", "documento.pdf"}, {"content_base64", "data:application/pdf;base64," + b64}}}}}}, 201, r)) return abandon();
        std::string document = id_of(r);
        if (!ep::is_uuid(document)) { error = "provider did not return a document"; return abandon(); }
        // communicate_events none: the visitor signs in the widget on the page, so no e-mail with a link is sent.
        json attrs = {{"name", signer.value("name", "")}, {"email", signer.value("email", "")}, {"has_documentation", false},
                      {"communicate_events", json{{"signature_request", "none"}, {"signature_reminder", "none"}, {"document_signed", "email"}}}};
        if (!api("POST", dpath + "/signers", json{{"data", json{{"type", "signers"}, {"attributes", attrs}}}}, 201, r)) return abandon();
        std::string signer_id = id_of(r);
        if (!ep::is_uuid(signer_id)) { error = "provider did not return a signer"; return abandon(); }
        for (const json& attributes : {json{{"action", "agree"}, {"role", "sign"}}, json{{"action", "provide_evidence"}, {"auth", "embedded_signature"}}}) {
            json body = {{"data", json{{"type", "requirements"}, {"attributes", attributes},
                                       {"relationships", json{{"document", rel("documents", document)}, {"signer", rel("signers", signer_id)}}}}}};
            if (!api("POST", dpath + "/requirements", body, 201, r)) return abandon();
        }
        if (!api("PATCH", dpath, json{{"data", json{{"id", envelope}, {"type", "envelopes"}, {"attributes", json{{"status", "running"}}}}}}, 200, r)) return abandon();
        return json{{"external_id", ep::clicksign_pack(envelope, document)},
                    {"embed", json{{"provider", "clicksign"}, {"signer_id", signer_id}, {"endpoint", clicksign_widget_host(env)}}}};
    }

    std::string envelope, document;
    if (!ep::clicksign_unpack(p.value("external_id", ""), envelope, document)) return fail(error, "missing field external_id");
    // The signed file link of a document ("" until it exists). Each link lives 5 minutes.
    auto signed_link = [&](std::string& url) {
        json r;
        if (!api("GET", "/envelopes/" + envelope + "/documents/" + document, json(), 200, r)) return false;
        const json& d = r.contains("data") && r["data"].is_object() ? r["data"] : r;
        url.clear();
        if (d.contains("links") && d["links"].is_object() && d["links"].contains("files") && d["links"]["files"].is_object())
            url = ep::str_at(d["links"]["files"], "signed");
        return true;
    };
    if (command == "status") {
        json r;
        if (!api("GET", "/envelopes/" + envelope, json(), 200, r)) return json::object();
        const json& e = r.contains("data") && r["data"].is_object() && r["data"].contains("attributes") ? r["data"]["attributes"] : r;
        bool closed = ep::lower(ep::str_at(e, "status")) == "closed";
        std::string url;
        if (closed && !signed_link(url)) return json::object();
        return json{{"state", ep::clicksign_state(e, !url.empty())}};
    }
    if (command == "fetch") {
        std::string url;
        if (!signed_link(url)) return json::object();
        if (url.empty()) return fail(error, "signed file is not available yet");
        esign_http::Response r = esign_http::request("GET", url, {}, "");  // a pre-signed link: no credentials (https is enforced there)
        if (r.status == 0) return fail(error, r.error);
        if (r.status != 200 || r.body.empty()) return fail(error, "signed file is not available yet");
        return json{{"pdf_b64", core::base64::encode(r.body)}};
    }
    return fail(error, "unknown command");
}

// ---- D4Sign (API v1) ----
// Facts from docapi.d4sign.com.br: tokenAPI (and cryptKey, when the account enables it) travel as query parameters; the document
// is uploaded to a safe the owner names; signers are registered with createlist and the document is sent with sendtosigner. The
// visitor signs in the embed iframe (host/embed/viewblob/<document>?email=...), so no e-mail is sent (skipemail / skip_email).
// Hosts: secure.d4sign.com.br (production) and sandbox.d4sign.com.br (sandbox); the sandbox embed host is an assumption.
inline std::string d4sign_host(const std::string& env) {
    return env == "sandbox" ? "https://sandbox.d4sign.com.br" : "https://secure.d4sign.com.br";
}
inline std::string d4sign_base(const std::string& env) {
    const char* over = std::getenv("ESIGN_API_BASE_D4SIGN");
    if (over && *over && import_fetch::loopback_allowed()) return over;  // the test stub only; production ignores it
    return d4sign_host(env) + "/api/v1";
}

inline json d4sign_call(const std::string& command, const json& p, std::string& error) {
    namespace ep = core::esign_provider;
    if (command == "parse-webhook") {
        std::string doc = ep::d4sign_webhook_document(p.value("body", json()));
        if (doc.empty()) return fail(error, "webhook without a document");
        return json{{"external_id", doc}};
    }
    json creds = p.value("creds", json::object());
    auto cred = [&](const char* k) { return creds.is_object() && creds.value(k, json()).is_string() ? creds[k].get<std::string>() : std::string(); };
    std::string token = cred("api_token"), crypt = cred("crypt_key"), safe = cred("safe_uuid"), env = p.value("env", "");
    if (token.empty() || !valid_env(env) || !ep::is_uuid(safe)) return fail(error, "invalid provider settings");
    std::string base = d4sign_base(env);
    std::string auth = "?tokenAPI=" + ep::pct_encode(token) + (crypt.empty() ? "" : "&cryptKey=" + ep::pct_encode(crypt));
    esign_http::Headers h = {{"Content-Type", "application/json"}};
    // One call. The credentials are in the query string, so the URL is never put in an error or a log: errors are fixed phrases.
    auto api = [&](const char* method, const std::string& path, const json& body, json& out) {
        esign_http::Response r = esign_http::request(method, base + path + auth, h, body.is_null() ? "" : body.dump());
        if (r.status == 0) { error = r.error; return false; }
        if (r.status != 200 && r.status != 201) { error = "provider answered HTTP " + std::to_string(r.status); return false; }
        out = r.body.empty() ? json::object() : json::parse(r.body, nullptr, false);
        if (!out.is_object() && !out.is_array()) { error = "provider returned invalid JSON"; return false; }
        return true;
    };

    if (command == "create") {
        json signer = p.value("signer", json::object()), r;
        std::string name = p.value("name", "Documento");
        json upload = {{"base64_binary_file", p.value("pdf_b64", "")}, {"mime_type", "application/pdf"}, {"name", "documento.pdf"}};
        if (!api("POST", "/documents/" + safe + "/uploadbinary", upload, r)) return json::object();
        std::string uuid = r.is_object() ? ep::str_at(r, "uuid") : "";
        if (!ep::is_uuid(uuid)) return fail(error, "provider did not return a document");
        // Whatever fails after the upload leaves a document behind: cancel it (best effort, never an error of its own).
        auto abandon = [&]() { json ignore; std::string keep = error; api("POST", "/documents/" + uuid + "/cancel", json::object(), ignore); error = keep; return json::object(); };
        // embed_methodauth email: the signing page confirms the signer by the e-mail address. foreign "1": no CPF is asked (the
        // button collects a name and an e-mail only). skipemail: the visitor signs in the page, no e-mail with a link goes out.
        json signers = {{"signers", json::array({json{{"email", signer.value("email", "")}, {"act", "1"}, {"foreign", "1"}, {"foreign_lang", "pt"},
                                                       {"certificadoicpbr", "0"}, {"assinatura_presencial", "0"}, {"embed_methodauth", "email"}, {"skipemail", "1"}}})}};
        if (!api("POST", "/documents/" + uuid + "/createlist", signers, r)) return abandon();
        if (!api("POST", "/documents/" + uuid + "/sendtosigner", json{{"skip_email", "1"}, {"workflow", "0"}, {"message", name.substr(0, 120)}}, r)) return abandon();
        return json{{"external_id", uuid}, {"embed", json{{"provider", "d4sign"}, {"host", d4sign_host(env)}, {"document", uuid}}}};
    }

    std::string uuid = p.value("external_id", "");
    if (!ep::is_uuid(uuid)) return fail(error, "missing field external_id");
    json r;
    if (command == "status") {
        if (!api("GET", "/documents/" + uuid, json(), r)) return json::object();
        return json{{"state", ep::d4sign_state(r)}};
    }
    if (command == "fetch") {
        if (!api("POST", "/documents/" + uuid + "/download", json{{"type", "pdf"}, {"language", "pt"}}, r)) return json::object();
        std::string url = r.is_object() ? ep::str_at(r, "url") : "";
        if (url.empty()) return fail(error, "signed file is not available yet");
        esign_http::Response f = esign_http::request("GET", url, {}, "");  // a temporary link: no credentials (https is enforced there)
        if (f.status == 0) return fail(error, f.error);
        if (f.status != 200 || f.body.empty()) return fail(error, "signed file is not available yet");
        return json{{"pdf_b64", core::base64::encode(f.body)}};
    }
    return fail(error, "unknown command");
}

// ---- Autentique (GraphQL v2) ----
// Facts from docs.autentique.com.br: one endpoint (POST /v2/graphql), `Authorization: Bearer <token>`; the PDF goes in a GraphQL
// multipart request (operations / map / file); the sandbox is the argument `sandbox: true` of createDocument (same host and token);
// the signing link comes from `createLinkToSignature(public_id)` (a short assina.ae link) or from `link { short_link }` when the
// document answer has it. There is NO document-level status: the state is read from the signatures' `signed` / `rejected` events.
// Autentique also e-mails the signer. Ids are inlined into GraphQL text only after a strict alphabet check.
inline std::string autentique_endpoint() {
    const char* over = std::getenv("ESIGN_API_BASE_AUTENTIQUE");
    if (over && *over && import_fetch::loopback_allowed()) return over;  // the test stub only; production ignores it
    return "https://api.autentique.com.br/v2/graphql";
}

inline json autentique_call(const std::string& command, const json& p, std::string& error) {
    namespace ep = core::esign_provider;
    if (command == "parse-webhook") {
        std::string doc = ep::autentique_webhook_document(p.value("body", json()));
        if (doc.empty()) return fail(error, "webhook without a document");
        return json{{"external_id", doc}};
    }
    json creds = p.value("creds", json::object());
    std::string token = creds.is_object() && creds.value("api_token", json()).is_string() ? creds["api_token"].get<std::string>() : "";
    std::string env = p.value("env", "");
    if (token.empty() || !valid_env(env)) return fail(error, "invalid provider settings");
    std::string url = autentique_endpoint();
    esign_http::Headers auth = {{"Authorization", "Bearer " + token}};
    // One GraphQL call (JSON). An HTTP 200 can still carry `errors`: that is a failure, and its text is never repeated.
    auto graphql = [&](const std::string& query, json& data) {
        esign_http::Headers h = auth;
        h.push_back({"Content-Type", "application/json"});
        esign_http::Response r = esign_http::request("POST", url, h, json{{"query", query}}.dump());
        if (r.status == 0) { error = r.error; return false; }
        if (r.status != 200) { error = "provider answered HTTP " + std::to_string(r.status); return false; }
        json out = json::parse(r.body, nullptr, false);
        if (!out.is_object() || !out.contains("data") || !out["data"].is_object()) { error = "provider returned an invalid answer"; return false; }
        if (out.contains("errors") && out["errors"].is_array() && !out["errors"].empty()) { error = "provider rejected the request"; return false; }
        data = out["data"];
        return true;
    };

    if (command == "create") {
        json signer = p.value("signer", json::object());
        std::string name = p.value("name", "Documento");
        std::string pdf;
        if (!core::base64::decode(p.value("pdf_b64", ""), pdf) || pdf.empty()) return fail(error, "invalid document");
        std::string query = std::string("mutation CreateDocumentMutation($document: DocumentInput!, $signers: [SignerInput!]!, $file: Upload!) { createDocument(") +
                            (env == "sandbox" ? "sandbox: true, " : "") +
                            "document: $document, signers: $signers, file: $file) { id signatures { public_id link { short_link } } } }";
        json operations = {{"query", query},
                           {"variables", json{{"document", json{{"name", name.substr(0, 120)}}},
                                              {"signers", json::array({json{{"email", signer.value("email", "")}, {"action", "SIGN"}}})},
                                              {"file", nullptr}}}};
        std::string boundary = "----SuperServerEsign" + std::to_string(api::now_epoch()) + std::to_string(reinterpret_cast<uintptr_t>(&pdf) & 0xffffff);
        auto part = [&](const std::string& head, const std::string& data) { return "--" + boundary + "\r\n" + head + "\r\n\r\n" + data + "\r\n"; };
        std::string body = part("Content-Disposition: form-data; name=\"operations\"", operations.dump()) +
                           part("Content-Disposition: form-data; name=\"map\"", R"({"file":["variables.file"]})") +
                           part("Content-Disposition: form-data; name=\"file\"; filename=\"documento.pdf\"\r\nContent-Type: application/pdf", pdf) +
                           "--" + boundary + "--\r\n";
        esign_http::Headers h = auth;
        h.push_back({"Content-Type", "multipart/form-data; boundary=" + boundary});
        esign_http::Response r = esign_http::request("POST", url, h, body);
        if (r.status == 0) return fail(error, r.error);
        if (r.status != 200) return fail(error, "provider answered HTTP " + std::to_string(r.status));
        json out = json::parse(r.body, nullptr, false);
        if (!out.is_object() || !out.contains("data") || !out["data"].is_object() || (out.contains("errors") && out["errors"].is_array() && !out["errors"].empty()))
            return fail(error, "provider rejected the request");
        const json& created = out["data"].contains("createDocument") ? out["data"]["createDocument"] : json();
        std::string id = created.is_object() ? ep::str_at(created, "id") : "";
        if (!ep::autentique_id(id)) return fail(error, "provider did not return a document");
        // Whatever fails after this point leaves a document behind: remove it (best effort, never an error of its own).
        auto abandon = [&]() { json ignore; std::string keep = error; graphql("mutation { deleteDocument(id: \"" + id + "\") }", ignore); error = keep; return json::object(); };
        std::string public_id, link;
        if (created.contains("signatures") && created["signatures"].is_array() && !created["signatures"].empty() && created["signatures"][0].is_object()) {
            const json& sig = created["signatures"][0];
            public_id = ep::str_at(sig, "public_id");
            if (sig.contains("link") && sig["link"].is_object()) link = ep::str_at(sig["link"], "short_link");
        }
        if (link.empty()) {
            if (!ep::autentique_id(public_id)) { error = "provider did not return a signature"; return abandon(); }
            json data;
            if (!graphql("mutation { createLinkToSignature(public_id: \"" + public_id + "\") { short_link } }", data)) return abandon();
            link = data.contains("createLinkToSignature") && data["createLinkToSignature"].is_object() ? ep::str_at(data["createLinkToSignature"], "short_link") : "";
        }
        if (link.rfind("https://", 0) != 0) { error = "provider did not return a signing link"; return abandon(); }
        return json{{"external_id", id}, {"sign_url", link}};
    }

    std::string id = p.value("external_id", "");
    if (!ep::autentique_id(id)) return fail(error, "missing field external_id");
    json data;
    if (command == "status") {
        if (!graphql("query { document(id: \"" + id + "\") { id signatures { public_id signed { created_at } rejected { created_at } } } }", data)) return json::object();
        return json{{"state", ep::autentique_state(json{{"data", data}})}};
    }
    if (command == "fetch") {
        if (!graphql("query { document(id: \"" + id + "\") { files { signed } } }", data)) return json::object();
        std::string link;
        if (data.contains("document") && data["document"].is_object() && data["document"].contains("files") && data["document"]["files"].is_object())
            link = ep::str_at(data["document"]["files"], "signed");
        if (link.empty()) return fail(error, "signed file is not available yet");
        // Try without credentials first. Only a link on Autentique's own hosts may get the token, and only when it asks for one.
        esign_http::Response f = esign_http::request("GET", link, {}, "");
        if ((f.status == 401 || f.status == 403) && ep::autentique_host(link)) f = esign_http::request("GET", link, auth, "");
        if (f.status == 0) return fail(error, f.error);
        if (f.status != 200 || f.body.empty()) return fail(error, "signed file is not available yet");
        return json{{"pdf_b64", core::base64::encode(f.body)}};
    }
    return fail(error, "unknown command");
}

// ---- DocuSign (eSignature REST API v2.1, JWT grant per site owner) ----
// Each owner brings their own integration key, the user id the app acts as, and the RSA private key of that integration key
// (the owner grants consent once). The edge signs an RS256 JWT, exchanges it for a one-hour access token and asks /oauth/userinfo
// for the account and its API host; the token is cached in memory only, never written anywhere. The signer is an *embedded*
// recipient (clientUserId), so the signing URL is a recipient view generated at the moment of the click: it is single use and
// short-lived, and the visitor comes back to the site afterwards. Tabs are placed by the anchor text "/sn1/", which the owner
// writes in the PDF where the signature goes.
inline bool docusign_key_ok(const std::string& pem) {
    if (pem.size() < 200 || pem.size() > 4096 || pem.find("PRIVATE KEY") == std::string::npos) return false;
    BIO* bio = BIO_new_mem_buf(pem.data(), static_cast<int>(pem.size()));
    if (!bio) return false;
    EVP_PKEY* key = PEM_read_bio_PrivateKey(bio, nullptr, nullptr, nullptr);
    BIO_free(bio);
    bool ok = key && EVP_PKEY_base_id(key) == EVP_PKEY_RSA && EVP_PKEY_bits(key) >= 2048;
    if (key) EVP_PKEY_free(key);
    return ok;
}

// RS256: SHA-256 with the RSA key, over "<header>.<claims>", base64url. Empty on any failure. The key is never printed.
inline std::string docusign_jwt(const std::string& pem, const json& claims) {
    namespace ep = core::esign_provider;
    std::string signing_input = ep::base64url_from_standard(core::base64::encode(json{{"alg", "RS256"}, {"typ", "JWT"}}.dump())) + "." +
                                ep::base64url_from_standard(core::base64::encode(claims.dump()));
    BIO* bio = BIO_new_mem_buf(pem.data(), static_cast<int>(pem.size()));
    if (!bio) return "";
    EVP_PKEY* key = PEM_read_bio_PrivateKey(bio, nullptr, nullptr, nullptr);
    BIO_free(bio);
    if (!key) return "";
    std::string signature;
    EVP_MD_CTX* ctx = EVP_MD_CTX_new();
    size_t len = 0;
    if (ctx && EVP_DigestSignInit(ctx, nullptr, EVP_sha256(), nullptr, key) == 1 &&
        EVP_DigestSign(ctx, nullptr, &len, reinterpret_cast<const unsigned char*>(signing_input.data()), signing_input.size()) == 1) {
        signature.resize(len);
        if (EVP_DigestSign(ctx, reinterpret_cast<unsigned char*>(&signature[0]), &len, reinterpret_cast<const unsigned char*>(signing_input.data()), signing_input.size()) == 1)
            signature.resize(len);
        else signature.clear();
    }
    if (ctx) EVP_MD_CTX_free(ctx);
    EVP_PKEY_free(key);
    if (signature.empty()) return "";
    return signing_input + "." + ep::base64url_from_standard(core::base64::encode(signature));
}

struct DocusignSession {
    std::string token, api;   // access token; ".../restapi/v2.1/accounts/<id>"
    long long expires = 0;
};
inline std::mutex& docusign_lock() { static std::mutex m; return m; }
inline std::map<std::string, DocusignSession>& docusign_cache() { static std::map<std::string, DocusignSession> c; return c; }

inline std::string docusign_oauth_base(const std::string& env) {
    const char* over = std::getenv("ESIGN_API_BASE_DOCUSIGN");
    if (over && *over && import_fetch::loopback_allowed()) return over;  // the test stub only; production ignores it
    return env == "sandbox" ? "https://account-d.docusign.com" : "https://account.docusign.com";
}

// A usable session for these credentials: from the cache, or a fresh JWT exchange. Errors are fixed phrases.
inline bool docusign_session(const json& creds, const std::string& env, bool fresh, DocusignSession& out, std::string& error) {
    namespace ep = core::esign_provider;
    auto cred = [&](const char* k) { return creds.is_object() && creds.value(k, json()).is_string() ? creds[k].get<std::string>() : std::string(); };
    std::string integration = cred("integration_key"), user = cred("user_id"), pem = cred("private_key"), want_account = cred("account_id");
    if (!ep::is_uuid(integration) || !ep::is_uuid(user) || pem.empty() || !valid_env(env)) { error = "invalid provider settings"; return false; }
    std::string cache_key = crm::sha256_hex(integration + "|" + user + "|" + env + "|" + want_account + "|" + pem);
    long long now = api::now_epoch();
    {
        std::lock_guard<std::mutex> lock(docusign_lock());
        auto it = docusign_cache().find(cache_key);
        if (fresh) { if (it != docusign_cache().end()) docusign_cache().erase(it); }
        else if (it != docusign_cache().end() && it->second.expires > now) { out = it->second; return true; }
    }
    std::string base = docusign_oauth_base(env);
    std::string aud = env == "sandbox" ? "account-d.docusign.com" : "account.docusign.com";
    std::string jwt = docusign_jwt(pem, json{{"iss", integration}, {"sub", user}, {"aud", aud}, {"iat", now}, {"exp", now + 3000}, {"scope", "signature impersonation"}});
    if (jwt.empty()) { error = "the private key could not sign"; return false; }
    esign_http::Response t = esign_http::request("POST", base + "/oauth/token", {{"Content-Type", "application/x-www-form-urlencoded"}},
                                                 "grant_type=urn%3Aietf%3Aparams%3Aoauth%3Agrant-type%3Ajwt-bearer&assertion=" + jwt);
    if (t.status == 0) { error = t.error; return false; }
    json tok = json::parse(t.body, nullptr, false);
    if (t.status != 200 || !tok.is_object() || ep::str_at(tok, "access_token").empty()) {
        error = ep::str_at(tok, "error") == "consent_required" ? "the DocuSign user has not granted consent" : "provider refused the credentials";
        return false;
    }
    std::string token = ep::str_at(tok, "access_token");
    long long life = tok.contains("expires_in") && tok["expires_in"].is_number_integer() ? tok["expires_in"].get<long long>() : 3600;
    esign_http::Response u = esign_http::request("GET", base + "/oauth/userinfo", {{"Authorization", "Bearer " + token}}, "");
    if (u.status == 0) { error = u.error; return false; }
    json info = json::parse(u.body, nullptr, false);
    if (u.status != 200 || !info.is_object() || !info.contains("accounts") || !info["accounts"].is_array()) { error = "provider did not return an account"; return false; }
    const json* chosen = nullptr;
    for (const json& a : info["accounts"]) {
        if (!a.is_object()) continue;
        std::string id = ep::str_at(a, "account_id");
        bool is_default = a.contains("is_default") && (a["is_default"] == true || a["is_default"] == "true");
        if (!want_account.empty() ? id == want_account : is_default) { chosen = &a; break; }
        if (!chosen && want_account.empty()) chosen = &a;   // no default flagged: the first account
    }
    if (!chosen) { error = "provider did not return the account"; return false; }
    std::string account = ep::str_at(*chosen, "account_id"), host = ep::str_at(*chosen, "base_uri");
    bool stub = std::getenv("ESIGN_API_BASE_DOCUSIGN") && *std::getenv("ESIGN_API_BASE_DOCUSIGN") && import_fetch::loopback_allowed();
    if (!ep::is_uuid(account) || !(ep::docusign_base_ok(host) || (stub && host == base))) { error = "provider returned an unexpected API address"; return false; }
    DocusignSession session{token, host + "/restapi/v2.1/accounts/" + account, now + std::max<long long>(life - 900, 60)};
    {
        std::lock_guard<std::mutex> lock(docusign_lock());
        docusign_cache()[cache_key] = session;
    }
    out = session;
    return true;
}

inline json docusign_call(const std::string& command, const json& p, std::string& error) {
    namespace ep = core::esign_provider;
    if (command == "parse-webhook") {
        std::string id = ep::docusign_webhook_envelope(p.value("body", json()));
        if (id.empty()) return fail(error, "webhook without an envelope");
        return json{{"external_id", id}};
    }
    json creds = p.value("creds", json::object());
    std::string env = p.value("env", "");
    // One authenticated call. A 401 drops the cached token and retries once with a fresh one.
    auto api = [&](const char* method, const std::string& path, const json& body, const char* accept, esign_http::Response& r) {
        for (int attempt = 0; attempt < 2; ++attempt) {
            DocusignSession session;
            if (!docusign_session(creds, env, attempt == 1, session, error)) return false;
            esign_http::Headers h = {{"Authorization", "Bearer " + session.token}, {"Accept", accept}};
            if (!body.is_null()) h.push_back({"Content-Type", "application/json"});
            r = esign_http::request(method, session.api + path, h, body.is_null() ? "" : body.dump());
            if (r.status == 401 && attempt == 0) continue;
            break;
        }
        if (r.status == 0) { error = r.error; return false; }
        if (r.status != 200 && r.status != 201) { error = "provider answered HTTP " + std::to_string(r.status); return false; }
        return true;
    };
    esign_http::Response r;

    if (command == "create") {
        json signer = p.value("signer", json::object());
        std::string name = signer.value("name", ""), email = signer.value("email", "");
        json envelope = {{"emailSubject", p.value("name", "Documento").substr(0, 100)},
                         {"documents", json::array({json{{"documentBase64", p.value("pdf_b64", "")}, {"name", "documento.pdf"}, {"fileExtension", "pdf"}, {"documentId", "1"}}})},
                         {"recipients", json{{"signers", json::array({json{{"email", email}, {"name", name}, {"recipientId", "1"}, {"routingOrder", "1"}, {"clientUserId", "1000"},
                                                                             {"tabs", json{{"signHereTabs", json::array({json{{"anchorString", "/sn1/"}, {"anchorUnits", "pixels"}}})}}}}})}}},
                         {"status", "sent"}};
        if (!api("POST", "/envelopes", envelope, "application/json", r)) return json::object();
        json out = json::parse(r.body, nullptr, false);
        std::string id = out.is_object() ? ep::str_at(out, "envelopeId") : "";
        if (!ep::is_uuid(id)) return fail(error, "provider did not return an envelope");
        // A failure after the envelope exists leaves it waiting for a signer who will never come: void it (best effort).
        auto abandon = [&]() { esign_http::Response ignore; std::string keep = error;
                               api("PUT", "/envelopes/" + id, json{{"status", "voided"}, {"voidedReason", "request not completed"}}, "application/json", ignore); error = keep; return json::object(); };
        std::string site = p.value("site_url", "");
        if (site.rfind("https://", 0) != 0) { error = "missing site address"; return abandon(); }
        json view = {{"returnUrl", site}, {"authenticationMethod", "none"}, {"email", email}, {"userName", name}, {"clientUserId", "1000"}};
        if (!api("POST", "/envelopes/" + id + "/views/recipient", view, "application/json", r)) return abandon();
        json v = json::parse(r.body, nullptr, false);
        std::string url = v.is_object() ? ep::str_at(v, "url") : "";
        if (url.rfind("https://", 0) != 0) { error = "provider did not return a signing link"; return abandon(); }
        return json{{"external_id", id}, {"sign_url", url}};
    }

    std::string id = p.value("external_id", "");
    if (!ep::is_uuid(id)) return fail(error, "missing field external_id");
    if (command == "status") {
        if (!api("GET", "/envelopes/" + id, json(), "application/json", r)) return json::object();
        json out = json::parse(r.body, nullptr, false);
        if (!out.is_object()) return fail(error, "provider returned invalid JSON");
        return json{{"state", ep::docusign_state(out)}};
    }
    if (command == "fetch") {
        if (!api("GET", "/envelopes/" + id + "/documents/combined", json(), "application/pdf", r)) return json::object();
        if (r.body.empty()) return fail(error, "signed file is not available yet");
        json out = {{"pdf_b64", core::base64::encode(r.body)}};
        esign_http::Response cert;   // the Certificate of Completion is the evidence report; best effort
        if (api("GET", "/envelopes/" + id + "/documents/certificate", json(), "application/pdf", cert) && !cert.body.empty()) out["report_b64"] = core::base64::encode(cert.body);
        error.clear();
        return out;
    }
    return fail(error, "unknown command");
}

// ---- gov.br (manual mode) ----
// There is no signature API for companies (it is restricted by agreement): the visitor downloads the site's document, signs it
// in the Assinador gov.br (https://assinador.iti.br) and sends the signed PDF back. `create` therefore calls nobody: it hands
// out a random upload key (64 hex; only its hash is stored, as the external id) and the page builds the three steps from it.
// There is no webhook and nothing to poll: the request moves only when the PDF comes back.
inline std::string govbr_key_hash(const std::string& key) { return crm::sha256_hex("govbr|" + key); }

inline json govbr_call(const std::string& command, const json&, std::string& error) {
    if (command == "create") {
        std::string key = crm::random_id() + crm::random_id();
        if (key.size() != 64) return fail(error, "could not create the upload key");
        return json{{"external_id", govbr_key_hash(key)}, {"embed", json{{"provider", "govbr"}, {"key", key}}}};
    }
    if (command == "status") return json{{"state", "pending"}};
    return fail(error, "this provider has no such operation");
}

// Runs one adapter command. Same signature the routes already use, so they do not change with the provider.
inline json call(const std::string& command, const json& payload, std::string& error) {
    error.clear();
    std::string provider = payload.value("provider", "");
    if (!valid_provider(provider)) return fail(error, "unknown provider");
    // Only ZapSign takes a Word file; the others would be handed Word bytes as if they were a PDF.
    if (command == "create" && payload.value("doc_type", "pdf") != "pdf" && provider != "zapsign") return fail(error, "this provider does not accept that document type");
    if (provider == "zapsign") return zapsign_call(command, payload, error);
    if (provider == "clicksign") return clicksign_call(command, payload, error);
    if (provider == "d4sign") return d4sign_call(command, payload, error);
    if (provider == "autentique") return autentique_call(command, payload, error);
    if (provider == "docusign") return docusign_call(command, payload, error);
    if (provider == "govbr") return govbr_call(command, payload, error);
    return fail(error, "provider is not implemented");
}

}  // namespace esign
