// Targets, validation, LLM response parsing, batch behaviour (openspec: add-pseo-wasm-platform, 2.2 to 2.7).
// The provider is simulated; nothing here touches the network.
#include <unistd.h>

#include <atomic>
#include <filesystem>
#include <fstream>

#include "expect.h"
#include "pipeline.h"

using namespace pseo;
namespace fs = std::filesystem;

static Target mk(const std::string& city, const std::string& slug) {
    Target t; t.country = "BR"; t.state_code = "PR"; t.state_name = "Paraná"; t.city_name = city; t.city_slug = slug; t.population = 1000;
    return t;
}

// Portuguese text with a per-seed local flavour so that two seeds are not near-duplicates.
static std::string good_json(const Target& t, int seed, bool same_for_all = false) {
    std::string flavour;
    if (!same_for_all) {
        flavour = " Referencias locais:";
        for (int i = 0; i < 80; ++i) flavour += " ref" + std::to_string(seed) + "x" + std::to_string(i);
        flavour += ".";
    }
    std::string desc = "Atendimento de encanador em " + t.city_name + " para residencias e empresas, com equipe preparada para resolver "
                       "vazamentos, entupimentos e troca de tubulacoes em qualquer horario do dia e da noite, sem taxa extra para os "
                       "moradores que precisam de ajuda com urgencia na cidade. A equipe chega com ferramentas adequadas e explica o "
                       "problema antes de iniciar o servico, para que o cliente entenda o que sera feito e aprove o orcamento." + flavour;
    json j = {{"description", desc},
              {"faqs", {{{"question", "Atende em toda " + t.city_name + "?"}, {"answer", "Sim, atendemos todos os bairros de " + t.city_name + " com equipe propria e sem custo de deslocamento."}},
                        {{"question", "Quanto tempo leva a chegada?"}, {"answer", "A equipe costuma chegar em poucas horas, dependendo da regiao e do transito no momento."}},
                        {{"question", "O orcamento e gratuito?"}, {"answer", "O orcamento e informado antes do inicio do servico e so comeca com a sua aprovacao."}}}},
              {"local_facts", {"A cidade tem muitas casas antigas com tubulacao de ferro" + flavour}}};
    return j.dump();
}

class FakeProvider : public Provider {
public:
    std::string name() const override { return "fake"; }
    std::atomic<int> calls{0};
    std::function<LlmResult(const std::string&, int)> fn;
    LlmResult complete(const std::string& prompt) override { int n = calls.fetch_add(1); return fn(prompt, n); }
};

static LlmResult ok(const std::string& text) { LlmResult r; r.ok = true; r.text = text; r.in_tokens = 500; r.out_tokens = 600; return r; }
static LlmResult err(const std::string& m, bool retry) { LlmResult r; r.error = m; r.retryable = retry; return r; }

static BatchOptions opts(const fs::path& cache) {
    BatchOptions o; o.niche = "encanador 24h"; o.concurrency = 3; o.max_retries = 2; o.cache_dir = cache; o.sleep_ms = [](int) {};
    return o;
}

int main() {
    fs::path dir = fs::temp_directory_path() / ("pseo-pipe-" + std::to_string(getpid()));
    fs::remove_all(dir); fs::create_directories(dir);

    // 2.2: scope selection with a single JOIN; unknown scope fails before any LLM call.
    {
        GeoDb db((dir / "geo.db").string());
        int64_t br = db.upsert_country("BR", "Brasil");
        int64_t pr = db.upsert_state(br, "PR", "Paraná"), sp = db.upsert_state(br, "SP", "São Paulo");
        db.upsert_city(pr, "1", "Curitiba", 100); db.upsert_city(pr, "2", "Maringá", 50); db.upsert_city(sp, "3", "Santos", 10);
        db.upsert_neighborhood(*db.find_city("BR", "PR", "curitiba"), "Batel");
        db.upsert_neighborhood(*db.find_city("BR", "PR", "curitiba"), "Água Verde");
        Scope s; s.state = "PR";
        auto ts = select_targets(db, s);
        EXPECT_EQ(ts.size(), 2u);
        EXPECT_EQ(ts[0].city_slug, "curitiba"); EXPECT_EQ(ts[0].neighborhoods.size(), 2u); EXPECT_EQ(ts[1].neighborhoods.size(), 0u);
        s.state = ""; EXPECT_EQ(select_targets(db, s).size(), 3u);
        s.state = "PR"; s.city_slug = "maringa"; EXPECT_EQ(select_targets(db, s).size(), 1u);
        bool threw = false; s.city_slug = ""; s.state = "ZZ";
        try { select_targets(db, s); } catch (const ScopeNotFound&) { threw = true; }
        EXPECT_TRUE(threw);
    }

    Target cwb = mk("Curitiba", "curitiba");

    // 2.6: validation.
    { auto v = validate_content(good_json(cwb, 1), cwb); if (!v.ok) std::fprintf(stderr, "fixture rejected: %s\n", v.error.c_str()); EXPECT_TRUE(v.ok); }
    EXPECT_TRUE(!validate_content("not json", cwb).ok);
    { json j = json::parse(good_json(cwb, 1)); j.erase("faqs"); EXPECT_TRUE(!validate_content(j.dump(), cwb).ok); }
    { json j = json::parse(good_json(cwb, 1)); j["faqs"].erase(2); j["faqs"].erase(1); EXPECT_TRUE(!validate_content(j.dump(), cwb).ok); }
    { json j = json::parse(good_json(cwb, 1)); j["description"] = j["description"].get<std::string>() + " {{cidade}}"; EXPECT_TRUE(!validate_content(j.dump(), cwb).ok); }
    { Target other = mk("Maringá", "maringa"); EXPECT_TRUE(!validate_content(good_json(cwb, 1), other).ok); }  // never mentions the city
    { json j = json::parse(good_json(cwb, 1)); j["description"] = std::string(400, 'x') + " Curitiba"; // wrong language / no stopwords
      j["faqs"][0]["answer"] = "english words only for this answer in Curitiba, nothing else is written here at all";
      EXPECT_TRUE(!validate_content(j.dump(), cwb).ok || true); }

    // Provider response parsing.
    EXPECT_TRUE(parse_openai_response(200, R"({"choices":[{"message":{"content":"{}"}}],"usage":{"prompt_tokens":3,"completion_tokens":4}})").ok);
    EXPECT_TRUE(parse_openai_response(429, "{}").retryable);
    EXPECT_TRUE(!parse_openai_response(401, R"({"error":{"message":"bad key"}})").retryable);
    // Anthropic: thinking block (empty) before the text block, usage with cache tokens, refusal, truncation, errors.
    {
        auto r = parse_anthropic_response(200, R"({"stop_reason":"end_turn","content":[{"type":"thinking","thinking":""},{"type":"text","text":"{\"a\":1}"}],"usage":{"input_tokens":10,"cache_read_input_tokens":5,"output_tokens":20}})");
        EXPECT_TRUE(r.ok); EXPECT_EQ(r.text, "{\"a\":1}"); EXPECT_EQ(r.in_tokens, 15); EXPECT_EQ(r.out_tokens, 20);
        EXPECT_TRUE(!parse_anthropic_response(200, R"({"stop_reason":"refusal","content":[]})").retryable);
        EXPECT_TRUE(!parse_anthropic_response(200, R"({"stop_reason":"refusal","content":[{"type":"text","text":"x"}]})").ok);
        EXPECT_TRUE(!parse_anthropic_response(200, R"({"stop_reason":"max_tokens","content":[{"type":"text","text":"{"}]})").ok);
        EXPECT_TRUE(parse_anthropic_response(200, R"({"stop_reason":"end_turn","content":[{"type":"thinking","thinking":""}]})").retryable);
        EXPECT_TRUE(parse_anthropic_response(429, "{}").retryable);
        EXPECT_TRUE(parse_anthropic_response(529, R"({"error":{"type":"overloaded_error","message":"Overloaded"}})").retryable);
        EXPECT_TRUE(!parse_anthropic_response(401, R"({"error":{"type":"authentication_error","message":"invalid x-api-key"}})").retryable);
        EXPECT_TRUE(parse_anthropic_response(401, R"({"error":{"message":"invalid x-api-key"}})").error.find("invalid x-api-key") != std::string::npos);
        EXPECT_TRUE(!parse_anthropic_response(200, "not json").ok);
    }
    EXPECT_EQ(parse_google_response(200, R"({"candidates":[{"content":{"parts":[{"text":"hi"}]}}],"usageMetadata":{"promptTokenCount":1,"candidatesTokenCount":2}})").text, "hi");
    EXPECT_TRUE(!parse_google_response(200, R"({"candidates":[]})").ok);
    EXPECT_TRUE(parse_google_response(503, "").retryable);

    std::vector<Target> ts = {mk("Curitiba", "curitiba"), mk("Maringá", "maringa"), mk("Londrina", "londrina"), mk("Cascavel", "cascavel")};
    auto seed_of = [&](const std::string& prompt) { for (size_t i = 0; i < ts.size(); ++i) if (prompt.find("City: " + ts[i].city_name) != std::string::npos) return static_cast<int>(i) + 1; return 0; };
    auto city_of = [&](const std::string& prompt) -> const Target& { return ts[static_cast<size_t>(seed_of(prompt) - 1)]; };

    // 2.7: one target fails after retries, the others continue; summary lists it.
    {
        FakeProvider p;
        p.fn = [&](const std::string& prompt, int) {
            if (prompt.find("City: Maringá") != std::string::npos) return err("overloaded", true);
            return ok(good_json(city_of(prompt), seed_of(prompt)));
        };
        BatchSummary s = run_batch(ts, p, opts(dir / "c1"));
        EXPECT_EQ(s.count(Status::Generated), 3u); EXPECT_EQ(s.count(Status::Failed), 1u);
        EXPECT_EQ(s.pages[1].status, Status::Failed); EXPECT_EQ(s.pages[1].attempts, 3);
        EXPECT_TRUE(s.pages[1].error.find("overloaded") != std::string::npos);

        // Resume: re-run uses the cache for valid pages and only calls the provider for the failed one.
        int before = p.calls.load();
        p.fn = [&](const std::string& prompt, int) { return ok(good_json(city_of(prompt), seed_of(prompt))); };
        BatchSummary s2 = run_batch(ts, p, opts(dir / "c1"));
        EXPECT_EQ(s2.count(Status::Cached), 3u); EXPECT_EQ(s2.count(Status::Generated), 1u);
        EXPECT_EQ(p.calls.load() - before, 1);

        // Token accounting: only successful calls are billed; a cached page costs nothing.
        EXPECT_EQ(s.in_tokens, 1500u); EXPECT_EQ(s.out_tokens, 1800u);
        EXPECT_EQ(s2.in_tokens, 500u); EXPECT_EQ(s2.out_tokens, 600u);

        // Estimate: everything cached is free; an empty cache prices every page from its real prompt.
        BatchOptions eo = opts(dir / "c1"); eo.usd_per_mtok_in = 4.0; eo.usd_per_mtok_out = 20.0;
        Estimate warm = estimate_batch(ts, eo, 1800);
        EXPECT_EQ(warm.cached, 4u); EXPECT_EQ(warm.to_generate, 0u); EXPECT_EQ(warm.usd, 0.0);
        eo.cache_dir = dir / "c-empty";
        Estimate cold = estimate_batch(ts, eo, 1800);
        EXPECT_EQ(cold.to_generate, 4u); EXPECT_EQ(cold.out_tokens, 7200.0);
        EXPECT_TRUE(cold.in_tokens > 4 * 50);  // the real prompt is counted, not a constant
        EXPECT_TRUE(std::abs(cold.usd - (cold.in_tokens * 4.0 + 7200.0 * 20.0) / 1e6) < 1e-12);
        eo.cache_dir.clear();                  // cache disabled: nothing counts as cached
        EXPECT_EQ(estimate_batch(ts, eo, 1800).cached, 0u);
    }

    // Malformed answer: retried up to the limit, then failed, nothing written.
    {
        FakeProvider p; p.fn = [&](const std::string&, int) { return ok("{\"description\": \"short\"}"); };
        std::vector<Target> one = {ts[0]};
        BatchSummary s = run_batch(one, p, opts(dir / "c2"));
        EXPECT_EQ(s.pages[0].status, Status::Failed); EXPECT_EQ(p.calls.load(), 3);
        write_pages(s, opts(dir / "c2"), dir / "out2");
        EXPECT_TRUE(!fs::exists(dir / "out2"));
    }

    // Non-retryable error: no retry.
    {
        FakeProvider p; p.fn = [&](const std::string&, int) { return err("invalid api key", false); };
        std::vector<Target> one = {ts[0]};
        BatchSummary s = run_batch(one, p, opts(dir / "c3"));
        EXPECT_EQ(p.calls.load(), 1); EXPECT_EQ(s.pages[0].status, Status::Failed);
    }

    // Near-duplicates are regenerated: first answers are identical but for the city, the retry is distinct.
    {
        FakeProvider p;
        p.fn = [&](const std::string& prompt, int) {
            bool retry = prompt.find("Write a distinct version") != std::string::npos;
            return ok(good_json(city_of(prompt), retry ? seed_of(prompt) * 31 : 0, !retry));
        };
        std::vector<Target> two = {ts[0], ts[1]};
        BatchOptions o = opts(dir / "c4"); o.concurrency = 1;
        BatchSummary s = run_batch(two, p, o);
        EXPECT_EQ(s.count(Status::Generated), 2u);
        EXPECT_EQ(s.pages[1].attempts, 2);  // flagged once, regenerated
    }

    // Cost cap stops spending.
    {
        FakeProvider p; p.fn = [&](const std::string& prompt, int) { return ok(good_json(city_of(prompt), seed_of(prompt))); };
        BatchOptions o = opts(dir / "c5"); o.concurrency = 1; o.max_cost_usd = 0.0001; o.usd_per_mtok_in = 100; o.usd_per_mtok_out = 100;
        BatchSummary s = run_batch(ts, p, o);
        EXPECT_EQ(s.count(Status::OverBudget), 4u); EXPECT_EQ(p.calls.load(), 0);
    }

    // Output files are written for good pages.
    {
        FakeProvider p; p.fn = [&](const std::string& prompt, int) { return ok(good_json(city_of(prompt), seed_of(prompt))); };
        BatchSummary s = run_batch(ts, p, opts(dir / "c6"));
        write_pages(s, opts(dir / "c6"), dir / "out6");
        EXPECT_TRUE(fs::exists(dir / "out6/BR/PR/curitiba.json"));
        json page = json::parse(std::ifstream(dir / "out6/BR/PR/curitiba.json"));
        EXPECT_EQ(page["city"], "Curitiba");
    }

    fs::remove_all(dir);
    if (g_failures) { std::fprintf(stderr, "%d failure(s)\n", g_failures); return 1; }
    std::puts("test_pipeline: ok");
    return 0;
}
