"""CRM forms rendered into a site (openspec: add-crm-module, groups 2 and 3).

The owner's configuration lives in ``site.crm`` of the site data: ``{"enabled": bool, "forms": [definition, ...]}``.
The edge keeps the form ids and versions and calls ``site_render.py crm-set`` with the whole state; this module checks
it and ``inject`` puts every published form on its page. The edge stores exactly what ``normalize_state`` returned and
validates each submission against that copy.

A form posts to ``/crm/<domain>/<form id>`` with a signed token (HMAC over domain, form id, version and render time,
key derived from DEPLOY_SECRET) and a honeypot. The page works without JavaScript. Without DEPLOY_SECRET, with the CRM
off or with the form unpublished nothing is rendered.
"""

from __future__ import annotations

import hashlib
import hmac
import html
import os
import re
import time

TEMPLATES_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "crm_templates.json")
TOKEN_LABEL = b"crm-token-v1"

FIELD_TYPES = ("text", "textarea", "email", "phone", "number", "date", "select", "multiselect", "checkbox", "file")
# File fields (openspec: add-two-screen-intake-template). The edge decides the real type from the bytes; this list only
# says which kinds a field may accept and gives the browser a hint through the accept attribute.
FILE_KINDS = {"pdf": ".pdf", "png": ".png", "jpeg": ".jpg,.jpeg", "docx": ".docx", "xlsx": ".xlsx", "txt": ".txt"}
MAX_FILES_PER_FIELD = 5
MAX_FILE_BYTES = 10 * 1024 * 1024
DEFAULT_FILE_BYTES = 5 * 1024 * 1024
MAX_FIELDS = 40
MAX_LABEL = 120
MAX_OPTIONS = 20
MAX_OPTION = 80
MAX_FORMS_PER_SITE = 10
MIN_RETENTION_DAYS = 30
MAX_RETENTION_DAYS = 3650
KEY_RE = re.compile(r"^[a-z][a-z0-9_]{0,31}$")
ID_RE = re.compile(r"^[0-9a-f]{16}$")
EMAIL_RE = re.compile(r"^[^@\s<>\"']{1,64}@[A-Za-z0-9.-]{1,253}\.[A-Za-z]{2,24}$")
# Page of the same site only: a relative path to an html file, never a scheme, host or traversal.
PAGE_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_./-]{0,100}\.html$")
RESERVED_KEYS = {"t", "website", "consent", "form", "site", "id"}


def load_templates() -> dict:
    import json
    with open(TEMPLATES_FILE, encoding="utf-8") as fh:
        return json.load(fh)


def template_catalog() -> list[dict]:
    return [{"id": key, "name": value["name"], "description": value["description"], "fields": value["fields"],
             "consent_text": value["consent_text"], "retention_days": value["retention_days"]}
            for key, value in load_templates().items()]


def from_template(template: str, name: str | None = None) -> dict:
    """A new form definition copied from the catalog; the catalog itself is never modified."""
    templates = load_templates()
    if template not in templates:
        raise ValueError(f"template: unknown template {template!r}")
    source = templates[template]
    import copy
    return {
        "name": (name or source["name"]).strip()[:MAX_LABEL],
        "template": template,
        "title": source["title"],
        "page": "index.html",
        "published": False,
        "fields": copy.deepcopy(source["fields"]),
        "consent_text": source["consent_text"],
        "consent_version": "v1",
        "success_message": source["success_message"],
        "redirect": "",
        "retention_days": source["retention_days"],
    }


def _has_markup(text: str) -> bool:
    return any(ch in text for ch in "<>") or "&#" in text or any(ord(ch) < 32 for ch in text)


def _text(value, field: str, errors: list[str], limit: int, required: bool = True) -> str:
    if not isinstance(value, str):
        value = "" if value is None else str(value)
    value = value.strip()
    if required and not value:
        errors.append(f"{field}: required")
    if len(value) > limit:
        errors.append(f"{field}: up to {limit} characters")
    if _has_markup(value):
        errors.append(f"{field}: markup and control characters are not allowed")
    return value


def normalize_field(raw: dict, index: int, errors: list[str]) -> dict:
    where = f"fields[{index}]"
    if not isinstance(raw, dict):
        errors.append(f"{where}: must be an object")
        return {}
    key = str(raw.get("key", "") or "")
    if not KEY_RE.match(key) or key in RESERVED_KEYS:
        errors.append(f"{where}.key: lowercase letters, digits and _, starting with a letter, not reserved")
    ftype = raw.get("type", "text")
    if ftype not in FIELD_TYPES:
        errors.append(f"{where}.type: one of {', '.join(FIELD_TYPES)}")
        ftype = "text"
    label = _text(raw.get("label"), f"{where}.label", errors, MAX_LABEL)
    options: list[str] = []
    if ftype in ("select", "multiselect"):
        raw_options = raw.get("options")
        if not isinstance(raw_options, list) or not raw_options:
            errors.append(f"{where}.options: at least one option")
            raw_options = []
        if len(raw_options) > MAX_OPTIONS:
            errors.append(f"{where}.options: up to {MAX_OPTIONS}")
        for option in raw_options[:MAX_OPTIONS]:
            options.append(_text(option, f"{where}.options", errors, MAX_OPTION))
        if len(set(options)) != len(options):
            errors.append(f"{where}.options: duplicated option")
    limit = 5000 if ftype == "textarea" else 2000
    out = {
        "key": key,
        "label": label,
        "type": ftype,
        "required": bool(raw.get("required", False)),
        "searchable": bool(raw.get("searchable", False)) or ftype in ("email", "phone"),
    }
    if ftype in ("select", "multiselect"):
        out["options"] = options
    if ftype == "file":
        max_files = raw.get("max_files", 1)
        if not isinstance(max_files, int) or isinstance(max_files, bool) or not (1 <= max_files <= MAX_FILES_PER_FIELD):
            errors.append(f"{where}.max_files: between 1 and {MAX_FILES_PER_FIELD}")
            max_files = 1
        max_bytes = raw.get("max_bytes", DEFAULT_FILE_BYTES)
        if not isinstance(max_bytes, int) or isinstance(max_bytes, bool) or not (1 <= max_bytes <= MAX_FILE_BYTES):
            errors.append(f"{where}.max_bytes: between 1 and {MAX_FILE_BYTES}")
            max_bytes = DEFAULT_FILE_BYTES
        accept = raw.get("accept", list(FILE_KINDS))
        if (not isinstance(accept, list) or not accept or any(a not in FILE_KINDS for a in accept)):
            errors.append(f"{where}.accept: a non-empty list of {', '.join(FILE_KINDS)}")
            accept = list(FILE_KINDS)
        out["max_files"] = max_files
        out["max_bytes"] = max_bytes
        out["accept"] = list(dict.fromkeys(accept))
        out["searchable"] = False
    if ftype in ("text", "textarea"):
        max_len = raw.get("max", limit)
        if not isinstance(max_len, int) or isinstance(max_len, bool) or not (1 <= max_len <= limit):
            errors.append(f"{where}.max: between 1 and {limit}")
            max_len = limit
        out["max"] = max_len
    return out


def normalize_form(raw: dict, errors: list[str], where: str) -> dict:
    if not isinstance(raw, dict):
        errors.append(f"{where}: must be an object")
        return {}
    form_id = str(raw.get("id", "") or "")
    if not ID_RE.match(form_id):
        errors.append(f"{where}.id: 16 hex characters")
    version = raw.get("version", 1)
    if not isinstance(version, int) or isinstance(version, bool) or version < 1:
        errors.append(f"{where}.version: a positive integer")
        version = 1
    name = _text(raw.get("name"), f"{where}.name", errors, MAX_LABEL)
    title = _text(raw.get("title", name), f"{where}.title", errors, MAX_LABEL)
    raw_fields = raw.get("fields")
    fields: list[dict] = []
    if not isinstance(raw_fields, list) or not raw_fields:
        errors.append(f"{where}.fields: at least one field")
        raw_fields = []
    if len(raw_fields) > MAX_FIELDS:
        errors.append(f"{where}.fields: up to {MAX_FIELDS}")
    for index, field in enumerate(raw_fields[:MAX_FIELDS]):
        fields.append(normalize_field(field, index, errors))
    keys = [f.get("key") for f in fields]
    if len(set(keys)) != len(keys):
        errors.append(f"{where}.fields: duplicated key")
    consent = _text(raw.get("consent_text"), f"{where}.consent_text", errors, 500)
    success = _text(raw.get("success_message", "Recebemos sua mensagem."), f"{where}.success_message", errors, 300)
    redirect = str(raw.get("redirect", "") or "").strip()
    if redirect and (not PAGE_RE.match(redirect) or ".." in redirect):
        errors.append(f"{where}.redirect: a page of this site, for example obrigado.html")
    page = str(raw.get("page", "index.html") or "index.html").lstrip("/")
    if not PAGE_RE.match(page) or ".." in page:
        errors.append(f"{where}.page: a page of this site")
    notify = str(raw.get("notify_email", "") or "").strip()
    if notify and (not EMAIL_RE.match(notify) or len(notify) > 254):
        errors.append(f"{where}.notify_email: a valid e-mail address")
    retention = raw.get("retention_days", 365)
    if not isinstance(retention, int) or isinstance(retention, bool) or not (
            MIN_RETENTION_DAYS <= retention <= MAX_RETENTION_DAYS):
        errors.append(f"{where}.retention_days: between {MIN_RETENTION_DAYS} and {MAX_RETENTION_DAYS}")
        retention = 365
    return {
        "id": form_id,
        "version": version,
        "name": name,
        "template": str(raw.get("template", "") or "")[:32],
        "title": title,
        "page": page,
        "published": bool(raw.get("published", False)),
        "fields": fields,
        "consent_text": consent,
        "consent_version": str(raw.get("consent_version", "") or "v1")[:32],
        "success_message": success,
        "redirect": redirect,
        "notify_email": notify,
        "retention_days": retention,
    }


def normalize_state(state: dict) -> dict:
    """Validates the whole CRM state of a site. Returns the cleaned state or raises ValueError with every reason."""
    if not isinstance(state, dict):
        raise ValueError("crm: must be an object")
    errors: list[str] = []
    forms_raw = state.get("forms", [])
    if not isinstance(forms_raw, list):
        errors.append("forms: must be a list")
        forms_raw = []
    if len(forms_raw) > MAX_FORMS_PER_SITE:
        errors.append(f"forms: up to {MAX_FORMS_PER_SITE} forms per site")
    forms = [normalize_form(f, errors, f"forms[{i}]") for i, f in enumerate(forms_raw[:MAX_FORMS_PER_SITE])]
    ids = [f.get("id") for f in forms]
    if len(set(ids)) != len(ids):
        errors.append("forms: duplicated id")
    if errors:
        raise ValueError("; ".join(errors))
    return {"enabled": bool(state.get("enabled", False)), "forms": forms}


def signing_key() -> bytes | None:
    secret = os.environ.get("DEPLOY_SECRET", "")
    if not secret:
        return None
    return hmac.new(secret.encode("utf-8"), TOKEN_LABEL, hashlib.sha256).digest()


def make_token(domain: str, form_id: str, version: int, now: int, key: bytes) -> str:
    message = f"{domain}|{form_id}|{version}|{now}".encode("utf-8")
    return f"{now}.{hmac.new(key, message, hashlib.sha256).hexdigest()}"


def _control(field: dict, form_id: str) -> str:
    key, label = field["key"], html.escape(field["label"])
    ident = f"crm-{form_id}-{key}"
    required = " required" if field.get("required") else ""
    star = ' <span aria-hidden="true">*</span>' if field.get("required") else ""
    ftype = field["type"]
    if ftype == "checkbox":
        return (f'<p><label><input type="checkbox" id="{ident}" name="{key}" value="on"{required}> {label}{star}</label></p>')
    if ftype == "file":
        accept = ",".join(FILE_KINDS[k] for k in field["accept"])
        multiple = " multiple" if field.get("max_files", 1) > 1 else ""
        control = (f'<input id="{ident}" name="{key}" type="file" accept="{accept}"{multiple}{required} '
                   f'data-max-files="{field.get("max_files", 1)}" data-max-bytes="{field.get("max_bytes", DEFAULT_FILE_BYTES)}">')
    elif ftype == "textarea":
        control = f'<textarea id="{ident}" name="{key}" rows="4" maxlength="{field.get("max", 5000)}"{required}></textarea>'
    elif ftype == "select":
        opts = '<option value=""></option>' + "".join(
            f'<option value="{html.escape(o, quote=True)}">{html.escape(o)}</option>' for o in field["options"])
        control = f'<select id="{ident}" name="{key}"{required}>{opts}</select>'
    elif ftype == "multiselect":
        boxes = "".join(
            f'<label><input type="checkbox" name="{key}" value="{html.escape(o, quote=True)}"> {html.escape(o)}</label> '
            for o in field["options"])
        return f'<fieldset><legend>{label}{star}</legend>{boxes}</fieldset>'
    else:
        input_type = {"text": "text", "email": "email", "phone": "tel", "number": "number", "date": "date"}[ftype]
        maxlen = f' maxlength="{field.get("max", 254)}"' if ftype in ("text", "email", "phone") else ""
        auto = {"email": "email", "phone": "tel"}.get(ftype, "off")
        control = f'<input id="{ident}" name="{key}" type="{input_type}"{maxlen}{required} autocomplete="{auto}">'
    return f'<p><label for="{ident}">{label}{star}</label><br>{control}</p>'


def render_form(domain: str, form: dict, key: bytes, now: int | None = None) -> str:
    token = make_token(domain, form["id"], form["version"], int(now if now is not None else time.time()), key)
    rows = "\n".join(_control(f, form["id"]) for f in form["fields"])
    consent = html.escape(form["consent_text"])
    d = html.escape(domain, quote=True)
    enctype = ' enctype="multipart/form-data"' if any(f["type"] == "file" for f in form["fields"]) else ""
    return f"""<section class="crm-form" aria-labelledby="crm-title-{form['id']}" data-crm-form="{form['id']}">
<h2 id="crm-title-{form['id']}">{html.escape(form['title'])}</h2>
<form method="post" action="/crm/{d}/{form['id']}"{enctype}>
{rows}
<div hidden aria-hidden="true"><label>Não preencha este campo <input name="website" tabindex="-1" autocomplete="off"></label></div>
<input type="hidden" name="t" value="{token}">
<p><label><input type="checkbox" name="consent" value="on" required> {consent}</label></p>
<p><button type="submit">Enviar</button></p>
</form>
</section>
"""


def flag_enabled(name: str, default: bool = True) -> bool:
    value = os.environ.get(name, "").strip().lower()
    if value in ("1", "true", "yes", "on"):
        return True
    if value in ("0", "false", "no", "off"):
        return False
    return default


def inject(domain: str, data: dict, pages: dict[str, str], now: int | None = None) -> dict[str, str]:
    """Adds each published form to its page when the CRM is enabled. Pages without ``</main>`` are left alone."""
    if not flag_enabled("CRM_ENABLED"):
        return pages
    state = (data.get("site", {}) or {}).get("crm")
    key = signing_key()
    if not state or not state.get("enabled") or key is None:
        return pages
    out = dict(pages)
    for form in state.get("forms", []):
        if not form.get("published"):
            continue
        page = form.get("page") or "index.html"
        content = out.get(page)
        if content is None or "</main>" not in content:
            continue
        out[page] = content.replace("</main>", render_form(domain, form, key, now) + "</main>", 1)
    return out
