// Token price resolution (openspec: add-pseo-cost-calculator, 4.1 to 4.4). The public table is a local file read through
// file://, so nothing here touches the network.
#include <unistd.h>

#include <filesystem>
#include <fstream>

#include "expect.h"
#include "pipeline.h"
#include "price.h"

using namespace pseo;
namespace fs = std::filesystem;
using json = nlohmann::json;

static void write(const fs::path& p, const json& j) { std::ofstream(p) << j.dump(); }

int main() {
    fs::path dir = fs::temp_directory_path() / ("pseo-price-" + std::to_string(getpid()));
    fs::create_directories(dir);
    const int64_t T0 = 1'800'000'000;  // fixed clock

    json table = {
        {"claude-opus-5-5", {{"input_cost_per_token", 5e-06}, {"output_cost_per_token", 2.5e-05}}},       // differs from the built-in
        {"gemini/gemini-9", {{"input_cost_per_token", 1e-07}, {"output_cost_per_token", 4e-07}}},          // google key with prefix
        {"gpt-bad-zero",    {{"input_cost_per_token", 0.0},  {"output_cost_per_token", 1e-05}}},
        {"gpt-bad-neg",     {{"input_cost_per_token", -1e-6}, {"output_cost_per_token", 1e-05}}},
        {"gpt-bad-text",    {{"input_cost_per_token", "free"}, {"output_cost_per_token", 1e-05}}},
        {"gpt-bad-huge",    {{"input_cost_per_token", 1.0},  {"output_cost_per_token", 1.0}}},             // $1M per Mtok
        {"gpt-bad-missing", {{"input_cost_per_token", 1e-06}}},
    };
    write(dir / "table.json", table);
    auto opts = [&](const char* cache) {
        PriceOptions o; o.source_url = "file://" + (dir / "table.json").string(); o.cache_file = dir / cache; o.now = T0;
        return o;
    };

    // Built-in table: known models, and the most expensive tier for an unknown one.
    EXPECT_EQ(builtin_price("claude", "claude-opus-5-5").out, 20.0);
    EXPECT_EQ(builtin_price("claude", "claude-unknown-9").out, 50.0);
    EXPECT_TRUE(!builtin_price("claude", "claude-opus-5-5").verified);

    // Online lookup wins over the built-in table, is converted to USD per Mtok, and is cached with its date.
    {
        PriceResolver r(opts("c1.json"));
        Price p = r.resolve("claude", "claude-opus-5-5");
        EXPECT_EQ(p.source, std::string("online")); EXPECT_TRUE(p.verified);
        EXPECT_TRUE(std::abs(p.in - 5.0) < 1e-9); EXPECT_TRUE(std::abs(p.out - 25.0) < 1e-9);
        EXPECT_EQ(p.date, iso_date(T0));
        EXPECT_TRUE(fs::exists(dir / "c1.json"));
        // The table is fetched once per run, however many models are asked.
        r.resolve("claude", "claude-haiku-5-5"); r.resolve("claude", "claude-sonnet-5-5");
        EXPECT_EQ(r.fetches(), 1);
    }

    // A fresh cache is used without any fetch, even when the source is gone.
    {
        PriceOptions o = opts("c1.json"); o.source_url = "file:///nonexistent/table.json"; o.now = T0 + 3600;
        PriceResolver r(o);
        Price p = r.resolve("claude", "claude-opus-5-5");
        EXPECT_EQ(p.source, std::string("cache")); EXPECT_TRUE(std::abs(p.out - 25.0) < 1e-9);
        EXPECT_EQ(r.fetches(), 0);
    }

    // Expired cache + failed lookup: the old value is used and labelled expired. Offline does the same without trying.
    {
        PriceOptions o = opts("c1.json"); o.source_url = "file:///nonexistent/table.json"; o.now = T0 + 3 * 86400;
        PriceResolver r(o);
        Price p = r.resolve("claude", "claude-opus-5-5");
        EXPECT_EQ(p.source, std::string("cache (expired)")); EXPECT_TRUE(std::abs(p.in - 5.0) < 1e-9);
        o.offline = true; PriceResolver off(o);
        EXPECT_EQ(off.resolve("claude", "claude-opus-5-5").source, std::string("cache (expired)"));
        EXPECT_EQ(off.fetches(), 0);
    }

    // Expired cache but the source works again: refreshed.
    {
        write(dir / "table2.json", {{"claude-opus-5-5", {{"input_cost_per_token", 6e-06}, {"output_cost_per_token", 3e-05}}}});
        PriceOptions o = opts("c1.json"); o.source_url = "file://" + (dir / "table2.json").string(); o.now = T0 + 3 * 86400;
        Price p = PriceResolver(o).resolve("claude", "claude-opus-5-5");
        EXPECT_EQ(p.source, std::string("online")); EXPECT_TRUE(std::abs(p.out - 30.0) < 1e-9);
    }

    // No cache and no source: the built-in table, flagged as not verified.
    {
        PriceOptions o = opts("c-none.json"); o.source_url = "file:///nonexistent/table.json";
        Price p = PriceResolver(o).resolve("claude", "claude-opus-5-5");
        EXPECT_EQ(p.source, std::string("built-in")); EXPECT_TRUE(!p.verified); EXPECT_EQ(p.out, 20.0);
        EXPECT_TRUE(std::string(price_warning(p)).size() > 0);
        EXPECT_TRUE(std::string(price_warning(PriceResolver(opts("c1.json")).resolve("claude", "claude-opus-5-5"))).empty());
    }

    // Flags win over everything and cause no lookup.
    {
        PriceOptions o = opts("c-flag.json"); o.flag_in = 1.5; o.flag_out = 7.5;
        PriceResolver r(o);
        Price p = r.resolve("claude", "claude-opus-5-5");
        EXPECT_EQ(p.source, std::string("flag")); EXPECT_EQ(p.in, 1.5); EXPECT_EQ(p.out, 7.5);
        EXPECT_EQ(r.fetches(), 0); EXPECT_TRUE(!fs::exists(dir / "c-flag.json"));
    }

    // Invalid entries are ignored and fall through to the built-in tier (the unknown-model tier here).
    for (const char* bad : {"gpt-bad-zero", "gpt-bad-neg", "gpt-bad-text", "gpt-bad-huge", "gpt-bad-missing", "gpt-not-listed"}) {
        Price p = PriceResolver(opts("c-bad.json")).resolve("openai", bad);
        EXPECT_EQ(p.source, std::string("built-in")); EXPECT_EQ(p.out, 50.0);
    }
    EXPECT_TRUE(!plausible_price(0) && !plausible_price(-1) && !plausible_price(1001) && !plausible_price(std::nan("")) && plausible_price(0.1));

    // A source that is not JSON, or not an object, is ignored.
    {
        std::ofstream(dir / "junk.json") << "<html>rate limited</html>";
        PriceOptions o = opts("c-junk.json"); o.source_url = "file://" + (dir / "junk.json").string();
        EXPECT_EQ(PriceResolver(o).resolve("claude", "claude-opus-5-5").source, std::string("built-in"));
        std::ofstream(dir / "arr.json") << "[1,2,3]";
        o.source_url = "file://" + (dir / "arr.json").string();
        EXPECT_EQ(PriceResolver(o).resolve("claude", "claude-opus-5-5").source, std::string("built-in"));
    }

    // A corrupt cache file is ignored, not fatal; a quote in the URL is refused (it goes through a shell).
    {
        std::ofstream(dir / "c-corrupt.json") << "{not json";
        EXPECT_EQ(PriceResolver(opts("c-corrupt.json")).resolve("claude", "claude-opus-5-5").source, std::string("online"));
        PriceOptions o = opts("c-quote.json"); o.source_url = "file:///x'; touch " + (dir / "pwned").string() + "; echo '";
        EXPECT_EQ(PriceResolver(o).resolve("claude", "claude-opus-5-5").source, std::string("built-in"));
        EXPECT_TRUE(!fs::exists(dir / "pwned"));
    }

    // Google: the table lists models as "gemini/<model>".
    {
        Price p = PriceResolver(opts("c-g.json")).resolve("google", "gemini-9");
        EXPECT_EQ(p.source, std::string("online")); EXPECT_TRUE(std::abs(p.in - 0.1) < 1e-9); EXPECT_TRUE(std::abs(p.out - 0.4) < 1e-9);
    }

    // The forecast and the cost cap read the same price: BatchOptions fed from one resolved Price give the same estimate.
    {
        Target t; t.country = "BR"; t.state_code = "PR"; t.state_name = "Paraná"; t.city_name = "Curitiba"; t.city_slug = "curitiba"; t.population = 1000;
        Price p = PriceResolver(opts("c1.json")).resolve("claude", "claude-opus-5-5");
        BatchOptions o; o.niche = "encanador 24h"; o.usd_per_mtok_in = p.in; o.usd_per_mtok_out = p.out;
        Estimate e = estimate_batch({t}, o, 1000);
        EXPECT_TRUE(p.in > 0 && p.out > 0);
        EXPECT_TRUE(std::abs(e.usd - (e.in_tokens * p.in + 1000 * p.out) / 1e6) < 1e-12);
    }

    fs::remove_all(dir);
    return g_failures ? 1 : 0;
}
