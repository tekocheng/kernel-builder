#!/usr/bin/env python3
"""Compare built kernel audit snapshots against the previous GitHub Release."""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import urllib.error
from pathlib import Path
from typing import Any, Callable

ROOT = Path(__file__).resolve().parent.parent

try:
    from scripts.gh_http import github_headers, http_get_text
except ImportError:  # pragma: no cover - direct script invocation
    sys.path.insert(0, str(ROOT))
    from scripts.gh_http import github_headers, http_get_text

AUDIT_MARKER_RE = re.compile(r"<!--\s*release-audit:(\{.*?\})\s*-->")
REPRO_MARKER_RE = re.compile(r"<!--\s*release-reproduce:(\{.*?\})\s*-->")

# Alert if kernel Image size jumps or shrinks by >= 2 MiB between consecutive releases.
IMAGE_DELTA_WARN_BYTES = 2 * 1024 * 1024


def _http_get_text(url: str, *, headers: dict[str, str] | None = None, timeout: int = 20) -> str:
    return http_get_text(
        url,
        headers=headers,
        timeout=timeout,
        user_agent="kernel-builder-release-diff",
    )


def collect_audit_snapshot(artifacts_dir: Path) -> dict[str, Any]:
    """Collect a compact, marker-safe audit snapshot from downloaded workflow artifacts."""
    entries: list[dict[str, Any]] = []
    device = ""
    source = ""

    for path in sorted(artifacts_dir.rglob("build-manifest.json")):
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        dev = str((data.get("device") or {}).get("key") or "")
        src = str((data.get("source") or {}).get("key") or "")
        mgr = str((data.get("manager") or {}).get("key") or "")
        if not device and dev:
            device = dev
        if not source and src:
            source = src
        build = data.get("build") or {}
        audit = build.get("audit") if isinstance(build.get("audit"), dict) else {}
        cfg = audit.get("config") if isinstance(audit.get("config"), dict) else {}
        zip_entry = next(
            (a for a in (data.get("artifacts") or []) if str(a.get("name", "")).endswith(".zip")),
            None,
        )
        entries.append(
            {
                "key": f"{src}/{mgr}" if mgr else src or path.parent.name,
                "zip_name": str((zip_entry or {}).get("name") or ""),
                "image_size_bytes": int(audit.get("image_size_bytes") or 0),
                "modules_count": int(audit.get("modules_count") or 0),
                "dtbs_count": int(audit.get("dtbs_count") or 0),
                "lto": str(cfg.get("lto") or ""),
                "cfi": str(cfg.get("cfi") or ""),
                "ksu": str(cfg.get("ksu") or ""),
                "susfs": str(cfg.get("susfs") or ""),
                "nomount": str(cfg.get("nomount") or ""),
                "tcp_cong": str(cfg.get("tcp_cong") or ""),
                "tracked": dict(cfg.get("tracked") or {}),
            }
        )

    for path in sorted(artifacts_dir.rglob("pzqqt-manifest.json")):
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        variant = str(data.get("variant_label") or "pzqqt").lower()
        if not device:
            device = "marble"
        if not source:
            source = variant
        audit = data.get("kernel_audit") if isinstance(data.get("kernel_audit"), dict) else {}
        cfg = audit.get("config") if isinstance(audit.get("config"), dict) else {}
        entries.append(
            {
                "key": variant,
                "zip_name": str(data.get("zip_name") or ""),
                "image_size_bytes": int(audit.get("image_size_bytes") or 0),
                "modules_count": int(audit.get("modules_count") or 0),
                "dtbs_count": int(audit.get("dtbs_count") or 0),
                "lto": str(cfg.get("lto") or ""),
                "cfi": str(cfg.get("cfi") or ""),
                "ksu": str(cfg.get("ksu") or ""),
                "susfs": str(cfg.get("susfs") or ""),
                "nomount": str(cfg.get("nomount") or ""),
                "tcp_cong": str(cfg.get("tcp_cong") or ""),
                "tracked": dict(cfg.get("tracked") or {}),
            }
        )

    return {
        "v": 1,
        "device": device,
        "source": source,
        "entries": entries,
    }


def collect_reproduce_snapshot(artifacts_dir: Path) -> dict[str, Any]:
    """Collect compact reproduce specs from downloaded workflow artifacts."""
    items: list[dict[str, Any]] = []
    for path in sorted(artifacts_dir.rglob("reproduce.json")):
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        if isinstance(data, dict) and data.get("workflow") and isinstance(data.get("inputs"), dict):
            items.append(
                {
                    "workflow": str(data["workflow"]),
                    "inputs": {str(k): str(v) for k, v in data["inputs"].items() if str(v) != ""},
                }
            )
    return {"v": 1, "items": items}


def encode_marker(prefix: str, payload: dict[str, Any]) -> str:
    raw = json.dumps(payload, separators=(",", ":"), sort_keys=True)
    # Prevent accidental HTML comment termination inside values.
    safe = raw.replace("--", "\\u002d\\u002d")
    return f"<!-- {prefix}:{safe} -->"


def parse_audit_marker(body: str) -> dict[str, Any] | None:
    match = AUDIT_MARKER_RE.search(body or "")
    if not match:
        return None
    try:
        data = json.loads(match.group(1))
    except json.JSONDecodeError:
        return None
    return data if isinstance(data, dict) and isinstance(data.get("entries"), list) else None


def parse_reproduce_marker(body: str) -> dict[str, Any] | None:
    match = REPRO_MARKER_RE.search(body or "")
    if not match:
        return None
    try:
        data = json.loads(match.group(1))
    except json.JSONDecodeError:
        return None
    return data if isinstance(data, dict) and isinstance(data.get("items"), list) else None


def find_previous_release_audit(
    repository: str,
    *,
    device: str,
    source: str,
    current_tag: str = "",
    token: str = "",
    getter: Callable[..., str] = _http_get_text,
) -> tuple[str, dict[str, Any]] | None:
    if not repository or "/" not in repository or not source:
        return None
    headers = github_headers(token, user_agent="kernel-builder-release-diff")
    url = f"https://api.github.com/repos/{repository}/releases?per_page=100"
    try:
        releases = json.loads(getter(url, headers=headers))
    except (urllib.error.URLError, json.JSONDecodeError, OSError):
        return None
    if not isinstance(releases, list):
        return None
    for rel in releases:
        if not isinstance(rel, dict):
            continue
        tag = str(rel.get("tag_name") or "")
        if current_tag and tag == current_tag:
            continue
        parsed = parse_audit_marker(str(rel.get("body") or ""))
        if not parsed:
            continue
        if str(parsed.get("source") or "") != source:
            continue
        if device and str(parsed.get("device") or "") not in ("", device):
            continue
        return tag, parsed
    return None


def _fmt_mib(size_bytes: int) -> str:
    return f"{size_bytes / (1024 * 1024):.2f} MiB"


def _fmt_signed_mib(delta_bytes: int) -> str:
    sign = "+" if delta_bytes >= 0 else "-"
    return f"{sign}{abs(delta_bytes) / (1024 * 1024):.2f} MiB"


def _fmt_signed_int(delta: int) -> str:
    return f"+{delta}" if delta >= 0 else str(delta)


def diff_snapshots(
    current: dict[str, Any],
    previous: dict[str, Any],
    previous_tag: str,
) -> dict[str, Any]:
    prev_entries = previous.get("entries") or []
    prev_by_key = {str(item.get("key") or ""): item for item in prev_entries if isinstance(item, dict)}

    rows: list[dict[str, Any]] = []
    warnings: list[str] = []

    for cur in current.get("entries") or []:
        if not isinstance(cur, dict):
            continue
        key = str(cur.get("key") or cur.get("zip_name") or "kernel")
        prev = prev_by_key.get(key)
        if prev is None and len(prev_entries) == 1 and len(current.get("entries") or []) == 1:
            prev = prev_entries[0]
        if prev is None:
            continue

        cur_img = int(cur.get("image_size_bytes") or 0)
        prev_img = int(prev.get("image_size_bytes") or 0)
        img_delta = cur_img - prev_img if (cur_img > 0 and prev_img > 0) else 0

        cur_mod = int(cur.get("modules_count") or 0)
        prev_mod = int(prev.get("modules_count") or 0)
        mod_delta = cur_mod - prev_mod

        cur_dtb = int(cur.get("dtbs_count") or 0)
        prev_dtb = int(prev.get("dtbs_count") or 0)
        dtb_delta = cur_dtb - prev_dtb

        entry_warnings: list[str] = []
        if cur_img > 0 and prev_img > 0 and abs(img_delta) >= IMAGE_DELTA_WARN_BYTES:
            entry_warnings.append(f"Image size changed by {_fmt_signed_mib(img_delta)}")
        if prev_mod > 0 and mod_delta < 0:
            entry_warnings.append(f"Modules dropped ({prev_mod} -> {cur_mod})")
        if prev.get("cfi") == "y" and cur.get("cfi") == "n":
            entry_warnings.append("CFI disabled (y -> n)")
        lto_rank = {"none": 0, "thin": 1, "full": 2}
        if (
            prev.get("lto") in lto_rank
            and cur.get("lto") in lto_rank
            and lto_rank[cur["lto"]] < lto_rank[prev["lto"]]
        ):
            entry_warnings.append(f"LTO downgraded ({prev['lto']} -> {cur['lto']})")

        cur_tracked = cur.get("tracked") if isinstance(cur.get("tracked"), dict) else {}
        prev_tracked = prev.get("tracked") if isinstance(prev.get("tracked"), dict) else {}
        cfg_changes: list[str] = []
        for sym in sorted(set(cur_tracked) | set(prev_tracked)):
            old_v = prev_tracked.get(sym)
            new_v = cur_tracked.get(sym)
            if old_v == new_v:
                continue
            if old_v is None:
                cfg_changes.append(f"+CONFIG_{sym}={new_v}")
            elif new_v is None:
                cfg_changes.append(f"-CONFIG_{sym} (was {old_v})")
            else:
                cfg_changes.append(f"CONFIG_{sym}: {old_v} -> {new_v}")

        warnings.extend(f"`{key}`: {w}" for w in entry_warnings)
        rows.append(
            {
                "key": key,
                "zip_name": str(cur.get("zip_name") or ""),
                "cur_img": cur_img,
                "prev_img": prev_img,
                "img_delta": img_delta,
                "cur_mod": cur_mod,
                "prev_mod": prev_mod,
                "mod_delta": mod_delta,
                "cur_dtb": cur_dtb,
                "prev_dtb": prev_dtb,
                "dtb_delta": dtb_delta,
                "cfg_changes": cfg_changes,
                "warnings": entry_warnings,
            }
        )

    return {
        "previous_tag": previous_tag,
        "rows": rows,
        "warnings": warnings,
    }


def render_diff_markdown(diff: dict[str, Any]) -> str:
    rows = diff.get("rows") or []
    if not rows:
        return ""
    prev_tag = str(diff.get("previous_tag") or "previous")
    lines = [f"### Diff vs Previous Release (`{prev_tag}`)", ""]
    warnings = diff.get("warnings") or []
    if warnings:
        lines.append("> [!WARNING]")
        for item in warnings:
            lines.append(f"> - Regression alert — {item}")
        lines.append("")

    lines.extend(["| Target | Image Size | Modules | DTBs | Key `.config` Changes |", "| --- | --- | --- | --- | --- |"])
    for row in rows:
        if row["cur_img"] > 0 and row["prev_img"] > 0:
            img_cell = f"`{_fmt_mib(row['cur_img'])}` (`{_fmt_signed_mib(row['img_delta'])}`)"
        elif row["cur_img"] > 0:
            img_cell = f"`{_fmt_mib(row['cur_img'])}`"
        else:
            img_cell = "n/a"
        mod_cell = (
            f"`{row['cur_mod']}` (`{_fmt_signed_int(row['mod_delta'])}`)"
            if (row["cur_mod"] > 0 or row["prev_mod"] > 0)
            else "n/a"
        )
        dtb_cell = (
            f"`{row['cur_dtb']}` (`{_fmt_signed_int(row['dtb_delta'])}`)"
            if (row["cur_dtb"] > 0 or row["prev_dtb"] > 0)
            else "n/a"
        )
        changes = row["cfg_changes"]
        if changes:
            shown = ", ".join(f"`{c}`" for c in changes[:6])
            if len(changes) > 6:
                shown += f" (+{len(changes) - 6} more)"
            cfg_cell = shown
        else:
            cfg_cell = "No tracked changes"
        lines.append(f"| `{row['key']}` | {img_cell} | {mod_cell} | {dtb_cell} | {cfg_cell} |")
    lines.append("")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--artifacts-dir", type=Path, required=True, help="Downloaded workflow artifacts directory")
    parser.add_argument("--repository", required=True, help="GitHub repository (owner/repo)")
    parser.add_argument("--current-tag", default="", help="Tag being created (excluded from previous lookup)")
    parser.add_argument("--markdown-out", type=Path, default=None, help="Output Markdown diff file")
    parser.add_argument("--step-summary", type=Path, default=None, help="Optional GITHUB_STEP_SUMMARY path")
    args = parser.parse_args(argv)

    token = os.environ.get("GH_TOKEN") or os.environ.get("GITHUB_TOKEN") or ""
    current = collect_audit_snapshot(args.artifacts_dir)
    md = ""
    if current.get("entries") and current.get("source"):
        prev = find_previous_release_audit(
            args.repository,
            device=str(current.get("device") or ""),
            source=str(current.get("source") or ""),
            current_tag=args.current_tag,
            token=token,
        )
        if prev is not None:
            prev_tag, prev_snapshot = prev
            diff = diff_snapshots(current, prev_snapshot, prev_tag)
            md = render_diff_markdown(diff)

    if args.markdown_out is not None:
        args.markdown_out.parent.mkdir(parents=True, exist_ok=True)
        args.markdown_out.write_text(md, encoding="utf-8")
    if args.step_summary is not None and md:
        with args.step_summary.open("a", encoding="utf-8") as fh:
            fh.write("\n" + md)
    if md:
        print(f"Computed release audit diff ({len(md.splitlines())} lines)")
    else:
        print("No previous audited release found for diff comparison")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
