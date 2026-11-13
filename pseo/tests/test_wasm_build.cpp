// Page build (HTML -> wasm -> .cwasm) and the host sandbox (openspec: add-pseo-wasm-platform, 3.1 to 3.5, 4.4).
// Skips (exit 77) when the toolchain was not fetched.
#include <unistd.h>
#include <zlib.h>

#include <filesystem>
#include <fstream>

#include "build.h"
#include "expect.h"
#include "wasm_host.h"

using namespace pseo;
namespace fs = std::filesystem;

static std::string gunzip(const uint8_t* p, size_t n) {
    z_stream z{}; inflateInit2(&z, 15 + 16);
    std::string out(1 << 20, '\0');
    z.next_in = const_cast<Bytef*>(p); z.avail_in = static_cast<uInt>(n); z.next_out = reinterpret_cast<Bytef*>(out.data()); z.avail_out = static_cast<uInt>(out.size());
    int rc = inflate(&z, Z_FINISH); out.resize(z.total_out); inflateEnd(&z);
    return rc == Z_STREAM_END ? out : std::string("<inflate failed>");
}

static nlohmann::json fixture() {
    using nlohmann::json;
    json faqs = json::array();
    for (int i = 0; i < 3; ++i) faqs.push_back({{"question", "Pergunta " + std::to_string(i) + " sobre Curitiba </script><b>?"}, {"answer", "Resposta \"com aspas\" & simbolos <i>numero " + std::to_string(i) + "</i> para Curitiba."}});
    return {{"niche", "encanador 24h"}, {"country", "BR"}, {"state", "PR"}, {"state_name", "Paraná"}, {"city", "Curitiba"}, {"slug", "curitiba"},
            {"population", 1800000},
            {"neighborhoods", {{{"name", "Água Verde"}, {"slug", "agua-verde"}}, {{"name", "Batel"}, {"slug", "batel"}}}},
            {"content", {{"description", std::string("Atendimento de encanador em Curitiba para casas e empresas. ") + std::string(200, 'x') + " fim"},
                         {"faqs", faqs}, {"local_facts", {"Muitas casas antigas na cidade"}}}}};
}

int main() {
    fs::path root = PSEO_ROOT;
    BuildOptions bo;
    bo.wasi_sdk = root / "third_party/wasi-sdk"; bo.wasmtime = root / "third_party/wasmtime-cli/wasmtime"; bo.module_stub = root / "src/wasm/module_stub.cpp";
    if (!fs::exists(bo.wasmtime) || !fs::exists(bo.wasi_sdk / "bin/clang++")) { std::puts("skip: run pseo/tools/fetch_toolchain.sh"); return 77; }
    bo.render.base_domain = "paginas.test"; bo.render.contact_url = "https://wa.me/5500000000000";

    fs::path dir = fs::temp_directory_path() / ("pseo-wasm-" + std::to_string(getpid()));
    fs::remove_all(dir);
    auto page = fixture();

    // Build twice into different directories: identical artifact (reproducible build).
    BuildResult a = build_tenant(page, bo, dir / "a");
    if (!a.ok) { std::fprintf(stderr, "build failed: %s\n", a.error.c_str()); return 1; }
    BuildResult b = build_tenant(page, bo, dir / "b");
    EXPECT_TRUE(b.ok);
    EXPECT_EQ(a.tenant, "encanador-24h-curitiba");
    EXPECT_EQ(a.pages, 3u);
    EXPECT_EQ(a.cwasm_sha256, b.cwasm_sha256);
    EXPECT_EQ(Sha256::of(read_file(a.cwasm)), a.cwasm_sha256);
    EXPECT_TRUE(!fs::exists(dir / "a" / ".work-encanador-24h-curitiba"));  // work dir cleaned
    // Changed content gives a different hash.
    auto page2 = fixture(); page2["content"]["description"] = std::string("Outra descricao de Curitiba. ") + std::string(300, 'y');
    EXPECT_TRUE(build_tenant(page2, bo, dir / "c").cwasm_sha256 != a.cwasm_sha256);

    // Metadata.
    nlohmann::json meta = nlohmann::json::parse(read_file(a.meta));
    EXPECT_EQ(meta["pages"].get<int>(), 3); EXPECT_EQ(meta["abi"].get<int>(), kAbiVersion);
    EXPECT_EQ(meta["cwasm_sha256"].get<std::string>(), a.cwasm_sha256);
    EXPECT_TRUE(meta["wasmtime"].get<std::string>().find("wasmtime 50") == 0);
    EXPECT_TRUE(meta["compile_flags"].get<std::string>().find("gc-support=n") != std::string::npos);

    // The artifact opens in the host and serves the expected pages from its linear memory.
    wasm::Engine engine; std::string err;
    auto mod = wasm::Module::open(engine, a.cwasm.string(), err);
    if (!mod) { std::fprintf(stderr, "open failed: %s\n", err.c_str()); return 1; }
    auto inst = wasm::Instance::create(engine, *mod, {}, err);
    if (!inst) { std::fprintf(stderr, "instantiate failed: %s\n", err.c_str()); return 1; }
    EXPECT_EQ(inst->page_count(), 3);

    auto city = inst->lookup("");
    EXPECT_TRUE(city.has_value());
    std::string html(reinterpret_cast<const char*>(city->html), city->html_len);
    EXPECT_TRUE(html.rfind("<!doctype html>", 0) == 0);
    EXPECT_TRUE(html.find("<h1>Encanador 24h em Curitiba</h1>") != std::string::npos);
    EXPECT_TRUE(html.find("<link rel=\"canonical\" href=\"https://encanador-24h-curitiba.paginas.test/\">") != std::string::npos);
    EXPECT_TRUE(html.find("\"@type\":\"FAQPage\"") != std::string::npos);
    EXPECT_TRUE(html.find("noindex") == std::string::npos);                       // city page is indexable
    EXPECT_TRUE(html.find("https://wa.me/5500000000000") != std::string::npos);
    EXPECT_TRUE(html.find("OpenStreetMap") != std::string::npos);                 // attribution is mandatory
    EXPECT_TRUE(html.find("href=\"/batel\"") != std::string::npos);
    // Escaping: no raw injected markup, no </script> breakout inside the JSON-LD.
    EXPECT_TRUE(html.find("<b>?") == std::string::npos);
    EXPECT_TRUE(html.find("Resposta &quot;com aspas&quot; &amp; simbolos &lt;i&gt;") != std::string::npos);
    size_t ld = html.find("application/ld+json"); size_t ld_end = html.find("</script>", ld);
    EXPECT_TRUE(html.substr(ld, ld_end - ld).find('<') == std::string::npos);  // every < is \\u003c inside the JSON-LD
    EXPECT_TRUE(html.substr(ld, ld_end - ld).find("\\u003c/script") != std::string::npos);
    // Meta description is cut on a word boundary and stays short.
    size_t d0 = html.find("name=\"description\" content=\""); size_t d1 = html.find('"', d0 + 28);
    EXPECT_TRUE(d1 - (d0 + 28) <= 170);
    // Gzip variant decompresses to the same bytes.
    EXPECT_TRUE(gunzip(city->gzip, city->gzip_len) == html);
    EXPECT_TRUE(city->gzip_len < city->html_len);

    auto nb = inst->lookup("batel");
    EXPECT_TRUE(nb.has_value());
    std::string nh(reinterpret_cast<const char*>(nb->html), nb->html_len);
    EXPECT_TRUE(nh.find("<h1>Encanador 24h em Batel (Curitiba)</h1>") != std::string::npos);
    EXPECT_TRUE(nh.find("noindex,follow") != std::string::npos);                  // neighborhood pages are noindex by default
    EXPECT_TRUE(nh.find("href=\"/agua-verde\"") != std::string::npos && nh.find("href=\"/batel\"") == std::string::npos);
    EXPECT_TRUE(inst->lookup("agua-verde").has_value());

    // Unknown slug: nothing, and not a failure. Over-long slug: rejected without touching memory.
    bool failed = true;
    EXPECT_TRUE(!inst->lookup("nao-existe", &failed).has_value()); EXPECT_TRUE(!failed);
    EXPECT_TRUE(!inst->lookup(std::string(500, 'a'), &failed).has_value());
    // Repeated lookups keep working (fuel is refilled per call).
    for (int i = 0; i < 2000; ++i) EXPECT_TRUE(inst->lookup("batel").has_value());

    // Sandbox: a module cannot import anything, so the host provides no capabilities.
    // Memory cap: instantiating under a tiny memory limit fails cleanly instead of crashing.
    wasm::Limits tiny; tiny.max_memory_bytes = 64 * 1024;
    EXPECT_TRUE(wasm::Instance::create(engine, *mod, tiny, err) == nullptr);
    // Fuel cap: with almost no fuel the first call traps and the failure is reported.
    wasm::Limits starved; starved.fuel_per_call = 1;
    auto st = wasm::Instance::create(engine, *mod, starved, err);
    EXPECT_TRUE(st == nullptr);

    // A flavour of artifact the host cannot use (wrong flags) is refused with a message.
    { std::string e2; fs::path bad = dir / "bad.cwasm"; std::ofstream(bad) << "not a module";
      EXPECT_TRUE(wasm::Module::open(engine, bad.string(), e2) == nullptr); EXPECT_TRUE(!e2.empty()); }

    fs::remove_all(dir);
    if (g_failures) { std::fprintf(stderr, "%d failure(s)\n", g_failures); return 1; }
    std::puts("test_wasm_build: ok");
    return 0;
}
