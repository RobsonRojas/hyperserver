// pseo-build: one city page set -> tenant pack (.pack) + .meta.json (openspec: add-pseo-wasm-platform, section 7).
#pragma once
#include <zlib.h>

#include <cstdio>
#include <filesystem>
#include <fstream>
#include <sstream>
#include <string>
#include <vector>

#include <json.hpp>

#include "pack.h"
#include "render.h"
#include "sha256.h"
#include "validate.h"

namespace pseo {

using pack::RenderedPage;

struct BuildOptions { RenderOptions render; };

struct BuildResult {
    bool ok = false;
    std::string error, tenant, pack_sha256, content_sha256;
    std::filesystem::path pack_file, meta;
    size_t pages = 0, pack_bytes = 0;
};

inline std::string tenant_id(const nlohmann::json& page) { return slugify(page["niche"].get<std::string>()) + "-" + page["slug"].get<std::string>(); }

inline std::string gzip_bytes(const std::string& in) {
    z_stream z{};
    if (deflateInit2(&z, 9, Z_DEFLATED, 15 + 16, 9, Z_DEFAULT_STRATEGY) != Z_OK) return {};
    std::string out(deflateBound(&z, static_cast<uLong>(in.size())) + 32, '\0');
    z.next_in = reinterpret_cast<Bytef*>(const_cast<char*>(in.data())); z.avail_in = static_cast<uInt>(in.size());
    z.next_out = reinterpret_cast<Bytef*>(out.data()); z.avail_out = static_cast<uInt>(out.size());
    int rc = deflate(&z, Z_FINISH);
    out.resize(z.total_out);
    deflateEnd(&z);
    return rc == Z_STREAM_END ? out : std::string();
}

inline std::vector<RenderedPage> render_all(const nlohmann::json& page, const std::string& tenant, const RenderOptions& ro) {
    std::string lang = language_for(page["country"].get<std::string>());
    std::vector<RenderedPage> out;
    out.push_back({"", render_page(page, tenant, lang, nullptr, ro), ""});
    std::vector<const nlohmann::json*> ns;
    for (auto& n : page["neighborhoods"]) ns.push_back(&n);
    std::sort(ns.begin(), ns.end(), [](const nlohmann::json* a, const nlohmann::json* b) { return (*a)["slug"].get<std::string>() < (*b)["slug"].get<std::string>(); });
    for (const nlohmann::json* n : ns) out.push_back({(*n)["slug"].get<std::string>(), render_page(page, tenant, lang, n, ro), ""});
    for (auto& p : out) p.gz = gzip_bytes(p.html);
    return out;
}

inline std::string read_file(const std::filesystem::path& p) { std::ifstream f(p, std::ios::binary); return std::string((std::istreambuf_iterator<char>(f)), {}); }

// Writes <tenant>.pack and <tenant>.meta.json. Both are written to a temporary name and renamed, pack first, so a daemon
// that rescans never sees metadata for a pack that is not there yet. Same input gives the same bytes.
inline BuildResult build_tenant(const nlohmann::json& page, const BuildOptions& opt, const std::filesystem::path& out_dir) {
    namespace fs = std::filesystem;
    BuildResult r;
    r.tenant = tenant_id(page);
    try {
        auto pages = render_all(page, r.tenant, opt.render);
        r.pages = pages.size();
        Sha256 ch; for (auto& p : pages) { ch.update(p.slug); ch.update("\n"); ch.update(p.html); ch.update("\n"); }
        r.content_sha256 = ch.hex();
        std::string bytes = pack::write(pages);
        std::string verr;
        if (!pack::View::validate(reinterpret_cast<const uint8_t*>(bytes.data()), bytes.size(), verr)) { r.error = "internal: written pack does not validate: " + verr; return r; }
        r.pack_sha256 = Sha256::of(bytes); r.pack_bytes = bytes.size();

        fs::create_directories(out_dir);
        r.pack_file = out_dir / (r.tenant + ".pack");
        r.meta = out_dir / (r.tenant + ".meta.json");
        fs::path tp = out_dir / (".tmp-" + r.tenant + ".pack"), tm = out_dir / (".tmp-" + r.tenant + ".meta.json");
        { std::ofstream f(tp, std::ios::binary | std::ios::trunc); f.write(bytes.data(), static_cast<std::streamsize>(bytes.size())); if (!f) { r.error = "cannot write pack"; return r; } }
        nlohmann::json meta = {{"format", pack::kFormat}, {"tenant", r.tenant}, {"niche", page["niche"]}, {"city", page["city"]},
                               {"pages", r.pages}, {"content_sha256", r.content_sha256}, {"pack_sha256", r.pack_sha256}, {"pack_bytes", bytes.size()}};
        { std::ofstream f(tm, std::ios::trunc); f << meta.dump(2) << "\n"; if (!f) { r.error = "cannot write metadata"; return r; } }
        fs::rename(tp, r.pack_file);
        fs::rename(tm, r.meta);
        r.ok = true;
    } catch (const std::exception& e) { r.error = e.what(); }
    return r;
}

}  // namespace pseo
