"""SEO artifacts generated with each render (openspec: add-growth-features, group 3).

``apply(domain, data, pages)`` takes the rendered pages of one site and returns them with:
- a canonical link, meta description, Open Graph and Twitter Card tags, and JSON-LD in every HTML page;
- ``sitemap.xml`` listing every HTML page under the canonical base;
- ``robots.txt`` allowing public pages, disallowing /admin, and pointing to the sitemap, unless the
  owner supplied their own robots text in ``site.seo.robots`` (kept as written);
- the search-engine verification tag when the owner registered a token in ``site.seo.verification``.

Canonical base: ``site.seo.canonical`` when the edge sets it (a verified custom domain), otherwise the
platform address ``https://<domain>``. Only http and https bases are accepted.
"""

from __future__ import annotations

import html
import json
import re
from urllib.parse import urlsplit
from xml.sax.saxutils import escape as xml_escape

from lead_form import flag_enabled

VERIFICATION_RE = re.compile(r"^[A-Za-z0-9_\-.]{8,128}$")
MAX_DESCRIPTION = 160


MAX_ROBOTS = 4000


def normalize_settings(settings: dict) -> dict:
    """Owner's SEO settings (site.seo). Raises ValueError with the reasons when something is not acceptable."""
    errors: list[str] = []
    verification = str(settings.get("verification", "") or "").strip()
    if verification and not VERIFICATION_RE.fullmatch(verification):
        errors.append("verification: 8 to 128 letters, digits, '.', '_' or '-'")
    canonical = str(settings.get("canonical", "") or "").strip().rstrip("/")
    if canonical:
        parts = urlsplit(canonical)
        if parts.scheme not in ("http", "https") or not parts.netloc or parts.query or parts.fragment:
            errors.append("canonical: an http or https address without query or fragment")
    robots = settings.get("robots", "")
    if robots is None:
        robots = ""
    if not isinstance(robots, str) or len(robots) > MAX_ROBOTS or "<" in robots or ">" in robots:
        errors.append(f"robots: plain text up to {MAX_ROBOTS} characters, without '<' or '>'")
    if errors:
        raise ValueError("; ".join(errors))
    return {"verification": verification, "canonical": canonical, "robots": robots}


def canonical_base(domain: str, data: dict) -> str:
    seo = (data.get("site", {}) or {}).get("seo", {}) or {}
    candidate = str(seo.get("canonical", "") or "").strip().rstrip("/")
    if candidate:
        parts = urlsplit(candidate)
        if parts.scheme in ("http", "https") and parts.netloc and not parts.query and not parts.fragment:
            return candidate
    return f"https://{domain}"


def _description(data: dict) -> str:
    site = data.get("site", {}) or {}
    texts = site.get("texts", {}) or {}
    text = str(texts.get("hero_subtitle") or site.get("seo", {}).get("description", "") or "").strip()
    return re.sub(r"\s+", " ", text)[:MAX_DESCRIPTION]


def _page_url(base: str, rel: str) -> str:
    return base + "/" if rel == "index.html" else f"{base}/{rel}"


def _head_tags(domain: str, data: dict, base: str, rel: str, title: str, page_html: str) -> str:
    site = data.get("site", {}) or {}
    description = _description(data)
    url = _page_url(base, rel)
    site_name = str((site.get("header", {}) or {}).get("content") or site.get("title") or domain)
    image = ""
    match = re.search(r'<img[^>]+src="([^"]+)"', page_html)
    if match and match.group(1).startswith(("http://", "https://")):
        image = match.group(1)
    tags = [
        f'<link rel="canonical" href="{html.escape(url, quote=True)}">',
        f'<meta name="description" content="{html.escape(description, quote=True)}">',
        '<meta property="og:type" content="website">',
        f'<meta property="og:site_name" content="{html.escape(site_name, quote=True)}">',
        f'<meta property="og:title" content="{html.escape(title, quote=True)}">',
        f'<meta property="og:description" content="{html.escape(description, quote=True)}">',
        f'<meta property="og:url" content="{html.escape(url, quote=True)}">',
        '<meta name="twitter:card" content="summary">',
        f'<meta name="twitter:title" content="{html.escape(title, quote=True)}">',
        f'<meta name="twitter:description" content="{html.escape(description, quote=True)}">',
    ]
    if image:
        tags.append(f'<meta property="og:image" content="{html.escape(image, quote=True)}">')
        tags.append(f'<meta name="twitter:image" content="{html.escape(image, quote=True)}">')
    verification = str((site.get("seo", {}) or {}).get("verification", "") or "")
    if verification and VERIFICATION_RE.fullmatch(verification) and rel == "index.html":
        tags.append(f'<meta name="google-site-verification" content="{html.escape(verification, quote=True)}">')
    tags.append(_json_ld(site_name, url, description, base))
    return "\n".join(tags) + "\n"


def _json_ld(site_name: str, url: str, description: str, base: str) -> str:
    payload = {
        "@context": "https://schema.org",
        "@type": "WebPage",
        "name": site_name,
        "url": url,
        "description": description,
        "isPartOf": {"@type": "WebSite", "name": site_name, "url": base + "/"},
    }
    # Inside a script element only the JSON escapes are safe: "<", ">" and "&" become \\u sequences.
    text = json.dumps(payload, ensure_ascii=False)
    text = text.replace("<", "\\u003c").replace(">", "\\u003e").replace("&", "\\u0026")
    return f'<script type="application/ld+json">{text}</script>'


def _inject_head(page_html: str, tags: str) -> str:
    if "</head>" not in page_html:
        return page_html
    return page_html.replace("</head>", tags + "</head>", 1)


def _title(page_html: str) -> str:
    match = re.search(r"<title>(.*?)</title>", page_html, re.S)
    return html.unescape(match.group(1)).strip() if match else ""


def sitemap_xml(base: str, rels: list[str]) -> str:
    urls = "\n".join(f"  <url><loc>{xml_escape(_page_url(base, rel))}</loc></url>" for rel in sorted(set(rels)))
    return ('<?xml version="1.0" encoding="UTF-8"?>\n'
            '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n'
            f"{urls}\n</urlset>\n")


def robots_txt(base: str) -> str:
    return ("User-agent: *\n"
            "Allow: /\n"
            "Disallow: /admin\n"
            "Disallow: /api/\n"
            f"Sitemap: {base}/sitemap.xml\n")


def _is_html(content: str) -> bool:
    # Item pages have no extension (e.g. imovel/ap-001), so the document itself decides.
    head = content.lstrip()[:15].lower()
    return head.startswith("<!doctype html") or head.startswith("<html")


def apply(domain: str, data: dict, pages: dict[str, str]) -> dict[str, str]:
    """Returns the pages with SEO metadata, plus sitemap.xml and robots.txt."""
    if not flag_enabled("SEO_GENERATION_ENABLED"):  # rollback switch, openspec: add-growth-features 4.3
        return pages
    base = canonical_base(domain, data)
    site = data.get("site", {}) or {}
    seo = site.get("seo", {}) or {}
    out: dict[str, str] = {}
    html_rels: list[str] = []
    for rel, content in pages.items():
        if not _is_html(content):
            out[rel] = content
            continue
        html_rels.append(rel)
        tags = _head_tags(domain, data, base, rel, _title(content), content)
        out[rel] = _inject_head(content, tags)
    out["sitemap.xml"] = sitemap_xml(base, html_rels)
    custom = seo.get("robots")
    out["robots.txt"] = custom if isinstance(custom, str) and custom.strip() else robots_txt(base)
    return out
