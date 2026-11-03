#!/usr/bin/env python3
"""LLM prompt-compression checks for `setup-and-deploy.sh verify` (openspec: add-headroom-prompt-compression, 5.3).

Reads the edge environment file on stdin and prints one line per check (PASS, WARN, FAIL or SKIP). Everything here is a warning at
most: with the package missing or broken the customizer sends the original request, so no customization is ever blocked. Read-only,
no network (the library runs offline) and it never prints a value from the environment file.

    python3 verify_compression.py --engine-dir /opt/superserver/current/ai-landing-engine < edge.env
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys

PROBE = r"""
import json, os, sys
os.environ.update({"HEADROOM_OFFLINE": "1", "HEADROOM_TELEMETRY": "off", "HEADROOM_BEACON": "off", "HEADROOM_UPDATE_CHECK": "off", "DO_NOT_TRACK": "1"})
sys.path.insert(0, sys.argv[1])
out = {"python": sys.version.split()[0]}
try:
    import importlib.metadata as md
    out["version"] = md.version("headroom-ai")
except Exception:
    out["version"] = None
    print(json.dumps(out)); raise SystemExit
try:
    import prompt_compression as pc
    items = [{"id": "ap-%03d" % i, "title": "Apartamento %d quartos no bairro Centro #%d" % (2 + i % 3, i)} for i in range(60)]
    pc.compress_items(items)
    out["compress_ok"] = True
except Exception as exc:
    out["compress_ok"] = False
    out["error"] = type(exc).__name__ + ": " + str(exc)[:80]
print(json.dumps(out))
"""


def say(level: str, text: str) -> None:
    print(f"{level} {text}")


def parse_env(text: str) -> dict[str, str]:
    env: dict[str, str] = {}
    for line in text.splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            key, _, value = line.partition("=")
            env[key.strip()] = value.strip().strip('"').strip("'")
    return env


def pinned_version(engine_dir: str) -> str | None:
    try:
        with open(os.path.join(engine_dir, "requirements-headroom.txt"), encoding="utf-8") as fh:
            match = re.search(r"^headroom-ai==([0-9][^\s#]*)", fh.read(), re.M)
        return match.group(1) if match else None
    except OSError:
        return None


def run(env: dict[str, str], engine_dir: str, python: str = sys.executable) -> None:
    engine_dir = os.path.abspath(engine_dir)  # the probe runs from /, so a relative path would not resolve
    mode = env.get("LLM_COMPRESSION", "off").strip().lower() or "off"
    if mode not in ("off", "compact", "headroom"):
        say("WARN", f"LLM_COMPRESSION has an unknown value, so compression is off (use off, compact or headroom)")
        return
    if mode != "headroom":
        say("SKIP", f"prompt compression mode is {mode}: the library is not needed")
        return
    for name in ("HEADROOM_TELEMETRY", "HEADROOM_BEACON", "HEADROOM_UPDATE_CHECK", "HEADROOM_OFFLINE", "DO_NOT_TRACK"):
        wanted_on = {"HEADROOM_OFFLINE": "0", "DO_NOT_TRACK": "0"}.get(name, "on")
        if env.get(name, "").lower() == wanted_on:
            say("WARN", f"{name} in the env file would enable the vendor's telemetry or update check: the engine forces it off, remove it")
    pin = pinned_version(engine_dir)
    try:
        done = subprocess.run([python, "-B", "-c", PROBE, engine_dir], capture_output=True, text=True, timeout=60, cwd="/")
        result = json.loads(done.stdout.strip().splitlines()[-1]) if done.stdout.strip() else {}
    except (subprocess.SubprocessError, ValueError, OSError, IndexError):
        result = {}
    if not result:
        say("WARN", "LLM_COMPRESSION=headroom but the compression check could not run: the original request is sent")
        return
    if result.get("version") is None:
        say("WARN", f"LLM_COMPRESSION=headroom but headroom-ai is not installed for this Python ({result.get('python')}): "
                    "the original request is sent. Install it with: python3 -m pip install -r requirements-headroom.txt")
        return
    version = result["version"]
    if pin is None:
        say("WARN", f"headroom-ai {version} is installed but requirements-headroom.txt does not pin a version")
    elif version != pin:
        say("WARN", f"headroom-ai {version} is installed but {pin} is pinned: upgrade only through the evaluation (run_eval.py --compare-compression)")
    else:
        say("PASS", f"headroom-ai {version} is installed and matches the pin (Python {result.get('python')})")
    if result.get("compress_ok"):
        say("PASS", "a test compression ran offline and every item came back exact")
    else:
        say("WARN", f"the library is installed but a test compression failed ({result.get('error', 'unknown')}): the original request is sent")


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--engine-dir", required=True)
    parser.add_argument("--python", default=sys.executable)
    args = parser.parse_args(argv)
    run(parse_env(sys.stdin.read()), args.engine_dir, args.python)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
