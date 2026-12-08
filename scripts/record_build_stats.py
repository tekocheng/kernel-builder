#!/usr/bin/env python3
"""Record build duration and ccache statistics into a JSON summary file."""

from __future__ import annotations

import argparse
import json
import re
import shutil
import subprocess
import time
from pathlib import Path

# ccache 4.x examples:
#   Hits:             1234 / 1500 (82.27 %)
#   Misses:            266
#   Cache size (GB):  1.23 / 2.00 (61.50 %)
#   Primary storage: ... (or Cache size: 1.23 GB / 2.00 GB)
CCACHE4_HITS_RE = re.compile(
    r"(?im)^\s*Hits:\s*([0-9]+)\s*/\s*([0-9]+)\s*(?:\(\s*([0-9.]+)\s*%\s*\))?"
)
CCACHE4_MISSES_RE = re.compile(r"(?im)^\s*Misses:\s*([0-9]+)\b")
CCACHE4_SIZE_RE = re.compile(
    r"(?im)^\s*Cache size(?:\s*\(([^)]+)\))?:\s*([^\n]+)$"
)

# ccache 3.x examples:
#   cache hit (direct)                 120
#   cache hit (preprocessed)            30
#   cache miss                          50
#   cache size                       512.0 Mbytes
CCACHE3_DIRECT_RE = re.compile(r"(?im)^\s*cache hit \(direct\)\s+([0-9]+)\s*$")
CCACHE3_PREPROC_RE = re.compile(r"(?im)^\s*cache hit \(preprocessed\)\s+([0-9]+)\s*$")
CCACHE3_MISS_RE = re.compile(r"(?im)^\s*cache miss\s+([0-9]+)\s*$")
CCACHE3_SIZE_RE = re.compile(r"(?im)^\s*cache size\s+([^\n]+?)\s*$")


def format_duration(seconds: int | float | None) -> str:
    if seconds is None:
        return ""
    total = max(0, int(round(seconds)))
    hours, rem = divmod(total, 3600)
    minutes, secs = divmod(rem, 60)
    if hours:
        return f"{hours}h {minutes:02d}m {secs:02d}s"
    if minutes:
        return f"{minutes}m {secs:02d}s"
    return f"{secs}s"


def parse_ccache_stats(text: str) -> dict[str, object]:
    """Parse ccache 3.x or 4.x ``ccache --show-stats`` output."""
    if not text or not text.strip():
        return {"hits": None, "misses": None, "total": None, "hit_rate_pct": None, "cache_size": ""}

    hits: int | None = None
    misses: int | None = None
    total: int | None = None
    hit_rate: float | None = None
    cache_size = ""

    m4_hits = CCACHE4_HITS_RE.search(text)
    if m4_hits:
        hits = int(m4_hits.group(1))
        total = int(m4_hits.group(2))
        if m4_hits.group(3) is not None:
            hit_rate = round(float(m4_hits.group(3)), 1)
        m4_miss = CCACHE4_MISSES_RE.search(text)
        misses = int(m4_miss.group(1)) if m4_miss else max(0, total - hits)
        if hit_rate is None and total > 0:
            hit_rate = round((hits / total) * 100.0, 1)
    else:
        m3_dir = CCACHE3_DIRECT_RE.search(text)
        m3_pre = CCACHE3_PREPROC_RE.search(text)
        m3_miss = CCACHE3_MISS_RE.search(text)
        if m3_dir or m3_pre or m3_miss:
            hits = (int(m3_dir.group(1)) if m3_dir else 0) + (int(m3_pre.group(1)) if m3_pre else 0)
            misses = int(m3_miss.group(1)) if m3_miss else 0
            total = hits + misses
            if total > 0:
                hit_rate = round((hits / total) * 100.0, 1)

    m4_size = CCACHE4_SIZE_RE.search(text)
    if m4_size:
        unit = (m4_size.group(1) or "").strip()
        raw_val = re.sub(r"\s+", " ", m4_size.group(2).strip())
        if unit and unit not in raw_val:
            # Turn "1.23 / 2.00 (61.50 %)" + unit "GB" into "1.23 / 2.00 GB (61.50 %)"
            if "(" in raw_val:
                before, _, after = raw_val.partition("(")
                cache_size = f"{before.strip()} {unit} ({after.strip()}"
            else:
                cache_size = f"{raw_val} {unit}"
        else:
            cache_size = raw_val
    else:
        m3_size = CCACHE3_SIZE_RE.search(text)
        if m3_size:
            cache_size = re.sub(r"\s+", " ", m3_size.group(1).strip())

    return {
        "hits": hits,
        "misses": misses,
        "total": total,
        "hit_rate_pct": hit_rate,
        "cache_size": cache_size,
    }


def format_stats_summary(stats: dict[str, object]) -> str:
    parts: list[str] = []
    duration_human = str(stats.get("duration_human", "")).strip()
    if duration_human:
        parts.append(f"duration `{duration_human}`")

    hits = stats.get("ccache_hits")
    total = stats.get("ccache_total")
    hit_rate = stats.get("ccache_hit_rate_pct")
    cache_size = str(stats.get("ccache_size", "")).strip()
    if isinstance(hits, int) and isinstance(total, int) and total > 0 and hit_rate is not None:
        cc_bit = f"ccache `{hit_rate:.1f}%` ({hits}/{total} hits"
        if cache_size:
            cc_bit += f", {cache_size}"
        cc_bit += ")"
        parts.append(cc_bit)
    elif cache_size:
        parts.append(f"ccache size `{cache_size}`")

    return " · ".join(parts)


def collect_stats(
    *,
    start_epoch: int | None = None,
    end_epoch: int | None = None,
    ccache_text: str = "",
) -> dict[str, object]:
    duration_seconds: int | None = None
    if start_epoch is not None and start_epoch > 0:
        end = end_epoch if end_epoch is not None else int(time.time())
        duration_seconds = max(0, end - start_epoch)

    cc = parse_ccache_stats(ccache_text)
    result: dict[str, object] = {
        "duration_seconds": duration_seconds,
        "duration_human": format_duration(duration_seconds),
        "ccache_hits": cc["hits"],
        "ccache_misses": cc["misses"],
        "ccache_total": cc["total"],
        "ccache_hit_rate_pct": cc["hit_rate_pct"],
        "ccache_size": cc["cache_size"],
    }
    result["summary"] = format_stats_summary(result)
    return result


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True, help="Destination JSON file (e.g. release/build-stats.json)")
    parser.add_argument("--start-epoch", type=int, default=0, help="Unix timestamp when the build started")
    parser.add_argument("--end-epoch", type=int, default=None, help="Optional Unix timestamp when the build ended")
    parser.add_argument("--ccache-stats-file", type=Path, default=None, help="Optional file containing ccache --show-stats output")
    parser.add_argument("--run-ccache", action="store_true", help="Invoke `ccache --show-stats` if ccache is installed")
    args = parser.parse_args(argv)

    ccache_text = ""
    if args.ccache_stats_file is not None and args.ccache_stats_file.is_file():
        ccache_text = args.ccache_stats_file.read_text(encoding="utf-8", errors="replace")
    elif args.run_ccache and shutil.which("ccache"):
        proc = subprocess.run(["ccache", "--show-stats"], capture_output=True, text=True, check=False)
        ccache_text = proc.stdout or proc.stderr or ""

    stats = collect_stats(
        start_epoch=args.start_epoch if args.start_epoch > 0 else None,
        end_epoch=args.end_epoch,
        ccache_text=ccache_text,
    )
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(stats, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    if stats["summary"]:
        print(f"Recorded build stats: {stats['summary']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
