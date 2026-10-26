#!/usr/bin/env python3
"""Traceability gate (openspec: productionize-runtime-p1, task 1.5).

Every requirement added or changed in openspec/specs/**/spec.md by a change must have an
entry in docs/traceability.md, so each behaviour has a documented place and tests.

    python3 ops/check_traceability.py [base-ref]     # default base: HEAD~1
"""

import re
import subprocess
import sys

HEADER = re.compile(r"^\+### Requirement: (.+?)\s*$", re.MULTILINE)


def changed_requirements(diff_text: str) -> list[str]:
    """Requirement names that appear on added lines of a spec diff."""
    return sorted(set(m.group(1) for m in HEADER.finditer(diff_text)))


def missing_entries(diff_text: str, traceability_text: str) -> list[str]:
    """Changed requirements with no line in the traceability document."""
    return [name for name in changed_requirements(diff_text) if name not in traceability_text]


def main(argv: list[str]) -> int:
    base = argv[0] if argv else "HEAD~1"
    diff = subprocess.run(
        ["git", "diff", "-U0", base, "--", "openspec/specs"],
        capture_output=True, text=True, check=False,
    ).stdout
    with open("docs/traceability.md", encoding="utf-8") as fh:
        traceability = fh.read()
    missing = missing_entries(diff, traceability)
    if missing:
        print("requirements changed without a docs/traceability.md entry:")
        for name in missing:
            print(f"  - {name}")
        return 1
    print(f"traceability ok ({len(changed_requirements(diff))} changed requirement(s) checked)")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
