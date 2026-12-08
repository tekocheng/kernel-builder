#!/usr/bin/env python3
"""Unit tests for scripts/apply_custom_patches.py."""

from __future__ import annotations

import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
import apply_custom_patches as acp  # noqa: E402


PATCH_COMMON = """\
--- a/drivers/demo.c
+++ b/drivers/demo.c
@@ -1,3 +1,3 @@
 int a = 1;
-int b = 2;
+int b = 20;
 int c = 3;
"""

PATCH_SOURCE = """\
--- a/drivers/demo.c
+++ b/drivers/demo.c
@@ -1,3 +1,3 @@
 int a = 1;
 int b = 20;
-int c = 3;
+int c = 30;
"""

PATCH_BAD = """\
--- a/drivers/demo.c
+++ b/drivers/demo.c
@@ -1,3 +1,3 @@
-int nonexistent = 99;
+int nonexistent = 100;
"""


class CustomPatchesTests(unittest.TestCase):
    def _init_kernel_repo(self, kdir: Path) -> None:
        (kdir / "drivers").mkdir(parents=True)
        (kdir / "drivers" / "demo.c").write_text("int a = 1;\nint b = 2;\nint c = 3;\n", encoding="utf-8")
        subprocess.run(["git", "init", "-q"], cwd=kdir, check=True)
        subprocess.run(["git", "config", "user.name", "test"], cwd=kdir, check=True)
        subprocess.run(["git", "config", "user.email", "test@example.invalid"], cwd=kdir, check=True)
        subprocess.run(["git", "add", "."], cwd=kdir, check=True)
        subprocess.run(["git", "commit", "-q", "-m", "init"], cwd=kdir, check=True)

    def test_applies_common_then_source_patches_and_is_idempotent(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_str:
            tmp = Path(tmp_str)
            kdir = tmp / "kernel"
            self._init_kernel_repo(kdir)
            pdir = tmp / "patches"
            (pdir / "common").mkdir(parents=True)
            (pdir / "evolutionx").mkdir(parents=True)
            (pdir / "lineage").mkdir(parents=True)
            (pdir / "common" / "01-common.patch").write_text(PATCH_COMMON, encoding="utf-8")
            (pdir / "evolutionx" / "02-evox.patch").write_text(PATCH_SOURCE, encoding="utf-8")
            (pdir / "lineage" / "99-ignored.patch").write_text(PATCH_BAD, encoding="utf-8")
            record = tmp / "release" / "custom-patches.txt"

            applied = acp.apply_custom_patches(kdir, pdir, "evolutionx", record_file=record)
            self.assertEqual(applied, ["common/01-common.patch", "evolutionx/02-evox.patch"])
            content = (kdir / "drivers" / "demo.c").read_text(encoding="utf-8")
            self.assertIn("int b = 20;", content)
            self.assertIn("int c = 30;", content)
            self.assertEqual(
                record.read_text(encoding="utf-8").splitlines(),
                ["common/01-common.patch", "evolutionx/02-evox.patch"],
            )

            # Re-running on the already-patched tree skips cleanly without failing.
            applied_again = acp.apply_custom_patches(kdir, pdir, "evolutionx", record_file=record)
            self.assertEqual(applied_again, ["common/01-common.patch", "evolutionx/02-evox.patch"])

    def test_rejects_bad_source_key_and_escaping_symlink(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_str:
            tmp = Path(tmp_str)
            pdir = tmp / "patches"
            (pdir / "common").mkdir(parents=True)
            with self.assertRaises(acp.CustomPatchError):
                acp.discover_patches(pdir, "../escape")

            outside = tmp / "outside.patch"
            outside.write_text(PATCH_COMMON, encoding="utf-8")
            (pdir / "common" / "evil.patch").symlink_to(outside)
            with self.assertRaises(acp.CustomPatchError):
                acp.discover_patches(pdir, "marble")

    def test_failing_patch_raises_clear_error(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_str:
            tmp = Path(tmp_str)
            kdir = tmp / "kernel"
            self._init_kernel_repo(kdir)
            pdir = tmp / "patches"
            (pdir / "common").mkdir(parents=True)
            (pdir / "common" / "broken.patch").write_text(PATCH_BAD, encoding="utf-8")
            with self.assertRaises(acp.CustomPatchError) as caught:
                acp.apply_custom_patches(kdir, pdir, "aospa-shadedark")
            self.assertIn("common/broken.patch", str(caught.exception))

    def test_noop_when_no_patches_present(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_str:
            tmp = Path(tmp_str)
            kdir = tmp / "kernel"
            kdir.mkdir()
            pdir = tmp / "patches"
            pdir.mkdir()
            record = tmp / "custom-patches.txt"
            self.assertEqual(acp.apply_custom_patches(kdir, pdir, "marble", record_file=record), [])
            self.assertFalse(record.exists())


if __name__ == "__main__":
    unittest.main()
