// CRM handlers (openspec: add-crm-module). Included by routes.h inside `namespace routes`, after owns_site(),
// user_is_admin(), the lead-form helpers and send_json_with_headers(). Nothing here includes a header.
//
// Response policy: a request for a site, form or record the caller may not see answers the same 404 as one that does
// not exist (and a denial is audited). Submitted values never reach logs, metrics or the audit log.

constexpr const char* kCrmNotFoundBody = "{\"error\":\"not found\"}";

inline void crm_reply(int sock, const std::string& status, const std::string& content_type, const std::string& body,
                      const std::string& extra = "") {
    std::string res = "HTTP/1.1 " + status + "\r\nContent-Type: " + content_type + "\r\nCache-Control: no-store\r\n" + extra +
                      "Content-Length: " + std::to_string(body.size()) + "\r\nConnection: close\r\n\r\n" + body;
    api::record_raw_response(std::atoi(status.c_str()), body.size());
    api::send_response(sock, res);
}
inline void crm_json(int sock, const std::string& status, const json& body, const std::string& extra = "") {
    crm_reply(sock, status, "application/json", body.dump(), extra);
}
inline void crm_not_found(int sock) { crm_reply(sock, "404 Not Found", "application/json", kCrmNotFoundBody); }
inline void crm_retry(int sock, const std::string& status, const std::string& message) {
    crm_json(sock, status, json{{"error", message}}, "Retry-After: 30\r\n");
}

inline std::string crm_html_escape(const std::string& in) {
    std::string out;
    for (char c : in) {
        switch (c) {
            case '&': out += "&amp;"; break;
            case '<': out += "&lt;"; break;
            case '>': out += "&gt;"; break;
            case '"': out += "&quot;"; break;
            case '\'': out += "&#39;"; break;
            default: out += c;
        }
    }
    return out;
}

inline bool crm_wants_html(const std::string& accept) {
    return accept.find("text/html") != std::string::npos && accept.find("application/json") == std::string::npos;
}

inline void crm_html_page(int sock, const std::string& status, const std::string& title, const std::string& body_html,
                          const std::string& extra = "") {
    std::string page = "<!DOCTYPE html><html lang=\"pt-BR\"><head><meta charset=\"utf-8\"><meta name=\"viewport\" content=\"width=device-width,initial-scale=1\">"
                       "<title>" + crm_html_escape(title) + "</title></head><body><main><h1>" + crm_html_escape(title) + "</h1>" + body_html +
                       "</main></body></html>";
    crm_reply(sock, status, "text/html; charset=utf-8", page, extra);
}

// ---- origin ----

inline std::string crm_host_of(const std::string& url) {
    size_t scheme = url.find("://");
    if (scheme == std::string::npos) return "";
    std::string proto = lowercase(url.substr(0, scheme));
    if (proto != "http" && proto != "https") return "";
    size_t start = scheme + 3, end = url.find_first_of("/?#", start);
    std::string authority = url.substr(start, end == std::string::npos ? std::string::npos : end - start);
    if (authority.find('@') != std::string::npos) return "";
    size_t colon = authority.rfind(':');
    if (colon != std::string::npos && authority.find(']') == std::string::npos) authority = authority.substr(0, colon);
    return lowercase(authority);
}

inline std::string crm_path_of(const std::string& url) {
    size_t scheme = url.find("://");
    if (scheme == std::string::npos) return "";
    size_t slash = url.find('/', scheme + 3);
    if (slash == std::string::npos) return "/";
    size_t end = url.find_first_of("?#", slash);
    return url.substr(slash, end == std::string::npos ? std::string::npos : end - slash);
}

// The request must come from the site itself: its domain or one of its verified custom domains. In development the
// site is served under /site/<domain>/ of the platform host, so the Referer path stands in for the host.
inline bool crm_origin_ok(store::Handle db, const std::string& domain, const std::string& origin, const std::string& referer) {
    std::string source = (!origin.empty() && origin != "null") ? origin : referer;
    std::string host = crm_host_of(source);
    if (host.empty()) return false;
    if (host == domain) return true;
    {
        crm::Stmt s(db, "SELECT 1 FROM custom_domains c JOIN user_sites u ON u.id = c.site_id"
                        " WHERE u.domain = ? AND c.domain = ? AND c.verification_status = 'verified'");
        if (s) {
            s.text(1, domain); s.text(2, host);
            if (s.row()) return true;
        }
    }
    if (api::env_flag("EDGE_DEV_MODE", false)) {
        std::string ref_host = crm_host_of(referer);
        bool same = !ref_host.empty() && (origin.empty() || crm_host_of(origin) == ref_host);
        return same && crm_path_of(referer).rfind("/site/" + domain + "/", 0) == 0;
    }
    return false;
}

// ---- form definitions and the signed token ----

struct CrmForm {
    bool found = false;
    std::string id, site, name;
    int version = 0, prev_version = 0;
    long long prev_until = 0;
    bool published = false;
    json def = json::object();
};

inline bool crm_load_form(store::Handle db, const std::string& id, CrmForm& f) {
    crm::Stmt s(db, "SELECT id, site_domain, name, version, published, prev_version, prev_until, definition_json FROM crm_forms WHERE id = ?");
    if (!s) return false;
    s.text(1, id);
    if (!s.row()) return false;
    f.found = true; f.id = s.col_text(0); f.site = s.col_text(1); f.name = s.col_text(2);
    f.version = static_cast<int>(s.col_i64(3)); f.published = s.col_i64(4) != 0; f.prev_version = static_cast<int>(s.col_i64(5));
    f.prev_until = s.col_i64(6);
    try { f.def = json::parse(s.col_text(7)); } catch (...) { return false; }
    return true;
}

inline json crm_site_forms(store::Handle db, const std::string& domain) {
    json out = json::array();
    crm::Stmt s(db, "SELECT definition_json FROM crm_forms WHERE site_domain = ? ORDER BY position, updated_at, id");
    if (!s) return out;
    s.text(1, domain);
    while (s.row()) {
        try { out.push_back(json::parse(s.col_text(0))); } catch (...) {}
    }
    return out;
}

inline std::string crm_token_mac(const unsigned char* key, const std::string& domain, const std::string& form_id, int version, const std::string& ts) {
    return crm::hmac_hex(key, 32, domain + "|" + form_id + "|" + std::to_string(version) + "|" + ts);
}

inline bool crm_token_key(unsigned char key[32]) {
    const char* secret = std::getenv("DEPLOY_SECRET");
    if (!secret || !*secret) return false;
    crm::hmac_raw(reinterpret_cast<const unsigned char*>(secret), std::strlen(secret), "crm-token-v1", key);
    return true;
}

// Valid when signed for this domain and form, issued for the current version (or the previous one while its grace
// lasts), old enough and not from the future.
inline bool crm_token_valid(const CrmForm& form, const std::string& token) {
    unsigned char key[32];
    if (!crm_token_key(key)) return false;
    size_t dot = token.find('.');
    if (dot == std::string::npos || dot == 0 || dot > 12) return false;
    std::string ts_text = token.substr(0, dot), given = token.substr(dot + 1);
    for (char c : ts_text) if (!std::isdigit(static_cast<unsigned char>(c))) return false;
    long long issued = std::stoll(ts_text), now = api::now_epoch();
    if (now - issued < kFormMinAgeSeconds || issued - now > kFormClockSkewSeconds) return false;
    std::vector<int> versions = {form.version};
    if (form.prev_version > 0 && now < form.prev_until) versions.push_back(form.prev_version);
    for (int v : versions) {
        std::string expected = crm_token_mac(key, form.site, form.id, v, ts_text);
        if (given.size() == expected.size() && CRYPTO_memcmp(given.data(), expected.data(), given.size()) == 0) return true;
    }
    return false;
}

// ---- parsing and validation of a submission ----

using CrmInput = std::map<std::string, std::vector<std::string>>;

struct CrmFile {
    std::string field, filename, content;
};
using CrmFiles = std::vector<CrmFile>;

// 0 ok, 1 unsupported content type, 2 malformed, 3 too many fields, 4 a part is too large.
// `files` receives the file parts of a multipart body; without it a multipart body is not accepted (the owner's edit
// path takes JSON only). A file input left empty by the browser (empty name, no bytes) is dropped.
inline int crm_parse_input(const std::string& body, const std::string& content_type, CrmInput& out, CrmFiles* files = nullptr,
                           size_t max_file_bytes = 0) {
    std::string type = lowercase(content_type.substr(0, content_type.find(';')));
    size_t pairs = 0;
    if (type == "multipart/form-data" && files) {
        std::vector<core::multipart::Part> parts;
        auto st = core::multipart::parse(body, content_type, parts, crm::kMaxPairs + crm::kMaxFilesPerSubmission, max_file_bytes);
        if (st == core::multipart::Status::TooManyParts) return 3;
        if (st == core::multipart::Status::PartTooLarge) return 4;
        if (st != core::multipart::Status::Ok) return 2;
        for (auto& part : parts) {
            if (part.is_file) {
                if (part.filename.empty() && part.data.empty()) continue;
                if (files->size() >= crm::kMaxFilesPerSubmission) return 3;
                // Only the last path segment of the name is kept (browsers differ), capped; it is stored sealed and never used as a path.
                std::string name = part.filename.substr(part.filename.find_last_of("/\\") == std::string::npos ? 0 : part.filename.find_last_of("/\\") + 1);
                name.erase(std::remove_if(name.begin(), name.end(), [](unsigned char c) { return c < 0x20 || c == 0x7f; }), name.end());
                if (name.size() > 200) name.resize(200);
                files->push_back({part.name, name, std::move(part.data)});
            } else {
                if (++pairs > crm::kMaxPairs) return 3;
                out[part.name].push_back(std::move(part.data));
            }
        }
        return 0;
    }
    if (type == "application/x-www-form-urlencoded") {
        size_t start = 0;
        while (start <= body.size()) {
            size_t amp = body.find('&', start);
            std::string pair = body.substr(start, amp == std::string::npos ? std::string::npos : amp - start);
            size_t eq = pair.find('=');
            if (!pair.empty()) {
                if (++pairs > crm::kMaxPairs) return 3;
                out[percent_decode(pair.substr(0, eq))].push_back(eq == std::string::npos ? "" : percent_decode(pair.substr(eq + 1)));
            }
            if (amp == std::string::npos) break;
            start = amp + 1;
        }
        return 0;
    }
    if (type == "application/json") {
        try {
            json parsed = json::parse(body);
            if (!parsed.is_object()) return 2;
            for (auto& [key, value] : parsed.items()) {
                if (++pairs > crm::kMaxPairs) return 3;
                if (value.is_string()) out[key].push_back(value.get<std::string>());
                else if (value.is_boolean()) { if (value.get<bool>()) out[key].push_back("on"); }
                else if (value.is_number()) out[key].push_back(value.dump());
                else if (value.is_array()) {
                    for (auto& item : value) {
                        if (!item.is_string()) return 2;
                        out[key].push_back(item.get<std::string>());
                    }
                } else return 2;
            }
            return 0;
        } catch (...) {
            return 2;
        }
    }
    return 1;
}

inline bool crm_valid_date(const std::string& v) {
    if (v.size() != 10 || v[4] != '-' || v[7] != '-') return false;
    for (size_t i : {0u, 1u, 2u, 3u, 5u, 6u, 8u, 9u}) if (!std::isdigit(static_cast<unsigned char>(v[i]))) return false;
    int y = std::stoi(v.substr(0, 4)), m = std::stoi(v.substr(5, 2)), d = std::stoi(v.substr(8, 2));
    static const int days[] = {31, 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31};
    if (m < 1 || m > 12 || y < 1900 || y > 2200) return false;
    int max = days[m - 1] + ((m == 2 && ((y % 4 == 0 && y % 100 != 0) || y % 400 == 0)) ? 1 : 0);
    return d >= 1 && d <= max;
}

inline bool crm_valid_number(const std::string& v) {
    size_t i = 0, digits = 0;
    if (i < v.size() && v[i] == '-') ++i;
    while (i < v.size() && std::isdigit(static_cast<unsigned char>(v[i]))) { ++i; ++digits; }
    if (digits == 0 || digits > 15) return false;
    if (i < v.size() && v[i] == '.') {
        ++i;
        size_t frac = 0;
        while (i < v.size() && std::isdigit(static_cast<unsigned char>(v[i]))) { ++i; ++frac; }
        if (frac == 0 || frac > 6) return false;
    }
    return i == v.size();
}

inline std::string crm_trim(std::string v) {
    size_t a = v.find_first_not_of(" \t\r\n"), b = v.find_last_not_of(" \t\r\n");
    return a == std::string::npos ? "" : v.substr(a, b - a + 1);
}

// Validates `input` against the form definition and fills `values` with the clean values. Returns the per-field
// errors (empty when valid). `allow_consent_keys` lets the public path accept t, website and consent.
inline json crm_validate(const json& def, const CrmInput& input, json& values, bool public_path) {
    json errors = json::object();
    std::map<std::string, json> fields;
    for (const json& f : def.value("fields", json::array())) fields[f.value("key", "")] = f;
    for (const auto& [key, vals] : input) {
        if (public_path && (key == "t" || key == "website" || key == "consent")) continue;
        auto field = fields.find(key);
        if (field == fields.end()) errors[key] = "campo desconhecido";
        else if (field->second.value("type", "text") == "file") errors[key] = "envie um arquivo, não texto";
    }
    values = json::object();
    for (const auto& [key, f] : fields) {
        std::string type = f.value("type", "text");
        if (type == "file") continue;   // files are checked by crm_validate_files and stored apart from the values
        bool required = f.value("required", false);
        auto it = input.find(key);
        std::vector<std::string> vals;
        if (it != input.end()) for (const std::string& v : it->second) vals.push_back(type == "multiselect" ? v : crm_trim(v));
        if (type != "multiselect" && vals.size() > 1) { errors[key] = "informe um único valor"; continue; }
        if (type == "multiselect") {
            std::vector<std::string> opts = f.value("options", std::vector<std::string>{});
            std::vector<std::string> clean;
            bool bad = false;
            for (const std::string& v : vals) {
                if (std::find(opts.begin(), opts.end(), v) == opts.end() || std::find(clean.begin(), clean.end(), v) != clean.end()) bad = true;
                clean.push_back(v);
            }
            if (bad) errors[key] = "opção inválida";
            else if (clean.empty() && required) errors[key] = "é obrigatório";
            else if (!clean.empty()) values[key] = clean;
            continue;
        }
        std::string v = vals.empty() ? "" : vals[0];
        if (type == "checkbox") {
            bool on = v == "on";
            if (!v.empty() && !on) errors[key] = "valor inválido";
            else if (required && !on) errors[key] = "é obrigatório";
            else if (on) values[key] = "on";
            continue;
        }
        if (v.empty()) {
            if (required) errors[key] = "é obrigatório";
            continue;
        }
        if (type == "text" || type == "textarea") {
            size_t max = static_cast<size_t>(f.value("max", type == "textarea" ? 5000 : 2000));
            if (v.size() > max) errors[key] = "deve ter no máximo " + std::to_string(max) + " caracteres";
            else if (has_control(v, type == "textarea")) errors[key] = "contém caracteres inválidos";
        } else if (type == "email") {
            if (v.size() > 254 || !plausible_email(v)) errors[key] = "e-mail inválido";
        } else if (type == "phone") {
            if (!plausible_phone(v)) errors[key] = "telefone inválido";
        } else if (type == "number") {
            if (!crm_valid_number(v)) errors[key] = "número inválido";
        } else if (type == "date") {
            if (!crm_valid_date(v)) errors[key] = "data inválida (use AAAA-MM-DD)";
        } else if (type == "select") {
            std::vector<std::string> opts = f.value("options", std::vector<std::string>{});
            if (std::find(opts.begin(), opts.end(), v) == opts.end()) errors[key] = "opção inválida";
        }
        if (!errors.contains(key)) values[key] = v;
    }
    return errors;
}

// Checks the files of a submission against the form's file fields and decides each file's type from its bytes.
// Fills `kinds` (parallel to `files`). Returns per-field errors; messages never carry the file name or content.
inline json crm_validate_files(const json& def, const CrmFiles& files, std::vector<std::string>& kinds) {
    json errors = json::object();
    kinds.assign(files.size(), "");
    std::map<std::string, json> fields;
    for (const json& f : def.value("fields", json::array()))
        if (f.value("type", "text") == "file") fields[f.value("key", "")] = f;
    std::map<std::string, int> counts;
    for (size_t i = 0; i < files.size(); ++i) {
        const CrmFile& file = files[i];
        auto it = fields.find(file.field);
        if (it == fields.end()) { errors[file.field] = "campo desconhecido"; continue; }
        const json& f = it->second;
        if (++counts[file.field] > f.value("max_files", 1)) { errors[file.field] = "envie no máximo " + std::to_string(f.value("max_files", 1)) + " arquivo(s)"; continue; }
        if (file.content.empty()) { errors[file.field] = "arquivo vazio"; continue; }
        if (file.content.size() > static_cast<size_t>(f.value("max_bytes", 5 * 1024 * 1024))) { errors[file.field] = "arquivo maior que o permitido"; continue; }
        auto detected = core::multipart::detect(file.content);
        std::vector<std::string> accept = f.value("accept", std::vector<std::string>{});
        if (detected.kind.empty() || std::find(accept.begin(), accept.end(), detected.kind) == accept.end()) { errors[file.field] = "tipo de arquivo não permitido"; continue; }
        kinds[i] = detected.kind;
    }
    for (const auto& [key, f] : fields)
        if (f.value("required", false) && counts[key] == 0 && !errors.contains(key)) errors[key] = "é obrigatório";
    return errors;
}

// Blind index rows (field, hash) for the e-mail and phone fields and the fields marked searchable.
inline std::vector<std::pair<std::string, std::string>> crm_index_pairs(const crm::SiteKeys& keys, const json& def, const json& values) {
    std::vector<std::pair<std::string, std::string>> out;
    for (const json& f : def.value("fields", json::array())) {
        std::string key = f.value("key", ""), type = f.value("type", "text");
        if (!values.contains(key) || !values[key].is_string()) continue;
        std::string value = values[key].get<std::string>();
        std::string norm = crm::normalize_for_index(type, value);
        if (norm.empty()) continue;
        if (type == "email" || type == "phone") out.push_back({"type:" + type, crm::blind_index(keys, "type:" + type, norm)});
        if (f.value("searchable", false)) out.push_back({"key:" + key, crm::blind_index(keys, "key:" + key, norm)});
    }
    return out;
}

// ---- public ingestion ----

inline bool crm_plan_allows(store::Handle db, long long account_id) {
    if (!billing::enforcing()) return true;
    billing::Entitlements e = billing::load_entitlements(db, account_id);
    // Plan versions are immutable, so the internal legacy plan (every account from before billing) cannot gain the
    // feature in a row: it is allowed here, like its other features.
    if (e.has_subscription && e.plan_code == "legacy") {
        try { if (!json::parse(e.features_json).contains("crm")) return true; } catch (...) {}
    }
    return billing::feature_enabled(e, "crm");
}

inline void handle_crm_submit(int sock, const std::string& raw_host, const std::string& form_id, const std::string& body,
                              const std::string& content_type, const std::string& client_ip, const std::string& origin,
                              const std::string& referer, const std::string& accept, const std::string& user_agent) {
    bool html = crm_wants_html(accept);
    auto reject_missing = [&]() {
        if (html) crm_html_page(sock, "404 Not Found", "Não encontrado", "<p>Esta página não existe.</p>");
        else crm_not_found(sock);
    };
    if (!crm::active()) { reject_missing(); return; }
    std::string domain = lowercase(raw_host);
    if (!api::valid_domain(domain) || form_id.size() != 16 || form_id.find_first_not_of("0123456789abcdef") != std::string::npos) { reject_missing(); return; }
    bool multipart = lowercase(content_type.substr(0, content_type.find(';'))) == "multipart/form-data";
    if (body.size() > (multipart ? crm::max_upload_bytes() : crm::kMaxBody)) { api::error(sock, 413, "form is too large"); return; }
    jobs::Db queue;
    if (!queue) { api::error(sock, 500, "forms are not available"); return; }
    // Identity, state, plan and origin: every failure is the same 404.
    CrmForm form;
    crm::SiteKeys keys;
    long long owner = 0;
    {
        crm::Stmt s(queue.db, "SELECT user_id FROM user_sites WHERE domain = ?");
        if (s) { s.text(1, domain); if (s.row()) owner = s.col_i64(0); }
    }
    if (owner == 0 || abuse::access_blocked(queue.db, domain, "/") || !crm::load_site_keys(queue.db, domain, keys) || !keys.enabled ||
        !crm_load_form(queue.db, form_id, form) || form.site != domain || !form.published || !crm_plan_allows(queue.db, owner) ||
        !crm_origin_ok(queue.db, domain, origin, referer)) {
        reject_missing();
        return;
    }
    CrmInput input;
    CrmFiles files;
    int parsed = crm_parse_input(body, content_type, input, &files, crm::max_upload_bytes());
    if (parsed == 1) { api::error(sock, 415, "unsupported content type"); return; }
    if (parsed == 2) { api::error(sock, 400, "malformed body"); return; }
    if (parsed == 4) { api::error(sock, 413, "a file is too large"); return; }
    if (parsed == 3) { api::send_json(sock, "422 Unprocessable Entity", json{{"errors", json{{"_", "too many fields"}}}}); return; }
    auto first = [&](const char* k) { auto it = input.find(k); return (it == input.end() || it->second.empty()) ? std::string() : crm_trim(it->second[0]); };
    // Honeypot: answered as a success, stored nowhere.
    if (!first("website").empty()) { crm_json(sock, "202 Accepted", json{{"status", "received"}}); return; }
    if (!api::rate_limit_allow("crm-site:" + domain) || !api::rate_limit_allow("crm-ip:" + client_ip + "|" + domain + "|" + form_id)) {
        crm_retry(sock, "429 Too Many Requests", "too many submissions, try again later");
        return;
    }
    if (!crm_token_valid(form, first("t"))) {
        if (html) crm_html_page(sock, "403 Forbidden", "Formulário expirado", "<p>Este formulário expirou. Volte à página, recarregue e envie novamente.</p>");
        else api::error(sock, 403, "this form expired; reload the page and send it again");
        return;
    }
    long long now = api::now_epoch();
    if (crm::count_records(queue.db, domain, now - now % 86400) >= crm::daily_quota()) {
        crm_retry(sock, "429 Too Many Requests", "daily limit reached for this form");
        return;
    }
    json values;
    json errors = crm_validate(form.def, input, values, true);
    std::vector<std::string> kinds;
    json file_errors = crm_validate_files(form.def, files, kinds);
    for (auto& [k, v] : file_errors.items()) errors[k] = v;
    if (first("consent") != "on") errors["consent"] = "é necessário aceitar o uso dos dados";
    if (!errors.empty()) {
        if (html) {
            std::string list;
            for (auto& [k, v] : errors.items()) list += "<li>" + crm_html_escape(k) + ": " + crm_html_escape(v.get<std::string>()) + "</li>";
            crm_html_page(sock, "422 Unprocessable Entity", "Revise o formulário", "<ul>" + list + "</ul><p>Volte e corrija os campos.</p>");
        } else {
            crm_json(sock, "422 Unprocessable Entity", json{{"errors", errors}});
        }
        return;
    }
    if (!files.empty()) {
        long long incoming = 0;
        for (const CrmFile& f : files) incoming += static_cast<long long>(f.content.size());
        if (crm::attachment_bytes(queue.db, domain) + incoming > crm::site_storage_limit()) {
            // Same answer whatever the visitor sent; the owner sees the cause in the audit log, never the visitor.
            crm::audit(queue.db, "visitor", "visitor", "crm_submit", domain, form_id, "failed", client_ip, "attachment storage limit");
            crm_json(sock, "507 Insufficient Storage", json{{"error", "this form cannot accept files right now"}});
            return;
        }
    }
    // A repeat inside the window (same token and content) is a success that stores nothing more.
    std::string files_part;
    for (const CrmFile& f : files) files_part += "|" + f.field + ":" + crm::sha256_hex(f.content);
    std::string digest = crm::sha256_hex(first("t") + "|" + values.dump() + files_part);
    {
        crm::Stmt rec(queue.db, store::sql::insert_ignore("crm_recent (digest, expires_at) VALUES (?, ?)"));
        if (rec) {
            rec.text(1, domain + "|" + form_id + "|" + digest); rec.i64(2, now + crm::kRecentSeconds);
            rec.step();
            if (store::changes(queue.db) == 0) {
                crm::Stmt live(queue.db, "SELECT expires_at FROM crm_recent WHERE digest = ?");
                live.text(1, domain + "|" + form_id + "|" + digest);
                if (live.row() && live.col_i64(0) > now) { crm_json(sock, "202 Accepted", json{{"status", "received"}}); return; }
                crm::Stmt renew(queue.db, "UPDATE crm_recent SET expires_at = ? WHERE digest = ?");
                renew.i64(1, now + crm::kRecentSeconds); renew.text(2, domain + "|" + form_id + "|" + digest);
                renew.step();
            }
        }
    }
    json meta = {{"source", crm_path_of(referer).substr(0, 200)}, {"user_agent", user_agent.substr(0, 120)}};
    json consent = {{"text", form.def.value("consent_text", "")}, {"version", form.def.value("consent_version", "v1")}, {"at", api::now_string()}};
    // The audit entry and the record are one transaction: a record never exists without its entry and an entry never
    // claims a record that was not stored. If the write fails, both are rolled back and a "failed" entry is added.
    std::string record_id;
    int rc = 0;
    int retention = form.def.value("retention_days", 365);
    bool stored = false;
    {
        crm::Tx tx(queue.db);
        if (tx.ok && crm::audit(queue.db, "visitor", "visitor", "crm_submit", domain, form_id, "ok", client_ip, "") &&
            crm::insert_record(queue.db, keys, domain, form_id, form.version, values, consent, meta, crm_index_pairs(keys, form.def, values), retention, record_id, rc)) {
            bool files_ok = true;
            for (size_t i = 0; files_ok && i < files.size(); ++i)
                files_ok = crm::insert_attachment(queue.db, keys, domain, form_id, record_id, files[i].field, kinds[i], files[i].filename, files[i].content, rc);
            if (files_ok) stored = tx.commit();
        }
    }
    if (!stored) {
        crm::audit(queue.db, "visitor", "visitor", "crm_submit", domain, form_id, "failed", client_ip, "storage code " + std::to_string(rc));
        crm_retry(sock, "503 Service Unavailable", "storage is busy, try again");
        return;
    }
    std::string message = form.def.value("success_message", "Recebemos sua mensagem.");
    if (html) {
        std::string redirect = form.def.value("redirect", "");
        if (!redirect.empty()) {
            std::string path = crm_path_of(referer);
            std::string dir = path.substr(0, path.rfind('/') == std::string::npos ? 0 : path.rfind('/') + 1);
            if (dir.empty()) dir = "/";
            crm_reply(sock, "303 See Other", "text/plain", "", "Location: " + dir + redirect + "\r\n");
            return;
        }
        crm_html_page(sock, "200 OK", "Obrigado", "<p>" + crm_html_escape(message) + "</p>");
        return;
    }
    crm_json(sock, "202 Accepted", json{{"status", "received"}, {"message", message}});
}

// ---- owner and administrator routes ----

inline const std::vector<std::string>& crm_statuses() {
    static const std::vector<std::string> v = {"new", "contacted", "qualified", "won", "lost", "archived"};
    return v;
}

inline bool crm_tag_ok(const std::string& t) {
    if (t.empty() || t.size() > 24) return false;
    for (char c : t) if (!(std::islower(static_cast<unsigned char>(c)) || std::isdigit(static_cast<unsigned char>(c)) || c == '-')) return false;
    return true;
}

inline std::vector<std::string> crm_split(const std::string& s, char sep) {
    std::vector<std::string> out;
    size_t start = 0;
    while (start <= s.size()) {
        size_t end = s.find(sep, start);
        std::string part = s.substr(start, end == std::string::npos ? std::string::npos : end - start);
        if (!part.empty()) out.push_back(part);
        if (end == std::string::npos) break;
        start = end + 1;
    }
    return out;
}

struct CrmActor {
    long long id = 0;
    std::string role;       // owner | admin
    std::string ip;
    std::string id_text() const { return std::to_string(id); }
};

// Resolves the caller's right to a site; a refusal is audited and answers the generic 404.
template <class Storage>
bool crm_site_access(Storage& db, int sock, store::Handle main, const User& user, const std::string& raw_domain, const CrmActor& who,
                     const char* action, std::string& domain) {
    domain = lowercase(raw_domain);
    if (!crm::active()) { crm_not_found(sock); return false; }
    if (!api::valid_domain(domain) || !owns_site(db, user, domain)) {
        crm::audit(main, who.id_text(), who.role, action, api::valid_domain(domain) ? domain : "-", "", "denied", who.ip, "");
        crm_not_found(sock);
        return false;
    }
    return true;
}

template <class Storage>
bool crm_site_exists(Storage& db, const std::string& domain) {
    return !db.template get_all<UserSite>(orm::where(orm::c(&UserSite::domain) == domain)).empty();
}

// Hands the whole CRM state to the engine, which validates it and publishes the site. Returns the cleaned state.
inline bool crm_publish_state(int sock, const std::string& domain, bool enabled, const json& forms, json& cleaned) {
    std::string engine = api::engine_dir();
    if (engine.empty()) { api::error(sock, 500, "site engine is not available"); return false; }
    int rc = -1;
    std::string out = api::run_process({"python3", engine + "/site_render.py", "crm-set", "--site-dir", engine + "/output/" + domain}, 60, rc,
                                       256 * 1024, json{{"enabled", enabled}, {"forms", forms}}.dump());
    json result;
    try { result = json::parse(out); } catch (...) { result = json::object(); }
    if (rc == 3) { crm_json(sock, "422 Unprocessable Entity", json{{"error", result.value("error", "invalid form")}}); return false; }
    if (rc != 0 || !result.contains("crm")) { api::error(sock, 500, "could not publish the site"); return false; }
    cleaned = result["crm"];
    return true;
}

// Stores exactly what the engine validated. A form whose version went up keeps the old one valid for a week.
inline void crm_store_forms(store::Handle db, const std::string& domain, const json& forms) {
    crm::run(db, "BEGIN IMMEDIATE");
    std::vector<std::string> keep;
    int position = 0;
    for (const json& f : forms) {
        std::string id = f.value("id", "");
        keep.push_back(id);
        int version = f.value("version", 1), old_version = 0, prev_version = 0;
        long long prev_until = 0;
        {
            crm::Stmt s(db, "SELECT version, prev_version, prev_until FROM crm_forms WHERE id = ? AND site_domain = ?");
            if (s) {
                s.text(1, id); s.text(2, domain);
                if (s.row()) { old_version = static_cast<int>(s.col_i64(0)); prev_version = static_cast<int>(s.col_i64(1)); prev_until = s.col_i64(2); }
            }
        }
        if (old_version > 0 && version > old_version) { prev_version = old_version; prev_until = api::now_epoch() + crm::kVersionGraceSeconds; }
        crm::Stmt up(db, store::sql::upsert("crm_forms (id, site_domain, name, version, published, prev_version, prev_until, definition_json, updated_at, position)"
                         " VALUES (?,?,?,?,?,?,?,?,?,?)", "id", "site_domain, name, version, published, prev_version, prev_until, definition_json, updated_at, position"));
        if (!up) continue;
        up.text(1, id); up.text(2, domain); up.text(3, f.value("name", "")); up.i64(4, version); up.i64(5, f.value("published", false) ? 1 : 0);
        up.i64(6, prev_version); up.i64(7, prev_until); up.text(8, f.dump()); up.text(9, api::now_string()); up.i64(10, position++);
        up.step();
    }
    crm::Stmt all(db, "SELECT id FROM crm_forms WHERE site_domain = ?");
    std::vector<std::string> existing;
    if (all) { all.text(1, domain); while (all.row()) existing.push_back(all.col_text(0)); }
    for (const std::string& id : existing) {
        if (std::find(keep.begin(), keep.end(), id) != keep.end()) continue;
        crm::Stmt del(db, "DELETE FROM crm_forms WHERE id = ?");
        if (del) { del.text(1, id); del.step(); }
    }
    crm::run(db, "COMMIT");
}

inline json crm_state_json(store::Handle db, const std::string& domain, long long owner) {
    crm::SiteKeys keys;
    bool have = crm::load_site_keys(db, domain, keys);
    return json{{"enabled", have && keys.enabled}, {"forms", crm_site_forms(db, domain)}, {"plan_allows", crm_plan_allows(db, owner)}};
}

inline long long crm_owner_of(store::Handle db, const std::string& domain) {
    crm::Stmt s(db, "SELECT user_id FROM user_sites WHERE domain = ?");
    if (!s) return 0;
    s.text(1, domain);
    return s.row() ? s.col_i64(0) : 0;
}

// The template catalog, read from the engine's file so the edge and the engine share one source.
inline json crm_templates() {
    std::string engine = api::engine_dir();
    if (engine.empty()) return json::object();
    try { return json::parse(api::read_file(engine + "/crm_templates.json")); } catch (...) { return json::object(); }
}

inline json crm_form_from_template(const std::string& template_id, const std::string& name) {
    json all = crm_templates();
    if (!all.contains(template_id)) return json();
    const json& t = all[template_id];
    return json{{"name", name.empty() ? t.value("name", "") : name}, {"template", template_id}, {"title", t.value("title", "")},
                {"page", "index.html"}, {"published", false}, {"fields", t["fields"]}, {"consent_text", t.value("consent_text", "")},
                {"consent_version", "v1"}, {"success_message", t.value("success_message", "")}, {"redirect", ""},
                {"retention_days", t.value("retention_days", 365)}, {"notify_email", ""}};
}

// Keys of a form definition the owner may set from the panel.
inline void crm_merge_form(json& form, const json& input) {
    for (const char* k : {"name", "title", "page", "published", "fields", "consent_text", "consent_version", "success_message",
                          "redirect", "retention_days", "notify_email"})
        if (input.contains(k)) form[k] = input[k];
}

// ---- record queries ----

struct CrmFilter {
    std::string form, status, tag, email, phone, field, value, q;
    long long from = 0, to = 0;
    int page = 1, per_page = crm::kPageDefault;
    bool valid = true;
    std::string error;
    std::vector<std::string> used;  // names only, for the audit entry
};

inline long long crm_parse_time(const std::string& v, bool end_of_day) {
    if (v.empty()) return 0;
    if (v.find_first_not_of("0123456789") == std::string::npos) return std::atoll(v.c_str());
    if (!crm_valid_date(v.substr(0, 10))) return -1;
    std::tm tm{};
    tm.tm_year = std::stoi(v.substr(0, 4)) - 1900; tm.tm_mon = std::stoi(v.substr(5, 2)) - 1; tm.tm_mday = std::stoi(v.substr(8, 2));
    long long t = static_cast<long long>(timegm(&tm));
    return end_of_day ? t + 86399 : t;
}

inline CrmFilter crm_read_filter(const std::vector<std::string>& extra_names = {}) {
    CrmFilter f;
    static const std::vector<std::string> names = {"form", "status", "tag", "email", "phone", "field", "value", "q", "from", "to", "page", "per_page", "site", "owner", "consent"};
    for (const std::string& pair : crm_split(api::request_query(), '&')) {
        std::string name = pair.substr(0, pair.find('='));
        if (std::find(names.begin(), names.end(), name) == names.end() && std::find(extra_names.begin(), extra_names.end(), name) == extra_names.end()) {
            f.valid = false; f.error = "unknown filter: " + name; return f;
        }
    }
    f.form = api::query_param("form"); f.status = api::query_param("status"); f.tag = api::query_param("tag");
    f.email = api::query_param("email"); f.phone = api::query_param("phone"); f.field = api::query_param("field");
    f.value = api::query_param("value"); f.q = api::query_param("q");
    for (const char* n : {"form", "status", "tag", "email", "phone", "field", "value", "q", "from", "to"})
        if (!api::query_param(n).empty()) f.used.push_back(n);
    if (!f.status.empty() && std::find(crm_statuses().begin(), crm_statuses().end(), f.status) == crm_statuses().end()) { f.valid = false; f.error = "invalid status"; }
    if (!f.tag.empty() && !crm_tag_ok(f.tag)) { f.valid = false; f.error = "invalid tag"; }
    if (!f.form.empty() && (f.form.size() != 16 || f.form.find_first_not_of("0123456789abcdef") != std::string::npos)) { f.valid = false; f.error = "invalid form"; }
    if (!f.field.empty() && !(f.field.size() <= 32)) { f.valid = false; f.error = "invalid field"; }
    if (f.q.size() > 100 || f.value.size() > 200) { f.valid = false; f.error = "search text is too long"; }
    f.from = crm_parse_time(api::query_param("from"), false); f.to = crm_parse_time(api::query_param("to"), true);
    if (f.from < 0 || f.to < 0) { f.valid = false; f.error = "invalid date"; }
    std::string page = api::query_param("page"), per = api::query_param("per_page");
    try {
        if (!page.empty()) f.page = std::stoi(page);
        if (!per.empty()) f.per_page = std::stoi(per);
    } catch (...) { f.valid = false; f.error = "invalid page"; }
    if (f.page < 1 || f.page > 1000 || f.per_page < 1) { f.valid = false; f.error = "invalid page"; }
    if (f.per_page > crm::kPageMax) f.per_page = crm::kPageMax;
    return f;
}

inline json crm_tags_json(const std::string& tags) {
    json out = json::array();
    for (const std::string& t : crm_split(tags, ',')) out.push_back(t);
    return out;
}

inline std::string crm_lower(std::string s) {
    for (char& c : s) c = static_cast<char>(std::tolower(static_cast<unsigned char>(c)));
    return s;
}

// Matching records of one site, newest first. `limit` caps how many are collected (offset included by the caller).
// `truncated` is true when a free-text scan stopped at the limit of records it may decrypt.
inline bool crm_query_site(store::Handle main, const std::string& domain, const CrmFilter& f, size_t want, std::vector<crm::Rec>& out,
                           bool& truncated, bool decrypt_all = true) {
    truncated = false;
    crm::SiteKeys keys;
    if (!crm::load_site_keys(main, domain, keys)) return true;  // no CRM data for this site
    std::string where = "site_domain = ?";
    std::vector<std::string> texts;
    std::vector<long long> ints;
    std::vector<int> order;  // 0 = text, 1 = int
    texts.push_back(domain); order.push_back(0);   // the first placeholder: site_domain = ?
    auto add_text = [&](const std::string& clause, const std::string& v) { where += " AND " + clause; texts.push_back(v); order.push_back(0); };
    auto add_int = [&](const std::string& clause, long long v) { where += " AND " + clause; ints.push_back(v); order.push_back(1); };
    if (!f.form.empty()) add_text("form_id = ?", f.form);
    if (!f.status.empty()) add_text("status = ?", f.status);
    if (!f.tag.empty()) add_text("(',' || tags || ',') " + store::sql::like() + " ?", "%," + f.tag + ",%");
    if (f.from > 0) add_int("created_epoch >= ?", f.from);
    if (f.to > 0) add_int("created_epoch <= ?", f.to);
    if (!f.email.empty()) {
        add_text("id IN (SELECT record_id FROM crm_rec_index WHERE site_domain = ? AND field = ? AND h = ?)", domain);
        texts.push_back("type:email"); order.push_back(0);
        texts.push_back(crm::blind_index(keys, "type:email", crm::normalize_for_index("email", f.email)));
        // the second bind belongs to the same clause
        order.push_back(0);
    }
    if (!f.phone.empty()) {
        add_text("id IN (SELECT record_id FROM crm_rec_index WHERE site_domain = ? AND field = ? AND h = ?)", domain);
        texts.push_back("type:phone"); order.push_back(0);
        texts.push_back(crm::blind_index(keys, "type:phone", crm::normalize_for_index("phone", f.phone)));
        order.push_back(0);
    }
    if (!f.field.empty() && !f.value.empty()) {
        add_text("id IN (SELECT record_id FROM crm_rec_index WHERE site_domain = ? AND field = ? AND h = ?)", domain);
        texts.push_back("key:" + f.field); order.push_back(0);
        texts.push_back(crm::blind_index(keys, "key:" + f.field, crm::normalize_for_index("text", f.value)));
        order.push_back(0);
    }
    bool free_text = !f.q.empty();
    size_t cap = free_text ? static_cast<size_t>(crm::kScanMax) : want;
    crm::Stmt s(main, std::string("SELECT ") + crm::kRecCols + " FROM crm_records WHERE " + where + " ORDER BY created_epoch DESC, id DESC LIMIT " + std::to_string(cap + 1));
    if (!s) return false;
    size_t ti = 0, ii = 0;
    int bind = 1;
    for (int kind : order) {
        if (kind == 0) s.text(bind++, texts[ti++]); else s.i64(bind++, ints[ii++]);
    }
    std::string needle = crm_lower(f.q);
    size_t seen = 0;
    while (s.row()) {
        if (++seen > cap) { truncated = free_text; break; }
        crm::Rec r;
        crm::decode_rec(s, keys, domain, r, decrypt_all || free_text);
        if (r.corrupt) { out.push_back(r); continue; }
        if (free_text) {
            bool hit = false;
            for (auto& [k, v] : r.values.items()) {
                if (v.is_string()) hit = hit || crm_lower(v.get<std::string>()).find(needle) != std::string::npos;
                else if (v.is_array()) for (auto& item : v) hit = hit || crm_lower(item.get<std::string>()).find(needle) != std::string::npos;
            }
            if (!hit) continue;
        }
        out.push_back(r);
        if (out.size() >= want && !free_text) break;
    }
    return true;
}

inline json crm_preview(const crm::Rec& r) {
    json out = json::object();
    int n = 0;
    for (auto& [k, v] : r.values.items()) {
        if (n++ >= 3) break;
        if (v.is_string()) out[k] = v.get<std::string>().substr(0, 80);
        else out[k] = v;
    }
    return out;
}

inline json crm_rec_row(const std::string& domain, const crm::Rec& r) {
    if (r.corrupt) return json{{"id", r.id}, {"site", domain}, {"corrupt", true}, {"created_at", r.created_at}};
    return json{{"id", r.id}, {"site", domain}, {"form_id", r.form_id}, {"form_version", r.form_version}, {"created_at", r.created_at},
                {"created_epoch", r.created_epoch}, {"status", r.status}, {"tags", crm_tags_json(r.tags)}, {"revision", r.revision},
                {"preview", crm_preview(r)}};
}

// Sites a caller may read: the admin's every CRM site, an owner's own (optionally narrowed by ?site= and, for the
// admin, ?owner=).
template <class Storage>
std::vector<std::string> crm_visible_sites(Storage& db, store::Handle main, const User& user, bool admin) {
    std::vector<std::string> out;
    std::string sql = "SELECT c.site_domain FROM crm_sites c JOIN user_sites s ON s.domain = c.site_domain JOIN users u ON u.id = s.user_id WHERE 1=1";
    std::string owner = api::query_param("owner"), site = lowercase(api::query_param("site"));
    if (!admin) sql += " AND s.user_id = ?";
    else if (!owner.empty()) sql += " AND u.username = ?";
    if (!site.empty()) sql += " AND c.site_domain = ?";
    sql += " ORDER BY c.site_domain";
    crm::Stmt s(main, sql);
    if (!s) return out;
    int bind = 1;
    if (!admin) s.i64(bind++, user.id);
    else if (!owner.empty()) s.text(bind++, owner);
    if (!site.empty()) s.text(bind++, site);
    while (s.row()) out.push_back(s.col_text(0));
    return out;
}

template <class Storage>
void crm_list_records(Storage& db, int sock, store::Handle main, const User& user, const CrmActor& who, const std::vector<std::string>& sites,
                      const CrmFilter& f) {
    size_t want = static_cast<size_t>(f.page) * static_cast<size_t>(f.per_page);
    std::vector<std::pair<crm::Rec, std::string>> merged;
    bool truncated = false;
    for (const std::string& domain : sites) {
        std::vector<crm::Rec> rows;
        bool t = false;
        crm_query_site(main, domain, f, want, rows, t);
        truncated = truncated || t;
        for (auto& r : rows) merged.push_back({r, domain});
    }
    std::stable_sort(merged.begin(), merged.end(), [](const auto& a, const auto& b) { return a.first.created_epoch > b.first.created_epoch; });
    size_t start = static_cast<size_t>(f.page - 1) * static_cast<size_t>(f.per_page);
    json rows = json::array();
    for (size_t i = start; i < merged.size() && i < start + static_cast<size_t>(f.per_page); ++i) rows.push_back(crm_rec_row(merged[i].second, merged[i].first));
    std::string target = sites.size() == 1 ? sites[0] : "*";
    std::string detail = "filters=";
    for (size_t i = 0; i < f.used.size(); ++i) detail += (i ? "," : "") + f.used[i];
    detail += " rows=" + std::to_string(rows.size());
    crm::audit(main, who.id_text(), who.role, "crm_list", target, "", "ok", who.ip, detail);
    crm_json(sock, "200 OK", json{{"records", rows}, {"page", f.page}, {"per_page", f.per_page}, {"has_more", merged.size() > start + static_cast<size_t>(f.per_page)},
                                  {"truncated", truncated}});
}

// One site's record, opened for the caller. Answers 404 when it is not there (or corrupt: reported as 500).
template <class Storage>
void crm_get_record(Storage& db, int sock, store::Handle main, const CrmActor& who, const std::string& domain, const std::string& id) {
    crm::SiteKeys keys;
    if (!crm::load_site_keys(main, domain, keys)) { crm_not_found(sock); return; }
    crm::Rec r;
    bool found = false;
    bool ok = crm::read_record(main, keys, domain, id, r, found);
    if (!found) { crm_not_found(sock); return; }
    if (!ok) {
        crm::audit(main, who.id_text(), who.role, "crm_corrupt", domain, id, "failed", who.ip, "authentication failed");
        api::error(sock, 500, "the record could not be read");
        return;
    }
    crm::audit(main, who.id_text(), who.role, "crm_view", domain, id, "ok", who.ip, "");
    json form = json::object();
    CrmForm cf;
    if (crm_load_form(main, r.form_id, cf)) form = json{{"id", cf.id}, {"name", cf.name}, {"fields", cf.def.value("fields", json::array())}};
    else if (r.form_id == "esign")  // records made by the signature button have no form definition of their own
        form = json{{"id", "esign"}, {"name", "Assinatura"}, {"fields", json::array({json{{"key", "name"}, {"label", "Nome"}}, json{{"key", "email"}, {"label", "E-mail"}},
                                                                                     json{{"key", "documento"}, {"label", "Documento"}}, json{{"key", "dados"}, {"label", "Dados da ficha"}}})}};
    json row = crm_rec_row(domain, r);
    row.erase("preview");
    row["values"] = r.values; row["consent"] = r.consent; row["meta"] = r.meta; row["notes"] = r.notes; row["form"] = form;
    json attachments = json::array();
    {
        crm::Stmt a(main, "SELECT id, field_key, kind, size, name, created_epoch FROM crm_attachments WHERE site_domain = ? AND record_id = ? ORDER BY created_epoch, id");
        if (a) {
            a.text(1, domain); a.text(2, id);
            while (a.row()) {
                std::string att_id = a.col_text(0), name;
                if (!crm::open_part(keys, domain, r.form_id, id, "fname:" + att_id, a.col_blob(4), name)) name = "arquivo";
                attachments.push_back({{"id", att_id}, {"field", a.col_text(1)}, {"kind", a.col_text(2)}, {"size", a.col_i64(3)},
                                       {"name", name}, {"created_epoch", a.col_i64(5)}});
            }
        }
    }
    row["attachments"] = attachments;
    row["esign"] = esign::list_requests(main, domain, id);
    crm_json(sock, "200 OK", json{{"record", row}});
}

// RFC 5987 percent-encoding for the filename* parameter.
inline std::string crm_pct_encode(const std::string& in) {
    static const char* hex = "0123456789ABCDEF";
    std::string out;
    for (unsigned char c : in) {
        if (std::isalnum(c) || c == '.' || c == '-' || c == '_') out += static_cast<char>(c);
        else { out += '%'; out += hex[c >> 4]; out += hex[c & 15]; }
    }
    return out;
}

// Streams one stored file to the owner as a download the browser does not render: octet-stream, attachment, nosniff, a
// sandbox policy in case it is opened anyway. The download is logged; the entry carries ids and size, never content.
template <class Storage>
void crm_download_attachment(Storage& db, int sock, store::Handle main, const CrmActor& who, const std::string& domain,
                             const std::string& record_id, const std::string& att_id) {
    (void)db;
    crm::SiteKeys keys;
    if (!crm::load_site_keys(main, domain, keys)) { crm_not_found(sock); return; }
    crm::Stmt s(main, "SELECT form_id, kind, size, name, data FROM crm_attachments WHERE site_domain = ? AND record_id = ? AND id = ?");
    if (!s) { crm_not_found(sock); return; }
    s.text(1, domain); s.text(2, record_id); s.text(3, att_id);
    if (!s.row()) { crm_not_found(sock); return; }
    std::string form_id = s.col_text(0), kind = s.col_text(1), name_blob = s.col_blob(3), data_blob = s.col_blob(4), name, content;
    if (!crm::open_part(keys, domain, form_id, record_id, "fname:" + att_id, name_blob, name) ||
        !crm::open_part(keys, domain, form_id, record_id, "file:" + att_id, data_blob, content)) {
        crm::audit(main, who.id_text(), who.role, "crm_corrupt", domain, att_id, "failed", who.ip, "authentication failed");
        api::error(sock, 500, "the file could not be read");
        return;
    }
    if (!crm::audit(main, who.id_text(), who.role, "crm_download", domain, att_id, "ok", who.ip,
                    "record=" + record_id + " kind=" + kind + " size=" + std::to_string(content.size()))) {
        crm_retry(sock, "503 Service Unavailable", "storage is busy, try again");
        return;
    }
    std::string ascii;
    for (unsigned char c : name) ascii += (c >= 0x20 && c < 0x7f && c != '"' && c != '\\' && c != '%' && c != ';') ? static_cast<char>(c) : '_';
    if (ascii.empty()) ascii = "arquivo";
    crm_reply(sock, "200 OK", "application/octet-stream", content,
              "Content-Disposition: attachment; filename=\"" + ascii + "\"; filename*=UTF-8''" + crm_pct_encode(name) + "\r\n"
              "X-Content-Type-Options: nosniff\r\nContent-Security-Policy: sandbox; default-src 'none'\r\n");
}

template <class Storage>
void crm_patch_record(Storage& db, int sock, store::Handle main, const CrmActor& who, const std::string& domain, const std::string& id, const json& p) {
    crm::SiteKeys keys;
    if (!crm::load_site_keys(main, domain, keys)) { crm_not_found(sock); return; }
    crm::Rec r;
    bool found = false;
    if (!crm::read_record(main, keys, domain, id, r, found) && !found) { crm_not_found(sock); return; }
    if (!found) { crm_not_found(sock); return; }
    if (r.corrupt) { api::error(sock, 500, "the record could not be read"); return; }
    if (!p.is_object() || !p.contains("revision") || !p["revision"].is_number_integer()) { api::error(sock, 400, "revision is required"); return; }
    if (p.contains("values") && who.role != "admin") { api::error(sock, 403, "only an administrator can change the submitted values"); return; }
    std::vector<std::string> changed;
    std::string status = r.status, tags = r.tags, notes = r.notes;
    json values = r.values;
    if (p.contains("status")) {
        if (!p["status"].is_string() || std::find(crm_statuses().begin(), crm_statuses().end(), p["status"].get<std::string>()) == crm_statuses().end()) { api::error(sock, 400, "invalid status"); return; }
        status = p["status"].get<std::string>(); changed.push_back("status");
    }
    if (p.contains("tags")) {
        if (!p["tags"].is_array() || p["tags"].size() > 10) { api::error(sock, 400, "invalid tags"); return; }
        std::string joined;
        for (auto& t : p["tags"]) {
            if (!t.is_string() || !crm_tag_ok(t.get<std::string>())) { api::error(sock, 400, "invalid tags"); return; }
            joined += (joined.empty() ? "" : ",") + t.get<std::string>();
        }
        tags = joined; changed.push_back("tags");
    }
    if (p.contains("notes")) {
        if (!p["notes"].is_string() || p["notes"].get<std::string>().size() > 4000 || has_control(p["notes"].get<std::string>(), true)) { api::error(sock, 400, "invalid notes"); return; }
        notes = p["notes"].get<std::string>(); changed.push_back("notes");
    }
    CrmForm cf;
    if (p.contains("values")) {
        if (!p["values"].is_object() || !crm_load_form(main, r.form_id, cf)) { api::error(sock, 400, "invalid values"); return; }
        CrmInput input;
        for (auto& [k, v] : p["values"].items()) {
            if (v.is_string()) input[k].push_back(v.get<std::string>());
            else if (v.is_array()) { for (auto& item : v) if (item.is_string()) input[k].push_back(item.get<std::string>()); }
            else if (v.is_boolean()) { if (v.get<bool>()) input[k].push_back("on"); }
        }
        json errors = crm_validate(cf.def, input, values, false);
        if (!errors.empty()) { crm_json(sock, "422 Unprocessable Entity", json{{"errors", errors}}); return; }
        changed.push_back("values");
    }
    if (changed.empty()) { api::error(sock, 400, "nothing to change"); return; }
    std::string detail = "fields=";
    for (size_t i = 0; i < changed.size(); ++i) detail += (i ? "," : "") + changed[i];
    std::string data, notes_blob;
    if (!crm::seal_part(keys, domain, r.form_id, id, "data", crm::pack_values(values, r.consent), data) ||
        !crm::seal_part(keys, domain, r.form_id, id, "notes", notes, notes_blob)) { api::error(sock, 500, "encryption failed"); return; }
    // The audit entry and the change are one transaction: neither exists without the other.
    bool conflict = false, failed = false;
    {
        crm::Tx tx(main);
        if (!tx.ok) { crm_retry(sock, "503 Service Unavailable", "storage is busy, try again"); return; }
        if (!crm::audit(main, who.id_text(), who.role, "crm_edit", domain, id, "ok", who.ip, detail)) failed = true;
        if (!failed) {
            crm::Stmt u(main, "UPDATE crm_records SET status = ?, tags = ?, data = ?, notes = ?, revision = revision + 1 WHERE site_domain = ? AND id = ? AND revision = ?");
            u.text(1, status); u.text(2, tags); u.blob(3, data); u.blob(4, notes_blob); u.text(5, domain); u.text(6, id); u.i64(7, p["revision"].get<long long>());
            if (!u.run()) failed = true;
            else if (store::changes(main) == 0) conflict = true;
        }
        if (!failed && !conflict && p.contains("values")) {
            crm::Stmt d(main, "DELETE FROM crm_rec_index WHERE site_domain = ? AND record_id = ?");
            d.text(1, domain); d.text(2, id);
            if (!d.run()) failed = true;
            for (auto& pair : crm_index_pairs(keys, cf.def, values)) {
                if (failed) break;
                crm::Stmt ix(main, "INSERT INTO crm_rec_index (site_domain, record_id, field, h) VALUES (?,?,?,?)");
                ix.text(1, domain); ix.text(2, id); ix.text(3, pair.first); ix.text(4, pair.second);
                if (!ix.run()) failed = true;
            }
        }
        if (!failed && !conflict && !tx.commit()) failed = true;
    }   // anything not committed is rolled back here, the audit entry with it
    if (conflict) {
        crm::audit(main, who.id_text(), who.role, "crm_edit", domain, id, "failed", who.ip, "revision conflict");
        api::error(sock, 409, "the record was changed by someone else; reload it");
        return;
    }
    if (failed) {
        crm::audit(main, who.id_text(), who.role, "crm_edit", domain, id, "failed", who.ip, "storage");
        crm_retry(sock, "503 Service Unavailable", "storage is busy, try again");
        return;
    }
    crm_json(sock, "200 OK", json{{"id", id}, {"revision", p["revision"].get<long long>() + 1}, {"status", status}, {"tags", crm_tags_json(tags)}});
}

template <class Storage>
void crm_delete_records(Storage& db, int sock, store::Handle main, const CrmActor& who, const std::string& domain, const std::vector<std::string>& ids, bool bulk) {
    for (const std::string& id : ids) {
        crm::Stmt s(main, "SELECT 1 FROM crm_records WHERE site_domain = ? AND id = ?");
        if (!s) { crm_not_found(sock); return; }
        s.text(1, domain); s.text(2, id);
        if (!s.row()) { crm_not_found(sock); return; }  // all or nothing
    }
    std::string target = bulk ? "bulk" : ids[0];
    if (!crm::audit(main, who.id_text(), who.role, bulk ? "crm_bulk_delete" : "crm_delete", domain, target, "ok", who.ip,
                    "count=" + std::to_string(ids.size()))) { api::error(sock, 503, "try again"); return; }
    int removed = crm::delete_ids(main, domain, ids);
    if (removed < 0) {
        crm::audit(main, who.id_text(), who.role, bulk ? "crm_bulk_delete" : "crm_delete", domain, target, "failed", who.ip, "busy");
        crm_retry(sock, "503 Service Unavailable", "storage is busy, try again");
        return;
    }
    crm_json(sock, "200 OK", json{{"deleted", removed}});
}

template <class Storage>
void crm_export(Storage& db, int sock, store::Handle main, const CrmActor& who, const std::vector<std::string>& sites, const CrmFilter& f) {
    std::vector<std::pair<crm::Rec, std::string>> merged;
    for (const std::string& domain : sites) {
        std::vector<crm::Rec> rows;
        bool t = false;
        crm_query_site(main, domain, f, static_cast<size_t>(crm::kExportMax), rows, t);
        for (auto& r : rows) if (!r.corrupt) merged.push_back({r, domain});
    }
    std::stable_sort(merged.begin(), merged.end(), [](const auto& a, const auto& b) { return a.first.created_epoch > b.first.created_epoch; });
    if (merged.size() > static_cast<size_t>(crm::kExportMax)) merged.resize(crm::kExportMax);
    std::vector<std::string> keys;
    for (auto& m : merged) for (auto& [k, v] : m.first.values.items()) if (std::find(keys.begin(), keys.end(), k) == keys.end()) keys.push_back(k);
    std::string csv = "id,site,created_at,status,tags,form_id";
    for (const std::string& k : keys) csv += "," + csv_cell(k);
    csv += "\n";
    for (auto& [r, domain] : merged) {
        csv += csv_cell(r.id) + "," + csv_cell(domain) + "," + csv_cell(r.created_at) + "," + csv_cell(r.status) + "," + csv_cell(r.tags) + "," + csv_cell(r.form_id);
        for (const std::string& k : keys) {
            std::string cell;
            if (r.values.contains(k)) {
                if (r.values[k].is_string()) cell = r.values[k].get<std::string>();
                else for (auto& item : r.values[k]) cell += (cell.empty() ? "" : "; ") + item.get<std::string>();
            }
            csv += "," + csv_cell(cell);
        }
        csv += "\n";
    }
    std::string detail = "filters=";
    for (size_t i = 0; i < f.used.size(); ++i) detail += (i ? "," : "") + f.used[i];
    detail += " rows=" + std::to_string(merged.size());
    crm::audit(main, who.id_text(), who.role, "crm_export", sites.size() == 1 ? sites[0] : "*", "", "ok", who.ip, detail);
    crm_reply(sock, "200 OK", "text/csv; charset=utf-8", csv, "Content-Disposition: attachment; filename=\"crm.csv\"\r\n");
}

// ---- audit consultation ----

inline json crm_audit_row(crm::Stmt& s) {
    return json{{"id", s.col_i64(0)}, {"ts", s.col_text(1)}, {"actor", s.col_text(2)}, {"role", s.col_text(3)}, {"action", s.col_text(4)},
                {"site", s.col_text(5)}, {"target", s.col_text(6)}, {"outcome", s.col_text(7)}, {"detail", s.col_text(8)}};
}

template <class Storage>
void crm_audit_list(Storage& db, int sock, store::Handle main, const User& user, const CrmActor& who, bool admin, bool as_csv, const std::string& only_site) {
    CrmFilter f = crm_read_filter({"actor", "action", "outcome"});
    if (!f.valid) { api::error(sock, 400, f.error); return; }
    std::string sql = "SELECT id, ts, actor, role, action, site, target, outcome, detail FROM crm_audit WHERE 1=1";
    std::vector<std::string> texts;
    std::vector<long long> ints;
    std::vector<int> order;
    auto t = [&](const std::string& clause, const std::string& v) { sql += " AND " + clause; texts.push_back(v); order.push_back(0); };
    auto n = [&](const std::string& clause, long long v) { sql += " AND " + clause; ints.push_back(v); order.push_back(1); };
    std::string site = !only_site.empty() ? only_site : lowercase(api::query_param("site"));
    if (!admin) n("site IN (SELECT domain FROM user_sites WHERE user_id = ?)", user.id);
    if (!site.empty()) t("site = ?", site);
    if (!api::query_param("actor").empty()) t("actor = ?", api::query_param("actor"));
    if (!api::query_param("action").empty()) t("action = ?", api::query_param("action"));
    if (!api::query_param("outcome").empty()) t("outcome = ?", api::query_param("outcome"));
    if (f.from > 0) n("ts_epoch >= ?", f.from);
    if (f.to > 0) n("ts_epoch <= ?", f.to);
    int per = as_csv ? 10000 : f.per_page;
    sql += " ORDER BY id DESC LIMIT " + std::to_string(per + 1) + " OFFSET " + std::to_string(as_csv ? 0 : (f.page - 1) * f.per_page);
    crm::Stmt s(main, sql);
    if (!s) { api::error(sock, 500, "audit is not available"); return; }
    size_t ti = 0, ii = 0;
    int bind = 1;
    for (int kind : order) { if (kind == 0) s.text(bind++, texts[ti++]); else s.i64(bind++, ints[ii++]); }
    json rows = json::array();
    std::string csv = "id,ts,actor,role,action,site,target,outcome,detail\n";
    bool more = false;
    int count = 0;
    while (s.row()) {
        if (++count > per) { more = true; break; }
        json row = crm_audit_row(s);
        auto cell = [&](const char* k) { return csv_cell(row[k].get<std::string>()); };
        if (as_csv) csv += std::to_string(row["id"].get<long long>()) + "," + cell("ts") + "," + cell("actor") + "," + cell("role") + "," + cell("action") + "," + cell("site") + "," + cell("target") + "," + cell("outcome") + "," + cell("detail") + "\n";
        else rows.push_back(row);
    }
    crm::audit(main, who.id_text(), who.role, as_csv ? "crm_audit_export" : "crm_audit_view", site.empty() ? "*" : site, "", "ok", who.ip, "rows=" + std::to_string(std::min(count, per)));
    if (as_csv) crm_reply(sock, "200 OK", "text/csv; charset=utf-8", csv, "Content-Disposition: attachment; filename=\"crm-audit.csv\"\r\n");
    else crm_json(sock, "200 OK", json{{"entries", rows}, {"page", f.page}, {"per_page", per}, {"has_more", more}});
}

// ---- cleanup run by an idle runner ----

#include "esign_routes.h"

inline void crm_tick(store::Handle db) {
    if (!crm::active()) return;
    {
        crm::Stmt s(db, "DELETE FROM crm_recent WHERE expires_at < ?");
        if (s) { s.i64(1, api::now_epoch()); s.step(); }
    }
    std::vector<std::string> sites;
    {
        crm::Stmt s(db, "SELECT site_domain FROM crm_sites");
        if (s) while (s.row()) sites.push_back(s.col_text(0));
    }
    for (const std::string& domain : sites) {
        long long removed = crm::purge_expired(db, domain);
        if (removed > 0) crm::audit(db, "system", "system", "crm_retention", domain, "", "ok", "", "removed=" + std::to_string(removed));
    }
}

// The e-signature safety net runs on its own cadence: crm_tick is hourly (retention), which made a lost webhook cost up to an
// hour instead of ESIGN_RECONCILE_SECONDS. The tick is at most 30 s, and never longer than the reconcile interval itself.
inline void esign_tick(store::Handle db) {
    static long long last = 0;
    static const long long every = [] {
        const char* v = std::getenv("ESIGN_RECONCILE_SECONDS");
        long long n = v && *v ? std::atoll(v) : 600;
        if (n < 1) n = 600;
        return n < 30 ? n : 30LL;
    }();
    long long now = api::now_epoch();
    if (now - last < every) return;
    last = now;
    if (crm::active()) esign_reconcile(db);
}

// Called when a site is deleted: its CRM data and keys go with it, the audit entries stay.
inline void crm_erase_site_data(const std::string& domain, const std::string& actor, const std::string& role) {
    jobs::Db queue;
    if (!queue) return;
    crm::Stmt s(queue.db, "SELECT 1 FROM crm_sites WHERE site_domain = ?");
    if (!s) return;
    s.text(1, domain);
    if (!s.row()) return;
    crm::audit(queue.db, actor, role, "crm_site_erased", domain, "", "ok", "", "");
    crm::erase_site(queue.db, domain);
}

// ---- dispatcher ----

// Returns true when the request belonged to the CRM. `user` is already authenticated.
template <class Storage>
bool handle_crm_api(Storage& db, int sock, const std::string& method, const std::string& path, const json& payload, const User& user,
                    const std::string& client_ip) {
    bool site_route = path.rfind("/api/sites/", 0) == 0 && path.find("/crm") != std::string::npos;
    bool plain_route = path.rfind("/api/crm/", 0) == 0 || path.rfind("/api/admin/crm/", 0) == 0;
    if (!site_route && !plain_route) return false;
    if (!crm::active()) { crm_not_found(sock); return true; }
    bool admin = user_is_admin(db, user);
    CrmActor who{user.id, admin ? "admin" : "owner", client_ip};
    jobs::Db queue;
    if (!queue) { api::error(sock, 500, "crm is not available"); return true; }
    store::Handle main = queue.db;

    if (path.rfind("/api/admin/crm/", 0) == 0) {
        if (!admin) { crm_not_found(sock); return true; }
        if (path == "/api/admin/crm/audit/verify" && method == "GET") {
            long long checked = 0, broken = crm::audit_verify(main, &checked);
            crm::audit(main, who.id_text(), who.role, "crm_audit_verify", "*", "", broken == 0 ? "ok" : "failed", client_ip, "checked=" + std::to_string(checked));
            crm_json(sock, "200 OK", json{{"ok", broken == 0}, {"broken_id", broken}, {"checked", checked}});
            return true;
        }
        if (path == "/api/admin/crm/audit/export" && method == "GET") { crm_audit_list(db, sock, main, user, who, true, true, ""); return true; }
        if (path == "/api/admin/crm/rotate-master" && method == "POST") {
            int unreadable = 0;
            crm::audit(main, who.id_text(), who.role, "crm_rotate_master", "*", "", "ok", client_ip, "");
            int done = crm::rewrap_all(main, unreadable);
            crm_json(sock, "200 OK", json{{"rewrapped", done}, {"unreadable", unreadable}});
            return true;
        }
        static const std::string prefix = "/api/admin/crm/sites/", suffix = "/rotate-key";
        if (method == "POST" && path.rfind(prefix, 0) == 0 && path.size() > prefix.size() + suffix.size() &&
            path.compare(path.size() - suffix.size(), suffix.size(), suffix) == 0) {
            std::string domain = lowercase(path.substr(prefix.size(), path.size() - prefix.size() - suffix.size()));
            crm::SiteKeys keys;
            if (!api::valid_domain(domain) || !crm::load_site_keys(main, domain, keys)) { crm_not_found(sock); return true; }
            crm::audit(main, who.id_text(), who.role, "crm_rotate_key", domain, "", "ok", client_ip, "");
            std::string error;
            long long n = crm::rotate_site_key(main, domain, error);
            if (n < 0) {
                crm::audit(main, who.id_text(), who.role, "crm_rotate_key", domain, "", "failed", client_ip, error.substr(0, 80));
                api::error(sock, 500, error);
            } else {
                crm_json(sock, "200 OK", json{{"reencrypted", n}});
            }
            return true;
        }
        return false;
    }

    if (path == "/api/crm/templates" && method == "GET") {
        json out = json::array();
        json all = crm_templates();
        for (auto& [id, t] : all.items()) out.push_back(json{{"id", id}, {"name", t.value("name", "")}, {"description", t.value("description", "")}, {"fields", t["fields"]}});
        crm_json(sock, "200 OK", json{{"templates", out}});
        return true;
    }
    if (path == "/api/crm/sites" && method == "GET") {
        json rows = json::array();
        std::string sql = "SELECT c.site_domain, c.enabled, u.id, u.username FROM crm_sites c JOIN user_sites s ON s.domain = c.site_domain"
                          " JOIN users u ON u.id = s.user_id" + std::string(admin ? "" : " WHERE s.user_id = ?") + " ORDER BY c.site_domain";
        crm::Stmt s(main, sql);
        if (s) {
            if (!admin) s.i64(1, user.id);
            while (s.row()) {
                std::string domain = s.col_text(0);
                long long count = 0;
                count = crm::count_records(main, domain);
                rows.push_back(json{{"domain", domain}, {"enabled", s.col_i64(1) != 0}, {"owner_id", s.col_i64(2)}, {"owner", s.col_text(3)},
                                    {"forms", static_cast<int>(crm_site_forms(main, domain).size())}, {"records", count}});
            }
        }
        crm_json(sock, "200 OK", json{{"sites", rows}});
        return true;
    }
    if (path == "/api/crm/records" && method == "GET") {
        CrmFilter f = crm_read_filter();
        if (!f.valid) { api::error(sock, 400, f.error); return true; }
        crm_list_records(db, sock, main, user, who, crm_visible_sites(db, main, user, admin), f);
        return true;
    }
    if (path == "/api/crm/records.csv" && method == "GET") {
        CrmFilter f = crm_read_filter();
        if (!f.valid) { api::error(sock, 400, f.error); return true; }
        crm_export(db, sock, main, who, crm_visible_sites(db, main, user, admin), f);
        return true;
    }
    if (path == "/api/crm/audit" && method == "GET") { crm_audit_list(db, sock, main, user, who, admin, false, ""); return true; }
    if (!site_route) return false;

    // /api/sites/{domain}/crm[/...]
    size_t cut = path.find("/crm", 11);
    if (cut == std::string::npos) return false;
    std::string raw_domain = path.substr(11, cut - 11), rest = path.substr(cut + 4);
    if (!(rest.empty() || rest[0] == '/')) return false;
    std::string domain;
    if (!crm_site_access(db, sock, main, user, raw_domain, who, "crm_access", domain)) return true;
    long long owner = crm_owner_of(main, domain);
    if (owner == 0) { crm_not_found(sock); return true; }

    if (rest.empty()) {
        if (method == "GET") { crm_json(sock, "200 OK", crm_state_json(main, domain, owner)); return true; }
        if (method == "PUT") {
            if (!payload.is_object() || !payload.contains("enabled") || !payload["enabled"].is_boolean()) { api::error(sock, 400, "enabled is required"); return true; }
            bool enable = payload["enabled"].get<bool>();
            if (enable && !crm_plan_allows(main, owner)) {
                crm_json(sock, "403 Forbidden", json{{"error", "the CRM is not part of this plan"}, {"code", "plan_feature_unavailable"}});
                return true;
            }
            if (!crm_site_exists(db, domain)) { crm_not_found(sock); return true; }
            if (!crm::ensure_site(main, domain, enable)) { api::error(sock, 500, "could not prepare the CRM keys"); return true; }
            json cleaned;
            if (!crm_publish_state(sock, domain, enable, crm_site_forms(main, domain), cleaned)) return true;
            crm::audit(main, who.id_text(), who.role, enable ? "crm_enable" : "crm_disable", domain, "", "ok", client_ip, "");
            crm::Stmt u(main, "UPDATE crm_sites SET enabled = ?, updated_at = ? WHERE site_domain = ?");
            if (u) { u.i64(1, enable ? 1 : 0); u.text(2, api::now_string()); u.text(3, domain); u.step(); }
            crm_json(sock, "200 OK", crm_state_json(main, domain, owner));
            return true;
        }
        return false;
    }
    if (rest == "/forms" && method == "POST") {
        crm::SiteKeys keys;
        if (!crm::load_site_keys(main, domain, keys) || !keys.enabled) { crm_json(sock, "409 Conflict", json{{"error", "enable the CRM for this site first"}}); return true; }
        if (!crm_plan_allows(main, owner)) { crm_json(sock, "403 Forbidden", json{{"error", "the CRM is not part of this plan"}, {"code", "plan_feature_unavailable"}}); return true; }
        if (!payload.is_object()) { api::error(sock, 400, "invalid body"); return true; }
        json form = crm_form_from_template(payload.value("template", "contact"), payload.value("name", ""));
        if (form.is_null()) { crm_json(sock, "422 Unprocessable Entity", json{{"error", "template: unknown template"}}); return true; }
        crm_merge_form(form, payload);
        form["id"] = crm::random_id().substr(0, 16);
        form["version"] = 1;
        json forms = crm_site_forms(main, domain);
        forms.push_back(form);
        json cleaned;
        if (!crm_publish_state(sock, domain, true, forms, cleaned)) return true;
        crm::audit(main, who.id_text(), who.role, "crm_form_create", domain, form["id"], "ok", client_ip, "template=" + payload.value("template", "contact"));
        crm_store_forms(main, domain, cleaned["forms"]);
        crm_json(sock, "201 Created", json{{"form", cleaned["forms"].back()}});
        return true;
    }
    if (rest.rfind("/forms/", 0) == 0 && (method == "PUT" || method == "DELETE")) {
        std::string form_id = rest.substr(7);
        CrmForm current;
        if (!crm_load_form(main, form_id, current) || current.site != domain) { crm_not_found(sock); return true; }
        json forms = json::array();
        for (const json& f : crm_site_forms(main, domain)) {
            if (f.value("id", "") != form_id) { forms.push_back(f); continue; }
            if (method == "DELETE") continue;
            if (!payload.is_object()) { api::error(sock, 400, "invalid body"); return true; }
            json next = f;
            crm_merge_form(next, payload);
            next["version"] = f.value("version", 1) + 1;
            forms.push_back(next);
        }
        crm::SiteKeys keys;
        crm::load_site_keys(main, domain, keys);
        json cleaned;
        if (!crm_publish_state(sock, domain, keys.enabled, forms, cleaned)) return true;
        crm::audit(main, who.id_text(), who.role, method == "DELETE" ? "crm_form_delete" : "crm_form_update", domain, form_id, "ok", client_ip, "");
        crm_store_forms(main, domain, cleaned["forms"]);
        if (method == "DELETE") crm_json(sock, "200 OK", json{{"deleted", true}});
        else for (const json& f : cleaned["forms"]) if (f.value("id", "") == form_id) { crm_json(sock, "200 OK", json{{"form", f}}); break; }
        return true;
    }
    if (rest == "/records" && method == "GET") {
        CrmFilter f = crm_read_filter();
        if (!f.valid) { api::error(sock, 400, f.error); return true; }
        crm_list_records(db, sock, main, user, who, {domain}, f);
        return true;
    }
    if (rest == "/export.csv" && method == "GET") {
        CrmFilter f = crm_read_filter();
        if (!f.valid) { api::error(sock, 400, f.error); return true; }
        crm_export(db, sock, main, who, {domain}, f);
        return true;
    }
    if (rest == "/esign/document") { esign_document_route(sock, main, who, domain, method, payload); return true; }
    if (rest.rfind("/esign/automations", 0) == 0 && (rest.size() == 18 || rest[18] == '/')) { esign_automations_route(sock, main, who, domain, rest.substr(18), method, payload, client_ip); return true; }
    if (rest.rfind("/esign/templates", 0) == 0 && (rest.size() == 16 || rest[16] == '/')) { esign_templates_route(sock, main, who, domain, rest.substr(16), method, payload, client_ip); return true; }
    if (rest == "/esign/wiring" && method == "GET") { esign_wiring_route(sock, main, domain); return true; }
    if (rest == "/esign/reading" && (method == "GET" || method == "PUT")) { esign_reading_route(sock, main, who, domain, method, payload, client_ip); return true; }
    if (rest == "/esign/webhook" && method == "POST") { esign_register_webhook(sock, main, who, domain, payload, client_ip); return true; }
    if (rest == "/esign") {
        crm::SiteKeys keys;
        if (!crm::load_site_keys(main, domain, keys)) { crm_not_found(sock); return true; }
        if (method == "GET") { crm_json(sock, "200 OK", esign_config_json(main, keys, domain)); return true; }
        if (method == "PUT") { esign_put_config(sock, main, who, domain, payload); return true; }
        if (method == "DELETE") {
            json pages = esign::get_provider(main, domain).pages;
            bool had = esign::get_provider(main, domain).configured;
            esign::delete_provider(main, domain);
            crm::audit(main, who.id_text(), who.role, "esign_config", domain, "", "removed", client_ip, "");
            if (had && !esign_publish(main, keys, domain, pages)) { api::error(sock, 500, "removed, but the site could not be published"); return true; }
            crm_json(sock, "200 OK", esign_config_json(main, keys, domain));
            return true;
        }
        return false;
    }
    if (rest == "/audit" && method == "GET") { crm_audit_list(db, sock, main, user, who, admin, false, domain); return true; }
    if (rest == "/records/bulk-delete" && method == "POST") {
        if (!payload.is_object() || !payload.contains("ids") || !payload["ids"].is_array() || payload["ids"].empty() || payload["ids"].size() > static_cast<size_t>(crm::kBulkMax)) {
            api::error(sock, 400, "ids: between 1 and " + std::to_string(crm::kBulkMax));
            return true;
        }
        std::vector<std::string> ids;
        for (auto& v : payload["ids"]) {
            if (!v.is_string() || v.get<std::string>().size() != 32) { crm_not_found(sock); return true; }
            ids.push_back(v.get<std::string>());
        }
        crm_delete_records(db, sock, main, who, domain, ids, true);
        return true;
    }
    if (rest.rfind("/records/", 0) == 0) {
        std::string id = rest.substr(9);
        std::string tail;
        size_t slash = id.find('/');
        if (slash != std::string::npos) { tail = id.substr(slash); id = id.substr(0, slash); }
        if (id.size() != 32 || id.find_first_not_of("0123456789abcdef") != std::string::npos) { crm_not_found(sock); return true; }
        if (tail == "/esign") {
            if (method == "POST") { esign_create_request(sock, main, who, domain, id, payload); return true; }
            if (method == "GET") { crm_json(sock, "200 OK", json{{"requests", esign::list_requests(main, domain, id)}}); return true; }
            return false;
        }
        if (!tail.empty()) {
            std::string att_id = tail.rfind("/files/", 0) == 0 ? tail.substr(7) : "";
            if (method != "GET" || att_id.size() != 32 || att_id.find_first_not_of("0123456789abcdef") != std::string::npos) { crm_not_found(sock); return true; }
            crm_download_attachment(db, sock, main, who, domain, id, att_id);
            return true;
        }
        if (method == "GET") { crm_get_record(db, sock, main, who, domain, id); return true; }
        if (method == "PATCH" || method == "PUT") { crm_patch_record(db, sock, main, who, domain, id, payload); return true; }
        if (method == "DELETE") { crm_delete_records(db, sock, main, who, domain, {id}, false); return true; }
        return false;
    }
    if (rest == "/data" && method == "DELETE") {
        if (!payload.is_object() || payload.value("confirm", "") != domain) { api::error(sock, 400, "confirm must repeat the site domain"); return true; }
        crm::audit(main, who.id_text(), who.role, "crm_erase", domain, "", "ok", client_ip, "");
        crm::erase_site(main, domain);
        json cleaned;
        crm_publish_state(sock, domain, false, json::array(), cleaned);
        crm_json(sock, "200 OK", json{{"erased", true}});
        return true;
    }
    return false;
}
