// Validation of the LLM answer before anything is compiled (openspec: add-pseo-wasm-platform, 2.5 and 2.6).
#pragma once
#include <algorithm>
#include <cctype>
#include <set>
#include <string>
#include <unordered_set>
#include <vector>

#include <json.hpp>

#include "slug.h"
#include "targets.h"

namespace pseo {

using json = nlohmann::json;

// Schema the model must follow. Sent as part of the master prompt and enforced again by validate_content().
inline const char* kOutputSchemaText =
    "{\"description\": string (300-1500 chars), "
    "\"faqs\": [{\"question\": string, \"answer\": string}] (3 to 8 items), "
    "\"local_facts\": [string] (1 to 6 items; only facts that are generic and verifiable, no phone numbers, "
    "addresses, prices, laws or company names)}";

inline std::string master_prompt(const std::string& niche, const Target& t, const std::string& language, int version) {
    std::string n;
    for (size_t i = 0; i < t.neighborhoods.size() && i < 12; ++i) n += (i ? ", " : "") + t.neighborhoods[i].name;
    return "You write content for a local landing page (prompt v" + std::to_string(version) + ").\n"
           "Niche: " + niche + "\nCity: " + t.city_name + " (" + t.state_name + ", " + t.country + ")\n"
           "Population: " + std::to_string(t.population) + "\nNeighborhoods: " + (n.empty() ? "(none)" : n) + "\n"
           "Language: " + language + "\n"
           "Rules: be specific to this city; do not invent phone numbers, addresses, prices, regulations or company "
           "names; no placeholders; do not copy generic text that would fit any city.\n"
           "Answer with ONLY a JSON object of this shape: " + kOutputSchemaText;
}

struct Validation { bool ok = false; std::string error; json content; };

inline std::string lower(std::string s) { for (auto& c : s) c = static_cast<char>(std::tolower(static_cast<unsigned char>(c))); return s; }

inline std::vector<std::string> words(const std::string& s) {
    std::vector<std::string> w; std::string cur;
    for (size_t i = 0; i < s.size();) {
        uint32_t cp = next_codepoint(s, i);
        bool letter = cp >= 0x80 || std::isalnum(static_cast<int>(cp));
        if (letter) { if (cp < 0x80) cur += static_cast<char>(std::tolower(static_cast<int>(cp))); else cur += '?'; }
        else if (!cur.empty()) { w.push_back(cur); cur.clear(); }
    }
    if (!cur.empty()) w.push_back(cur);
    return w;
}

// Cheap stop-word language check: enough to catch an answer written in the wrong language.
inline bool matches_language(const std::string& text, const std::string& lang) {
    static const std::unordered_set<std::string> pt = {"de","da","do","em","para","com","uma","que","os","as","um","na","no","por","mais","se","dos"};
    static const std::unordered_set<std::string> en = {"the","and","of","to","in","for","with","is","are","on","that","your","you","a"};
    static const std::unordered_set<std::string> es = {"de","la","el","en","y","los","las","para","con","una","que","por","del","un"};
    static const std::unordered_set<std::string> fr = {"de","la","le","et","les","des","en","pour","avec","une","que","du","un","dans"};
    const std::unordered_set<std::string>* set = lang == "pt" ? &pt : lang == "en" ? &en : lang == "es" ? &es : lang == "fr" ? &fr : nullptr;
    if (!set) return true;  // unknown language: do not block
    auto w = words(text);
    if (w.size() < 20) return true;
    size_t hits = 0;
    for (auto& x : w) hits += set->count(x);
    return hits * 100 >= w.size() * 8;  // at least 8% stop words
}

inline std::string language_for(const std::string& country_iso) {
    if (country_iso == "BR" || country_iso == "PT") return "pt";
    if (country_iso == "ES" || country_iso == "MX" || country_iso == "AR" || country_iso == "CL" || country_iso == "CO") return "es";
    if (country_iso == "FR") return "fr";
    return "en";
}

inline Validation validate_content(const std::string& raw, const Target& t) {
    Validation v;
    auto fail = [&](const std::string& m) { v.ok = false; v.error = m; return v; };
    json j = json::parse(raw, nullptr, false);
    if (j.is_discarded() || !j.is_object()) return fail("not a JSON object");
    if (!j.contains("description") || !j["description"].is_string()) return fail("missing description");
    const std::string desc = j["description"];
    if (desc.size() < 300 || desc.size() > 1500) return fail("description length out of range");
    if (!j.contains("faqs") || !j["faqs"].is_array()) return fail("missing faqs");
    if (j["faqs"].size() < 3 || j["faqs"].size() > 8) return fail("faqs must have 3 to 8 items");
    std::string all = desc;
    for (auto& f : j["faqs"]) {
        if (!f.is_object() || !f.contains("question") || !f["question"].is_string() || !f.contains("answer") || !f["answer"].is_string())
            return fail("faq item needs question and answer");
        std::string q = f["question"], a = f["answer"];
        if (q.empty() || a.size() < 20 || a.size() > 800) return fail("faq text length out of range");
        all += " " + q + " " + a;
    }
    if (!j.contains("local_facts") || !j["local_facts"].is_array() || j["local_facts"].empty() || j["local_facts"].size() > 6)
        return fail("local_facts must have 1 to 6 items");
    for (auto& f : j["local_facts"]) {
        if (!f.is_string() || f.get<std::string>().empty()) return fail("local_facts items must be strings");
        all += " " + f.get<std::string>();
    }
    std::string low = lower(all);
    for (const char* ph : {"{{", "}}", "[cidade]", "[city]", "lorem ipsum", "todo:", "[todo", "tbd", "<city>", "xxx", "[nome", "[name"})
        if (low.find(ph) != std::string::npos) return fail(std::string("placeholder left in text: ") + ph);
    if (slugify(all).find(t.city_slug) == std::string::npos) return fail("text never mentions the city");
    if (!matches_language(all, language_for(t.country))) return fail("text is not in the expected language");
    v.ok = true; v.content = std::move(j);
    return v;
}

// Near-duplicate detection across a batch: word 3-shingles with the city name masked, compared by Jaccard similarity.
inline std::set<std::string> shingles(const json& content, const Target& t) {
    std::string text = content["description"].get<std::string>();
    for (auto& f : content["faqs"]) text += " " + f["question"].get<std::string>() + " " + f["answer"].get<std::string>();
    std::string masked = slugify(t.city_name);
    auto w = words(text);
    auto cw = words(t.city_name);
    std::set<std::string> out;
    for (size_t i = 0; i + 2 < w.size(); ++i) {
        std::string s;
        for (size_t k = 0; k < 3; ++k) {
            bool is_city = std::find(cw.begin(), cw.end(), w[i + k]) != cw.end();
            s += (is_city ? "#" : w[i + k]) + " ";
        }
        out.insert(s);
    }
    return out;
}

inline double jaccard(const std::set<std::string>& a, const std::set<std::string>& b) {
    if (a.empty() || b.empty()) return 0;
    size_t inter = 0;
    for (auto& x : a) inter += b.count(x);
    return static_cast<double>(inter) / static_cast<double>(a.size() + b.size() - inter);
}

}  // namespace pseo
