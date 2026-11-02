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
MAX_TITLE = 70
MAX_PAGE_DESCRIPTION = MAX_DESCRIPTION
MAX_IMAGE_URL = 500
MAX_PAGE_OVERRIDES = 200
PAGE_KEY_RE = re.compile(r"^[A-Za-z0-9._\-/]{1,120}$")


def _normalize_pages(pages) -> tuple[dict, list[str]]:
    """Per-page overrides: {path: {title, description, image, noindex}}. Returns the cleaned map and the reasons."""
    errors: list[str] = []
    cleaned: dict[str, dict] = {}
    if pages in (None, ""):
        return cleaned, errors
    if not isinstance(pages, dict) or len(pages) > MAX_PAGE_OVERRIDES:
        return cleaned, [f"pages: an object with up to {MAX_PAGE_OVERRIDES} pages"]
    for key, value in pages.items():
        if not isinstance(key, str) or not PAGE_KEY_RE.fullmatch(key) or ".." in key or key.startswith("/"):
            errors.append(f"pages.{str(key)[:40]}: invalid page path")
            continue
        if not isinstance(value, dict):
            errors.append(f"pages.{key}: an object")
            continue
        title = str(value.get("title", "") or "").strip()
        description = str(value.get("description", "") or "").strip()
        image = str(value.get("image", "") or "").strip()
        noindex = value.get("noindex", False)
        if len(title) > MAX_TITLE or "<" in title or ">" in title:
            errors.append(f"pages.{key}.title: up to {MAX_TITLE} characters, without '<' or '>'")
        if len(description) > MAX_PAGE_DESCRIPTION or "<" in description or ">" in description:
            errors.append(f"pages.{key}.description: up to {MAX_PAGE_DESCRIPTION} characters, without '<' or '>'")
        if image:
            parts = urlsplit(image)
            if parts.scheme != "https" or not parts.netloc or len(image) > MAX_IMAGE_URL or any(c in image for c in '"<> '):
                errors.append(f"pages.{key}.image: an https address")
        if not isinstance(noindex, bool):
            errors.append(f"pages.{key}.noindex: true or false")
            noindex = False
        entry = {k: v for k, v in (("title", title), ("description", description), ("image", image)) if v}
        if noindex:
            entry["noindex"] = True
        if entry:
            cleaned[key] = entry
    return cleaned, errors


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
    pages, page_errors = _normalize_pages(settings.get("pages"))
    errors.extend(page_errors)
    if errors:
        raise ValueError("; ".join(errors))
    out = {"verification": verification, "canonical": canonical, "robots": robots}
    if pages:
        out["pages"] = pages
    return out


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


def _site_name(domain: str, data: dict) -> str:
    site = data.get("site", {}) or {}
    return str((site.get("header", {}) or {}).get("content") or site.get("title") or domain)


def _item_for(data: dict, rel: str) -> dict | None:
    if "/" not in rel:
        return None
    item_id = rel.rsplit("/", 1)[1]
    for item in data.get("items", []) or []:
        if isinstance(item, dict) and str(item.get("id", "")) == item_id:
            return item
    return None


def page_meta(domain: str, data: dict, rel: str, page_html: str) -> dict:
    """Title, description, image and noindex of one page: the owner's override, then the page content, then the site."""
    override = ((data.get("site", {}) or {}).get("seo", {}) or {}).get("pages", {}) or {}
    override = override.get(rel, {}) if isinstance(override, dict) else {}
    name = _site_name(domain, data)
    title = str(override.get("title", "") or "").strip()
    if not title:
        title = _title(page_html) or name
        if rel != "index.html" and name and name.lower() not in title.lower():
            title = f"{title} — {name}"
    description = str(override.get("description", "") or "").strip()
    if not description:
        item = _item_for(data, rel)
        description = re.sub(r"\s+", " ", str((item or {}).get("description", "") or "")).strip()[:MAX_DESCRIPTION] or _description(data)
    image = str(override.get("image", "") or "").strip()
    if not image:
        match = re.search(r'<img[^>]+src="([^"]+)"', page_html)
        if match and match.group(1).startswith(("http://", "https://")):
            image = match.group(1)
    return {"title": title, "description": description, "image": image, "noindex": bool(override.get("noindex"))}


def _page_url(base: str, rel: str) -> str:
    return base + "/" if rel == "index.html" else f"{base}/{rel}"


def _head_tags(domain: str, data: dict, base: str, rel: str, meta: dict) -> str:
    site = data.get("site", {}) or {}
    title, description, image = meta["title"], meta["description"], meta["image"]
    url = _page_url(base, rel)
    site_name = _site_name(domain, data)
    tags = [
        f'<link rel="canonical" href="{html.escape(url, quote=True)}">',
        f'<meta name="description" content="{html.escape(description, quote=True)}">',
        '<meta property="og:type" content="website">',
        f'<meta property="og:site_name" content="{html.escape(site_name, quote=True)}">',
        f'<meta property="og:title" content="{html.escape(title, quote=True)}">',
        f'<meta property="og:description" content="{html.escape(description, quote=True)}">',
        f'<meta property="og:url" content="{html.escape(url, quote=True)}">',
        f'<meta name="twitter:card" content="{"summary_large_image" if image else "summary"}">',
        f'<meta name="twitter:title" content="{html.escape(title, quote=True)}">',
        f'<meta name="twitter:description" content="{html.escape(description, quote=True)}">',
    ]
    if meta["noindex"]:
        tags.append('<meta name="robots" content="noindex,follow">')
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
        meta = page_meta(domain, data, rel, content)
        if not meta["noindex"]:
            html_rels.append(rel)
        content = re.sub(r"<title>.*?</title>", lambda _m: f"<title>{html.escape(meta['title'])}</title>", content, count=1, flags=re.S)
        out[rel] = _inject_head(content, _head_tags(domain, data, base, rel, meta))
    out["sitemap.xml"] = sitemap_xml(base, html_rels)
    custom = seo.get("robots")
    out["robots.txt"] = custom if isinstance(custom, str) and custom.strip() else robots_txt(base)
    return out
