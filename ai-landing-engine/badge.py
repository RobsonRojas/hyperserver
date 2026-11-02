"""Platform badge in the footer of generated sites (openspec: add-powered-by-badge).

The edge decides whether a site shows the badge (its owner's plan lacks ``remove_badge``) and stores
``site.badge = {"show": bool, "ref": "<referral code>"}`` in the site data. The renderer only obeys that data.
BADGE_ENABLED=false switches the badge off everywhere (rollback); PLATFORM_URL is where the link points.
"""

from __future__ import annotations

import html
import os
import re
from urllib.parse import quote

from lead_form import flag_enabled
from seo import _is_html

REF_RE = re.compile(r"^[a-z0-9]{4,32}$")
MARKER = "data-platform-badge"


def normalize(settings: dict) -> dict:
    ref = str(settings.get("ref", "") or "").strip().lower()
    if ref and not REF_RE.fullmatch(ref):
        raise ValueError("ref: 4 to 32 lower case letters or digits")
    return {"show": bool(settings.get("show", False)), "ref": ref}


def platform_url() -> str:
    base = (os.environ.get("PLATFORM_URL") or "https://ideiasemacao.com.br").strip().rstrip("/")
    return base if base.startswith(("http://", "https://")) else "https://ideiasemacao.com.br"


def link(ref: str) -> str:
    query = "utm_source=badge&utm_medium=site"
    if ref and REF_RE.fullmatch(ref):
        query = f"ref={quote(ref)}&" + query
    return f"{platform_url()}/?{query}"


def fragment(ref: str) -> str:
    return (f'<div {MARKER} style="text-align:center;padding:12px 8px;font:13px/1.4 system-ui,sans-serif;'
            f'background:#f5f5f5;color:#444">'
            f'<a href="{html.escape(link(ref), quote=True)}" rel="noopener nofollow" '
            f'style="color:#444;text-decoration:underline" aria-label="Site feito com a plataforma">Feito com SuperServer</a></div>\n')


def apply(domain: str, data: dict, pages: dict[str, str]) -> dict[str, str]:
    """Adds the badge before </body> of every HTML page when the site data asks for it."""
    badge = ((data.get("site", {}) or {}).get("badge", {}) or {})
    if not flag_enabled("BADGE_ENABLED", default=False) or not badge.get("show"):
        return pages
    piece = fragment(str(badge.get("ref", "") or ""))
    out: dict[str, str] = {}
    for rel, content in pages.items():
        if not _is_html(content) or MARKER in content:
            out[rel] = content
        elif "</body>" in content:
            out[rel] = content.replace("</body>", piece + "</body>", 1)
        else:
            out[rel] = content + piece
    return out
