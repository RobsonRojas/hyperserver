"""AI site customizer (agent).

Applies natural-language customization commands as direct, scoped edits to an
instantiated site's code and embedded data, then re-renders the affected pages
so the delivered static output reflects the change.

The agent has read/write access to the site's files. It prefers structured
edits to the embedded data (configuration fields, individual catalog items) and
allows free-form edits to markup, styles and scripts for requests beyond the
data model. After each change it validates the embedded data and rolls back on
failure, then reports the files it modified.

Instructions the deterministic interpreter cannot understand are resolved by
``llm_adapter`` (an LLM with a closed tool catalog, see
ESPECIFICACAO_LLM_CUSTOMIZADOR.md) and executed through the same mutation
pipeline; when the LLM is disabled, unconfigured or unavailable the agent
behaves exactly as before.

See openspec/changes/add-site-templates-ai-agent (capability: ai-site-customizer).
"""

from __future__ import annotations

import copy
import json
from html import escape as html_escape
import os
import re
import shutil
import sys
import uuid
from pathlib import Path

import jsonschema

ENGINE_DIR = os.path.dirname(os.path.abspath(__file__))
if ENGINE_DIR not in sys.path:
    sys.path.insert(0, ENGINE_DIR)

import release_store  # noqa: E402
import site_render  # noqa: E402
import esign_button  # noqa: E402
import site_fields  # noqa: E402
import site_locate  # noqa: E402
import llm_adapter  # noqa: E402
import site_upload_validator  # noqa: E402


class CustomizationError(Exception):
    """Raised when an instruction or edit cannot be applied.

    ``code`` is machine readable: ``not_understood`` (the interpreter could not map the instruction to an
    edit), ``llm_unavailable`` (not understood and the LLM could not help: off, no key, over budget or down)
    or ``invalid`` (anything else).
    """

    code = "invalid"
    reason = ""   # for llm_unavailable: why the AI could not help (llm_adapter.LLMUnavailable.reason); fixed values only


def not_understood(message: str, specific: bool = False) -> "CustomizationError":
    """An instruction the agent could not apply for lack of a clear target: 422 with code ``not_understood`` (quota not consumed).

    ``specific`` marks a message that says exactly what to fix (e.g. the text occurs 4 times): it is kept when the AI, consulted
    afterwards, answers only "nothing to do", instead of being replaced by the generic "not found" wording."""
    err = CustomizationError(message)
    err.code = "not_understood"
    err.specific = specific
    return err


# Fixed wording (openspec: ai-locate-text-in-large-files): the model's own explanation can quote the owner's page, so it is not repeated.
NOT_FOUND_HINT = "não encontrei no site o trecho que você descreveu. Cite o texto exato entre aspas, por exemplo: troque “texto atual” por “texto novo”"


# Shape the embedded site data must conform to after every edit.
DATA_SCHEMA = {
    "type": "object",
    "required": ["site"],
    "properties": {
        "site": {
            "type": "object",
            "required": ["title", "header", "menu"],
            "properties": {
                "title": {"type": "string"},
                "header": {
                    "type": "object",
                    "required": ["content", "color"],
                    "properties": {
                        "content": {"type": "string"},
                        "color": {"type": "string"},
                    },
                },
                "menu": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "required": ["label", "href"],
                        "properties": {
                            "label": {"type": "string"},
                            "href": {"type": "string"},
                        },
                    },
                },
                "texts": {"type": "object"},
            },
        },
        "items": {
            "type": "array",
            "items": {
                "type": "object",
                "required": ["id"],
                "properties": {"id": {"type": "string"}},
            },
        },
    },
}

HEX_RE = re.compile(r"#(?:[0-9a-fA-F]{6}|[0-9a-fA-F]{3})\b")
ITEM_REF_RE = re.compile(
    r"(?:im[oó]vel|imovel|item|apartamento|casa|cobertura)\s+([\w\-]+)",
    re.IGNORECASE,
)
ITEM_FIELD_KEYWORDS = [
    ("preço", "price"),
    ("preco", "price"),
    ("price", "price"),
    ("endereço", "address"),
    ("endereco", "address"),
    ("address", "address"),
    ("descrição", "description"),
    ("descricao", "description"),
    ("description", "description"),
    ("título", "title"),
    ("titulo", "title"),
    ("title", "title"),
    ("imagem", "image"),
    ("image", "image"),
]


# --------------------------------------------------------------------------- #
# Validation and rollback
# --------------------------------------------------------------------------- #
def validate_data(data: dict) -> None:
    """Validate the embedded site data, raising ``CustomizationError`` on error."""
    try:
        jsonschema.validate(instance=data, schema=DATA_SCHEMA)
    except jsonschema.exceptions.ValidationError as exc:  # pragma: no cover - message
        raise CustomizationError(f"invalid site data: {exc.message}") from exc


def _snapshot(site_dir: str) -> dict[str, bytes]:
    snapshot: dict[str, bytes] = {}
    for root, _dirs, files in os.walk(site_dir):
        for name in files:
            path = os.path.join(root, name)
            with open(path, "rb") as fh:
                snapshot[os.path.relpath(path, site_dir)] = fh.read()
    return snapshot


def _restore(site_dir: str, snapshot: dict[str, bytes]) -> None:
    for root, _dirs, files in os.walk(site_dir, topdown=False):
        for name in files:
            path = os.path.join(root, name)
            rel = os.path.relpath(path, site_dir)
            if rel not in snapshot:
                os.remove(path)
    for rel, content in snapshot.items():
        path = os.path.join(site_dir, rel)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "wb") as fh:
            fh.write(content)


# --------------------------------------------------------------------------- #
# Structured edits (data-aware)
# --------------------------------------------------------------------------- #
def normalize_color(value: str) -> str:
    value = (value or "").strip()
    if value.lower() in site_render.NAMED_COLORS:
        return site_render.NAMED_COLORS[value.lower()]
    if not value.startswith("#"):
        value = "#" + value
    if not re.fullmatch(r"#(?:[0-9a-fA-F]{6}|[0-9a-fA-F]{3})", value):
        raise CustomizationError(f"invalid color: {value!r}")
    return value.lower()


def _apply_structured(site_dir: str, mutation, summary: str) -> dict:
    data = site_render.read_site_data(site_dir)
    meta = site_render.read_site_meta(site_dir)
    if not meta.get("template"):
        raise CustomizationError("site has no template metadata to re-render from")

    updated = copy.deepcopy(data)
    mutation(updated)
    validate_data(updated)

    snapshot = _snapshot(site_dir)
    try:
        written = site_render.rerender(
            site_dir, meta["template"], meta["domain"], updated, only_changed=True
        )
    except Exception:
        _restore(site_dir, snapshot)
        raise

    return {"files": written, "summary": summary}


def change_header_color(site_dir: str, color: str) -> dict:
    normalized = normalize_color(color)

    def mut(data):
        data["site"]["header"]["color"] = normalized

    return _apply_structured(site_dir, mut, f"cor do cabeçalho alterada para {normalized}")


def change_header_text(site_dir: str, text: str) -> dict:
    def mut(data):
        data["site"]["header"]["content"] = text

    return _apply_structured(site_dir, mut, "texto do cabeçalho atualizado")


def change_text(site_dir: str, key: str, value: str) -> dict:
    def mut(data):
        data["site"].setdefault("texts", {})[key] = value

    return _apply_structured(site_dir, mut, f"texto '{key}' atualizado")


def update_item(site_dir: str, item_id: str, fields: dict) -> dict:
    def mut(data):
        for item in data.get("items", []) or []:
            if item.get("id") == item_id:
                item.update(fields)
                return
        raise CustomizationError(f"item not found: {item_id}")

    return _apply_structured(site_dir, mut, f"dados do item {item_id} atualizados")


def set_item_field(site_dir: str, item_id: str, field: str, value: str) -> dict:
    return update_item(site_dir, item_id, {field: value})


def _sanitize_href(href: str) -> str:
    href = (href or "").strip()
    if href.startswith("/") and not href.startswith("//"):
        return href
    if re.match(r"^https?://", href, re.IGNORECASE):
        return href
    raise CustomizationError(f"invalid menu href: {href!r}")


def add_menu_entry(site_dir: str, label: str, href: str) -> dict:
    label = (label or "").strip()
    if not label:
        raise CustomizationError("menu entry label is empty")
    safe_href = _sanitize_href(href)

    def mut(data):
        data["site"].setdefault("menu", []).append({"label": label, "href": safe_href})

    return _apply_structured(site_dir, mut, f"entrada '{label}' adicionada ao menu")


def remove_menu_entry(site_dir: str, href: str) -> dict:
    def mut(data):
        menu = data["site"].get("menu") or []
        kept = [entry for entry in menu if entry.get("href") != href]
        if len(kept) == len(menu):
            raise CustomizationError(f"menu entry not found: {href!r}")
        data["site"]["menu"] = kept

    return _apply_structured(site_dir, mut, f"entrada do menu {href} removida")


# --------------------------------------------------------------------------- #
# Free-form edits (beyond the data model)
# --------------------------------------------------------------------------- #
def edit_file(site_dir: str, relpath: str, content: str) -> dict:
    """Overwrite a site file directly (free-form customization)."""
    path = _safe_path(site_dir, relpath)
    if not os.path.isfile(path):
        raise CustomizationError(f"file not found: {relpath}")
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(content)
    return {"files": [relpath], "summary": f"arquivo {relpath} editado"}


def _safe_path(site_dir: str, relpath: str) -> str:
    """Resolve relpath inside site_dir, rejecting traversal out of the site."""
    root = os.path.realpath(site_dir)
    path = os.path.realpath(os.path.join(root, relpath.lstrip("/")))
    if path != root and not path.startswith(root + os.sep):
        raise CustomizationError(f"path escapes site directory: {relpath!r}")
    return path


def replace_in_file(site_dir: str, relpath: str, old: str, new: str, count: int = 1) -> dict:
    """Apply a targeted replacement inside a site file, preserving the rest."""
    path = _safe_path(site_dir, relpath)
    if not os.path.isfile(path):
        raise CustomizationError(f"file not found: {relpath}")
    with open(path, encoding="utf-8") as fh:
        text = fh.read()
    if old not in text:
        raise CustomizationError(f"text not found in {relpath}: {old!r}")
    updated = text.replace(old, new, count)
    validate_freeform(site_dir, relpath, updated)
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(updated)
    return {"files": [relpath], "summary": f"trecho alterado em {relpath}"}


def validate_freeform(site_dir: str, relpath: str, updated_text: str) -> None:
    """Keep the embedded data valid when a free-form edit touches a page."""
    if not relpath.endswith(".html"):
        return
    if site_render.DATA_START in updated_text:
        try:
            site_render.extract_data(updated_text)
        except ValueError as exc:
            raise CustomizationError(f"free-form edit broke embedded data: {exc}") from exc


# --------------------------------------------------------------------------- #
# Uploaded static site customization
# --------------------------------------------------------------------------- #
ALLOWED_STATIC_EXTENSIONS = {".html", ".css", ".js"}


def is_uploaded_static_site(site_dir: str) -> bool:
    """Uploaded sites are raw static files with no template metadata."""
    index_path = os.path.join(site_dir, "index.html")
    if not os.path.isfile(index_path):
        return False
    try:
        with open(index_path, encoding="utf-8") as fh:
            html = fh.read()
    except (UnicodeDecodeError, OSError):
        return False
    meta = site_render.META_RE.findall(html)
    template = dict(meta).get("template")
    return not template


def _static_allowed_files(site_dir: str) -> dict[str, str]:
    files: dict[str, str] = {}
    root = os.path.realpath(site_dir)
    for dirpath, _dirs, names in os.walk(root):
        for name in names:
            ext = os.path.splitext(name)[1].lower()
            if ext not in ALLOWED_STATIC_EXTENSIONS:
                continue
            path = os.path.join(dirpath, name)
            rel = os.path.relpath(path, root).replace(os.sep, "/")
            path_obj = Path(path)
            try:
                if path_obj.is_symlink():
                    continue
                files[rel] = path_obj.read_text(encoding="utf-8")
            except (UnicodeDecodeError, OSError):
                continue
    return files


class wiring_deferred:
    """The agent loop writes one edit at a time, and a half-done wiring is broken by definition: inside this block the check waits, and
    the loop asks for it once, on the final state (before the preview and again when the preview is confirmed)."""

    def __enter__(self):
        import esign_wiring
        esign_wiring.state["deferred"] += 1

    def __exit__(self, *exc):
        import esign_wiring
        esign_wiring.state["deferred"] -= 1
        return False


def wiring_problems(before: dict[str, str], after: dict[str, str], only_new: bool = True) -> list[str]:
    """What the edit from ``before`` to ``after`` broke in the page's document wiring (openspec: ai-edit-reaches-desmultado-quality).
    Only new problems count: a page that was already wrong is not a reason to refuse an unrelated change. [] when the check is off."""
    import esign_wiring
    templates = esign_wiring.state["templates"]
    if templates is None:
        return []
    final = esign_wiring.verify({**before, **after}, templates)
    if final["ok"]:
        return []
    return esign_wiring.new_problems(esign_wiring.verify(before, templates), final) if only_new else final["problems"]


def wiring_refusal(problems: list[str]) -> str:
    return "a ligação do documento com a página não fecha: " + "; ".join(problems[:6])


def _check_esign_wiring(snapshot: dict[str, str], candidates: dict[str, str]) -> None:
    """Refuse a single write that leaves the wiring broken; the message says nothing was changed."""
    import esign_wiring
    if esign_wiring.state["deferred"]:
        return
    broke = wiring_problems(snapshot, candidates)
    if broke:
        raise not_understood(wiring_refusal(broke) + " (nada foi alterado)", specific=True)


def _publish_static_files(site_dir: str, files: dict[str, str]) -> dict:
    """Validate the full static file set, stage it, swap it in and publish a release.

    The live directory is never edited in place: every file (including files the agent does not
    manage, such as images) is copied to staging, only the changed pages are rewritten there, and
    the whole directory is swapped in one rename. A validation or write failure leaves the previous
    files live. When releases are enabled the same staged directory becomes the new release.
    """
    snapshot = _static_allowed_files(site_dir)
    candidate_paths = {rel: content for rel, content in files.items()}

    valid, err, _sanitized = site_upload_validator.validate_upload_package(
        [{"path": rel, "content": content} for rel, content in candidate_paths.items()]
    )
    if not valid:
        raise CustomizationError(f"uploaded site validation failed: {err}")

    _check_esign_wiring(snapshot, candidate_paths)

    root = os.path.realpath(site_dir)
    changed: list[str] = []
    for rel, content in candidate_paths.items():
        if snapshot.get(rel) == content:
            continue
        ext = os.path.splitext(rel)[1].lower()
        if ext not in ALLOWED_STATIC_EXTENSIONS:
            raise CustomizationError(f"unsupported static file: {rel!r}")
        _safe_path(root, rel)  # reject traversal before creating any staging directory
        changed.append(rel)
    changed.sort()

    if not changed:
        return {"files": [], "summary": "nenhum conteúdo alterado"}

    output_root = os.path.dirname(os.path.abspath(site_dir))
    scratch = os.path.join(output_root, ".staging")
    os.makedirs(scratch, exist_ok=True)
    staging = os.path.join(scratch, f"{os.path.basename(root)}-agent-{uuid.uuid4().hex}")
    try:
        shutil.copytree(root, staging)  # preserves files the agent does not manage
        for rel in changed:
            path = _safe_path(staging, rel)
            os.makedirs(os.path.dirname(path), exist_ok=True)
            tmp_path = path + ".agent-tmp"
            with open(tmp_path, "w", encoding="utf-8", newline="") as fh:
                fh.write(candidate_paths[rel])
            os.replace(tmp_path, path)
        result = site_render.publish_static_dir(root, staging, release_store.fence_from_env(), quiet=True)
    except Exception:
        shutil.rmtree(staging, ignore_errors=True)
        raise

    result.update({
        "files": changed,
        "summary": "arquivos estáticos atualizados",
    })
    return result


# Code the AI writes may use what the page already has; it must not pull in code or pages from elsewhere.
_INSERT_FORBIDDEN_RE = re.compile(
    r"<script\b[^>]*\bsrc\s*=|<iframe\b|<object\b|<embed\b|<link\b[^>]*\bhref\s*=\s*['\"]?(?:https?:)?//|@import\s+(?:url\()?['\"]?(?:https?:)?//|\bimport\s*\(\s*['\"]\s*(?:https?:)?//",
    re.I,
)


def _sync_esign_block(site_dir: str, files: dict[str, str], pages: list[str]) -> dict[str, str]:
    """After an edit, the platform's signature block is written again for the edited pages that have an active one: the block
    leaves out its own button when the owner's page marks a button with data-esign-trigger, and brings it back when not.
    A page with no active block is left alone."""
    out = dict(files)
    domain = os.path.basename(os.path.abspath(site_dir))
    for rel in pages:
        content = out.get(rel)
        if not content or not rel.lower().endswith(".html"):
            continue
        block = esign_button._BLOCK_RE.search(content)
        if not block:
            continue
        opening = block.group(0).split(">", 1)[0]
        available = "data-esign-unavailable" not in opening
        # A page of a site with a provider but no fixed document carries a hidden block that says it is ready: it stays as it is, and
        # still gets the script for the wiring it declares.
        if not available and "data-esign-page-ready" not in opening:
            continue
        redone = esign_button.inject_static(domain, {"pages": [rel], "available": available, "provider_ready": True}, {rel: content})
        for name, value in redone.items():
            if name != esign_button.SCRIPT or name not in out:
                out[name] = value
    return out


_SELECTOR_ID_RE = re.compile(r"^#[A-Za-z][\w-]*$")
_SELECTOR_NAME_RE = re.compile(r"""^\[name=["']?([\w-]+)["']?\]$""")
_TAG_RE = re.compile(r"<(button|a)\b([^>]*)>(.*?)</\1\s*>", re.S | re.I)


def _prefill_selectors(value: str, visible: str, label: str) -> str:
    """A list of simple selectors (``#id`` or ``[name=x]``), each of which must exist on the page outside the platform's block."""
    parts = [p.strip() for p in (value or "").split(",") if p.strip()]
    if not parts:
        return ""
    if len(parts) > 6:
        raise not_understood(f"indique no máximo 6 campos para {label}", specific=True)
    for part in parts:
        by_id = _SELECTOR_ID_RE.match(part)
        by_name = _SELECTOR_NAME_RE.match(part)
        if not by_id and not by_name:
            raise not_understood(f"não consegui usar “{part[:40]}” como campo de {label}; use o id do campo", specific=True)
        found = (re.search(rf"""\bid\s*=\s*["']{re.escape(part[1:])}["']""", visible) if by_id
                 else re.search(rf"""\bname\s*=\s*["']{re.escape(by_name.group(1))}["']""", visible))
        if not found:
            raise not_understood(f"não achei na página o campo {part[:40]} para {label}", specific=True)
    return ", ".join(parts)


def set_esign_prefill(site_dir: str, relpath: str, button: str, name_from: str = "", email_from: str = "") -> dict:
    """Make the owner's button open the signature form and tell it which page fields hold the signer's name and e-mail."""
    relpath = relpath.replace("\\", "/").lstrip("/")
    files = _static_allowed_files(site_dir)
    if relpath not in files or not relpath.lower().endswith(".html"):
        raise CustomizationError(f"file not found: {relpath}")
    text = files[relpath]
    block = esign_button._BLOCK_RE.search(text)
    if not block or "data-esign-unavailable" in block.group(0).split(">", 1)[0]:
        raise not_understood("a assinatura de documentos ainda não está ativa nesta página; ative-a nas configurações do site", specific=True)
    if not (name_from or email_from):
        raise not_understood("diga de quais campos da página vêm o nome e o e-mail", specific=True)

    visible = text[:block.start()] + text[block.end():]
    name_value = _prefill_selectors(name_from, visible, "o nome")
    email_value = _prefill_selectors(email_from, visible, "o e-mail")

    want = (button or "").strip()
    if not want:
        raise not_understood("diga qual botão da página deve abrir a assinatura", specific=True)
    wanted_id = want[1:] if want.startswith("#") else ""
    wanted_text = site_locate.normalize(re.sub(r"\s+", " ", want)).strip()
    matches = []
    for m in _TAG_RE.finditer(text):
        if block.start() <= m.start() < block.end():
            continue
        attrs = m.group(2)
        ident = re.search(r"""\bid\s*=\s*["']([^"']*)["']""", attrs)
        shown = site_locate.normalize(re.sub(r"\s+", " ", re.sub(r"<[^>]*>", "", m.group(3)))).strip()
        if (wanted_id and ident and ident.group(1) == wanted_id) or (not wanted_id and shown and wanted_text in shown):
            matches.append(m)
    if not matches:
        raise not_understood(f"não achei na página o botão “{want[:40]}”", specific=True)
    if len(matches) > 1:
        raise not_understood(f"há {len(matches)} botões que combinam com “{want[:40]}”; use o id do botão", specific=True)

    m = matches[0]
    attrs = re.sub(r"""\s+data-esign-(?:name|email)-from\s*=\s*(?:"[^"]*"|'[^']*')""", "", m.group(2))
    attrs = attrs.rstrip()
    if "data-esign-trigger" not in attrs:
        attrs += " data-esign-trigger"
    if name_value:
        attrs += f' data-esign-name-from="{html_escape(name_value)}"'
    if email_value:
        attrs += f' data-esign-email-from="{html_escape(email_value)}"'
    opening_end = m.start(3) - 1
    new_text = text[:m.start(2)] + attrs + text[opening_end:]
    candidates = _sync_esign_block(site_dir, {**files, relpath: new_text}, [relpath])
    result = _publish_static_files(site_dir, candidates)
    result["summary"] = f"botão de assinatura ligado aos campos da página em {relpath}"
    return result


def _wire_edit(site_dir: str, relpath: str, change, summary: str) -> dict:
    """Loads a page of an uploaded site, applies one wiring edit (``change(text) -> text``) and publishes it like any other edit."""
    import site_wiring
    relpath = relpath.replace("\\", "/").lstrip("/")
    files = _static_allowed_files(site_dir)
    if relpath not in files or not relpath.lower().endswith(".html"):
        raise CustomizationError(f"file not found: {relpath}")
    text = files[relpath]
    block = esign_button._BLOCK_RE.search(text)
    if not block or ("data-esign-unavailable" in block.group(0).split(">", 1)[0] and "data-esign-page-ready" not in block.group(0).split(">", 1)[0]):
        raise not_understood("a assinatura de documentos ainda não está ativa nesta página; ative-a nas configurações do site", specific=True)
    try:
        new_text = change(text)
    except site_wiring.Refused as exc:
        raise not_understood(str(exc), specific=True) from exc
    result = _publish_static_files(site_dir, _sync_esign_block(site_dir, {**files, relpath: new_text}, [relpath]))
    result["summary"] = summary
    return result


def _site_templates():
    import esign_wiring
    return esign_wiring.state["templates"]


def set_esign_binding(site_dir: str, relpath: str, template_id: str, key: str, field: str = "", fixed_value: str = "", upper: bool = False, when: str = "") -> dict:
    import site_wiring
    return _wire_edit(site_dir, relpath, lambda t: site_wiring.set_binding(t, _site_templates(), template_id, key, field, fixed_value, upper, when),
                      f"marcador {key} ligado ao " + (f"campo {field}" if field else "texto fixo") + f" em {relpath}")


def set_esign_attachment(site_dir: str, relpath: str, field: str, name: str, when: str = "") -> dict:
    import site_wiring
    return _wire_edit(site_dir, relpath, lambda t: site_wiring.set_attachment(t, field, name, when), f"campo {field} ligado ao anexo {name} em {relpath}")


def set_esign_send(site_dir: str, relpath: str, template_id: str, button: str, name_from: str, email_from: str, mode_from: str = "",
                   consent: str = "", message: str = "") -> dict:
    import site_wiring
    return _wire_edit(site_dir, relpath, lambda t: site_wiring.set_send(t, _site_templates(), template_id, button, name_from, email_from, mode_from, consent, message),
                      f"botão {button} passa a enviar o documento em {relpath}")


def set_document_reading(site_dir: str, relpath: str, file_field: str, read_as: str, targets: list) -> dict:
    import site_wiring
    return _wire_edit(site_dir, relpath, lambda t: site_wiring.set_reading(t, file_field, read_as, targets),
                      f"campo {file_field} lê o documento ({read_as}) e preenche {len(targets)} campo(s) em {relpath}")


MAX_PUT_FILE_BYTES = 2 * 1024 * 1024


def put_file(site_dir: str, relpath: str, source: str, esign_ready: bool = False) -> dict:
    """Operator tool: replace one HTML/CSS/JS file of an uploaded site with the content of ``source``, through the same publication path as
    the AI agent (validator, atomic swap, release), so the site's history stays consistent. There is no panel screen to replace a file of a
    published site: sending a site creates a new one.

    With ``esign_ready`` (the site has a signature provider) the platform's signature block is put on an HTML page that has none, or
    brought up to date when it is old, so the page can find its own signature address in it."""
    relpath = relpath.replace("\\", "/").lstrip("/")
    if os.path.splitext(relpath)[1].lower() not in ALLOWED_STATIC_EXTENSIONS:
        raise CustomizationError(f"unsupported static file: {relpath!r}")
    _refuse_platform_file(relpath)
    try:
        if os.path.getsize(source) > MAX_PUT_FILE_BYTES:
            raise CustomizationError(f"the file is larger than {MAX_PUT_FILE_BYTES} bytes")
        with open(source, encoding="utf-8") as fh:
            content = fh.read()
    except (OSError, UnicodeDecodeError) as exc:
        raise CustomizationError(f"could not read the file to publish: {exc.__class__.__name__}") from exc
    files = _static_allowed_files(site_dir)
    candidates = {**files, relpath: content}
    if esign_ready and relpath.lower().endswith(".html"):
        domain = os.path.basename(os.path.realpath(site_dir))
        candidates.update(esign_button.inject_static(domain, {"pages": [relpath], "available": False, "provider_ready": True}, {relpath: content}))
    result = _publish_static_files(site_dir, candidates)
    result["summary"] = f"{relpath} substituído ({len(content)} caracteres)"
    return result


def insert_max_chars() -> int:
    try:
        return max(200, int(os.environ.get("LLM_INSERT_MAX_CHARS", "6000")))
    except ValueError:
        return 6000


def insert_in_uploaded_file(site_dir: str, relpath: str, anchor: str, position: str, content: str) -> dict:
    """Add HTML/CSS/JS before or after a text that exists once in an uploaded file, then validate and publish."""
    relpath = relpath.replace("\\", "/").lstrip("/")
    _refuse_platform_file(relpath)
    if os.path.splitext(relpath)[1].lower() not in ALLOWED_STATIC_EXTENSIONS:
        raise CustomizationError(f"unsupported static file: {relpath!r}")
    if position not in ("before", "after"):
        raise CustomizationError("position must be before or after")
    if not content or not content.strip():
        raise CustomizationError("nothing to insert")
    if len(content) > insert_max_chars():
        raise not_understood(f"o trecho a inserir passa do limite de {insert_max_chars()} caracteres; peça uma mudança menor", specific=True)
    if _INSERT_FORBIDDEN_RE.search(content):
        raise not_understood("a IA não insere scripts, quadros ou estilos de outros endereços; peça algo que use só o que a página já tem", specific=True)
    files = _static_allowed_files(site_dir)
    if relpath not in files:
        raise CustomizationError(f"file not found: {relpath}")
    text = files[relpath]
    if not anchor or anchor not in text:
        raise not_understood(NOT_FOUND_HINT)
    occurrences = text.count(anchor)
    if occurrences > 1:
        raise not_understood(f"o ponto de referência aparece {occurrences} vezes em {relpath}; indique um trecho mais específico", specific=True)
    start = text.find(anchor)
    end = start + len(anchor)
    point = start if position == "before" else end
    for block in esign_button._BLOCK_RE.finditer(text):
        if block.start() <= start < block.end() or block.start() < end <= block.end() or block.start() < point < block.end():
            raise not_understood("esse ponto faz parte do botão de assinatura, que a plataforma gerencia", specific=True)
    updated = text[:point] + content + text[point:]
    result = _publish_static_files(site_dir, _sync_esign_block(site_dir, {**files, relpath: updated}, [relpath]))
    shown = content.strip()
    result["summary"] = f"inserido em {relpath} ({len(content)} caracteres, {position} de “{anchor.strip()[:40]}”)"
    result["inserted"] = {"file": relpath, "position": position, "content": shown[:600], "truncated": len(shown) > 600}
    return result


def _refuse_platform_file(relpath: str) -> None:
    if relpath in llm_adapter.PLATFORM_FILES:
        raise not_understood("esse arquivo é da plataforma (a assinatura) e é regravado a cada salvamento; edite a sua página, não ele", specific=True)


def replace_in_uploaded_file(site_dir: str, relpath: str, old: str, new: str, count: int = 1) -> dict:
    """Replace text in one uploaded HTML/CSS/JS file, then validate and publish."""
    relpath = relpath.replace("\\", "/").lstrip("/")
    _refuse_platform_file(relpath)
    if os.path.splitext(relpath)[1].lower() not in ALLOWED_STATIC_EXTENSIONS:
        raise CustomizationError(f"unsupported static file: {relpath!r}")

    files = _static_allowed_files(site_dir)
    if relpath not in files:
        raise CustomizationError(f"file not found: {relpath}")
    text = files[relpath]
    if not old or old not in text:
        raise not_understood(NOT_FOUND_HINT)
    # The e-signature button is the platform's own block: it is rewritten whenever the signature setting changes, and a
    # replacement that straddles its edges (an AI picked a long span) leaves half of it behind on the page.
    start = text.find(old)
    for block in esign_button._BLOCK_RE.finditer(text):
        if start < block.end() and start + len(old) > block.start():
            raise not_understood("esse trecho faz parte do botão de assinatura, que a plataforma gerencia; "
                                 "para mudá-lo use as configurações de assinatura do site", specific=True)
    occurrences = text.count(old)
    if occurrences > 1:
        # Replacing "the first one" on a big page can change the wrong place without anyone noticing.
        raise not_understood(f"esse trecho aparece {occurrences} vezes em {relpath}; inclua mais texto ao redor para indicar qual alterar", specific=True)

    updated = text.replace(old, new, count)
    if updated == text:
        raise CustomizationError("replacement produced no change")

    candidates = _sync_esign_block(site_dir, {**files, relpath: updated}, [relpath])
    result = _publish_static_files(site_dir, candidates)
    result["summary"] = f"trecho alterado em {relpath}"
    return result


STATIC_REPLACE_RE = re.compile(
    r'^\s*(?:substitua|substituir|troque|trocar|mude|mudar|altere|alterar|replace|change)\b[^"“]*["“](.+?)["”]\s*(?:por|para|with|to|->|→)\s*["“](.+?)["”]',
    re.IGNORECASE | re.DOTALL,
)


def _apply_static_deterministic(site_dir: str, text: str) -> dict:
    low = text.lower()
    # Only an explicit "<verb> "old" por "new"" is a literal replacement. Two quoted phrases alone are not: in
    # 'o botão "A" deve substituir o botão "B"' the first one is the NEW text, so guessing would do the opposite.
    pair = STATIC_REPLACE_RE.search(text)
    if pair:
        old, new = pair.group(1), pair.group(2)
        files = _static_allowed_files(site_dir)
        matches = [(rel, content) for rel, content in files.items() if old in content]
        if len(matches) != 1:
            raise not_understood(
                NOT_FOUND_HINT if not matches else "esse texto aparece em mais de um arquivo; indique em qual deles alterar",
                specific=bool(matches),
            )
        return replace_in_uploaded_file(site_dir, matches[0][0], old, new)

    markers = ("substitua ", "troque ", "replace ")
    if any(marker in low for marker in markers):
        raise CustomizationError("use quoted source and destination text for static edits")

    err = CustomizationError(f"instruction not understood: {text!r}")
    err.code = "not_understood"
    raise err


# --------------------------------------------------------------------------- #
# Natural-language entry point
# --------------------------------------------------------------------------- #
def _extract_color(text: str) -> str:
    match = HEX_RE.search(text)
    if match:
        return match.group(0)
    low = text.lower()
    for name in site_render.NAMED_COLORS:
        if re.search(rf"\b{re.escape(name)}\b", low):
            return name
    raise CustomizationError("no color found in instruction")


def _extract_after(text: str, markers: list[str]) -> str | None:
    low = text.lower()
    for marker in markers:
        idx = low.find(marker)
        if idx != -1:
            value = text[idx + len(marker):].strip().strip("\"'").strip()
            if value:
                return value
    return None


def _apply_deterministic(site_dir: str, text: str) -> dict:
    """Original regex/keyword interpreter (unchanged behavior)."""
    low = text.lower()
    mentions_header = any(k in low for k in ("cabeçalho", "cabecalho", "header"))

    if mentions_header and ("cor" in low or "color" in low):
        return change_header_color(site_dir, _extract_color(text))

    if mentions_header and any(k in low for k in ("texto", "text", "título", "titulo")):
        value = _extract_after(text, [" para ", " to ", ":"])
        if value:
            return change_header_text(site_dir, value)

    ref = ITEM_REF_RE.search(text)
    if ref:
        item_id = ref.group(1)
        field = next((name for kw, name in ITEM_FIELD_KEYWORDS if kw in low), None)
        value = _extract_after(text, [" para ", " to "])
        if field and value:
            return set_item_field(site_dir, item_id, field, value)
        raise CustomizationError(
            f"could not determine field/value for item {item_id!r}"
        )

    err = CustomizationError(f"instruction not understood: {text!r}")
    err.code = "not_understood"
    raise err


# --------------------------------------------------------------------------- #
# LLM-backed interpretation (closed tool catalog; see llm_adapter.py)
# --------------------------------------------------------------------------- #
WIRING_TOOLS = ("set_esign_binding", "set_esign_attachment", "set_esign_send", "set_document_reading")


def _execute_tool(site_dir: str, tool: str, args: dict) -> dict:
    """Execute a validated tool call through the existing mutation pipeline.

    Arguments coming from the LLM receive exactly the same validation as
    user-provided arguments (normalize_color, item existence, literal-match
    replacement, href sanitizing, path confinement).
    """
    if tool == "change_header_color":
        return change_header_color(site_dir, args["color"])
    if tool == "change_header_text":
        return change_header_text(site_dir, args["text"])
    if tool == "set_text":
        return change_text(site_dir, args["key"], args["value"])
    if tool == "update_item":
        return update_item(site_dir, args["item_id"], args["fields"])
    if tool == "add_menu_entry":
        return add_menu_entry(site_dir, args["label"], args["href"])
    if tool == "remove_menu_entry":
        return remove_menu_entry(site_dir, args["href"])
    if tool == "replace_in_file":
        if is_uploaded_static_site(site_dir):
            return replace_in_uploaded_file(site_dir, args["relpath"], args["old"], args["new"])
        return replace_in_file(site_dir, args["relpath"], args["old"], args["new"])
    if tool in WIRING_TOOLS:
        if not is_uploaded_static_site(site_dir):
            raise CustomizationError(f"{tool} is only available for uploaded sites")
        if tool == "set_esign_binding":
            return set_esign_binding(site_dir, args["relpath"], args["template_id"], args["key"], args.get("field", ""), args.get("fixed_value", ""),
                                     bool(args.get("upper", False)), args.get("when", ""))
        if tool == "set_esign_attachment":
            return set_esign_attachment(site_dir, args["relpath"], args["field"], args["name"], args.get("when", ""))
        if tool == "set_esign_send":
            return set_esign_send(site_dir, args["relpath"], args["template_id"], args["button"], args["name_from"], args["email_from"],
                                  args.get("mode_from", ""), args.get("consent", ""), args.get("message", ""))
        return set_document_reading(site_dir, args["relpath"], args["file_field"], args["read_as"], args["targets"])
    if tool == "set_esign_prefill":
        if not is_uploaded_static_site(site_dir):
            raise CustomizationError("set_esign_prefill is only available for uploaded sites")
        return set_esign_prefill(site_dir, args["relpath"], args["button"], args.get("name_from", ""), args.get("email_from", ""))
    if tool == "insert_in_file":
        if not is_uploaded_static_site(site_dir):
            raise CustomizationError("insert_in_file is only available for uploaded sites")
        return insert_in_uploaded_file(site_dir, args["relpath"], args["anchor"], args["position"], args["content"])
    if is_uploaded_static_site(site_dir):
        raise CustomizationError("tool not supported for uploaded static sites; use replace_in_file or insert_in_file")
    raise CustomizationError(f"tool not executable by agent: {tool!r}")


_ESIGN_NOT_CONFIGURED = (
    "A assinatura eletrônica ainda não está configurada neste site. "
    "No menu CRM, abra este site na tabela e vá na aba Assinatura. "
    "Lá, escolha o provedor e o ambiente, informe as credenciais, defina a página (ex.: index.html) e clique em Salvar provedor. "
    "Se for usar o botão de assinatura da plataforma, envie também o documento PDF. "
    "Depois de salvar, volte aqui e peça de novo para apontar o WEBHOOK_URL para o endereço de assinatura do site."
)


def _clean_reason(reason: str) -> str:
    """The AI's own explanation, for the owner to read: no markup, one line, short."""
    text = re.sub(r"<[^>]*>", " ", reason or "")
    text = " ".join(text.split()).strip().rstrip(".;: ")
    return text[:240].rstrip() + ("…" if len(text) > 240 else "")


def _friendly_noop_reason(reason: str) -> str:
    """Turn a technical model reason into guidance the site owner can act on."""
    low = (reason or "").lower()
    if "esign" in low and ("invent" in low or "ausente" in low or "não possui" in low or "nao possui" in low
                           or "não está configur" in low or "nao esta configur" in low or "não configurad" in low):
        return _ESIGN_NOT_CONFIGURED
    if "webhook" in low and ("não há chave" in low or "nao ha chave" in low or "não configurad" in low or "nao configurad" in low
                             or "inventário" in low or "inventario" in low):
        return _ESIGN_NOT_CONFIGURED
    return ""


_SWAP_VERBS = re.compile(r"^\s*(?:por favor,?\s*)?(?:substitua|substituir|troque|trocar|mude|mudar|altere|alterar|edite|editar|replace|change)\b", re.I)


def _looks_like_a_text_swap(instruction: str) -> bool:
    return bool(_SWAP_VERBS.match(instruction or "")) and len(instruction) <= 400


_URL_HOST_RE = re.compile(r"(?:https?:)?//([A-Za-z0-9](?:[A-Za-z0-9-]*[A-Za-z0-9])?(?:\.[A-Za-z0-9](?:[A-Za-z0-9-]*[A-Za-z0-9])?)+)(?::\d+)?", re.I)


def _hosts_in(text: str) -> set[str]:
    return {m.group(1).lower() for m in _URL_HOST_RE.finditer(text or "")}


def invented_hosts(new_text: str, instruction: str, site_texts: list[str]) -> list[str]:
    """Hosts in ``new_text`` that the owner never wrote in the request and that no file of the site already uses.

    The AI must not put an address of its own invention in a page's code: the page would send its visitors' data (a power of attorney
    has the CPF and the address) to whoever owns that name. A relative address, the platform's own, one the owner typed in the request
    and one the site already uses are all fine; a subdomain of an allowed host counts as that host."""
    allowed = _hosts_in(instruction)
    for text in site_texts:
        allowed |= _hosts_in(text)
    bad = []
    for host in sorted(_hosts_in(new_text)):
        if not any(host == a or host.endswith("." + a) for a in allowed) and host not in bad:
            bad.append(host)
    return bad


_STOPWORDS = {"de", "da", "do", "das", "dos", "e", "o", "a", "os", "as", "em", "no", "na", "nos", "nas", "um", "uma", "para", "por", "com", "ao", "aos"}


def _words(text: str) -> set[str]:
    return {w for w in re.findall(r"[a-z0-9]+", site_locate.normalize(text or "")) if w not in _STOPWORDS and (len(w) > 2 or w.isdigit())}


def check_fixed_value_stated(tool: str, args: dict, instruction: str, answers: list[str] | tuple = ()) -> None:
    """A fixed text for a marker of a document (the attorney's name, the powers, a state) is a fact about a person. It must come from the owner:
    from the request or from his answer to a question. A text the model worked out by itself ("Santa Catarina" for a UF, from the page's
    address) is refused, and the model is told to ask. Every significant word of the text has to appear in what the owner wrote, so the
    model may shorten or reorder a sentence but cannot add a word of its own (openspec: ai-edit-reaches-desmultado-quality)."""
    if tool != "set_esign_binding" or not str(args.get("fixed_value") or "").strip():
        return
    value = str(args["fixed_value"])
    said = _words(instruction) | set().union(*[_words(a) for a in answers]) if answers else _words(instruction)
    missing = sorted(_words(value) - said)
    if missing:
        raise not_understood(
            f"o texto fixo {value[:60]!r} para o marcador {args.get('key', '')} não foi dito pelo dono (palavras que ele não escreveu: "
            f"{', '.join(missing[:5])}). Não invente nem deduza: pergunte ao dono com `ask_user` (por exemplo \"Pedir este dado num campo da página\" "
            "ou \"Deixar em branco\"), ou ligue o marcador a um campo da página", specific=True)


def check_no_invented_address(site_dir: str, tool: str, args: dict, instruction: str) -> None:
    """Raises (a message for the model, which can correct itself) when an AI edit of an uploaded site introduces an address nobody asked for."""
    if tool not in ("replace_in_file", "insert_in_file", "set_esign_prefill"):
        return
    written = str(args.get("new") if tool == "replace_in_file" else args.get("content") if tool == "insert_in_file" else "")
    if not written:
        return
    texts = list(_static_allowed_files(site_dir).values())
    bad = invented_hosts(written, instruction, texts)
    if bad:
        raise not_understood(
            f"o endereço {', '.join(bad[:3])} não foi pedido por você e não existe neste site; a IA não pode inventar endereços "
            "(a página enviaria os dados dos visitantes para lá). Informe o endereço no pedido, ou use o endereço de assinatura do site "
            "(esign.document_endpoint), se a assinatura estiver configurada", specific=True)


def _uploaded_noop(site_dir: str, instruction: str, args: dict) -> "CustomizationError":
    """What the owner of an uploaded site is told when the AI chose to do nothing.

    The generic "quote the exact text" is only right when the instruction quotes text that is nowhere on the site. Otherwise the AI
    knows better why it could not do it (no signature on the page, two equal buttons, a field it cannot see), so its reason is
    shown. It is the owner's own page, and the reason is cut short and stripped of markup."""
    quoted = [q for q in re.findall(r'["“](.+?)["”]', instruction) if q.strip()]
    # Only a request that IS a text swap ("troque "A" por "B"") deserves "quote the exact text". Anything else with quotes in it (a pasted
    # browser console, a description of a button) was being answered with that, hiding the reason the AI gave.
    if quoted and _looks_like_a_text_swap(instruction):
        pages = {rel: site_fields.mask_platform_block(text) if rel.lower().endswith(".html") else text
                 for rel, text in _static_allowed_files(site_dir).items()}
        haystack = "\n".join(site_locate.normalize(text) for text in pages.values())
        if not any(site_locate.normalize(q) in haystack for q in quoted):
            return not_understood(NOT_FOUND_HINT)
    reason = _clean_reason(str((args or {}).get("reason") or ""))
    if reason:
        friendly = _friendly_noop_reason(reason)
        if friendly:
            return not_understood(friendly)
        return not_understood(f"a IA não conseguiu fazer essa alteração: {reason}")
    return not_understood("a IA não entendeu o pedido; descreva a alteração com mais detalhes")


def noop_error(site_dir: str, text: str, args: dict) -> "CustomizationError":
    """What the owner is told when the AI chose to do nothing (same wording for the one-call path and the loop)."""
    if is_uploaded_static_site(site_dir):
        return _uploaded_noop(site_dir, text, args)
    reason = _clean_reason(str((args or {}).get("reason") or ""))
    friendly = _friendly_noop_reason(reason)
    if friendly:
        return not_understood(friendly)
    return CustomizationError(f"não entendi a instrução: {reason or 'instrução ambígua ou fora de escopo'}")


def _apply_llm(site_dir: str, text: str, esign_ready: bool | None = None) -> dict:
    import agent_loop
    kind = "uploaded-static" if is_uploaded_static_site(site_dir) else "template"
    if agent_loop.available():
        return agent_loop.start(site_dir, text, kind, esign_ready)
    inventory = llm_adapter.build_inventory(site_dir, text, esign_ready)
    result = llm_adapter.interpret(text, inventory, site_dir=site_dir)
    tool = result["tool"]
    args = result["args"]
    if tool == "noop":
        raise noop_error(site_dir, text, args)
    if kind == "uploaded-static":
        check_no_invented_address(site_dir, tool, args, text)
    applied = _execute_tool(site_dir, tool, args)
    return {
        **applied,
        "summary": f"{applied.get('summary', '')} (interpretado por IA)",
    }


def apply_instruction(site_dir: str, instruction: str, customization_mode: str | None = None, esign_ready: bool | None = None) -> dict:
    """Interpret a natural-language instruction and apply it to the site.

    Deterministic interpreter first (no cost, no latency); the LLM is only
    consulted when the deterministic interpreter cannot understand the
    instruction, and only when enabled and configured. Any LLM failure
    degrades to the pre-LLM error behavior.
    """
    text = (instruction or "").strip()
    if not text:
        raise CustomizationError("empty instruction")

    if customization_mode not in (None, "template", "uploaded-static"):
        raise CustomizationError(f"invalid customization mode: {customization_mode!r}")
    static_site = customization_mode == "uploaded-static" if customization_mode is not None else is_uploaded_static_site(site_dir)
    try:
        return _apply_static_deterministic(site_dir, text) if static_site else _apply_deterministic(site_dir, text)
    except CustomizationError as deterministic_error:
        why = llm_adapter.unavailable_reason(site_dir)
        if why:
            # Kill switch, or the AI is not turned on for this site: never even build the inventory.
            if getattr(deterministic_error, "code", "") == "not_understood":
                deterministic_error.code = "llm_unavailable"
                deterministic_error.reason = why
            raise deterministic_error
        try:
            return _apply_llm(site_dir, text, esign_ready)
        except CustomizationError as llm_error:
            # The AI found nothing to do. If the deterministic reading already knew what is wrong (the text occurs several times),
            # that is the better thing to tell the owner than a generic "not found".
            if getattr(deterministic_error, "specific", False) and getattr(llm_error, "code", "") == "not_understood" \
                    and not getattr(llm_error, "specific", False):
                raise deterministic_error from llm_error
            raise
        except llm_adapter.LLMUnavailable as unavailable:
            # Disabled, unconfigured, over budget or provider down: behave
            # exactly like the pre-LLM agent.
            if getattr(deterministic_error, "code", "") == "not_understood":
                deterministic_error.code = "llm_unavailable"
                deterministic_error.reason = unavailable.reason
            raise deterministic_error
        except llm_adapter.LLMInterpretError as exc:
            # Schema reject: nothing was applied; keep the error contract.
            err = CustomizationError(f"instruction not understood: {instruction!r}")
            err.code = "not_understood"
            raise err from exc


# Alias: the customization entry point.
customize = apply_instruction


# --------------------------------------------------------------------------- #
# publish-static: write validated files to staging and swap atomically         #
# (called by the edge instead of std::ofstream for uploaded-site creation)     #
# --------------------------------------------------------------------------- #
def publish_static(
    output_root: str,
    domain: str,
    files: list[dict],
) -> dict:
    """Write *files* (list of ``{"path": rel, "content": str}`` dicts, already validated and
    sanitized) to a staging directory and atomically swap them into ``output/<domain>``.

    When ``RELEASES_ENABLED`` is set, the site is published as a release from the same staging
    directory, using the fencing credentials from the environment (``SS_FENCE_*``).

    Returns a JSON-serializable dict suitable for the edge to forward to the caller.
    Raises ``CustomizationError`` on path-traversal or write errors.
    """
    # realpath, not abspath: in production <release>/output is a symlink to the shared directory, and the containment
    # check below compares realpaths (with abspath every upload failed with "path escapes site directory").
    output_root = os.path.realpath(output_root)
    site_dir = os.path.join(output_root, domain)
    scratch = os.path.join(output_root, ".staging")
    os.makedirs(scratch, exist_ok=True)
    staging = os.path.join(scratch, f"{domain}-{uuid.uuid4().hex}")
    os.makedirs(staging, exist_ok=True)

    try:
        for f in files:
            rel = (f.get("path") or "").lstrip("/")
            content = f.get("content", "")
            if not rel:
                raise CustomizationError("file entry has empty path")
            # Guard against traversal: resolve inside staging and check containment.
            target = os.path.realpath(os.path.join(staging, rel))
            if not (target == staging or target.startswith(staging + os.sep)):
                raise CustomizationError(f"path escapes site directory: {rel!r}")
            os.makedirs(os.path.dirname(target), exist_ok=True)
            # Write as bytes so binary content (e.g. images served as text) is preserved exactly.
            encoded = content.encode("utf-8") if isinstance(content, str) else content
            tmp = target + ".pub-tmp"
            with open(tmp, "wb") as fh:
                fh.write(encoded)
            os.replace(tmp, target)

        if not os.path.isfile(os.path.join(staging, "index.html")):
            raise CustomizationError("sanitized files must include index.html")

        result = site_render.publish_static_dir(site_dir, staging, release_store.fence_from_env(), quiet=True)
    except Exception:
        shutil.rmtree(staging, ignore_errors=True)
        raise

    result["ok"] = True
    result["domain"] = domain
    return result


def _take_esign_templates(argv: list[str]) -> list[str]:
    """Removes ``--esign-templates <json>`` from the arguments and keeps the list for the wiring check (see esign_wiring.state)."""
    import esign_wiring
    out, i = [], 0
    while i < len(argv):
        if argv[i] == "--esign-templates" and i + 1 < len(argv):
            try:
                value = json.loads(argv[i + 1])
            except ValueError:
                value = None
            esign_wiring.state["templates"] = value if isinstance(value, list) else None
            i += 2
            continue
        out.append(argv[i])
        i += 1
    return out


def _cli(argv: list[str] | None = None) -> int:
    import argparse

    argv = _take_esign_templates(list(sys.argv[1:] if argv is None else argv))

    parser = argparse.ArgumentParser(description="AI site customizer")
    sub = parser.add_subparsers(dest="command", required=True)

    p_apply = sub.add_parser("apply", help="apply a natural-language instruction")
    p_apply.add_argument("--site-dir", required=True)
    p_apply.add_argument("--instruction", required=True)
    p_apply.add_argument("--esign-ready", action="store_true", help="the site has a signature provider (the edge knows; the page may not say so)")
    p_apply.add_argument("--esign-not-ready", action="store_true", help="the site has no signature provider")
    p_apply.add_argument("--customization-mode", choices=("template", "uploaded-static"), default=None)
    p_apply.set_defaults(func=_cmd_apply)

    p_put = sub.add_parser("put-file", help="operator: replace one file of an uploaded site through the safe publication path")
    p_put.add_argument("--site-dir", required=True)
    p_put.add_argument("--file", required=True, help="path inside the site, e.g. index.html")
    p_put.add_argument("--from", dest="source", required=True, help="the file with the new content")
    p_put.add_argument("--esign-ready", action="store_true", help="the site has a signature provider: keep the platform's block on the page")
    p_put.set_defaults(func=_cmd_put_file)

    p_agent = sub.add_parser("agent", help="continue, confirm, discard or undo an AI agent request")
    p_agent.add_argument("action", choices=["answer", "apply", "discard", "undo"])
    p_agent.add_argument("--site-dir", required=True)
    p_agent.add_argument("--session", default="")
    p_agent.add_argument("--answer", default="")
    p_agent.set_defaults(func=_cmd_agent)

    p_pub = sub.add_parser(
        "publish-static",
        help="read validated files from stdin JSON, write to staging, and swap atomically",
    )
    p_pub.set_defaults(func=_cmd_publish_static)

    args = parser.parse_args(argv)
    return args.func(args)


def _emit(call) -> int:
    import json

    try:
        result = call()
    except CustomizationError as exc:
        body = {"error": str(exc), "code": getattr(exc, "code", "invalid")}
        if getattr(exc, "reason", ""):
            body["reason"] = exc.reason
        print(json.dumps(body, ensure_ascii=False))
        return 1
    except llm_adapter.LLMUnavailable as exc:
        print(json.dumps({"error": "a IA está indisponível no momento", "code": "llm_unavailable", "reason": exc.reason}, ensure_ascii=False))
        return 1
    except Exception as exc:  # pragma: no cover - defensive
        print(json.dumps({"error": f"{type(exc).__name__}: {exc}", "code": "invalid"}))
        return 1
    result.setdefault("status", "applied")
    print(json.dumps({"ok": True, **result}, ensure_ascii=False))
    return 0


def _with_history_fields(site_dir: str, instruction: str, call):
    """Runs an apply and, when it went live at once (the simple interpreter, not a preview), adds what the history needs: the request, where
    it came from and the passages before and after (the same shape as the AI preview)."""
    import agent_loop

    def snapshot() -> dict[str, bytes]:   # text files up to 1 MB: images and fonts are not part of what a history shows
        out: dict[str, bytes] = {}
        root = os.path.realpath(site_dir)
        for dirpath, dirs, names in os.walk(root):
            dirs[:] = [d for d in dirs if not d.startswith(".")]
            for name in names:
                path = os.path.join(dirpath, name)
                if os.path.islink(path) or not name.lower().endswith((".html", ".htm", ".css", ".js", ".json", ".txt", ".md", ".xml", ".svg")):
                    continue
                try:
                    if os.path.getsize(path) <= 1024 * 1024:
                        with open(path, "rb") as fh:
                            out[os.path.relpath(path, root).replace(os.sep, "/")] = fh.read()
                except OSError:
                    continue
        return out

    before = snapshot()
    result = call()
    if isinstance(result, dict) and result.get("status", "applied") == "applied" and "changes" not in result:
        result.setdefault("source", "ai" if "interpretado por IA" in str(result.get("summary", "")) else "simple")
        result["request"] = instruction[:500]
        result["changes"] = agent_loop.diff_files(before, snapshot())[:agent_loop.MAX_HISTORY_HUNKS]
    return result


def _cmd_apply(args) -> int:
    ready = True if args.esign_ready else False if args.esign_not_ready else None
    return _emit(lambda: _with_history_fields(args.site_dir, args.instruction,
                                              lambda: apply_instruction(args.site_dir, args.instruction, args.customization_mode, ready)))


def _cmd_put_file(args) -> int:
    return _emit(lambda: put_file(args.site_dir, args.file, args.source, args.esign_ready))


def _cmd_agent(args) -> int:
    import agent_loop
    if args.action == "answer":
        return _emit(lambda: agent_loop.answer(args.site_dir, args.session, args.answer))
    if args.action == "apply":
        return _emit(lambda: agent_loop.apply(args.site_dir, args.session))
    if args.action == "discard":
        return _emit(lambda: agent_loop.discard(args.site_dir, args.session))
    return _emit(lambda: agent_loop.undo(args.site_dir))


def _cmd_publish_static(_args) -> int:  # noqa: ANN001
    """Read a JSON payload from stdin and publish the files atomically.

    Expected stdin schema::

        {"output_root": "<abs path>", "domain": "<site domain>",
         "files": [{"path": "index.html", "content": "..."}]}

    Exit codes:
    * 0  – success; result JSON printed to stdout.
    * 3  – validation error (``CustomizationError``); JSON error on stderr.
    * 1  – unexpected error; JSON error on stderr.
    """
    import json
    import sys as _sys

    raw = _sys.stdin.buffer.read()
    try:
        payload = json.loads(raw)
    except json.JSONDecodeError as exc:
        _sys.stderr.write(json.dumps({"error": f"invalid JSON on stdin: {exc}", "code": "invalid"}) + "\n")
        return 1

    output_root = payload.get("output_root", "")
    domain = payload.get("domain", "")
    files = payload.get("files", [])
    if not output_root or not domain:
        _sys.stderr.write(json.dumps({"error": "output_root and domain are required", "code": "invalid"}) + "\n")
        return 1

    try:
        result = publish_static(output_root, domain, files)
    except CustomizationError as exc:
        _sys.stderr.write(json.dumps({"error": str(exc), "code": getattr(exc, "code", "invalid")}) + "\n")
        return 3
    except Exception as exc:  # pragma: no cover - defensive
        _sys.stderr.write(json.dumps({"error": f"{type(exc).__name__}: {exc}", "code": "internal"}) + "\n")
        return 1
    print(json.dumps({"ok": True, **result}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(_cli())
