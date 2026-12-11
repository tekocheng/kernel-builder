#!/usr/bin/env python3
"""Plan, record, and summarize single or multi-source Fast Dry-Run compatibility matrices."""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_SOURCES_JSON = ROOT / "config" / "sources.json"

try:
    from scripts.gh_http import send_telegram_text
except ImportError:  # pragma: no cover - direct script invocation
    sys.path.insert(0, str(ROOT))
    from scripts.gh_http import send_telegram_text


def resolve_matrix_sources(kernel_source: str, sources_json: Path = DEFAULT_SOURCES_JSON) -> list[str]:
    """Expand 'all' to every configured non-custom source key, or validate a single source key."""
    sources = json.loads(sources_json.read_text(encoding="utf-8"))
    valid = sorted(key for key in sources if key != "custom")
    picked = (kernel_source or "").strip()
    if picked == "all":
        return valid
    if picked not in valid:
        raise SystemExit(f"Unknown dry-run kernel_source {picked!r}; expected 'all' or one of {', '.join(valid)}")
    return [picked]


def _read_text(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8", errors="replace").strip()
    except OSError:
        return ""


def record_result(
    release_dir: Path,
    *,
    source: str,
    device: str,
    manager: str,
    susfs: str,
    nomount: str,
    droidspaces: str,
    extra_kconfig: str,
    toolchain: str,
    lto: str,
    outcome: str,
) -> dict[str, Any]:
    """Collect one matrix leg's config-check artifacts into release/dry-run-result.json."""
    release_dir.mkdir(parents=True, exist_ok=True)
    audit: dict[str, Any] = {}
    audit_file = release_dir / "kernel-audit.json"
    if audit_file.is_file():
        try:
            audit = json.loads(audit_file.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            audit = {}

    ek_status = _read_text(release_dir / "extra-kconfig-status.txt")
    patches = [line.strip() for line in _read_text(release_dir / "custom-patches.txt").splitlines() if line.strip()]
    err_lines = [line.strip() for line in _read_text(release_dir / "build-error-summary.txt").splitlines() if line.strip()]
    error_excerpt = err_lines[0][:140] if err_lines else ""

    normalized_status = "passed" if outcome.strip().lower() == "success" else "failed"
    payload: dict[str, Any] = {
        "schema_version": 1,
        "source": source,
        "device": device,
        "manager": manager,
        "susfs": susfs,
        "nomount": nomount,
        "droidspaces": droidspaces,
        "extra_kconfig": extra_kconfig,
        "toolchain": toolchain,
        "lto": lto,
        "status": normalized_status,
        "audit_summary": str(audit.get("summary") or ""),
        "audit_warnings": list(audit.get("warnings") or []),
        "extra_kconfig_status": ek_status,
        "custom_patches": patches,
        "error_excerpt": error_excerpt,
    }
    (release_dir / "dry-run-result.json").write_text(
        json.dumps(payload, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    return payload


def load_results(results_dir: Path) -> list[dict[str, Any]]:
    """Load all dry-run-result.json files under ``results_dir`` sorted by source."""
    records: list[dict[str, Any]] = []
    if not results_dir.is_dir():
        return records
    for path in sorted(results_dir.rglob("dry-run-result.json")):
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        if isinstance(data, dict) and data.get("source"):
            records.append(data)
    records.sort(key=lambda item: str(item.get("source") or ""))
    return records


def _md_escape(value: str) -> str:
    return (value or "").replace("|", "\\|").replace("\n", " ").strip()


def render_matrix_markdown(records: list[dict[str, Any]], *, expected_sources: list[str] | None = None) -> str:
    """Render a concise Markdown compatibility matrix table for GITHUB_STEP_SUMMARY."""
    by_source = {str(r["source"]): r for r in records}
    ordered_sources = sorted(set(by_source) | set(expected_sources or []))

    passed = sum(1 for s in ordered_sources if by_source.get(s, {}).get("status") == "passed")
    total = len(ordered_sources)

    first = next((by_source[s] for s in ordered_sources if s in by_source), {})
    meta_bits: list[str] = [f"Result: **{passed}/{total} passed**"]
    if first.get("manager"):
        meta_bits.append(f"Manager: `{first['manager']}`")
    if first.get("susfs"):
        meta_bits.append(f"SUSFS: `{first['susfs']}`")
    if first.get("lto"):
        meta_bits.append(f"LTO: `{first['lto']}`")
    if first.get("extra_kconfig"):
        meta_bits.append(f"Extra Kconfig: `{_md_escape(str(first['extra_kconfig']))}`")

    heading = "## Compatibility Matrix (Fast Dry-Run)" if total > 1 else "## Fast Dry-Run Result"
    lines = [heading, "", " · ".join(meta_bits), ""]
    if not ordered_sources:
        lines.append("No dry-run results were produced.")
        lines.append("")
        return "\n".join(lines)

    lines.extend(
        [
            "| Source | Status | Toolchain | Audit | Extra Kconfig | Detail |",
            "| --- | --- | --- | --- | --- | --- |",
        ]
    )
    for src in ordered_sources:
        rec = by_source.get(src)
        if rec is None:
            lines.append(f"| `{src}` | ❌ FAIL | n/a | n/a | — | No result artifact produced |")
            continue
        ok = rec.get("status") == "passed"
        status_cell = "✅ PASS" if ok else "❌ FAIL"
        tc_cell = f"`{_md_escape(str(rec.get('toolchain') or 'auto'))}`"
        audit_cell = _md_escape(str(rec.get("audit_summary") or ("OK" if ok else "—")))
        ek_cell = _md_escape(str(rec.get("extra_kconfig_status") or "—"))
        detail_parts: list[str] = []
        if not ok and rec.get("error_excerpt"):
            detail_parts.append(_md_escape(str(rec["error_excerpt"])))
        for warn in rec.get("audit_warnings") or []:
            detail_parts.append(f"⚠️ {_md_escape(str(warn))}")
        if rec.get("custom_patches"):
            detail_parts.append("patches: " + ", ".join(f"`{p}`" for p in rec["custom_patches"]))
        detail_cell = " · ".join(detail_parts) if detail_parts else "—"
        lines.append(f"| `{src}` | {status_cell} | {tc_cell} | {audit_cell} | {ek_cell} | {detail_cell} |")

    lines.append("")
    return "\n".join(lines)


def render_telegram_summary(
    records: list[dict[str, Any]],
    *,
    expected_sources: list[str] | None = None,
    run_url: str = "",
) -> str:
    """Render a compact Telegram summary of the dry-run compatibility matrix."""
    by_source = {str(r["source"]): r for r in records}
    ordered_sources = sorted(set(by_source) | set(expected_sources or []))
    passed = [s for s in ordered_sources if by_source.get(s, {}).get("status") == "passed"]
    failed = [s for s in ordered_sources if s not in passed]
    status_label = "PASS" if not failed and ordered_sources else "FAIL"

    first = next((by_source[s] for s in ordered_sources if s in by_source), {})
    ctx_bits = [b for b in (first.get("manager"), f"susfs={first['susfs']}" if first.get("susfs") else "", f"lto={first['lto']}" if first.get("lto") else "") if b]
    ctx = f" ({' / '.join(ctx_bits)})" if ctx_bits else ""
    lines = [f"[{status_label}] Dry-Run Matrix: {len(passed)}/{len(ordered_sources)} passed{ctx}"]
    if first.get("extra_kconfig"):
        lines.append(f"Extra Kconfig: {first['extra_kconfig']}")
    if failed:
        lines.append("Failed: " + ", ".join(failed))
    elif passed:
        lines.append("Sources: " + ", ".join(passed))
    if run_url:
        lines.append(run_url)
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--plan", action="store_true", help="Resolve kernel_source ('all' or single) to a JSON matrix array")
    mode.add_argument("--record-result", action="store_true", help="Write release/dry-run-result.json for one matrix leg")
    mode.add_argument("--summarize", action="store_true", help="Aggregate all dry-run-result.json files into a Markdown table")

    parser.add_argument("--sources", type=Path, default=DEFAULT_SOURCES_JSON)
    parser.add_argument("--kernel-source", default="")
    parser.add_argument("--github-output", type=Path, default=None)

    parser.add_argument("--release-dir", type=Path, default=Path("release"))
    parser.add_argument("--source", default="")
    parser.add_argument("--device", default="marble")
    parser.add_argument("--manager", default="")
    parser.add_argument("--susfs", default="")
    parser.add_argument("--nomount", default="")
    parser.add_argument("--droidspaces", default="false")
    parser.add_argument("--extra-kconfig", default="")
    parser.add_argument("--toolchain", default="")
    parser.add_argument("--lto", default="")
    parser.add_argument("--outcome", default="success")

    parser.add_argument("--results-dir", type=Path, default=Path("dry-run-results"))
    parser.add_argument("--expected-sources-json", default="")
    parser.add_argument("--step-summary", type=Path, default=None)
    parser.add_argument("--send-telegram", action="store_true")
    parser.add_argument("--run-url", default="")
    args = parser.parse_args(argv)

    if args.plan:
        matrix = resolve_matrix_sources(args.kernel_source, args.sources)
        matrix_json = json.dumps(matrix, separators=(",", ":"))
        print(matrix_json)
        if args.github_output is not None:
            args.github_output.parent.mkdir(parents=True, exist_ok=True)
            with args.github_output.open("a", encoding="utf-8") as fh:
                fh.write(f"sources={matrix_json}\n")
                fh.write(f"count={len(matrix)}\n")
        return 0

    if args.record_result:
        if not args.source:
            parser.error("--source is required with --record-result")
        payload = record_result(
            args.release_dir,
            source=args.source,
            device=args.device,
            manager=args.manager,
            susfs=args.susfs,
            nomount=args.nomount,
            droidspaces=args.droidspaces,
            extra_kconfig=args.extra_kconfig,
            toolchain=args.toolchain,
            lto=args.lto,
            outcome=args.outcome,
        )
        print(f"Recorded dry-run result for {payload['source']}: {payload['status']}")
        return 0

    expected: list[str] = []
    if args.expected_sources_json:
        try:
            parsed = json.loads(args.expected_sources_json)
            if isinstance(parsed, list):
                expected = [str(item) for item in parsed if str(item).strip()]
        except json.JSONDecodeError:
            expected = []

    records = load_results(args.results_dir)
    md = render_matrix_markdown(records, expected_sources=expected)
    print(md)
    if args.step_summary is not None:
        args.step_summary.parent.mkdir(parents=True, exist_ok=True)
        with args.step_summary.open("a", encoding="utf-8") as fh:
            fh.write(md)

    if args.send_telegram:
        msg = render_telegram_summary(records, expected_sources=expected, run_url=args.run_url)
        send_telegram_text(
            os.environ.get("TELEGRAM_BOT_TOKEN", ""),
            os.environ.get("TELEGRAM_CHAT_ID", ""),
            msg,
            default_topic=os.environ.get("TELEGRAM_TOPIC_ID", ""),
            label="Telegram dry-run matrix summary",
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
