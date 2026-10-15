"""AI site customizer (agent).

Applies natural-language customization commands as direct, scoped edits to an
instantiated site's code and embedded data, then re-renders the affected pages
so the delivered static output reflects the change.

The agent has read/write access to the site's files. It prefers structured
edits to the embedded data (configuration fields, individual catalog items) and
allows free-form edits to markup, styles and scripts for requests beyond the
data model. After each change it validates the embedded data and rolls back on
failure, then reports the files it modified.

See openspec/changes/add-site-templates-ai-agent (capability: ai-site-customizer).
"""

from __future__ import annotations

import copy
import os
import re
import sys

import jsonschema

ENGINE_DIR = os.path.dirname(os.path.abspath(__file__))
if ENGINE_DIR not in sys.path:
    sys.path.insert(0, ENGINE_DIR)

import site_render  # noqa: E402


class CustomizationError(Exception):
    """Raised when an instruction or edit cannot be applied."""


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


# --------------------------------------------------------------------------- #
# Free-form edits (beyond the data model)
# --------------------------------------------------------------------------- #
def edit_file(site_dir: str, relpath: str, content: str) -> dict:
    """Overwrite a site file directly (free-form customization)."""
    path = os.path.join(site_dir, relpath.lstrip("/"))
    if not os.path.isfile(path):
        raise CustomizationError(f"file not found: {relpath}")
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(content)
    return {"files": [relpath], "summary": f"arquivo {relpath} editado"}


def replace_in_file(site_dir: str, relpath: str, old: str, new: str, count: int = 1) -> dict:
    """Apply a targeted replacement inside a site file, preserving the rest."""
    path = os.path.join(site_dir, relpath.lstrip("/"))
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


def apply_instruction(site_dir: str, instruction: str) -> dict:
    """Interpret a natural-language instruction and apply it to the site."""
    text = (instruction or "").strip()
    low = text.lower()
    if not text:
        raise CustomizationError("empty instruction")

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

    raise CustomizationError(f"instruction not understood: {instruction!r}")


# Alias: the customization entry point.
customize = apply_instruction


# --------------------------------------------------------------------------- #
# CLI (used by the edge-host /api/agent endpoint)
# --------------------------------------------------------------------------- #
def _cli(argv: list[str] | None = None) -> int:
    import argparse

    parser = argparse.ArgumentParser(description="AI site customizer")
    sub = parser.add_subparsers(dest="command", required=True)

    p_apply = sub.add_parser("apply", help="apply a natural-language instruction")
    p_apply.add_argument("--site-dir", required=True)
    p_apply.add_argument("--instruction", required=True)
    p_apply.set_defaults(func=_cmd_apply)

    args = parser.parse_args(argv)
    return args.func(args)


def _cmd_apply(args) -> int:
    import json

    try:
        result = apply_instruction(args.site_dir, args.instruction)
    except CustomizationError as exc:
        print(json.dumps({"error": str(exc)}))
        return 1
    except Exception as exc:  # pragma: no cover - defensive
        print(json.dumps({"error": f"{type(exc).__name__}: {exc}"}))
        return 1
    print(json.dumps({"ok": True, **result}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(_cli())
