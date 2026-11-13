// Wasmtime host side: loads a .cwasm page module and serves pages from its linear memory
// (openspec: add-pseo-wasm-platform, 3.5 and 4.4). Shared by the tests and the daemon.
//
// Sandbox: the module is instantiated with NO imports (no WASI, no filesystem, no network, no environment). Memory is
// capped by the store limiter and every call gets a fixed fuel budget, so a runaway page cannot stall the host.
//
// SECURITY: wasmtime_module_deserialize_file trusts its input as native code. Only load artifacts produced by pseo-build
// and verify them against their .meta.json hash first (the daemon does this when it scans the artifact directory).
#pragma once
#include <wasmtime.h>

#include <cstdint>
#include <cstring>
#include <memory>
#include <optional>
#include <string>
#include <string_view>

namespace pseo::wasm {

struct Limits {
    int64_t max_memory_bytes = 16 << 20;   // per instance linear memory
    uint64_t fuel_per_call = 20'000'000;   // roughly tens of ms of work; page lookup needs far less
};

inline std::string describe(wasmtime_error_t* err, wasm_trap_t* trap = nullptr) {
    std::string out;
    wasm_byte_vec_t msg;
    if (err) { wasmtime_error_message(err, &msg); out.assign(msg.data, msg.size); wasm_byte_vec_delete(&msg); wasmtime_error_delete(err); }
    else if (trap) { wasm_trap_message(trap, &msg); out.assign(msg.data, msg.size); wasm_byte_vec_delete(&msg); wasm_trap_delete(trap); }
    return out;
}

class Engine {
public:
    Engine() {
        wasm_config_t* cfg = wasm_config_new();
        wasmtime_config_consume_fuel_set(cfg, true);
        // Must mirror the flags of `wasmtime compile` in pseo-build (kCompileFlags): artifacts record the GC setup they
        // were compiled for, and the CLI and C API defaults differ. Pages use no GC types, so GC is off on both sides.
        wasmtime_config_wasm_gc_set(cfg, false);
        wasmtime_config_wasm_function_references_set(cfg, false);
        engine_ = wasm_engine_new_with_config(cfg);
    }
    ~Engine() { if (engine_) wasm_engine_delete(engine_); }
    Engine(const Engine&) = delete;
    Engine& operator=(const Engine&) = delete;
    wasm_engine_t* get() const { return engine_; }
private:
    wasm_engine_t* engine_ = nullptr;
};

// A deserialized module. The file is mmap'd by Wasmtime, so code pages stay reclaimable by the kernel.
class Module {
public:
    static std::unique_ptr<Module> open(Engine& e, const std::string& path, std::string& error) {
        auto m = std::unique_ptr<Module>(new Module());
        wasmtime_error_t* err = wasmtime_module_deserialize_file(e.get(), path.c_str(), &m->module_);
        if (err) { error = describe(err); return nullptr; }  // e.g. built by another Wasmtime version or CPU features
        return m;
    }
    ~Module() { if (module_) wasmtime_module_delete(module_); }
    Module(const Module&) = delete;
    Module& operator=(const Module&) = delete;
    wasmtime_module_t* get() const { return module_; }
private:
    Module() = default;
    wasmtime_module_t* module_ = nullptr;
};

struct PageRef {
    const uint8_t* html = nullptr; size_t html_len = 0;
    const uint8_t* gzip = nullptr; size_t gzip_len = 0;
};

class Instance {
public:
    static std::unique_ptr<Instance> create(Engine& e, Module& m, const Limits& lim, std::string& error) {
        auto in = std::unique_ptr<Instance>(new Instance());
        in->lim_ = lim;
        in->store_ = wasmtime_store_new(e.get(), nullptr, nullptr);
        wasmtime_store_limiter(in->store_, lim.max_memory_bytes, 10'000, 1, 4, 1);
        in->ctx_ = wasmtime_store_context(in->store_);
        wasmtime_context_set_fuel(in->ctx_, lim.fuel_per_call);
        wasm_trap_t* trap = nullptr;
        if (wasmtime_error_t* err = wasmtime_instance_new(in->ctx_, m.get(), nullptr, 0, &in->inst_, &trap)) { error = describe(err); return nullptr; }
        if (trap) { error = "trap while instantiating: " + describe(nullptr, trap); return nullptr; }
        if (!in->bind(error)) return nullptr;
        return in;
    }
    ~Instance() { if (store_) wasmtime_store_delete(store_); }
    Instance(const Instance&) = delete;
    Instance& operator=(const Instance&) = delete;

    int page_count() { int r = 0; call(f_count_, nullptr, 0, r); return r; }

    // Pointers in the result point into the instance's linear memory and stay valid until the next call.
    // Returns nullopt for an unknown slug. `failed` is set when the module trapped (caller must drop the instance).
    std::optional<PageRef> lookup(std::string_view slug, bool* failed = nullptr) {
        if (failed) *failed = false;
        if (slug.size() > static_cast<size_t>(slug_cap_)) return std::nullopt;
        uint8_t* base = wasmtime_memory_data(ctx_, &mem_);
        size_t size = wasmtime_memory_data_size(ctx_, &mem_);
        if (static_cast<size_t>(slug_off_) + slug.size() > size) { if (failed) *failed = true; return std::nullopt; }
        std::memcpy(base + slug_off_, slug.data(), slug.size());
        int idx = 0;
        int32_t a = static_cast<int32_t>(slug.size());
        if (!call(f_lookup_, &a, 1, idx)) { if (failed) *failed = true; return std::nullopt; }
        if (idx < 0) return std::nullopt;
        int32_t ia = idx; int hp = 0, hl = 0, gp = 0, gl = 0;
        if (!call(f_html_ptr_, &ia, 1, hp) || !call(f_html_len_, &ia, 1, hl) || !call(f_gz_ptr_, &ia, 1, gp) || !call(f_gz_len_, &ia, 1, gl)) {
            if (failed) *failed = true;
            return std::nullopt;
        }
        base = wasmtime_memory_data(ctx_, &mem_);
        size = wasmtime_memory_data_size(ctx_, &mem_);
        auto ok = [&](int p, int l) { return p >= 0 && l >= 0 && static_cast<size_t>(p) + static_cast<size_t>(l) <= size; };
        if (!ok(hp, hl) || !ok(gp, gl)) {
            if (failed) *failed = true;
            return std::nullopt;
        }
        PageRef r; r.html = base + hp; r.html_len = static_cast<size_t>(hl); r.gzip = base + gp; r.gzip_len = static_cast<size_t>(gl);
        return r;
    }

    size_t memory_bytes() { return wasmtime_memory_data_size(ctx_, &mem_); }
    const std::string& last_error() const { return last_error_; }

private:
    Instance() = default;

    bool func(const char* name, wasmtime_func_t& out, std::string& error) {
        wasmtime_extern_t item;
        if (!wasmtime_instance_export_get(ctx_, &inst_, name, std::strlen(name), &item) || item.kind != WASMTIME_EXTERN_FUNC) {
            error = std::string("module does not export function ") + name; return false;
        }
        out = item.of.func; return true;
    }

    bool call(const wasmtime_func_t& f, const int32_t* args, size_t nargs, int& result) {
        wasmtime_val_t in[1]; wasmtime_val_t out[1];
        for (size_t i = 0; i < nargs; ++i) { in[i].kind = WASMTIME_I32; in[i].of.i32 = args[i]; }
        wasmtime_context_set_fuel(ctx_, lim_.fuel_per_call);  // fresh budget for every call
        wasm_trap_t* trap = nullptr;
        wasmtime_error_t* err = wasmtime_func_call(ctx_, &f, in, nargs, out, 1, &trap);
        if (err || trap) { last_error_ = describe(err, trap); return false; }
        result = out[0].of.i32;
        return true;
    }

    bool bind(std::string& error) {
        wasmtime_extern_t item;
        if (!wasmtime_instance_export_get(ctx_, &inst_, "memory", 6, &item) || item.kind != WASMTIME_EXTERN_MEMORY) { error = "module does not export memory"; return false; }
        mem_ = item.of.memory;
        wasmtime_func_t abi, buf, cap;
        if (!func("pseo_abi_version", abi, error) || !func("pseo_slug_buf", buf, error) || !func("pseo_slug_cap", cap, error) ||
            !func("pseo_page_count", f_count_, error) || !func("pseo_lookup", f_lookup_, error) || !func("pseo_html_ptr", f_html_ptr_, error) ||
            !func("pseo_html_len", f_html_len_, error) || !func("pseo_gzip_ptr", f_gz_ptr_, error) || !func("pseo_gzip_len", f_gz_len_, error))
            return false;
        int v = 0;
        if (!call(abi, nullptr, 0, v)) { error = "module start failed: " + last_error_; return false; }
        if (v != 1) { error = "unsupported module ABI version " + std::to_string(v); return false; }
        if (!call(buf, nullptr, 0, slug_off_) || !call(cap, nullptr, 0, slug_cap_) || slug_off_ <= 0 || slug_cap_ <= 0) { error = "bad slug buffer"; return false; }
        return true;
    }

    Limits lim_;
    wasmtime_store_t* store_ = nullptr;
    wasmtime_context_t* ctx_ = nullptr;
    wasmtime_instance_t inst_{};
    wasmtime_memory_t mem_{};
    wasmtime_func_t f_count_{}, f_lookup_{}, f_html_ptr_{}, f_html_len_{}, f_gz_ptr_{}, f_gz_len_{};
    int slug_off_ = 0, slug_cap_ = 0;
    std::string last_error_;
};

}  // namespace pseo::wasm
