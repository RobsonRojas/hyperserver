#pragma once
// CRM module core (openspec: add-crm-module): keys, encryption, per-site databases, the chained audit log and the
// record operations. No HTTP here; crm_routes.h (included by routes.h) holds the handlers.
//
//  - AES-256-GCM, fresh random nonce per value, AAD binds site, form, record, part and key generation.
//  - One random data key (DEK) per site, stored wrapped by CRM_MASTER_KEY (+ CRM_MASTER_KEY_PREVIOUS while rotating).
//  - One SQLite file per site, named from the SHA-256 of the validated domain; directory 0700, files 0600.
//  - Blind indexes (HMAC with a key derived from the DEK) for exact search on e-mail, phone and searchable fields.
//  - crm_audit: hash chain with no update or delete path; the entry of a change is written before the change.

#include <openssl/crypto.h>
#include <openssl/evp.h>
#include <openssl/hmac.h>
#include <openssl/rand.h>
#include <sqlite3.h>
#include <sys/stat.h>

#include <algorithm>
#include <cctype>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <filesystem>
#include <map>
#include <string>
#include <vector>

#include "api.h"

namespace crm {

using json = nlohmann::json;

constexpr size_t kMaxBody = 32 * 1024;
constexpr size_t kMaxPairs = 80;
constexpr int kBatch = 500;
constexpr int kBulkMax = 100;
constexpr int kPageDefault = 25;
constexpr int kPageMax = 100;
constexpr int kScanMax = 2000;
constexpr int kExportMax = 10000;
constexpr int kSiteBusyMs = 2000;
constexpr long long kRecentSeconds = 600;
constexpr long long kVersionGraceSeconds = 7 * 24 * 3600;

// ---------------------------------------------------------------- encoding

inline std::string hex_encode(const unsigned char* bytes, size_t n) {
    static const char* d = "0123456789abcdef";
    std::string out;
    out.reserve(n * 2);
    for (size_t i = 0; i < n; ++i) { out += d[bytes[i] >> 4]; out += d[bytes[i] & 0x0f]; }
    return out;
}

inline bool hex_decode(const std::string& in, unsigned char* out, size_t n) {
    if (in.size() != n * 2) return false;
    for (size_t i = 0; i < n; ++i) {
        if (!std::isxdigit(static_cast<unsigned char>(in[2 * i])) || !std::isxdigit(static_cast<unsigned char>(in[2 * i + 1]))) return false;
        out[i] = static_cast<unsigned char>(std::stoi(in.substr(2 * i, 2), nullptr, 16));
    }
    return true;
}

inline std::string sha256_hex(const std::string& data) {
    unsigned char md[EVP_MAX_MD_SIZE];
    unsigned int len = 0;
    EVP_Digest(data.data(), data.size(), md, &len, EVP_sha256(), nullptr);
    return hex_encode(md, len);
}

inline void hmac_raw(const unsigned char* key, size_t key_len, const std::string& msg, unsigned char out[32]) {
    unsigned int len = 0;
    HMAC(EVP_sha256(), key, static_cast<int>(key_len), reinterpret_cast<const unsigned char*>(msg.data()), msg.size(), out, &len);
}

inline std::string hmac_hex(const unsigned char* key, size_t key_len, const std::string& msg) {
    unsigned char mac[32];
    hmac_raw(key, key_len, msg, mac);
    return hex_encode(mac, 32);
}

inline bool random_bytes(unsigned char* out, int n) { return RAND_bytes(out, n) == 1; }

inline std::string random_id() {
    unsigned char b[16];
    if (!random_bytes(b, 16)) return "";
    return hex_encode(b, 16);
}

// ---------------------------------------------------------------- configuration and master key

inline std::string data_dir() {
    const char* v = std::getenv("CRM_DATA_DIR");
    return (v && *v) ? v : "crm_data";
}

inline long long daily_quota() {
    const char* v = std::getenv("CRM_DAILY_QUOTA");
    if (!v || !*v) return 500;
    char* end = nullptr;
    long long n = std::strtoll(v, &end, 10);
    return (end != v && *end == '\0' && n > 0) ? n : 500;
}

struct Master {
    bool ok = false;
    std::string error;
    unsigned char cur[32] = {0};
    int cur_ver = 1;
    bool has_prev = false;
    unsigned char prev[32] = {0};
    int prev_ver = 0;
};

inline int env_version(const char* name, int fallback) {
    const char* v = std::getenv(name);
    if (!v || !*v) return fallback;
    int n = std::atoi(v);
    return (n >= 1 && n <= 255) ? n : fallback;
}

inline Master load_master() {
    Master m;
    const char* cur = std::getenv("CRM_MASTER_KEY");
    if (!cur || !*cur) { m.error = "CRM_MASTER_KEY is not set"; return m; }
    if (!hex_decode(cur, m.cur, 32)) { m.error = "CRM_MASTER_KEY must be 64 hex characters (32 bytes)"; return m; }
    m.cur_ver = env_version("CRM_MASTER_KEY_VERSION", 1);
    const char* prev = std::getenv("CRM_MASTER_KEY_PREVIOUS");
    if (prev && *prev) {
        if (!hex_decode(prev, m.prev, 32)) { m.error = "CRM_MASTER_KEY_PREVIOUS must be 64 hex characters"; return m; }
        m.prev_ver = env_version("CRM_MASTER_KEY_PREVIOUS_VERSION", 0);
        m.has_prev = m.prev_ver != 0 && m.prev_ver != m.cur_ver;
    }
    m.ok = true;
    return m;
}

inline const Master& master() {
    static const Master m = load_master();
    return m;
}

// The CRM answers only while the switch is on and the master key is valid.
inline bool active() { return api::env_flag("CRM_ENABLED", true) && master().ok; }

inline const unsigned char* master_for(int version) {
    const Master& m = master();
    if (!m.ok) return nullptr;
    if (version == m.cur_ver) return m.cur;
    if (m.has_prev && version == m.prev_ver) return m.prev;
    return nullptr;
}

// ---------------------------------------------------------------- AEAD
// Blob: [1 byte format = 1][1 byte key generation][12 byte nonce][ciphertext][16 byte tag]

constexpr unsigned char kFormat = 1;
constexpr size_t kNonce = 12, kTag = 16, kHeader = 2 + kNonce;

inline bool aead_seal(const unsigned char* key, unsigned char gen, const std::string& aad, const std::string& plain, std::string& blob) {
    unsigned char nonce[kNonce];
    if (!random_bytes(nonce, static_cast<int>(kNonce))) return false;
    EVP_CIPHER_CTX* ctx = EVP_CIPHER_CTX_new();
    if (!ctx) return false;
    std::string out(1, static_cast<char>(kFormat));
    out += static_cast<char>(gen);
    out.append(reinterpret_cast<const char*>(nonce), kNonce);
    std::string ct(plain.size() + 16, '\0');
    int len = 0, total = 0;
    bool ok = EVP_EncryptInit_ex(ctx, EVP_aes_256_gcm(), nullptr, nullptr, nullptr) == 1 &&
              EVP_CIPHER_CTX_ctrl(ctx, EVP_CTRL_GCM_SET_IVLEN, static_cast<int>(kNonce), nullptr) == 1 &&
              EVP_EncryptInit_ex(ctx, nullptr, nullptr, key, nonce) == 1 &&
              EVP_EncryptUpdate(ctx, nullptr, &len, reinterpret_cast<const unsigned char*>(aad.data()), static_cast<int>(aad.size())) == 1;
    if (ok && !plain.empty()) {
        ok = EVP_EncryptUpdate(ctx, reinterpret_cast<unsigned char*>(&ct[0]), &len,
                               reinterpret_cast<const unsigned char*>(plain.data()), static_cast<int>(plain.size())) == 1;
        total = len;
    }
    unsigned char tag[kTag];
    if (ok) ok = EVP_EncryptFinal_ex(ctx, reinterpret_cast<unsigned char*>(&ct[0]) + total, &len) == 1;
    if (ok) ok = EVP_CIPHER_CTX_ctrl(ctx, EVP_CTRL_GCM_GET_TAG, static_cast<int>(kTag), tag) == 1;
    EVP_CIPHER_CTX_free(ctx);
    if (!ok) return false;
    out.append(ct.data(), plain.size());
    out.append(reinterpret_cast<const char*>(tag), kTag);
    blob = out;
    return true;
}

inline int blob_gen(const std::string& blob) {
    return (blob.size() >= kHeader + kTag && static_cast<unsigned char>(blob[0]) == kFormat) ? static_cast<unsigned char>(blob[1]) : -1;
}

inline bool aead_open(const unsigned char* key, const std::string& aad, const std::string& blob, std::string& plain) {
    if (blob_gen(blob) < 0) return false;
    size_t ct_len = blob.size() - kHeader - kTag;
    const unsigned char* nonce = reinterpret_cast<const unsigned char*>(blob.data()) + 2;
    const unsigned char* ct = nonce + kNonce;
    unsigned char tag[kTag];
    std::memcpy(tag, ct + ct_len, kTag);
    EVP_CIPHER_CTX* ctx = EVP_CIPHER_CTX_new();
    if (!ctx) return false;
    std::string out(ct_len, '\0');
    int len = 0, total = 0;
    bool ok = EVP_DecryptInit_ex(ctx, EVP_aes_256_gcm(), nullptr, nullptr, nullptr) == 1 &&
              EVP_CIPHER_CTX_ctrl(ctx, EVP_CTRL_GCM_SET_IVLEN, static_cast<int>(kNonce), nullptr) == 1 &&
              EVP_DecryptInit_ex(ctx, nullptr, nullptr, key, nonce) == 1 &&
              EVP_DecryptUpdate(ctx, nullptr, &len, reinterpret_cast<const unsigned char*>(aad.data()), static_cast<int>(aad.size())) == 1;
    if (ok && ct_len > 0) {
        ok = EVP_DecryptUpdate(ctx, reinterpret_cast<unsigned char*>(&out[0]), &len, ct, static_cast<int>(ct_len)) == 1;
        total = len;
    }
    if (ok) ok = EVP_CIPHER_CTX_ctrl(ctx, EVP_CTRL_GCM_SET_TAG, static_cast<int>(kTag), tag) == 1;
    if (ok) ok = EVP_DecryptFinal_ex(ctx, reinterpret_cast<unsigned char*>(&out[0]) + total, &len) == 1;
    EVP_CIPHER_CTX_free(ctx);
    if (!ok) return false;
    plain = out;
    return true;
}

// ---------------------------------------------------------------- statements

struct Stmt {
    sqlite3_stmt* st = nullptr;
    Stmt(sqlite3* db, const std::string& sql) { if (sqlite3_prepare_v2(db, sql.c_str(), -1, &st, nullptr) != SQLITE_OK) st = nullptr; }
    ~Stmt() { if (st) sqlite3_finalize(st); }
    Stmt(const Stmt&) = delete;
    Stmt& operator=(const Stmt&) = delete;
    explicit operator bool() const { return st != nullptr; }
    void text(int i, const std::string& v) { sqlite3_bind_text(st, i, v.c_str(), static_cast<int>(v.size()), SQLITE_TRANSIENT); }
    void blob(int i, const std::string& v) { sqlite3_bind_blob(st, i, v.data(), static_cast<int>(v.size()), SQLITE_TRANSIENT); }
    void i64(int i, long long v) { sqlite3_bind_int64(st, i, v); }
    int step() { return st ? sqlite3_step(st) : SQLITE_MISUSE; }
    std::string col_text(int c) {
        const unsigned char* t = sqlite3_column_text(st, c);
        return std::string(t ? reinterpret_cast<const char*>(t) : "");
    }
    std::string col_blob(int c) {
        const void* b = sqlite3_column_blob(st, c);
        int n = sqlite3_column_bytes(st, c);
        return b ? std::string(static_cast<const char*>(b), static_cast<size_t>(n)) : std::string();
    }
    long long col_i64(int c) { return sqlite3_column_int64(st, c); }
};

inline bool run(sqlite3* db, const std::string& sql) { return sqlite3_exec(db, sql.c_str(), nullptr, nullptr, nullptr) == SQLITE_OK; }

// ---------------------------------------------------------------- audit (main database, chained)

inline std::string audit_ip_hash(const std::string& ip) {
    if (ip.empty()) return "";
    const char* secret = std::getenv("DEPLOY_SECRET");
    std::string key = std::string("crm-audit-ip-v1|") + (secret ? secret : "");
    if (!secret || !*secret) key += hex_encode(master().cur, 32);
    return hmac_hex(reinterpret_cast<const unsigned char*>(key.data()), key.size(), ip).substr(0, 16);
}

inline std::string audit_row_hash(const std::string& prev, const std::string& actor, const std::string& role,
                                  const std::string& action, const std::string& site, const std::string& target,
                                  const std::string& outcome, const std::string& ip_hash, const std::string& detail,
                                  const std::string& ts) {
    const char sep = '\x1f';
    return sha256_hex(prev + sep + actor + sep + role + sep + action + sep + site + sep + target + sep + outcome + sep +
                      ip_hash + sep + detail + sep + ts);
}

// Appends one entry. Never carries a submitted value: callers pass identifiers, field names and counts only.
inline bool audit(sqlite3* db, const std::string& actor, const std::string& role, const std::string& action,
                  const std::string& site, const std::string& target, const std::string& outcome,
                  const std::string& ip = "", const std::string& detail = "") {
    if (!run(db, "BEGIN IMMEDIATE")) return false;
    std::string prev;
    {
        Stmt s(db, "SELECT hash FROM crm_audit ORDER BY id DESC LIMIT 1");
        if (s && s.step() == SQLITE_ROW) prev = s.col_text(0);
    }
    std::string ts = api::now_string();
    std::string ip_hash = audit_ip_hash(ip);
    std::string hash = audit_row_hash(prev, actor, role, action, site, target, outcome, ip_hash, detail, ts);
    Stmt ins(db, "INSERT INTO crm_audit (ts, ts_epoch, actor, role, action, site, target, outcome, ip_hash, detail, prev_hash, hash)"
                 " VALUES (?,?,?,?,?,?,?,?,?,?,?,?)");
    bool ok = static_cast<bool>(ins);
    if (ok) {
        ins.text(1, ts); ins.i64(2, api::now_epoch()); ins.text(3, actor); ins.text(4, role); ins.text(5, action);
        ins.text(6, site); ins.text(7, target); ins.text(8, outcome); ins.text(9, ip_hash); ins.text(10, detail);
        ins.text(11, prev); ins.text(12, hash);
        ok = ins.step() == SQLITE_DONE;
    }
    if (!run(db, ok ? "COMMIT" : "ROLLBACK")) ok = false;
    return ok;
}

// Id of the first entry whose link or hash is wrong; 0 when the whole chain verifies.
inline long long audit_verify(sqlite3* db, long long* checked = nullptr) {
    Stmt s(db, "SELECT id, ts, actor, role, action, site, target, outcome, ip_hash, detail, prev_hash, hash FROM crm_audit ORDER BY id");
    std::string prev;
    long long count = 0;
    if (!s) return -1;
    while (s.step() == SQLITE_ROW) {
        ++count;
        std::string expect = audit_row_hash(prev, s.col_text(2), s.col_text(3), s.col_text(4), s.col_text(5), s.col_text(6),
                                            s.col_text(7), s.col_text(8), s.col_text(9), s.col_text(1));
        if (s.col_text(10) != prev || s.col_text(11) != expect) { if (checked) *checked = count; return s.col_i64(0); }
        prev = s.col_text(11);
    }
    if (checked) *checked = count;
    return 0;
}

// ---------------------------------------------------------------- site keys (wrapped in crm_sites)

struct SiteKeys {
    bool ok = false;
    bool enabled = false;
    unsigned char cur[32] = {0};
    int cur_gen = 0;
    bool has_next = false;
    unsigned char next[32] = {0};
    int next_gen = 0;
    bool has_prev = false;
    unsigned char prev[32] = {0};
    int prev_gen = 0;
    unsigned char ikey[32] = {0};  // blind index key: independent of the data key, so rotations keep the indexes valid
    // New values are written with the next key once a rotation has started, so nothing is left behind.
    const unsigned char* write_key() const { return has_next ? next : cur; }
    int write_gen() const { return has_next ? next_gen : cur_gen; }
    const unsigned char* key_for(int gen) const {
        if (gen == cur_gen) return cur;
        if (has_next && gen == next_gen) return next;
        if (has_prev && gen == prev_gen) return prev;
        return nullptr;
    }
};

inline std::string dek_aad(const std::string& domain, int gen) { return "crm-dek|" + domain + "|" + std::to_string(gen); }

inline bool wrap_key(const std::string& domain, int gen, const unsigned char dek[32], std::string& blob) {
    const Master& m = master();
    if (!m.ok) return false;
    return aead_seal(m.cur, static_cast<unsigned char>(m.cur_ver), dek_aad(domain, gen), std::string(reinterpret_cast<const char*>(dek), 32), blob);
}

inline bool unwrap_key(const std::string& domain, int gen, const std::string& blob, unsigned char out[32]) {
    int version = blob_gen(blob);
    const unsigned char* mk = version < 0 ? nullptr : master_for(version);
    if (!mk) return false;
    std::string plain;
    if (!aead_open(mk, dek_aad(domain, gen), blob, plain) || plain.size() != 32) return false;
    std::memcpy(out, plain.data(), 32);
    return true;
}

inline int next_gen_of(int gen) { return gen % 255 + 1; }

inline bool load_site_keys(sqlite3* db, const std::string& domain, SiteKeys& k) {
    Stmt s(db, "SELECT enabled, wrapped_key, dek_gen, wrapped_next, next_gen, wrapped_prev, prev_gen, wrapped_index FROM crm_sites WHERE site_domain = ?");
    if (!s) return false;
    s.text(1, domain);
    if (s.step() != SQLITE_ROW) return false;
    k = SiteKeys();
    k.enabled = s.col_i64(0) != 0;
    k.cur_gen = static_cast<int>(s.col_i64(2));
    if (!unwrap_key(domain, k.cur_gen, s.col_blob(1), k.cur)) return false;
    if (!unwrap_key(domain, 0, s.col_blob(7), k.ikey)) return false;  // generation 0 is the index key
    std::string next = s.col_blob(3), prev = s.col_blob(5);
    if (!next.empty()) {
        k.next_gen = static_cast<int>(s.col_i64(4));
        k.has_next = unwrap_key(domain, k.next_gen, next, k.next);
        if (!k.has_next) return false;
    }
    if (!prev.empty()) {
        k.prev_gen = static_cast<int>(s.col_i64(6));
        k.has_prev = unwrap_key(domain, k.prev_gen, prev, k.prev);  // an unreadable old key only hides old values
    }
    k.ok = true;
    return true;
}

// Creates the site's row and random data key on first use. True when the row exists afterwards.
inline bool ensure_site(sqlite3* db, const std::string& domain, bool enabled) {
    {
        Stmt s(db, "SELECT 1 FROM crm_sites WHERE site_domain = ?");
        if (!s) return false;
        s.text(1, domain);
        if (s.step() == SQLITE_ROW) return true;
    }
    unsigned char dek[32], ikey[32];
    std::string wrapped, wrapped_index;
    if (!random_bytes(dek, 32) || !random_bytes(ikey, 32) || !wrap_key(domain, 1, dek, wrapped) ||
        !wrap_key(domain, 0, ikey, wrapped_index)) return false;
    Stmt ins(db, "INSERT OR IGNORE INTO crm_sites (site_domain, enabled, wrapped_key, dek_gen, wrapped_next, next_gen, wrapped_prev, prev_gen, wrapped_index, created_at, updated_at)"
                 " VALUES (?,?,?,?,x'',0,x'',0,?,?,?)");
    if (!ins) return false;
    std::string now = api::now_string();
    ins.text(1, domain); ins.i64(2, enabled ? 1 : 0); ins.blob(3, wrapped); ins.i64(4, 1); ins.blob(5, wrapped_index);
    ins.text(6, now); ins.text(7, now);
    bool ok = ins.step() == SQLITE_DONE;
    OPENSSL_cleanse(dek, sizeof(dek));
    OPENSSL_cleanse(ikey, sizeof(ikey));
    return ok;
}

// ---------------------------------------------------------------- per-site database

inline bool safe_domain(const std::string& d) {
    if (d.empty() || d.size() > 253 || d.find("..") != std::string::npos) return false;
    for (char c : d) if (!(std::islower(static_cast<unsigned char>(c)) || std::isdigit(static_cast<unsigned char>(c)) || c == '.' || c == '-')) return false;
    return d.front() != '.' && d.front() != '-';
}

inline std::string site_file(const std::string& domain) {
    return data_dir() + "/" + sha256_hex("crm-site|" + domain).substr(0, 32) + ".sqlite";
}

inline bool ensure_data_dir() {
    std::error_code ec;
    std::filesystem::create_directories(data_dir(), ec);
    if (ec) return false;
    chmod(data_dir().c_str(), 0700);
    return true;
}

struct SiteDb {
    sqlite3* db = nullptr;
    SiteDb() = default;
    SiteDb(const SiteDb&) = delete;
    SiteDb& operator=(const SiteDb&) = delete;
    SiteDb(SiteDb&& o) noexcept : db(o.db) { o.db = nullptr; }
    ~SiteDb() { if (db) sqlite3_close(db); }
    explicit operator bool() const { return db != nullptr; }
};

inline SiteDb open_site(const std::string& domain, bool create) {
    SiteDb out;
    if (!safe_domain(domain) || !ensure_data_dir()) return out;
    std::string file = site_file(domain);
    if (!create && !std::filesystem::exists(file)) return out;
    mode_t old = umask(077);
    sqlite3* db = nullptr;
    int rc = sqlite3_open_v2(file.c_str(), &db, SQLITE_OPEN_READWRITE | (create ? SQLITE_OPEN_CREATE : 0), nullptr);
    umask(old);
    if (rc != SQLITE_OK) { if (db) sqlite3_close(db); return out; }
    chmod(file.c_str(), 0600);
    sqlite3_busy_timeout(db, kSiteBusyMs);
    run(db, "PRAGMA journal_mode=WAL");
    run(db, "PRAGMA synchronous=NORMAL");
    run(db, "PRAGMA secure_delete=ON");
    run(db,
        "CREATE TABLE IF NOT EXISTS records (id TEXT PRIMARY KEY, form_id TEXT NOT NULL, form_version INTEGER NOT NULL,"
        " created_at TEXT NOT NULL, created_epoch INTEGER NOT NULL, expires_at INTEGER NOT NULL,"
        " status TEXT NOT NULL DEFAULT 'new', tags TEXT NOT NULL DEFAULT '', revision INTEGER NOT NULL DEFAULT 1,"
        " data BLOB NOT NULL, notes BLOB NOT NULL, meta BLOB NOT NULL);"
        "CREATE INDEX IF NOT EXISTS idx_rec_created ON records (created_epoch);"
        "CREATE INDEX IF NOT EXISTS idx_rec_status ON records (status, created_epoch);"
        "CREATE INDEX IF NOT EXISTS idx_rec_form ON records (form_id, created_epoch);"
        "CREATE INDEX IF NOT EXISTS idx_rec_expiry ON records (expires_at);"
        "CREATE TABLE IF NOT EXISTS rec_index (record_id TEXT NOT NULL, field TEXT NOT NULL, h TEXT NOT NULL);"
        "CREATE INDEX IF NOT EXISTS idx_rec_index ON rec_index (field, h);"
        "CREATE INDEX IF NOT EXISTS idx_rec_index_rec ON rec_index (record_id);");
    out.db = db;
    return out;
}

// ---------------------------------------------------------------- record encryption and indexes

inline std::string record_aad(const std::string& domain, const std::string& form_id, const std::string& rec_id,
                              const std::string& part, int gen) {
    return "crm1|" + domain + "|" + form_id + "|" + rec_id + "|" + part + "|" + std::to_string(gen);
}

inline bool seal_part(const SiteKeys& k, const std::string& domain, const std::string& form_id, const std::string& rec_id,
                      const std::string& part, const std::string& plain, std::string& blob) {
    return aead_seal(k.write_key(), static_cast<unsigned char>(k.write_gen()),
                     record_aad(domain, form_id, rec_id, part, k.write_gen()), plain, blob);
}

inline bool open_part(const SiteKeys& k, const std::string& domain, const std::string& form_id, const std::string& rec_id,
                      const std::string& part, const std::string& blob, std::string& plain) {
    int gen = blob_gen(blob);
    const unsigned char* key = gen < 0 ? nullptr : k.key_for(gen);
    return key && aead_open(key, record_aad(domain, form_id, rec_id, part, gen), blob, plain);
}

inline std::string normalize_for_index(const std::string& type, std::string v) {
    if (type == "phone") {
        std::string d;
        for (char c : v) if (std::isdigit(static_cast<unsigned char>(c))) d += c;
        return d;
    }
    size_t a = v.find_first_not_of(" \t\r\n"), b = v.find_last_not_of(" \t\r\n");
    v = a == std::string::npos ? "" : v.substr(a, b - a + 1);
    for (char& c : v) c = static_cast<char>(std::tolower(static_cast<unsigned char>(c)));
    return v;
}

inline std::string blind_index(const SiteKeys& k, const std::string& field, const std::string& normalized) {
    unsigned char bkey[32];
    hmac_raw(k.ikey, 32, "crm-blind-v1", bkey);
    std::string h = hmac_hex(bkey, 32, field + std::string(1, '\0') + normalized).substr(0, 32);
    OPENSSL_cleanse(bkey, sizeof(bkey));
    return h;
}

struct Rec {
    std::string id, form_id, created_at, status, tags, notes;
    int form_version = 0, revision = 0;
    long long created_epoch = 0, expires_at = 0;
    json values = json::object();
    json consent = json::object();
    json meta = json::object();
    bool corrupt = false;
};

inline std::string pack_values(const json& values, const json& consent) { return json{{"v", values}, {"c", consent}}.dump(); }

inline bool decode_rec(Stmt& s, const SiteKeys& k, const std::string& domain, Rec& r, bool decrypt) {
    r = Rec();
    r.id = s.col_text(0); r.form_id = s.col_text(1); r.form_version = static_cast<int>(s.col_i64(2));
    r.created_at = s.col_text(3); r.created_epoch = s.col_i64(4); r.expires_at = s.col_i64(5);
    r.status = s.col_text(6); r.tags = s.col_text(7); r.revision = static_cast<int>(s.col_i64(8));
    if (!decrypt) return true;
    std::string plain;
    if (!open_part(k, domain, r.form_id, r.id, "data", s.col_blob(9), plain)) { r.corrupt = true; return false; }
    try {
        json parsed = json::parse(plain);
        r.values = parsed.value("v", json::object());
        r.consent = parsed.value("c", json::object());
    } catch (...) { r.corrupt = true; return false; }
    std::string notes_blob = s.col_blob(10), meta_blob = s.col_blob(11);
    if (!notes_blob.empty()) {
        if (!open_part(k, domain, r.form_id, r.id, "notes", notes_blob, r.notes)) { r.corrupt = true; return false; }
    }
    if (!meta_blob.empty()) {
        std::string m;
        if (!open_part(k, domain, r.form_id, r.id, "meta", meta_blob, m)) { r.corrupt = true; return false; }
        try { r.meta = json::parse(m); } catch (...) { r.corrupt = true; return false; }
    }
    return true;
}

constexpr const char* kRecCols = "id, form_id, form_version, created_at, created_epoch, expires_at, status, tags, revision, data, notes, meta";

inline bool read_record(sqlite3* sdb, const SiteKeys& k, const std::string& domain, const std::string& id, Rec& r, bool& found, bool decrypt = true) {
    found = false;
    Stmt s(sdb, std::string("SELECT ") + kRecCols + " FROM records WHERE id = ?");
    if (!s) return false;
    s.text(1, id);
    if (s.step() != SQLITE_ROW) return false;
    found = true;
    return decode_rec(s, k, domain, r, decrypt);
}

// Writes one record and its blind indexes in one transaction. `rc` carries the SQLite code of a failure.
inline bool insert_record(sqlite3* sdb, const SiteKeys& k, const std::string& domain, const std::string& form_id, int form_version,
                          const json& values, const json& consent, const json& meta,
                          const std::vector<std::pair<std::string, std::string>>& index_pairs, int retention_days,
                          std::string& id_out, int& rc) {
    id_out = random_id();
    if (id_out.empty()) { rc = SQLITE_ERROR; return false; }
    std::string data, notes, meta_blob;
    if (!seal_part(k, domain, form_id, id_out, "data", pack_values(values, consent), data) ||
        !seal_part(k, domain, form_id, id_out, "meta", meta.dump(), meta_blob) ||
        !seal_part(k, domain, form_id, id_out, "notes", "", notes)) { rc = SQLITE_ERROR; return false; }
    rc = sqlite3_exec(sdb, "BEGIN IMMEDIATE", nullptr, nullptr, nullptr);
    if (rc != SQLITE_OK) return false;
    long long now = api::now_epoch();
    bool ok = true;
    {
        Stmt ins(sdb, std::string("INSERT INTO records (") + kRecCols + ") VALUES (?,?,?,?,?,?,'new','',1,?,?,?)");
        if (!ins) ok = false;
        else {
            ins.text(1, id_out); ins.text(2, form_id); ins.i64(3, form_version); ins.text(4, api::now_string()); ins.i64(5, now);
            ins.i64(6, now + static_cast<long long>(retention_days) * 86400); ins.blob(7, data); ins.blob(8, notes); ins.blob(9, meta_blob);
            rc = ins.step();
            ok = rc == SQLITE_DONE;
        }
    }
    for (size_t i = 0; ok && i < index_pairs.size(); ++i) {
        Stmt ix(sdb, "INSERT INTO rec_index (record_id, field, h) VALUES (?,?,?)");
        if (!ix) { ok = false; break; }
        ix.text(1, id_out); ix.text(2, index_pairs[i].first); ix.text(3, index_pairs[i].second);
        rc = ix.step();
        ok = rc == SQLITE_DONE;
    }
    if (ok) { rc = sqlite3_exec(sdb, "COMMIT", nullptr, nullptr, nullptr); ok = rc == SQLITE_OK; }
    if (!ok) sqlite3_exec(sdb, "ROLLBACK", nullptr, nullptr, nullptr);
    return ok;
}

inline int delete_ids(sqlite3* sdb, const std::vector<std::string>& ids) {
    if (!run(sdb, "BEGIN IMMEDIATE")) return -1;
    int removed = 0;
    for (const std::string& id : ids) {
        Stmt a(sdb, "DELETE FROM rec_index WHERE record_id = ?");
        Stmt b(sdb, "DELETE FROM records WHERE id = ?");
        if (!a || !b) { run(sdb, "ROLLBACK"); return -1; }
        a.text(1, id); a.step();
        b.text(1, id); b.step();
        removed += sqlite3_changes(sdb);
    }
    run(sdb, "COMMIT");
    return removed;
}

inline long long purge_expired(sqlite3* sdb) {
    std::vector<std::string> ids;
    {
        Stmt s(sdb, "SELECT id FROM records WHERE expires_at < ? LIMIT 1000");
        if (!s) return 0;
        s.i64(1, api::now_epoch());
        while (s.step() == SQLITE_ROW) ids.push_back(s.col_text(0));
    }
    return ids.empty() ? 0 : std::max(0, delete_ids(sdb, ids));
}

inline long long count_records(sqlite3* sdb, long long since_epoch = 0) {
    Stmt s(sdb, "SELECT COUNT(*) FROM records WHERE created_epoch >= ?");
    if (!s) return 0;
    s.i64(1, since_epoch);
    return s.step() == SQLITE_ROW ? s.col_i64(0) : 0;
}

// Re-encrypts every record of a site under the next data key, in batches; resumable. Returns the number of
// records processed, or -1 when something could not be decrypted (nothing is promoted then).
inline long long rotate_site_key(sqlite3* main_db, const std::string& domain, std::string& error) {
    SiteKeys k;
    if (!load_site_keys(main_db, domain, k)) { error = "site keys are not readable"; return -1; }
    if (!k.has_next) {
        unsigned char nk[32];
        std::string wrapped;
        int gen = next_gen_of(k.cur_gen);
        if (!random_bytes(nk, 32) || !wrap_key(domain, gen, nk, wrapped)) { error = "could not create the next key"; return -1; }
        Stmt u(main_db, "UPDATE crm_sites SET wrapped_next = ?, next_gen = ?, updated_at = ? WHERE site_domain = ? AND wrapped_next = x''");
        if (!u) { error = "database error"; return -1; }
        u.blob(1, wrapped); u.i64(2, gen); u.text(3, api::now_string()); u.text(4, domain);
        u.step();
        if (!load_site_keys(main_db, domain, k) || !k.has_next) { error = "could not start the rotation"; return -1; }
    }
    SiteDb sdb = open_site(domain, false);
    long long processed = 0;
    if (sdb) {
        for (;;) {
            std::vector<std::string> ids;
            {
                char want[8];
                std::snprintf(want, sizeof(want), "%02X", k.next_gen);
                Stmt s(sdb.db, "SELECT id FROM records WHERE hex(substr(data, 2, 1)) <> ? LIMIT ?");
                if (!s) { error = "database error"; return -1; }
                s.text(1, want); s.i64(2, kBatch);
                while (s.step() == SQLITE_ROW) ids.push_back(s.col_text(0));
            }
            if (ids.empty()) break;
            if (!run(sdb.db, "BEGIN IMMEDIATE")) { error = "site database is busy"; return -1; }
            for (const std::string& id : ids) {
                Stmt s(sdb.db, std::string("SELECT ") + kRecCols + " FROM records WHERE id = ?");
                s.text(1, id);
                if (s.step() != SQLITE_ROW) continue;
                Rec r;
                if (!decode_rec(s, k, domain, r, true)) { run(sdb.db, "ROLLBACK"); error = "a record could not be decrypted: " + id; return -1; }
                std::string data, notes, meta;
                if (!seal_part(k, domain, r.form_id, r.id, "data", pack_values(r.values, r.consent), data) ||
                    !seal_part(k, domain, r.form_id, r.id, "notes", r.notes, notes) ||
                    !seal_part(k, domain, r.form_id, r.id, "meta", r.meta.dump(), meta)) { run(sdb.db, "ROLLBACK"); error = "encryption failed"; return -1; }
                Stmt u(sdb.db, "UPDATE records SET data = ?, notes = ?, meta = ? WHERE id = ?");
                u.blob(1, data); u.blob(2, notes); u.blob(3, meta); u.text(4, id);
                u.step();
                ++processed;
            }
            run(sdb.db, "COMMIT");
        }
    }
    // Promote: the old current key stays as `prev` for values written by a worker that had loaded the old key.
    std::string old_wrapped, next_wrapped;
    {
        Stmt s(main_db, "SELECT wrapped_key, wrapped_next FROM crm_sites WHERE site_domain = ?");
        if (!s) { error = "database error"; return -1; }
        s.text(1, domain);
        if (s.step() != SQLITE_ROW) { error = "site not found"; return -1; }
        old_wrapped = s.col_blob(0); next_wrapped = s.col_blob(1);
    }
    Stmt u(main_db, "UPDATE crm_sites SET wrapped_prev = ?, prev_gen = dek_gen, wrapped_key = ?, dek_gen = next_gen,"
                    " wrapped_next = x'', next_gen = 0, updated_at = ? WHERE site_domain = ? AND wrapped_next <> x''");
    if (!u) { error = "database error"; return -1; }
    u.blob(1, old_wrapped); u.blob(2, next_wrapped); u.text(3, api::now_string()); u.text(4, domain);
    if (u.step() != SQLITE_DONE) { error = "could not promote the new key"; return -1; }
    return processed;
}

// Re-wraps every site's data key under the current master key. Returns rewrapped; `unreadable` counts rows whose
// master key version is not available.
inline int rewrap_all(sqlite3* main_db, int& unreadable) {
    unreadable = 0;
    struct Row { std::string domain, wrapped, next, prev, index; int gen, next_gen, prev_gen; };
    std::vector<Row> rows;
    {
        Stmt s(main_db, "SELECT site_domain, wrapped_key, dek_gen, wrapped_next, next_gen, wrapped_prev, prev_gen, wrapped_index FROM crm_sites");
        if (!s) return 0;
        while (s.step() == SQLITE_ROW)
            rows.push_back({s.col_text(0), s.col_blob(1), s.col_blob(3), s.col_blob(5), s.col_blob(7), static_cast<int>(s.col_i64(2)),
                            static_cast<int>(s.col_i64(4)), static_cast<int>(s.col_i64(6))});
    }
    int done = 0;
    for (const Row& r : rows) {
        auto rewrap = [&](const std::string& blob, int gen, std::string& out) {
            if (blob.empty()) { out.clear(); return true; }
            unsigned char dek[32];
            if (!unwrap_key(r.domain, gen, blob, dek)) return false;
            bool ok = wrap_key(r.domain, gen, dek, out);
            OPENSSL_cleanse(dek, sizeof(dek));
            return ok;
        };
        std::string a, b, c, d;
        if (!rewrap(r.wrapped, r.gen, a) || !rewrap(r.next, r.next_gen, b) || !rewrap(r.prev, r.prev_gen, c) ||
            !rewrap(r.index, 0, d)) { ++unreadable; continue; }
        Stmt u(main_db, "UPDATE crm_sites SET wrapped_key = ?, wrapped_next = ?, wrapped_prev = ?, wrapped_index = ?, updated_at = ? WHERE site_domain = ?");
        if (!u) continue;
        u.blob(1, a); u.blob(2, b); u.blob(3, c); u.blob(4, d); u.text(5, api::now_string()); u.text(6, r.domain);
        if (u.step() == SQLITE_DONE) ++done;
    }
    return done;
}

// Deletes the site's database files and its wrapped keys: copies that remain can no longer be decrypted.
inline bool erase_site(sqlite3* main_db, const std::string& domain) {
    std::string file = site_file(domain);
    std::error_code ec;
    for (const char* suffix : {"", "-wal", "-shm"}) std::filesystem::remove(file + suffix, ec);
    Stmt a(main_db, "DELETE FROM crm_sites WHERE site_domain = ?");
    Stmt b(main_db, "DELETE FROM crm_forms WHERE site_domain = ?");
    if (!a || !b) return false;
    a.text(1, domain); a.step();
    b.text(1, domain); b.step();
    return true;
}

}  // namespace crm
