#!/usr/bin/env python3
"""Adapt official susfs4ksu patches when upstream kernel or KernelSU trees drift.

Supported kernel backport adaptations (50_add_susfs_in_gki-android12-5.10.patch):
1. fs/namespace.c: MNT_UMOUNT backported into the mnt_flags clear mask.
2. fs/stat.c: upstream error check (`if (error) goto out_path;`) between
   vfs_getattr() and real_mount(path.mnt)->mnt_id.
3. scripts/kallsyms.c: newer upstream context lines before `static void usage(void)`.

Supported KernelSU adaptations (10_enable_susfs_for_ksu.patch):
4. kernel/runtime/ksud_integration.c: newer KernelSU added a KEY_VOLUMEUP
   fastbootd block calling `ksu_stop_input_hook_runtime()`, which the SUSFS
   patch deletes without updating KEY_VOLUMEUP. Mirror the KEY_VOLUMEDOWN
   SUSFS guard so ksud_integration.c compiles cleanly and never calls
   static_branch_disable() from inside the input spinlock.

Each target patch is only rewritten when needed and is verified with
`git apply --check` before returning success.
"""
from __future__ import annotations

import argparse
import re
import subprocess
import sys
from pathlib import Path

HUNK_RE = re.compile(r"^@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@(.*)$")


def git_apply_check(repo_dir: Path, patch_path: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["git", "apply", "--check", str(patch_path)],
        cwd=str(repo_dir),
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


def adapt_ksu_ksud_integration(section: str, ksu_file: Path) -> tuple[str, bool]:
    """Also remove ksu_stop_input_hook_runtime() from KEY_VOLUMEUP in ksud_integration.c."""
    if not ksu_file.is_file():
        return section, False
    if "volumeup_pressed_count" in section or "KEY_VOLUMEUP" in section:
        return section, False
    if "-void ksu_stop_input_hook_runtime(void)" not in section:
        return section, False

    ktext = ksu_file.read_text(encoding="utf-8", errors="replace")
    volup_block = (
        "    if (*type == EV_KEY && *code == KEY_VOLUMEUP) {\n"
        "        int val = *value;\n"
        "        if (val) {\n"
        "            // key pressed, count it\n"
        "            volumeup_pressed_count += 1;\n"
        "            if (is_volumeup_enough(volumeup_pressed_count)) {\n"
        "                ksu_stop_input_hook_runtime();\n"
        "            }\n"
        "        }\n"
        "    }\n"
    )
    if volup_block not in ktext:
        return section, False

    def _xform(header: str, body: list[str]) -> tuple[list[str], bool]:
        if "ksu_handle_input_handle_event" not in header and not any(
            "KEY_VOLUMEDOWN" in ln for ln in body
        ):
            return body, False
        if not any("-                ksu_stop_input_hook_runtime();" in ln for ln in body):
            return body, False
        # Verify the trailing context ends right after the KEY_VOLUMEDOWN block
        if not body or body[-1] != " \n":
            return body, False
        volup_hunk = [
            "     if (*type == EV_KEY && *code == KEY_VOLUMEUP) {\n",
            "         int val = *value;\n",
            "         if (val) {\n",
            "+            if (is_volumeup_enough(volumeup_pressed_count))\n",
            "+                return 0;\n",
            "             // key pressed, count it\n",
            "             volumeup_pressed_count += 1;\n",
            "-            if (is_volumeup_enough(volumeup_pressed_count)) {\n",
            "-                ksu_stop_input_hook_runtime();\n",
            "-            }\n",
            "         }\n",
            "     }\n",
        ]
        return body + volup_hunk, True

    return adapt_hunks(section, _xform)


def process_kernel_patch(kernel_dir: Path, patch_path: Path) -> int:
    if not kernel_dir.is_dir():
        print(f"error: kernel dir not found: {kernel_dir}", file=sys.stderr)
        return 1
    if not patch_path.is_file():
        print(f"error: patch file not found: {patch_path}", file=sys.stderr)
        return 1

    initial = git_apply_check(kernel_dir, patch_path)
    if initial.returncode == 0:
        print("SUSFS compat fixup: kernel patch already applies cleanly, no changes needed.")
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
        print("SUSFS compat fixup: no known kernel backport patterns matched.", file=sys.stderr)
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


def process_ksu_patch(ksu_dir: Path, ksu_patch_path: Path) -> int:
    if not ksu_dir.is_dir():
        print(f"error: KernelSU dir not found: {ksu_dir}", file=sys.stderr)
        return 1
    if not ksu_patch_path.is_file():
        print(f"error: KernelSU patch file not found: {ksu_patch_path}", file=sys.stderr)
        return 1

    patch_text = ksu_patch_path.read_text(encoding="utf-8", errors="replace")
    sections = split_file_sections(patch_text)
    adapted_files: list[str] = []
    rebuilt: list[str] = []
    for rel_path, sec in sections:
        if rel_path == "kernel/runtime/ksud_integration.c":
            sec, changed = adapt_ksu_ksud_integration(sec, ksu_dir / rel_path)
            if changed:
                adapted_files.append(rel_path)
        rebuilt.append(sec)

    if not adapted_files:
        print("SUSFS compat fixup: KernelSU patch needs no compatibility changes.")
        return 0

    ksu_patch_path.write_text("".join(rebuilt), encoding="utf-8")
    recheck = git_apply_check(ksu_dir, ksu_patch_path)
    if recheck.returncode != 0:
        print(f"SUSFS compat fixup adapted {adapted_files}, but git apply --check on KernelSU failed:", file=sys.stderr)
        print(recheck.stderr, file=sys.stderr)
        return 1

    print(f"SUSFS compat fixup: adapted KernelSU {', '.join(adapted_files)} — git apply --check passed cleanly.")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="Adapt SUSFS kernel and KernelSU patches for drifted upstream trees.")
    parser.add_argument("--kernel-dir", help="Path to the checked-out kernel tree")
    parser.add_argument("--patch", help="Path to 50_add_susfs_in_gki-android12-5.10.patch")
    parser.add_argument("--ksu-dir", help="Path to the checked-out KernelSU tree")
    parser.add_argument("--ksu-patch", help="Path to 10_enable_susfs_for_ksu.patch")
    args = parser.parse_args()

    has_kernel = bool(args.kernel_dir or args.patch)
    has_ksu = bool(args.ksu_dir or args.ksu_patch)
    if not has_kernel and not has_ksu:
        parser.error("Provide --kernel-dir/--patch and/or --ksu-dir/--ksu-patch")
    if has_kernel and not (args.kernel_dir and args.patch):
        parser.error("--kernel-dir and --patch must be given together")
    if has_ksu and not (args.ksu_dir and args.ksu_patch):
        parser.error("--ksu-dir and --ksu-patch must be given together")

    if has_kernel:
        rc = process_kernel_patch(Path(args.kernel_dir).resolve(), Path(args.patch).resolve())
        if rc != 0:
            return rc
    if has_ksu:
        rc = process_ksu_patch(Path(args.ksu_dir).resolve(), Path(args.ksu_patch).resolve())
        if rc != 0:
            return rc
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
