"""Golden-set eval runner for the LLM customizer.

Modes (combine freely):

- ``deterministic``: every golden entry expected to be handled by the regex
  interpreter must succeed with the LLM disabled (zero-regression gate).
- ``contract``: every golden tool/args expectation must be valid against the
  closed tool catalog and executable against a fresh fixture site (offline,
  CI-safe: catches catalog/schema drift and bad golden entries).
- ``live``: real provider calls (needs ANTHROPIC_API_KEY / GOOGLE_AI_API_KEY)
  measured against the golden set. Gates: >=95% correct tool calls,
  >=98% first-attempt schema-valid answers, deterministic corpus untouched.

Usage:
    python3 tests/run_eval.py --mode deterministic --mode contract   # CI
    python3 tests/run_eval.py --mode live                            # with keys

Exit code is non-zero when any gate fails. See
openspec/changes/add-llm-customizer (tasks 4.1/4.2) and
ESPECIFICACAO_LLM_CUSTOMIZADOR.md §7.
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import sys
import tempfile

ENGINE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ENGINE_DIR not in sys.path:
    sys.path.insert(0, ENGINE_DIR)

import jsonschema  # noqa: E402

import llm_adapter  # noqa: E402
import site_agent  # noqa: E402
import site_render  # noqa: E402

EVAL_SET_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "eval_set.jsonl")

FIXTURE_TEMPLATE = "real-estate"
FIXTURE_DOMAIN = "eval.local"

GATE_MIN_TOOL_ACCURACY = 0.95
GATE_MIN_SCHEMA_VALID = 0.98


def load_entries() -> list[dict]:
    entries = []
    with open(EVAL_SET_PATH, encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if line:
                entries.append(json.loads(line))
    return entries


def make_fixture(root: str) -> str:
    return site_render.instantiate(FIXTURE_TEMPLATE, FIXTURE_DOMAIN, root)


def args_equal(expected: dict, actual: dict) -> bool:
    for key, value in expected.items():
        got = actual.get(key)
        if isinstance(value, str) and isinstance(got, str):
            if value.strip().lower() != got.strip().lower():
                return False
        elif value != got:
            return False
    return True


def run_deterministic(entries: list[dict]) -> tuple[bool, str]:
    failures = []
    root = tempfile.mkdtemp(prefix="eval-deterministic-")
    try:
        fixture = make_fixture(root)
        for entry in entries:
            if entry["expect"] != "deterministic":
                continue
            site_dir = os.path.join(root, "copy-" + entry["id"])
            shutil.copytree(fixture, site_dir)
            try:
                result = site_agent.apply_instruction(site_dir, entry["instruction"])
                if not result.get("files"):
                    failures.append(f"{entry['id']}: no files changed")
            except Exception as exc:  # noqa: BLE001 - report any failure
                failures.append(f"{entry['id']}: {exc}")
    finally:
        shutil.rmtree(root, ignore_errors=True)

    total = sum(1 for e in entries if e["expect"] == "deterministic")
    ok = not failures
    report = f"deterministic: {total - len(failures)}/{total} ok"
    if failures:
        report += "\n  " + "\n  ".join(failures[:10])
    return ok, report


def run_contract(entries: list[dict]) -> tuple[bool, str]:
    failures = []
    root = tempfile.mkdtemp(prefix="eval-contract-")
    try:
        fixture = make_fixture(root)
        for entry in entries:
            if entry["expect"] == "deterministic":
                if "noop" not in llm_adapter.TOOL_SPECS:
                    pass  # nothing to check
                continue
            if entry["expect"] == "noop":
                if "noop" not in llm_adapter.TOOL_SPECS:
                    failures.append(f"{entry['id']}: 'noop' missing from catalog")
                continue
            # expect == "tool"
            tool = entry["tool"]
            spec = llm_adapter.TOOL_SPECS.get(tool)
            if spec is None:
                failures.append(f"{entry['id']}: tool {tool!r} not in catalog")
                continue
            args = entry.get("args_match", {})
            try:
                jsonschema.validate(instance=args, schema=spec["schema"])
            except jsonschema.exceptions.ValidationError as exc:
                failures.append(f"{entry['id']}: args fail schema ({exc.message})")
                continue
            site_dir = os.path.join(root, "copy-" + entry["id"])
            shutil.copytree(fixture, site_dir)
            try:
                site_agent._execute_tool(site_dir, tool, dict(args))
            except Exception as exc:  # noqa: BLE001
                failures.append(f"{entry['id']}: execution failed ({exc})")
    finally:
        shutil.rmtree(root, ignore_errors=True)

    total = sum(1 for e in entries if e["expect"] != "deterministic")
    ok = not failures
    report = f"contract: {total - len(failures)}/{total} valid & executable"
    if failures:
        report += "\n  " + "\n  ".join(failures[:10])
    return ok, report


def run_live(entries: list[dict]) -> tuple[bool, str]:
    if not (os.environ.get("ANTHROPIC_API_KEY") or os.environ.get("GOOGLE_AI_API_KEY")):
        return False, "live: no API key configured (set ANTHROPIC_API_KEY or GOOGLE_AI_API_KEY)"

    root = tempfile.mkdtemp(prefix="eval-live-")
    correct = 0
    scored = 0
    schema_valid = 0
    llm_calls = 0
    noop_correct = 0
    noop_total = 0
    misses = []
    try:
        fixture = make_fixture(root)
        inventory = llm_adapter.build_inventory(fixture)
        for entry in entries:
            if entry["expect"] == "deterministic":
                continue  # live scoring covers LLM-reachable instructions only
            try:
                result = llm_adapter.interpret(
                    entry["instruction"], inventory, site_dir=fixture
                )
                llm_calls += 1
                schema_valid += 1
            except llm_adapter.LLMInterpretError:
                llm_calls += 1
                misses.append(f"{entry['id']}: schema reject")
                continue
            except llm_adapter.LLMUnavailable as exc:
                misses.append(f"{entry['id']}: unavailable ({exc})")
                continue

            if entry["expect"] == "noop":
                noop_total += 1
                if result["tool"] == "noop":
                    noop_correct += 1
                    correct += 1
                else:
                    misses.append(f"{entry['id']}: expected noop, got {result['tool']}")
                scored += 1
                continue

            scored += 1
            if result["tool"] == entry["tool"] and args_equal(
                entry.get("args_match", {}), result["args"]
            ):
                correct += 1
            else:
                misses.append(
                    f"{entry['id']}: expected {entry['tool']}{entry.get('args_match')}, "
                    f"got {result['tool']}{result['args']}"
                )
    finally:
        shutil.rmtree(root, ignore_errors=True)

    accuracy = correct / scored if scored else 0.0
    schema_rate = schema_valid / llm_calls if llm_calls else 0.0
    ok = accuracy >= GATE_MIN_TOOL_ACCURACY and schema_rate >= GATE_MIN_SCHEMA_VALID
    report = (
        f"live: accuracy {accuracy:.1%} (gate {GATE_MIN_TOOL_ACCURACY:.0%}, {correct}/{scored}), "
        f"schema-valid {schema_rate:.1%} (gate {GATE_MIN_SCHEMA_VALID:.0%}), "
        f"noop {noop_correct}/{noop_total}"
    )
    if misses:
        report += "\n  " + "\n  ".join(misses[:15])
    return ok, report


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="LLM customizer golden-set eval")
    parser.add_argument(
        "--mode",
        action="append",
        choices=["deterministic", "contract", "live"],
        help="mode(s) to run; default: deterministic + contract",
    )
    args = parser.parse_args(argv)
    modes = args.mode or ["deterministic", "contract"]

    entries = load_entries()
    if len(entries) < 120:
        print(f"FATAL: golden set too small ({len(entries)} < 120)")
        return 1
    print(f"golden set: {len(entries)} instructions")

    all_ok = True
    runners = {
        "deterministic": run_deterministic,
        "contract": run_contract,
        "live": run_live,
    }
    for mode in modes:
        ok, report = runners[mode](entries)
        print(report)
        all_ok = all_ok and ok

    print("EVAL PASS" if all_ok else "EVAL FAIL")
    return 0 if all_ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
