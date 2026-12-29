"""The short agent loop for the AI customizer (openspec: ai-agent-loop).

The one-call agent picks a tool from pre-selected excerpts and stops. This one can look first (``search_in_files``,
``read_range``), ask the owner a short question (``ask_user``), chain a few edits, and stops at a PREVIEW: nothing is published
until the owner confirms.

How it stays safe and simple:
* the loop runs on a COPY of the site (same domain name, releases off), so every edit tool works exactly as it does on the real
  site; the preview is the difference between the copy and the original;
* a session on disk keeps the conversation and the chosen edits (never the copy), for 15 minutes;
* confirming replays the same edits on the real site after checking that it did not change meanwhile, with a copy kept for undo.
"""

from __future__ import annotations

import contextlib
import hashlib
import json
import os
import re
import secrets
import shutil
import tempfile
import time

import effect_check
import llm_adapter
import site_fields
import site_locate

SESSION_TTL = 900
UNDO_LIMIT_BYTES = 20 * 1024 * 1024
MAX_SEARCH_RESULTS = 20
WIDE_RESULTS = 4        # the first results come with enough code around them to edit from, saving a read_range each
WIDE_SNIPPET = 220
NARROW_SNIPPET = 70
MAX_READ_CHARS = 4000
MAX_TOOL_RESULT = 6000
PREVIEW_CHARS = 600
MAX_PREVIEW_FILES = 10
_TOKEN_RE = re.compile(r"^[A-Za-z0-9_-]{20,64}$")

TEMPLATE_EDITS = ("change_header_color", "change_header_text", "set_text", "update_item", "add_menu_entry", "remove_menu_entry", "replace_in_file")
WIRING_EDITS = ("set_esign_binding", "set_esign_attachment", "set_esign_send", "set_document_reading")
UPLOADED_EDITS = ("replace_in_file", "insert_in_file", "set_esign_prefill") + WIRING_EDITS

READ_TOOLS = {
    "search_in_files": {
        "description": "Procura um texto (sem diferenciar maiusculas e acentos) ou, com regex=true, uma expressao regular simples nos arquivos do site, INCLUSIVE dentro de scripts. So le. Devolve ate 20 resultados com o arquivo, a posicao e um trecho curto.",
        "schema": {
            "type": "object", "required": ["query"],
            "properties": {
                "query": {"type": "string", "description": "Texto ou expressao a procurar (ate 120 caracteres)"},
                "regex": {"type": "boolean"},
                "file": {"type": "string", "description": "Limitar a este arquivo (opcional)"},
            },
            "additionalProperties": False,
        },
    },
    "read_range": {
        "description": "Le um trecho de um arquivo do site, inclusive de scripts. So le. Ate 4000 caracteres por chamada; use a posicao devolvida por search_in_files.",
        "schema": {
            "type": "object", "required": ["file", "start"],
            "properties": {
                "file": {"type": "string"},
                "start": {"type": "integer", "minimum": 0},
                "length": {"type": "integer", "minimum": 1, "maximum": MAX_READ_CHARS},
            },
            "additionalProperties": False,
        },
    },
}

READ_TOOLS["outline_file"] = {
    "description": "Resumo de UM arquivo grande, sem ler o texto todo: tamanho, numero de linhas, formularios, campos (id, name, tipo), botoes, blocos <script> (com o tamanho de cada um) e os atributos data-esign-* ja existentes, cada um com a linha. So le. Use antes de editar uma pagina com mais de alguns KB; depois leia o que interessa com `read_lines`.",
    "schema": {"type": "object", "required": ["file"], "properties": {"file": {"type": "string"}}, "additionalProperties": False},
}
READ_TOOLS["read_lines"] = {
    "description": "Le uma faixa de linhas de um arquivo (numeradas a partir de 1; ate 80 linhas e 4000 caracteres por chamada; linhas enormes, como dados em base64, vem cortadas). So le. Use os numeros de linha de `outline_file` ou `search_in_files`.",
    "schema": {"type": "object", "required": ["file", "from_line"],
               "properties": {"file": {"type": "string"}, "from_line": {"type": "integer", "minimum": 1},
                              "to_line": {"type": "integer", "minimum": 1}},
               "additionalProperties": False},
}
MAX_READ_LINES = 80
LONG_LINE = 400
OUTLINE_CAPS = {"fields": 40, "buttons": 20, "scripts": 15, "esign": 40, "forms": 10}

CONTROL_TOOLS = {
    "ask_user": {
        "description": "Faz UMA pergunta curta ao dono do site quando falta uma informacao que so ele sabe, com 2 a 4 opcoes de resposta. Nada e alterado ate ele responder.",
        "schema": {
            "type": "object", "required": ["question", "options"],
            "properties": {
                "question": {"type": "string", "maxLength": 300},
                "options": {"type": "array", "minItems": 2, "maxItems": 4, "items": {"type": "string", "maxLength": 80}},
            },
            "additionalProperties": False,
        },
    },
    "finish": {
        "description": "Encerra o pedido depois das edicoes feitas. O dono vera uma previa e decidira se aplica.",
        "schema": {
            "type": "object", "required": ["summary"],
            "properties": {"summary": {"type": "string", "maxLength": 300, "description": "O que foi feito, em pt-BR"}},
            "additionalProperties": False,
        },
    },
}

LOOP_PROMPT = """

Voce trabalha em um ciclo curto, com poucos passos:
- Antes de editar, se o texto ou o trecho citado nao estiver nos `excerpts`, use `search_in_files` e `read_range` (eles leem tambem dentro de scripts: rotulos e comportamentos muitas vezes ficam la).
- Faca as edicoes com as ferramentas de edicao; se uma falhar, leia a mensagem de erro e corrija. Pode encadear poucas edicoes.
- Quando terminar, chame `finish`. Nada vai ao ar: o dono ve uma previa e confirma.
- Se faltar uma informacao que so o dono sabe (qual de dois campos, qual texto), use `ask_user` com 2 a 4 opcoes. Nao pergunte o que voce mesmo pode descobrir lendo.
- Para trocar um trecho de codigo, copie `old` EXATAMENTE do resultado de `search_in_files` ou `read_range` (espacos, recuos e quebras de linha inclusos). Nao procure texto que voce apenas imagina que existe: busque pelo NOME que o usuario citou (por exemplo `WEBHOOK_URL`) e leia em volta.
- Prefira trocas CURTAS, de uma linha so (por exemplo `payload.x=await f();`), a copiar um bloco de varias linhas: quebras de linha e recuos sao a principal causa de `old` que nao confere. Para acrescentar campos a um objeto ou a uma sequencia de comandos, troque a linha que voce ja leu por ela mesma seguida do que falta.
- Leia trechos grandes de uma vez (1500 caracteres ou mais) em vez de varios pequenos que se sobrepoem: voce tem poucos passos. Uma busca ja devolve o codigo em volta dos primeiros resultados; nao leia de novo o que ela mostrou.
- Nomes de variaveis, constantes, ids e funcoes citados pelo usuario ficam no codigo, muitas vezes dentro de `<script>`: procure-os com `search_in_files` ANTES de concluir que nao existem. Nunca diga que nao tem acesso ao codigo: voce tem, com `search_in_files` e `read_range`.
- Use `noop` com um motivo curto so quando o pedido nao puder ser atendido.

Paginas que geram e enviam um documento (procuracao, contrato, termo) para assinar:
- Se o inventario traz `esign.templates` (modelos do site), NAO escreva codigo de envio, de Word ou de leitura de arquivo: a plataforma ja faz isso. Voce so DECLARA as ligacoes, nesta ordem, com as ferramentas `set_esign_binding` (campo da pagina ou texto fixo -> marcador do modelo; uma chamada por marcador), `set_esign_attachment` (campo de arquivo -> anexo da ficha), `set_document_reading` (opcional: ler CNH, CRLV, cartao CNPJ ou QSA e preencher campos) e, por ultimo, `set_esign_send` (o botao que envia). Copie `template_id`, os marcadores e os campos EXATAMENTE de `esign.templates` e `page_fields`; `esign.wiring` mostra o que ja esta ligado e `open` o que falta.
- Se o pedido e gerar ou enviar um documento para assinar e `esign.templates` esta VAZIO (o site nao tem modelo) e a pagina nao monta sozinha um arquivo Word ou PDF de verdade, NAO escreva codigo que invente o documento nem que mande dados soltos ao endereco de assinatura: use `noop` dizendo que falta cadastrar o modelo do documento na aba Assinatura do painel. Se `esign.templates` tem VARIOS modelos e o pedido nao diz qual usar, pergunte com `ask_user` (as opcoes sao os nomes dos modelos).
- NUNCA invente nem deduza um dado de pessoa: nome do procurador, poderes, estado civil, UF, valor, prazo, qualquer texto fixo. So use `fixed_value` com palavras que o dono escreveu no pedido ou na resposta a uma pergunta; deduzir da pagina (por exemplo o estado a partir do endereco) conta como inventar. Se um marcador obrigatorio nao tem campo na pagina e o dono nao disse o valor, PERGUNTE com `ask_user` (opcoes como "Pedir este dado num campo da pagina" e "Deixar em branco") antes de ligar; se ele escolher o campo, acrescente-o com `insert_in_file`. A ferramenta recusa um texto fixo que o dono nao disse.
- Se a pagina nao tem o campo de um marcador obrigatorio, acrescente o campo com `insert_in_file` (um `<input id=...>` com rotulo) ANTES de liga-lo; se nao souber o valor de um marcador (ex. quem e o procurador), pergunte ao dono com `ask_user` ou use `fixed_value` se ele disse o texto.
- Cada ferramenta de ligacao responde o que AINDA falta. So chame `finish` quando a resposta disser que a ligacao esta completa; se `finish` vier cedo demais, voce recebe a lista do que falta e continua.
- Em paginas grandes (muitos KB), use `outline_file` para ver formularios, campos, botoes e scripts com a linha de cada um, e `read_lines` para ler so o trecho que interessa, em vez de varrer o arquivo.
- Se o dono pedir para enviar o documento a um endereco externo (um site ou API de terceiros), NAO recuse o pedido todo: faca a ligacao normalmente, que envia para o proprio site, e diga no resumo de `finish` que o envio vai sempre para a plataforma e que o endereco pedido nao foi usado.
- Nos argumentos das ferramentas (`old`, `new`, `content`, `anchor`) escreva o HTML CRU: aspas duplas normais (id="rg"), sem barra invertida antes das aspas e sem escapar nada. Um campo acrescentado deve ter `id` e `name` iguais (ex. `<input id="rg" name="rg">`) e um `<label for="rg">`.
- Nunca informe enderecos: o envio vai sempre para o site. Nunca escreva marcadores entre chaves duplas no codigo da pagina. A leitura de documentos so funciona depois que o dono a liga no painel: se voce usou `set_document_reading`, diga isso no resumo de `finish`."""


# --------------------------------------------------------------------------- #
# Configuration
# --------------------------------------------------------------------------- #
def enabled() -> bool:
    return os.environ.get("LLM_AGENT_LOOP", "true").strip().lower() not in ("false", "0", "off", "no")


def _number(name: str, default: float, low: float, high: float) -> float:
    try:
        return max(low, min(high, float(os.environ.get(name, default))))
    except ValueError:
        return default


# A request that wires a page to a document (model, fields, attachments, button) needs more turns than a text swap. It starts with the
# ordinary limits and moves to the larger ones when the model makes its first wiring edit; the larger limits are never lower than the
# ordinary ones. Both are set in the environment (openspec: ai-edit-reaches-desmultado-quality).
def max_steps(composite: bool = False) -> int:
    ordinary = int(_number("LLM_AGENT_MAX_STEPS", 12, 1, 20))
    return max(ordinary, int(_number("LLM_AGENT_WIRING_MAX_STEPS", 36, 1, 40))) if composite else ordinary


def max_usd(composite: bool = False) -> float:
    ordinary = _number("LLM_AGENT_MAX_USD", 0.15, 0.001, 100)
    return max(ordinary, _number("LLM_AGENT_WIRING_MAX_USD", 0.80, 0.001, 100)) if composite else ordinary


def max_seconds(composite: bool = False) -> float:
    ordinary = _number("LLM_AGENT_MAX_SECONDS", 100, 5, 3600)
    return max(ordinary, _number("LLM_AGENT_WIRING_MAX_SECONDS", 200, 5, 3600)) if composite else ordinary


def turn_timeout() -> float:
    """Seconds one model turn may take. The single-shot interpreter answers with one short call and 10 s is plenty; a turn of the loop carries
    the whole catalog and the conversation, and a provider can need several times that (Haiku did, on the first turn of a big page)."""
    return max(5.0, min(120.0, _number("LLM_AGENT_TURN_TIMEOUT_SECONDS", 45, 5, 120)))


def _output_root(site_dir: str) -> str:
    return os.path.dirname(os.path.realpath(site_dir))


def _sessions_dir(site_dir: str) -> str:
    return os.environ.get("AGENT_STATE_DIR") or os.path.join(_output_root(site_dir), ".agent-sessions")


def _undo_dir(site_dir: str) -> str:
    base = os.environ.get("AGENT_STATE_DIR")
    root = os.path.join(base, ".undo") if base else os.path.join(_output_root(site_dir), ".agent-undo")
    return os.path.join(root, os.path.basename(os.path.realpath(site_dir)))


def _error(message: str, code: str = "not_understood", specific: bool = True):
    import site_agent
    if code == "not_understood":
        return site_agent.not_understood(message, specific=specific)
    err = site_agent.CustomizationError(message)
    err.code = code
    return err


# --------------------------------------------------------------------------- #
# Sessions (on disk, 15 minutes)
# --------------------------------------------------------------------------- #
def _session_path(site_dir: str, token: str) -> str:
    if not _TOKEN_RE.match(token or ""):
        raise _error("sessão inválida; repita o pedido", code="session")
    return os.path.join(_sessions_dir(site_dir), token + ".json")


def _sweep(site_dir: str) -> None:
    root = _sessions_dir(site_dir)
    try:
        names = os.listdir(root)
    except OSError:
        return
    now = time.time()
    for name in names:
        path = os.path.join(root, name)
        try:
            if now - os.path.getmtime(path) > SESSION_TTL:
                os.unlink(path)
        except OSError:
            pass


def _save(site_dir: str, session: dict) -> None:
    root = _sessions_dir(site_dir)
    os.makedirs(root, mode=0o700, exist_ok=True)
    path = os.path.join(root, session["token"] + ".json")
    tmp = path + ".tmp"
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as fh:
        json.dump(session, fh, ensure_ascii=False)
    os.replace(tmp, path)


def _load(site_dir: str, token: str, status: str) -> dict:
    path = _session_path(site_dir, token)
    try:
        with open(path, encoding="utf-8") as fh:
            session = json.load(fh)
    except (OSError, ValueError):
        raise _error("a sessão expirou ou não existe; repita o pedido", code="session")
    if time.time() - session.get("created", 0) > SESSION_TTL:
        _drop(site_dir, token)
        raise _error("a sessão expirou; repita o pedido", code="session")
    if session.get("domain") != os.path.basename(os.path.realpath(site_dir)):
        raise _error("sessão inválida; repita o pedido", code="session")
    if session.get("status") != status:
        raise _error("essa etapa já foi concluída; repita o pedido", code="session")
    return session


def _drop(site_dir: str, token: str) -> None:
    try:
        os.unlink(_session_path(site_dir, token))
    except (OSError, Exception):
        pass


# --------------------------------------------------------------------------- #
# Working copy, hashes, previews
# --------------------------------------------------------------------------- #
def _visible_files(root: str) -> dict[str, bytes]:
    """Every regular file of a site (symlinks and dot-directories skipped), as bytes."""
    out: dict[str, bytes] = {}
    root = os.path.realpath(root)
    for dirpath, dirs, names in os.walk(root):
        dirs[:] = [d for d in dirs if not d.startswith(".")]
        for name in names:
            path = os.path.join(dirpath, name)
            if os.path.islink(path):
                continue
            try:
                with open(path, "rb") as fh:
                    out[os.path.relpath(path, root).replace(os.sep, "/")] = fh.read()
            except OSError:
                continue
    return out


def site_hash(site_dir: str) -> str:
    h = hashlib.sha256()
    for rel, data in sorted(_visible_files(site_dir).items()):
        h.update(rel.encode() + b"\0" + hashlib.sha256(data).digest())
    return h.hexdigest()


@contextlib.contextmanager
def _working_copy(site_dir: str):
    """A copy of the site under a temporary root, with the same directory name (the domain), and no releases while it is used."""
    tmp_root = tempfile.mkdtemp(prefix="agent-copy-")
    copy = os.path.join(tmp_root, os.path.basename(os.path.realpath(site_dir)))
    saved = {k: os.environ.get(k) for k in ("RELEASES_ENABLED", "SS_FENCE_OWNER", "SS_FENCE_KEY", "SS_FENCE_TOKEN")}
    try:
        shutil.copytree(os.path.realpath(site_dir), copy, symlinks=False, ignore=shutil.ignore_patterns(".*"))
        os.environ["RELEASES_ENABLED"] = "false"
        yield copy
    finally:
        for key, value in saved.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value
        shutil.rmtree(tmp_root, ignore_errors=True)


def _snippet(text: str, start: int, end: int) -> str:
    return text[start:end][:PREVIEW_CHARS]


_PLATFORM_MARK = "<!--esign-platform-block-->"


def _split_platform_block(text: str) -> tuple[str, str]:
    """(the page without the platform's signature block, the block). The block is rewritten by the platform after an edit (its own button
    leaves when the owner marks one), often far from the edit; compared whole with the rest it would stretch the changed span across the
    file and hide the owner's real edit behind a 600-character cut."""
    found = site_fields._BLOCK_RE.search(text)
    if not found:
        return text, ""
    return text[:found.start()] + _PLATFORM_MARK + text[found.end():], found.group(0)


def diff_files(before_files: dict[str, bytes], after_files: dict[str, bytes]) -> list[dict]:
    """Per changed file: the part that changed, before and after (each cut to 600 characters). A change of the platform's own signature
    block is listed apart (kind "platform") from the change to the owner's page."""
    changes: list[dict] = []
    for rel in sorted(set(before_files) | set(after_files)):
        old, new = before_files.get(rel), after_files.get(rel)
        if old == new or rel in llm_adapter.PLATFORM_FILES:   # the platform's own files are not part of what the owner reviews
            continue
        if rel.lower().endswith(".html") and old is not None and new is not None:
            try:
                old_text, new_text = old.decode("utf-8"), new.decode("utf-8")
            except UnicodeDecodeError:
                old_text = new_text = None
            if old_text is not None:
                old_page, old_block = _split_platform_block(old_text)
                new_page, new_block = _split_platform_block(new_text)
                if (old_block or new_block) and old_block != new_block:
                    if old_page != new_page:
                        changes += diff_files({rel: old_page.encode()}, {rel: new_page.encode()})
                    changes.append({"file": rel, "kind": "platform", "before": old_block[:PREVIEW_CHARS], "after": new_block[:PREVIEW_CHARS]})
                    continue
        if len(changes) >= MAX_PREVIEW_FILES:
            changes.append({"file": "…", "kind": "more", "before": "", "after": ""})
            break
        try:
            old_t = old.decode("utf-8") if old is not None else ""
            new_t = new.decode("utf-8") if new is not None else ""
        except UnicodeDecodeError:
            changes.append({"file": rel, "kind": "binary", "before": "", "after": ""})
            continue
        prefix = 0
        limit = min(len(old_t), len(new_t))
        while prefix < limit and old_t[prefix] == new_t[prefix]:
            prefix += 1
        suffix = 0
        while suffix < limit - prefix and old_t[len(old_t) - 1 - suffix] == new_t[len(new_t) - 1 - suffix]:
            suffix += 1
        pad = 60
        a = max(0, prefix - pad)
        changes.append({
            "file": rel,
            "kind": "created" if old is None else "deleted" if new is None else "changed",
            "before": _snippet(old_t, a, len(old_t) - suffix + pad),
            "after": _snippet(new_t, a, len(new_t) - suffix + pad),
        })
    return changes


def preview_changes(original: str, copy: str) -> list[dict]:
    """The net difference between the original site and the working copy."""
    return diff_files(_visible_files(original), _visible_files(copy))


MAX_PREVIEW_HUNKS = 30
MAX_HISTORY_HUNKS = 30


def _add_hunks(session: dict, hunks: list[dict]) -> None:
    """What ONE edit changed, kept in the session. A file edited in two far apart places must show both: diffing the whole copy against
    the original would show a single span, cut at 600 characters, and the owner could confirm something never shown."""
    kept = session.setdefault("hunks", [])
    for hunk in hunks:
        if len(kept) >= MAX_PREVIEW_HUNKS:
            if not kept or kept[-1].get("kind") != "more":
                kept.append({"file": "…", "kind": "more", "before": "", "after": ""})
            return
        kept.append(hunk)


# --------------------------------------------------------------------------- #
# Read tools
# --------------------------------------------------------------------------- #
def _readable(site_dir: str) -> dict[str, str]:
    files = llm_adapter._read_static_files(site_dir)
    return {rel: (site_fields.mask_platform_block(text) if rel.lower().endswith(".html") else text) for rel, text in files.items()}


_NESTED_QUANTIFIER = re.compile(r"\([^)]*[+*][^)]*\)\s*[+*{]")


def tool_search(site_dir: str, args: dict) -> str:
    query = str(args.get("query") or "")
    if not query.strip():
        return "erro: informe o que procurar"
    if len(query) > 120:
        return "erro: a busca passa de 120 caracteres"
    only = args.get("file")
    files = _readable(site_dir)
    if only:
        files = {rel: text for rel, text in files.items() if rel == only}
        if not files:
            return f"erro: arquivo {only!r} não encontrado"
    results: list[dict] = []
    more = False
    if args.get("regex"):
        if _NESTED_QUANTIFIER.search(query):
            return "erro: expressão regular complexa demais; simplifique"
        try:
            pattern = re.compile(query, re.I)
        except re.error as exc:
            return f"erro: expressão regular inválida ({exc})"
        spans = lambda text: ((m.start(), m.end()) for m in pattern.finditer(text))   # noqa: E731
        haystack = lambda text: text   # noqa: E731
    else:
        needle = site_locate.normalize(query)
        def spans(text):   # noqa: E306
            pos = text.find(needle)
            while pos != -1:
                yield pos, pos + len(needle)
                pos = text.find(needle, pos + max(1, len(needle)))
        haystack = site_locate.normalize
    started = time.monotonic()
    for rel in sorted(files):
        text = files[rel]
        for start, end in spans(haystack(text)):
            if len(results) >= MAX_SEARCH_RESULTS:
                more = True
                break
            around = WIDE_SNIPPET if len(results) < WIDE_RESULTS else NARROW_SNIPPET
            results.append({"file": rel, "start": start,
                            "snippet": " ".join(text[max(0, start - around):end + around].split())})
        if more or time.monotonic() - started > 2:
            more = more or time.monotonic() - started > 2
            break
    return json.dumps({"results": results, "more": more, "files": sorted(files)}, ensure_ascii=False)


def tool_read(site_dir: str, args: dict) -> str:
    rel = str(args.get("file") or "")
    files = _readable(site_dir)
    if rel not in files:
        return f"erro: arquivo {rel!r} não encontrado; arquivos: {sorted(files)}"
    text = files[rel]
    start = max(0, int(args.get("start") or 0))
    length = max(1, min(MAX_READ_CHARS, int(args.get("length") or 1500)))
    return json.dumps({"file": rel, "start": start, "end": min(len(text), start + length), "total": len(text),
                       "text": text[start:start + length]}, ensure_ascii=False)


_OUTLINE_TAG_RE = re.compile(r"<(form|input|select|textarea|button|a|script)\b((?:[^>\"']|\"[^\"]*\"|'[^']*')*)>", re.I)
_OUTLINE_ATTR_RE = re.compile(r"""([A-Za-z_:][\w:.-]*)\s*=\s*(?:"([^"]*)"|'([^']*)'|([^\s>]+))""")


def _line_starts(text: str) -> list[int]:
    starts = [0]
    for m in re.finditer("\n", text):
        starts.append(m.end())
    return starts


def _line_of(starts: list[int], pos: int) -> int:
    import bisect
    return bisect.bisect_right(starts, pos)


def tool_outline(site_dir: str, args: dict) -> str:
    rel = str(args.get("file") or "")
    files = _readable(site_dir)
    if rel not in files:
        return f"erro: arquivo {rel!r} não encontrado; arquivos: {sorted(files)}"
    text = files[rel]
    starts = _line_starts(text)
    out: dict = {"file": rel, "chars": len(text), "lines": len(starts)}
    longest = max((len(l) for l in text.split("\n")), default=0)
    if longest > 20000:
        out["note"] = f"há linhas enormes (a maior tem {longest} caracteres), provavelmente dados embutidos; `read_lines` as corta"
    if not rel.lower().endswith(".html"):
        return json.dumps(out, ensure_ascii=False)
    forms, fields, buttons, scripts, esign = [], [], [], [], []
    for m in _OUTLINE_TAG_RE.finditer(text):
        tag, raw = m.group(1).lower(), m.group(2)
        attrs = {a.group(1).lower(): next(g for g in a.groups()[1:] if g is not None) for a in _OUTLINE_ATTR_RE.finditer(raw)}
        line = _line_of(starts, m.start())
        if tag == "script":
            end = text.lower().find("</script>", m.end())
            size = (end if end >= 0 else len(text)) - m.end()
            scripts.append({"line": line, "src": attrs.get("src", "")[:60], "chars": size})
            continue
        if tag == "form":
            forms.append({"line": line, "id": attrs.get("id", "")})
        elif tag in ("input", "select", "textarea"):
            if attrs.get("type", "text").lower() not in ("hidden", "submit", "button", "reset", "image"):
                fields.append({"line": line, "tag": tag, "id": attrs.get("id", ""), "name": attrs.get("name", ""), "type": attrs.get("type", tag)})
        elif tag in ("button", "a") and (tag == "button" or "btn" in attrs.get("class", "").split()):
            shown = " ".join(re.sub(r"<[^>]*>", "", text[m.end():m.end() + 160].split("</")[0]).split())[:40]
            buttons.append({"line": line, "id": attrs.get("id", ""), "text": shown})
        marks = {k: v[:60] for k, v in attrs.items() if k.startswith("data-esign-")}
        if marks:
            esign.append({"line": line, "tag": tag, "id": attrs.get("id", ""), **marks})
    for name, items in (("forms", forms), ("fields", fields), ("buttons", buttons), ("scripts", scripts), ("esign", esign)):
        out[name] = items[:OUTLINE_CAPS[name]]
        if len(items) > OUTLINE_CAPS[name]:
            out[name + "_more"] = len(items) - OUTLINE_CAPS[name]
    result = json.dumps(out, ensure_ascii=False)
    while len(result) > MAX_TOOL_RESULT - 200 and any(out.get(k) for k in ("esign", "buttons", "fields")):   # a very long page: drop the tail of the longest list
        longest_key = max(("esign", "buttons", "fields"), key=lambda k: len(out.get(k) or []))
        out[longest_key] = out[longest_key][:max(1, len(out[longest_key]) // 2)]
        out["truncated"] = True
        result = json.dumps(out, ensure_ascii=False)
    return result


def tool_read_lines(site_dir: str, args: dict) -> str:
    rel = str(args.get("file") or "")
    files = _readable(site_dir)
    if rel not in files:
        return f"erro: arquivo {rel!r} não encontrado; arquivos: {sorted(files)}"
    lines = files[rel].split("\n")
    first = max(1, int(args.get("from_line") or 1))
    last = int(args.get("to_line") or first + 39)
    if first > len(lines):
        return f"erro: o arquivo tem {len(lines)} linhas"
    last = min(last, first + MAX_READ_LINES - 1, len(lines))
    if last < first:
        return "erro: to_line deve ser maior ou igual a from_line"
    shown, used = [], 0
    for number in range(first, last + 1):
        line = lines[number - 1]
        if len(line) > LONG_LINE:
            line = line[:LONG_LINE] + f" […+{len(line) - LONG_LINE} caracteres]"
        if used + len(line) > MAX_READ_CHARS and shown:
            last = number - 1
            break
        used += len(line)
        shown.append(f"{number}: {line}")
    return json.dumps({"file": rel, "from_line": first, "to_line": first + len(shown) - 1, "total_lines": len(lines), "text": "\n".join(shown)}, ensure_ascii=False)


# --------------------------------------------------------------------------- #
# One model turn (Anthropic, multi-turn tool use)
# --------------------------------------------------------------------------- #
def _tools_for(kind: str) -> dict[str, dict]:
    edits = UPLOADED_EDITS if kind == "uploaded-static" else TEMPLATE_EDITS
    tools = {name: llm_adapter.TOOL_SPECS[name] for name in edits if name in llm_adapter.TOOL_SPECS}
    tools.update(READ_TOOLS)
    tools.update(CONTROL_TOOLS)
    tools["noop"] = llm_adapter.TOOL_SPECS["noop"]
    return tools


# The conversation is kept in a provider-neutral form (it is what the session file holds) and converted for each call:
#   {"role": "user", "text": ...}
#   {"role": "assistant", "text": ..., "call": {"id", "name", "args"}, "raw": <the provider's own parts, kept when it needs them>}
#   {"role": "result", "id": ..., "name": ..., "text": ..., "error": bool}
def _anthropic_messages(history: list[dict]) -> list[dict]:
    out: list[dict] = []
    for m in history:
        if m["role"] == "user":
            out.append({"role": "user", "content": m["text"]})
        elif m["role"] == "assistant":
            blocks = ([{"type": "text", "text": m["text"]}] if m.get("text") else [])
            if m.get("call"):
                blocks.append({"type": "tool_use", "id": m["call"]["id"], "name": m["call"]["name"], "input": m["call"]["args"]})
            out.append({"role": "assistant", "content": blocks or [{"type": "text", "text": "..."}]})
        else:
            block = {"type": "tool_result", "tool_use_id": m["id"], "content": m["text"][:MAX_TOOL_RESULT]}
            if m.get("error"):
                block["is_error"] = True
            out.append({"role": "user", "content": [block]})
    return out


def _google_contents(history: list[dict]) -> list[dict]:
    out: list[dict] = []
    for m in history:
        if m["role"] == "user":
            out.append({"role": "user", "parts": [{"text": m["text"]}]})
        elif m["role"] == "assistant":
            # Gemini 3 wants its own function-call part back (it carries a thought signature), so the raw parts are replayed.
            parts = m.get("raw") or ([{"text": m["text"]}] if m.get("text") else []) + ([{"functionCall": {"name": m["call"]["name"], "args": m["call"]["args"]}}] if m.get("call") else [])
            parts = parts or [{"text": "..."}]
            out.append({"role": "model", "parts": parts})
        else:
            key = "error" if m.get("error") else "result"
            out.append({"role": "user", "parts": [{"functionResponse": {"name": m["name"], "response": {key: m["text"][:MAX_TOOL_RESULT]}}}]})
    return out


def _anthropic_cached(system: str, tools: dict[str, dict], messages: list[dict]) -> tuple:
    """The same request with three cache breakpoints: the system text, the last tool (so the whole fixed part: prompt + tool catalogue) and the
    last message (so the conversation so far). The loop resends everything on every turn; what was sent a moment ago is read back at a tenth
    of the price instead of paid for again. The text and the order are untouched, so the model sees exactly what it saw without the cache."""
    mark = {"type": "ephemeral"}
    tool_list = [{"name": n, "description": s["description"], "input_schema": s["schema"]} for n, s in tools.items()]
    if tool_list:
        tool_list[-1] = {**tool_list[-1], "cache_control": mark}
    if messages:
        last = messages[-1]
        content = last["content"]
        blocks = [{"type": "text", "text": content}] if isinstance(content, str) else list(content)
        blocks[-1] = {**blocks[-1], "cache_control": mark}
        messages = messages[:-1] + [{**last, "content": blocks}]
    return [{"type": "text", "text": system, "cache_control": mark}], tool_list, messages


def _turn_anthropic(pcfg: dict, tools: dict[str, dict], history: list[dict]) -> dict:
    system, tool_list, messages = _anthropic_cached(llm_adapter.SYSTEM_PROMPT + LOOP_PROMPT, tools, _anthropic_messages(history))
    body = {
        "model": pcfg["model"],
        "max_tokens": 1500,
        "system": system,
        "tools": tool_list,
        "messages": messages,
    }
    if llm_adapter._prompts_logging_enabled():
        llm_adapter._log_prompt(pcfg, body)
    resp = llm_adapter._http_post(
        os.environ.get("LLM_ANTHROPIC_BASE_URL", "https://api.anthropic.com").rstrip("/") + "/v1/messages",   # the override is for tests
        headers={"x-api-key": pcfg["key"], "anthropic-version": "2023-06-01", "content-type": "application/json"},
        json_body=body, timeout=turn_timeout(),
    )
    if resp.status_code >= 400:
        raise llm_adapter._http_failure("anthropic", resp.status_code)
    data = resp.json()
    usage = data.get("usage", {}) or {}
    content = data.get("content", []) or []
    text = " ".join(b.get("text", "") for b in content if b.get("type") == "text").strip()
    use = next((b for b in content if b.get("type") == "tool_use"), None)
    call = {"id": use.get("id", ""), "name": use.get("name"), "args": use.get("input") or {}} if use else None
    # Cached input is billed apart: writing it costs 1.25x, reading it back 0.1x. Both are folded into "tokens in" at their price weight, so the
    # cost estimate (and the budget that follows it) is true with the cache on, not flattered by it.
    billed_in = (int(usage.get("input_tokens", 0)) + 1.25 * int(usage.get("cache_creation_input_tokens", 0) or 0)
                 + 0.1 * int(usage.get("cache_read_input_tokens", 0) or 0))
    return {"text": text, "call": call, "raw": None, "tokens_in": int(round(billed_in)), "tokens_out": int(usage.get("output_tokens", 0))}


def _turn_google(pcfg: dict, tools: dict[str, dict], history: list[dict]) -> dict:
    body = {
        "systemInstruction": {"parts": [{"text": llm_adapter.SYSTEM_PROMPT + LOOP_PROMPT}]},
        "tools": [{"functionDeclarations": [
            {"name": n, "description": s["description"], "parameters": llm_adapter.gemini_schema(s["schema"])} for n, s in tools.items()]}],
        "contents": _google_contents(history),
        "generationConfig": {"maxOutputTokens": 1500},
    }
    if llm_adapter._prompts_logging_enabled():
        llm_adapter._log_prompt(pcfg, body)
    base = os.environ.get("LLM_GEMINI_BASE_URL", "https://generativelanguage.googleapis.com").rstrip("/")   # the override is for tests
    resp = llm_adapter._http_post(
        f"{base}/v1beta/models/{pcfg['model']}:generateContent",
        headers={"x-goog-api-key": pcfg["key"], "content-type": "application/json"},   # the key goes in a header, never in the URL
        json_body=body, timeout=turn_timeout(),
    )
    if resp.status_code >= 400:
        raise llm_adapter._gemini_failure(resp)
    data = resp.json()
    usage = data.get("usageMetadata", {}) or {}
    candidates = data.get("candidates", []) or []
    parts = ((candidates[0].get("content", {}) or {}).get("parts", []) or []) if candidates else []
    text = " ".join(p.get("text", "") for p in parts if "text" in p and not p.get("thought")).strip()
    fc = next((p for p in parts if p.get("functionCall")), None)
    call = {"id": "g_" + secrets.token_hex(6), "name": fc["functionCall"].get("name"), "args": fc["functionCall"].get("args") or {}} if fc else None
    return {"text": text, "call": call, "raw": parts if fc else None,
            "tokens_in": int(usage.get("promptTokenCount", 0)), "tokens_out": int(usage.get("candidatesTokenCount", 0))}


_TURNS = {"anthropic": _turn_anthropic, "google": _turn_google}


def _retry_delays() -> list[float]:
    """Seconds to wait before each retry of a transient provider failure (429, 5xx, network)."""
    raw = os.environ.get("LLM_AGENT_RETRY_SECONDS", "3,8,15")
    try:
        return [max(0.0, float(x)) for x in raw.split(",") if x.strip() != ""]
    except ValueError:
        return [3.0, 8.0, 15.0]


EXHAUSTED_SECONDS = 600


def _cooldown_path() -> str:
    explicit = os.environ.get("LLM_PROVIDER_COOLDOWN_PATH", "").strip()
    if explicit:
        return explicit
    budget = os.environ.get("LLM_BUDGET_STATE_PATH", "").strip()
    return os.path.join(os.path.dirname(budget), "llm_provider_cooldown.json") if budget else ""


def _read_cooldowns() -> dict:
    path = _cooldown_path()
    try:
        with open(path, encoding="utf-8") as fh:
            data = json.load(fh)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _remember_exhausted(provider: str) -> None:
    """A provider whose daily quota is gone is left out for a few minutes. Each request is a new process, so the memory is a small file."""
    path = _cooldown_path()
    if not path:
        return
    data = {k: v for k, v in _read_cooldowns().items() if isinstance(v, (int, float)) and v > time.time()}
    data[provider] = time.time() + EXHAUSTED_SECONDS
    try:
        tmp = f"{path}.{os.getpid()}.tmp"
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(data, fh)
        os.replace(tmp, path)
    except OSError:
        pass   # only an optimisation: without it each request pays one quick refusal


def _turn(pcfg: dict, tools: dict[str, dict], history: list[dict], deadline: float | None = None) -> dict:
    """One model turn. A provider that answers 429 or 5xx (or is unreachable) is asked again after a short wait, as long as the request's
    time budget allows: the loop makes several calls in a row, which is exactly when a per-minute limit bites. Bad keys or settings are
    not retried."""
    delays = _retry_delays()
    attempt = 0
    while True:
        try:
            return _TURNS[pcfg["provider"]](pcfg, tools, history)
        except llm_adapter.LLMUnavailable as exc:
            if getattr(exc, "exhausted", False):
                _remember_exhausted(pcfg["provider"])
                raise
            if exc.reason not in ("server", "unreachable") or attempt >= len(delays):
                raise
            wait = delays[attempt]
            if deadline is not None and time.monotonic() + wait > deadline:
                raise
            attempt += 1
            time.sleep(wait)


def _whitespace_insensitive_match(text: str, old: str) -> list[str]:
    """The pieces of ``text`` that equal ``old`` when every run of white space counts as one."""
    words = old.split()
    if len(words) < 2:
        return []
    pattern = r"\s+".join(re.escape(w) for w in words)
    return [m.group(0) for m in re.finditer(pattern, text)][:3]


def _edit_failure_for_the_model(copy: str, name: str, args: dict, exc: Exception) -> str:
    """What the model is told when an edit is refused. The message meant for the owner ("quote the exact text") does not help a model:
    it needs to know WHY the text was not found, and, when only the spaces differ, the exact text to use."""
    base = f"erro: {exc}"
    if name != "replace_in_file" or getattr(exc, "code", "") != "not_understood":
        return base
    import site_agent
    old = str(args.get("old") or "")
    text = site_agent._static_allowed_files(copy).get(str(args.get("relpath") or ""))
    if text is None:
        return f"erro: o arquivo {args.get('relpath')!r} nao existe; arquivos: {sorted(site_agent._static_allowed_files(copy))}"
    if old and old in text:
        return base   # it exists: the problem is something else (it appears more than once, or is in the platform's block)
    found = _whitespace_insensitive_match(text, old)
    if len(found) == 1:
        return ("erro: o trecho existe, mas com espacos, recuos ou quebras de linha diferentes dos que voce escreveu. "
                f"Use EXATAMENTE este texto como `old`:\n<<<\n{found[0][:1500]}\n>>>")
    if len(found) > 1:
        return "erro: o trecho aparece mais de uma vez com espacos diferentes; inclua mais texto em volta para ele ser unico."
    return ("erro: esse trecho nao existe no arquivo. Nao adivinhe: use `read_range` na posicao que `search_in_files` mostrou "
            "e copie `old` exatamente do que ele devolver.")


_SEARCHABLE_NAME = re.compile(r"""["'`“”‘’]|\b[A-Za-z]+_[A-Za-z0-9_]+|\b[A-Z][A-Z0-9]{2,}\b|\b[a-z]+[A-Z][A-Za-z]+\b|#[\w-]+|\w+\(\)""")


_LOOK_FIRST = ("O pedido cita nomes que podem estar nos arquivos, inclusive dentro de <script>. Procure-os com `search_in_files` "
               "e leia em volta com `read_range` antes de concluir.")


def _should_look_first(session: dict, instruction: str) -> bool:
    return not session.get("explored") and not session.get("nudged") and _names_to_look_for(instruction)


def _names_to_look_for(instruction: str) -> bool:
    """Does the request cite something that can be looked up in the code (a quoted text, CONSTANT_NAME, camelCase, #id, name())?"""
    return bool(_SEARCHABLE_NAME.search(instruction or ""))


def _provider(strong: bool = False, skip: tuple = (), prefer: str = "") -> dict | None:
    """The configured primary provider that has a key (Anthropic or Google); with ``strong``, the same provider on the stronger model.
    ``skip`` leaves providers out (one that just failed); ``prefer`` puts one first (the one a session already started with)."""
    candidates = [c for c in llm_adapter._providers() if c["provider"] in _TURNS and c["provider"] not in skip]
    cooling = {k for k, v in _read_cooldowns().items() if isinstance(v, (int, float)) and v > time.time()}
    rested = [c for c in candidates if c["provider"] not in cooling]
    candidates = rested or candidates   # when every provider is resting, try them anyway
    candidates.sort(key=lambda c: c["provider"] != prefer)
    for pcfg in candidates:
        if strong:
            model = os.environ.get("LLM_AGENT_STRONG_MODEL", "").strip()
            if not model:
                return None
            model = llm_adapter._model_for(pcfg["provider"], model)
            if pcfg["provider"] == "anthropic":
                model = llm_adapter._anthropic_model(model)
            return {**pcfg, "model": model, "role": "strong"}
        return pcfg
    return None


def available() -> bool:
    return enabled() and llm_adapter.is_enabled() and _provider() is not None


# --------------------------------------------------------------------------- #
# The loop
# --------------------------------------------------------------------------- #
def _tool_result(call: dict, text: str, is_error: bool = False) -> dict:
    return {"role": "result", "id": call["id"], "name": call["name"], "text": text[:MAX_TOOL_RESULT], "error": is_error}


def _finish(site_dir: str, copy: str, session: dict, summary: str) -> dict:
    net = preview_changes(site_dir, copy)
    # One entry per edit (see _add_hunks); the net difference is the fallback and tells whether anything changed at all.
    changes = session.get("hunks") or net
    if not net:
        said = " ".join((summary or "").split())[:240]
        raise _error("a IA terminou sem mudar nada no site" + (f" e disse: {said}" if said else "") + "; descreva a alteração com mais detalhes")
    session["status"] = "preview"
    session["summary"] = (summary or "alterações prontas para aplicar").strip()[:300]
    session["warnings"] = _effect_problems(site_dir, copy)   # what the owner is told when the page would not show the change
    _save(site_dir, session)
    return {"status": "preview", "session": session["token"], "changes": changes,
            "summary": session["summary"], "warnings": session["warnings"],
            "steps": session["steps"], "cost_usd": round(session["cost"], 5),
            "expires_in": SESSION_TTL}


def _drive(site_dir: str, copy: str, session: dict, pcfg: dict, kind: str, instruction: str) -> dict:
    import site_agent

    tools = _tools_for(kind)
    edit_names = set(UPLOADED_EDITS if kind == "uploaded-static" else TEMPLATE_EDITS)
    hash_id = hashlib.sha256(session["domain"].encode()).hexdigest()[:12]
    steps_here = 0
    began = time.monotonic()
    while True:
        composite = bool(session.get("wiring") or session.get("roomy"))
        deadline = began + max_seconds(composite)
        if time.monotonic() > deadline:
            raise _limit_error("o pedido demorou demais; tente de novo ou divida-o em partes menores", site_dir, copy, session)
        if steps_here >= max_steps(composite):
            raise _limit_error("o pedido ficou grande demais para uma vez só; divida-o em partes menores", site_dir, copy, session)
        if session["cost"] >= max_usd(composite):
            raise _limit_error("o pedido passou do limite de custo por alteração; divida-o em partes menores", site_dir, copy, session)
        over, reason = llm_adapter.budget_exceeded()
        if over:
            raise llm_adapter.LLMUnavailable(reason, "budget")
        started = time.monotonic()
        turn = _turn(pcfg, tools, session["messages"], deadline)
        steps_here += 1
        session["steps"] += 1
        tokens_in, tokens_out = turn["tokens_in"], turn["tokens_out"]
        cost = llm_adapter.estimate_cost(pcfg["model"], tokens_in, tokens_out, pcfg["provider"])
        session["cost"] += cost
        llm_adapter._record_spend(cost)
        text, call = turn["text"], turn["call"]
        name = call["name"] if call else None
        if name in WIRING_EDITS and not session.get("wiring"):
            session["wiring"] = True   # a composite task from here on: the larger limits apply (see max_steps)
        llm_adapter._log_usage({
            "ts": time.time(), "site_hash": hash_id, "path": "agent-loop", "provider": pcfg["provider"], "model": pcfg["model"],
            "tool": name, "ok": True, "error": None, "latency_ms": int((time.monotonic() - started) * 1000),
            "tokens_in": tokens_in, "tokens_out": tokens_out, "cost_estimate_usd": cost, "retry_count": 0,
            "schema_reject": False, "step": session["steps"], **({"task": "wiring"} if session.get("wiring") else {}),
        })
        if call is None:
            if session["edits"]:
                # A model that stops talking instead of calling `finish` is held to the same rule: a wiring that is not closed is not finished.
                open_problems = _wiring_open(site_dir, copy, bool(session.get("wiring"))) if session["edits"] else []
                if open_problems and session.get("quiet_nudges", 0) < 3:
                    session["quiet_nudges"] = session.get("quiet_nudges", 0) + 1
                    session["messages"].append({"role": "assistant", "text": text or "", "call": None})
                    session["messages"].append({"role": "user", "text": _wiring_message(open_problems)})
                    continue
                if open_problems:
                    raise _limit_error("a ligação do documento não ficou completa", site_dir, copy, session)
                reminder = _effect_hold(session, site_dir, copy)
                if reminder:
                    session["messages"].append({"role": "assistant", "text": text or "", "call": None})
                    session["messages"].append({"role": "user", "text": reminder})
                    continue
                return _finish(site_dir, copy, session, text)
            raise site_agent.noop_error(copy, instruction, {"reason": text})
        args = call["args"]
        session["messages"].append({"role": "assistant", "text": text, "call": call, "raw": turn["raw"]})
        if name not in tools:
            session["messages"].append(_tool_result(call, f"erro: ferramenta {name!r} não existe", True))
            continue
        try:
            llm_adapter._validate_tool_call(name, args) if name in llm_adapter.TOOL_SPECS else _validate_local(name, args)
        except llm_adapter.LLMInterpretError as exc:
            session["messages"].append(_tool_result(call, f"erro: argumentos inválidos ({exc})", True))
            continue
        if name in ("search_in_files", "read_range", "outline_file", "read_lines"):
            session["explored"] = True
        if name == "search_in_files":
            session["messages"].append(_tool_result(call, tool_search(copy, args)))
        elif name == "read_range":
            session["messages"].append(_tool_result(call, tool_read(copy, args)))
        elif name == "outline_file":
            session["messages"].append(_tool_result(call, tool_outline(copy, args)))
        elif name == "read_lines":
            session["messages"].append(_tool_result(call, tool_read_lines(copy, args)))
        elif name == "ask_user":
            session["status"] = "question"
            session["pending"] = {"call": call, "question": args["question"], "options": args["options"]}
            _save(site_dir, session)
            return {"status": "question", "session": session["token"], "question": args["question"],
                    "options": args["options"], "expires_in": SESSION_TTL}
        elif name == "finish":
            if not session["edits"] and _should_look_first(session, instruction):
                # The same small model also "finishes" at once, claiming the change is already there ("o WEBHOOK_URL já está configurado")
                # without having opened a single file. Nothing was edited and nothing was read: that claim is a guess.
                session["nudged"] = True
                session["messages"].append(_tool_result(call, "Voce chamou `finish` sem editar nada e sem ter olhado o codigo do site. " + _LOOK_FIRST
                                                        + " So conclua que ja esta feito depois de ler o trecho e ver que o valor atual e o pedido."))
                continue
            open_problems = _wiring_open(site_dir, copy, bool(session.get("wiring"))) if session["edits"] else []
            if open_problems:
                session["messages"].append(_tool_result(call, _wiring_message(open_problems), True))
                continue
            reminder = _effect_hold(session, site_dir, copy) if session["edits"] else None
            if reminder:
                session["messages"].append(_tool_result(call, reminder, True))
                continue
            return _finish(site_dir, copy, session, args.get("summary", ""))
        elif name == "noop":
            if session["edits"]:
                open_problems = _wiring_open(site_dir, copy, bool(session.get("wiring")))
                if open_problems:
                    session["messages"].append(_tool_result(call, _wiring_message(open_problems), True))
                    continue
                return _finish(site_dir, copy, session, args.get("reason", ""))
            if _should_look_first(session, instruction):
                # A small model gives up on "WEBHOOK_URL is not in the inventory" without ever looking at the code. Once, send it to look.
                session["nudged"] = True
                session["messages"].append(_tool_result(call, _LOOK_FIRST))
                continue
            raise site_agent.noop_error(copy, instruction, args)
        elif name in edit_names:
            before_files = _visible_files(copy)
            try:
                if kind == "uploaded-static":
                    site_agent.check_no_invented_address(copy, name, args, instruction)
                    site_agent.check_fixed_value_stated(name, args, instruction, _owner_answers(session))
                with site_agent.wiring_deferred():
                    applied = site_agent._execute_tool(copy, name, args)
            except site_agent.CustomizationError as exc:
                session["messages"].append(_tool_result(call, _edit_failure_for_the_model(copy, name, args, exc), True))
                continue
            _add_hunks(session, diff_files(before_files, _visible_files(copy)))
            session["edits"].append({"tool": name, "args": args})
            note = ""
            if name in WIRING_EDITS:   # what is still open, worked out by the check and not by the model's own bookkeeping
                still = _wiring_open(site_dir, copy, True)
                note = (" Ainda falta: " + "; ".join(still[:6]) + ".") if still else " A ligação do documento está completa."
            session["messages"].append(_tool_result(call, f"ok: {applied.get('summary', 'alterado')}.{note}"))
        else:   # pragma: no cover - the catalog is closed
            session["messages"].append(_tool_result(call, "erro: ferramenta indisponível", True))


def _validate_local(name: str, args: dict) -> None:
    import jsonschema
    spec = READ_TOOLS.get(name) or CONTROL_TOOLS.get(name)
    try:
        jsonschema.validate(instance=args, schema=spec["schema"])
    except jsonschema.exceptions.ValidationError as exc:
        raise llm_adapter.LLMInterpretError(exc.message) from exc


def _owner_answers(session: dict) -> list[str]:
    """What the owner answered to the model's questions in this request (his words, so they count as stated)."""
    prefix = "o dono respondeu: "
    return [m["text"][len(prefix):] for m in session["messages"] if m.get("role") == "result" and str(m.get("text", "")).startswith(prefix)]


def _limit_error(message: str, site_dir: str, copy: str, session: dict):
    """The request ran out of steps, time or money. Nothing is saved (the working copy is dropped); for a wiring task the owner is told what
    was reached and what was still missing, so the request can be split instead of repeated blindly."""
    if session.get("wiring"):
        done = [e["tool"] for e in session["edits"]]
        still = _wiring_open(site_dir, copy, True)
        message += f" Nada foi gravado. Até aqui: {len(done)} ligação(ões) feita(s)" + ((", faltava: " + "; ".join(still[:4])) if still else ", sem pendências conhecidas") + "."
    return _error(message)


def _wiring_open(site_dir: str, copy: str, strict: bool = False) -> list[str]:
    """What the edits made in ``copy`` broke in the page's document wiring, compared with the live site (see site_agent.wiring_problems).
    ``strict``: every problem the page has now, old ones included. A request that wires the page is only finished when the page is
    complete, so a half-wired page that was already like that does not let it stop early."""
    import site_agent
    return site_agent.wiring_problems(site_agent._static_allowed_files(site_dir), site_agent._static_allowed_files(copy), only_new=not strict)


def _effect_problems(site_dir: str, copy: str) -> list[str]:
    """Texts the edits changed that a script of the page writes back to the old value (see effect_check). Never raises."""
    try:
        return effect_check.overwritten(_readable(site_dir), _readable(copy))
    except Exception:   # noqa: BLE001 - a heuristic must not stop a request
        return []


def _effect_hold(session: dict, site_dir: str, copy: str) -> str | None:
    """A reminder for the model (up to three) while a changed text is still overwritten by the page's own script; None when it may finish."""
    problems = _effect_problems(site_dir, copy)
    if problems and session.get("effect_nudges", 0) < 3:
        session["effect_nudges"] = session.get("effect_nudges", 0) + 1
        return ("Antes de concluir: " + "; ".join(problems[:4]) + ". Corrija o script com `replace_in_file` (leia o trecho com `search_in_files`) "
                "ou, se for de propósito, diga no resumo de `finish`.")
    return None


def _wiring_message(problems: list[str]) -> str:
    import site_agent
    return (site_agent.wiring_refusal(problems) + ". Corrija com as ferramentas de edição e chame `finish` de novo; "
            "só conclua quando a ligação fechar.")


def _replay(copy: str, edits: list[dict]) -> None:
    import site_agent
    with site_agent.wiring_deferred():
        for edit in edits:
            site_agent._execute_tool(copy, edit["tool"], edit["args"])


def start(site_dir: str, instruction: str, kind: str, esign_ready: bool | None = None) -> dict:
    """Begin a request: returns a preview or a question, or raises ``CustomizationError`` / ``LLMUnavailable``."""
    why = llm_adapter.unavailable_reason(site_dir)
    if why:
        raise llm_adapter.LLMUnavailable("LLM_ENABLED=false" if why == "disabled" else "the AI is not turned on for this site", why)
    pcfg = _provider()
    if pcfg is None:
        raise llm_adapter.LLMUnavailable("no provider configured (missing API key)", "no_key")
    over, reason = llm_adapter.budget_exceeded()
    if over:
        raise llm_adapter.LLMUnavailable(reason, "budget")
    _sweep(site_dir)
    inventory = llm_adapter.build_inventory(site_dir, instruction, esign_ready)
    # The token is hex: it never starts with "-", which argparse would take for an option.
    session = {
        "token": secrets.token_hex(24), "domain": os.path.basename(os.path.realpath(site_dir)), "kind": kind,
        "created": time.time(), "status": "running", "instruction": instruction, "base_hash": site_hash(site_dir),
        "messages": [{"role": "user", "text": llm_adapter._user_content(instruction, inventory)}],
        "edits": [], "steps": 0, "cost": 0.0,
        # The inventory already says the signature is not set up: a refusal that repeats it is right, not a giving-up to be nudged.
        "explored": (inventory.get("esign") or {}).get("provider_ready") is False,
        # A site that has document templates is where such requests come from, and its pages are big: the reading before the first edit
        # (a 350 KB page costs several turns) must not use up the ordinary limit. The larger limits are ceilings, not a promise to spend them.
        "roomy": bool((inventory.get("esign") or {}).get("templates")),
    }
    return _run_attempts(site_dir, session, kind, instruction)


# A provider that is down, out of quota or refusing its key is replaced by the next configured one (LLM_PROVIDER_FALLBACK); a bad request
# of ours, the budget and "the AI is off" are not the provider's fault and are not retried elsewhere.
_FALLBACK_REASONS = ("server", "unreachable", "auth", "config")


def _run_attempts(site_dir: str, session: dict, kind: str, instruction: str) -> dict:
    skipped: tuple = ()
    while True:
        pcfg = _provider(skip=skipped, prefer=session.get("provider", ""))
        if pcfg is None:
            raise llm_adapter.LLMUnavailable("no provider configured (missing API key)", "no_key")
        try:
            session["provider"] = pcfg["provider"]
            return _run_with(site_dir, session, kind, instruction, pcfg)
        except llm_adapter.LLMUnavailable as exc:
            # Only a provider that has not made progress can be swapped without confusing the next one: a Gemini conversation carries
            # thought signatures that Claude does not need and Claude's turns lack the ones Gemini asks for, so Gemini never takes over a started
            # conversation; Claude can (its messages are rebuilt from the neutral history).
            nxt = _provider(skip=skipped + (pcfg["provider"],))
            if exc.reason not in _FALLBACK_REASONS or nxt is None or (session["steps"] and nxt["provider"] != "anthropic"):
                raise
            skipped += (pcfg["provider"],)


def _run_with(site_dir: str, session: dict, kind: str, instruction: str, pcfg: dict) -> dict:
    import site_agent
    try:
        with _working_copy(site_dir) as copy:
            _replay(copy, session["edits"])
            return _drive(site_dir, copy, session, pcfg, kind, instruction)
    except site_agent.CustomizationError as exc:
        strong = _provider(strong=True, prefer=pcfg["provider"])
        # Only a plain "could not do it" is worth one more try with the stronger model, inside the same cost ceiling.
        if strong is None or session["edits"] or getattr(exc, "code", "") != "not_understood" or getattr(exc, "specific", False) \
                or session["cost"] >= max_usd() or session.get("strong"):
            raise
        session["strong"] = True
        session["messages"] = session["messages"][:1]
        with _working_copy(site_dir) as copy:
            return _drive(site_dir, copy, session, strong, kind, instruction)


def answer(site_dir: str, token: str, text: str) -> dict:
    """Continue a session that asked a question."""
    session = _load(site_dir, token, "question")
    pending = session.pop("pending", None) or {}
    text = " ".join(str(text or "").split())[:200]
    if not text:
        raise _error("responda a pergunta para continuar", code="session")
    if pending.get("options") and text not in pending["options"]:
        raise _error("escolha uma das opções oferecidas", code="session")
    session["messages"].append(_tool_result(pending["call"], f"o dono respondeu: {text}"))
    session["status"] = "running"
    return _run_attempts(site_dir, session, session["kind"], session["instruction"])


def discard(site_dir: str, token: str) -> dict:
    path = _session_path(site_dir, token)
    try:
        with open(path, encoding="utf-8") as fh:
            session = json.load(fh)
    except (OSError, ValueError):
        return {"status": "discarded"}
    if session.get("domain") == os.path.basename(os.path.realpath(site_dir)):
        _drop(site_dir, token)
    return {"status": "discarded", "request": str(session.get("instruction", ""))[:500], "summary": session.get("summary", ""),
            "source": "ai", "steps": session.get("steps", 0), "cost_usd": round(session.get("cost", 0.0), 5)}


# --------------------------------------------------------------------------- #
# Apply and undo
# --------------------------------------------------------------------------- #
def _dir_size(path: str) -> int:
    return sum(len(v) for v in _visible_files(path).values())


def _save_undo(site_dir: str) -> bool:
    """A copy of the site before the change; False (and no undo) when the site is too big to keep one."""
    target = _undo_dir(site_dir)
    shutil.rmtree(target, ignore_errors=True)
    if _dir_size(site_dir) > UNDO_LIMIT_BYTES:
        return False
    os.makedirs(os.path.dirname(target), exist_ok=True)
    tmp = target + ".new"
    shutil.rmtree(tmp, ignore_errors=True)
    shutil.copytree(os.path.realpath(site_dir), tmp, symlinks=False, ignore=shutil.ignore_patterns(".*"))
    os.replace(tmp, target)
    return True


def _restore_from(site_dir: str, source: str) -> dict:
    import release_store
    import site_render
    root = os.path.realpath(site_dir)
    scratch = os.path.join(_output_root(site_dir), ".staging")
    os.makedirs(scratch, exist_ok=True)
    staging = os.path.join(scratch, f"{os.path.basename(root)}-undo-{secrets.token_hex(8)}")
    shutil.copytree(source, staging, symlinks=False)
    try:
        return site_render.publish_static_dir(root, staging, release_store.fence_from_env(), quiet=True)
    except Exception:
        shutil.rmtree(staging, ignore_errors=True)
        raise


def apply(site_dir: str, token: str) -> dict:
    """Confirm a preview: replay its edits on the real site (after checking nothing changed), keeping a copy for undo."""
    import site_agent
    session = _load(site_dir, token, "preview")
    if site_hash(site_dir) != session.get("base_hash"):
        _drop(site_dir, token)
        raise _error("o site mudou depois dessa prévia; repita o pedido para ver o que muda agora", code="not_understood")
    can_undo = _save_undo(site_dir)
    files: list[str] = []
    try:
        before_files = site_agent._static_allowed_files(site_dir)
        with site_agent.wiring_deferred():
            for edit in session["edits"]:
                result = site_agent._execute_tool(site_dir, edit["tool"], edit["args"])
                files.extend(f for f in result.get("files", []) or [] if f not in files)
        broke = site_agent.wiring_problems(before_files, site_agent._static_allowed_files(site_dir), only_new=not session.get("wiring"))
        if broke:
            raise site_agent.CustomizationError(site_agent.wiring_refusal(broke))
    except Exception as exc:
        if can_undo:
            _restore_from(site_dir, _undo_dir(site_dir))
            shutil.rmtree(_undo_dir(site_dir), ignore_errors=True)
        _drop(site_dir, token)
        raise _error(f"nada foi alterado: {exc}", code="invalid", specific=False) from exc
    _drop(site_dir, token)
    count = f"{len(session['edits'])} alteração(ões) aplicada(s) (interpretado por IA)"
    return {"status": "applied", "files": files, "summary": count, "ai_summary": session.get("summary", ""),
            "undo": can_undo, "source": "ai", "request": session.get("instruction", "")[:500], "changes": (session.get("hunks") or [])[:MAX_HISTORY_HUNKS],
            "warnings": session.get("warnings", []), "steps": session.get("steps", 0), "cost_usd": round(session.get("cost", 0.0), 5)}


def undo(site_dir: str) -> dict:
    source = _undo_dir(site_dir)
    if not os.path.isdir(source):
        raise _error("não há alteração da IA para desfazer", code="session")
    result = _restore_from(site_dir, source)
    shutil.rmtree(source, ignore_errors=True)
    return {"status": "undone", "files": result.get("files", []), "summary": "alteração desfeita"}
