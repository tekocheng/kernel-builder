#!/usr/bin/env python3
"""Adapt simonpunk/susfs4ksu GKI 5.10 kernel patch for backported marble trees.

Checks whether the SUSFS kernel patch already applies cleanly with `git apply --check`.
When upstream Linux backports (such as Bouquet/Melt) shift context lines in:
  - fs/namespace.c (MNT_UMOUNT flag added to clone_mnt mask)
  - fs/stat.c (if (error) goto out_path; check after vfs_getattr in vfs_statx)
  - scripts/kallsyms.c (sym_arr backport placed before usage())

this helper rewrites only the drifted hunk context in-place so `git apply`
succeeds cleanly without altering any SUSFS logic.
"""

from __future__ import annotations

import argparse
import re
import subprocess
import sys
from pathlib import Path

HUNK_RE = re.compile(r"^@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@(.*)$")


def git_apply_check(kernel_dir: Path, patch_path: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["git", "apply", "--check", str(patch_path)],
        cwd=str(kernel_dir),
        capture_output=True,
        text=True,
    )


def recount_hunk_header(header: str, body_lines: list[str]) -> str:
    m = HUNK_RE.match(header)
    if not m:
        return header
    old_start, _, new_start, _, suffix = m.groups()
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


def main() -> int:
    parser = argparse.ArgumentParser(description="Adapt SUSFS kernel patch for backported marble trees.")
    parser.add_argument("--kernel-dir", required=True, help="Path to the checked-out kernel tree")
    parser.add_argument("--patch", required=True, help="Path to 50_add_susfs_in_gki-android12-5.10.patch")
    args = parser.parse_args()

    kernel_dir = Path(args.kernel_dir).resolve()
    patch_path = Path(args.patch).resolve()

    if not kernel_dir.is_dir():
        print(f"error: kernel dir not found: {kernel_dir}", file=sys.stderr)
        return 1
    if not patch_path.is_file():
        print(f"error: patch file not found: {patch_path}", file=sys.stderr)
        return 1

    initial = git_apply_check(kernel_dir, patch_path)
    if initial.returncode == 0:
        print("SUSFS compat fixup: patch already applies cleanly, no changes needed.")
        return 0

    patch_text = patch_path.read_text(encoding="utf-8", errors="replace")
    sections = split_file_sections(patch_text)

    adapters = {
        "fs/namespace.c": adapt_namespace,
        "fs/stat.c": adapt_stat,
        "scripts/kallsyms.c": adapt_kallsyms,
    }

    adapted_files: list[str] = []
    rebuilt: list[str] = []
    for rel_path, sec in sections:
        if rel_path in adapters:
            sec, changed = adapters[rel_path](sec, kernel_dir / rel_path)
            if changed:
                adapted_files.append(rel_path)
        rebuilt.append(sec)

    if not adapted_files:
        print("SUSFS compat fixup: no known backport patterns matched.", file=sys.stderr)
        print(initial.stderr, file=sys.stderr)
        return 1

    patch_path.write_text("".join(rebuilt), encoding="utf-8")
    recheck = git_apply_check(kernel_dir, patch_path)
    if recheck.returncode != 0:
        print(f"SUSFS compat fixup adapted {adapted_files}, but git apply --check still failed:", file=sys.stderr)
        print(recheck.stderr, file=sys.stderr)
        return 1

    print(f"SUSFS compat fixup: adapted {', '.join(adapted_files)} — git apply --check passed cleanly.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
