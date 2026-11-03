#!/usr/bin/env python3
"""Checks the CRM settings of a deployment (openspec: add-crm-module, 8.2).

Reads the environment file on stdin (KEY=VALUE lines, as in /etc/superserver/edge.env) and prints one line per check:
PASS, WARN, FAIL or SKIP. It never prints a key, only whether it is valid.

    sudo cat /etc/superserver/edge.env | python3 ops/verify_crm.py [--data-dir PATH]
"""

from __future__ import annotations

import argparse
import os
import re
import stat
import sys


def parse(text: str) -> dict:
    env = {}
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        env[key.strip()] = value.strip().strip('"').strip("'")
    return env


def check(env: dict, data_dir: str | None = None) -> list[tuple[str, str]]:
    out: list[tuple[str, str]] = []
    if env.get("CRM_ENABLED", "true").lower() in ("0", "false", "no", "off"):
        return [("SKIP", "CRM is switched off (CRM_ENABLED=false)")]
    key = env.get("CRM_MASTER_KEY", "")
    if not key:
        out.append(("WARN", "CRM_MASTER_KEY is not set: the CRM stays off (generate one with: openssl rand -hex 32)"))
    elif not re.fullmatch(r"[0-9a-fA-F]{64}", key):
        out.append(("FAIL", "CRM_MASTER_KEY must be 64 hex characters (32 bytes): the CRM will not start"))
    elif len(set(key.lower())) < 8:
        out.append(("WARN", "CRM_MASTER_KEY looks weak (few distinct characters): generate it with openssl rand -hex 32"))
    else:
        out.append(("PASS", "CRM_MASTER_KEY is valid"))
    if not env.get("DEPLOY_SECRET"):
        out.append(("WARN", "DEPLOY_SECRET is not set: CRM forms cannot be signed and are not rendered"))
    previous = env.get("CRM_MASTER_KEY_PREVIOUS", "")
    if previous:
        out.append(("WARN", "CRM_MASTER_KEY_PREVIOUS is set: finish the rotation (POST /api/admin/crm/rotate-master) and remove it"))
    path = data_dir or env.get("CRM_DATA_DIR", "crm_data")
    if os.path.isdir(path):
        mode = stat.S_IMODE(os.stat(path).st_mode)
        if mode & 0o077:
            out.append(("FAIL", f"{path} is readable by others (mode {mode:o}): it must be 0700"))
        else:
            out.append(("PASS", f"{path} is private (mode {mode:o})"))
    else:
        out.append(("SKIP", f"{path} does not exist yet: it is created on the first start with the CRM on"))
    return out


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--data-dir")
    args = parser.parse_args()
    for level, message in check(parse(sys.stdin.read()), args.data_dir):
        print(f"{level} {message}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
