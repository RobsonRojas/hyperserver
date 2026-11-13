// Page pack: all pages of one tenant in a single read-only file that the daemon maps with mmap and serves from
// (openspec: add-pseo-wasm-platform, section 7: static backend). Little-endian, no pointers inside.
//
//   offset 0   "PSP1"                      magic and format version
//   offset 4   u32 count                   number of pages
//   offset 8   count x 136-byte entries, sorted by slug, strictly ascending:
//                char slug[104]            NUL padded; "" is the city page; [a-z0-9-] only
//                u64 html_off, html_len    identity bytes (offsets from the start of the file)
//                u64 gz_off, gz_len        gzip bytes
//   then       the page bodies
//
// A pack is data, not code: View::validate bounds-checks every offset before the daemon serves from it, so a corrupt
// or hostile file can fail to load but cannot make the daemon read outside the mapping.
#pragma once
#include <algorithm>
#include <cstdint>
#include <cstring>
#include <optional>
#include <string>
#include <string_view>
#include <vector>

namespace pseo::pack {

struct RenderedPage { std::string slug, html, gz; };

inline constexpr size_t kSlugMax = 104, kEntrySize = kSlugMax + 32, kHeaderSize = 8, kMaxPages = 100000;
inline constexpr char kMagic[4] = {'P', 'S', 'P', '1'};
inline const char* kFormat = "pack1";

namespace detail {
inline void put32(std::string& s, uint32_t v) { for (int i = 0; i < 4; ++i) s.push_back(static_cast<char>((v >> (8 * i)) & 0xff)); }
inline void put64(std::string& s, uint64_t v) { for (int i = 0; i < 8; ++i) s.push_back(static_cast<char>((v >> (8 * i)) & 0xff)); }
inline uint32_t get32(const uint8_t* p) { uint32_t v = 0; for (int i = 3; i >= 0; --i) v = (v << 8) | p[i]; return v; }
inline uint64_t get64(const uint8_t* p) { uint64_t v = 0; for (int i = 7; i >= 0; --i) v = (v << 8) | p[i]; return v; }
inline bool slug_ok(std::string_view s) {
    for (char c : s) if (!((c >= 'a' && c <= 'z') || (c >= '0' && c <= '9') || c == '-')) return false;
    return s.size() < kSlugMax;
}
}  // namespace detail

// Serializes the pages (any order; they are sorted here). Throws std::invalid_argument on a bad or duplicate slug.
inline std::string write(std::vector<RenderedPage> pages) {
    std::sort(pages.begin(), pages.end(), [](const RenderedPage& a, const RenderedPage& b) { return a.slug < b.slug; });
    for (size_t i = 0; i < pages.size(); ++i) {
        if (!detail::slug_ok(pages[i].slug)) throw std::invalid_argument("bad slug: " + pages[i].slug);
        if (i && pages[i].slug == pages[i - 1].slug) throw std::invalid_argument("duplicate slug: " + pages[i].slug);
    }
    std::string out(kMagic, 4);
    detail::put32(out, static_cast<uint32_t>(pages.size()));
    uint64_t off = kHeaderSize + pages.size() * kEntrySize;
    for (auto& p : pages) {
        std::string slug = p.slug; slug.resize(kSlugMax, '\0');
        out += slug;
        detail::put64(out, off); detail::put64(out, p.html.size()); off += p.html.size();
        detail::put64(out, off); detail::put64(out, p.gz.size()); off += p.gz.size();
    }
    for (auto& p : pages) { out += p.html; out += p.gz; }
    return out;
}

struct Ref { const uint8_t* html = nullptr; size_t html_len = 0; const uint8_t* gz = nullptr; size_t gz_len = 0; };

// Read-only view over a mapped pack.
class View {
public:
    // Checks the whole structure. Returns false and sets `error` if anything is out of bounds or malformed.
    static bool validate(const uint8_t* p, size_t n, std::string& error) {
        if (n < kHeaderSize || std::memcmp(p, kMagic, 4) != 0) { error = "not a pack (bad magic or version)"; return false; }
        uint32_t count = detail::get32(p + 4);
        if (count > kMaxPages) { error = "too many pages"; return false; }
        uint64_t table_end = kHeaderSize + static_cast<uint64_t>(count) * kEntrySize;
        if (table_end > n) { error = "index past end of file"; return false; }
        std::string prev; bool first = true;
        for (uint32_t i = 0; i < count; ++i) {
            const uint8_t* e = p + kHeaderSize + static_cast<size_t>(i) * kEntrySize;
            const void* nul = std::memchr(e, 0, kSlugMax);
            if (!nul) { error = "unterminated slug"; return false; }
            std::string slug(reinterpret_cast<const char*>(e), static_cast<size_t>(static_cast<const uint8_t*>(nul) - e));
            for (size_t k = static_cast<size_t>(static_cast<const uint8_t*>(nul) - e); k < kSlugMax; ++k) if (e[k] != 0) { error = "slug padding is not zero"; return false; }
            if (!detail::slug_ok(slug)) { error = "invalid slug"; return false; }
            if (!first && !(prev < slug)) { error = "slugs not strictly ascending"; return false; }
            prev = slug; first = false;
            for (int f = 0; f < 2; ++f) {
                uint64_t off = detail::get64(e + kSlugMax + 16 * f), len = detail::get64(e + kSlugMax + 16 * f + 8);
                if (off < table_end || off > n || len > n - off) { error = "page out of bounds"; return false; }
                if (len == 0) { error = "empty page"; return false; }
            }
        }
        return true;
    }

    // Precondition: validate() returned true for the same bytes.
    View(const uint8_t* p, size_t n) : p_(p), n_(n), count_(detail::get32(p + 4)) {}
    uint32_t count() const { return count_; }

    std::optional<Ref> find(std::string_view slug) const {
        uint32_t lo = 0, hi = count_;
        while (lo < hi) {
            uint32_t mid = lo + (hi - lo) / 2;
            const uint8_t* e = p_ + kHeaderSize + static_cast<size_t>(mid) * kEntrySize;
            std::string_view s(reinterpret_cast<const char*>(e), strnlen(reinterpret_cast<const char*>(e), kSlugMax));
            int c = s.compare(slug);
            if (c == 0) {
                Ref r;
                r.html = p_ + detail::get64(e + kSlugMax); r.html_len = detail::get64(e + kSlugMax + 8);
                r.gz = p_ + detail::get64(e + kSlugMax + 16); r.gz_len = detail::get64(e + kSlugMax + 24);
                return r;
            }
            if (c < 0) lo = mid + 1; else hi = mid;
        }
        return std::nullopt;
    }

private:
    const uint8_t* p_; size_t n_; uint32_t count_;
};

}  // namespace pseo::pack
