#!/usr/bin/env python3
"""Move arm64 cpu_replace_ttbr1() out-of-line for Clang Full LTO + KCFI.

With CONFIG_CFI_CLANG=y and Full LTO (Clang 22+ on 6.6 arm64 trees), every TU
including <asm/mmu_context.h> emits `.weak __kcfi_typeid_idmap_cpu_replace_ttbr1`
via module inline asm. When Full LTO merges those bitcode modules into ld-temp.o,
`.lto_discard` on non-prevailing copies can leave the symbol unresolved for
arch/arm64/mm/proc.S (.idmap.text). Moving cpu_replace_ttbr1() out-of-line into
arch/arm64/mm/mmu.c guarantees a single emitting TU with zero KCFI downgrade and
auto-skips if the tree does not match or is already fixed.
"""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

CFI_CONFIG_RE = re.compile(r"^CONFIG_CFI(?:_CLANG)?=y$", re.MULTILINE)
INLINE_DEF_RE = re.compile(
    r"^static inline void cpu_replace_ttbr1\(([^)]*)\)\s*\{.*?\n\}",
    re.MULTILINE | re.DOTALL,
)
OUT_OF_LINE_RE = re.compile(r"^void cpu_replace_ttbr1\(", re.MULTILINE)


def apply_kcfi_full_lto_fixup(kernel_dir: Path, config_file: Path, lto: str) -> bool:
    """Apply the fixup if required; return True if files were modified, False otherwise."""
    if lto != "full":
        return False
    if not config_file.is_file():
        return False
    cfg_text = config_file.read_text(encoding="utf-8", errors="replace")
    if not CFI_CONFIG_RE.search(cfg_text):
        return False

    proc_s = kernel_dir / "arch" / "arm64" / "mm" / "proc.S"
    mmu_h = kernel_dir / "arch" / "arm64" / "include" / "asm" / "mmu_context.h"
    mmu_c = kernel_dir / "arch" / "arm64" / "mm" / "mmu.c"
    if not (proc_s.is_file() and mmu_h.is_file() and mmu_c.is_file()):
        return False

    if "SYM_TYPED_FUNC_START(idmap_cpu_replace_ttbr1)" not in proc_s.read_text(encoding="utf-8", errors="replace"):
        return False

    h_text = mmu_h.read_text(encoding="utf-8")
    match = INLINE_DEF_RE.search(h_text)
    if not match:
        return False

    params = match.group(1)
    inline_def = match.group(0)
    out_of_line_def = inline_def.replace(
        "static inline void cpu_replace_ttbr1(",
        "void cpu_replace_ttbr1(",
        1,
    )

    new_h = h_text[: match.start()] + f"void cpu_replace_ttbr1({params});" + h_text[match.end() :]
    mmu_h.write_text(new_h, encoding="utf-8")

    c_text = mmu_c.read_text(encoding="utf-8")
    if not OUT_OF_LINE_RE.search(c_text):
        sep = "" if c_text.endswith("\n") else "\n"
        mmu_c.write_text(
            c_text
            + sep
            + "\n/* Out-of-line for Clang Full LTO + KCFI single-TU __kcfi_typeid_idmap_cpu_replace_ttbr1 emission. */\n"
            + out_of_line_def
            + "\n",
            encoding="utf-8",
        )
    return True


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--kernel-dir", required=True, type=Path, help="Path to kernel source root")
    parser.add_argument("--config-file", required=True, type=Path, help="Path to generated .config")
    parser.add_argument("--lto", required=True, help="Configured LTO mode (full, thin, none)")
    args = parser.parse_args(argv)

    changed = apply_kcfi_full_lto_fixup(args.kernel_dir, args.config_file, args.lto)
    if changed:
        print("KCFI Full LTO fixup: moved cpu_replace_ttbr1() out-of-line into arch/arm64/mm/mmu.c")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
