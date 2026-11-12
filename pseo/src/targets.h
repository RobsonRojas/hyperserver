// Target selection: niche x geographic scope with one JOIN (openspec: add-pseo-wasm-platform, 2.2).
#pragma once
#include <stdexcept>
#include <string>
#include <vector>

#include "geo_db.h"

namespace pseo {

struct Scope { std::string country = "BR", state, city_slug; };

struct Neighborhood { std::string name, slug; };
struct Target {
    std::string country, state_code, state_name, city_name, city_slug;
    int64_t city_id = 0, population = 0;
    std::vector<Neighborhood> neighborhoods;
};

class ScopeNotFound : public std::runtime_error { using std::runtime_error::runtime_error; };

// Cities of the scope (with their neighborhoods) ordered by state and slug. Throws ScopeNotFound before any LLM call.
inline std::vector<Target> select_targets(GeoDb& db, const Scope& sc) {
    Stmt exists(db.raw(), "SELECT 1 FROM countries WHERE iso_code=?");
    exists.text(1, sc.country);
    if (!exists.step()) throw ScopeNotFound("country not found: " + sc.country);
    if (!sc.state.empty()) {
        Stmt s(db.raw(), "SELECT 1 FROM states st JOIN countries k ON k.id=st.country_id WHERE k.iso_code=? AND st.code=?");
        s.text(1, sc.country).text(2, sc.state);
        if (!s.step()) throw ScopeNotFound("state not found: " + sc.country + "/" + sc.state);
    }
    Stmt q(db.raw(),
           "SELECT c.id, k.iso_code, st.code, st.name, c.name, c.slug, c.population, n.name, n.slug "
           "FROM cities c JOIN states st ON st.id=c.state_id JOIN countries k ON k.id=st.country_id "
           "LEFT JOIN neighborhoods n ON n.city_id=c.id "
           "WHERE k.iso_code=?1 AND (?2='' OR st.code=?2) AND (?3='' OR c.slug=?3) "
           "ORDER BY st.code, c.slug, n.slug");
    q.text(1, sc.country).text(2, sc.state).text(3, sc.city_slug);
    std::vector<Target> out;
    while (q.step()) {
        int64_t id = q.i64(0);
        if (out.empty() || out.back().city_id != id) {
            Target t;
            t.city_id = id; t.country = q.str(1); t.state_code = q.str(2); t.state_name = q.str(3);
            t.city_name = q.str(4); t.city_slug = q.str(5); t.population = q.i64(6);
            out.push_back(std::move(t));
        }
        if (!q.is_null(7)) out.back().neighborhoods.push_back({q.str(7), q.str(8)});
    }
    if (out.empty()) throw ScopeNotFound("no cities in scope " + sc.country + "/" + sc.state + "/" + sc.city_slug);
    return out;
}

}  // namespace pseo
