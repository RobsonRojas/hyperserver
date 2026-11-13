// pseo-build: one city page set -> tenant module -> .wasm -> .cwasm + .meta.json
// (openspec: add-pseo-wasm-platform, 3.2 to 3.4).
#pragma once
#include <zlib.h>

#include <cstdio>
#include <filesystem>
#include <fstream>
#include <sstream>
#include <string>
#include <vector>

#include <json.hpp>

#include "render.h"
#include "sha256.h"
#include "validate.h"

namespace pseo {

// Flags shared with the host (wasm_host.h Engine): no GC infrastructure, fuel instrumentation, portable x86-64 baseline
// code (no host-specific CPU features, so an artifact built on the build machine loads on the VPS).
inline const char* kCompileFlags = "-W gc-support=n,function-references=n,gc=n,fuel=1 --target x86_64-unknown-linux-gnu";
inline const int kAbiVersion = 1;

struct BuildOptions {
    RenderOptions render;
    std::filesystem::path wasi_sdk, wasmtime, module_stub;  // wasi-sdk root, `wasmtime` CLI, src/wasm/module_stub.cpp
};

struct BuildResult {
    bool ok = false;
    std::string error, tenant, cwasm_sha256, content_sha256;
    std::filesystem::path cwasm, meta;
    size_t pages = 0;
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

struct RenderedPage { std::string slug, html, gz; };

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

inline void emit_array(std::ostream& o, const std::string& name, const std::string& bytes) {
    o << "static const unsigned char " << name << "[] = {";
    static const char* d = "0123456789abcdef";
    for (size_t i = 0; i < bytes.size(); ++i) {
        if (i % 24 == 0) o << "\n";
        unsigned char c = static_cast<unsigned char>(bytes[i]);
        o << "0x" << d[c >> 4] << d[c & 15] << ",";
    }
    o << "\n0};\n";  // trailing 0 keeps the array non-empty; lengths are explicit
}

inline std::string pages_inc(const std::vector<RenderedPage>& pages) {
    std::ostringstream o;
    o << "struct Page { const char* slug; unsigned slug_len; const unsigned char* html; unsigned html_len; const unsigned char* gz; unsigned gz_len; };\n";
    for (size_t i = 0; i < pages.size(); ++i) { emit_array(o, "h" + std::to_string(i), pages[i].html); emit_array(o, "z" + std::to_string(i), pages[i].gz); }
    o << "static const Page kPages[] = {\n";
    for (size_t i = 0; i < pages.size(); ++i)
        o << "  {\"" << pages[i].slug << "\", " << pages[i].slug.size() << ", h" << i << ", " << pages[i].html.size() << ", z" << i << ", " << pages[i].gz.size() << "},\n";
    o << "};\nstatic const unsigned kPageCount = " << pages.size() << ";\n";
    return o.str();
}

inline bool run_cmd(const std::string& cmd, std::string& output) {
    FILE* p = popen((cmd + " 2>&1").c_str(), "r");
    if (!p) { output = "cannot run command"; return false; }
    char buf[4096]; size_t n; output.clear();
    while ((n = fread(buf, 1, sizeof buf, p)) > 0) output.append(buf, n);
    return pclose(p) == 0;
}
inline std::string q(const std::filesystem::path& p) { return "'" + p.string() + "'"; }

inline std::string read_file(const std::filesystem::path& p) { std::ifstream f(p, std::ios::binary); return std::string((std::istreambuf_iterator<char>(f)), {}); }

inline std::string cmd_version(const std::filesystem::path& wasmtime) {
    std::string out; run_cmd(q(wasmtime) + " --version", out);
    while (!out.empty() && (out.back() == '\n' || out.back() == '\r')) out.pop_back();
    return out;
}

inline BuildResult build_tenant(const nlohmann::json& page, const BuildOptions& opt, const std::filesystem::path& out_dir) {
    namespace fs = std::filesystem;
    BuildResult r;
    r.tenant = tenant_id(page);
    try {
        auto pages = render_all(page, r.tenant, opt.render);
        r.pages = pages.size();
        Sha256 ch; for (auto& p : pages) { ch.update(p.slug); ch.update("\n"); ch.update(p.html); ch.update("\n"); }
        r.content_sha256 = ch.hex();

        fs::create_directories(out_dir);
        // Fixed-name work dir per tenant: nothing path-dependent ends up in the artifact (stripped, no debug info).
        fs::path work = out_dir / (".work-" + r.tenant);
        fs::remove_all(work); fs::create_directories(work);
        std::ofstream(work / "pages.inc", std::ios::binary) << pages_inc(pages);

        std::string out;
        fs::path wasm = work / "module.wasm";
        std::string cc = q(opt.wasi_sdk / "bin" / "clang++") + " --target=wasm32-unknown-unknown -std=c++20 -O2 -nostdlib -fno-exceptions -fno-rtti "
                         "-ffile-prefix-map=" + work.string() + "=. -I" + q(work) + " -Wl,--no-entry -Wl,--strip-all -o " + q(wasm) + " " + q(opt.module_stub);
        if (!run_cmd(cc, out)) { r.error = "clang failed: " + out; fs::remove_all(work); return r; }

        r.cwasm = out_dir / (r.tenant + ".cwasm");
        r.meta = out_dir / (r.tenant + ".meta.json");
        fs::path tmp = work / "module.cwasm";
        if (!run_cmd(q(opt.wasmtime) + " compile " + kCompileFlags + " -o " + q(tmp) + " " + q(wasm), out)) { r.error = "wasmtime compile failed: " + out; fs::remove_all(work); return r; }
        std::string bytes = read_file(tmp);
        r.cwasm_sha256 = Sha256::of(bytes);
        fs::rename(tmp, r.cwasm);

        nlohmann::json meta = {{"abi", kAbiVersion}, {"tenant", r.tenant}, {"niche", page["niche"]}, {"city", page["city"]},
                               {"pages", r.pages}, {"content_sha256", r.content_sha256}, {"cwasm_sha256", r.cwasm_sha256},
                               {"cwasm_bytes", bytes.size()}, {"wasmtime", cmd_version(opt.wasmtime)}, {"compile_flags", kCompileFlags},
                               {"wasm_sha256", Sha256::of(read_file(wasm))}};
        std::ofstream(r.meta) << meta.dump(2) << "\n";
        fs::remove_all(work);
        r.ok = true;
    } catch (const std::exception& e) { r.error = e.what(); }
    return r;
}

}  // namespace pseo
