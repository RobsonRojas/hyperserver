// Batch enrichment: cache, concurrency, retries, cost cap, validation and duplicate control
// (openspec: add-pseo-wasm-platform, 2.3 to 2.6).
#pragma once
#include <algorithm>
#include <atomic>
#include <chrono>
#include <filesystem>
#include <fstream>
#include <functional>
#include <mutex>
#include <thread>

#include "llm.h"
#include "validate.h"

namespace pseo {

struct BatchOptions {
    std::string niche;
    int prompt_version = 1;
    int concurrency = 4;
    int max_retries = 3;                 // retries after the first attempt
    double max_cost_usd = 5.0;           // hard cap on estimated + actual spend
    double usd_per_mtok_in = 0.15, usd_per_mtok_out = 0.60;
    double est_out_tokens = 1200;        // reserved per call before it is made (thinking models need more)
    double dup_threshold = 0.85;         // sketch Jaccard at or above this means "same page, other city"
    std::filesystem::path cache_dir;     // empty disables the cache
    std::function<void(int)> sleep_ms = [](int ms) { std::this_thread::sleep_for(std::chrono::milliseconds(ms)); };
};

enum class Status { Generated, Cached, Failed, OverBudget };
inline const char* to_string(Status s) {
    switch (s) { case Status::Generated: return "generated"; case Status::Cached: return "cached";
                 case Status::Failed: return "failed"; case Status::OverBudget: return "over_budget"; }
    return "?";
}

struct PageResult { Target target; Status status = Status::Failed; std::string error; json content; int attempts = 0; };

struct BatchSummary {
    std::vector<PageResult> pages;
    double spent_usd = 0;
    uint64_t in_tokens = 0, out_tokens = 0;   // what the provider billed (successful calls only)
    size_t count(Status s) const { return static_cast<size_t>(std::count_if(pages.begin(), pages.end(), [&](auto& p) { return p.status == s; })); }
};

inline std::string fnv1a_hex(const std::string& s) {
    uint64_t h = 1469598103934665603ULL;
    for (unsigned char c : s) { h ^= c; h *= 1099511628211ULL; }
    char buf[17]; std::snprintf(buf, sizeof buf, "%016llx", static_cast<unsigned long long>(h));
    return buf;
}

// Bottom-k sketch of the shingle set: cheap enough to compare every page against every other one in a batch.
inline std::vector<uint64_t> sketch_of(const std::set<std::string>& sh, size_t k = 64) {
    std::vector<uint64_t> h;
    h.reserve(sh.size());
    for (auto& s : sh) { uint64_t x = 1469598103934665603ULL; for (unsigned char c : s) { x ^= c; x *= 1099511628211ULL; } h.push_back(x); }
    std::sort(h.begin(), h.end());
    if (h.size() > k) h.resize(k);
    return h;
}

inline double sketch_similarity(const std::vector<uint64_t>& a, const std::vector<uint64_t>& b, size_t k = 64) {
    if (a.empty() || b.empty()) return 0;
    std::vector<uint64_t> u;
    std::set_union(a.begin(), a.end(), b.begin(), b.end(), std::back_inserter(u));
    if (u.size() > k) u.resize(k);
    size_t both = 0;
    for (uint64_t x : u) both += std::binary_search(a.begin(), a.end(), x) && std::binary_search(b.begin(), b.end(), x);
    return static_cast<double>(both) / static_cast<double>(u.size());
}

// Cache file of a (niche, location, prompt version); empty path when the cache is disabled.
inline std::filesystem::path cache_path(const BatchOptions& opt, const Target& t) {
    if (opt.cache_dir.empty()) return {};
    return opt.cache_dir / (fnv1a_hex(opt.niche + "|" + t.country + "/" + t.state_code + "/" + t.city_slug + "|v" + std::to_string(opt.prompt_version)) + ".json");
}

// Cost forecast for a batch, without calling any provider. Input tokens come from the real prompt of each location
// (bytes / 4, the same rule the cost cap uses); output tokens per page are an assumption, calibrate it from the
// tokens_out of a real run. Locations whose cache file exists are free (resume).
struct Estimate {
    size_t pages = 0, cached = 0, to_generate = 0;
    double in_tokens = 0, out_tokens = 0;     // for the pages still to generate
    double usd = 0;
};
inline Estimate estimate_batch(const std::vector<Target>& targets, const BatchOptions& opt, double out_tokens_per_page) {
    Estimate e;
    e.pages = targets.size();
    for (auto& t : targets) {
        auto cf = cache_path(opt, t);
        if (!cf.empty() && std::filesystem::exists(cf)) { ++e.cached; continue; }
        ++e.to_generate;
        e.in_tokens += static_cast<double>(master_prompt(opt.niche, t, language_for(t.country), opt.prompt_version).size()) / 4.0;
        e.out_tokens += out_tokens_per_page;
    }
    e.usd = (e.in_tokens * opt.usd_per_mtok_in + e.out_tokens * opt.usd_per_mtok_out) / 1e6;
    return e;
}

inline BatchSummary run_batch(const std::vector<Target>& targets, Provider& provider, const BatchOptions& opt) {
    namespace fs = std::filesystem;
    BatchSummary sum;
    sum.pages.resize(targets.size());
    if (!opt.cache_dir.empty()) fs::create_directories(opt.cache_dir);

    std::mutex mu;                                   // guards spend and accepted sketches
    std::vector<std::vector<uint64_t>> accepted;
    std::atomic<size_t> next{0};

    auto worker = [&]() {
        for (;;) {
            size_t i = next.fetch_add(1);
            if (i >= targets.size()) return;
            const Target& t = targets[i];
            PageResult& res = sum.pages[i];
            res.target = t;

            fs::path cache_file = cache_path(opt, t);

            // Resume: a valid cached answer is reused without calling the provider.
            if (!cache_file.empty() && fs::exists(cache_file)) {
                std::ifstream in(cache_file); std::string raw((std::istreambuf_iterator<char>(in)), {});
                Validation v = validate_content(raw, t);
                if (v.ok) {
                    auto sk = sketch_of(shingles(v.content, t));
                    std::lock_guard<std::mutex> g(mu);
                    accepted.push_back(sk);
                    res.status = Status::Cached; res.content = std::move(v.content);
                    continue;
                }
            }

            std::string lang = language_for(t.country);
            std::string last_error = "no attempt made";
            bool done = false;
            for (int attempt = 0; attempt <= opt.max_retries && !done; ++attempt) {
                res.attempts = attempt + 1;
                std::string prompt = master_prompt(opt.niche, t, lang, opt.prompt_version);
                if (attempt > 0) prompt += "\nPrevious answer was rejected (" + last_error + "). Write a distinct version.";
                // Cost cap: reserve an estimate before spending.
                double est = (static_cast<double>(prompt.size()) / 4.0 * opt.usd_per_mtok_in + opt.est_out_tokens * opt.usd_per_mtok_out) / 1e6;
                {
                    std::lock_guard<std::mutex> g(mu);
                    if (sum.spent_usd + est > opt.max_cost_usd) { res.status = Status::OverBudget; res.error = "cost cap reached"; done = true; break; }
                    sum.spent_usd += est;  // reservation, corrected after the call
                }
                LlmResult r = provider.complete(prompt);
                {
                    std::lock_guard<std::mutex> g(mu);
                    sum.spent_usd -= est;
                    if (r.ok) {
                        sum.spent_usd += (static_cast<double>(r.in_tokens) * opt.usd_per_mtok_in + static_cast<double>(r.out_tokens) * opt.usd_per_mtok_out) / 1e6;
                        sum.in_tokens += static_cast<uint64_t>(r.in_tokens); sum.out_tokens += static_cast<uint64_t>(r.out_tokens);
                    }
                }
                if (!r.ok) {
                    last_error = r.error;
                    if (!r.retryable) { res.status = Status::Failed; res.error = r.error; done = true; break; }
                    if (attempt < opt.max_retries) opt.sleep_ms(500 << std::min(attempt, 6));
                    continue;
                }
                Validation v = validate_content(r.text, t);
                if (!v.ok) { last_error = v.error; continue; }
                auto sk = sketch_of(shingles(v.content, t));
                bool dup = false;
                {
                    std::lock_guard<std::mutex> g(mu);
                    for (auto& other : accepted) if (sketch_similarity(sk, other) >= opt.dup_threshold) { dup = true; break; }
                    if (!dup) accepted.push_back(sk);
                }
                if (dup) { last_error = "near-duplicate of another page in the batch"; continue; }
                if (!cache_file.empty()) std::ofstream(cache_file) << v.content.dump();
                res.status = Status::Generated; res.content = std::move(v.content); done = true;
            }
            if (!done) { res.status = Status::Failed; res.error = last_error; }
        }
    };

    int n = std::max(1, std::min<int>(opt.concurrency, static_cast<int>(targets.size())));
    std::vector<std::thread> pool;
    for (int k = 0; k < n; ++k) pool.emplace_back(worker);
    for (auto& th : pool) th.join();
    return sum;
}

// One JSON per page, ready for the build step: <out>/<country>/<state>/<city_slug>.json
inline void write_pages(const BatchSummary& sum, const BatchOptions& opt, const std::filesystem::path& out_dir) {
    namespace fs = std::filesystem;
    for (auto& p : sum.pages) {
        if (p.status != Status::Generated && p.status != Status::Cached) continue;
        fs::path dir = out_dir / p.target.country / p.target.state_code;
        fs::create_directories(dir);
        json page = {{"niche", opt.niche}, {"country", p.target.country}, {"state", p.target.state_code},
                     {"state_name", p.target.state_name}, {"city", p.target.city_name}, {"slug", p.target.city_slug},
                     {"population", p.target.population}, {"neighborhoods", json::array()}, {"content", p.content}};
        for (auto& n : p.target.neighborhoods) page["neighborhoods"].push_back({{"name", n.name}, {"slug", n.slug}});
        std::ofstream(dir / (p.target.city_slug + ".json")) << page.dump(2);
    }
}

}  // namespace pseo
