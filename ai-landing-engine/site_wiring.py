"""The edits the AI makes to wire an owner's page to a document template (openspec: ai-edit-reaches-desmultado-quality, ai-esign-page-wiring).

Each function takes the text of one page and returns the new text, or raises ``Refused`` with a sentence the model (and then the owner) can
act on. They only add or change the ``data-esign-*`` attributes described in ``esign_wiring.py`` and, for a fixed value, one hidden field.
What they never do: write an address, a script, a style, or any text of the model's own into the page. Everything that comes from the model is
a closed value (a marker name, an attachment name, a selector that must exist on the page, a template id that must exist on the site).

Nothing here reads the disk or imports the agent: ``site_agent`` loads the files, calls these, and publishes the result through the same path
as every other edit.
"""
from __future__ import annotations

import re
from html import escape

import esign_wiring
import site_locate
from esign_button import _BLOCK_RE

MAX_FIXED = 200
FIXED_RE_BAD = "{" + "{"
_TAG_RE = re.compile(r"<(input|select|textarea|button|a)\b((?:[^>\"']|\"[^\"]*\"|'[^']*')*)>", re.I)
_BUTTON_RE = re.compile(r"<(button|a)\b((?:[^>\"']|\"[^\"]*\"|'[^']*')*)>(.*?)</\1\s*>", re.S | re.I)
_ATTR_RE = r"""(?<![\w-]){name}(?:\s*=\s*(?:"[^"]*"|'[^']*'|[^\s>]+))?"""


class Refused(Exception):
    """A request the page cannot take; the message says what to change."""


def _masked(text: str) -> str:
    """The page with the platform's own block blanked out (same length), so nothing in it can be found or changed."""
    return _BLOCK_RE.sub(lambda m: re.sub(r"[^\n]", " ", m.group(0)), text)


def _attr(attrs: str, name: str):
    m = re.search(r"""(?<![\w-])""" + re.escape(name) + r"""\s*=\s*(?:"([^"]*)"|'([^']*)'|([^\s>]+))""", attrs)
    return (m.group(1) if m.group(1) is not None else m.group(2) if m.group(2) is not None else m.group(3)) if m else None


def _with_attrs(tag: str, changes: dict) -> str:
    """The opening tag with the given attributes set (a value) or removed (None). Other attributes are left exactly as they were."""
    m = re.fullmatch(r"(<[A-Za-z]+)(.*?)(\s*/?>)", tag, re.S)
    head, attrs, tail = m.group(1), m.group(2), m.group(3)
    for name, value in changes.items():
        attrs = re.sub(r"\s+" + _ATTR_RE.format(name=re.escape(name)), "", attrs)
        if value is not None:
            attrs += f' {name}="{escape(str(value), quote=True)}"'
    return head + attrs + tail


def _selector(selector: str, what: str) -> tuple[str, str]:
    s = (selector or "").strip()
    if esign_wiring.SELECTOR_ID_RE.match(s):
        return "id", s[1:]
    by_name = esign_wiring.SELECTOR_NAME_RE.match(s)
    if by_name:
        return "name", by_name.group(1)
    raise Refused(f"não consegui usar “{s[:40]}” como {what}; use o id do campo (#id) ou [name=x]")


def _elements(text: str, kinds=("input", "select", "textarea")):
    for m in _TAG_RE.finditer(_masked(text)):
        if m.group(1).lower() in kinds:
            yield m


def _find_field(text: str, selector: str, what: str, want_file: bool | None = None):
    """The one form field the selector names (outside the platform's block): its match in ``text``."""
    kind, value = _selector(selector, what)
    found = [m for m in _elements(text) if _attr(m.group(2), kind) == value]
    if want_file is not None:
        found = [m for m in found if ((_attr(m.group(2), "type") or "text").lower() == "file") == want_file]
    if not found:
        raise Refused(f"não achei na página o campo {selector[:40]} ({what})" + (" de arquivo" if want_file else ""))
    if len(found) > 1:
        raise Refused(f"há {len(found)} campos que combinam com {selector[:40]}; use o id do campo")
    return found[0]


def _replace_tag(text: str, m, new_tag: str) -> str:
    return text[:m.start()] + new_tag + text[m.end():]


def _need_template(templates, template_id: str) -> dict:
    if templates is None:
        raise Refused("os modelos de documento do site não estão disponíveis agora; tente de novo")
    for t in templates:
        if isinstance(t, dict) and t.get("id") == template_id:
            return t
    names = ", ".join(f"{t.get('name') or t.get('id')} ({t.get('id')})" for t in templates[:5] if isinstance(t, dict)) or "nenhum modelo"
    raise Refused(f"o modelo {template_id[:40]!r} não existe neste site; modelos: {names}")


def _when(value) -> str | None:
    if value in (None, ""):
        return None
    if not isinstance(value, str) or not esign_wiring.WHEN_RE.match(value):
        raise Refused("`when` aceita só letras minúsculas, números, _ e - (até 20), por exemplo pf ou pj")
    return value


# ----------------------------------------------------------------------------- the four edits
def set_binding(text: str, templates, template_id: str, key: str, field: str = "", fixed_value: str = "", upper: bool = False, when=None) -> str:
    """A field of the page (or a fixed text) goes to the marker ``key`` of the template."""
    template = _need_template(templates, template_id)
    if not esign_wiring.KEY_RE.match(key or ""):
        raise Refused("o marcador deve ter letras maiúsculas, números e _ (por exemplo NOME)")
    keys = [f.get("key") for f in template.get("fields", []) if isinstance(f, dict)]
    if key not in keys:
        raise Refused(f"o modelo não tem o marcador {key}; marcadores: {', '.join(k for k in keys if k)}")
    if bool(field) == bool(fixed_value):
        raise Refused("informe o campo da página (`field`) OU um texto fixo (`fixed_value`), um dos dois")
    when = _when(when)
    if fixed_value:
        if len(fixed_value) > MAX_FIXED or FIXED_RE_BAD in fixed_value or "\n" in fixed_value:
            raise Refused(f"o texto fixo deve ter uma linha de até {MAX_FIXED} caracteres e não pode ter marcadores")
        tag = _with_attrs('<input type="hidden">', {"data-esign-bind": key, "data-esign-value": fixed_value, "data-esign-when": when})
        body = _masked(text).lower().rfind("</body>")
        if body < 0:
            raise Refused("a página não tem </body>; não há onde pôr o texto fixo")
        # a fixed text for a marker is declared once: the same marker bound again replaces the earlier declaration
        text = re.sub(r"<input type=\"hidden\"[^>]*data-esign-bind=\"" + re.escape(key) + r"\"[^>]*data-esign-value=[^>]*>", "", text)
        body = _masked(text).lower().rfind("</body>")
        return text[:body] + tag + text[body:]
    m = _find_field(text, field, "campo do marcador " + key)
    if (_attr(m.group(2), "type") or "").lower() == "file":
        raise Refused("um campo de arquivo não vai para um marcador; use set_esign_attachment")
    return _replace_tag(text, m, _with_attrs(m.group(0), {"data-esign-bind": key, "data-esign-case": "upper" if upper else None, "data-esign-when": when}))


def set_attachment(text: str, field: str, name: str, when=None) -> str:
    """A file field of the page is kept on the CRM record under ``name``."""
    if not esign_wiring.ATTACH_RE.match(name or ""):
        raise Refused("o nome do anexo deve ter letras minúsculas, números e _ (por exemplo cnh)")
    when = _when(when)
    m = _find_field(text, field, "campo do anexo " + name, want_file=True)
    for other in _elements(text):
        if other.start() != m.start() and _attr(other.group(2), "data-esign-attach") == name:
            raise Refused(f"o anexo {name} já está em outro campo; use outro nome")
    return _replace_tag(text, m, _with_attrs(m.group(0), {"data-esign-attach": name, "data-esign-when": when}))


def _selectors(value: str, text: str, what: str, limit: int = 6) -> str:
    parts = [p.strip() for p in (value or "").split(",") if p.strip()]
    if not parts:
        raise Refused(f"indique {what}")
    if len(parts) > limit:
        raise Refused(f"indique no máximo {limit} campos para {what}")
    for part in parts:
        _find_field(text, part, what)
    return ", ".join(parts)


def set_send(text: str, templates, template_id: str, button: str, name_from: str, email_from: str, mode_from: str = "", consent: str = "",
             message: str = "") -> str:
    """The button that fills the template, sends it and opens the signature. There is exactly one per page."""
    _need_template(templates, template_id)
    visible = _masked(text)
    name_value = _selectors(name_from, text, "os campos do nome de quem assina")
    email_value = _selectors(email_from, text, "os campos do e-mail de quem assina")
    extra = {}
    if mode_from:
        extra["data-esign-mode-from"] = _selectors(mode_from, text, "o campo que diz o modo da página", 1)
    if consent:
        found = _find_field(text, consent, "caixa de autorização")
        if (_attr(found.group(2), "type") or "").lower() != "checkbox":
            raise Refused("a caixa de autorização deve ser um campo type=checkbox")
        extra["data-esign-consent"] = consent.strip()
    if message:
        kind, value = _selector(message, "lugar das mensagens")
        if not any(_attr(m.group(2), kind) == value for m in re.finditer(r"<([A-Za-z]+)\b((?:[^>\"']|\"[^\"]*\"|'[^']*')*)>", visible)):
            raise Refused(f"não achei na página o lugar das mensagens {message[:40]}")
        extra["data-esign-message"] = message.strip()
    want = (button or "").strip()
    if not want:
        raise Refused("diga qual botão da página envia o documento")
    wanted_id = want[1:] if want.startswith("#") else ""
    wanted_text = site_locate.normalize(re.sub(r"\s+", " ", want)).strip()
    matches = []
    for m in _BUTTON_RE.finditer(visible):
        ident = _attr(m.group(2), "id")
        shown = site_locate.normalize(re.sub(r"\s+", " ", re.sub(r"<[^>]*>", "", m.group(3)))).strip()
        if (wanted_id and ident == wanted_id) or (not wanted_id and shown and wanted_text in shown):
            matches.append(m)
    if not matches:
        raise Refused(f"não achei na página o botão “{want[:40]}”")
    if len(matches) > 1:
        raise Refused(f"há {len(matches)} botões que combinam com “{want[:40]}”; use o id do botão")
    chosen = matches[0]
    others = [m for m in re.finditer(r"<[A-Za-z]+\b((?:[^>\"']|\"[^\"]*\"|'[^']*')*)>", visible) if m.start() != chosen.start() and "data-esign-send" in m.group(1)]
    if others:
        raise Refused("a página já tem outro botão de envio; deve haver só um, então use esse mesmo botão")
    opening = re.match(r"<[A-Za-z]+\b(?:[^>\"']|\"[^\"]*\"|'[^']*')*>", text[chosen.start():]).group(0)
    changes = {"data-esign-send": template_id, "data-esign-name-from": name_value, "data-esign-email-from": email_value,
               "data-esign-mode-from": None, "data-esign-consent": None, "data-esign-message": None, **extra}
    new_open = _with_attrs(opening, changes)
    if chosen.group(1).lower() == "button" and _attr(new_open, "type") is None:
        new_open = _with_attrs(new_open, {"type": "button"})
    return text[:chosen.start()] + new_open + text[chosen.start() + len(opening):]


def set_reading(text: str, file_field: str, kind: str, targets: list[dict]) -> str:
    """A file field holds a document the server may read, and some fields of the page may be filled from it."""
    from document_reader import TYPES
    if kind not in TYPES:
        raise Refused(f"não sei ler documentos do tipo {kind[:20]!r}; tipos: {', '.join(TYPES)}")
    if not isinstance(targets, list) or not targets or len(targets) > 30:
        raise Refused("informe de 1 a 30 campos a preencher (`targets`), cada um com `field` e `from`")
    names = TYPES[kind][1]
    plan = []
    for t in targets:
        if not isinstance(t, dict) or not isinstance(t.get("field"), str) or not isinstance(t.get("from"), str):
            raise Refused("cada item de `targets` precisa de `field` (o campo da página) e `from` (o que ler)")
        if t["from"] not in names:
            raise Refused(f"o documento {kind} não tem o dado {t['from'][:30]!r}; dados: {', '.join(names)}")
        plan.append((t["field"], f"{kind}.{t['from']}"))
    m = _find_field(text, file_field, "campo do documento", want_file=True)
    text = _replace_tag(text, m, _with_attrs(m.group(0), {"data-esign-read-as": kind}))
    for field, entry in plan:
        found = _find_field(text, field, "campo a preencher")
        if (_attr(found.group(2), "type") or "text").lower() in ("file", "checkbox", "radio", "hidden", "password"):
            raise Refused(f"o campo {field[:40]} não é de texto; só campos de texto, lista e área de texto são preenchidos")
        current = [p.strip() for p in (_attr(found.group(2), "data-esign-read") or "").split(",") if p.strip()]
        if entry not in current:
            current.append(entry)
        text = _replace_tag(text, found, _with_attrs(found.group(0), {"data-esign-read": ", ".join(current)}))
    return text
