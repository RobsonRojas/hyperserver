// HTML for one local landing page (openspec: add-pseo-wasm-platform, 3.1). No JavaScript, inline CSS, JSON-LD FAQPage.
#pragma once
#include <string>
#include <vector>

#include <json.hpp>

#include "slug.h"

namespace pseo {

struct RenderOptions {
    std::string base_domain = "example.com";  // pages live at https://<tenant>.<base_domain>/<slug>
    std::string contact_url;                  // existing lead form / WhatsApp link; no CTA is drawn when empty
    bool index_neighborhoods = false;         // neighborhood pages are noindex unless asked (see design.md)
};

inline std::string html_escape(const std::string& s) {
    std::string o; o.reserve(s.size() + 8);
    for (char c : s) {
        switch (c) { case '&': o += "&amp;"; break; case '<': o += "&lt;"; break; case '>': o += "&gt;"; break;
                     case '"': o += "&quot;"; break; case '\'': o += "&#39;"; break; default: o += c; }
    }
    return o;
}

// Cut at a word boundary without splitting a UTF-8 sequence; adds an ellipsis when it cut.
inline std::string truncate_text(const std::string& s, size_t max_bytes) {
    if (s.size() <= max_bytes) return s;
    size_t cut = max_bytes;
    while (cut > 0 && (static_cast<unsigned char>(s[cut]) & 0xC0) == 0x80) --cut;
    size_t sp = s.rfind(' ', cut);
    if (sp != std::string::npos && sp > max_bytes / 2) cut = sp;
    while (cut > 0 && (s[cut - 1] == ' ' || s[cut - 1] == ',' || s[cut - 1] == '.')) --cut;
    return s.substr(0, cut) + "\xE2\x80\xA6";
}

struct Strings { const char *lang, *in, *neighborhoods, *faq, *facts, *contact, *attribution, *also; };
inline const Strings& strings_for(const std::string& lang) {
    static const Strings pt{"pt-BR", "em", "Bairros atendidos", "Perguntas frequentes", "Sobre a cidade", "Pedir orçamento",
                            "Dados de localidades: IBGE, GeoNames (CC BY 4.0) e © colaboradores do OpenStreetMap (ODbL).", "Atendemos também"};
    static const Strings en{"en", "in", "Neighborhoods we serve", "Frequently asked questions", "About the city", "Request a quote",
                            "Location data: GeoNames (CC BY 4.0) and © OpenStreetMap contributors (ODbL).", "We also serve"};
    static const Strings es{"es", "en", "Barrios atendidos", "Preguntas frecuentes", "Sobre la ciudad", "Pedir presupuesto",
                            "Datos de ubicación: GeoNames (CC BY 4.0) y © colaboradores de OpenStreetMap (ODbL).", "También atendemos"};
    static const Strings fr{"fr", "à", "Quartiers desservis", "Questions fréquentes", "À propos de la ville", "Demander un devis",
                            "Données de localisation : GeoNames (CC BY 4.0) et © contributeurs OpenStreetMap (ODbL).", "Nous desservons aussi"};
    if (lang == "en") return en;
    if (lang == "es") return es;
    if (lang == "fr") return fr;
    return pt;
}

// JSON-LD lives in a <script> element: every '<' becomes \u003c (valid JSON), so neither "</script" nor "<!--" can occur.
inline std::string json_for_script(const nlohmann::json& j) {
    std::string s = j.dump(), o;
    for (char c : s) { if (c == '<') o += "\\u003c"; else o += c; }
    return o;
}

inline const char* kPageCss =
    "*{box-sizing:border-box}body{margin:0;font:1rem/1.6 system-ui,-apple-system,Segoe UI,Roboto,sans-serif;color:#1a1a1a;background:#fff}"
    "main,header,footer,nav{max-width:46rem;margin:0 auto;padding:0 1rem}header{padding-top:2rem}h1{font-size:1.7rem;line-height:1.2;margin:.2em 0}"
    "h2{font-size:1.2rem;margin:1.8em 0 .5em}.cta{display:inline-block;margin:1rem 0;padding:.7rem 1.2rem;background:#0b5fff;color:#fff;border-radius:.4rem;text-decoration:none;font-weight:600}"
    "details{border-bottom:1px solid #ddd;padding:.6rem 0}summary{cursor:pointer;font-weight:600}nav ul{list-style:none;padding:0;display:flex;flex-wrap:wrap;gap:.4rem .8rem}"
    "nav a{color:#0b5fff}footer{padding:2rem 1rem;font-size:.8rem;color:#555}@media(prefers-color-scheme:dark){body{background:#111;color:#eee}details{border-color:#333}nav a{color:#7aa7ff}footer{color:#aaa}}";

// One page. `neighborhood` null renders the city page; otherwise the neighborhood page of that name/slug.
// `page` is the batch JSON written by write_pages(): niche, country, state, state_name, city, slug, neighborhoods, content.
inline std::string render_page(const nlohmann::json& page, const std::string& tenant, const std::string& lang,
                               const nlohmann::json* neighborhood, const RenderOptions& opt) {
    using nlohmann::json;
    const Strings& S = strings_for(lang);
    const std::string niche = page["niche"], city = page["city"], uf = page["state"];
    const json& content = page["content"];
    std::string niche_cap = niche; if (!niche_cap.empty() && niche_cap[0] >= 'a' && niche_cap[0] <= 'z') niche_cap[0] = static_cast<char>(niche_cap[0] - 32);
    std::string where = neighborhood ? (*neighborhood)["name"].get<std::string>() + ", " + city : city + " - " + uf;
    std::string host = "https://" + tenant + "." + opt.base_domain;
    std::string path = neighborhood ? "/" + (*neighborhood)["slug"].get<std::string>() : "/";
    std::string title = truncate_text(niche_cap + " " + S.in + " " + where, 70);
    std::string desc = truncate_text(content["description"].get<std::string>(), 155);
    std::string h1 = niche_cap + " " + S.in + " " + (neighborhood ? (*neighborhood)["name"].get<std::string>() + " (" + city + ")" : city);

    json faq = {{"@context", "https://schema.org"}, {"@type", "FAQPage"}, {"mainEntity", json::array()}};
    for (auto& f : content["faqs"])
        faq["mainEntity"].push_back({{"@type", "Question"}, {"name", f["question"]}, {"acceptedAnswer", {{"@type", "Answer"}, {"text", f["answer"]}}}});

    bool noindex = neighborhood && !opt.index_neighborhoods;
    std::string h;
    h += "<!doctype html><html lang=\"" + std::string(S.lang) + "\"><head><meta charset=\"utf-8\">"
         "<meta name=\"viewport\" content=\"width=device-width,initial-scale=1\">";
    h += "<title>" + html_escape(title) + "</title><meta name=\"description\" content=\"" + html_escape(desc) + "\">";
    h += "<link rel=\"canonical\" href=\"" + html_escape(host + path) + "\">";
    if (noindex) h += "<meta name=\"robots\" content=\"noindex,follow\">";
    h += "<meta property=\"og:title\" content=\"" + html_escape(title) + "\"><meta property=\"og:description\" content=\"" + html_escape(desc) +
         "\"><meta property=\"og:type\" content=\"website\"><meta property=\"og:url\" content=\"" + html_escape(host + path) + "\">";
    h += "<style>" + std::string(kPageCss) + "</style><script type=\"application/ld+json\">" + json_for_script(faq) + "</script></head><body>";
    h += "<header><h1>" + html_escape(h1) + "</h1></header><main>";
    if (neighborhood)
        h += "<p>" + html_escape(niche_cap) + " " + S.in + " <strong>" + html_escape((*neighborhood)["name"].get<std::string>()) + "</strong>, " + html_escape(city) + ".</p>";
    h += "<p>" + html_escape(content["description"].get<std::string>()) + "</p>";
    if (!opt.contact_url.empty()) h += "<a class=\"cta\" href=\"" + html_escape(opt.contact_url) + "\" rel=\"nofollow noopener\">" + S.contact + "</a>";
    h += "<h2>" + std::string(S.facts) + "</h2><ul>";
    for (auto& f : content["local_facts"]) h += "<li>" + html_escape(f.get<std::string>()) + "</li>";
    h += "</ul><h2>" + std::string(S.faq) + "</h2>";
    for (auto& f : content["faqs"])
        h += "<details><summary>" + html_escape(f["question"].get<std::string>()) + "</summary><p>" + html_escape(f["answer"].get<std::string>()) + "</p></details>";
    h += "</main>";
    const json& ns = page["neighborhoods"];
    if (!ns.empty()) {
        h += "<nav aria-label=\"" + std::string(S.neighborhoods) + "\"><h2>" + (neighborhood ? S.also : S.neighborhoods) + "</h2><ul>";
        if (neighborhood) h += "<li><a href=\"/\">" + html_escape(city) + "</a></li>";
        for (auto& n : ns) {
            if (neighborhood && n["slug"] == (*neighborhood)["slug"]) continue;
            h += "<li><a href=\"/" + html_escape(n["slug"].get<std::string>()) + "\">" + html_escape(n["name"].get<std::string>()) + "</a></li>";
        }
        h += "</ul></nav>";
    }
    h += "<footer>" + html_escape(S.attribution) + "</footer></body></html>";
    return h;
}

}  // namespace pseo
