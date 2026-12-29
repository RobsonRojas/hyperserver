"""Golden-set eval runner for the LLM customizer.

Modes (combine freely):

- ``deterministic``: every golden entry expected to be handled by the regex
  interpreter must succeed with the LLM disabled (zero-regression gate).
- ``contract``: every golden tool/args expectation must be valid against the
  closed tool catalog and executable against a fresh fixture site (offline,
  CI-safe: catches catalog/schema drift and bad golden entries).
- ``wiring-contract`` / ``wiring-live``: the scenarios of a page that wires itself to a document template (tests/eval_wiring.py): the
  reference solutions offline (CI), and the real model on the real agent loop (needs a key; gate: 90% of at least 12 scenarios).
- ``live``: real provider calls (needs ANTHROPIC_API_KEY / GOOGLE_AI_API_KEY)
  measured against the golden set. Gates: >=95% correct tool calls,
  >=98% first-attempt schema-valid answers, deterministic corpus untouched.

Usage:
    python3 tests/run_eval.py --mode deterministic --mode contract   # CI
    python3 tests/run_eval.py --mode live                            # with keys
    python3 tests/run_eval.py --mode wiring-live                     # the "Desmultado level" scenarios with the real model (keys, costs money)
    python3 tests/run_eval.py --compare-compression                  # live, compression off vs on (needs headroom-ai)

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
import prompt_compression  # noqa: E402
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


def pad_inventory(inventory: dict, extra_items: int) -> dict:
    """The inventory of a larger catalog: the real items first, then synthetic ones. Only the inventory grows (the site and
    the golden instructions are unchanged), which is what makes prompt compression worth measuring."""
    if extra_items <= 0:
        return inventory
    padded = json.loads(json.dumps(inventory))
    hoods = ["Centro", "Jardim América", "Vila Nova", "Boa Vista"]
    padded["item_ids"] = list(padded.get("item_ids", [])) + [
        {"id": f"zz-{i:03d}", "title": f"Apartamento {2 + i % 3} quartos no bairro {hoods[i % 4]} #{i}"} for i in range(extra_items)]
    return padded


def run_live(entries: list[dict]) -> tuple[bool, str]:
    result = score_live(entries)
    return result["ok"], result["report"]


def score_live(entries: list[dict], extra_items: int = 0) -> dict:
    """Live scoring. Returns the numbers as well as the report, so two runs can be compared."""
    if not (os.environ.get("ANTHROPIC_API_KEY") or os.environ.get("GOOGLE_AI_API_KEY")):
        return {"ok": False, "report": "live: no API key configured (set ANTHROPIC_API_KEY or GOOGLE_AI_API_KEY)",
                "accuracy": 0.0, "schema_rate": 0.0, "tokens_in": 0, "calls": 0, "applied": 0}

    root = tempfile.mkdtemp(prefix="eval-live-")
    correct = 0
    scored = 0
    schema_valid = 0
    llm_calls = 0
    tokens_in = 0
    applied = 0
    noop_correct = 0
    noop_total = 0
    misses = []
    try:
        fixture = make_fixture(root)
        inventory = pad_inventory(llm_adapter.build_inventory(fixture), extra_items)
        for entry in entries:
            if entry["expect"] == "deterministic":
                continue  # live scoring covers LLM-reachable instructions only
            try:
                result = llm_adapter.interpret(
                    entry["instruction"], inventory, site_dir=fixture
                )
                llm_calls += 1
                schema_valid += 1
                tokens_in += result.get("tokens_in", 0)
                if prompt_compression.build(entry["instruction"], inventory, llm_adapter._plain_user_content).info["compression"] == "applied":
                    applied += 1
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
    return {"ok": ok, "report": report, "accuracy": accuracy, "schema_rate": schema_rate, "tokens_in": tokens_in,
            "calls": llm_calls, "applied": applied}


# Acceptance rule for enabling prompt compression (openspec: add-headroom-prompt-compression, 5.2): no loss of tool accuracy
# or of schema validity, compression actually applied, and at least this much saved on a large catalog.
COMPRESSION_MIN_SAVING = 0.10
COMPRESSION_MIN_APPLIED = 0.90
COMPRESSION_CATALOG_ITEMS = 60


def decide_compression(baseline: dict, compressed: dict) -> tuple[bool, str]:
    """Pure decision from two scored runs (off, then compression on). Returns (enable, explanation)."""
    if baseline["calls"] == 0 or compressed["calls"] == 0:
        return False, "no live calls were made: nothing to compare"
    saving = 1 - compressed["tokens_in"] / baseline["tokens_in"] if baseline["tokens_in"] else 0.0
    applied = compressed["applied"] / compressed["calls"]
    reasons = []
    if compressed["accuracy"] < baseline["accuracy"]:
        reasons.append(f"tool accuracy fell from {baseline['accuracy']:.1%} to {compressed['accuracy']:.1%}")
    if compressed["schema_rate"] < baseline["schema_rate"]:
        reasons.append(f"schema validity fell from {baseline['schema_rate']:.1%} to {compressed['schema_rate']:.1%}")
    if applied < COMPRESSION_MIN_APPLIED:
        reasons.append(f"compression was applied on only {applied:.0%} of calls (needs {COMPRESSION_MIN_APPLIED:.0%}); the guard falls back too often")
    if saving < COMPRESSION_MIN_SAVING:
        reasons.append(f"input tokens fell only {saving:.1%} (needs {COMPRESSION_MIN_SAVING:.0%})")
    if reasons:
        return False, "KEEP OFF: " + "; ".join(reasons)
    return True, f"ENABLE: accuracy {baseline['accuracy']:.1%} -> {compressed['accuracy']:.1%}, input tokens -{saving:.1%}, applied on {applied:.0%} of calls"


def run_compression_comparison(entries: list[dict], items: int = COMPRESSION_CATALOG_ITEMS) -> tuple[bool, str]:
    """Live run of the golden set with compression off and with it on, over a large catalog, and the decision.
    Fails (non-zero exit) only on a regression; 'keep off' because the saving is small is a decision, not a failure."""
    saved = {k: os.environ.get(k) for k in ("LLM_COMPRESSION", "LLM_COMPRESSION_MIN_TOKENS")}
    try:
        os.environ["LLM_COMPRESSION_MIN_TOKENS"] = saved["LLM_COMPRESSION_MIN_TOKENS"] or "800"
        os.environ["LLM_COMPRESSION"] = "off"
        baseline = score_live(entries, extra_items=items)
        os.environ["LLM_COMPRESSION"] = "headroom"
        compressed = score_live(entries, extra_items=items)
    finally:
        for key, value in saved.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value
    if baseline["calls"] == 0:
        return False, baseline["report"]
    enable, why = decide_compression(baseline, compressed)
    regression = compressed["accuracy"] < baseline["accuracy"] or compressed["schema_rate"] < baseline["schema_rate"]
    report = (f"compression comparison over a {items}-item catalog ({baseline['calls']} calls each)\n"
              f"  off      : accuracy {baseline['accuracy']:.1%}, schema-valid {baseline['schema_rate']:.1%}, input tokens {baseline['tokens_in']}\n"
              f"  headroom : accuracy {compressed['accuracy']:.1%}, schema-valid {compressed['schema_rate']:.1%}, input tokens {compressed['tokens_in']}, "
              f"applied {compressed['applied']}/{compressed['calls']}\n  {why}")
    return not regression, report


# ---- scenarios of the page that wires itself to a document template (openspec: ai-edit-reaches-desmultado-quality, group 6) -----------------
WIRING_GATE_SCENARIOS = 0.90     # share of scenarios the real model must get right
WIRING_GATE_MIN_SCENARIOS = 12


def run_wiring_contract(_entries: list[dict]) -> tuple[bool, str]:
    """Offline: the reference solution of every scenario, applied with the real tools, meets the scenario's expectations; and without its
    last step it does not (so the checks are not vacuous)."""
    import eval_wiring
    usable = [s for s in eval_wiring.SCENARIOS if eval_wiring.available(s)]
    failures = []
    if len(usable) < WIRING_GATE_MIN_SCENARIOS:
        failures.append(f"only {len(usable)} scenarios can run (need {WIRING_GATE_MIN_SCENARIOS})")
    for scenario in usable:
        problems = eval_wiring.run_reference(scenario)
        if problems:
            failures.append(f"{scenario['id']}: the reference solution fails its own checks ({'; '.join(problems[:2])})")
        elif not scenario["expect"].get("refuses") and not eval_wiring.run_without_last_step(scenario):
            failures.append(f"{scenario['id']}: the checks pass even without the last step (they check too little)")
    skipped = len(eval_wiring.SCENARIOS) - len(usable)
    report = f"wiring-contract: {len(usable) - len(failures)}/{len(usable)} scenarios consistent" + (f" ({skipped} skipped: page not present)" if skipped else "")
    if failures:
        report += "\n  " + "\n  ".join(failures[:12])
    return not failures, report


def run_wiring_live(_entries: list[dict]) -> tuple[bool, str]:
    """The real model on the real agent loop, one run per scenario. Needs an API key and costs money (about one request per step).
    Gate: at least WIRING_GATE_SCENARIOS of the scenarios right. The pages that were produced go to EVAL_WIRING_OUT (default: a temp folder
    printed in the report) so the browser test can drive them: EVAL_WIRING_RESULTS=<folder> python3 -m unittest tests.test_esign -k wiring_scenarios."""
    if not (os.environ.get("ANTHROPIC_API_KEY") or os.environ.get("GOOGLE_AI_API_KEY")):
        return False, "wiring-live: no API key configured (set ANTHROPIC_API_KEY or GOOGLE_AI_API_KEY)"
    import eval_wiring
    only = [x for x in os.environ.get("EVAL_WIRING_ONLY", "").split(",") if x]
    out_dir = os.environ.get("EVAL_WIRING_OUT") or tempfile.mkdtemp(prefix="eval-wiring-out-")
    saved = {k: os.environ.get(k) for k in ("LLM_ENABLED", "LLM_AGENT_LOOP", "LLM_USAGE_LOG_PATH", "LLM_BUDGET_STATE_PATH")}
    state_dir = tempfile.mkdtemp(prefix="eval-wiring-state-")
    os.environ.setdefault("LLM_ENABLED", "true")
    os.environ["LLM_AGENT_LOOP"] = "true"
    os.environ.setdefault("LLM_USAGE_LOG_PATH", os.path.join(state_dir, "usage.jsonl"))
    os.environ.setdefault("LLM_BUDGET_STATE_PATH", os.path.join(state_dir, "budget.json"))
    results = []
    try:
        for scenario in eval_wiring.SCENARIOS:
            if (only and scenario["id"] not in only) or not eval_wiring.available(scenario):
                continue
            results.append(eval_wiring.run_live(scenario, out_dir))
    finally:
        for key, value in saved.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value
        shutil.rmtree(state_dir, ignore_errors=True)
    right = sum(1 for r in results if r["ok"])
    rate = right / len(results) if results else 0.0
    cost = sum(r["cost_usd"] for r in results)
    steps = sum(r["steps"] for r in results)
    ok = len(results) >= WIRING_GATE_MIN_SCENARIOS and rate >= WIRING_GATE_SCENARIOS
    lines = [f"wiring-live: {right}/{len(results)} scenarios right ({rate:.0%}, gate {WIRING_GATE_SCENARIOS:.0%} of at least {WIRING_GATE_MIN_SCENARIOS}); "
             f"{steps} model steps, about US$ {cost:.3f}; pages in {out_dir}"]
    for r in results:
        mark = "ok  " if r["ok"] else "FAIL"
        lines.append(f"  {mark} {r['id']:<26} {r['outcome'] or 'error':<8} {r['steps']:>2} steps US$ {r['cost_usd']:.3f}" + ("" if r["ok"] else "  -> " + "; ".join(r["problems"][:2] or [r.get("detail", "")]) + (f"  [{r['detail']}]" if r.get("detail") and r["outcome"] != "applied" else "")))
    return ok, "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="LLM customizer golden-set eval")
    parser.add_argument(
        "--mode",
        action="append",
        choices=["deterministic", "contract", "live", "wiring-contract", "wiring-live"],
        help="mode(s) to run; default: deterministic + contract",
    )
    parser.add_argument(
        "--compare-compression",
        action="store_true",
        help="live: run the golden set with prompt compression off and on over a large catalog, and print the decision",
    )
    parser.add_argument("--catalog-items", type=int, default=COMPRESSION_CATALOG_ITEMS, help="catalog size for --compare-compression")
    args = parser.parse_args(argv)
    if args.compare_compression:
        ok, report = run_compression_comparison(load_entries(), items=args.catalog_items)
        print(report)
        print("COMPARISON DONE" if ok else "COMPARISON FAILED (regression or no live calls)")
        return 0 if ok else 1
    modes = args.mode or ["deterministic", "contract", "wiring-contract"]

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
        "wiring-contract": run_wiring_contract,
        "wiring-live": run_wiring_live,
    }
    for mode in modes:
        ok, report = runners[mode](entries)
        print(report)
        all_ok = all_ok and ok

    print("EVAL PASS" if all_ok else "EVAL FAIL")
    return 0 if all_ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
