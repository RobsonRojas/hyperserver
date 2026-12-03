"""Locate the text an instruction refers to inside large uploaded files (openspec: ai-locate-text-in-large-files).

The AI agent used to see only the first 12,000 characters of each uploaded file, so text further down a large page could not
be edited. This module picks, without any model call, the parts of the files that matter for one instruction and returns them
within a fixed character budget:

- ``file_heads``: the first characters of each file (inline ``<script>`` bodies left out), for general context such as styles;
- ``excerpts``: windows of the ORIGINAL source around the words of the instruction, so the model can copy a literal ``old``;
- ``text_map``: one line per text-bearing element (file, offset, tag, short text), without script/style/svg and ``data:`` URIs.

Standard library only. Nothing here reads outside the strings it is given.
"""

from __future__ import annotations

import bisect
import html.parser
import json
import os
import re
import unicodedata
from functools import lru_cache

DEFAULT_BUDGET = 24000
MIN_BUDGET = 2000
HEAD_CHARS = 1500
WINDOW = 300
MAX_EXCERPT = 900
MAX_EXCERPTS = 12
MAX_TERMS = 8
MAX_OCCURRENCES = 200
TEXT_CHARS = 80
MAX_FILE_CHARS = 3_000_000   # a bigger file is still listed, but not scanned

_SKIP_TAGS = {"script", "style", "svg", "template", "noscript"}
_VOID = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "param", "source", "track", "wbr"}
_PRIORITY_TAGS = {"title", "h1", "h2", "h3", "h4", "button", "a", "label", "p"}
_ATTR_TEXT = ("alt", "placeholder", "aria-label")

# Words that say what to do or where, not what to find. Compared after normalisation (no accents, lower case).
_STOPWORDS = set("""
para como esse essa esses essas este esta estes estas isso isto pela pelo pelas pelos mais menos muito muita onde quando quero
queria favor coloque colocar coloca ponha mude mudar muda troque trocar altere alterar acrescente acrescentar adicione
adicionar remova remover apague apagar texto titulo frase frases palavra palavras pagina paginas site botao comeca comecando
principal final inicio seguinte abaixo acima sobre entre depois antes aquele aquela cada tambem deve dizer diga diz escreva
escrever substitua substituir deixe deixar faca fazer coisa mesmo mesma outro outra todo toda todos todas
""".split())

_QUOTE_RE = re.compile(r'["“”«»](.+?)["“”«»]')
_WORD_RE = re.compile(r"[^\W_]{4,}", re.UNICODE)
_BLOCK_RE = re.compile(r"<(script|style)\b[^>]*>.*?</\1\s*>", re.S | re.I)
_SCRIPT_RE = re.compile(r"<script\b[^>]*>.*?</script\s*>", re.S | re.I)
# The platform's own e-signature block is not the owner's text: it is never a target for an edit (the agent marks the
# owner's own button with data-esign-trigger instead).
_ESIGN_BLOCK_RE = re.compile(r'<section class="esign" data-esign-button\b.*?</section>', re.S)
_DATA_URI_RE = re.compile(r"data:[\w/+.-]+;base64,[A-Za-z0-9+/=]{64,}")


@lru_cache(maxsize=8192)
def _norm_char(ch: str) -> str:
    stripped = "".join(c for c in unicodedata.normalize("NFD", ch) if not unicodedata.combining(c)).lower()
    return stripped[0] if stripped else ch


def normalize(text: str) -> str:
    """Lower case and no accents, one output character per input character (so offsets stay valid)."""
    if text.isascii():
        return text.lower()
    return "".join(_norm_char(c) for c in text)


def budget_from_env() -> int:
    try:
        value = int(os.environ.get("LLM_FILE_CONTEXT_CHARS", "").strip() or DEFAULT_BUDGET)
    except ValueError:
        value = DEFAULT_BUDGET
    return max(MIN_BUDGET, value)


def extract_terms(instruction: str) -> list[tuple[str, int]]:
    """(normalised term, weight): quoted phrases first (weight 3), then the other words of 4+ letters (weight 1)."""
    terms: list[tuple[str, int]] = []
    seen: set[str] = set()
    for phrase in _QUOTE_RE.findall(instruction or ""):
        n = " ".join(normalize(phrase).split())
        if len(n) >= 2 and n not in seen:
            seen.add(n)
            terms.append((n, 3))
    # The words of a quoted phrase count too: the source may have a tag or a line break inside the phrase ("Multa <b>injusta</b>").
    for word in _WORD_RE.findall(_QUOTE_RE.sub(lambda m: " " + m.group(1) + " ", instruction or "")):
        n = normalize(word)
        if n in _STOPWORDS or n in seen:
            continue
        seen.add(n)
        terms.append((n, 1))
    return terms[:MAX_TERMS]


def _pattern(term: str) -> re.Pattern:
    # Whitespace in the source may be a newline or several spaces; the words are what has to match.
    return re.compile(r"\s+".join(re.escape(w) for w in term.split()))


def _blocked_ranges(source: str, html_file: bool) -> list[tuple[int, int]]:
    """Where nothing is matched or sent: inline script bodies (HTML only) and base64 ``data:`` URIs. Sorted, not overlapping."""
    spans = [(m.start(), m.end()) for m in _DATA_URI_RE.finditer(source)]
    if html_file:
        spans += [(m.start(), m.end()) for m in _SCRIPT_RE.finditer(source)]
        spans += [(m.start(), m.end()) for m in _ESIGN_BLOCK_RE.finditer(source)]
    spans.sort()
    merged: list[tuple[int, int]] = []
    for start, end in spans:
        if merged and start <= merged[-1][1]:
            merged[-1] = (merged[-1][0], max(merged[-1][1], end))
        else:
            merged.append((start, end))
    return merged


def _inside(ranges: list[tuple[int, int]], starts: list[int], pos: int) -> bool:
    i = bisect.bisect_right(starts, pos) - 1
    return i >= 0 and ranges[i][0] <= pos < ranges[i][1]


def _clip(ranges: list[tuple[int, int]], pos: int, start: int, end: int) -> tuple[int, int]:
    """Keep a window from spilling into a script block next to the match."""
    for s, e in ranges:
        if e <= start or s >= end:
            continue
        if s > pos:
            end = min(end, s)
        elif e <= pos:
            start = max(start, e)
    return start, end


def _is_html(rel: str) -> bool:
    return os.path.splitext(rel)[1].lower() in (".html", ".htm")


def _cost(value) -> int:
    return len(json.dumps(value, ensure_ascii=False))


def _head(rel: str, source: str, allowed: int) -> str:
    """The start of the file (inline script bodies left out) trimmed until its JSON size fits in ``allowed``."""
    text = _SCRIPT_RE.sub("<script></script>", source[: MAX_FILE_CHARS]) if _is_html(rel) else source
    text = _DATA_URI_RE.sub("data:…", text)[:HEAD_CHARS]
    while text and _cost({rel: text}) > allowed:
        text = text[: int(len(text) * 0.9)]
    return text


def _excerpts(files: dict[str, str], terms: list[tuple[str, int]], cap: int) -> list[dict]:
    if not terms:
        return []
    candidates: list[tuple[int, str, int, int]] = []   # (score, rel, start, end) with windows already merged
    for rel in sorted(files):
        source = files[rel]
        if not source or len(source) > MAX_FILE_CHARS:
            continue
        low = normalize(source)
        html_file = _is_html(rel)
        ranges = _blocked_ranges(source, html_file)
        starts = [r[0] for r in ranges]
        hits: list[tuple[int, int, str]] = []   # (position, weight, term)
        for term, weight in terms:
            count = 0
            for m in _pattern(term).finditer(low):
                if _inside(ranges, starts, m.start()):
                    continue
                hits.append((m.start(), weight, term))
                count += 1
                if count >= MAX_OCCURRENCES:
                    break
        hits.sort()
        # Merge hits whose windows overlap, as long as the merged window stays small.
        groups: list[list[tuple[int, int, str]]] = []
        for hit in hits:
            if groups and hit[0] - groups[-1][0][0] <= WINDOW and (hit[0] + WINDOW) - (groups[-1][0][0] - WINDOW) <= MAX_EXCERPT:
                groups[-1].append(hit)
            else:
                groups.append([hit])
        for group in groups:
            first, last = group[0][0], group[-1][0]
            start, end = max(0, first - WINDOW), min(len(source), last + WINDOW)
            start, end = _clip(ranges, first, start, end)
            distinct = {term: weight for _pos, weight, term in group}
            candidates.append((sum(distinct.values()), rel, start, end))
    candidates.sort(key=lambda c: (-c[0], c[1], c[2]))
    chosen: list[dict] = []
    used = 0
    for _score, rel, start, end in candidates:
        item = {"file": rel, "offset": start, "source": files[rel][start:end]}
        size = _cost(item) + 2
        if used + size > cap:
            continue
        chosen.append(item)
        used += size
        if len(chosen) >= MAX_EXCERPTS:
            break
    chosen.sort(key=lambda e: (e["file"], e["offset"]))
    return chosen


class _TextMap(html.parser.HTMLParser):
    def __init__(self, source: str):
        super().__init__(convert_charrefs=True)
        self.source = source
        self.line_starts = [0] + [m.end() for m in re.finditer(r"\n", source)]
        self.stack: list[str] = []
        self.entries: list[tuple[str, str, int]] = []   # (tag, text, offset)

    def _offset(self) -> int:
        line, col = self.getpos()
        return self.line_starts[line - 1] + col if 0 < line <= len(self.line_starts) else 0

    def _attrs(self, tag, attrs):
        if any(t in _SKIP_TAGS for t in self.stack):
            return
        values = dict(attrs)
        for name in _ATTR_TEXT:
            v = " ".join((values.get(name) or "").split())
            if len(v) >= 2 and not v.lower().startswith("data:"):
                self.entries.append(("@" + name, v, self._offset()))
        if tag == "meta" and (values.get("name") or values.get("property") or "").lower() in ("description", "og:title", "og:description"):
            v = " ".join((values.get("content") or "").split())
            if len(v) >= 2:
                self.entries.append(("meta", v, self._offset()))

    def handle_starttag(self, tag, attrs):
        self._attrs(tag, attrs)
        if tag not in _VOID:
            self.stack.append(tag)

    def handle_startendtag(self, tag, attrs):
        self._attrs(tag, attrs)

    def handle_endtag(self, tag):
        if tag in self.stack:
            while self.stack and self.stack.pop() != tag:
                pass

    def handle_data(self, data):
        if any(t in _SKIP_TAGS for t in self.stack):
            return
        text = " ".join(data.split())
        if len(text) >= 2 and not text.lower().startswith("data:"):
            self.entries.append((self.stack[-1] if self.stack else "", text, self._offset()))


def _text_map(files: dict[str, str], terms: list[tuple[str, int]], cap: int) -> list[str]:
    scored: list[tuple[int, int, str, int, str, str]] = []   # (-hit score, tag rank, file, offset, tag, text)
    for rel in sorted(files):
        source = files[rel]
        if not _is_html(rel) or not source or len(source) > MAX_FILE_CHARS:
            continue
        masked = _ESIGN_BLOCK_RE.sub(lambda m: re.sub(r"[^\n]", " ", m.group(0)), source)   # same length: offsets stay true
        parser = _TextMap(masked)
        try:
            parser.feed(masked)
            parser.close()
        except Exception:   # malformed markup: the map is only a hint
            pass
        for tag, text, offset in parser.entries:
            low = normalize(text)
            hit = sum(weight for term, weight in terms if term in low)
            scored.append((-hit, 0 if tag in _PRIORITY_TAGS else 1, rel, offset, tag, text[:TEXT_CHARS]))
    scored.sort(key=lambda s: (s[0], s[1], s[2], s[3]))
    picked: list[tuple[str, int, str]] = []
    used = 0
    for _hit, _rank, rel, offset, tag, text in scored:
        line = f"{rel}:{offset} <{tag.lstrip('@')}{'@' if tag.startswith('@') else ''}> {text}"
        size = _cost(line) + 2
        if used + size > cap:
            break
        used += size
        picked.append((rel, offset, line))
    picked.sort(key=lambda p: (p[0], p[1]))
    return [p[2] for p in picked]


def build_file_context(files: dict[str, str], instruction: str, budget: int | None = None) -> dict:
    """The file context for one instruction, never larger than ``budget`` characters (JSON size of the three parts)."""
    budget = max(MIN_BUDGET, budget if budget else budget_from_env()) - 80   # room for the keys and braces around the three parts
    terms = extract_terms(instruction)

    heads: dict[str, str] = {}
    head_used = 0
    head_cap = budget // 4
    for rel in sorted(files):
        head = _head(rel, files[rel], head_cap - head_used)
        if not head:
            break
        heads[rel] = head
        head_used += _cost({rel: head})

    excerpts = _excerpts(files, terms, budget * 45 // 100)
    excerpt_used = sum(_cost(e) + 2 for e in excerpts)
    text_map = _text_map(files, terms, max(0, budget - head_used - excerpt_used))
    return {
        "file_heads": heads,
        "excerpts": excerpts,
        "text_map": text_map,
        "chars": head_used + excerpt_used + sum(_cost(t) + 2 for t in text_map),
    }
