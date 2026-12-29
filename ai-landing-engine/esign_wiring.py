"""Checks the wiring a page declares between its fields and a site template (openspec: ai-edit-reaches-desmultado-quality, esign-page-wiring).

The page says what goes where with attributes; a script of the platform acts on them. This module only reads the HTML and answers
"does everything the page declares exist?". No model is involved: the AI edits, this decides.

Attributes (all on the owner's own elements, never inside the platform's signature block):

  data-esign-bind="KEY"        a field (input, select, textarea) whose text goes to the template marker KEY
  data-esign-case="upper"      optional, with bind: the text goes in upper case
  data-esign-value="text"      with bind, on any element: a fixed text for the marker (no field needed)
  data-esign-attach="name"     an <input type="file">: the chosen file is kept on the CRM record under this name
  data-esign-when="pf"         optional, with bind/attach: the element only counts in this mode of the page
  data-esign-send="TEMPLATE"   the button that fills the template, sends it and opens the signature (exactly one per page)
  data-esign-name-from / data-esign-email-from   on the send button: selectors (#id or [name=x]) of the signer's name and e-mail fields
  data-esign-mode-from         on the send button: the field that says the page's mode (needed when something uses data-esign-when)
  data-esign-consent           on the send button, optional: the checkbox the visitor must tick
  data-esign-read-as="cnh"     an <input type=file> that holds a CNH, CRLV, cartão CNPJ ("cnpj") or QSA the server may read
  data-esign-read="cnh.nome"   on a field: the readings (type.field, comma separated) that may fill it
  data-esign-message           on the send button, optional: where the messages go
The script that acts on them is esign-wire.js (written by the platform).
"""
import html.parser
import re

try:
    from document_reader import TYPES as READ_TYPES
except ImportError:   # pragma: no cover
    READ_TYPES = {}
try:
    from site_fields import mask_platform_block
except ImportError:   # pragma: no cover
    def mask_platform_block(source):
        return source

KEY_RE = re.compile(r"^[A-Z][A-Z0-9_]{0,39}$")
ATTACH_RE = re.compile(r"^[a-z][a-z0-9_]{0,31}$")
WHEN_RE = re.compile(r"^[a-z0-9_-]{1,20}$")
TEMPLATE_ID_RE = re.compile(r"^[0-9a-f]{32}$")
SELECTOR_ID_RE = re.compile(r"^#[A-Za-z][\w-]*$")
SELECTOR_NAME_RE = re.compile(r"""^\[name=["']?([\w-]+)["']?\]$""")
FIELD_TAGS = ("input", "select", "textarea")
MAX_PROBLEMS = 20

# State shared by every importer. site_agent.py runs as __main__ while agent_loop imports it again under its own name, so two copies of
# a variable kept there would not see each other; this module is imported the same way by both.
#   templates: the site's templates given by the edge (``--esign-templates``); None = the edge did not say, nothing is checked
#   deferred: >0 while the agent loop writes its edits one by one, so the check waits for the final state
state = {"templates": None, "deferred": 0}


class _Page(html.parser.HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.binds, self.attaches, self.sends, self.readers, self.reads = [], [], [], [], []
        self.ids, self.names = set(), set()

    def handle_starttag(self, tag, attrs):
        a = {k: (v if v is not None else "") for k, v in attrs}
        if a.get("id"):
            self.ids.add(a["id"])
        if a.get("name"):
            self.names.add(a["name"])
        item = {"tag": tag, "type": a.get("type", "text").lower() if tag == "input" else tag, "id": a.get("id", ""), "name": a.get("name", ""), "attrs": a}
        if "data-esign-bind" in a:
            self.binds.append(item)
        if "data-esign-attach" in a:
            self.attaches.append(item)
        if "data-esign-send" in a:
            self.sends.append(item)
        if "data-esign-read-as" in a:
            self.readers.append(item)
        if "data-esign-read" in a:
            self.reads.append(item)

    handle_startendtag = handle_starttag


def _parse(source):
    page = _Page()
    try:
        page.feed(source)
        page.close()
    except Exception:   # malformed markup: what could not be read is simply not counted
        pass
    return page


def _selector_problems(value, page, what):
    parts = [p.strip() for p in (value or "").split(",") if p.strip()]
    if not parts:
        return [f"{what}: informe o campo (use o id ou o name)"]
    if len(parts) > 6:
        return [f"{what}: no máximo 6 campos"]
    out = []
    for part in parts:
        if SELECTOR_ID_RE.match(part):
            ok = part[1:] in page.ids
        else:
            by_name = SELECTOR_NAME_RE.match(part)
            ok = bool(by_name) and by_name.group(1) in page.names
        if not ok:
            out.append(f"{what}: o campo {part[:40]} não existe na página")
    return out


def _page_problems(rel, page, templates):
    p = []
    where = f"{rel}: "
    if len(page.sends) != 1:
        p.append(where + ("falta o botão que envia o documento (data-esign-send)" if not page.sends else f"há {len(page.sends)} botões de envio; deve haver só um"))
    send = page.sends[0]["attrs"] if page.sends else {}
    template = None
    if page.sends:
        tid = send.get("data-esign-send", "")
        template = templates.get(tid) if TEMPLATE_ID_RE.match(tid) else None
        if template is None:
            p.append(where + "o botão de envio aponta para um modelo que não existe neste site")
    elif len(templates) == 1:
        template = next(iter(templates.values()))   # no button yet: with a single template on the site, the markers can already be checked against it
    if template is None:
        template = {"fields": []}
        check_markers = False
    else:
        check_markers = True
    keys = {f["key"] for f in template.get("fields", []) if isinstance(f, dict) and isinstance(f.get("key"), str)}
    need = {f["key"] for f in template.get("fields", []) if isinstance(f, dict) and isinstance(f.get("key"), str) and f.get("required", True)}
    bound = set()
    for b in page.binds:
        a = b["attrs"]
        key = a.get("data-esign-bind", "")
        fixed = bool(a.get("data-esign-value", "").strip())
        if not KEY_RE.match(key):
            p.append(where + f"o marcador “{key[:40]}” não é válido (letras maiúsculas, números e _)")
            continue
        if check_markers and key not in keys:
            p.append(where + f"o campo liga ao marcador {key}, que o modelo não tem")
            continue
        if b["type"] == "file":
            p.append(where + f"o marcador {key} está ligado a um campo de arquivo; use data-esign-attach")
            continue
        if not fixed and not (b["tag"] in FIELD_TAGS and (b["id"] or b["name"])):
            p.append(where + f"o marcador {key} está ligado a algo que não é um campo com id ou name e não tem valor fixo")
            continue
        if a.get("data-esign-case", "") not in ("", "upper"):
            p.append(where + f"data-esign-case de {key} só aceita upper")
        if "data-esign-when" in a and not WHEN_RE.match(a["data-esign-when"]):
            p.append(where + f"data-esign-when de {key} não é válido")
        bound.add(key)
    for key in sorted(need - bound) if check_markers else []:
        p.append(where + f"o marcador {key} do modelo está sem campo e sem valor fixo")
    for r in page.readers:
        kind = r["attrs"].get("data-esign-read-as", "")
        if r["type"] != "file" or r["tag"] != "input":
            p.append(where + f"data-esign-read-as precisa estar em um campo de arquivo (input type=file)")
        elif kind not in READ_TYPES:
            p.append(where + f"não sei ler documentos do tipo “{kind[:20]}” (use {', '.join(READ_TYPES)})")
    readable = {t: set(v[1]) for t, v in READ_TYPES.items()}
    for r in page.reads:
        if r["tag"] not in FIELD_TAGS or r["type"] in ("file", "checkbox", "radio"):
            p.append(where + "data-esign-read só vale em campos de texto, lista ou área de texto")
            continue
        for entry in [e.strip() for e in r["attrs"].get("data-esign-read", "").split(",") if e.strip()]:
            kind, _, name = entry.partition(".")
            if name not in readable.get(kind, set()):
                p.append(where + f"a leitura “{entry[:40]}” não existe (use tipo.campo, por exemplo cnh.nome)")
    if page.reads and not page.readers:
        p.append(where + "há campos com data-esign-read, mas nenhum campo de arquivo com data-esign-read-as")
    seen = set()
    for f in page.attaches:
        a = f["attrs"]
        name = a.get("data-esign-attach", "")
        if f["type"] != "file" or f["tag"] != "input":
            p.append(where + f"o anexo “{name[:30]}” precisa estar em um campo de arquivo (input type=file)")
        elif not ATTACH_RE.match(name):
            p.append(where + f"o nome do anexo “{name[:30]}” não é válido (minúsculas, números e _)")
        elif name in seen:
            p.append(where + f"há dois campos para o anexo {name}")
        elif "data-esign-when" in a and not WHEN_RE.match(a["data-esign-when"]):
            p.append(where + f"data-esign-when do anexo {name} não é válido")
        seen.add(name)
    if not page.sends:
        return p
    mode_from = send.get("data-esign-mode-from", "")
    if mode_from:
        p.extend(where + x for x in _selector_problems(mode_from, page, "o campo que diz o modo da página"))
    elif any("data-esign-when" in x["attrs"] for x in page.binds + page.attaches):
        p.append(where + "data-esign-when precisa de data-esign-mode-from no botão de envio")
    for attr, what in (("data-esign-consent", "a caixa de autorização"), ("data-esign-message", "o lugar das mensagens")):
        if send.get(attr):
            p.extend(where + x for x in _selector_problems(send[attr], page, what))
    p.extend(where + x for x in _selector_problems(send.get("data-esign-name-from", ""), page, "o nome de quem assina"))
    p.extend(where + x for x in _selector_problems(send.get("data-esign-email-from", ""), page, "o e-mail de quem assina"))
    return p


def verify(files, templates):
    """-> {"ok": bool, "problems": [text], "pages": [pages that declare wiring]}.

    ``files`` maps page names to their text; ``templates`` is the site's list of ``{"id", "fields": [{"key", "required"}]}``. A page that
    declares nothing is not checked (the pages written before this existed keep working as they are)."""
    by_id = {t.get("id"): t for t in templates or [] if isinstance(t, dict)}
    problems, pages = [], []
    for rel in sorted(files):
        if not rel.lower().endswith(".html"):
            continue
        source = mask_platform_block(files[rel] or "")
        if not any(w in source for w in ("data-esign-bind", "data-esign-attach", "data-esign-send", "data-esign-read")):
            continue
        page = _parse(source)
        if not (page.binds or page.attaches or page.sends or page.readers or page.reads):
            continue
        pages.append(rel)
        problems.extend(_page_problems(rel, page, by_id))
    return {"ok": not problems, "problems": problems[:MAX_PROBLEMS], "pages": pages}


def new_problems(before, after):
    """The problems of ``after`` that ``before`` did not have: an edit is only refused for what it broke, not for what was already so."""
    known = set(before.get("problems", []))
    return [p for p in after.get("problems", []) if p not in known]


def _field_ref(item):
    return "#" + item["id"] if item["id"] else f"[name={item['name']}]" if item["name"] else ""


def describe(files, templates=None):
    """What the pages already declare, for the AI's inventory: per page the bindings, attachments, readers, send button, every file field
    (wired or not), and what is still open. Short on purpose: it goes into the prompt."""
    pages = {}
    for rel in sorted(files):
        if not rel.lower().endswith(".html"):
            continue
        source = mask_platform_block(files[rel] or "")
        if "<input" not in source.lower() and "data-esign-" not in source:
            continue
        page = _parse(source)
        info = {}
        if page.binds:
            info["bindings"] = [{k: v for k, v in {"field": "(texto fixo)" if b["attrs"].get("data-esign-value") else _field_ref(b), "key": b["attrs"].get("data-esign-bind", ""),
                                                   "upper": b["attrs"].get("data-esign-case") == "upper" or None, "when": b["attrs"].get("data-esign-when") or None}.items() if v}
                                for b in page.binds[:60]]
        if page.attaches:
            info["attachments"] = [{k: v for k, v in {"field": _field_ref(f), "name": f["attrs"].get("data-esign-attach", ""), "when": f["attrs"].get("data-esign-when") or None}.items() if v}
                                   for f in page.attaches[:10]]
        if page.sends:
            a = page.sends[0]["attrs"]
            info["send"] = {k: v for k, v in {"button": ("#" + page.sends[0]["id"]) if page.sends[0]["id"] else "", "template_id": a.get("data-esign-send", ""),
                                              "name_from": a.get("data-esign-name-from", ""), "email_from": a.get("data-esign-email-from", ""),
                                              "mode_from": a.get("data-esign-mode-from", "")}.items() if v}
        if page.readers:
            info["readers"] = [{"field": _field_ref(r), "reads_as": r["attrs"].get("data-esign-read-as", "")} for r in page.readers[:6]]
        files_here = [x for x in _file_inputs(source)]
        if files_here:
            info["file_fields"] = files_here[:10]
        if info:
            pages[rel] = info
    out = {"pages": pages}
    if templates is not None:
        result = verify(files, templates)
        out["open"] = result["problems"][:8]
    return out


def _file_inputs(source):
    page = _FileFinder()
    try:
        page.feed(source)
        page.close()
    except Exception:
        pass
    return page.found


class _FileFinder(html.parser.HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.found = []

    def handle_starttag(self, tag, attrs):
        a = {k: (v or "") for k, v in attrs}
        if tag == "input" and a.get("type", "").lower() == "file" and (a.get("id") or a.get("name")):
            self.found.append({"field": "#" + a["id"] if a.get("id") else f"[name={a['name']}]", "attach": a.get("data-esign-attach", "") or None, "reads_as": a.get("data-esign-read-as", "") or None,
                               "required": "required" in a or None})

    handle_startendtag = handle_starttag
