"""Structured content API for the dashboard editor (openspec: add-site-content-editor).

The edge calls this module through its shell-free subprocess helper:

    python3 content_api.py read  <site_dir>                 -> JSON on stdout
    python3 content_api.py apply <site_dir>  < payload.json -> JSON on stdout

Writes are validated completely before anything is touched. Errors are reported
per field (``{"errors": {"site.header.color": "..."}}``) and the site is left as it
was. Accepted writes go through the same ``validate_data`` schema, the same colour
and link normalisation and the same snapshot/restore used by the customisation
agent, so the editor and the agent accept exactly the same values.
"""

from __future__ import annotations

import copy
import json
import os
import re
import sys

import jsonschema

import site_agent
import site_render

MAX_TITLE = 120
MAX_HEADER = 120
MAX_LABEL = 60
MAX_TEXT = 2000
MAX_ITEM_FIELD = 2000
MAX_ITEMS = 200
MARKUP_RE = re.compile(r"[<>]")


class ContentError(Exception):
    """Validation failed: ``errors`` maps a field path to a message."""

    def __init__(self, errors: dict[str, str]):
        super().__init__("; ".join(f"{k}: {v}" for k, v in errors.items()))
        self.errors = errors


def _plain_text(path: str, value, limit: int, errors: dict, required: bool = False) -> str:
    if not isinstance(value, str):
        errors[path] = "deve ser texto"
        return ""
    value = value.strip()
    if required and not value:
        errors[path] = "é obrigatório"
    elif len(value) > limit:
        errors[path] = f"deve ter no máximo {limit} caracteres"
    elif MARKUP_RE.search(value):
        errors[path] = "não pode conter '<' ou '>' (use texto simples)"
    return value


def _color(path: str, value, errors: dict) -> str:
    try:
        return site_agent.normalize_color(value if isinstance(value, str) else "")
    except site_agent.CustomizationError as exc:
        errors[path] = str(exc)
        return ""


def _href(path: str, value, errors: dict) -> str:
    if not isinstance(value, str):
        errors[path] = "deve ser um endereço"
        return ""
    # In-page anchors (e.g. "#servicos", used by the templates) are safe; everything else goes through the agent's rules.
    if re.fullmatch(r"#[A-Za-z0-9_-]{1,64}", value.strip()):
        return value.strip()
    try:
        return site_agent._sanitize_href(value)
    except site_agent.CustomizationError:
        errors[path] = "use um caminho relativo (/...), âncora (#...), http ou https"
        return ""


def _reject_unknown(path: str, given: dict, allowed: set, errors: dict) -> None:
    for key in given:
        if key not in allowed:
            errors[f"{path}.{key}" if path else key] = "campo desconhecido"


def read_content(site_dir: str) -> dict:
    """Editable content of a site plus the descriptor the UI renders forms from."""
    data = site_render.read_site_data(site_dir)
    meta = site_render.read_site_meta(site_dir)
    site = data.get("site", {})
    items = copy.deepcopy(data.get("items", []) or [])
    content = {
        "site": {
            "title": site.get("title", ""),
            "header": {
                "content": site.get("header", {}).get("content", ""),
                "color": site.get("header", {}).get("color", ""),
            },
            "menu": copy.deepcopy(site.get("menu", []) or []),
            "texts": copy.deepcopy(site.get("texts", {}) or {}),
        },
        "items": items,
    }
    return {
        "template": meta.get("template", ""),
        "content": content,
        "descriptor": describe(content),
    }


def describe(content: dict) -> dict:
    """Describes which fields exist and how the UI should render them."""
    fields = [
        {"path": "site.title", "label": "Título do site", "type": "text", "required": True, "max": MAX_TITLE},
        {"path": "site.header.content", "label": "Texto do cabeçalho", "type": "text", "required": True,
         "max": MAX_HEADER},
        {"path": "site.header.color", "label": "Cor do cabeçalho", "type": "color", "required": True},
    ]
    menu_fields = [
        {"name": "label", "type": "text", "required": True, "max": MAX_LABEL},
        {"name": "href", "type": "url", "required": True},
    ]
    text_fields = [
        {"path": f"site.texts.{key}", "label": key, "type": "textarea", "required": False, "max": MAX_TEXT,
         "readonly": not isinstance(content["site"]["texts"][key], str)}
        for key in sorted(content["site"]["texts"])
    ]
    item_keys: list[str] = []
    for item in content["items"]:
        for key in item:
            if key != "id" and key not in item_keys:
                item_keys.append(key)
    item_fields = [{"name": "id", "type": "text", "required": True, "max": MAX_LABEL}] + [
        {"name": key, "type": "text", "required": False, "max": MAX_ITEM_FIELD} for key in item_keys
    ]
    return {
        "sections": [
            {"id": "site", "title": "Configuração", "fields": fields},
            {"id": "menu", "title": "Menu", "type": "list", "fields": menu_fields},
            {"id": "texts", "title": "Textos", "fields": text_fields},
            {"id": "items", "title": "Catálogo", "type": "list", "fields": item_fields,
             "max_items": MAX_ITEMS},
        ]
    }


def _validate_and_merge(current: dict, payload: dict) -> dict:
    """Returns the merged data. Raises ContentError with every field error found."""
    errors: dict[str, str] = {}
    if not isinstance(payload, dict):
        raise ContentError({"content": "formato inválido"})
    _reject_unknown("", payload, {"site", "items"}, errors)
    site_in = payload.get("site", {})
    if not isinstance(site_in, dict):
        errors["site"] = "formato inválido"
        site_in = {}
    _reject_unknown("site", site_in, {"title", "header", "menu", "texts"}, errors)

    updated = copy.deepcopy(current)
    site = updated.setdefault("site", {})

    if "title" in site_in:
        site["title"] = _plain_text("site.title", site_in["title"], MAX_TITLE, errors, required=True)

    if "header" in site_in:
        header_in = site_in["header"] if isinstance(site_in["header"], dict) else {}
        if not isinstance(site_in["header"], dict):
            errors["site.header"] = "formato inválido"
        _reject_unknown("site.header", header_in, {"content", "color"}, errors)
        header = site.setdefault("header", {})
        if "content" in header_in:
            header["content"] = _plain_text("site.header.content", header_in["content"], MAX_HEADER, errors, required=True)
        if "color" in header_in:
            header["color"] = _color("site.header.color", header_in["color"], errors)

    if "menu" in site_in:
        menu_in = site_in["menu"]
        if not isinstance(menu_in, list):
            errors["site.menu"] = "deve ser uma lista"
            menu_in = []
        menu = []
        for index, entry in enumerate(menu_in):
            path = f"site.menu[{index}]"
            if not isinstance(entry, dict):
                errors[path] = "formato inválido"
                continue
            _reject_unknown(path, entry, {"label", "href"}, errors)
            label = _plain_text(f"{path}.label", entry.get("label"), MAX_LABEL, errors, required=True)
            href = _href(f"{path}.href", entry.get("href"), errors)
            menu.append({"label": label, "href": href})
        site["menu"] = menu

    if "texts" in site_in:
        texts_in = site_in["texts"]
        existing = site.get("texts", {}) or {}
        if not isinstance(texts_in, dict):
            errors["site.texts"] = "formato inválido"
            texts_in = {}
        texts = {}
        for key, value in texts_in.items():
            path = f"site.texts.{key}"
            if key not in existing:
                errors[path] = "texto desconhecido para este template"
                continue
            if not isinstance(existing[key], str):
                # Structured texts (e.g. lists of services) are not editable here.
                if value != existing[key]:
                    errors[path] = "este campo tem estrutura e não pode ser editado aqui"
                else:
                    texts[key] = existing[key]
                continue
            texts[key] = _plain_text(path, value, MAX_TEXT, errors)
        site["texts"] = {**existing, **texts}

    if "items" in payload:
        items_in = payload["items"]
        current_items = current.get("items", []) or []
        if not isinstance(items_in, list):
            errors["items"] = "deve ser uma lista"
            items_in = []
        if len(items_in) > MAX_ITEMS:
            errors["items"] = f"no máximo {MAX_ITEMS} itens"
        allowed = {"id"} | {k for item in current_items for k in item}
        seen_ids: set[str] = set()
        items = []
        for index, item in enumerate(items_in):
            path = f"items[{index}]"
            if not isinstance(item, dict):
                errors[path] = "formato inválido"
                continue
            _reject_unknown(path, item, allowed, errors)
            item_id = _plain_text(f"{path}.id", item.get("id"), MAX_LABEL, errors, required=True)
            if item_id in seen_ids:
                errors[f"{path}.id"] = "id duplicado"
            seen_ids.add(item_id)
            clean = {"id": item_id}
            current_by_id = {i["id"]: i for i in current_items}
            for key, value in item.items():
                if key == "id" or key not in allowed:
                    continue
                before = current_by_id.get(item_id, {}).get(key)
                if before is not None and not isinstance(before, str):
                    if value != before:
                        errors[f"{path}.{key}"] = "este campo tem estrutura e não pode ser editado aqui"
                    else:
                        clean[key] = before
                    continue
                clean[key] = _plain_text(f"{path}.{key}", value, MAX_ITEM_FIELD, errors)
            items.append(clean)
        updated["items"] = items

    if errors:
        raise ContentError(errors)

    try:
        site_agent.validate_data(updated)
    except site_agent.CustomizationError as exc:
        raise ContentError({"site": str(exc)}) from exc
    return updated


def changed_fields(before: dict, after: dict) -> list[str]:
    """Field identifiers (paths, never values) that differ between two data dicts."""
    changed: list[str] = []
    b_site, a_site = before.get("site", {}), after.get("site", {})
    for key in ("title",):
        if b_site.get(key) != a_site.get(key):
            changed.append(f"site.{key}")
    if b_site.get("header") != a_site.get("header"):
        for key in ("content", "color"):
            if (b_site.get("header") or {}).get(key) != (a_site.get("header") or {}).get(key):
                changed.append(f"site.header.{key}")
    if b_site.get("menu") != a_site.get("menu"):
        changed.append("site.menu")
    b_texts, a_texts = b_site.get("texts") or {}, a_site.get("texts") or {}
    for key in sorted(set(b_texts) | set(a_texts)):
        if b_texts.get(key) != a_texts.get(key):
            changed.append(f"site.texts.{key}")
    b_items = {i["id"]: i for i in before.get("items", []) or []}
    a_items = {i["id"]: i for i in after.get("items", []) or []}
    for item_id in sorted(set(b_items) | set(a_items)):
        if item_id not in a_items:
            changed.append(f"items[{item_id}].removed")
        elif item_id not in b_items:
            changed.append(f"items[{item_id}].added")
        elif b_items[item_id] != a_items[item_id]:
            for key in sorted(set(b_items[item_id]) | set(a_items[item_id])):
                if b_items[item_id].get(key) != a_items[item_id].get(key):
                    changed.append(f"items[{item_id}].{key}")
    if [i["id"] for i in before.get("items", []) or []] != [i["id"] for i in after.get("items", []) or []]:
        if "items.order" not in changed:
            changed.append("items.order")
    return changed


CATALOG_PAGE = "index.html"


def affected_pages(changed: list[str], page_keys: list[str]) -> list[str]:
    """Pages that must be regenerated for the given changed fields.

    Catalog item changes (``items[<id>].*``, additions, removals and reordering) touch
    only the item's own page and the catalog page. Any other change (title, header,
    menu, texts) can appear on every page, so it selects all of them. The mapping is
    deliberately simple: when in doubt, regenerate more, never less.
    """
    if not changed:
        return []
    item_ids: set[str] = set()
    catalog = False
    other = False
    for field in changed:
        match = re.match(r"items\[([^\]]+)\]", field)
        if match:
            item_ids.add(match.group(1))
            catalog = True
        elif field == "items.order":
            catalog = True
        else:
            other = True
    if other:
        return list(page_keys)
    selected = []
    for key in page_keys:
        if key == CATALOG_PAGE and catalog:
            selected.append(key)
        elif any(key == f"imovel/{item_id}" for item_id in item_ids):
            selected.append(key)
    return selected


def apply_content(site_dir: str, payload: dict) -> dict:
    """Validates and writes the editable content. Only affected pages are regenerated."""
    meta = site_render.read_site_meta(site_dir)
    if not meta.get("template"):
        raise site_render.NoEmbeddedData("site has no template metadata")
    current = site_render.read_site_data(site_dir)
    updated = _validate_and_merge(current, payload.get("content", payload))

    changed = changed_fields(current, updated)
    if not changed:
        return {"changed": [], "files": [], "pages": []}

    snapshot = site_agent._snapshot(site_dir)
    try:
        rendered = site_render.render_site(meta["template"], meta["domain"], updated)
        selected = affected_pages(changed, sorted(rendered))
        written = site_render.write_site(
            site_dir, {key: rendered[key] for key in selected}, only_changed=True
        )
    except Exception as exc:
        site_agent._restore(site_dir, snapshot)
        raise ContentError({"render": "falha ao gerar as páginas; o site anterior foi mantido"}) from exc
    return {"changed": changed, "files": written, "pages": selected}


def _cli(argv: list[str]) -> int:
    if len(argv) != 2 or argv[0] not in ("read", "apply"):
        print(json.dumps({"error": "usage: content_api.py read|apply <site_dir>"}, ensure_ascii=False))
        return 1
    command, site_dir = argv
    site_dir = os.path.abspath(site_dir)
    try:
        if command == "read":
            result = read_content(site_dir)
        else:
            payload = json.loads(sys.stdin.read() or "{}")
            result = apply_content(site_dir, payload)
    except ContentError as exc:
        print(json.dumps({"errors": exc.errors}, ensure_ascii=False))
        return 2
    except (json.JSONDecodeError, jsonschema.ValidationError):
        print(json.dumps({"error": "payload inválido"}, ensure_ascii=False))
        return 2
    except site_render.NoEmbeddedData:
        # Not a failure: the site simply has no structured content to edit (the edge answers 409).
        print(json.dumps({"error": "no-structured-content"}, ensure_ascii=False))
        return 3
    except Exception:
        # Internal details stay out of the response; the edge logs only the exit code.
        print(json.dumps({"error": "erro interno"}, ensure_ascii=False))
        return 1
    print(json.dumps(result, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(_cli(sys.argv[1:]))
