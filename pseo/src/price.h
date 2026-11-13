// Token price resolution (openspec: add-pseo-cost-calculator, section 2).
// Provider APIs do not expose prices, so the price of a model comes from, in order: explicit flags, a public price table
// (LiteLLM's model_prices_and_context_window.json) fetched with curl, the on-disk copy of an earlier lookup, and the
// built-in table. The fetched table is third-party data: only two numbers per model are read from it, after validation.
#pragma once
#include <cmath>
#include <cstdio>
#include <ctime>
#include <filesystem>
#include <fstream>
#include <string>
#include <vector>

#include <json.hpp>

namespace pseo {

constexpr const char* kDefaultPriceSource = "https://raw.githubusercontent.com/BerriAI/litellm/main/model_prices_and_context_window.json";
constexpr double kMaxPlausibleUsdPerMtok = 1000.0;

struct Price {
    double in = 0, out = 0;       // USD per million tokens
    std::string source;           // flag | online | cache | cache (expired) | built-in
    std::string date;             // when the value was looked up; empty for flag and built-in
    bool verified = false;        // false only for the built-in table
};

inline bool plausible_price(double v) { return std::isfinite(v) && v > 0 && v <= kMaxPlausibleUsdPerMtok; }

inline std::string iso_date(int64_t epoch) {
    std::time_t t = static_cast<std::time_t>(epoch); std::tm tm{};
    gmtime_r(&t, &tm);
    char b[16]; std::strftime(b, sizeof b, "%Y-%m-%d", &tm);
    return b;
}

// Built-in last resort. An unknown model is priced as the most expensive tier so a cost cap never under-counts.
inline Price builtin_price(const std::string& provider, const std::string& model) {
    Price p; p.source = "built-in"; p.verified = false;
    auto set = [&](double i, double o) { p.in = i; p.out = o; return p; };
    if (provider == "claude") {
        if (model == "claude-haiku-5-5") return set(0.10, 0.50);
        if (model == "claude-sonnet-5-5" || model == "claude-sonnet-5") return set(2.0, 10.0);
        if (model == "claude-opus-5-5") return set(4.0, 20.0);
    } else if (provider == "openai") {
        if (model == "gpt-4o-mini") return set(0.15, 0.60);
    } else if (provider == "google") {
        if (model == "gemini-2.0-flash") return set(0.10, 0.40);
    }
    return set(10.0, 50.0);
}

// Models compared by `estimate` when no --model is given.
inline std::vector<std::string> default_models(const std::string& provider) {
    if (provider == "claude") return {"claude-haiku-5-5", "claude-sonnet-5-5", "claude-opus-5-5"};
    if (provider == "openai") return {"gpt-4o-mini"};
    return {"gemini-2.0-flash"};
}

// Keys under which the public table may list a model.
inline std::vector<std::string> price_keys(const std::string& provider, const std::string& model) {
    if (provider == "google") return {"gemini/" + model, model};
    return {model};
}

struct PriceOptions {
    double flag_in = -1, flag_out = -1;                 // USD per Mtok; both or neither
    bool offline = false;
    std::string source_url = kDefaultPriceSource;       // anything curl can read, including file://
    std::filesystem::path cache_file;                   // empty disables the on-disk copy
    int64_t now = 0;                                    // 0 = current time
    int64_t ttl_s = 24 * 3600;
};

class PriceResolver {
public:
    explicit PriceResolver(PriceOptions o) : o_(std::move(o)) { if (!o_.now) o_.now = static_cast<int64_t>(std::time(nullptr)); }
    int fetches() const { return fetches_; }

    Price resolve(const std::string& provider, const std::string& model) {
        if (o_.flag_in > 0 || o_.flag_out > 0) {
            Price p; p.in = o_.flag_in; p.out = o_.flag_out; p.source = "flag"; p.verified = true;
            return p;
        }
        const std::string ck = provider + "/" + model;
        json cache = load_cache();
        const json* hit = cache["models"].contains(ck) ? &cache["models"][ck] : nullptr;
        if (hit && !entry_valid(*hit)) hit = nullptr;
        if (hit && o_.now - (*hit)["at"].get<int64_t>() < o_.ttl_s) return from_cache(*hit, false);

        if (!o_.offline) {
            Price p;
            if (lookup_online(provider, model, p)) {
                cache["models"][ck] = {{"in", p.in}, {"out", p.out}, {"at", o_.now}};
                save_cache(cache);
                return p;
            }
        }
        if (hit) return from_cache(*hit, true);
        return builtin_price(provider, model);
    }

private:
    using json = nlohmann::json;
    PriceOptions o_;
    json table_; bool fetched_ = false; int fetches_ = 0;

    static bool entry_valid(const json& e) {
        return e.is_object() && e.contains("in") && e.contains("out") && e.contains("at") && e["in"].is_number() &&
               e["out"].is_number() && e["at"].is_number_integer() && plausible_price(e["in"].get<double>()) && plausible_price(e["out"].get<double>());
    }
    Price from_cache(const json& e, bool expired) const {
        Price p; p.in = e["in"].get<double>(); p.out = e["out"].get<double>(); p.verified = true;
        p.source = expired ? "cache (expired)" : "cache"; p.date = iso_date(e["at"].get<int64_t>());
        return p;
    }
    json load_cache() const {
        json c = json::object();
        if (!o_.cache_file.empty() && std::filesystem::exists(o_.cache_file)) {
            std::ifstream in(o_.cache_file);
            json parsed = json::parse(in, nullptr, false);
            if (parsed.is_object()) c = std::move(parsed);
        }
        if (!c.contains("models") || !c["models"].is_object()) c["models"] = json::object();
        return c;
    }
    void save_cache(const json& c) const {
        if (o_.cache_file.empty()) return;
        std::error_code ec;
        std::filesystem::create_directories(o_.cache_file.parent_path(), ec);
        std::filesystem::path tmp = o_.cache_file; tmp += ".tmp";
        { std::ofstream out(tmp); out << c.dump(2); }
        std::filesystem::rename(tmp, o_.cache_file, ec);
    }
    bool fetch_table() {
        if (fetched_) return !table_.is_discarded() && table_.is_object();
        fetched_ = true; ++fetches_;
        if (o_.source_url.find('\'') != std::string::npos) { table_ = json::value_t::discarded; return false; }  // goes through a shell
        std::string cmd = "curl -fsSL --max-time 30 '" + o_.source_url + "' 2>/dev/null";
        FILE* p = popen(cmd.c_str(), "r");
        std::string body;
        if (p) { char buf[65536]; size_t n; while ((n = fread(buf, 1, sizeof buf, p)) > 0) body.append(buf, n); }
        int rc = p ? pclose(p) : -1;
        if (rc != 0 || body.empty()) { table_ = json::value_t::discarded; return false; }
        table_ = json::parse(body, nullptr, false);
        return table_.is_object();
    }
    bool lookup_online(const std::string& provider, const std::string& model, Price& out) {
        if (!fetch_table()) return false;
        for (auto& key : price_keys(provider, model)) {
            auto it = table_.find(key);
            if (it == table_.end() || !it->is_object()) continue;
            auto i = it->find("input_cost_per_token"), o = it->find("output_cost_per_token");
            if (i == it->end() || o == it->end() || !i->is_number() || !o->is_number()) continue;
            double pin = i->get<double>() * 1e6, pout = o->get<double>() * 1e6;
            if (!plausible_price(pin) || !plausible_price(pout)) continue;
            out.in = pin; out.out = pout; out.source = "online"; out.date = iso_date(o_.now); out.verified = true;
            return true;
        }
        return false;
    }
};

inline std::string describe_price(const Price& p) {
    char b[200];
    std::snprintf(b, sizeof b, "$%.4g in / $%.4g out per Mtok (source: %s%s%s)", p.in, p.out, p.source.c_str(), p.date.empty() ? "" : ", ", p.date.c_str());
    return b;
}
inline const char* price_warning(const Price& p) {
    return p.verified ? "" : "warning: price comes from the built-in table and was not verified; pass --price-in/--price-out or run online to check it";
}

}  // namespace pseo
