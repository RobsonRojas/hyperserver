// ASCII slug normalisation for place names (openspec: add-pseo-wasm-platform, 1.3).
#pragma once
#include <cstdint>
#include <string>

namespace pseo {

// Decode one UTF-8 code point starting at s[i]; advances i. Invalid bytes decode as themselves.
inline uint32_t next_codepoint(const std::string& s, size_t& i) {
    unsigned char c = static_cast<unsigned char>(s[i++]);
    if (c < 0x80) return c;
    int extra = (c >= 0xF0) ? 3 : (c >= 0xE0) ? 2 : (c >= 0xC0) ? 1 : 0;
    uint32_t cp = extra == 3 ? (c & 0x07) : extra == 2 ? (c & 0x0F) : extra == 1 ? (c & 0x1F) : c;
    while (extra-- > 0 && i < s.size() && (static_cast<unsigned char>(s[i]) & 0xC0) == 0x80)
        cp = (cp << 6) | (static_cast<unsigned char>(s[i++]) & 0x3F);
    return cp;
}

// Latin letters with diacritics -> base ASCII letters (Latin-1 Supplement and Latin Extended-A).
inline const char* fold_latin(uint32_t cp) {
    static const char* l1[] = {  // U+00C0..U+00FF
        "a","a","a","a","a","a","ae","c","e","e","e","e","i","i","i","i",
        "d","n","o","o","o","o","o","","o","u","u","u","u","y","th","ss",
        "a","a","a","a","a","a","ae","c","e","e","e","e","i","i","i","i",
        "d","n","o","o","o","o","o","","o","u","u","u","u","y","th","y"};
    if (cp >= 0xC0 && cp <= 0xFF) return l1[cp - 0xC0];
    if (cp >= 0x100 && cp <= 0x17F) {
        static const char* ext[] = {  // U+0100..U+017F, one letter per code point
            "a","a","a","a","a","a","c","c","c","c","c","c","c","c","d","d",
            "d","d","e","e","e","e","e","e","e","e","e","e","g","g","g","g",
            "g","g","g","g","h","h","h","h","i","i","i","i","i","i","i","i",
            "i","i","ij","ij","j","j","k","k","k","l","l","l","l","l","l","l",
            "l","l","l","n","n","n","n","n","n","n","n","n","o","o","o","o",
            "o","o","oe","oe","r","r","r","r","r","r","s","s","s","s","s","s",
            "s","s","t","t","t","t","t","t","u","u","u","u","u","u","u","u",
            "u","u","u","u","w","w","y","y","y","z","z","z","z","z","z","s"};
        return ext[cp - 0x100];
    }
    return nullptr;
}

// "São José dos Pinhais" -> "sao-jose-dos-pinhais". Anything outside [a-z0-9] separates words.
inline std::string slugify(const std::string& name) {
    std::string out;
    bool pending_dash = false;
    auto put = [&](const std::string& piece) {
        if (piece.empty()) return;
        if (pending_dash && !out.empty()) out += '-';
        pending_dash = false;
        out += piece;
    };
    for (size_t i = 0; i < name.size();) {
        uint32_t cp = next_codepoint(name, i);
        if (cp < 0x80) {
            char c = static_cast<char>(cp);
            if (c >= 'A' && c <= 'Z') c = static_cast<char>(c - 'A' + 'a');
            if ((c >= 'a' && c <= 'z') || (c >= '0' && c <= '9')) put(std::string(1, c));
            else pending_dash = true;
        } else if (const char* f = fold_latin(cp)) {
            if (*f) put(f); else pending_dash = true;
        } else {
            pending_dash = true;
        }
    }
    return out;
}

}  // namespace pseo
