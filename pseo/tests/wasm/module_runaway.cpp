// TEST ONLY: same ABI as module_stub.cpp, but the slug "loop" never returns (a runaway page). Used to prove that fuel
// limits abort the request and that the host discards the instance.
// Page module compiled to wasm32 (freestanding, no libc, no WASI imports). pages.inc is generated per tenant by
// pseo-build and defines: struct Page, kPages[], kPageCount. The host reads page bytes straight from linear memory.
#include "pages.inc"

namespace {
char g_slug[128];
unsigned g_cur = 0;
bool eq(const char* a, unsigned al, const char* b, unsigned bl) {
    if (al != bl) return false;
    for (unsigned i = 0; i < al; ++i) if (a[i] != b[i]) return false;
    return true;
}
}  // namespace

extern "C" {
// ABI v1. All offsets are into this module's own linear memory.
__attribute__((export_name("pseo_abi_version"))) int pseo_abi_version() { return 1; }
__attribute__((export_name("pseo_slug_buf"))) char* pseo_slug_buf() { return g_slug; }
__attribute__((export_name("pseo_slug_cap"))) int pseo_slug_cap() { return static_cast<int>(sizeof g_slug); }
__attribute__((export_name("pseo_page_count"))) int pseo_page_count() { return static_cast<int>(kPageCount); }
// Looks up the slug previously written into pseo_slug_buf(); returns the page index or -1.
__attribute__((export_name("pseo_lookup"))) int pseo_lookup(int len) {
    if (len < 0 || len > static_cast<int>(sizeof g_slug)) return -1;
    if (len == 4 && g_slug[0] == 'l' && g_slug[1] == 'o' && g_slug[2] == 'o' && g_slug[3] == 'p') { volatile unsigned spin = 0; for (;;) spin = spin + 1; }
    for (unsigned i = 0; i < kPageCount; ++i)
        if (eq(kPages[i].slug, kPages[i].slug_len, g_slug, static_cast<unsigned>(len))) return static_cast<int>(i);
    return -1;
}
__attribute__((export_name("pseo_html_ptr"))) const unsigned char* pseo_html_ptr(int i) { return kPages[i].html; }
__attribute__((export_name("pseo_html_len"))) int pseo_html_len(int i) { return static_cast<int>(kPages[i].html_len); }
__attribute__((export_name("pseo_gzip_ptr"))) const unsigned char* pseo_gzip_ptr(int i) { return kPages[i].gz; }
__attribute__((export_name("pseo_gzip_len"))) int pseo_gzip_len(int i) { return static_cast<int>(kPages[i].gz_len); }
}
