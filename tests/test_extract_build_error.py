#!/usr/bin/env python3
"""Unit tests for scripts/extract_build_error.py."""

from __future__ import annotations

import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
import extract_build_error as ebe  # noqa: E402


class ExtractBuildErrorTests(unittest.TestCase):
    def test_extracts_compiler_and_linker_errors_stripping_ansi(self) -> None:
        lines = [
            "  CC      drivers/misc/foo.o",
            "\x1b[31mfs/namespace.c:412:10: error: use of undeclared identifier 'susfs_flag'\x1b[0m",
            "  note: expanded from macro 'SUSFS_CHECK'",
            "  LD      vmlinux.o",
            "ld.lld: error: undefined symbol: __kcfi_typeid_idmap_cpu_replace_ttbr1",
            "make[1]: *** [Makefile:1234: vmlinux] Error 1",
        ]
        diag = ebe.extract_diagnostics(lines)
        self.assertEqual(diag["matched_count"], 3)
        snippet = str(diag["telegram_snippet"])
        self.assertIn("fs/namespace.c:412:10: error: use of undeclared identifier", snippet)
        self.assertIn("ld.lld: error: undefined symbol: __kcfi_typeid_idmap_cpu_replace_ttbr1", snippet)
        self.assertNotIn("\x1b[", snippet)
        self.assertNotIn("note: expanded", snippet)

    def test_preserves_werror_diagnostics_while_ignoring_compiler_flags(self) -> None:
        lines = [
            "clang -Wall -Werror=implicit-function-declaration -c drivers/misc/ntsync.c -o drivers/misc/ntsync.o",
            "drivers/misc/ntsync.c:402:2: error: implicit declaration of function 'lockdep_is_held' [-Werror=implicit-function-declaration]",
            "  note: expanded from macro 'ntsync_assert_held'",
            "make[3]: *** [scripts/Makefile.build:279: drivers/misc/ntsync.o] Error 1",
        ]
        diag = ebe.extract_diagnostics(lines)
        self.assertEqual(diag["matched_count"], 2)
        snippet = str(diag["telegram_snippet"])
        self.assertIn("implicit declaration of function 'lockdep_is_held'", snippet)
        self.assertNotIn("clang -Wall", snippet)
        self.assertNotIn("note: expanded", snippet)

    def test_falls_back_to_tail_when_no_error_pattern_matches(self) -> None:
        lines = [f"step {i}" for i in range(1, 30)]
        diag = ebe.extract_diagnostics(lines)
        self.assertEqual(diag["matched_count"], 0)
        self.assertEqual(diag["telegram_snippet"], "step 27\nstep 28\nstep 29")

    def test_cli_scans_directory_and_writes_telegram_diagnosis_and_summary(self) -> None:
        import json

        with tempfile.TemporaryDirectory() as tmp_str:
            tmp = Path(tmp_str)
            out_dir = tmp / "kernel" / "out"
            out_dir.mkdir(parents=True)
            (out_dir / "make-output.log").write_text(
                "CC init/main.o\ninit/main.c:99:1: fatal error: missing.h: No such file or directory\n",
                encoding="utf-8",
            )
            rel = tmp / "release"
            rel.mkdir()
            (rel / "build-error.log").write_text("::error::CONFIG_KSU_SUSFS did not stay enabled\n", encoding="utf-8")

            tg_out = rel / "build-error-summary.txt"
            diag_out = rel / "build-diagnosis.json"
            summary = tmp / "summary.md"
            proc = subprocess.run(
                [
                    sys.executable,
                    str(ROOT / "scripts" / "extract_build_error.py"),
                    "--search-dir",
                    str(tmp),
                    "--telegram-out",
                    str(tg_out),
                    "--diagnosis-out",
                    str(diag_out),
                    "--step-summary",
                    str(summary),
                    "--title",
                    "Failure diagnostics (test)",
                ],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(proc.returncode, 0, proc.stderr)
            tg_text = tg_out.read_text(encoding="utf-8")
            self.assertIn("CONFIG_KSU_SUSFS did not stay enabled", tg_text)
            self.assertIn("fatal error: missing.h", tg_text)
            diag_json = json.loads(diag_out.read_text(encoding="utf-8"))
            self.assertEqual(diag_json["category"], "SUSFS_CONFLICT")
            self.assertEqual([a["code"] for a in diag_json["actions"]], ["sus_s", "sus_0"])
            md_text = summary.read_text(encoding="utf-8")
            self.assertIn("### Failure diagnostics (test)", md_text)
            self.assertIn("SUSFS_CONFLICT", md_text)
            self.assertIn("<details open>", md_text)
            self.assertIn("fatal error: missing.h", md_text)

    def test_classify_failure_covers_all_categories(self) -> None:
        self.assertEqual(ebe.classify_failure(["ld.lld killed: Cannot allocate memory"])["category"], "OOM_FULL_LTO")
        self.assertEqual(ebe.classify_failure(["cp: error writing out: No space left on device"])["category"], "DISK_FULL")
        self.assertEqual(ebe.classify_failure(["Hunk #1 FAILED in fs/namespace.c"])["category"], "SUSFS_CONFLICT")
        self.assertEqual(ebe.classify_failure(["CONFIG_NOMOUNT did not stay enabled"])["category"], "NOMOUNT_CONFLICT")
        self.assertEqual(ebe.classify_failure(["CONFIG_NTSYNC did not stay enabled"])["category"], "KCONFIG_DROP")
        self.assertEqual(ebe.classify_failure(["fatal: unable to access 'https://example.invalid/': Could not resolve host"])["category"], "FETCH_TIMEOUT")
        self.assertEqual(ebe.classify_failure(["drivers/foo.c:1: error: undeclared"], matched_count=1)["category"], "COMPILE_ERROR")
        self.assertEqual(ebe.classify_failure(["just some text"], matched_count=0)["category"], "UNKNOWN")


if __name__ == "__main__":
    unittest.main()
