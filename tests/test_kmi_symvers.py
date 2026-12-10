#!/usr/bin/env python3
"""Unit tests for scripts/check_kmi_symvers.py (KMI / symbol CRC guard)."""

from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
import check_kmi_symvers as kmi  # noqa: E402


def _symvers(rows: list[tuple[str, str]]) -> str:
    return "".join(f"{crc}\t{sym}\tvmlinux\tEXPORT_SYMBOL_GPL\t\n" for crc, sym in rows)


class KmiSymversTests(unittest.TestCase):
    def test_ok_when_variant_only_adds_symbols(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            (tmp / "stock").write_text(_symvers([("0x1111aaaa", "kmalloc"), ("0x2222bbbb", "vfs_read")]), encoding="utf-8")
            (tmp / "ksu").write_text(
                _symvers([("0x1111aaaa", "kmalloc"), ("0x2222bbbb", "vfs_read"), ("0x3333cccc", "ksu_handle_execve")]),
                encoding="utf-8",
            )
            res = kmi.run_check(tmp / "stock", [("kernelsu", tmp / "ksu")])
            self.assertEqual(res["status"], "ok")
            self.assertEqual(res["variants"]["kernelsu"]["added_count"], 1)
            self.assertIn("kernelsu OK (+1 new)", kmi.summary_line(res))

    def test_mismatch_on_changed_or_removed_crc_and_cli_outputs(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            (tmp / "stock").write_text(_symvers([("0x1111aaaa", "kmalloc"), ("0x2222bbbb", "vfs_read"), ("0x4444dddd", "path_umount")]), encoding="utf-8")
            (tmp / "susfs").write_text(_symvers([("0x1111aaaa", "kmalloc"), ("0x9999ffff", "vfs_read")]), encoding="utf-8")
            out = tmp / "kmi.json"
            summary = tmp / "summary.md"
            proc = subprocess.run(
                [
                    sys.executable,
                    str(ROOT / "scripts" / "check_kmi_symvers.py"),
                    "--base", str(tmp / "stock"),
                    "--variant", f"kernelsu-susfs={tmp / 'susfs'}",
                    "--output", str(out),
                    "--step-summary", str(summary),
                ],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(proc.returncode, 0, proc.stderr)
            self.assertIn("::warning::KMI check: MISMATCH", proc.stdout)
            data = json.loads(out.read_text(encoding="utf-8"))
            self.assertEqual(data["status"], "mismatch")
            self.assertEqual(data["variants"]["kernelsu-susfs"]["changed"], ["vfs_read"])
            self.assertEqual(data["variants"]["kernelsu-susfs"]["removed"], ["path_umount"])
            md = summary.read_text(encoding="utf-8")
            self.assertIn("[!WARNING]", md)
            self.assertIn("`vfs_read`", md)

            strict = subprocess.run(
                [sys.executable, str(ROOT / "scripts" / "check_kmi_symvers.py"), "--base", str(tmp / "stock"),
                 "--variant", f"x={tmp / 'susfs'}", "--strict"],
                capture_output=True, text=True, check=False,
            )
            self.assertEqual(strict.returncode, 1)

    def test_skips_without_modversions_or_stock_file(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            (tmp / "stock").write_text(
                _symvers([("0x00000000", "kmalloc"), ("0xZZZZ", "corrupt_line")]),
                encoding="utf-8",
            )
            parsed = kmi.parse_symvers(tmp / "stock")
            self.assertNotIn("corrupt_line", parsed)
            res = kmi.run_check(tmp / "stock", [("ksu", tmp / "stock")])
            self.assertEqual(res["status"], "skipped")
            self.assertIn("MODVERSIONS", res["reason"])
            res2 = kmi.run_check(tmp / "missing", [])
            self.assertEqual(res2["status"], "skipped")

    def test_menu_build_wires_kmi_guard(self) -> None:
        menu_sh = (ROOT / "scripts" / "lib" / "menu.sh").read_text(encoding="utf-8")
        self.assertIn("symvers_${name}", menu_sh)
        self.assertIn('run_kmi_guard "${v}"', menu_sh)
        self.assertIn("scripts/check_kmi_symvers.py", menu_sh)
        notes = (ROOT / "scripts" / "generate_release_notes.py").read_text(encoding="utf-8")
        self.assertIn('"KMI Check"', notes)


if __name__ == "__main__":
    unittest.main()
