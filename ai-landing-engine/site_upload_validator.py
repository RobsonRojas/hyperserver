"""Static site upload validator (openspec: custom-html-site-upload).

Validates user-uploaded static files (HTML, optional CSS and JS) to ensure
structural integrity and detect malicious or destructive scripts.

Reads JSON on stdin:
  {
    "files": [
      {"path": "index.html", "content": "..."},
      {"path": "style.css", "content": "..."}
    ]
  }

Prints JSON on stdout:
  {"valid": true, "sanitized_files": [...]}
  or
  {"valid": false, "error": "description of violation"}
"""

from __future__ import annotations

import json
import os
import re
import sys

MAX_FILE_SIZE = 2 * 1024 * 1024       # 2 MB per file
MAX_TOTAL_SIZE = 5 * 1024 * 1024      # 5 MB total package size

ALLOWED_EXTENSIONS = {".html", ".css", ".js"}

# Regex signatures for potentially dangerous or malicious payloads
FORBIDDEN_CONTENT_PATTERNS = [
    # Cryptomining
    (re.compile(r"(coinhive|cryptoloot|webminer|coinimp|minr\.pw|crypto-loot)", re.IGNORECASE),
     "malicious pattern detected: cryptomining script"),
    # Server-side execution markers that shouldn't be executed or could leak
    (re.compile(r"<\?(?:php|=)", re.IGNORECASE),
     "malicious pattern detected: PHP executable tag"),
    (re.compile(r"<%", re.IGNORECASE),
     "malicious pattern detected: ASP/JSP executable tag"),
    (re.compile(r"\{\{.*(?:exec|eval|system|spawn|import|os\.|subprocess).*?\}\}", re.IGNORECASE),
     "malicious pattern detected: dangerous template injection attempt"),
    (re.compile(r"(?:\{\{|\{%|%\}|\}\})", re.IGNORECASE),
     "malicious pattern detected: server-side template tag"),
    # Dangerous external redirects
    (re.compile(r"<meta\b[^>]*http-equiv=['\"]?refresh['\"]?[^>]*url\s*=\s*['\"]?(?:https?:)?//", re.IGNORECASE),
     "malicious pattern detected: dangerous external redirect"),
    (re.compile(r"(?:window|document)\.location\s*=\s*['\"](?:https?:)?//|(?:window\.location|location\.href).*?(?:=|assign\s*\().*(?:https?:)?//", re.IGNORECASE),
     "malicious pattern detected: dangerous external redirect"),
    # Shell commands or local system access attempts
    (re.compile(r"(?:/bin/sh|/bin/bash|cmd\.exe|powershell\.exe)", re.IGNORECASE),
     "malicious pattern detected: command execution reference"),
]

SAFE_PATH_REGEX = re.compile(r"^[a-zA-Z0-9_-]+(?:/[a-zA-Z0-9_-]+)*(?:\.[a-zA-Z0-9]+)?$")


def sanitize_and_validate_path(file_path: str) -> str:
    path = file_path.strip().replace("\\", "/")
    while "//" in path:
        path = path.replace("//", "/")
    if path.startswith("/"):
        path = path[1:]

    parts = path.split("/")
    if any(p in ("", ".", "..") for p in parts):
        raise ValueError(f"invalid or path-traversal relative path: '{file_path}'")

    for part in parts:
        if not re.match(r"^[a-zA-Z0-9._-]+$", part):
            raise ValueError(f"invalid filename or path characters in '{file_path}'")

    ext = os.path.splitext(path)[1].lower()
    if ext not in ALLOWED_EXTENSIONS:
        raise ValueError(f"unsupported or forbidden file extension '{ext}' in '{file_path}'")

    return path


def validate_file_content(path: str, content: str) -> None:
    # Check size and require valid UTF-8 text.
    try:
        encoded = content.encode("utf-8", errors="strict")
    except UnicodeEncodeError:
        raise ValueError(f"file '{path}' is not valid UTF-8")
    size = len(encoded)
    if size > MAX_FILE_SIZE:
        raise ValueError(f"file '{path}' exceeds max size limit of 2MB (was {size} bytes)")

    # Scan for forbidden content in text files (html, css, js)
    ext = os.path.splitext(path)[1].lower()
    if ext in {".html", ".css", ".js"}:
        for pattern, msg in FORBIDDEN_CONTENT_PATTERNS:
            if pattern.search(content):
                raise ValueError(f"file '{path}': {msg}")


def validate_upload_package(files_data: list[dict]) -> tuple[bool, str | None, list[dict]]:
    if not isinstance(files_data, list) or not files_data:
        return False, "package must contain a non-empty list of files", []

    sanitized_files = []
    has_index_html = False
    total_size = 0

    seen_paths = set()

    for item in files_data:
        if not isinstance(item, dict):
            return False, "invalid file entry in package", []

        raw_path = item.get("path")
        content = item.get("content")

        if not raw_path or not isinstance(raw_path, str):
            return False, "missing or invalid file path", []
        if content is None or not isinstance(content, str):
            return False, f"missing content for file '{raw_path}'", []

        try:
            clean_path = sanitize_and_validate_path(raw_path)
            validate_file_content(clean_path, content)
        except ValueError as e:
            return False, str(e), []

        if clean_path in seen_paths:
            return False, f"duplicate file path '{clean_path}' in package", []
        seen_paths.add(clean_path)

        if clean_path == "index.html":
            has_index_html = True

        file_bytes = len(content.encode("utf-8", errors="replace"))
        total_size += file_bytes
        if total_size > MAX_TOTAL_SIZE:
            return False, f"total package size exceeds 5MB limit", []

        sanitized_files.append({
            "path": clean_path,
            "content": content
        })

    if not has_index_html:
        return False, "required 'index.html' file is missing from package", []

    return True, None, sanitized_files


def main() -> int:
    try:
        raw_in = sys.stdin.read()
        payload = json.loads(raw_in) if raw_in else {}
    except Exception as e:
        sys.stdout.write(json.dumps({"valid": False, "error": f"invalid json: {e}"}) + "\n")
        return 1

    files = payload.get("files", [])
    valid, err, sanitized = validate_upload_package(files)
    if not valid:
        sys.stdout.write(json.dumps({"valid": False, "error": err}) + "\n")
        return 1

    sys.stdout.write(json.dumps({"valid": True, "sanitized_files": sanitized}) + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
