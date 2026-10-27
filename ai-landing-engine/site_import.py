"""Site import: turns a fetched public page into local site data (openspec: add-site-migration-import, group 2).

Three commands, each reading JSON on stdin and printing JSON on stdout. No network access happens here:
the edge fetches the page (edge-host/src/import_fetch.h) and passes only the extracted facts on.

    extract   stdin: {"html": "...", "url": "..."}            -> facts
    map       stdin: {"facts": {...}, "template": "..."?}     -> report (template, data, mapped, unmapped)
    create    stdin: {"template": "...", "domain": "...", "data": {...}} -> {"domain": ...}

Rules: a field is filled only from what the page says. A text the page does not have is left empty
(it is not replaced with the template's sample copy), and every element that could not be mapped is
listed in "unmapped". Images are not copied in this version.
"""

from __future__ import annotations

import json
import os
import re
import sys
import unicodedata
from html.parser import HTMLParser
from urllib.parse import urlsplit

import content_api
import site_render

MAX_CATALOG_ITEMS = 50
MAX_MENU = 8
MAX_SERVICES = 12
VOID = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "source", "track", "wbr"}
SKIP_TEXT = {"script", "style", "noscript", "template", "svg"}
HEX_COLOR = re.compile(r"#[0-9a-fA-F]{6}\b")
PRICE = re.compile(r"R\$\s?[\d.,]+")
TEMPLATE_DEFAULT_COLOR = "#1f2937"
CONTACT_HEADINGS = ("contat", "contact", "fale conosco", "agend", "atendimento")


class Node:
    __slots__ = ("tag", "attrs", "children", "text_parts")

    def __init__(self, tag: str, attrs: dict):
        self.tag = tag
        self.attrs = attrs
        self.children: list[Node] = []
        self.text_parts: list[str] = []

    def walk(self):
        yield self
        for child in self.children:
            yield from child.walk()

    def text(self) -> str:
        parts = list(self.text_parts)
        for child in self.children:
            parts.append(child.text())
        return re.sub(r"\s+", " ", " ".join(p for p in parts if p)).strip()

    def classes(self) -> str:
        return (self.attrs.get("class") or "").lower()


class _Builder(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.root = Node("#document", {})
        self.stack = [self.root]
        self.skip_depth = 0

    def handle_starttag(self, tag, attrs):
        attrs = {k: (v or "") for k, v in attrs}
        if tag in SKIP_TEXT:
            self.skip_depth += 1
        node = Node(tag, attrs)
        self.stack[-1].children.append(node)
        if tag not in VOID:
            self.stack.append(node)

    def handle_startendtag(self, tag, attrs):
        attrs = {k: (v or "") for k, v in attrs}
        self.stack[-1].children.append(Node(tag, attrs))

    def handle_endtag(self, tag):
        if tag in SKIP_TEXT and self.skip_depth:
            self.skip_depth -= 1
        for index in range(len(self.stack) - 1, 0, -1):
            if self.stack[index].tag == tag:
                del self.stack[index:]
                break

    def handle_data(self, data):
        if self.skip_depth or not data.strip():
            return
        self.stack[-1].text_parts.append(data.strip())


def parse(html: str) -> Node:
    builder = _Builder()
    builder.feed(html)
    builder.close()
    return builder.root


def _fold(text: str) -> str:
    """Lower case without accents, for matching headings such as 'Serviços' or 'Contato'."""
    decomposed = unicodedata.normalize("NFKD", text)
    return "".join(c for c in decomposed if not unicodedata.combining(c)).lower()


def _first(root: Node, tag: str) -> Node | None:
    return next((n for n in root.walk() if n.tag == tag), None)


def _meta(root: Node, name: str) -> str:
    for node in root.walk():
        if node.tag == "meta" and (node.attrs.get("name") or "").lower() == name:
            return node.attrs.get("content", "").strip()
    return ""


def _clip(text: str, limit: int) -> str:
    return text[:limit].strip()


def extract(html: str, url: str) -> dict:
    """Facts the page states, with no mapping decisions. Safe to store and to map again later."""
    root = parse(html)
    title_node = _first(root, "title")
    h1 = _first(root, "h1")
    facts: dict = {
        "source_host": urlsplit(url).hostname or "",
        "title": _clip(title_node.text() if title_node else "", 120),
        "h1": _clip(h1.text() if h1 else "", 120),
        "description": _clip(_meta(root, "description"), 300),
        "theme_color": "",
        "colors": [],
        "nav": [],
        "headings": [],
        "paragraphs": [],
        "services": [],
        "contact": {"title": "", "text": ""},
        "items": [],
        "images": 0,
        "external_links": 0,
    }

    theme = _meta(root, "theme-color")
    if HEX_COLOR.fullmatch(theme.lower() if theme else ""):
        facts["theme_color"] = theme.lower()
    colors = []
    for node in root.walk():
        for match in HEX_COLOR.findall(node.attrs.get("style", "")):
            if match.lower() not in colors:
                colors.append(match.lower())
    facts["colors"] = colors[:6]

    for node in root.walk():
        if node.tag == "nav":
            for link in node.walk():
                if link.tag == "a" and link.attrs.get("href") is not None:
                    label = _clip(link.text(), 40)
                    href = link.attrs.get("href", "").strip()
                    if label and len(facts["nav"]) < MAX_MENU:
                        facts["nav"].append({"label": label, "href": href})
    for node in root.walk():
        if node.tag == "a":
            href = node.attrs.get("href", "")
            if href.startswith(("http://", "https://")):
                facts["external_links"] += 1
        if node.tag == "img":
            facts["images"] += 1

    for node in root.walk():
        if node.tag in ("h2", "h3") and len(facts["headings"]) < 40:
            facts["headings"].append({"level": node.tag, "text": _clip(node.text(), 120)})
    paragraphs = [_clip(n.text(), 400) for n in root.walk() if n.tag == "p" and n.text()]
    facts["paragraphs"] = paragraphs[:10]

    for section in root.walk():
        if section.tag not in ("section", "div", "article", "main"):
            continue
        heading = next((c for c in section.children if c.tag in ("h2", "h3")), None)
        if heading is None:
            continue
        head = _fold(heading.text())
        if "serv" in head and not facts["services"]:
            lists = [n for n in section.walk() if n.tag in ("ul", "ol")]
            if lists:
                items = [_clip(li.text(), 80) for li in lists[0].children if li.tag == "li" and li.text()]
                facts["services"] = items[:MAX_SERVICES]
                facts["services_title"] = _clip(heading.text(), 80)
        if any(key in head for key in CONTACT_HEADINGS):
            facts["contact"]["title"] = _clip(heading.text(), 80)
            facts["contact"]["text"] = _clip(_contact_text(section), 200)

    if not facts["contact"]["text"]:
        facts["contact"]["text"] = _clip(_contact_text(root), 200)

    facts["items"] = _catalog(root)
    return facts


def _contact_text(node: Node) -> str:
    for n in node.walk():
        if n.tag == "a" and n.attrs.get("href", "").startswith(("mailto:", "tel:")):
            return n.text() or n.attrs["href"].split(":", 1)[1]
    for n in node.walk():
        text = n.text()
        if text and ("@" in text or re.search(r"\(?\d{2}\)?\s?\d{4,5}-?\d{4}", text)):
            return text
    return ""


def _catalog(root: Node) -> list[dict]:
    candidates = []
    for node in root.walk():
        classes = node.classes()
        if not classes or not any(k in classes for k in ("card", "item", "product", "imovel", "listing", "property")):
            continue
        if any(node is c for c in candidates):
            continue
        candidates.append(node)
    items = []
    for node in candidates[:MAX_CATALOG_ITEMS]:
        heading = next((n for n in node.walk() if n.tag in ("h2", "h3", "h4")), None)
        if heading is None:
            continue
        price = PRICE.search(node.text())
        paragraph = next((n for n in node.walk() if n.tag == "p" and n.text()), None)
        items.append({
            "title": _clip(heading.text(), 120),
            "price": _clip(price.group(0), 40) if price else "",
            "description": _clip(paragraph.text(), 400) if paragraph else "",
        })
    return items


def _choose_template(facts: dict) -> str:
    if len(facts.get("items", [])) >= 2:
        return "real-estate"
    if facts.get("services"):
        return "salon"
    return "landing-page"


def _usable(facts: dict) -> bool:
    return bool(facts.get("title") or facts.get("h1") or facts.get("paragraphs") or facts.get("services") or facts.get("items"))


def map_facts(facts: dict, template: str | None = None) -> dict:
    """Maps facts onto one template's data. Returns the report the user confirms against."""
    if not _usable(facts):
        return {"usable": False, "template": template or "", "data": None, "mapped": [], "unmapped": [],
                "errors": {}, "reason": "A página não tem texto ou estrutura que possamos importar."}

    chosen = template or _choose_template(facts)
    defaults = site_render.load_default_data(chosen)
    mapped: list[str] = []
    unmapped: list[str] = []

    title = facts.get("title") or facts.get("h1") or facts.get("source_host") or "Site importado"
    header_text = facts.get("h1") or title
    if facts.get("title"):
        mapped.append("título do site")
    if facts.get("h1"):
        mapped.append("cabeçalho")
    color = facts.get("theme_color") or (facts.get("colors") or [""])[0]
    if color:
        mapped.append("cor do cabeçalho")
    else:
        color = TEMPLATE_DEFAULT_COLOR
        unmapped.append("cor do cabeçalho (não encontrada; usada a cor padrão do template)")

    menu = []
    for entry in facts.get("nav", []):
        href = entry["href"]
        if href.startswith("#") or href.startswith("/"):
            menu.append({"label": entry["label"], "href": href})
        else:
            unmapped.append(f"link de menu externo: {entry['label']}")
    if menu:
        mapped.append("menu")

    texts = {key: "" for key in defaults["site"]["texts"]}
    if facts.get("description"):
        texts["hero_subtitle"] = facts["description"]
        mapped.append("descrição")
    elif facts.get("paragraphs"):
        texts["hero_subtitle"] = facts["paragraphs"][0]
        mapped.append("primeiro parágrafo")
    if header_text:
        texts["hero_title"] = header_text
    if facts.get("services"):
        texts["services"] = list(facts["services"])
        texts["services_title"] = facts.get("services_title", "")
        mapped.append(f"{len(facts['services'])} serviço(s)")
    if facts.get("contact", {}).get("text"):
        texts["contact_text"] = facts["contact"]["text"]
        texts["contact_title"] = facts["contact"].get("title") or ""
        mapped.append("contato")
    if facts.get("images"):
        unmapped.append(f"{facts['images']} imagem(ns) (não copiadas nesta versão)")
    if facts.get("external_links"):
        unmapped.append(f"{facts['external_links']} link(s) externo(s) no corpo da página")

    data = {"site": {"title": title, "header": {"content": header_text, "color": color},
                     "menu": menu, "texts": texts}}
    if "items" in defaults:
        items = []
        for index, item in enumerate(facts.get("items", []), start=1):
            items.append({"id": f"item-{index:03d}", "title": item["title"], "price": item["price"],
                          "address": "", "image": "", "description": item["description"]})
        data["items"] = items
        if items:
            mapped.append(f"{len(items)} item(ns) do catálogo")
        text_keys = [k for k in defaults["site"]["texts"] if k not in texts]
        if text_keys:
            unmapped.append("textos do template sem correspondência: " + ", ".join(text_keys))

    # The editor's own rules decide whether the mapped data is acceptable. Structured texts are
    # carried as they are, so the editor's read-only check does not reject them.
    errors: dict = {}
    try:
        content_api._validate_and_merge(data, data)
    except content_api.ContentError as exc:
        errors = exc.errors if hasattr(exc, "errors") else {"content": str(exc)}
    return {"usable": True, "template": chosen, "data": data, "mapped": mapped,
            "unmapped": unmapped, "errors": errors, "reason": ""}


def create(template: str, domain: str, data: dict, out_root: str) -> dict:
    """Writes the site from the confirmed data. The caller owns the database row."""
    if not site_render.get_template_meta(template):
        raise ValueError("unknown template")
    merged = content_api._validate_and_merge(data, data)
    site_render.instantiate(template, domain, out_root, merged)
    return {"domain": domain, "template": template}


def _read_stdin() -> dict:
    raw = sys.stdin.read()
    return json.loads(raw) if raw.strip() else {}


def _cli(argv: list[str]) -> int:
    if not argv:
        print("usage: site_import.py extract|map|create", file=sys.stderr)
        return 2
    command = argv[0]
    payload = _read_stdin()
    if command == "extract":
        result = extract(payload.get("html", ""), payload.get("url", ""))
    elif command == "map":
        result = map_facts(payload.get("facts", {}), payload.get("template") or None)
    elif command == "create":
        out_root = os.path.join(site_render.ENGINE_DIR, "output")
        try:
            result = create(payload["template"], payload["domain"], payload["data"], out_root)
        except content_api.ContentError as exc:
            print(json.dumps({"errors": getattr(exc, "errors", {})}))
            return 3
    else:
        print(f"unknown command: {command}", file=sys.stderr)
        return 2
    json.dump(result, sys.stdout, ensure_ascii=False)
    return 0


if __name__ == "__main__":
    sys.exit(_cli(sys.argv[1:]))
