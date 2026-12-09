#!/usr/bin/env python3
"""Apply the optional ntsync backport patch and wire drivers/misc Kconfig/Makefile.

Backports the mainline Linux /dev/ntsync driver (Windows NT synchronization
primitives for Wine / Proton / Winlator / Droidspaces) onto Linux 5.10 and 6.6
GKI trees using patches/optional/ntsync.patch, while cleanly skipping trees
that already carry drivers/misc/ntsync.c upstream (e.g. Bouquet, Melt, 6.14+).
"""

from __future__ import annotations

import argparse
import re
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_NTSYNC_PATCH = ROOT / "patches" / "optional" / "ntsync.patch"

KCONFIG_ENTRY = """config NTSYNC
\ttristate "NT synchronization primitive emulation"
\tdefault y
\thelp
\t  This module provides kernel support for emulation of Windows NT
\t  synchronization primitives. It is not a hardware driver.

\t  To compile this driver as a module, choose M here: the
\t  module will be called ntsync.

\t  If unsure, say N.
"""

MAKEFILE_ENTRY = "obj-$(CONFIG_NTSYNC)\t\t+= ntsync.o\n"


class NtsyncPatchError(RuntimeError):
    """Raised when the optional ntsync driver patch cannot be applied."""


def _run(cmd: list[str], cwd: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run(cmd, cwd=cwd, capture_output=True, text=True, check=False)


def _apply_patch_file(kernel_dir: Path, patch_file: Path) -> None:
    if not patch_file.is_file():
        raise NtsyncPatchError(f"Missing ntsync patch file: {patch_file}")

    has_git = shutil.which("git") is not None and (kernel_dir / ".git").exists()
    has_patch = shutil.which("patch") is not None

    if has_git:
        if _run(["git", "apply", "--reverse", "--check", str(patch_file)], kernel_dir).returncode == 0:
            return
        chk = _run(["git", "apply", "--check", "--whitespace=nowarn", str(patch_file)], kernel_dir)
        if chk.returncode == 0:
            res = _run(["git", "apply", "--whitespace=nowarn", str(patch_file)], kernel_dir)
            if res.returncode == 0:
                return
            detail = (res.stderr or res.stdout).strip()
            raise NtsyncPatchError(f"git apply failed for {patch_file.name}: {detail}")
        if not has_patch:
            detail = (chk.stderr or chk.stdout).strip()
            raise NtsyncPatchError(f"{patch_file.name} does not apply cleanly: {detail}")

    if has_patch:
        if _run(["patch", "-p1", "--dry-run", "-R", "-N", "-s", "-i", str(patch_file)], kernel_dir).returncode == 0:
            return
        dry = _run(["patch", "-p1", "--dry-run", "--batch", "--forward", "-i", str(patch_file)], kernel_dir)
        if dry.returncode != 0:
            detail = (dry.stderr or dry.stdout).strip()
            raise NtsyncPatchError(f"{patch_file.name} does not apply cleanly: {detail}")
        res = _run(["patch", "-p1", "--batch", "--forward", "-i", str(patch_file)], kernel_dir)
        if res.returncode != 0:
            detail = (res.stderr or res.stdout).strip()
            raise NtsyncPatchError(f"patch failed for {patch_file.name}: {detail}")
        return

    raise NtsyncPatchError("Neither git nor patch is available to apply ntsync.patch")


def _wire_kconfig(kconfig_path: Path) -> bool:
    text = kconfig_path.read_text(encoding="utf-8")
    if re.search(r"(?m)^config\s+NTSYNC\b", text):
        return False

    matches = list(re.finditer(r"(?m)^endmenu\b", text))
    if matches:
        pos = matches[-1].start()
        prefix = text[:pos]
        if prefix and not prefix.endswith("\n\n"):
            prefix = prefix.rstrip("\n") + "\n\n"
        updated = prefix + KCONFIG_ENTRY + "\n" + text[pos:]
    else:
        sep = "\n\n" if text and not text.endswith("\n\n") else ""
        updated = text.rstrip("\n") + sep + KCONFIG_ENTRY

    kconfig_path.write_text(updated, encoding="utf-8")
    return True


def _wire_makefile(makefile_path: Path) -> bool:
    text = makefile_path.read_text(encoding="utf-8")
    if re.search(r"\bCONFIG_NTSYNC\b", text):
        return False

    sep = "" if (not text or text.endswith("\n")) else "\n"
    makefile_path.write_text(text + sep + MAKEFILE_ENTRY, encoding="utf-8")
    return True


def apply_ntsync(kernel_dir: Path, *, patch_file: Path = DEFAULT_NTSYNC_PATCH) -> str:
    """Ensure drivers/misc/ntsync.c, uAPI header, Kconfig, and Makefile are wired.

    Returns 'already_present' when the tree already ships ntsync upstream or was
    already patched, and 'applied' when this call patched/wired the tree.
    """
    if not kernel_dir.is_dir():
        raise NtsyncPatchError(f"Kernel directory not found: {kernel_dir}")

    kconfig_path = kernel_dir / "drivers" / "misc" / "Kconfig"
    makefile_path = kernel_dir / "drivers" / "misc" / "Makefile"
    if not kconfig_path.is_file() or not makefile_path.is_file():
        raise NtsyncPatchError(
            f"Missing drivers/misc/Kconfig or drivers/misc/Makefile under {kernel_dir}"
        )

    driver_c = kernel_dir / "drivers" / "misc" / "ntsync.c"
    uapi_h = kernel_dir / "include" / "uapi" / "linux" / "ntsync.h"
    has_driver = driver_c.is_file()
    has_uapi = uapi_h.is_file()
    has_kconfig = bool(re.search(r"(?m)^config\s+NTSYNC\b", kconfig_path.read_text(encoding="utf-8")))
    has_makefile = bool(re.search(r"\bCONFIG_NTSYNC\b", makefile_path.read_text(encoding="utf-8")))

    if has_driver and has_uapi and has_kconfig and has_makefile:
        return "already_present"

    changed = False
    if not (has_driver and has_uapi):
        if has_driver != has_uapi:
            raise NtsyncPatchError(
                f"Partial ntsync tree state under {kernel_dir} "
                f"(drivers/misc/ntsync.c={has_driver}, include/uapi/linux/ntsync.h={has_uapi})"
            )
        _apply_patch_file(kernel_dir, patch_file)
        changed = True

    if _wire_kconfig(kconfig_path):
        changed = True
    if _wire_makefile(makefile_path):
        changed = True

    return "applied" if changed else "already_present"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--kernel-dir", type=Path, required=True, help="Path to kernel source root")
    parser.add_argument(
        "--patch-file",
        type=Path,
        default=DEFAULT_NTSYNC_PATCH,
        help="Path to unified ntsync.patch file",
    )
    args = parser.parse_args(argv)

    try:
        outcome = apply_ntsync(args.kernel_dir, patch_file=args.patch_file)
    except NtsyncPatchError as exc:
        print(f"::error::{exc}", file=sys.stderr)
        return 1

    print(f"NTSYNC driver patch: {outcome}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
