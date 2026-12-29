"""Standard "Assinar documento" button (openspec: add-e-signature-providers, group 4).

The HTML is the same for every provider (the provider's name never reaches the page) and carries no secret: the click
is handled by esign.js, which asks the edge for a one-time token, posts the signer's data and opens the signing link.
State lives in ``site.esign`` = {"available": bool, "pages": [..]}; the edge writes it (``esign-set``) whenever the
provider or the document changes. ``available`` false renders the button disabled with an explanation.
"""

from __future__ import annotations

import html
import os
import re

SCRIPT = "esign.js"
WIRE_SCRIPT = "esign-wire.js"   # reads the data-esign-bind/attach/send attributes of an owner's page; written only for pages that use them
FORM_SCRIPT = "esign-form.js"   # the generic form of a document template; shipped with esign.js, used only if the page includes it
MARKER = "data-esign-button"
MAX_PAGES = 20
_PAGE_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._/-]{0,100}\.html$")


def normalize_state(state: dict) -> dict:
    """Cleans the state the edge sends. Raises ValueError with the reason."""
    if not isinstance(state, dict):
        raise ValueError("esign: must be an object")
    pages = state.get("pages", ["index.html"])
    if not isinstance(pages, list) or not pages or len(pages) > MAX_PAGES:
        raise ValueError(f"esign.pages: between 1 and {MAX_PAGES} pages")
    clean = []
    for page in pages:
        if not isinstance(page, str) or not _PAGE_RE.match(page) or ".." in page:
            raise ValueError("esign.pages: invalid page name")
        if page not in clean:
            clean.append(page)
    available = bool(state.get("available", False))
    # A provider that is set up can receive the page's own document even when there is no fixed document to sign with the button.
    return {"available": available, "provider_ready": available or bool(state.get("provider_ready", False)), "pages": clean}


def render_button(domain: str, available: bool, own_button: bool = True, provider_ready: bool = False) -> str:
    d = html.escape(domain, quote=True)
    if not available:
        if provider_ready:
            # The provider is set up but there is no fixed document for the button: the page's own document route works, and a
            # disabled "unavailable" button would only confuse visitors. The block stays on the page, hidden, as the marker, and it
            # carries the site's domain: that is how the page finds the address of its own document route without it being typed in.
            return f'<section class="esign" {MARKER} data-esign-domain="{d}" data-esign-unavailable data-esign-page-ready hidden></section>'
        return (f'<section class="esign" {MARKER} data-esign-unavailable>'
                '<button type="button" class="esign-btn" disabled aria-disabled="true">Assinar documento</button>'
                '<p class="esign-note">A assinatura de documentos ainda não está disponível neste site.</p></section>')
    return (
        f'<section class="esign" {MARKER} data-esign-domain="{d}" data-esign-page-ready>'
        + ('<button type="button" class="esign-btn" data-esign-open aria-expanded="false" aria-controls="esign-form">Assinar documento</button>' if own_button else '') +
        '<form id="esign-form" class="esign-form" data-esign-form hidden novalidate>'
        '<p><label>Nome completo <input name="name" autocomplete="name" required maxlength="200"></label></p>'
        '<p><label>E-mail <input name="email" type="email" autocomplete="email" required maxlength="254"></label></p>'
        '<p><label><input type="checkbox" name="consent" required> Autorizo o uso dos meus dados para assinar o documento.</label></p>'
        '<p><button type="submit" class="esign-btn">Continuar para a assinatura</button></p>'
        '</form>'
        '<div id="esign-embed" class="esign-embed" data-esign-embed hidden></div>'
        '<p class="esign-note" role="status" aria-live="polite" data-esign-msg></p>'
        '<noscript><p class="esign-note">A assinatura de documentos exige JavaScript.</p></noscript>'
        '</section>'
    )


def inject(domain: str, data: dict, pages: dict[str, str]) -> dict[str, str]:
    """Puts the button on each configured page: in place of a ``data-esign-button`` marker when the page has one,
    otherwise before ``</main>``. Pages without either are left alone."""
    state = (data.get("site", {}) or {}).get("esign")
    if not state or not state.get("pages"):
        return pages
    block = render_button(domain, bool(state.get("available")), provider_ready=bool(state.get("provider_ready")))
    out = dict(pages)
    used = form_used = False  # `used`: a usable button was placed; `form_used`: the template form may be used
    for page in state["pages"]:
        content = out.get(page)
        if content is None:
            continue
        slot = re.search(r'<div\s+data-esign-slot\s*></div>', content)
        if slot:
            content = content[:slot.start()] + block + content[slot.end():]
        elif "</main>" in content:
            content = content.replace("</main>", block + "</main>", 1)
        else:
            continue
        # The script is loaded by the page itself, so the CSP of the site keeps working (same origin, no inline code).
        if state.get("available") and "</body>" in content:
            src = "../" * page.count("/") + SCRIPT  # relative: sites are served under /site/<domain>/ in some setups
            content = content.replace("</body>", f'<script src="{src}" defer></script></body>', 1)
        out[page] = content
        used = used or bool(state.get("available"))
        form_used = form_used or bool(state.get("available") or state.get("provider_ready"))
    if used:
        with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), SCRIPT), encoding="utf-8") as fh:
            out[SCRIPT] = fh.read()
    if form_used:
        with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), FORM_SCRIPT), encoding="utf-8") as fh:
            out[FORM_SCRIPT] = fh.read()
    return out

_BLOCK_RE = re.compile(r'<section class="esign" data-esign-button\b.*?</section>', re.S)
_WIRE_RE = re.compile(r'<script src="(?:\.\./)*' + re.escape(WIRE_SCRIPT) + r'" defer></script>')
_SCRIPT_RE = re.compile(r'<script src="(?:\.\./)*' + re.escape(SCRIPT) + r'" defer></script>')


def _has_trigger(content: str) -> bool:
    return "data-esign-trigger" in _BLOCK_RE.sub("", content)


def _place_wire_script(content: str, page: str) -> tuple[str, bool]:
    """Keeps exactly one tag of the wiring script on a page that declares a send button (outside the platform's block), and none otherwise."""
    content = _WIRE_RE.sub("", content)
    if "data-esign-send" not in _BLOCK_RE.sub("", content) or "</body>" not in content:
        return content, False
    src = "../" * page.count("/") + WIRE_SCRIPT
    return content.replace("</body>", f'<script src="{src}" defer></script></body>', 1), True


def inject_static(domain: str, state: dict, pages: dict[str, str]) -> dict[str, str]:
    """The same button for an UPLOADED static site, whose HTML is the owner's own file and is edited in place.

    Unlike ``inject`` it must be repeatable on its own output (the site is not regenerated from data): a button already on
    the page is replaced where it stands, otherwise it goes in a ``<div data-esign-slot></div>`` the owner left, before
    ``</main>``, or before ``</body>``. The script tag is kept to one. Pages that are missing are skipped; the script file is
    returned only when a usable button was placed."""
    if not state or not state.get("pages"):
        return pages
    out = dict(pages)
    used = form_used = wire_used = False
    for page in state["pages"]:
        content = out.get(page)
        if content is None:
            continue
        # A button of the owner marked data-esign-trigger opens the form, so the platform's own button is left out.
        block = render_button(domain, bool(state.get("available")), own_button=not _has_trigger(content), provider_ready=bool(state.get("provider_ready")))
        content = _SCRIPT_RE.sub("", content)
        slot = re.search(r'<div\s+data-esign-slot\s*></div>', content)
        if _BLOCK_RE.search(content):
            content = _BLOCK_RE.sub(lambda _m: block, content, count=1)
        elif slot:
            content = content[:slot.start()] + block + content[slot.end():]
        elif "</main>" in content:
            content = content.replace("</main>", block + "</main>", 1)
        elif "</body>" in content:
            content = content.replace("</body>", block + "</body>", 1)
        else:
            continue
        if state.get("available") and "</body>" in content:
            src = "../" * page.count("/") + SCRIPT
            content = content.replace("</body>", f'<script src="{src}" defer></script></body>', 1)
        wire = False
        if state.get("available") or state.get("provider_ready"):
            content, wire = _place_wire_script(content, page)
        wire_used = wire_used or wire
        out[page] = content
        used = used or bool(state.get("available"))
        form_used = form_used or bool(state.get("available") or state.get("provider_ready"))
    if used:
        with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), SCRIPT), encoding="utf-8") as fh:
            out[SCRIPT] = fh.read()
    if form_used:
        with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), FORM_SCRIPT), encoding="utf-8") as fh:
            out[FORM_SCRIPT] = fh.read()
    if wire_used:
        with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), WIRE_SCRIPT), encoding="utf-8") as fh:
            out[WIRE_SCRIPT] = fh.read()
    return out
