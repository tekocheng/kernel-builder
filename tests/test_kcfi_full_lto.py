"""Unit tests for the arm64 KCFI Full LTO cpu_replace_ttbr1 fixup in scripts/build.sh."""
from __future__ import annotations

import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BUILD_SH = ROOT / "scripts" / "build.sh"
COMPILE_SH = ROOT / "scripts" / "lib" / "compile.sh"

SAMPLE_PROC_S = """\
/* void idmap_cpu_replace_ttbr1(phys_addr_t ttbr1) */
SYM_TYPED_FUNC_START(idmap_cpu_replace_ttbr1)
\tmsr\tttbr1_el1, x0
\tisb
\tret
SYM_FUNC_END(idmap_cpu_replace_ttbr1)
"""

SAMPLE_MMU_H = """\
#ifndef __ASM_MMU_CONTEXT_H
#define __ASM_MMU_CONTEXT_H

static inline void cpu_replace_ttbr1(pgd_t *pgdp, pgd_t *idmap)
{
\ttypedef void (ttbr_replace_func)(phys_addr_t);
\textern ttbr_replace_func idmap_cpu_replace_ttbr1;
\tttbr_replace_func *replace_phys;

\treplace_phys = (void *)__pa_symbol(idmap_cpu_replace_ttbr1);
\treplace_phys(virt_to_phys(pgdp));
}

#endif
"""

SAMPLE_MMU_C = """\
#include <asm/mmu_context.h>

void __init paging_init(void)
{
\tcpu_replace_ttbr1(lm_alias(swapper_pg_dir), init_idmap_pg_dir);
}
"""


def run_fixup(kernel_dir: Path, out_dir: Path, lto: str) -> subprocess.CompletedProcess[str]:
    script = f"""
set -euo pipefail
log() {{ echo "$*"; }}
ROOT="{ROOT}"
LTO="{lto}"
KERNEL_DIR="{kernel_dir}"
eval "$(awk '/^apply_kcfi_full_lto_fixup\\(\\)/,/^\\}}/' "{COMPILE_SH}")"
apply_kcfi_full_lto_fixup "{out_dir}"
"""
    return subprocess.run(["bash", "-c", script], capture_output=True, text=True, check=False)


class KcfiFullLtoFixupTests(unittest.TestCase):
    def _make_tree(
        self,
        root: Path,
        *,
        config: str = "CONFIG_CFI_CLANG=y\nCONFIG_LTO_CLANG_FULL=y\n",
        proc_s: str = SAMPLE_PROC_S,
        mmu_h: str = SAMPLE_MMU_H,
        mmu_c: str = SAMPLE_MMU_C,
    ) -> tuple[Path, Path]:
        kdir = root / "kernel"
        out = kdir / "out"
        (kdir / "arch" / "arm64" / "mm").mkdir(parents=True)
        (kdir / "arch" / "arm64" / "include" / "asm").mkdir(parents=True)
        out.mkdir(parents=True)
        (out / ".config").write_text(config, encoding="utf-8")
        (kdir / "arch" / "arm64" / "mm" / "proc.S").write_text(proc_s, encoding="utf-8")
        (kdir / "arch" / "arm64" / "include" / "asm" / "mmu_context.h").write_text(mmu_h, encoding="utf-8")
        (kdir / "arch" / "arm64" / "mm" / "mmu.c").write_text(mmu_c, encoding="utf-8")
        return kdir, out

    def test_build_sh_syntax_and_hook_order(self) -> None:
        text = COMPILE_SH.read_text(encoding="utf-8")
        self.assertIn("apply_kcfi_full_lto_fixup()", text)
        olddef_idx = text.index('make -C "${KERNEL_DIR}" "${common[@]}" olddefconfig')
        hook_idx = text.index('apply_kcfi_full_lto_fixup "${out}"')
        self.assertGreater(hook_idx, olddef_idx)
        for path in (BUILD_SH, COMPILE_SH):
            proc = subprocess.run(["bash", "-n", str(path)], capture_output=True, text=True)
            self.assertEqual(proc.returncode, 0, f"{path}: {proc.stderr}")

    def test_moves_cpu_replace_ttbr1_out_of_line_under_full_lto_kcfi_and_is_idempotent(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            kdir, out = self._make_tree(Path(tmp))
            res = run_fixup(kdir, out, "full")
            self.assertEqual(res.returncode, 0, res.stderr)
            self.assertIn("moved cpu_replace_ttbr1() out-of-line", res.stdout)

            h_after = (kdir / "arch" / "arm64" / "include" / "asm" / "mmu_context.h").read_text(encoding="utf-8")
            c_after = (kdir / "arch" / "arm64" / "mm" / "mmu.c").read_text(encoding="utf-8")

            self.assertNotIn("static inline void cpu_replace_ttbr1(", h_after)
            self.assertIn("void cpu_replace_ttbr1(pgd_t *pgdp, pgd_t *idmap);", h_after)
            self.assertNotIn("extern ttbr_replace_func idmap_cpu_replace_ttbr1;", h_after)
            self.assertIn("void cpu_replace_ttbr1(pgd_t *pgdp, pgd_t *idmap)\n{", c_after)
            self.assertIn("extern ttbr_replace_func idmap_cpu_replace_ttbr1;", c_after)

            # Second run must be a no-op.
            res2 = run_fixup(kdir, out, "full")
            self.assertEqual(res2.returncode, 0, res2.stderr)
            self.assertEqual(res2.stdout.strip(), "")
            self.assertEqual((kdir / "arch" / "arm64" / "mm" / "mmu.c").read_text(encoding="utf-8"), c_after)

    def test_noop_for_thin_lto_or_no_cfi_or_5_10_kernel_or_upstream_fix(self) -> None:
        cases = [
            ("thin", "CONFIG_CFI_CLANG=y\n", SAMPLE_PROC_S, SAMPLE_MMU_H),
            ("none", "CONFIG_CFI_CLANG=y\n", SAMPLE_PROC_S, SAMPLE_MMU_H),
            ("full", "# CONFIG_CFI_CLANG is not set\n", SAMPLE_PROC_S, SAMPLE_MMU_H),
            ("full", "CONFIG_CFI_CLANG=y\n", "SYM_FUNC_START(idmap_cpu_replace_ttbr1)\n", SAMPLE_MMU_H),
            ("full", "CONFIG_CFI_CLANG=y\n", SAMPLE_PROC_S, "void __cpu_replace_ttbr1(pgd_t *pgdp, bool cnp);\n"),
        ]
        for lto, cfg, proc_s, mmu_h in cases:
            with tempfile.TemporaryDirectory() as tmp:
                kdir, out = self._make_tree(Path(tmp), config=cfg, proc_s=proc_s, mmu_h=mmu_h)
                res = run_fixup(kdir, out, lto)
                self.assertEqual(res.returncode, 0, res.stderr)
                self.assertEqual(res.stdout.strip(), "")
                self.assertEqual(
                    (kdir / "arch" / "arm64" / "include" / "asm" / "mmu_context.h").read_text(encoding="utf-8"),
                    mmu_h,
                )
                self.assertEqual(
                    (kdir / "arch" / "arm64" / "mm" / "mmu.c").read_text(encoding="utf-8"),
                    SAMPLE_MMU_C,
                )

    def test_standalone_python_cli_applies_fixup(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            kdir, out = self._make_tree(Path(tmp))
            proc = subprocess.run(
                [
                    "python3",
                    str(ROOT / "scripts" / "apply_kcfi_full_lto.py"),
                    "--kernel-dir",
                    str(kdir),
                    "--config-file",
                    str(out / ".config"),
                    "--lto",
                    "full",
                ],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(proc.returncode, 0, proc.stderr)
            self.assertIn("moved cpu_replace_ttbr1() out-of-line", proc.stdout)
            self.assertIn(
                "void cpu_replace_ttbr1(pgd_t *pgdp, pgd_t *idmap);",
                (kdir / "arch" / "arm64" / "include" / "asm" / "mmu_context.h").read_text(encoding="utf-8"),
            )


if __name__ == "__main__":
    unittest.main()
