"""Lead form rendered into a site (openspec: add-growth-features, group 1: 1.2 and form settings).

The owner's configuration lives in ``site.form`` of the site data. ``render_site`` calls ``inject``
so the next render includes the form on the home page when it is enabled and omits it when disabled.

Spam protection in the page:
- a honeypot field (``website``) that people do not see and must leave empty;
- a signed time token (``t``): HMAC over the domain and the render time. The edge checks the signature,
  which proves the page was served by the platform, and that at least MIN_AGE_SECONDS passed since the
  render. The token has no upper age limit: a static page can stay published for days.

The signing key is derived from DEPLOY_SECRET with a label, so the raw secret is never used directly.
Without DEPLOY_SECRET the form is not rendered at all.
"""

from __future__ import annotations

import hashlib
import hmac
import html
import os
import re
import time

SUPPORTED_FIELDS = ("name", "email", "phone", "message")
LABELS = {"name": "Nome", "email": "E-mail", "phone": "Telefone", "message": "Mensagem"}
TYPES = {"name": "text", "email": "email", "phone": "tel", "message": "textarea"}
MIN_RETENTION_DAYS = 30
MAX_RETENTION_DAYS = 3650
MIN_AGE_SECONDS = 2
TOKEN_LABEL = b"form-token-v1"
EMAIL_RE = re.compile(r"^[^@\s<>\"']{1,64}@[A-Za-z0-9.-]{1,253}\.[A-Za-z]{2,24}$")


def signing_key() -> bytes | None:
    secret = os.environ.get("DEPLOY_SECRET", "")
    if not secret:
        return None
    return hmac.new(secret.encode("utf-8"), TOKEN_LABEL, hashlib.sha256).digest()


def make_token(domain: str, now: int, key: bytes) -> str:
    message = f"{domain}|{now}".encode("utf-8")
    return f"{now}.{hmac.new(key, message, hashlib.sha256).hexdigest()}"


def normalize(form: dict) -> dict:
    """Validates the owner's settings. Returns the cleaned settings or raises ValueError with reasons."""
    errors: list[str] = []
    fields = form.get("fields", list(SUPPORTED_FIELDS))
    if not isinstance(fields, list) or not fields or any(f not in SUPPORTED_FIELDS for f in fields):
        errors.append("fields: use only name, email, phone and message")
        fields = []
    fields = list(dict.fromkeys(fields))
    required = form.get("required", ["name", "email", "message"])
    if not isinstance(required, list) or any(f not in fields for f in required):
        errors.append("required: each required field must be in fields")
        required = []
    consent = str(form.get("consent_text", "") or "").strip()
    if not consent or len(consent) > 500:
        errors.append("consent_text: required, up to 500 characters")
    notify = str(form.get("notify_email", "") or "").strip()
    if not EMAIL_RE.match(notify) or len(notify) > 254:
        errors.append("notify_email: a valid e-mail address is required")
    retention = form.get("retention_days", 365)
    if not isinstance(retention, int) or isinstance(retention, bool) or not (
            MIN_RETENTION_DAYS <= retention <= MAX_RETENTION_DAYS):
        errors.append(f"retention_days: between {MIN_RETENTION_DAYS} and {MAX_RETENTION_DAYS}")
    if errors:
        raise ValueError("; ".join(errors))
    return {
        "enabled": bool(form.get("enabled", False)),
        "fields": fields,
        "required": required,
        "consent_text": consent,
        "consent_version": str(form.get("consent_version", "") or "v1")[:32],
        "notify_email": notify,
        "retention_days": retention,
    }


def render_form(domain: str, form: dict, key: bytes | None, now: int | None = None) -> str:
    if not form or not form.get("enabled") or key is None:
        return ""
    settings = normalize(form)
    token = make_token(domain, int(now if now is not None else time.time()), key)
    rows = []
    for field in settings["fields"]:
        required = field in settings["required"]
        name = field
        label = html.escape(LABELS[field])
        req_attr = " required" if required else ""
        star = " <span aria-hidden=\"true\">*</span>" if required else ""
        if TYPES[field] == "textarea":
            control = f'<textarea id="lead-{name}" name="{name}" rows="4" maxlength="2000"{req_attr}></textarea>'
        else:
            control = (f'<input id="lead-{name}" name="{name}" type="{TYPES[field]}" maxlength="254"'
                       f'{req_attr} autocomplete="{ "email" if field == "email" else "off" }">')
        rows.append(f'<p><label for="lead-{name}">{label}{star}</label><br>{control}</p>')
    rows_html = "\n".join(rows)
    consent = html.escape(settings["consent_text"])
    return f"""<section class="lead-form" aria-labelledby="lead-title">
<h2 id="lead-title">Fale conosco</h2>
<form method="post" action="/forms/{html.escape(domain, quote=True)}">
{rows_html}
<div hidden aria-hidden="true"><label>Não preencha este campo <input name="website" tabindex="-1" autocomplete="off"></label></div>
<input type="hidden" name="t" value="{token}">
<p><label><input type="checkbox" name="consent" value="on" required> {consent}</label></p>
<p><button type="submit">Enviar</button></p>
</form>
</section>
"""


def flag_enabled(name: str, default: bool = True) -> bool:
    """Same rules as the edge (api::env_flag): on/off, true/false, yes/no, 1/0."""
    value = os.environ.get(name, "").strip().lower()
    if value in ("1", "true", "yes", "on"):
        return True
    if value in ("0", "false", "no", "off"):
        return False
    return default


def inject(domain: str, data: dict, pages: dict[str, str], now: int | None = None) -> dict[str, str]:
    """Adds the form to the home page when the owner enabled it. Other pages are untouched."""
    if not flag_enabled("LEAD_FORMS_ENABLED"):  # rollback switch, openspec: add-growth-features 4.3
        return pages
    form = (data.get("site", {}) or {}).get("form")
    key = signing_key()
    block = render_form(domain, form or {}, key, now) if form else ""
    if not block or "index.html" not in pages or "</main>" not in pages["index.html"]:
        return pages
    out = dict(pages)
    out["index.html"] = pages["index.html"].replace("</main>", block + "</main>", 1)
    return out
