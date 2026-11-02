#!/usr/bin/env python3
"""Traceability gate (openspec: productionize-runtime-p1, task 1.5).

Every requirement added or changed in openspec/specs/**/spec.md by a change must have an
entry in docs/traceability.md, so each behaviour has a documented place and tests.

    python3 ops/check_traceability.py [base-ref]     # default base: HEAD~1
    python3 ops/check_traceability.py --unarchived   # completed changes that were not archived (fails after 7 days)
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


CHECKBOX = re.compile(r"^\s*- \[( |x|X)\]", re.MULTILINE)
MAX_UNARCHIVED_DAYS = 7


def all_tasks_done(tasks_text: str) -> bool:
    """True when the task list has boxes and none is open."""
    boxes = [m.group(1) for m in CHECKBOX.finditer(tasks_text)]
    return bool(boxes) and all(b.lower() == "x" for b in boxes)


def completed_unarchived(changes_dir: str = "openspec/changes") -> list[str]:
    """Active changes whose tasks are all done: they should have been archived into the main specifications."""
    import os

    found = []
    for name in sorted(os.listdir(changes_dir)) if os.path.isdir(changes_dir) else []:
        tasks = os.path.join(changes_dir, name, "tasks.md")
        if name == "archive" or not os.path.isfile(tasks):
            continue
        with open(tasks, encoding="utf-8") as fh:
            if all_tasks_done(fh.read()):
                found.append(name)
    return found


def days_since_last_commit(path: str) -> float | None:
    import time

    out = subprocess.run(["git", "log", "-1", "--format=%ct", "--", path], capture_output=True, text=True, check=False).stdout.strip()
    return (time.time() - int(out)) / 86400 if out.isdigit() else None


def check_unarchived() -> int:
    """Lists completed, unarchived changes. Fails when one has been waiting more than MAX_UNARCHIVED_DAYS days."""
    stale = []
    names = completed_unarchived()
    for name in names:
        age = days_since_last_commit(f"openspec/changes/{name}/tasks.md")
        print(f"ready to archive: {name}" + (f" (tasks completed {age:.0f} days ago)" if age is not None else ""))
        if age is not None and age > MAX_UNARCHIVED_DAYS:
            stale.append(name)
    if stale:
        print(f"completed more than {MAX_UNARCHIVED_DAYS} days ago and still not archived: " + ", ".join(stale))
        return 1
    print(f"{len(names)} completed change(s) waiting to be archived, none older than {MAX_UNARCHIVED_DAYS} days")
    return 0


def main(argv: list[str]) -> int:
    if argv and argv[0] == "--unarchived":
        return check_unarchived()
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
