#!/usr/bin/env python3
"""Compare exported-symbol CRCs (vmlinux.symvers / Module.symvers) between the stock Image and root variants.

A root-manager or SUSFS patch that changes the CRC of an already exported symbol (or removes it) breaks the
kernel module ABI: vendor modules built against the stock ABI then fail to load and the device can bootloop.
New symbols added by a manager are harmless and only counted.
"""

from __future__ import annotations

import argparse
import json
import re
from pathlib import Path
from typing import Any

MAX_LISTED = 10
HEX_CRC_RE = re.compile(r"^0x[0-9a-fA-F]+$")


def parse_symvers(path: Path) -> dict[str, str]:
    """Return {symbol: crc} from a Module.symvers / vmlinux.symvers file."""
    symbols: dict[str, str] = {}
    if not path.is_file():
        return symbols
    for raw in path.read_text(encoding="utf-8", errors="replace").splitlines():
        cols = raw.split("\t")
        if len(cols) < 2:
            continue
        crc = cols[0].strip().lower()
        sym = cols[1].strip()
        if sym and HEX_CRC_RE.fullmatch(crc):
            symbols[sym] = crc
    return symbols


def modversions_enabled(symbols: dict[str, str]) -> bool:
    return any(int(crc, 16) != 0 for crc in symbols.values() if HEX_CRC_RE.fullmatch(crc))


def compare_symvers(base: dict[str, str], variant: dict[str, str]) -> dict[str, Any]:
    changed = sorted(sym for sym, crc in base.items() if sym in variant and variant[sym] != crc)
    removed = sorted(sym for sym in base if sym not in variant)
    added = sorted(sym for sym in variant if sym not in base)
    return {
        "changed": changed,
        "removed": removed,
        "added_count": len(added),
        "ok": not changed and not removed,
    }


def run_check(base_path: Path, variants: list[tuple[str, Path]]) -> dict[str, Any]:
    base = parse_symvers(base_path)
    result: dict[str, Any] = {"schema_version": 1, "base_symbols": len(base), "variants": {}, "status": "skipped"}
    if not base:
        result["reason"] = f"stock symvers not found ({base_path.name})"
        return result
    if not modversions_enabled(base):
        result["reason"] = "CONFIG_MODVERSIONS is off (all CRCs are 0x00000000)"
        return result

    all_ok = True
    for name, path in variants:
        var = parse_symvers(path)
        if not var:
            result["variants"][name] = {"ok": None, "reason": "symvers not found"}
            continue
        cmp = compare_symvers(base, var)
        result["variants"][name] = cmp
        all_ok = all_ok and cmp["ok"]
    checked = [v for v in result["variants"].values() if v.get("ok") is not None]
    result["status"] = ("ok" if all_ok else "mismatch") if checked else "skipped"
    if not checked:
        result["reason"] = "no variant symvers found"
    return result


def summary_line(result: dict[str, Any]) -> str:
    status = result.get("status")
    if status == "skipped":
        return f"skipped ({result.get('reason', 'n/a')})"
    parts: list[str] = []
    for name, info in result.get("variants", {}).items():
        if info.get("ok") is None:
            continue
        if info["ok"]:
            parts.append(f"{name} OK (+{info['added_count']} new)")
        else:
            parts.append(f"{name} {len(info['changed'])} CRC changed, {len(info['removed'])} removed")
    prefix = "OK" if status == "ok" else "MISMATCH"
    return f"{prefix}: " + ", ".join(parts)


def render_markdown(result: dict[str, Any]) -> str:
    lines = ["### KMI / Symbol CRC Guard", ""]
    if result.get("status") == "skipped":
        lines.append(f"Skipped: {result.get('reason', 'n/a')}.")
        lines.append("")
        return "\n".join(lines)
    if result.get("status") == "mismatch":
        lines.extend(
            [
                "> [!WARNING]",
                "> A variant changes or removes exported symbols of the stock kernel. Vendor modules may fail to load (bootloop risk).",
                "",
            ]
        )
    lines.extend(["| Variant | Status | CRC changed | Removed | New symbols |", "| --- | --- | --- | --- | --- |"])
    for name, info in result.get("variants", {}).items():
        if info.get("ok") is None:
            lines.append(f"| `{name}` | n/a | - | - | - |")
            continue
        changed = info["changed"]
        removed = info["removed"]
        ch_cell = ", ".join(f"`{s}`" for s in changed[:MAX_LISTED]) + (f" (+{len(changed) - MAX_LISTED})" if len(changed) > MAX_LISTED else "")
        rm_cell = ", ".join(f"`{s}`" for s in removed[:MAX_LISTED]) + (f" (+{len(removed) - MAX_LISTED})" if len(removed) > MAX_LISTED else "")
        lines.append(
            f"| `{name}` | {'OK' if info['ok'] else '**MISMATCH**'} | {ch_cell or '0'} | {rm_cell or '0'} | {info['added_count']} |"
        )
    lines.append("")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base", type=Path, required=True, help="Stock vmlinux.symvers / Module.symvers")
    parser.add_argument("--variant", action="append", default=[], help="name=path to a variant symvers (repeatable)")
    parser.add_argument("--output", type=Path, default=None, help="Optional JSON output path")
    parser.add_argument("--step-summary", type=Path, default=None, help="Optional GITHUB_STEP_SUMMARY path")
    parser.add_argument("--strict", action="store_true", help="Exit 1 when a mismatch is found")
    args = parser.parse_args(argv)

    variants: list[tuple[str, Path]] = []
    for item in args.variant:
        name, sep, raw_path = item.partition("=")
        if not sep or not name or not raw_path:
            parser.error(f"--variant must be name=path, got {item!r}")
        variants.append((name, Path(raw_path)))

    result = run_check(args.base, variants)
    result["summary"] = summary_line(result)
    if args.output is not None:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(json.dumps(result, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    if args.step_summary is not None:
        args.step_summary.parent.mkdir(parents=True, exist_ok=True)
        with args.step_summary.open("a", encoding="utf-8") as fh:
            fh.write(render_markdown(result) + "\n")
    print(f"KMI check: {result['summary']}")
    if result["status"] == "mismatch":
        print(f"::warning::KMI check: {result['summary']}")
        return 1 if args.strict else 0
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
