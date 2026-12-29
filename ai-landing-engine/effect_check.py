"""Does a text change on a page stay visible? (openspec: site-agent-history-and-progress)

A page often sets its own labels from a script when it loads (``$("sign").textContent="Assinar procuração"``). An edit that changes the same
text only in the HTML looks done to the model and never shows on the page. This module compares the static text of the elements that have an
``id`` before and after the edits and looks for a script assignment to such an element whose value does not carry the new text.

It is a heuristic over common patterns (``getElementById("x")`` / ``$("x")`` followed by ``.textContent=``, ``.innerText=`` or ``.innerHTML=``);
a script that builds the text another way escapes it. The result is a reminder and a warning, never a refusal.
"""
from __future__ import annotations

import re

_ELEMENT_RE = re.compile(r"<(?P<tag>[a-zA-Z][a-zA-Z0-9]*)\b(?P<attrs>[^>]*?)\bid\s*=\s*[\"'](?P<id>[A-Za-z][\w:.-]*)[\"'](?P<rest>[^>]*)>(?P<text>[^<]*)</(?P=tag)\s*>")
_LITERAL_RE = re.compile(r"\"((?:[^\"\\\n]|\\.)*)\"|'((?:[^'\\\n]|\\.)*)'|`([^`]*)`")
_SCRIPT_RE = re.compile(r"<script\b[^>]*>(?P<body>.*?)</script\s*>", re.I | re.S)
MAX_PROBLEMS = 6


def _norm(text: str) -> str:
    return " ".join(re.sub(r"<[^>]*>", " ", text or "").replace("&nbsp;", " ").split()).lower()


def static_texts(source: str) -> dict[str, str]:
    """id -> the plain text of an element that holds only text, outside of scripts."""
    cleaned = _SCRIPT_RE.sub(lambda m: " " * len(m.group(0)), source)
    return {m.group("id"): " ".join(m.group("text").split()) for m in _ELEMENT_RE.finditer(cleaned) if m.group("text").strip()}


def _assignments(source: str, element_id: str):
    ident = re.escape(element_id)
    pattern = re.compile(
        r"(?:getElementById\(\s*[\"']" + ident + r"[\"']\s*\)|\$\(\s*[\"']" + ident + r"[\"']\s*\)|querySelector\(\s*[\"']#" + ident + r"[\"']\s*\))"
        r"\s*\.\s*(?:textContent|innerText|innerHTML)\s*=\s*(?P<value>[^;\n]+)")
    for script in _SCRIPT_RE.finditer(source):
        for m in pattern.finditer(script.group("body")):
            line = source.count("\n", 0, script.start("body") + m.start()) + 1
            yield line, m.group("value").strip()


def overwritten(before: dict[str, str], after: dict[str, str]) -> list[str]:
    """Problems, in the owner's language: a changed text that a script of the same page sets to something else."""
    problems: list[str] = []
    for rel in sorted(after):
        if not rel.lower().endswith(".html"):
            continue
        new_source = after[rel] or ""
        old_texts = static_texts(before.get(rel) or "")
        for element_id, new_text in static_texts(new_source).items():
            if element_id in old_texts and old_texts[element_id] == new_text:
                continue                      # not touched by the edits
            wanted = _norm(new_text)
            for line, value in _assignments(new_source, element_id):
                literals = [_norm(next(g for g in m.groups() if g is not None)) for m in _LITERAL_RE.finditer(value)]
                if not literals or not wanted or wanted in literals:
                    continue                  # the script writes the new text, or builds its value in a way this check cannot read
                problems.append(f"o texto de #{element_id} em {rel} é reescrito por um script na linha {line} ({value[:60]}): troque também lá, senão a página continua mostrando o texto antigo")
                if len(problems) >= MAX_PROBLEMS:
                    return problems
    return problems
