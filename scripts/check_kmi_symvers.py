#!/usr/bin/env python3
"""Compare exported-symbol CRCs (vmlinux.symvers / Module.symvers) between the stock Image and root variants.

A root-manager or SUSFS patch that changes the CRC of an already exported symbol (or removes it) breaks the
kernel module ABI: vendor modules built against the stock ABI then fail to load and the device can bootloop.
New symbols added by a manager are harmless and only counted.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
from pathlib import Path
from typing import Any

MAX_LISTED = 10
MAX_COMPACT_SAMPLE = 5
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


def symvers_digest(symbols: dict[str, str]) -> str:
    """Return a deterministic 16-hex SHA-256 fingerprint over sorted symbol=crc pairs."""
    if not symbols:
        return ""
    h = hashlib.sha256()
    for sym in sorted(symbols):
        h.update(f"{sym}={symbols[sym]}\n".encode("utf-8"))
    return h.hexdigest()[:16]


def compare_symvers(base: dict[str, str], variant: dict[str, str]) -> dict[str, Any]:
    changed = sorted(sym for sym, crc in base.items() if sym in variant and variant[sym] != crc)
    removed = sorted(sym for sym in base if sym not in variant)
    added = sorted(sym for sym in variant if sym not in base)
    return {
        "changed": changed,
        "removed": removed,
        "added_count": len(added),
        "digest": symvers_digest(variant),
        "ok": not changed and not removed,
    }


def run_check(base_path: Path, variants: list[tuple[str, Path]]) -> dict[str, Any]:
    base = parse_symvers(base_path)
    result: dict[str, Any] = {
        "schema_version": 1,
        "base_symbols": len(base),
        "base_digest": symvers_digest(base),
        "variants": {},
        "status": "skipped",
    }
    if not base:
        result["reason"] = f"stock symvers not found ({base_path.name})"
        return result
    if not modversions_enabled(base):
        result["reason"] = "CONFIG_MODVERSIONS is off (all CRCs are 0x00000000)"
        return result

    all_ok = True
    changed_total = 0
    removed_total = 0
    added_total = 0
    for name, path in variants:
        var = parse_symvers(path)
        if not var:
            result["variants"][name] = {"ok": None, "reason": "symvers not found"}
            continue
        cmp = compare_symvers(base, var)
        result["variants"][name] = cmp
        all_ok = all_ok and cmp["ok"]
        changed_total += len(cmp["changed"])
        removed_total += len(cmp["removed"])
        added_total += int(cmp["added_count"])
    checked = [v for v in result["variants"].values() if v.get("ok") is not None]
    result["status"] = ("ok" if all_ok else "mismatch") if checked else "skipped"
    result["changed_total"] = changed_total
    result["removed_total"] = removed_total
    result["added_total"] = added_total
    if not checked:
        result["reason"] = "no variant symvers found"
    return result


def compact_kmi_summary(kmi_data: dict[str, Any] | None) -> dict[str, Any] | None:
    """Distill a full kmi-check.json object into a compact release-audit marker payload."""
    if not isinstance(kmi_data, dict):
        return None
    status = str(kmi_data.get("status") or "").strip().lower()
    if not status:
        return None
    changed_syms: list[str] = []
    removed_syms: list[str] = []
    added_total = 0
    variants = kmi_data.get("variants")
    if isinstance(variants, dict):
        for info in variants.values():
            if not isinstance(info, dict) or info.get("ok") is None:
                continue
            for s in info.get("changed") or []:
                if isinstance(s, str) and s not in changed_syms:
                    changed_syms.append(s)
            for s in info.get("removed") or []:
                if isinstance(s, str) and s not in removed_syms:
                    removed_syms.append(s)
            added_total += int(info.get("added_count") or 0)
    else:
        changed_syms = [str(s) for s in (kmi_data.get("changed_sample") or []) if isinstance(s, str)]
        removed_syms = [str(s) for s in (kmi_data.get("removed_sample") or []) if isinstance(s, str)]
        added_total = int(kmi_data.get("added_count") or kmi_data.get("added_total") or 0)

    changed_count = int(kmi_data.get("changed_count") or kmi_data.get("changed_total") or len(changed_syms))
    removed_count = int(kmi_data.get("removed_count") or kmi_data.get("removed_total") or len(removed_syms))

    summary: dict[str, Any] = {
        "status": status,
        "base_symbols": int(kmi_data.get("base_symbols") or 0),
        "changed_count": changed_count,
        "removed_count": removed_count,
        "added_count": added_total,
    }
    digest = str(kmi_data.get("base_digest") or kmi_data.get("digest") or "").strip()
    if digest:
        summary["digest"] = digest[:16]
    if changed_syms:
        summary["changed_sample"] = sorted(changed_syms)[:MAX_COMPACT_SAMPLE]
    if removed_syms:
        summary["removed_sample"] = sorted(removed_syms)[:MAX_COMPACT_SAMPLE]
    return summary


def compare_kmi_summaries(
    prev_kmi: dict[str, Any] | None,
    cur_kmi: dict[str, Any] | None,
) -> dict[str, Any]:
    """Compare two compact KMI summaries across consecutive releases."""
    prev = prev_kmi if isinstance(prev_kmi, dict) else {}
    cur = cur_kmi if isinstance(cur_kmi, dict) else {}
    prev_status = str(prev.get("status") or "").lower()
    cur_status = str(cur.get("status") or "").lower()
    prev_base = int(prev.get("base_symbols") or 0)
    cur_base = int(cur.get("base_symbols") or 0)
    base_delta = cur_base - prev_base if (prev_base > 0 and cur_base > 0) else 0
    prev_digest = str(prev.get("digest") or "")
    cur_digest = str(cur.get("digest") or "")
    digest_changed = bool(prev_digest and cur_digest and prev_digest != cur_digest)
    cur_changed = int(cur.get("changed_count") or 0)
    cur_removed = int(cur.get("removed_count") or 0)
    prev_changed = int(prev.get("changed_count") or 0)
    prev_removed = int(prev.get("removed_count") or 0)

    warnings: list[str] = []
    if cur_status == "mismatch":
        if prev_status == "ok":
            warnings.append(
                f"KMI ABI regressed (ok -> mismatch: {cur_changed} CRC changed, {cur_removed} removed)"
            )
        else:
            warnings.append(
                f"KMI ABI mismatch ({cur_changed} CRC changed, {cur_removed} removed)"
            )
    elif digest_changed and base_delta < 0:
        warnings.append(
            f"Base KMI symvers digest changed ({prev_digest[:8]} -> {cur_digest[:8]}, {base_delta} symbols)"
        )

    return {
        "has_data": bool(cur_status or prev_status),
        "prev_status": prev_status,
        "cur_status": cur_status,
        "prev_base_symbols": prev_base,
        "cur_base_symbols": cur_base,
        "base_symbols_delta": base_delta,
        "prev_digest": prev_digest,
        "cur_digest": cur_digest,
        "digest_changed": digest_changed,
        "cur_changed": cur_changed,
        "cur_removed": cur_removed,
        "changed_delta": cur_changed - prev_changed,
        "removed_delta": cur_removed - prev_removed,
        "warnings": warnings,
    }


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
