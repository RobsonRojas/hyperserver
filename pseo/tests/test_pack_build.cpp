// Page pack: format, validation of hostile files, and the pages built from a fixture (openspec: add-pseo-wasm-platform, section 7).
#include <unistd.h>
#include <zlib.h>

#include <filesystem>
#include <fstream>

#include "build.h"
#include "expect.h"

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


static bool valid(const std::string& b) { std::string e; return pack::View::validate(reinterpret_cast<const uint8_t*>(b.data()), b.size(), e); }
static std::string why(const std::string& b) { std::string e; pack::View::validate(reinterpret_cast<const uint8_t*>(b.data()), b.size(), e); return e; }

int main() {
    BuildOptions bo;
    bo.render.base_domain = "paginas.test"; bo.render.contact_url = "https://wa.me/5500000000000";
    fs::path dir = fs::temp_directory_path() / ("pseo-pack-" + std::to_string(getpid()));
    fs::remove_all(dir);
    auto page = fixture();

    // Build twice into different directories: identical bytes (reproducible build).
    BuildResult a = build_tenant(page, bo, dir / "a");
    if (!a.ok) { std::fprintf(stderr, "build failed: %s\n", a.error.c_str()); return 1; }
    BuildResult b = build_tenant(page, bo, dir / "b");
    EXPECT_TRUE(b.ok);
    EXPECT_EQ(a.tenant, "encanador-24h-curitiba");
    EXPECT_EQ(a.pages, 3u);
    EXPECT_EQ(a.pack_sha256, b.pack_sha256);
    EXPECT_EQ(Sha256::of(read_file(a.pack_file)), a.pack_sha256);
    EXPECT_TRUE(fs::exists(a.pack_file) && fs::exists(a.meta));
    for (auto& e : fs::directory_iterator(dir / "a")) EXPECT_TRUE(e.path().filename().string().rfind(".tmp-", 0) != 0);  // no temp files left
    auto page2 = fixture(); page2["content"]["description"] = std::string("Outra descricao de Curitiba. ") + std::string(300, 'y');
    EXPECT_TRUE(build_tenant(page2, bo, dir / "c").pack_sha256 != a.pack_sha256);

    nlohmann::json meta = nlohmann::json::parse(read_file(a.meta));
    EXPECT_EQ(meta["pages"].get<int>(), 3); EXPECT_EQ(meta["format"].get<std::string>(), std::string("pack1"));
    EXPECT_EQ(meta["pack_sha256"].get<std::string>(), a.pack_sha256);
    EXPECT_EQ(meta["pack_bytes"].get<size_t>(), fs::file_size(a.pack_file));

    // The pack validates and serves the expected pages.
    std::string bytes = read_file(a.pack_file);
    EXPECT_TRUE(valid(bytes));
    pack::View view(reinterpret_cast<const uint8_t*>(bytes.data()), bytes.size());
    EXPECT_EQ(view.count(), 3u);
    auto city = view.find("");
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
    EXPECT_TRUE(gunzip(city->gz, city->gz_len) == html);
    EXPECT_TRUE(city->gz_len < city->html_len);


    auto nb = view.find("batel");
    EXPECT_TRUE(nb.has_value());
    std::string nh(reinterpret_cast<const char*>(nb->html), nb->html_len);
    EXPECT_TRUE(nh.find("<h1>Encanador 24h em Batel (Curitiba)</h1>") != std::string::npos);
    EXPECT_TRUE(nh.find("noindex,follow") != std::string::npos);                  // neighborhood pages are noindex by default
    EXPECT_TRUE(nh.find("href=\"/agua-verde\"") != std::string::npos && nh.find("href=\"/batel\"") == std::string::npos);
    EXPECT_TRUE(view.find("agua-verde").has_value());
    EXPECT_TRUE(!view.find("nao-existe").has_value());
    EXPECT_TRUE(!view.find(std::string(500, 'a')).has_value());
    EXPECT_TRUE(!view.find("batel ").has_value());  // exact match only

    // pack::write refuses bad slugs; order of the input does not matter.
    bool threw = false; try { pack::write({{"Bad Slug", "x", "y"}}); } catch (const std::invalid_argument&) { threw = true; }
    EXPECT_TRUE(threw);
    threw = false; try { pack::write({{"a", "x", "y"}, {"a", "x", "y"}}); } catch (const std::invalid_argument&) { threw = true; }
    EXPECT_TRUE(threw);
    threw = false; try { pack::write({{std::string(104, 'a'), "x", "y"}}); } catch (const std::invalid_argument&) { threw = true; }
    EXPECT_TRUE(threw);
    EXPECT_EQ(pack::write({{"b", "1", "2"}, {"", "3", "4"}, {"a", "5", "6"}}), pack::write({{"", "3", "4"}, {"a", "5", "6"}, {"b", "1", "2"}}));

    // Hostile or damaged files fail validation instead of being read out of bounds.
    std::string good = pack::write({{"", "<html>city</html>", "gzcity"}, {"a", "<html>a</html>", "gza"}});
    EXPECT_TRUE(valid(good));
    EXPECT_TRUE(!valid(""));
    EXPECT_TRUE(!valid(std::string("PSP1")));                                     // shorter than the header
    { std::string m = good; m[0] = 'X'; EXPECT_TRUE(!valid(m)); }                 // magic
    { std::string m = good; m[3] = '2'; EXPECT_TRUE(!valid(m)); }                 // other format version
    EXPECT_TRUE(!valid(good.substr(0, good.size() - 1)));                         // truncated: last page runs past the end
    EXPECT_TRUE(!valid(good.substr(0, 8 + pack::kEntrySize)));                    // index cut short
    { std::string m = good; m[4] = char(0xff); m[5] = char(0xff); m[6] = char(0xff); m[7] = char(0x7f); EXPECT_TRUE(!valid(m)); }  // huge count
    { std::string m = good; for (int i = 0; i < 8; ++i) m[8 + pack::kSlugMax + i] = char(0xff); EXPECT_TRUE(!valid(m)); }            // offset 2^64-1
    { std::string m = good; for (int i = 0; i < 8; ++i) m[8 + pack::kSlugMax + 8 + i] = char(0xff); EXPECT_TRUE(!valid(m)); }        // length overflow
    { std::string m = good; m[8 + pack::kSlugMax] = 0; EXPECT_TRUE(!valid(m)); }  // offset 0: points into the header
    { std::string m = good; std::fill(m.begin() + 8, m.begin() + 8 + pack::kSlugMax, 'a'); EXPECT_TRUE(!valid(m)); }                // slug without NUL
    { std::string m = good; m[8 + pack::kEntrySize] = 'B'; EXPECT_TRUE(!valid(m)); }                                               // uppercase slug
    { std::string m = good; m[8] = 'z'; EXPECT_TRUE(!valid(m)); }                 // slugs no longer ascending ("z" then "a")
    { std::string m = good; m[8 + 5] = 'q'; EXPECT_TRUE(!valid(m)); }             // junk after the terminator
    { std::string m = pack::write({{"", "", "x"}}); EXPECT_TRUE(!valid(m)); }     // empty page
    EXPECT_EQ(why(""), std::string("not a pack (bad magic or version)"));

    fs::remove_all(dir);
    if (g_failures) { std::fprintf(stderr, "%d failure(s)\n", g_failures); return 1; }
    std::puts("test_pack_build: ok");
    return 0;
}
