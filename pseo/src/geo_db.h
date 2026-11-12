// pseo_geo.db: schema, idempotent upserts and CSV/TSV ingestion (openspec: add-pseo-wasm-platform, section 1).
#pragma once
#include <sqlite3.h>

#include <cstdint>
#include <fstream>
#include <functional>
#include <map>
#include <optional>
#include <stdexcept>
#include <string>
#include <vector>

#include "slug.h"

namespace pseo {

inline const char* kSchemaSql = R"SQL(
CREATE TABLE IF NOT EXISTS countries (
  id INTEGER PRIMARY KEY,
  iso_code TEXT NOT NULL UNIQUE,
  name TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS states (
  id INTEGER PRIMARY KEY,
  country_id INTEGER NOT NULL REFERENCES countries(id),
  code TEXT NOT NULL,
  name TEXT NOT NULL,
  UNIQUE(country_id, code));
CREATE TABLE IF NOT EXISTS cities (
  id INTEGER PRIMARY KEY,
  state_id INTEGER NOT NULL REFERENCES states(id),
  ibge_code TEXT NOT NULL UNIQUE,   -- IBGE code for BR, "gn<geonameid>" elsewhere
  name TEXT NOT NULL,
  slug TEXT NOT NULL,
  population INTEGER NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS neighborhoods (
  id INTEGER PRIMARY KEY,
  city_id INTEGER NOT NULL REFERENCES cities(id),
  name TEXT NOT NULL,
  slug TEXT NOT NULL);
CREATE UNIQUE INDEX IF NOT EXISTS idx_cities_slug ON cities(state_id, slug);
CREATE UNIQUE INDEX IF NOT EXISTS idx_neighborhoods_city ON neighborhoods(city_id, slug);
)SQL";

class Stmt {
public:
    Stmt(sqlite3* db, const char* sql) {
        if (sqlite3_prepare_v2(db, sql, -1, &s_, nullptr) != SQLITE_OK)
            throw std::runtime_error(std::string("sql prepare: ") + sqlite3_errmsg(db));
    }
    ~Stmt() { sqlite3_finalize(s_); }
    Stmt(const Stmt&) = delete;
    Stmt& operator=(const Stmt&) = delete;
    Stmt& text(int i, const std::string& v) { sqlite3_bind_text(s_, i, v.c_str(), -1, SQLITE_TRANSIENT); return *this; }
    Stmt& num(int i, int64_t v) { sqlite3_bind_int64(s_, i, v); return *this; }
    bool step() { int rc = sqlite3_step(s_); if (rc == SQLITE_ROW) return true; if (rc == SQLITE_DONE) return false;
                  throw std::runtime_error("sql step: rc=" + std::to_string(rc)); }
    int64_t i64(int c) { return sqlite3_column_int64(s_, c); }
    std::string str(int c) { auto p = sqlite3_column_text(s_, c); return p ? reinterpret_cast<const char*>(p) : ""; }
    bool is_null(int c) { return sqlite3_column_type(s_, c) == SQLITE_NULL; }
    sqlite3_stmt* raw() { return s_; }
private:
    sqlite3_stmt* s_ = nullptr;
};

struct IngestStats { size_t read = 0, inserted = 0, updated = 0, skipped = 0; };

class GeoDb {
public:
    explicit GeoDb(const std::string& path) {
        if (sqlite3_open(path.c_str(), &db_) != SQLITE_OK) throw std::runtime_error("cannot open " + path);
        exec("PRAGMA journal_mode=WAL;");
        exec("PRAGMA foreign_keys=ON;");
        exec("PRAGMA busy_timeout=5000;");
        exec(kSchemaSql);
    }
    ~GeoDb() { sqlite3_close(db_); }
    GeoDb(const GeoDb&) = delete;
    GeoDb& operator=(const GeoDb&) = delete;

    sqlite3* raw() { return db_; }
    void exec(const char* sql) {
        char* err = nullptr;
        if (sqlite3_exec(db_, sql, nullptr, nullptr, &err) != SQLITE_OK) {
            std::string m = err ? err : "?"; sqlite3_free(err); throw std::runtime_error("sql: " + m);
        }
    }
    std::string journal_mode() { Stmt s(db_, "PRAGMA journal_mode"); s.step(); return s.str(0); }

    int64_t upsert_country(const std::string& iso, const std::string& name) {
        Stmt(db_, "INSERT INTO countries(iso_code,name) VALUES(?,?) ON CONFLICT(iso_code) DO UPDATE SET name=excluded.name")
            .text(1, iso).text(2, name).step();
        Stmt q(db_, "SELECT id FROM countries WHERE iso_code=?"); q.text(1, iso); q.step(); return q.i64(0);
    }
    int64_t upsert_state(int64_t country_id, const std::string& code, const std::string& name) {
        Stmt(db_, "INSERT INTO states(country_id,code,name) VALUES(?,?,?) ON CONFLICT(country_id,code) DO UPDATE SET name=excluded.name")
            .num(1, country_id).text(2, code).text(3, name).step();
        Stmt q(db_, "SELECT id FROM states WHERE country_id=? AND code=?"); q.num(1, country_id).text(2, code); q.step(); return q.i64(0);
    }
    // Returns true when a new row was inserted. The slug of an existing city never changes, so URLs stay stable.
    bool upsert_city(int64_t state_id, const std::string& code, const std::string& name, int64_t population) {
        Stmt find(db_, "SELECT id FROM cities WHERE ibge_code=?");
        find.text(1, code);
        if (find.step()) {
            Stmt(db_, "UPDATE cities SET name=?, population=?, state_id=? WHERE id=?")
                .text(1, name).num(2, population).num(3, state_id).num(4, find.i64(0)).step();
            return false;
        }
        std::string base = slugify(name);
        if (base.empty()) base = "local";
        std::string slug = base;
        Stmt taken(db_, "SELECT 1 FROM cities WHERE state_id=? AND slug=?");
        taken.num(1, state_id).text(2, slug);
        if (taken.step()) slug = base + "-" + slugify(code);  // deterministic disambiguation
        Stmt(db_, "INSERT INTO cities(state_id,ibge_code,name,slug,population) VALUES(?,?,?,?,?)")
            .num(1, state_id).text(2, code).text(3, name).text(4, slug).num(5, population).step();
        return true;
    }
    bool upsert_neighborhood(int64_t city_id, const std::string& name) {
        std::string slug = slugify(name);
        if (slug.empty()) return false;
        Stmt find(db_, "SELECT id FROM neighborhoods WHERE city_id=? AND slug=?");
        find.num(1, city_id).text(2, slug);
        bool existed = find.step();
        Stmt(db_, "INSERT INTO neighborhoods(city_id,name,slug) VALUES(?,?,?) ON CONFLICT(city_id,slug) DO UPDATE SET name=excluded.name")
            .num(1, city_id).text(2, name).text(3, slug).step();
        return !existed;
    }
    std::optional<int64_t> find_city(const std::string& country_iso, const std::string& state_code, const std::string& city_slug) {
        Stmt q(db_, "SELECT c.id FROM cities c JOIN states s ON s.id=c.state_id JOIN countries k ON k.id=s.country_id "
                    "WHERE k.iso_code=? AND s.code=? AND c.slug=?");
        q.text(1, country_iso).text(2, state_code).text(3, city_slug);
        if (q.step()) return q.i64(0);
        return std::nullopt;
    }
    std::optional<int64_t> find_city_by_code(const std::string& code) {
        Stmt q(db_, "SELECT id FROM cities WHERE ibge_code=?"); q.text(1, code);
        if (q.step()) return q.i64(0);
        return std::nullopt;
    }

private:
    sqlite3* db_ = nullptr;
};

// Transaction scope: commit on success, roll back if an exception leaves the scope.
class Tx {
public:
    explicit Tx(GeoDb& d) : d_(d) { d_.exec("BEGIN IMMEDIATE"); }
    void commit() { d_.exec("COMMIT"); done_ = true; }
    ~Tx() { if (!done_) sqlite3_exec(d_.raw(), "ROLLBACK", nullptr, nullptr, nullptr); }
private:
    GeoDb& d_; bool done_ = false;
};

inline std::vector<std::string> split_line(const std::string& line, char delim) {
    std::vector<std::string> out; std::string cur; bool q = false;
    for (size_t i = 0; i < line.size(); ++i) {
        char c = line[i];
        if (q) { if (c == '"') { if (i + 1 < line.size() && line[i + 1] == '"') { cur += '"'; ++i; } else q = false; } else cur += c; }
        else if (c == '"' && delim != '\t') q = true;
        else if (c == delim) { out.push_back(cur); cur.clear(); }
        else if (c != '\r') cur += c;
    }
    out.push_back(cur);
    return out;
}

inline void for_each_row(const std::string& path, char delim, bool skip_header,
                         const std::function<void(const std::vector<std::string>&)>& fn) {
    std::ifstream in(path);
    if (!in) throw std::runtime_error("cannot read " + path);
    std::string line; bool first = true;
    while (std::getline(in, line)) {
        if (first) { first = false; if (skip_header) continue; }
        if (line.empty()) continue;
        fn(split_line(line, delim));
    }
}

inline int64_t to_int(const std::string& s) { try { return s.empty() ? 0 : std::stoll(s); } catch (...) { return 0; } }

// IBGE municipalities: CSV "codigo_ibge;nome;uf;populacao" (header row; ';' or ',' delimiter; population optional).
// UF names come from the fixed table below, so no extra file is needed.
inline const std::map<std::string, std::string>& br_states() {
    static const std::map<std::string, std::string> m = {
        {"AC","Acre"},{"AL","Alagoas"},{"AP","Amapá"},{"AM","Amazonas"},{"BA","Bahia"},{"CE","Ceará"},
        {"DF","Distrito Federal"},{"ES","Espírito Santo"},{"GO","Goiás"},{"MA","Maranhão"},{"MT","Mato Grosso"},
        {"MS","Mato Grosso do Sul"},{"MG","Minas Gerais"},{"PA","Pará"},{"PB","Paraíba"},{"PR","Paraná"},
        {"PE","Pernambuco"},{"PI","Piauí"},{"RJ","Rio de Janeiro"},{"RN","Rio Grande do Norte"},
        {"RS","Rio Grande do Sul"},{"RO","Rondônia"},{"RR","Roraima"},{"SC","Santa Catarina"},
        {"SP","São Paulo"},{"SE","Sergipe"},{"TO","Tocantins"}};
    return m;
}

inline IngestStats ingest_ibge(GeoDb& db, const std::string& path) {
    IngestStats st;
    Tx tx(db);
    int64_t br = db.upsert_country("BR", "Brasil");
    std::map<std::string, int64_t> states;
    std::string first_line; { std::ifstream f(path); std::getline(f, first_line); }
    char delim = first_line.find(';') != std::string::npos ? ';' : ',';
    for_each_row(path, delim, true, [&](const std::vector<std::string>& r) {
        ++st.read;
        if (r.size() < 3 || r[0].empty() || r[1].empty()) { ++st.skipped; return; }
        std::string uf = r[2];
        auto it = br_states().find(uf);
        if (it == br_states().end()) { ++st.skipped; return; }
        if (!states.count(uf)) states[uf] = db.upsert_state(br, uf, it->second);
        (db.upsert_city(states[uf], r[0], r[1], r.size() > 3 ? to_int(r[3]) : 0) ? st.inserted : st.updated)++;
    });
    tx.commit();
    return st;
}

// GeoNames dump (cities*.txt, tab-separated, 19 columns). Columns used: 0 id, 1 name, 8 country, 10 admin1, 14 population.
// countries_path: optional CSV "iso;name" for readable country names (falls back to the ISO code).
inline IngestStats ingest_geonames(GeoDb& db, const std::string& path, const std::string& skip_country = "BR",
                                   const std::map<std::string, std::string>& country_names = {}) {
    IngestStats st;
    Tx tx(db);
    std::map<std::string, int64_t> countries, states;
    for_each_row(path, '\t', false, [&](const std::vector<std::string>& r) {
        ++st.read;
        if (r.size() < 15 || r[0].empty() || r[1].empty() || r[8].empty()) { ++st.skipped; return; }
        const std::string& iso = r[8];
        if (iso == skip_country) { ++st.skipped; return; }  // BR comes from IBGE
        if (!countries.count(iso)) {
            auto n = country_names.find(iso);
            countries[iso] = db.upsert_country(iso, n == country_names.end() ? iso : n->second);
        }
        std::string scode = r[10].empty() ? "00" : r[10];
        std::string skey = iso + "/" + scode;
        if (!states.count(skey)) states[skey] = db.upsert_state(countries[iso], scode, scode);
        (db.upsert_city(states[skey], "gn" + r[0], r[1], to_int(r[14])) ? st.inserted : st.updated)++;
    });
    tx.commit();
    return st;
}

// GeoNames admin1CodesASCII.txt: "ISO.CODE<TAB>name<TAB>ascii name<TAB>geonameid". Fills readable state names for
// states already created by ingest_geonames (name == code). Existing names set by other sources are not overwritten.
inline IngestStats ingest_admin1(GeoDb& db, const std::string& path) {
    IngestStats st;
    Tx tx(db);
    for_each_row(path, '\t', false, [&](const std::vector<std::string>& r) {
        ++st.read;
        size_t dot = r.empty() ? std::string::npos : r[0].find('.');
        if (r.size() < 2 || dot == std::string::npos || r[1].empty()) { ++st.skipped; return; }
        std::string iso = r[0].substr(0, dot), code = r[0].substr(dot + 1);
        Stmt u(db.raw(), "UPDATE states SET name=?1 WHERE code=?2 AND name=code AND country_id=(SELECT id FROM countries WHERE iso_code=?3)");
        u.text(1, r[1]).text(2, code).text(3, iso);
        u.step();
        (sqlite3_changes(db.raw()) > 0 ? st.updated : st.skipped)++;
    });
    tx.commit();
    return st;
}

// Neighborhoods: CSV "pais;uf;cidade_slug;bairro" (header row). Cities are matched by slug, so the file can be
// produced from the IBGE Census neighborhood mesh or from GeoNames PPLX features. Unmatched rows are counted.
inline IngestStats ingest_neighborhoods(GeoDb& db, const std::string& path) {
    IngestStats st;
    Tx tx(db);
    std::string first_line; { std::ifstream f(path); std::getline(f, first_line); }
    char delim = first_line.find(';') != std::string::npos ? ';' : ',';
    for_each_row(path, delim, true, [&](const std::vector<std::string>& r) {
        ++st.read;
        if (r.size() < 4 || r[3].empty()) { ++st.skipped; return; }
        auto city = db.find_city(r[0], r[1], r[2]);
        if (!city) { ++st.skipped; return; }
        (db.upsert_neighborhood(*city, r[3]) ? st.inserted : st.updated)++;
    });
    tx.commit();
    return st;
}

}  // namespace pseo
