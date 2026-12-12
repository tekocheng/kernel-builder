#!/usr/bin/env python3
"""Adapt simonpunk/susfs4ksu kernel and official KernelSU patches for drifted trees.

Checks whether a SUSFS patch (``50_add_susfs_in_gki-*.patch`` or
``10_enable_susfs_for_ksu.patch``) already applies cleanly with ``git apply --check``.
When upstream Linux backports or KernelSU updates shift hunk context lines:

1. Known semantic backport adapters run first for:
   - ``fs/namespace.c`` (``MNT_UMOUNT`` flag added to ``clone_mnt`` mask)
   - ``fs/stat.c`` (``if (error) goto out_path;`` after ``vfs_getattr`` in ``vfs_statx``)
   - ``scripts/kallsyms.c`` (``sym_arr`` backport placed before ``usage()``)
2. A deterministic, zero-guessing anchor-aware hunk relocator handles remaining
   context-drifted hunks (outer context drift around verbatim ``-`` blocks,
   intact immediate boundaries around pure ``+`` insertions, and top-of-file
   ``#include`` insertions) strictly when the target anchor is unique.
3. The adapted patch is verified atomically with ``git apply --check`` on a
   temporary file before replacing ``--patch`` in place, leaving the original
   patch untouched if verification fails.
"""

from __future__ import annotations

import argparse
import difflib
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

HUNK_RE = re.compile(r"^@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@(.*)$")
SEARCH_WINDOW = 160
INCLUDE_SCAN_LIMIT = 200
TRIVIAL_LINES = frozenset(
    {
        "",
        "{",
        "}",
        "};",
        "break;",
        "continue;",
        "else",
        "else {",
        "} else {",
        "#endif",
        "return;",
        "return 0;",
    }
)


def git_apply_check(target_dir: Path, patch_path: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["git", "apply", "--check", str(patch_path)],
        cwd=str(target_dir),
        capture_output=True,
        text=True,
    )


def git_apply_check_text(target_dir: Path, patch_text: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["git", "apply", "--check", "-"],
        cwd=str(target_dir),
        input=patch_text,
        capture_output=True,
        text=True,
    )


def recount_hunk_header(
    header: str,
    body_lines: list[str],
    *,
    old_start_override: int | None = None,
    new_start_override: int | None = None,
) -> str:
    m = HUNK_RE.match(header)
    if not m:
        return header
    old_start_raw, _, new_start_raw, _, suffix = m.groups()
    old_start = old_start_override if old_start_override is not None else int(old_start_raw)
    new_start = new_start_override if new_start_override is not None else int(new_start_raw)
    old_count = sum(1 for ln in body_lines if ln.startswith((" ", "-")))
    new_count = sum(1 for ln in body_lines if ln.startswith((" ", "+")))
    return f"@@ -{old_start},{old_count} +{new_start},{new_count} @@{suffix}"


def split_file_sections(patch_text: str) -> list[tuple[str | None, str]]:
    parts = re.split(r"(?m)(?=^diff --git )", patch_text)
    sections: list[tuple[str | None, str]] = []
    for part in parts:
        if not part:
            continue
        m = re.match(r"^diff --git a/(\S+) b/(\S+)", part)
        sections.append((m.group(1) if m else None, part))
    return sections


def adapt_hunks(section: str, transform) -> tuple[str, bool]:
    lines = section.splitlines(keepends=True)
    out: list[str] = []
    changed = False
    i = 0
    while i < len(lines):
        if HUNK_RE.match(lines[i].rstrip("\r\n")):
            header = lines[i].rstrip("\r\n")
            eol = "\n" if lines[i].endswith("\n") else ""
            i += 1
            body: list[str] = []
            while i < len(lines) and not HUNK_RE.match(lines[i].rstrip("\r\n")):
                body.append(lines[i])
                i += 1
            new_body, did_change = transform(header, body)
            if did_change:
                changed = True
                header = recount_hunk_header(header, [b.rstrip("\r\n") for b in new_body])
            out.append(header + eol)
            out.extend(new_body)
        else:
            out.append(lines[i])
            i += 1
    return "".join(out), changed


def adapt_namespace(section: str, kernel_file: Path) -> tuple[str, bool]:
    if not kernel_file.is_file():
        return section, False
    ktext = kernel_file.read_text(encoding="utf-8", errors="replace")
    old_mask = "MNT_WRITE_HOLD|MNT_MARKED|MNT_INTERNAL"
    new_mask = "MNT_WRITE_HOLD|MNT_MARKED|MNT_INTERNAL|MNT_UMOUNT"
    if new_mask not in ktext:
        return section, False

    def _xform(_header: str, body: list[str]) -> tuple[list[str], bool]:
        replaced = False
        new_body: list[str] = []
        for ln in body:
            if ln.startswith(" ") and old_mask in ln and new_mask not in ln:
                new_body.append(ln.replace(old_mask, new_mask))
                replaced = True
            else:
                new_body.append(ln)
        return new_body, replaced

    return adapt_hunks(section, _xform)


def adapt_stat(section: str, kernel_file: Path) -> tuple[str, bool]:
    if not kernel_file.is_file():
        return section, False
    ktext = kernel_file.read_text(encoding="utf-8", errors="replace")
    needle = (
        "\terror = vfs_getattr(&path, stat, request_mask, flags);\n"
        "\tif (error)\n"
        "\t\tgoto out_path;\n"
        "\tstat->mnt_id = real_mount(path.mnt)->mnt_id;\n"
    )
    if needle not in ktext:
        return section, False

    def _xform(_header: str, body: list[str]) -> tuple[list[str], bool]:
        if any("goto out_path;" in ln for ln in body):
            return body, False
        new_body: list[str] = []
        inserted = False
        for ln in body:
            new_body.append(ln)
            if not inserted and ln == " \terror = vfs_getattr(&path, stat, request_mask, flags);\n":
                new_body.append(" \tif (error)\n")
                new_body.append(" \t\tgoto out_path;\n")
                inserted = True
        return new_body, inserted

    return adapt_hunks(section, _xform)


def adapt_kallsyms(section: str, kernel_file: Path) -> tuple[str, bool]:
    if not kernel_file.is_file():
        return section, False
    klines = kernel_file.read_text(encoding="utf-8", errors="replace").splitlines()
    try:
        usage_idx = next(i for i, ln in enumerate(klines) if ln.strip() == "static void usage(void)")
    except StopIteration:
        return section, False
    if usage_idx < 4:
        return section, False

    # Grab up to 3 lines immediately before the blank line preceding static void usage(void)
    end_ctx = usage_idx
    while end_ctx > 0 and klines[end_ctx - 1] == "":
        end_ctx -= 1
    ctx_lines = klines[max(0, end_ctx - 3) : end_ctx]
    if not ctx_lines:
        return section, False

    def _xform(_header: str, body: list[str]) -> tuple[list[str], bool]:
        if not any("+static int ksu_susfs_symbol_hide;" in ln for ln in body):
            return body, False
        try:
            usage_body_idx = next(i for i, ln in enumerate(body) if ln.startswith(" static void usage(void)"))
        except StopIteration:
            return body, False
        blanks = max(0, usage_idx - end_ctx)
        tail = body[usage_body_idx:]
        new_body = (
            [f" {ln}\n" for ln in ctx_lines]
            + [" \n"] * blanks
            + ["+static int ksu_susfs_symbol_hide;\n", "+\n"]
            + tail
        )
        return new_body, True

    return adapt_hunks(section, _xform)


def _is_trivial_line(line: str) -> bool:
    stripped = line.strip()
    return stripped in TRIVIAL_LINES or len(stripped) <= 3


def _preprocessor_balanced(lines: list[str]) -> bool:
    depth = 0
    for raw in lines:
        s = raw.strip()
        if re.match(r"^#\s*if(?:def|ndef)?\b", s):
            depth += 1
        elif re.match(r"^#\s*endif\b", s):
            depth -= 1
            if depth < 0:
                return False
    return depth == 0


def _find_subseq_positions(
    haystack: list[str],
    needle: list[str],
    start_idx: int,
    end_idx: int,
) -> list[int]:
    if not needle or start_idx < 0:
        return []
    limit = min(end_idx, len(haystack)) - len(needle) + 1
    if limit <= start_idx:
        return []
    first = needle[0]
    nlen = len(needle)
    matches: list[int] = []
    for idx in range(start_idx, limit):
        if haystack[idx] == first and haystack[idx : idx + nlen] == needle:
            matches.append(idx)
    return matches


def _format_ctx_line(raw_line: str) -> str:
    if raw_line.endswith("\n"):
        return " " + raw_line
    return " " + raw_line + "\n"


def _is_include_insertion_core(core: list[str]) -> bool:
    saw_include = False
    for ln in core:
        if not ln.startswith("+"):
            return False
        s = ln[1:].strip()
        if not s:
            continue
        if s.startswith("#include "):
            saw_include = True
        elif re.match(r"^#\s*(?:if(?:def|ndef)?|endif)\b", s):
            continue
        else:
            return False
    return saw_include


def _section_is_modifiable_text(section: str) -> bool:
    for line in section.splitlines()[:12]:
        if line.startswith(("GIT binary patch", "Binary files ", "new file mode ", "deleted file mode ")):
            return False
        if line in ("--- /dev/null", "+++ /dev/null"):
            return False
    return True


def adapt_section_by_anchors(section: str, target_file: Path) -> tuple[str, bool]:
    """Deterministically re-anchor context-drifted hunks when the anchor is 100% unique."""
    if not target_file.is_file() or not _section_is_modifiable_text(section):
        return section, False

    raw_klines = target_file.read_text(encoding="utf-8", errors="replace").splitlines(keepends=True)
    norm_klines = [ln.rstrip("\r\n") for ln in raw_klines]
    sec_lines = section.splitlines(keepends=True)

    out: list[str] = []
    changed = False
    last_end = 0
    cumulative_delta = 0
    i = 0

    while i < len(sec_lines):
        raw_hdr = sec_lines[i]
        m = HUNK_RE.match(raw_hdr.rstrip("\r\n"))
        if not m:
            out.append(raw_hdr)
            i += 1
            continue

        header = raw_hdr.rstrip("\r\n")
        eol = "\n" if raw_hdr.endswith("\n") else ""
        old_start = int(m.group(1))
        i += 1
        body: list[str] = []
        while i < len(sec_lines) and not HUNK_RE.match(sec_lines[i].rstrip("\r\n")):
            body.append(sec_lines[i])
            i += 1

        if any(ln.startswith("\\") for ln in body):
            out.append(header + eol)
            out.extend(body)
            continue

        old_lines = [ln[1:].rstrip("\r\n") for ln in body if ln.startswith((" ", "-"))]
        added_count = sum(1 for ln in body if ln.startswith("+"))
        removed_count = sum(1 for ln in body if ln.startswith("-"))
        hunk_delta = added_count - removed_count

        # 1. If the hunk already matches verbatim in the target file, keep it untouched.
        expected_idx = max(0, old_start - 1)
        exact_matches = _find_subseq_positions(norm_klines, old_lines, last_end, len(norm_klines))
        if exact_matches:
            best = min(exact_matches, key=lambda idx: abs(idx - expected_idx))
            last_end = best + len(old_lines)
            cumulative_delta += hunk_delta
            out.append(header + eol)
            out.extend(body)
            continue

        # 2. Split into leading context, untouched core (+/-), and trailing context.
        first_edit = next((idx for idx, ln in enumerate(body) if ln.startswith(("+", "-"))), None)
        last_edit = next((idx for idx in range(len(body) - 1, -1, -1) if body[idx].startswith(("+", "-"))), None)
        if first_edit is None or last_edit is None:
            out.append(header + eol)
            out.extend(body)
            continue

        leading_ctx = body[:first_edit]
        core = body[first_edit : last_edit + 1]
        trailing_ctx = body[last_edit + 1 :]
        core_old = [ln[1:].rstrip("\r\n") for ln in core if ln.startswith((" ", "-"))]

        win_start = max(last_end, expected_idx - SEARCH_WINDOW)
        win_end = min(len(norm_klines), expected_idx + len(old_lines) + SEARCH_WINDOW)
        matched_span: tuple[int, int] | None = None

        if core_old:
            # Mode 1: Hunk removes/replaces existing lines. Every '-' line must match verbatim.
            raw_positions = _find_subseq_positions(norm_klines, core_old, win_start, win_end)
            lead_adj = leading_ctx[-1][1:].rstrip("\r\n") if leading_ctx else None
            trail_adj = trailing_ctx[0][1:].rstrip("\r\n") if trailing_ctx else None

            adj_positions = [
                pos
                for pos in raw_positions
                if (lead_adj is not None and pos > 0 and norm_klines[pos - 1] == lead_adj)
                or (
                    trail_adj is not None
                    and pos + len(core_old) < len(norm_klines)
                    and norm_klines[pos + len(core_old)] == trail_adj
                )
            ]
            if len(adj_positions) == 1:
                matched_span = (adj_positions[0], adj_positions[0] + len(core_old))
            elif (
                len(raw_positions) == 1
                and len(core_old) >= 2
                and any(not _is_trivial_line(ln) for ln in core_old)
            ):
                matched_span = (raw_positions[0], raw_positions[0] + len(core_old))
        else:
            # Mode 2: Pure insertion hunk (all core lines start with '+').
            added_only = [ln[1:].rstrip("\r\n") for ln in core if ln.startswith("+")]
            if _preprocessor_balanced(added_only):
                # Rule 2A: Immediate boundary between leading_ctx[-1] and trailing_ctx[0] is still intact.
                if leading_ctx and trailing_ctx:
                    l1 = leading_ctx[-1][1:].rstrip("\r\n")
                    t0 = trailing_ctx[0][1:].rstrip("\r\n")
                    boundary_candidates: list[tuple[list[str], int]] = []
                    if len(leading_ctx) >= 2:
                        l2 = leading_ctx[-2][1:].rstrip("\r\n")
                        boundary_candidates.append(([l2, l1, t0], 2))
                    if len(trailing_ctx) >= 2:
                        t1 = trailing_ctx[1][1:].rstrip("\r\n")
                        boundary_candidates.append(([l1, t0, t1], 1))
                    if not (_is_trivial_line(l1) and _is_trivial_line(t0)):
                        boundary_candidates.append(([l1, t0], 1))

                    for seq, offset in boundary_candidates:
                        hits = _find_subseq_positions(norm_klines, seq, win_start, win_end)
                        if len(hits) == 1:
                            ins_pos = hits[0] + offset
                            matched_span = (ins_pos, ins_pos)
                            break

                # Rule 2B: Top-of-file #include insertion anchored to a unique adjacent #include line.
                if matched_span is None and _is_include_insertion_core(core):
                    inc_end = min(len(norm_klines), max(INCLUDE_SCAN_LIMIT, expected_idx + 40))
                    inc_start = min(last_end, inc_end)
                    added_includes = [ln.strip() for ln in added_only if ln.strip().startswith("#include ")]
                    existing_head = {ln.strip() for ln in norm_klines[:inc_end]}
                    if added_includes and not any(inc in existing_head for inc in added_includes):
                        if leading_ctx:
                            l1 = leading_ctx[-1][1:].rstrip("\r\n")
                            if l1.strip().startswith("#include "):
                                hits = _find_subseq_positions(norm_klines, [l1], inc_start, inc_end)
                                if len(hits) == 1:
                                    matched_span = (hits[0] + 1, hits[0] + 1)
                        if matched_span is None and trailing_ctx:
                            t0 = trailing_ctx[0][1:].rstrip("\r\n")
                            if t0.strip().startswith("#include "):
                                hits = _find_subseq_positions(norm_klines, [t0], inc_start, inc_end)
                                if len(hits) == 1:
                                    matched_span = (hits[0], hits[0])

        if matched_span is None:
            cumulative_delta += hunk_delta
            out.append(header + eol)
            out.extend(body)
            continue

        core_pos, core_end = matched_span
        ctx_start = max(last_end, core_pos - 3)
        ctx_end = min(len(raw_klines), core_end + 3)
        new_leading = [_format_ctx_line(raw_klines[k]) for k in range(ctx_start, core_pos)]
        new_trailing = [_format_ctx_line(raw_klines[k]) for k in range(core_end, ctx_end)]
        new_body = new_leading + core + new_trailing

        # Safety invariant: generic relocation must NEVER alter '+' or '-' lines.
        orig_edits = [ln for ln in body if ln.startswith(("+", "-"))]
        new_edits = [ln for ln in new_body if ln.startswith(("+", "-"))]
        if orig_edits != new_edits:
            cumulative_delta += hunk_delta
            out.append(header + eol)
            out.extend(body)
            continue

        new_old_start = ctx_start + 1
        new_new_start = max(1, new_old_start + cumulative_delta)
        new_header = recount_hunk_header(
            header,
            [b.rstrip("\r\n") for b in new_body],
            old_start_override=new_old_start,
            new_start_override=new_new_start,
        )
        out.append(new_header + eol)
        out.extend(new_body)
        last_end = core_end
        cumulative_delta += hunk_delta
        changed = True

    return "".join(out), changed


def adapt_patch_text(target_dir: Path, patch_text: str) -> tuple[str, list[str]]:
    """Return ``(adapted_patch_text, adapted_rel_paths)`` without mutating disk files."""
    sections = split_file_sections(patch_text)
    semantic_adapters = {
        "fs/namespace.c": adapt_namespace,
        "fs/stat.c": adapt_stat,
        "scripts/kallsyms.c": adapt_kallsyms,
    }

    adapted_files: list[str] = []
    rebuilt: list[str] = []
    for rel_path, sec in sections:
        if not rel_path:
            rebuilt.append(sec)
            continue

        # Never touch file sections that already apply cleanly on target_dir.
        if git_apply_check_text(target_dir, sec).returncode == 0:
            rebuilt.append(sec)
            continue

        section_changed = False
        cur_sec = sec
        target_file = target_dir / rel_path

        if rel_path in semantic_adapters:
            cur_sec, did_sem = semantic_adapters[rel_path](cur_sec, target_file)
            section_changed = section_changed or did_sem

        if git_apply_check_text(target_dir, cur_sec).returncode != 0:
            cur_sec, did_anchor = adapt_section_by_anchors(cur_sec, target_file)
            section_changed = section_changed or did_anchor

        if section_changed:
            adapted_files.append(rel_path)
        rebuilt.append(cur_sec)

    return "".join(rebuilt), adapted_files


def _write_atomic_checked(
    target_dir: Path,
    patch_path: Path,
    orig_text: str,
    new_text: str,
) -> tuple[bool, str]:
    tmp_path: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            prefix="susfs-compat-",
            suffix=".patch",
            dir=str(patch_path.parent),
            delete=False,
        ) as fh:
            fh.write(new_text)
            tmp_path = Path(fh.name)
        recheck = git_apply_check(target_dir, tmp_path)
        if recheck.returncode != 0:
            return False, recheck.stderr
        os.replace(tmp_path, patch_path)
        tmp_path = None
        return True, ""
    finally:
        if tmp_path is not None and tmp_path.exists():
            tmp_path.unlink(missing_ok=True)


def _append_diff_and_report(
    patch_path: Path,
    orig_text: str,
    new_text: str,
    adapted_files: list[str],
    *,
    diff_out: Path | None,
    report_out: Path | None,
) -> None:
    if diff_out is not None:
        diff_lines = list(
            difflib.unified_diff(
                orig_text.splitlines(keepends=True),
                new_text.splitlines(keepends=True),
                fromfile=f"a/{patch_path.name}",
                tofile=f"b/{patch_path.name}",
            )
        )
        if diff_lines:
            diff_out.parent.mkdir(parents=True, exist_ok=True)
            with diff_out.open("a", encoding="utf-8") as fh:
                fh.writelines(diff_lines)
    if report_out is not None and adapted_files:
        report_out.parent.mkdir(parents=True, exist_ok=True)
        shown = ", ".join(adapted_files[:6])
        if len(adapted_files) > 6:
            shown += f", +{len(adapted_files) - 6} more"
        with report_out.open("a", encoding="utf-8") as fh:
            fh.write(f"SUSFS compat auto-fix ({patch_path.name}): adapted {shown}\n")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Adapt SUSFS kernel or official KernelSU patch for drifted trees.")
    parser.add_argument(
        "--kernel-dir",
        "--target-dir",
        dest="kernel_dir",
        required=True,
        help="Path to the checked-out kernel or KernelSU tree",
    )
    parser.add_argument("--patch", required=True, help="Path to the SUSFS .patch file to check and adapt")
    parser.add_argument("--diff-out", type=Path, default=None, help="Optional path to append adaptation unified diff")
    parser.add_argument("--report-out", type=Path, default=None, help="Optional path to append concise 1-line report")
    args = parser.parse_args(argv)

    target_dir = Path(args.kernel_dir).resolve()
    patch_path = Path(args.patch).resolve()

    if not target_dir.is_dir():
        print(f"error: kernel dir not found: {target_dir}", file=sys.stderr)
        return 1
    if not patch_path.is_file():
        print(f"error: patch file not found: {patch_path}", file=sys.stderr)
        return 1

    initial = git_apply_check(target_dir, patch_path)
    if initial.returncode == 0:
        print("SUSFS compat fixup: patch already applies cleanly, no changes needed.")
        return 0

    patch_text = patch_path.read_text(encoding="utf-8", errors="replace")
    new_text, adapted_files = adapt_patch_text(target_dir, patch_text)

    if not adapted_files:
        print("SUSFS compat fixup: no known backport or unique anchor patterns matched.", file=sys.stderr)
        print(initial.stderr, file=sys.stderr)
        return 1

    ok, err = _write_atomic_checked(target_dir, patch_path, patch_text, new_text)
    if not ok:
        print(f"SUSFS compat fixup adapted {adapted_files}, but git apply --check still failed:", file=sys.stderr)
        print(err, file=sys.stderr)
        return 1

    _append_diff_and_report(
        patch_path,
        patch_text,
        new_text,
        adapted_files,
        diff_out=args.diff_out,
        report_out=args.report_out,
    )
    print(f"SUSFS compat fixup: adapted {', '.join(adapted_files)} — git apply --check passed cleanly.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
