"""WhatsApp share link on generated sites (openspec: add-whatsapp-share).

Off unless the owner turns it on (``site.share.whatsapp``). The link is plain HTML to ``https://wa.me/?text=...``:
no script, no tracker, nothing sent to the platform. The text carries the page address (the canonical base the
owner's site would use, see seo.canonical_base) and is limited and percent-encoded so any character works.
"""

from __future__ import annotations

import html
from urllib.parse import quote

import seo
from seo import _is_html

MARKER = "data-whatsapp-share"
MAX_TEXT = 300


def normalize(settings: dict) -> dict:
    value = settings.get("whatsapp", False)
    if not isinstance(value, bool):
        raise ValueError("whatsapp: true or false")
    return {"whatsapp": value}


def share_link(text: str, url: str) -> str:
    message = (text.strip()[:MAX_TEXT] + " " + url).strip()
    return "https://wa.me/?text=" + quote(message, safe="")


def apply(domain: str, data: dict, pages: dict[str, str]) -> dict[str, str]:
    """Adds the share link before </body> of every HTML page when the owner enabled it."""
    site = data.get("site", {}) or {}
    if not (site.get("share", {}) or {}).get("whatsapp"):
        return pages
    base = seo.canonical_base(domain, data)
    title = str((site.get("header", {}) or {}).get("content") or site.get("title") or domain)
    out: dict[str, str] = {}
    for rel, content in pages.items():
        if not _is_html(content) or MARKER in content:
            out[rel] = content
            continue
        href = share_link(f"Conheça {title}:", seo._page_url(base, rel))
        piece = (f'<p {MARKER} style="text-align:center;margin:16px 0"><a href="{html.escape(href, quote=True)}" rel="noopener" '
                 f'target="_blank" style="display:inline-block;padding:8px 14px;border-radius:6px;background:#25d366;color:#073b1c;'
                 f'font:600 14px system-ui,sans-serif;text-decoration:none">Compartilhar no WhatsApp</a></p>\n')
        out[rel] = content.replace("</body>", piece + "</body>", 1) if "</body>" in content else content + piece
    return out
