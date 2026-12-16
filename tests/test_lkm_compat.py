#!/usr/bin/env python3
"""Unit tests for scripts/apply_lkm_compat.py and its build-pipeline wiring."""

from __future__ import annotations

import importlib.util
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "scripts" / "apply_lkm_compat.py"

SPEC = importlib.util.spec_from_file_location("apply_lkm_compat_mod", SCRIPT)
assert SPEC is not None and SPEC.loader is not None
MOD = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(MOD)


SAMPLE_510_MODULE_C = """static int check_version(const struct load_info *info,
\t\t\t const char *symname,
\t\t\t struct module *mod,
\t\t\t const s32 *crc)
{
\tgoto bad_version;

bad_version:
\tpr_warn("%s: disagrees about version of symbol %s\\n",
\t       info->name, symname);
\treturn 0;
}
"""

SAMPLE_66_VERSION_C = """int check_version(const struct load_info *info,
\t\t  const char *symname,
\t\t  struct module *mod,
\t\t  const s32 *crc)
{
\tgoto bad_version;

bad_version:
\tpr_warn("%s: disagrees about version of symbol %s\\n", info->name, symname);
\treturn 0;
}
"""

SAMPLE_KSU_ONLY_MODULE_C = """static int check_version(const struct load_info *info,
\t\t\t const char *symname)
{
bad_version:
\tpr_warn("%s: disagrees about version of symbol %s\\n",
\t       info->name, symname);
\tif (strstr(info->name, "kernelsu"))
\t\treturn 1;
\treturn 0;
}
"""


class LkmCompatPatchTests(unittest.TestCase):
    def test_patches_linux_510_module_c_idempotently(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            kdir = Path(td)
            target = kdir / "kernel" / "module.c"
            target.parent.mkdir(parents=True)
            target.write_text(SAMPLE_510_MODULE_C, encoding="utf-8")
            rec = kdir / "lkm-compat.txt"

            status, path = MOD.apply_lkm_compat(kdir, record_file=rec)
            self.assertEqual(status, "applied")
            self.assertEqual(path, target)
            text = target.read_text(encoding="utf-8")
            self.assertIn(
                '\tif (strstr(info->name, "kernelsu") || strstr(info->name, "nomount"))\n\t\treturn 1;\n\treturn 0;',
                text,
            )
            self.assertEqual(rec.read_text(encoding="utf-8").strip(), "applied kernel/module.c")

            status2, path2 = MOD.apply_lkm_compat(kdir, record_file=rec)
            self.assertEqual(status2, "already-present")
            self.assertEqual(path2, target)
            self.assertEqual(target.read_text(encoding="utf-8"), text)

    def test_patches_linux_66_module_version_c_idempotently(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            kdir = Path(td)
            target = kdir / "kernel" / "module" / "version.c"
            target.parent.mkdir(parents=True)
            target.write_text(SAMPLE_66_VERSION_C, encoding="utf-8")

            status, path = MOD.apply_lkm_compat(kdir)
            self.assertEqual(status, "applied")
            self.assertEqual(path, target)
            text = target.read_text(encoding="utf-8")
            self.assertIn(
                '\tif (strstr(info->name, "kernelsu") || strstr(info->name, "nomount"))\n\t\treturn 1;\n\treturn 0;',
                text,
            )

            status2, _ = MOD.apply_lkm_compat(kdir)
            self.assertEqual(status2, "already-present")

    def test_upgrades_kernelsu_only_bypass_to_include_nomount(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            kdir = Path(td)
            target = kdir / "common" / "kernel" / "module.c"
            target.parent.mkdir(parents=True)
            target.write_text(SAMPLE_KSU_ONLY_MODULE_C, encoding="utf-8")

            status, path = MOD.apply_lkm_compat(kdir)
            self.assertEqual(status, "upgraded")
            self.assertEqual(path, target)
            text = target.read_text(encoding="utf-8")
            self.assertIn('if (strstr(info->name, "kernelsu") || strstr(info->name, "nomount"))', text)
            self.assertEqual(text.count("return 1;"), 1)

    def test_skips_cleanly_when_no_check_version_block(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            kdir = Path(td)
            rec = kdir / "lkm-compat.txt"
            status, path = MOD.apply_lkm_compat(kdir, record_file=rec)
            self.assertEqual(status, "skipped")
            self.assertIsNone(path)
            self.assertEqual(rec.read_text(encoding="utf-8").strip(), "skipped none")

    def test_cli_fails_on_missing_kernel_dir_and_succeeds_on_valid_dir(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            missing = Path(td) / "does-not-exist"
            bad = subprocess.run(
                [sys.executable, str(SCRIPT), "--kernel-dir", str(missing)],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertNotEqual(bad.returncode, 0)

            kdir = Path(td) / "tree"
            target = kdir / "kernel" / "module.c"
            target.parent.mkdir(parents=True)
            target.write_text(SAMPLE_510_MODULE_C, encoding="utf-8")
            ok = subprocess.run(
                [sys.executable, str(SCRIPT), "--kernel-dir", str(kdir)],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(ok.returncode, 0, ok.stdout + ok.stderr)
            self.assertIn("applied", ok.stdout)

    def test_build_pipeline_wires_apply_lkm_compat(self) -> None:
        patches_sh = (ROOT / "scripts" / "lib" / "patches.sh").read_text(encoding="utf-8")
        build_sh = (ROOT / "scripts" / "build.sh").read_text(encoding="utf-8")
        menu_sh = (ROOT / "scripts" / "lib" / "menu.sh").read_text(encoding="utf-8")
        self.assertIn("apply_lkm_compat()", patches_sh)
        self.assertIn("scripts/apply_lkm_compat.py", patches_sh)
        self.assertGreaterEqual(build_sh.count("apply_lkm_compat"), 3)
        self.assertGreaterEqual(menu_sh.count("apply_lkm_compat"), 2)


if __name__ == "__main__":
    unittest.main()
