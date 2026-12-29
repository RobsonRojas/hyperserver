"""What the AI is told about the signature of an uploaded site and about the fields of its pages
(openspec: ai-esign-prefill-tool-and-honest-noop).

Only structure goes out: ids, names, types, labels, the form a field sits in, and the buttons of the owner. Never a typed value, a
hidden or password field, or anything inside the platform's own signature block."""

from __future__ import annotations

import html.parser
import re

MAX_FIELDS = 60
MAX_BUTTONS = 20
_TEXT = 60

_BLOCK_RE = re.compile(r'<section class="esign" data-esign-button\b.*?</section>', re.S)
_HEADINGS = ("h1", "h2", "h3")
_SKIPPED_TYPES = {"hidden", "password", "submit", "button", "reset", "image", "file"}


def _short(text: str) -> str:
    return " ".join((text or "").split())[:_TEXT]


def mask_platform_block(source: str) -> str:
    """The page with the platform's signature block blanked out, same length, so offsets stay true."""
    return _BLOCK_RE.sub(lambda m: re.sub(r"[^\n]", " ", m.group(0)), source)


class _Collector(html.parser.HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.fields: list[dict] = []
        self.buttons: list[dict] = []
        self.triggers: list[dict] = []
        self.labels_for: dict[str, str] = {}
        self._form = ""
        self._heading = ""
        self._in_heading = ""
        self._heading_text = ""
        self._label: dict | None = None
        self._last_label = ""   # a label with no "for" and no field inside it names the field that comes right after it
        self._button: dict | None = None

    def handle_starttag(self, tag, attrs):
        a = {k: (v or "") for k, v in attrs}
        if tag == "form":
            self._form = a.get("id") or self._heading
        elif tag in _HEADINGS:
            self._in_heading = tag
            self._heading_text = ""
        elif tag == "label":
            self._label = {"for": a.get("for", ""), "text": "", "inner": []}
        elif tag in ("input", "select", "textarea"):
            kind = a.get("type", "text").lower() if tag == "input" else tag
            if kind in _SKIPPED_TYPES:
                return
            field = {"id": a.get("id", ""), "name": a.get("name", ""), "type": kind,
                     "label": _short(a.get("aria-label", "")), "_ph": _short(a.get("placeholder", "")), "form": _short(self._form or self._heading)}
            if not field["id"] and not field["name"]:
                return
            if not field["label"] and self._label is None and self._last_label:
                field["label"] = self._last_label
            self._last_label = ""
            self.fields.append(field)
            if self._label is not None:
                self._label["inner"].append(field)
        elif tag in ("button", "a"):
            self._button = {"tag": tag, "id": a.get("id", ""), "text": "", "trigger": "data-esign-trigger" in a,
                            "cls": a.get("class", "")}

    def handle_endtag(self, tag):
        if tag == self._in_heading:
            self._heading = _short(self._heading_text)
            self._in_heading = ""
        elif tag == "label" and self._label is not None:
            text = _short(self._label["text"])
            if self._label["for"]:
                self.labels_for[self._label["for"]] = text
            elif not self._label["inner"]:
                self._last_label = text
            for field in self._label["inner"]:
                if not field["label"]:
                    field["label"] = text
            self._label = None
        elif tag == "form":
            self._form = ""
        elif tag in ("button", "a") and self._button is not None and self._button["tag"] == tag:
            b = self._button
            self._button = None
            text = _short(b["text"])
            if b["trigger"]:
                self.triggers.append({"id": b["id"], "text": text})
            if tag == "button" or "btn" in b["cls"].split():
                if text or b["id"]:
                    self.buttons.append({"id": b["id"], "text": text})

    def handle_data(self, data):
        if self._in_heading:
            self._heading_text += data
        if self._label is not None:
            self._label["text"] += data
        if self._button is not None:
            self._button["text"] += data


def _collect(source: str) -> _Collector:
    parser = _Collector()
    try:
        parser.feed(source)
        parser.close()
    except Exception:   # malformed markup: this is only a hint for the AI
        pass
    for field in parser.fields:
        if not field["label"] and field["id"] in parser.labels_for:
            field["label"] = parser.labels_for[field["id"]]
        field["label"] = field["label"] or field.pop("_ph", "")
        field.pop("_ph", None)
    return parser


# A page that sends its own document names the address in a constant (WEBHOOK_URL in the Desmultado page).
_ENDPOINT_VAR_RE = re.compile(r"""\b([A-Z0-9_]*(?:WEBHOOK|ENDPOINT)[A-Z0-9_]*)\s*=\s*(["'])(.{0,2000}?)\2""")


def esign_context(files: dict[str, str], domain: str = "", provider_ready: bool | None = None, templates: list | None = None) -> dict:
    """``{"esign": {...}, "page_fields": [...]}`` for the pages of an uploaded site that carry the platform's signature block, or ``{}``.

    ``provider_ready`` says whether a signature provider is set up (the block is active, or hidden-and-ready: no fixed document, but the
    page's own document route works). Only then is ``document_endpoint`` given, and the model is told never to invent an address
    (openspec: esign-sign-page-document). Without a ready provider the model is told so, instead of being left to guess."""
    # ``provider_ready`` is what the platform's database says (None: not told, so the block on the page is the only evidence). The page's
    # block is only rewritten when the owner saves the provider again, so it can say "unavailable" for a site whose provider is set up.
    pages: list[str] = []
    fields: list[dict] = []
    buttons: list[dict] = []
    triggers: list[dict] = []
    platform_button = False
    ready = bool(provider_ready)
    endpoint = f"/api/esign/{domain}/document" if domain else ""
    page_webhook: dict | None = None
    uses_endpoint = False
    for rel in sorted(files):
        if not rel.lower().endswith(".html"):
            continue
        source = files[rel] or ""
        block = _BLOCK_RE.search(source)
        if not block and not provider_ready:
            continue
        pages.append(rel)
        if block:
            opening = block.group(0).split(">", 1)[0]
            if provider_ready is None:
                ready = ready or "data-esign-unavailable" not in opening or "data-esign-page-ready" in opening
            platform_button = platform_button or "data-esign-open" in block.group(0)
        parsed = _collect(mask_platform_block(source))
        for f in parsed.fields:
            fields.append({"page": rel, **f})
        for b in parsed.buttons:
            buttons.append({"page": rel, **b})
        for t in parsed.triggers:
            triggers.append({"page": rel, **t})
        masked = mask_platform_block(source)
        if endpoint and endpoint in masked:
            uses_endpoint = True
        if page_webhook is None:
            found = _ENDPOINT_VAR_RE.search(masked)
            if found:
                page_webhook = {"page": rel, "name": found.group(1), "value": found.group(3)[:120]}
    if not pages:
        return {}
    info = {"pages": pages, "provider_ready": ready}
    if not ready:
        info["note"] = "a assinatura nao esta configurada neste site: nao ha endereco de assinatura. Nao invente um."
        return {"esign": info}
    info.update({"triggers": triggers[:MAX_BUTTONS], "buttons": buttons[:MAX_BUTTONS], "platform_button": platform_button})
    if endpoint:
        info["document_endpoint"] = endpoint
        info["page_uses_endpoint"] = uses_endpoint
        if page_webhook:
            info["page_webhook"] = page_webhook
    if templates is not None:
        # The site's document templates and what the pages already wire to them (openspec: ai-edit-reaches-desmultado-quality): the marker
        # names and the ids the wiring tools need, so the model copies them instead of guessing.
        import esign_wiring
        from document_reader import TYPES as READ_TYPES
        info["templates"] = [{"id": t.get("id"), "name": t.get("name", "")[:60],
                              "fields": [{k: f.get(k) for k in ("key", "label", "type", "required", "applies") if f.get(k) not in (None, "")} for f in (t.get("fields") or [])[:40]]}
                             for t in templates[:6] if isinstance(t, dict)]
        info["wiring"] = esign_wiring.describe(files, templates)
        info["document_reading"] = {"types": {k: list(v[1]) for k, v in READ_TYPES.items()},
                                    "note": "a leitura precisa ser ligada pelo dono no painel (aba Assinatura); a página so declara de onde cada dado vem"}
    return {"esign": info, "page_fields": fields[:MAX_FIELDS]}
