// pseo: batch CLI for programmatic local-SEO pages (openspec: add-pseo-wasm-platform, 2.1).
//   pseo init-db        --db pseo_geo.db
//   pseo ingest-ibge    --db D --file municipios.csv
//   pseo ingest-geonames --db D --file cities15000.txt [--skip-country BR]
//   pseo ingest-admin1  --db D --file admin1CodesASCII.txt
//   pseo ingest-neighborhoods --db D --file bairros.csv
//   pseo build          --pages DIR --out DIR --base-domain D [--contact-url U] [--index-neighborhoods 1]
//   pseo select         --db D --niche N [--country BR] [--state PR] [--city slug]
//   pseo estimate       --db D --niche N [scope flags] [--provider P] [--model M] [--out-tokens 1800] [--cache DIR]
//                       [--price-in USD --price-out USD (per Mtok)] [--offline 1] [--price-source URL]
//   pseo generate       --db D --niche N --out DIR [--cache DIR] [--provider claude|openai|google] [--model M]
//                       [--concurrency 4] [--max-cost-usd 2] [--effort low|medium|high] [--limit N] [--scope flags as select]
#include <cstdlib>
#include <algorithm>
#include <filesystem>
#include <iostream>
#include <memory>
#include <map>

#include "build.h"
#include "pipeline.h"
#include "price.h"

using namespace pseo;

namespace {
std::map<std::string, std::string> parse_flags(int argc, char** argv, int from) {
    std::map<std::string, std::string> f;
    for (int i = from; i < argc; ++i) {
        std::string a = argv[i];
        if (a.rfind("--", 0) != 0) throw std::runtime_error("unexpected argument: " + a);
        if (i + 1 >= argc) throw std::runtime_error("missing value for " + a);
        f[a.substr(2)] = argv[++i];
    }
    return f;
}
std::string need(const std::map<std::string, std::string>& f, const std::string& k) {
    auto it = f.find(k);
    if (it == f.end() || it->second.empty()) throw std::runtime_error("missing --" + k);
    return it->second;
}
std::string opt(const std::map<std::string, std::string>& f, const std::string& k, const std::string& d = "") {
    auto it = f.find(k); return it == f.end() ? d : it->second;
}
void print_stats(const char* what, const IngestStats& s) {
    std::cout << what << ": read=" << s.read << " inserted=" << s.inserted << " updated=" << s.updated << " skipped=" << s.skipped << "\n";
}
Scope scope_of(const std::map<std::string, std::string>& f) {
    Scope s; s.country = opt(f, "country", "BR"); s.state = opt(f, "state"); s.city_slug = opt(f, "city");
    return s;
}
PriceResolver make_resolver(const std::map<std::string, std::string>& f, const std::string& cache_dir) {
    PriceOptions po;
    bool has_in = f.count("price-in"), has_out = f.count("price-out");
    if (has_in != has_out) throw std::runtime_error("--price-in and --price-out must be given together");
    if (has_in) {
        po.flag_in = std::stod(f.at("price-in")); po.flag_out = std::stod(f.at("price-out"));
        if (!plausible_price(po.flag_in) || !plausible_price(po.flag_out)) throw std::runtime_error("--price-in/--price-out must be positive USD per million tokens");
    }
    po.offline = opt(f, "offline", "0") == "1";
    po.source_url = opt(f, "price-source", kDefaultPriceSource);
    if (!cache_dir.empty()) po.cache_file = std::filesystem::path(cache_dir) / "model-prices.json";
    return PriceResolver(po);
}
}  // namespace

int main(int argc, char** argv) {
    if (argc < 2) { std::cerr << "usage: pseo <init-db|ingest-ibge|ingest-geonames|ingest-neighborhoods|select|estimate|generate> [--flag value]...\n"; return 2; }
    std::string cmd = argv[1];
    try {
        auto f = parse_flags(argc, argv, 2);
        if (cmd == "build") {  // does not need the geo database
            namespace fs = std::filesystem;
            BuildOptions bo;
            bo.render.base_domain = need(f, "base-domain");
            bo.render.contact_url = opt(f, "contact-url");
            bo.render.index_neighborhoods = opt(f, "index-neighborhoods", "0") == "1";
            size_t ok = 0, bad = 0;
            std::vector<fs::path> files;
            for (auto& e : fs::recursive_directory_iterator(need(f, "pages"))) if (e.path().extension() == ".json") files.push_back(e.path());
            std::sort(files.begin(), files.end());
            for (auto& file : files) {
                json page = json::parse(std::ifstream(file), nullptr, false);
                if (page.is_discarded()) { std::cerr << "skip (invalid json): " << file << "\n"; ++bad; continue; }
                BuildResult r = build_tenant(page, bo, need(f, "out"));
                if (r.ok) { ++ok; std::cout << r.tenant << " pages=" << r.pages << " sha256=" << r.pack_sha256.substr(0, 12) << "\n"; }
                else { ++bad; std::cerr << r.tenant << ": " << r.error << "\n"; }
            }
            std::cout << "built=" << ok << " failed=" << bad << "\n";
            return bad ? 1 : 0;
        }
        GeoDb db(need(f, "db"));
        if (cmd == "init-db") { std::cout << "ok journal_mode=" << db.journal_mode() << "\n"; return 0; }
        if (cmd == "ingest-ibge") { print_stats("ibge", ingest_ibge(db, need(f, "file"))); return 0; }
        if (cmd == "ingest-geonames") { print_stats("geonames", ingest_geonames(db, need(f, "file"), opt(f, "skip-country", "BR"))); return 0; }
        if (cmd == "ingest-admin1") { print_stats("admin1", ingest_admin1(db, need(f, "file"))); return 0; }
        if (cmd == "ingest-neighborhoods") { print_stats("neighborhoods", ingest_neighborhoods(db, need(f, "file"))); return 0; }
        if (cmd == "select" || cmd == "generate" || cmd == "estimate") {
            std::vector<Target> targets;
            try { targets = select_targets(db, scope_of(f)); }
            catch (const ScopeNotFound& e) { std::cerr << "error: " << e.what() << "\n"; return 3; }  // before any LLM call
            if (size_t lim = static_cast<size_t>(to_int(opt(f, "limit", "0"))); lim && targets.size() > lim) targets.resize(lim);
            if (cmd == "select") {
                for (auto& t : targets) std::cout << t.country << "/" << t.state_code << "/" << t.city_slug << " neighborhoods=" << t.neighborhoods.size() << "\n";
                std::cout << targets.size() << " target(s)\n";
                return 0;
            }
            if (cmd == "estimate") {  // forecast only: no API key and no LLM call; the price lookup may use the network
                BatchOptions eo;
                eo.niche = need(f, "niche");
                eo.cache_dir = opt(f, "cache", "pseo-cache");
                double out_tok = std::stod(opt(f, "out-tokens", "1800"));
                std::string provider = opt(f, "provider", "claude");
                if (provider != "claude" && provider != "openai" && provider != "google") throw std::runtime_error("unknown provider: " + provider);
                std::vector<std::string> models = default_models(provider);
                if (f.count("model")) models = {f.at("model")};
                PriceResolver prices = make_resolver(f, eo.cache_dir.string());
                std::printf("niche \"%s\": %zu location(s), output assumed %.0f tokens per page, cache %s\n",
                            eo.niche.c_str(), targets.size(), out_tok, eo.cache_dir.c_str());
                bool warn = false;
                for (auto& m : models) {
                    Price pr = prices.resolve(provider, m);
                    eo.usd_per_mtok_in = pr.in; eo.usd_per_mtok_out = pr.out;
                    Estimate e = estimate_batch(targets, eo, out_tok);
                    std::printf("  %-18s %s\n  %-18s %zu to generate (%zu cached) | in %.0f tok, out %.0f tok | est $%.2f ($%.4f per page)\n",
                                m.c_str(), describe_price(pr).c_str(), "", e.to_generate, e.cached, e.in_tokens, e.out_tokens, e.usd,
                                e.to_generate ? e.usd / static_cast<double>(e.to_generate) : 0.0);
                    warn = warn || !pr.verified;
                }
                if (warn) std::printf("%s\n", price_warning(Price{}));
                std::printf("Forecast, not a quote: input comes from the real prompts (bytes/4), output is --out-tokens per page.\n"
                            "Calibrate --out-tokens with tokens_out/generated from a real `generate` run.\n");
                return 0;
            }
            BatchOptions o;
            o.niche = need(f, "niche");
            o.concurrency = static_cast<int>(to_int(opt(f, "concurrency", "4")));
            o.max_cost_usd = std::stod(opt(f, "max-cost-usd", "2"));
            o.cache_dir = opt(f, "cache", "pseo-cache");
            std::string provider = opt(f, "provider", "claude");
            std::unique_ptr<Provider> p;
            PriceResolver prices = make_resolver(f, o.cache_dir.string());
            Price price;
            if (provider == "claude") {
                const char* key = std::getenv("ANTHROPIC_API_KEY");
                if (!key || !*key) throw std::runtime_error("ANTHROPIC_API_KEY is not set");
                std::string model = opt(f, "model", "claude-opus-5-5");
                p = std::make_unique<AnthropicProvider>(key, model, opt(f, "effort", ""));
                price = prices.resolve("claude", model);
                o.est_out_tokens = 3000;  // answer plus thinking
            } else if (provider == "openai") {
                const char* key = std::getenv("OPENAI_API_KEY");
                if (!key || !*key) throw std::runtime_error("OPENAI_API_KEY is not set");
                std::string model = opt(f, "model", "gpt-4o-mini");
                p = std::make_unique<OpenAiProvider>(key, model);
                price = prices.resolve("openai", model);
            } else if (provider == "google") {
                const char* key = std::getenv("GOOGLE_API_KEY");
                if (!key || !*key) throw std::runtime_error("GOOGLE_API_KEY is not set");
                std::string model = opt(f, "model", "gemini-2.0-flash");
                p = std::make_unique<GoogleProvider>(key, model);
                price = prices.resolve("google", model);
            } else throw std::runtime_error("unknown provider: " + provider);
            o.usd_per_mtok_in = price.in; o.usd_per_mtok_out = price.out;
            std::cout << "price: " << describe_price(price) << "\n";
            if (!price.verified) std::cout << price_warning(price) << "\n";
            BatchSummary s = run_batch(targets, *p, o);
            write_pages(s, o, need(f, "out"));
            std::cout << "generated=" << s.count(Status::Generated) << " cached=" << s.count(Status::Cached)
                      << " failed=" << s.count(Status::Failed) << " over_budget=" << s.count(Status::OverBudget)
                      << " est_cost_usd=" << s.spent_usd << " tokens_in=" << s.in_tokens << " tokens_out=" << s.out_tokens << "\n";
            if (size_t g = s.count(Status::Generated))
                std::cout << "per generated page: in=" << s.in_tokens / g << " out=" << s.out_tokens / g << " tokens, $" << s.spent_usd / static_cast<double>(g) << "\n";
            for (auto& pg : s.pages)
                if (pg.status == Status::Failed || pg.status == Status::OverBudget)
                    std::cout << "  " << to_string(pg.status) << " " << pg.target.country << "/" << pg.target.state_code << "/" << pg.target.city_slug << ": " << pg.error << "\n";
            return s.count(Status::Failed) + s.count(Status::OverBudget) ? 1 : 0;
        }
        std::cerr << "unknown command: " << cmd << "\n";
        return 2;
    } catch (const std::exception& e) {
        std::cerr << "error: " << e.what() << "\n";
        return 2;
    }
}
