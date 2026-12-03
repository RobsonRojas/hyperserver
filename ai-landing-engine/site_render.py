"""Server-side renderer for site templates.

Renders a template plus its embedded data into final static HTML pages,
including one dedicated page per catalog item at its own URL. The
configuration and catalog items are embedded directly in the generated
site's code (inline in each page), not in an external data file or service.

See openspec/changes/add-site-templates-ai-agent for the specs this module
implements (capabilities: site-templates, site-data-model, site-rendering).
"""

from __future__ import annotations

import site_compression
import lead_form
import crm_forms
import esign_button
import release_store
import seo
import badge
import share
import tracking
import html
import importlib.util
import json
import os
import re
import sys
from typing import Any

ENGINE_DIR = os.path.dirname(os.path.abspath(__file__))
if ENGINE_DIR not in sys.path:
    sys.path.insert(0, ENGINE_DIR)

TEMPLATES_DIR = os.path.join(ENGINE_DIR, "templates")

# Markers keep the embedded data easy to locate and rewrite in place.
DATA_START = "/*SITE_DATA_START*/"
DATA_END = "/*SITE_DATA_END*/"
DATA_RE = re.compile(re.escape(DATA_START) + r"(.*?)" + re.escape(DATA_END), re.DOTALL)
META_RE = re.compile(r'<meta name="x-site-([a-z]+)" content="([^"]*)">')

STATIC_ASSETS = ("style.css", "app.js")
BASE_CSS = "base.css"  # shared responsive base, written into every site and loaded before the template style

NAMED_COLORS = {
    "azul": "#1e3a8a",
    "vermelho": "#dc2626",
    "verde": "#16a34a",
    "amarelo": "#facc15",
    "roxo": "#7c3aed",
    "laranja": "#ea580c",
    "preto": "#111827",
    "branco": "#ffffff",
    "cinza": "#6b7280",
    "blue": "#1e3a8a",
    "red": "#dc2626",
    "green": "#16a34a",
    "purple": "#7c3aed",
    "black": "#111827",
    "white": "#ffffff",
    "gray": "#6b7280",
    "grey": "#6b7280",
}


# --------------------------------------------------------------------------- #
# Escaping helpers (shared with template render modules)
# --------------------------------------------------------------------------- #
def esc(value: Any) -> str:
    """Escape text for HTML content."""
    return html.escape("" if value is None else str(value), quote=True)


def attr(value: Any) -> str:
    """Escape text for an HTML attribute."""
    return html.escape("" if value is None else str(value), quote=True)


# --------------------------------------------------------------------------- #
# Template catalog
# --------------------------------------------------------------------------- #
def load_catalog() -> dict:
    with open(os.path.join(TEMPLATES_DIR, "catalog.json"), encoding="utf-8") as fh:
        return json.load(fh)


def list_templates() -> list[dict]:
    return load_catalog()["templates"]


def get_template_meta(name: str) -> dict:
    path = os.path.join(TEMPLATES_DIR, name, "template.json")
    if not os.path.isfile(path):
        raise KeyError(f"unknown template: {name}")
    with open(path, encoding="utf-8") as fh:
        return json.load(fh)


def _load_render_module(name: str, tdir: str):
    path = os.path.join(tdir, "render.py")
    spec = importlib.util.spec_from_file_location(f"_site_template_{name}", path)
    if spec is None or spec.loader is None:
        raise ImportError(f"cannot load render module for template {name!r}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def get_template(name: str):
    tdir = os.path.join(TEMPLATES_DIR, name)
    meta = get_template_meta(name)
    module = _load_render_module(name, tdir)
    return tdir, meta, module


def load_default_data(name: str) -> dict:
    path = os.path.join(TEMPLATES_DIR, name, "data.json")
    with open(path, encoding="utf-8") as fh:
        return json.load(fh)


# --------------------------------------------------------------------------- #
# Embedded data helpers
# --------------------------------------------------------------------------- #
def embed_data(data: dict) -> str:
    """Render the site data as an inline JavaScript object within the page."""
    payload = json.dumps(data, ensure_ascii=False)
    return f'<script id="site-data">window.SITE_DATA = {DATA_START}{payload}{DATA_END};</script>'


class NoEmbeddedData(ValueError):
    """The page carries no structured site data (e.g. a site created by uploading static files)."""


def extract_data(html_text: str) -> dict:
    match = DATA_RE.search(html_text)
    if not match:
        raise NoEmbeddedData("embedded site data not found in page")
    return json.loads(match.group(1))


def read_site_data(site_dir: str) -> dict:
    """Read the canonical site data from the site's index page."""
    with open(os.path.join(site_dir, "index.html"), encoding="utf-8") as fh:
        return extract_data(fh.read())


def read_site_meta(site_dir: str) -> dict:
    """Read the template name and domain the site was generated from."""
    with open(os.path.join(site_dir, "index.html"), encoding="utf-8") as fh:
        found = dict(META_RE.findall(fh.read()))
    return {"template": found.get("template"), "domain": found.get("domain")}


# --------------------------------------------------------------------------- #
# Page shell
# --------------------------------------------------------------------------- #
def page(
    domain: str,
    site: dict,
    title: str,
    body: str,
    template: str,
    items: list | None = None,
) -> str:
    """Build a full HTML page with the shared header, menu and embedded data.

    ``items`` is the subset of catalog data embedded in this page; pages that
    do not need items (or templates without a catalog) pass ``None``.
    """
    data: dict[str, Any] = {"site": site}
    if items is not None:
        data["items"] = items

    header = site.get("header", {}) or {}
    color = header.get("color", "#1e3a8a")
    menu = "".join(
        f'<li><a href="{attr(entry.get("href", "/"))}">{esc(entry.get("label", ""))}</a></li>'
        for entry in site.get("menu", [])
    )

    return f"""<!DOCTYPE html>
<html lang="pt-br">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="x-site-template" content="{attr(template)}">
<meta name="x-site-domain" content="{attr(domain)}">
<title>{esc(title)}</title>
<link rel="stylesheet" href="/base.css">
<link rel="stylesheet" href="/style.css">
<style>:root {{ --header-color: {attr(color)}; }}</style>
{embed_data(data)}
</head>
<body>
<header class="site-header" style="background-color: var(--header-color);">
<div class="site-header-inner">
<h1 class="site-title">{esc(header.get("content", site.get("title", domain)))}</h1>
<nav class="site-menu" aria-label="Menu principal"><input type="checkbox" id="menu-toggle" class="menu-check" aria-label="Abrir ou fechar o menu"><label for="menu-toggle" class="menu-button" aria-hidden="true">Menu</label><ul>{menu}</ul></nav>
</div>
</header>
<main class="site-main">
{body}
</main>
<script src="/app.js"></script>
</body>
</html>
"""


# --------------------------------------------------------------------------- #
# Rendering / writing
# --------------------------------------------------------------------------- #
_ROOT_REF_RE = re.compile(r'(\b(?:href|src)=")/(?!/)([^"]*)"')


def relativize_html(page_html: str, rel: str) -> str:
    """Make the page's own root-relative references (``href="/style.css"``) relative to the page.

    Generated sites are served from the root of a host, under ``/site/<domain>/`` and under the
    live-preview prefix, so a ``/``-rooted reference only works in the first case. Only attribute
    values that start with a single ``/`` are rewritten: external URLs, ``//host`` links, anchors,
    ``mailto:`` and ``tel:`` are left alone. Page text is escaped by the renderers, so a quoted
    ``href="/..."`` can only be an attribute generated by the template.
    """
    depth = rel.strip("/").count("/")
    prefix = "../" * depth

    def fix(match: re.Match) -> str:
        target = match.group(2)
        return f'{match.group(1)}{prefix}{target}"' if (prefix or target) else f'{match.group(1)}./"'

    return _ROOT_REF_RE.sub(fix, page_html)


def render_site(name: str, domain: str, data: dict) -> dict[str, str]:
    """Render every page of a site server-side into a ``{relpath: content}`` map."""
    tdir, _meta, module = get_template(name)
    pages: dict[str, str] = dict(module.render(domain, data, tdir))

    # Attach the template's static assets (stylesheet, enhancement script).
    for asset in STATIC_ASSETS:
        asset_path = os.path.join(tdir, asset)
        if os.path.isfile(asset_path) and asset not in pages:
            with open(asset_path, encoding="utf-8") as fh:
                pages[asset] = fh.read()

    # The shared responsive base comes with every site, whatever the template.
    if BASE_CSS not in pages:
        pages[BASE_CSS] = _read_text(os.path.join(ENGINE_DIR, BASE_CSS))

    # Template images (text formats such as SVG), copied next to the pages that reference them.
    img_dir = os.path.join(tdir, "img")
    if os.path.isdir(img_dir):
        for fname in sorted(os.listdir(img_dir)):
            fpath = os.path.join(img_dir, fname)
            if fname.lower().endswith(".svg") and os.path.isfile(fpath) and f"img/{fname}" not in pages:
                pages[f"img/{fname}"] = _read_text(fpath)

    pages = {rel.lstrip("/").replace(os.sep, "/"): content for rel, content in pages.items()}
    # Before the lead form and SEO steps: the form posts to the platform's root-level /forms route.
    pages = {rel: relativize_html(content, rel) if content.lstrip().startswith("<!DOCTYPE html") else content
             for rel, content in pages.items()}
    # Lead form when the owner enabled it (add-growth-features, group 1), then SEO artifacts.
    pages = lead_form.inject(domain, data, pages)
    # CRM forms when the owner enabled the CRM (add-crm-module).
    pages = crm_forms.inject(domain, data, pages)
    # E-signature button when the owner picked a provider (add-e-signature-providers).
    pages = esign_button.inject(domain, data, pages)
    # Platform badge for plans without removal (add-powered-by-badge), before SEO so its link is in the sitemap pass.
    pages = share.apply(domain, data, pages)
    # GTM and Meta Pixel behind a consent notice (add-tracking-integrations-and-seo).
    pages = tracking.apply(domain, data, pages)
    pages = badge.apply(domain, data, pages)
    # SEO artifacts (canonical, metadata, sitemap, robots) are part of every render (add-growth-features, 3.1-3.4).
    return seo.apply(domain, data, pages)


def _read_text(path: str) -> str:
    with open(path, encoding="utf-8") as fh:
        return fh.read()


def write_site(out_dir: str, pages: dict[str, str], only_changed: bool = False) -> list[str]:
    """Write rendered pages to ``out_dir``.

    With ``only_changed`` the routine regenerates only pages whose content
    differs from what is already on disk, and returns the list of pages it
    actually wrote.
    """
    written: list[str] = []
    for rel, content in pages.items():
        rel = rel.lstrip("/")
        path = os.path.join(out_dir, rel)
        parent = os.path.dirname(path)
        if parent:
            os.makedirs(parent, exist_ok=True)
        if only_changed and os.path.isfile(path) and _read_text(path) == content:
            continue
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(content)
        site_compression.write_variants(path)
        written.append(rel.replace(os.sep, "/"))
    return written


def instantiate(name: str, domain: str, out_root: str, data: dict | None = None) -> str:
    """Scaffold a site for ``domain`` from a template into ``out_root``."""
    if data is None:
        data = load_default_data(name)
    pages = render_site(name, domain, data)
    out_dir = os.path.join(out_root, domain)
    write_site(out_dir, pages)
    return out_dir


def rerender(
    site_dir: str,
    name: str,
    domain: str,
    data: dict,
    only_changed: bool = True,
) -> list[str]:
    """Regenerate the site, returning the pages whose content changed."""
    pages = render_site(name, domain, data)
    return write_site(site_dir, pages, only_changed=only_changed)


# --------------------------------------------------------------------------- #
# Minimal CLI
# --------------------------------------------------------------------------- #
def publish_static_dir(site_dir: str, staging: str, fence, quiet: bool = False) -> dict:
    """Atomically swap *staging* into *site_dir* and publish a release when releases are enabled.

    ``staging`` must already contain the complete, validated site files; this function only does the
    swap and the optional release upload.  It is the shared primitive used by both
    ``publish_rerender`` (for template sites) and the ``publish-static`` CLI command (for uploaded
    sites that have no template metadata).

    Returns a dict with at least ``{"release": <staging basename>}``.
    If releases are enabled and the publish succeeds, ``release_id`` is added.
    If releases are enabled but the upload fails, ``release_error`` is added instead.
    A ``StaleLease`` raised by the fence check propagates immediately (staging is removed first).

    ``quiet`` suppresses the stderr line on a release failure.  Callers whose stdout is parsed as
    JSON (the edge runs Python with stdout and stderr combined) pass ``quiet=True``; the failure is
    still reported in the returned ``release_error``.
    """
    import shutil
    import uuid

    output_root = os.path.dirname(os.path.abspath(site_dir))
    name = os.path.basename(os.path.abspath(site_dir))
    scratch = os.path.join(output_root, ".staging")

    # Fencing (plan-scale-out, 4.2): when the edge took a lease for this publish, it must still be
    # current right before the directory swap.  A holder that stalled past its lease writes nothing.
    try:
        if fence:
            fence.check()
    except release_store.StaleLease:
        shutil.rmtree(staging, ignore_errors=True)
        raise

    retired = os.path.join(scratch, f"{name}-retired-{uuid.uuid4().hex}")
    if os.path.isdir(site_dir):
        os.rename(site_dir, retired)
    try:
        os.rename(staging, site_dir)
    except OSError:
        if os.path.isdir(retired):
            os.rename(retired, site_dir)  # put the previous release back
        raise
    if os.path.isdir(retired):
        shutil.rmtree(retired, ignore_errors=True)

    result: dict = {"release": os.path.basename(staging)}
    if release_store.enabled():
        # The local site is already live.  A storage failure keeps the old active pointer and is
        # reported, not hidden (design D4).
        try:
            result["release_id"] = release_store.publish_release(
                release_store.storage_from_env(output_root), name, site_dir, fence
            )
        except Exception as exc:
            if not quiet:
                print(f"release not published for {name}: {exc}", file=sys.stderr)
            result["release_error"] = str(exc)
    return result


def publish_rerender(site_dir: str, data: dict | None = None) -> dict:
    """Regenerates a site from its stored data and publishes it atomically.

    Pages are rendered and written to a staging directory first. The live directory is
    replaced only when the whole render succeeded, so a failure leaves the previous release
    in place. Staging lives under <output>/.staging, which is not a site.
    """
    import uuid

    meta = read_site_meta(site_dir)
    if not meta.get("template") or not meta.get("domain"):
        raise RuntimeError("site has no template metadata to re-render from")
    if data is None:
        data = read_site_data(site_dir)
    pages = render_site(meta["template"], meta["domain"], data)

    output_root = os.path.dirname(os.path.abspath(site_dir))
    scratch = os.path.join(output_root, ".staging")
    os.makedirs(scratch, exist_ok=True)
    name = os.path.basename(os.path.abspath(site_dir))
    staging = os.path.join(scratch, f"{name}-{uuid.uuid4().hex}")
    write_site(staging, pages, only_changed=False)

    fence = release_store.fence_from_env()
    result = publish_static_dir(site_dir, staging, fence)
    result["pages"] = sorted(pages)
    return result


# Sample images the real-estate template used to reference but never generated (they were .jpg files that did
# not exist). Sites created before the SVG samples keep the old values in their stored data.
_SAMPLE_IMAGE_UPGRADES = {f"/img/ap-00{n}.jpg": f"/img/ap-00{n}.svg" for n in (1, 2, 3)}


def upgrade_sample_images(data: dict) -> bool:
    """Point sample item images at the SVGs the template now ships. Returns True when data changed."""
    changed = False
    for item in data.get("items", []) or []:
        new = _SAMPLE_IMAGE_UPGRADES.get(item.get("image"))
        if new:
            item["image"] = new
            changed = True
    return changed


def rerender_all(output_root: str) -> list[dict]:
    """Regenerate every site under ``output_root`` with the current renderer (atomic per site).

    Used after a renderer change so sites generated earlier pick it up (for example relative asset
    URLs). A site that fails is reported and left as it was; the others are still processed.
    """
    results: list[dict] = []
    for name in sorted(os.listdir(output_root)):
        site_dir = os.path.join(output_root, name)
        if name.startswith(".") or not os.path.isfile(os.path.join(site_dir, "index.html")):
            continue
        try:
            data = read_site_data(site_dir)
            upgrade_sample_images(data)
            publish_rerender(site_dir, data)
            results.append({"site": name, "status": "ok"})
        except Exception as exc:  # keep going: one broken site must not block the rest
            results.append({"site": name, "status": "error", "error": str(exc)})
    return results


def set_form(site_dir: str, form: dict) -> dict:
    """Saves the owner's lead-form settings in the site data and publishes the site again."""
    data = read_site_data(site_dir)
    settings = lead_form.normalize(form)
    data.setdefault("site", {})["form"] = settings
    result = publish_rerender(site_dir, data)
    result["form"] = settings  # the edge stores exactly what the engine validated
    return result


def set_crm(site_dir: str, state: dict) -> dict:
    """Saves the CRM state (enabled flag and form definitions) in the site data and publishes the site again."""
    cleaned = crm_forms.normalize_state(state)
    if not read_site_meta(site_dir).get("template"):
        # An uploaded static site has no template to regenerate and its HTML is the owner's own: the state is validated and
        # kept by the edge (the records, keys and the e-signature button need it), but no form is placed in the pages.
        return {"status": "unchanged", "static": True, "crm": cleaned}
    data = read_site_data(site_dir)
    data.setdefault("site", {})["crm"] = cleaned
    result = publish_rerender(site_dir, data)
    result["crm"] = cleaned  # the edge stores exactly what the engine validated
    return result


def set_esign(site_dir: str, state: dict) -> dict:
    """Saves where the e-signature button goes and whether it is usable, and publishes the site again."""
    cleaned = esign_button.normalize_state(state)
    if not read_site_meta(site_dir).get("template"):
        return _set_esign_static(site_dir, cleaned)
    data = read_site_data(site_dir)
    data.setdefault("site", {})["esign"] = cleaned
    result = publish_rerender(site_dir, data)
    result["esign"] = cleaned
    return result


def _set_esign_static(site_dir: str, cleaned: dict) -> dict:
    """An uploaded static site has no template to re-render from: the button is edited into the owner's own HTML files
    (each written aside and renamed, so a visitor never sees a half-written page). Missing pages are reported, not fatal."""
    domain = os.path.basename(os.path.abspath(site_dir))
    pages = {}
    for name in cleaned["pages"]:
        path = os.path.join(site_dir, name)
        if os.path.isfile(path):
            with open(path, encoding="utf-8") as fh:
                pages[name] = fh.read()
    out = esign_button.inject_static(domain, cleaned, pages)
    written = []
    for name, content in out.items():
        path = os.path.join(site_dir, name)
        current = pages.get(name)
        if current is None and os.path.isfile(path):
            with open(path, encoding="utf-8") as fh:
                current = fh.read()
        if current == content:
            continue
        os.makedirs(os.path.dirname(path), exist_ok=True)
        tmp = f"{path}.{os.getpid()}.tmp"
        with open(tmp, "w", encoding="utf-8") as fh:
            fh.write(content)
        os.replace(tmp, path)
        written.append(name)
    return {"status": "published", "static": True, "written": sorted(written), "missing": [n for n in cleaned["pages"] if n not in pages], "esign": cleaned}


def set_seo(site_dir: str, settings: dict) -> dict:
    """Saves the owner's SEO settings in the site data and publishes the site again."""
    data = read_site_data(site_dir)
    # Keys the caller leaves out keep their stored value, so saving only the page overrides (or only the
    # site-level settings) never erases the other half.
    current = (data.get("site", {}) or {}).get("seo", {}) or {}
    cleaned = seo.normalize_settings({**current, **settings})
    data.setdefault("site", {})["seo"] = cleaned
    result = publish_rerender(site_dir, data)
    result["seo"] = cleaned
    return result


def set_badge(site_dir: str, settings: dict) -> dict:
    """Stores whether the site shows the platform badge (decided by the edge from the owner's plan) and publishes."""
    data = read_site_data(site_dir)
    cleaned = badge.normalize(settings)
    previous = (data.get("site", {}) or {}).get("badge") or {"show": False, "ref": ""}
    if previous == cleaned:  # nothing stored and nothing to show is also "no change": no needless re-render
        return {"status": "unchanged", "badge": cleaned}
    data.setdefault("site", {})["badge"] = cleaned
    result = publish_rerender(site_dir, data)
    result["badge"] = cleaned
    return result


def set_share(site_dir: str, settings: dict) -> dict:
    """Saves the owner's share settings in the site data and publishes the site again."""
    data = read_site_data(site_dir)
    cleaned = share.normalize(settings)
    data.setdefault("site", {})["share"] = cleaned
    result = publish_rerender(site_dir, data)
    result["share"] = cleaned
    return result


def set_tracking(site_dir: str, settings: dict) -> dict:
    """Saves the owner's GTM / Pixel identifiers in the site data and publishes the site again."""
    data = read_site_data(site_dir)
    cleaned = tracking.normalize(settings)
    data.setdefault("site", {})["tracking"] = cleaned
    result = publish_rerender(site_dir, data)
    result["tracking"] = cleaned
    return result


def page_seo_report(site_dir: str) -> dict:
    """What each page of the site currently uses for title, description, image and noindex, with duplicate titles."""
    meta = read_site_meta(site_dir)
    data = read_site_data(site_dir)
    pages = render_site(meta["template"], meta["domain"], data)
    overrides = ((data.get("site", {}) or {}).get("seo", {}) or {}).get("pages", {}) or {}
    rows = []
    for rel, content in sorted(pages.items()):
        if not seo._is_html(content):
            continue
        info = seo.page_meta(meta["domain"], data, rel, content)
        # page_meta reads the already-rendered title, which includes the override once seo.apply ran
        rows.append({"path": rel, "title": info["title"], "description": info["description"], "image": info["image"],
                     "noindex": info["noindex"], "override": overrides.get(rel, {})})
    counts: dict[str, int] = {}
    for row in rows:
        counts[row["title"]] = counts.get(row["title"], 0) + 1
    for row in rows:
        row["duplicate_title"] = counts[row["title"]] > 1
    return {"pages": rows}


def settings_all(site_dir: str) -> dict:
    """One answer for the site screen: stored settings plus the per-page SEO summary."""
    out = read_settings(site_dir)
    out["seo_pages"] = page_seo_report(site_dir)["pages"]
    return out


def read_settings(site_dir: str) -> dict:
    """The owner's current form and SEO settings as stored in the site data."""
    site = read_site_data(site_dir).get("site", {}) or {}
    return {"form": site.get("form") or {}, "seo": site.get("seo") or {}, "share": site.get("share") or {},
            "tracking": site.get("tracking") or {}}


def _cli(argv: list[str] | None = None) -> int:
    import argparse

    parser = argparse.ArgumentParser(description="Site template renderer")
    sub = parser.add_subparsers(dest="command", required=True)

    p_list = sub.add_parser("list", help="list available templates")
    p_list.set_defaults(func=lambda _a: _cmd_list())

    p_inst = sub.add_parser("instantiate", help="scaffold a site from a template")
    p_inst.add_argument("--template", required=True)
    p_inst.add_argument("--domain", required=True)
    p_inst.add_argument("--output", default=os.path.join(ENGINE_DIR, "output"))
    p_inst.set_defaults(func=lambda a: _cmd_instantiate(a))

    p_rerender = sub.add_parser("rerender", help="regenerate a site from its data, atomically")
    p_rerender.add_argument("--site-dir", required=True)
    p_rerender.set_defaults(func=lambda a: _cmd_rerender(a))

    p_all = sub.add_parser("rerender-all", help="regenerate every site under an output directory")
    p_all.add_argument("--output", default=os.path.join(ENGINE_DIR, "output"))
    p_all.set_defaults(func=lambda a: _cmd_rerender_all(a))

    p_form = sub.add_parser("form-set", help="save lead-form settings (JSON on stdin) and re-render")
    p_form.add_argument("--site-dir", required=True)
    p_form.set_defaults(func=lambda a: _cmd_form_set(a))

    p_crm = sub.add_parser("crm-set", help="save the CRM state (JSON on stdin) and re-render")
    p_crm.add_argument("--site-dir", required=True)
    p_crm.set_defaults(func=lambda a: _cmd_crm_set(a))

    p_esign = sub.add_parser("esign-set", help="save the e-signature button state (JSON on stdin) and re-render")
    p_esign.add_argument("--site-dir", required=True)
    p_esign.set_defaults(func=lambda a: _cmd_esign_set(a))

    p_crm_t = sub.add_parser("crm-templates", help="print the CRM form template catalog as JSON")
    p_crm_t.set_defaults(func=lambda a: _cmd_crm_templates(a))

    p_badge = sub.add_parser("badge-set", help="set the platform badge (JSON on stdin) and re-render")
    p_badge.add_argument("--site-dir", required=True)
    p_badge.set_defaults(func=lambda a: _cmd_badge_set(a))

    p_share = sub.add_parser("share-set", help="save share settings (JSON on stdin) and re-render")
    p_share.add_argument("--site-dir", required=True)
    p_share.set_defaults(func=lambda a: _cmd_share_set(a))

    p_track = sub.add_parser("tracking-set", help="save GTM / Pixel identifiers (JSON on stdin) and re-render")
    p_track.add_argument("--site-dir", required=True)
    p_track.set_defaults(func=lambda a: _cmd_tracking_set(a))

    p_all = sub.add_parser("settings-all", help="settings and per-page SEO summary in one answer")
    p_all.add_argument("--site-dir", required=True)
    p_all.set_defaults(func=lambda a: print(json.dumps(settings_all(a.site_dir), ensure_ascii=False)) or 0)

    p_pages = sub.add_parser("seo-pages", help="list each page with the SEO values it uses")
    p_pages.add_argument("--site-dir", required=True)
    p_pages.set_defaults(func=lambda a: _cmd_seo_pages(a))

    p_seo = sub.add_parser("seo-set", help="save SEO settings (JSON on stdin) and re-render")
    p_seo.add_argument("--site-dir", required=True)
    p_seo.set_defaults(func=lambda a: _cmd_seo_set(a))

    p_read = sub.add_parser("settings-get", help="print the stored form and SEO settings")
    p_read.add_argument("--site-dir", required=True)
    p_read.set_defaults(func=lambda a: _cmd_settings_get(a))

    p_serve = sub.add_parser("serve", help="serve a generated site directory over HTTP")
    p_serve.add_argument("--dir", required=True)
    p_serve.add_argument("--port", type=int, default=8000)
    p_serve.set_defaults(func=lambda a: _cmd_serve(a))

    args = parser.parse_args(argv)
    return args.func(args)


def _cmd_list() -> int:
    for tpl in list_templates():
        catalog = "catalog" if tpl.get("has_catalog") else "no-catalog"
        print(f"{tpl['name']}\t{catalog}\t{tpl.get('title', '')}\t{tpl.get('description', '')}")
    return 0


def _cmd_instantiate(args) -> int:
    out_dir = instantiate(args.template, args.domain, args.output)
    print(f"instantiated '{args.template}' for {args.domain} at {out_dir}")
    return 0


def _cmd_rerender(args) -> int:
    import json

    print(json.dumps(publish_rerender(args.site_dir), ensure_ascii=False))
    return 0


def _cmd_rerender_all(args) -> int:
    import json

    results = rerender_all(args.output)
    for r in results:
        print(json.dumps(r, ensure_ascii=False))
    failed = [r for r in results if r["status"] != "ok"]
    print(f"{len(results) - len(failed)} regenerated, {len(failed)} failed", file=sys.stderr)
    return 1 if failed else 0


def _cmd_form_set(args) -> int:
    import json

    try:
        result = set_form(args.site_dir, json.load(sys.stdin))
    except ValueError as exc:
        print(json.dumps({"error": str(exc)}, ensure_ascii=False))
        return 3
    print(json.dumps(result, ensure_ascii=False))
    return 0


def _cmd_esign_set(args) -> int:
    import json

    try:
        result = set_esign(args.site_dir, json.load(sys.stdin))
    except ValueError as exc:
        print(json.dumps({"error": str(exc)}, ensure_ascii=False))
        return 3
    print(json.dumps(result, ensure_ascii=False))
    return 0


def _cmd_crm_set(args) -> int:
    import json

    try:
        result = set_crm(args.site_dir, json.load(sys.stdin))
    except ValueError as exc:
        print(json.dumps({"error": str(exc)}, ensure_ascii=False))
        return 3
    print(json.dumps(result, ensure_ascii=False))
    return 0


def _cmd_crm_templates(args) -> int:
    import json

    print(json.dumps({"templates": crm_forms.template_catalog()}, ensure_ascii=False))
    return 0


def _cmd_seo_set(args) -> int:
    import json

    try:
        result = set_seo(args.site_dir, json.load(sys.stdin))
    except ValueError as exc:
        print(json.dumps({"error": str(exc)}, ensure_ascii=False))
        return 3
    print(json.dumps(result, ensure_ascii=False))
    return 0


def _cmd_badge_set(args) -> int:
    import json

    try:
        result = set_badge(args.site_dir, json.load(sys.stdin))
    except ValueError as exc:
        print(json.dumps({"error": str(exc)}, ensure_ascii=False))
        return 3
    print(json.dumps(result, ensure_ascii=False))
    return 0


def _cmd_share_set(args) -> int:
    import json

    try:
        result = set_share(args.site_dir, json.load(sys.stdin))
    except ValueError as exc:
        print(json.dumps({"error": str(exc)}, ensure_ascii=False))
        return 3
    print(json.dumps(result, ensure_ascii=False))
    return 0


def _cmd_tracking_set(args) -> int:
    import json

    try:
        result = set_tracking(args.site_dir, json.load(sys.stdin))
    except ValueError as exc:
        print(json.dumps({"error": str(exc)}, ensure_ascii=False))
        return 3
    print(json.dumps(result, ensure_ascii=False))
    return 0


def _cmd_seo_pages(args) -> int:
    import json

    print(json.dumps(page_seo_report(args.site_dir), ensure_ascii=False))
    return 0


def _cmd_settings_get(args) -> int:
    import json

    print(json.dumps(read_settings(args.site_dir), ensure_ascii=False))
    return 0


def _cmd_serve(args) -> int:
    import functools
    import http.server

    handler = functools.partial(http.server.SimpleHTTPRequestHandler, directory=args.dir)
    print(f"serving {args.dir} on http://localhost:{args.port}")
    with http.server.ThreadingHTTPServer(("localhost", args.port), handler) as httpd:
        httpd.serve_forever()
    return 0


if __name__ == "__main__":
    raise SystemExit(_cli())
