#!/usr/bin/env python3
"""Measures the customizer prompt by part, and what compression saves (openspec: add-headroom-prompt-compression, 1.1-1.3).

    python3 tests/measure_prompt_tokens.py                       # sizes for catalogs of 3, 50 and 200 items
    python3 tests/measure_prompt_tokens.py --sizes 10 100 500
    python3 tests/measure_prompt_tokens.py --usage-log PATH      # also summarises tokens_in from a real usage log

Uses tiktoken (cl100k_base) when it is installed and four characters per token otherwise. The numbers are an estimate:
the provider's own tokenizer differs, and its reported tokens are what cost accounting uses. The Headroom column appears
only when the package is installed.
"""

from __future__ import annotations

import argparse
import collections
import json
import os
import shutil
import sys
import tempfile

ENGINE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ENGINE_DIR not in sys.path:
    sys.path.insert(0, ENGINE_DIR)

import llm_adapter  # noqa: E402
import prompt_compression  # noqa: E402
import site_render  # noqa: E402

NEIGHBOURHOODS = ["Centro", "Jardim América", "Vila Nova", "Boa Vista"]


def counter():
    try:
        import tiktoken
        encoding = tiktoken.get_encoding("cl100k_base")
        return (lambda text: len(encoding.encode(text))), "tiktoken cl100k_base"
    except Exception:
        return prompt_compression.estimate_tokens, "four characters per token (estimate)"


def inventory_with(base: dict, items: int) -> dict:
    inv = json.loads(json.dumps(base))
    inv["item_ids"] = [{"id": f"ap-{i:03d}", "title": f"Apartamento {2 + i % 3} quartos no bairro {NEIGHBOURHOODS[i % 4]} #{i}"}
                       for i in range(items)]
    inv["files"] = sorted(set(inv["files"] + [f"img/ap-{i:03d}.svg" for i in range(items)] + [f"imovel/ap-{i:03d}" for i in range(items)]))
    return inv


def build_in(mode: str, instruction: str, inventory: dict):
    previous = os.environ.get("LLM_COMPRESSION")
    os.environ["LLM_COMPRESSION"] = mode
    os.environ["LLM_COMPRESSION_MIN_TOKENS"] = "1"  # measure the effect itself, not the threshold
    try:
        return prompt_compression.build(instruction, inventory, llm_adapter._plain_user_content)
    finally:
        if previous is None:
            os.environ.pop("LLM_COMPRESSION", None)
        else:
            os.environ["LLM_COMPRESSION"] = previous


def summarise_usage_log(path: str) -> str:
    days: dict = collections.defaultdict(lambda: [0, 0])
    with open(path, encoding="utf-8") as fh:
        for line in fh:
            try:
                record = json.loads(line)
            except ValueError:
                continue
            if record.get("ok") and record.get("tokens_in"):
                day = __import__("time").strftime("%Y-%m-%d", __import__("time").gmtime(record.get("ts", 0)))
                days[day][0] += 1
                days[day][1] += record["tokens_in"]
    if not days:
        return "usage log: no successful calls with token counts yet"
    rows = ["usage log: day, calls, tokens_in, average per call"]
    for day in sorted(days):
        calls, tokens = days[day]
        rows.append(f"  {day}  {calls:5d}  {tokens:9d}  {tokens // calls:6d}")
    return "\n".join(rows)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--sizes", type=int, nargs="+", default=[3, 50, 200])
    parser.add_argument("--usage-log")
    args = parser.parse_args(argv)
    count, how = counter()
    tmp = tempfile.mkdtemp(prefix="measure-")
    try:
        site_render.instantiate("real-estate", "measure.test", tmp)
        base = llm_adapter.build_inventory(os.path.join(tmp, "measure.test"))
    finally:
        pass
    instruction = "mude a cor do cabeçalho para #0a7"
    tools = json.dumps([{"name": n, "description": s["description"], "input_schema": s["schema"]} for n, s in llm_adapter.TOOL_SPECS.items()],
                       ensure_ascii=False)
    print(f"tokenizer: {how}\n")
    print("static parts (identical on every call):")
    print(f"  system prompt {count(llm_adapter.SYSTEM_PROMPT):6d}   tool specs {count(tools):6d}\n")
    try:
        import headroom  # noqa: F401
        have_library = True
    except ImportError:
        have_library = False
    print(f"{'items':>6} {'inventory':>10} {'total plain':>12} {'compact':>9} {'saved':>7} {'headroom':>9} {'saved':>7}  note")
    static = count(llm_adapter.SYSTEM_PROMPT) + count(tools)
    for n in args.sizes:
        inv = inventory_with(base, n)
        plain = count(llm_adapter._plain_user_content(instruction, inv))
        compact = count(build_in("compact", instruction, inv).text)
        row = f"{n:6d} {count(json.dumps(inv, ensure_ascii=False)):10d} {static + plain:12d} {static + compact:9d} {100 * (plain - compact) / plain:6.0f}%"
        if have_library:
            built = build_in("headroom", instruction, inv)
            tokens = count(built.text)
            row += f" {static + tokens:9d} {100 * (plain - tokens) / plain:6.0f}%  {built.info['compression']}" + (f" ({built.info['fallback_reason']})" if built.info["fallback_reason"] else "")
        else:
            row += f" {'-':>9} {'-':>7}  package not installed"
        print(row)
    if args.usage_log:
        print("\n" + summarise_usage_log(args.usage_log))
    shutil.rmtree(tmp, ignore_errors=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
