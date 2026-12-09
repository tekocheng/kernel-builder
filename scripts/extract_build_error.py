#!/usr/bin/env python3
"""Extract high-signal kernel/patch failure lines for Step Summaries and Telegram alerts."""

from __future__ import annotations

import argparse
import re
from pathlib import Path

ANSI_ESCAPE_RE = re.compile(r"\x1b\[[0-9;]*[A-Za-z]")

ERROR_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"^::error::"),
    re.compile(r"(?:^|\s)(?:fatal\s+)?error:\s+", re.IGNORECASE),
    re.compile(r"\bld\.lld:\s+error:", re.IGNORECASE),
    re.compile(r"\bundefined (?:reference to|symbol:)", re.IGNORECASE),
    re.compile(r"\bmultiple definition of\b", re.IGNORECASE),
    re.compile(r"\bmake(?:\[\d+\])?:\s+\*\*\*"),
    re.compile(r"\bNo rule to make target\b"),
    re.compile(r"\bHunk #\d+ FAILED\b"),
    re.compile(r"\bpatch does not apply\b", re.IGNORECASE),
    re.compile(r"\bCannot allocate memory\b", re.IGNORECASE),
    re.compile(r"\bNo space left on device\b", re.IGNORECASE),
    re.compile(r"\bSegmentation fault\b", re.IGNORECASE),
    re.compile(r"\bOut of memory\b", re.IGNORECASE),
    re.compile(r"^[A-Za-z_][A-Za-z0-9_]*Error:\s+"),
)

IGNORE_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"-Werror="),
    re.compile(r"^\s*note:\s+", re.IGNORECASE),
)

MAX_SUMMARY_LINES = 40
MAX_TELEGRAM_LINES = 5
MAX_TELEGRAM_CHARS = 320


def clean_line(raw: str) -> str:
    return ANSI_ESCAPE_RE.sub("", raw).rstrip()


def is_error_line(line: str) -> bool:
    stripped = line.strip()
    if not stripped:
        return False
    if any(pat.search(stripped) for pat in IGNORE_PATTERNS) and not stripped.startswith("::error::"):
        return False
    return any(pat.search(stripped) for pat in ERROR_PATTERNS)


def extract_diagnostics(lines: list[str]) -> dict[str, object]:
    cleaned = [clean_line(raw) for raw in lines]
    hit_indices = [idx for idx, line in enumerate(cleaned) if is_error_line(line)]

    if hit_indices:
        # Focus on the tail error cluster where the fatal failure occurred.
        tail_hits = hit_indices[-12:]
        selected_indices: list[int] = []
        seen_idx: set[int] = set()
        for idx in tail_hits:
            for neighbor in range(max(0, idx - 1), min(len(cleaned), idx + 2)):
                if neighbor not in seen_idx and cleaned[neighbor].strip():
                    seen_idx.add(neighbor)
                    selected_indices.append(neighbor)
        selected_indices.sort()
        context_lines = [cleaned[i] for i in selected_indices[-MAX_SUMMARY_LINES:]]

        unique_errors: list[str] = []
        seen_text: set[str] = set()
        for idx in reversed(tail_hits):
            text = cleaned[idx].strip()
            if text.startswith("::error::"):
                text = text[len("::error::") :].strip()
            if not text or text in seen_text:
                continue
            seen_text.add(text)
            unique_errors.append(text)
            if len(unique_errors) >= MAX_TELEGRAM_LINES:
                break
        unique_errors.reverse()
        telegram_lines = unique_errors
    else:
        non_empty = [line for line in cleaned if line.strip()]
        context_lines = non_empty[-20:]
        telegram_lines = [line.strip() for line in non_empty[-3:]]

    snippet_parts: list[str] = []
    total_chars = 0
    for item in telegram_lines:
        trimmed = item if len(item) <= 140 else item[:137] + "..."
        extra = len(trimmed) + (1 if snippet_parts else 0)
        if snippet_parts and total_chars + extra > MAX_TELEGRAM_CHARS:
            break
        snippet_parts.append(trimmed)
        total_chars += extra

    return {
        "matched_count": len(hit_indices),
        "context_lines": context_lines,
        "telegram_snippet": "\n".join(snippet_parts),
    }


def collect_log_files(explicit_logs: list[Path], search_dirs: list[Path]) -> list[Path]:
    found: list[Path] = []
    seen: set[Path] = set()

    def _add(path: Path) -> None:
        if path.is_file() and path.stat().st_size > 0:
            resolved = path.resolve()
            if resolved not in seen:
                seen.add(resolved)
                found.append(path)

    for log_path in explicit_logs:
        _add(log_path)

    candidate_names = ("build-error.log", "make-output.log", "pzqqt-build.log")
    for sdir in search_dirs:
        if not sdir.is_dir():
            continue
        for name in candidate_names:
            for match in sorted(sdir.rglob(name)):
                _add(match)
    return found


def render_step_summary(title: str, sources: list[str], context_lines: list[str]) -> str:
    if not context_lines:
        return ""
    src_label = ", ".join(f"`{s}`" for s in sources) if sources else "build log"
    lines = [
        f"### {title}",
        "",
        f"Extracted from {src_label}:",
        "",
        "<details open>",
        "<summary>Error excerpt</summary>",
        "",
        "```text",
        *context_lines,
        "```",
        "",
        "</details>",
        "",
    ]
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--log", type=Path, action="append", default=[], help="Log file path to inspect")
    parser.add_argument(
        "--search-dir",
        type=Path,
        action="append",
        default=[],
        help="Directory to scan for build-error.log / make-output.log / pzqqt-build.log",
    )
    parser.add_argument("--telegram-out", type=Path, default=None, help="Output path for compact Telegram error snippet")
    parser.add_argument("--step-summary", type=Path, default=None, help="Optional GITHUB_STEP_SUMMARY path to append")
    parser.add_argument("--title", default="Build failure diagnostics", help="Heading for Step Summary section")
    args = parser.parse_args(argv)

    logs = collect_log_files(args.log, args.search_dir)
    if not logs:
        return 0

    all_lines: list[str] = []
    source_labels: list[str] = []
    for path in logs:
        source_labels.append(path.name)
        all_lines.extend(path.read_text(encoding="utf-8", errors="replace").splitlines())

    diag = extract_diagnostics(all_lines)
    telegram_snippet = str(diag["telegram_snippet"])
    context_lines = list(diag["context_lines"])  # type: ignore[arg-type]

    if args.telegram_out is not None and telegram_snippet:
        args.telegram_out.parent.mkdir(parents=True, exist_ok=True)
        args.telegram_out.write_text(telegram_snippet + "\n", encoding="utf-8")

    if args.step_summary is not None and context_lines:
        md = render_step_summary(args.title, source_labels, context_lines)
        if md:
            args.step_summary.parent.mkdir(parents=True, exist_ok=True)
            with args.step_summary.open("a", encoding="utf-8") as fh:
                fh.write(md)

    if telegram_snippet:
        print("Extracted failure diagnostics:")
        print(telegram_snippet)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
