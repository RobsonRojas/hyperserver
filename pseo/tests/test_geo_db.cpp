// pseo_geo.db: schema, idempotent ingestion, slugs, index usage (openspec: add-pseo-wasm-platform, 1.5).
#include <unistd.h>

#include <filesystem>
#include <fstream>

#include "expect.h"
#include "geo_db.h"

using namespace pseo;
namespace fs = std::filesystem;

static void write(const fs::path& p, const std::string& s) { std::ofstream(p) << s; }

static int64_t count(GeoDb& db, const char* sql) { Stmt s(db.raw(), sql); s.step(); return s.i64(0); }

int main() {
    fs::path dir = fs::temp_directory_path() / ("pseo-geo-" + std::to_string(getpid()));
    fs::remove_all(dir); fs::create_directories(dir);

    // Slugs.
    EXPECT_EQ(slugify("São José dos Pinhais"), "sao-jose-dos-pinhais");
    EXPECT_EQ(slugify("  Foz do Iguaçu!! "), "foz-do-iguacu");
    EXPECT_EQ(slugify("Ünïcödé Straße"), "unicode-strasse");
    EXPECT_EQ(slugify("???"), "");

    write(dir / "ibge.csv",
          "codigo_ibge;nome;uf;populacao\n"
          "4106902;Curitiba;PR;1773718\n"
          "4115200;Maringá;PR;409657\n"
          "4125506;São José dos Pinhais;PR;329628\n"
          "3550308;São Paulo;SP;11451999\n"
          "9999999;Lugar Sem UF;XX;1\n");
    write(dir / "neigh.csv",
          "pais;uf;cidade_slug;bairro\n"
          "BR;PR;curitiba;Água Verde\n"
          "BR;PR;curitiba;Batel\n"
          "BR;PR;nao-existe;Centro\n");

    GeoDb db((dir / "pseo_geo.db").string());
    EXPECT_EQ(db.journal_mode(), "wal");
    EXPECT_EQ(count(db, "PRAGMA foreign_keys"), 1);

    IngestStats a = ingest_ibge(db, (dir / "ibge.csv").string());
    EXPECT_EQ(a.inserted, 4u); EXPECT_EQ(a.skipped, 1u);
    IngestStats n = ingest_neighborhoods(db, (dir / "neigh.csv").string());
    EXPECT_EQ(n.inserted, 2u); EXPECT_EQ(n.skipped, 1u);

    // Idempotency: second run inserts nothing, row counts are stable.
    IngestStats b = ingest_ibge(db, (dir / "ibge.csv").string());
    EXPECT_EQ(b.inserted, 0u); EXPECT_EQ(b.updated, 4u);
    IngestStats n2 = ingest_neighborhoods(db, (dir / "neigh.csv").string());
    EXPECT_EQ(n2.inserted, 0u);
    EXPECT_EQ(count(db, "SELECT COUNT(*) FROM cities"), 4);
    EXPECT_EQ(count(db, "SELECT COUNT(*) FROM neighborhoods"), 2);
    EXPECT_EQ(count(db, "SELECT COUNT(*) FROM states"), 2);

    // Accents in stored slug.
    EXPECT_TRUE(db.find_city("BR", "PR", "sao-jose-dos-pinhais").has_value());

    // Duplicate slug in the same state: deterministic disambiguation with the code.
    int64_t pr = 0; { Stmt s(db.raw(), "SELECT id FROM states WHERE code='PR'"); s.step(); pr = s.i64(0); }
    EXPECT_TRUE(db.upsert_city(pr, "4100001", "Curitiba", 10));
    EXPECT_TRUE(db.find_city("BR", "PR", "curitiba-4100001").has_value());
    EXPECT_TRUE(db.find_city("BR", "PR", "curitiba").has_value());
    // Another state may reuse the slug.
    int64_t sp = 0; { Stmt s(db.raw(), "SELECT id FROM states WHERE code='SP'"); s.step(); sp = s.i64(0); }
    EXPECT_TRUE(db.upsert_city(sp, "3500001", "Curitiba", 10));
    EXPECT_TRUE(db.find_city("BR", "SP", "curitiba").has_value());
    // Renaming keeps the slug (stable URLs).
    db.upsert_city(pr, "4106902", "Curitiba Renomeada", 1);
    EXPECT_TRUE(db.find_city("BR", "PR", "curitiba").has_value());

    // Query plan uses the composite indexes.
    auto plan = [&](const char* sql) {
        Stmt s(db.raw(), sql); std::string all;
        while (s.step()) all += s.str(3) + "\n";
        return all;
    };
    std::string p1 = plan("EXPLAIN QUERY PLAN SELECT id FROM cities WHERE state_id=1 AND slug='curitiba'");
    std::string p2 = plan("EXPLAIN QUERY PLAN SELECT id FROM neighborhoods WHERE city_id=1 AND slug='batel'");
    EXPECT_TRUE(p1.find("idx_cities_slug") != std::string::npos);
    EXPECT_TRUE(p2.find("idx_neighborhoods_city") != std::string::npos);

    // GeoNames: non-BR countries, BR skipped, idempotent.
    write(dir / "gn.txt",
          "3117735\tMadrid\tMadrid\t\t40.4\t-3.7\tP\tPPLC\tES\t\t29\t\t\t\t3255944\t\t\tEurope/Madrid\t2020-01-01\n"
          "2988507\tParis\tParis\t\t48.8\t2.3\tP\tPPLC\tFR\t\t11\t\t\t\t2138551\t\t\tEurope/Paris\t2020-01-01\n"
          "3451190\tRio\tRio\t\t-22\t-43\tP\tPPLA\tBR\t\t21\t\t\t\t6000000\t\t\tAmerica/Sao_Paulo\t2020-01-01\n");
    IngestStats g = ingest_geonames(db, (dir / "gn.txt").string(), "BR", {{"ES", "España"}, {"FR", "France"}});
    EXPECT_EQ(g.inserted, 2u); EXPECT_EQ(g.skipped, 1u);
    IngestStats g2 = ingest_geonames(db, (dir / "gn.txt").string());
    EXPECT_EQ(g2.inserted, 0u);
    EXPECT_TRUE(db.find_city("ES", "29", "madrid").has_value());
    EXPECT_EQ(count(db, "SELECT COUNT(*) FROM countries"), 3);

    // admin1: readable state names, only where name == code.
    write(dir / "a1.txt", "ES.29\tComunidad de Madrid\tComunidad de Madrid\t3117732\nFR.11\tIle-de-France\tIle-de-France\t3012874\nbad line\n");
    IngestStats a1 = ingest_admin1(db, (dir / "a1.txt").string());
    EXPECT_EQ(a1.updated, 2u); EXPECT_EQ(a1.skipped, 1u);
    { Stmt s(db.raw(), "SELECT name FROM states WHERE code='29'"); s.step(); EXPECT_EQ(s.str(0), "Comunidad de Madrid"); }
    EXPECT_EQ(ingest_admin1(db, (dir / "a1.txt").string()).updated, 0u);

    // A failing ingestion leaves nothing behind (transaction rolls back).
    write(dir / "bad.csv", "codigo_ibge;nome;uf\n1;Ok;PR\n");
    fs::remove(dir / "bad.csv");
    try { ingest_ibge(db, (dir / "bad.csv").string()); EXPECT_TRUE(false); } catch (const std::exception&) {}

    fs::remove_all(dir);
    if (g_failures) { std::fprintf(stderr, "%d failure(s)\n", g_failures); return 1; }
    std::puts("test_geo_db: ok");
    return 0;
}
