"""Unit tests for scripts/manage_kernel_source.py and .github/workflows/add-source.yml."""

from __future__ import annotations

import json
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
import manage_kernel_source as mks  # noqa: E402


class ManageKernelSourceTests(unittest.TestCase):
    def _copy_minimal_repo(self, dest: Path) -> None:
        for rel in (
            "config/sources.json",
            "config/toolchains.json",
            ".github/workflows/build-aosp.yml",
            ".github/workflows/auto-build.yml",
            ".github/workflows/dry-run.yml",
            "bot/worker.js",
        ):
            src = ROOT / rel
            dst = dest / rel
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, dst)

    def test_auto_detects_linux_66_and_companion_repos(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            repo_copy = Path(td)
            self._copy_minimal_repo(repo_copy)

            def fake_get(url: str, **_kw):
                if "/commits/16" in url:
                    return json.dumps({"sha": "c" * 40})
                if url.endswith("/Makefile"):
                    return "VERSION = 6\nPATCHLEVEL = 6\nSUBLEVEL = 90\n"
                if url.endswith("/arch/arm64/configs/gki_defconfig"):
                    return "CONFIG_ARM64=y\n"
                raise RuntimeError("404")

            res = mks.add_or_update_source(
                root=repo_copy,
                key="derpfest",
                display="DerpFest",
                rom="DerpFest 16 (Linux 6.6)",
                repo="DerpFest/kernel_xiaomi_sm8450",
                ref="16",
                getter=fake_get,
            )
            self.assertEqual(res["action"], "added")
            self.assertEqual(res["entry"]["toolchain"], "android-r510928")
            self.assertEqual(res["entry"]["susfs_branch"], "gki-android15-6.6")
            self.assertEqual(len(res["entry"]["extra"]), 2)
            self.assertIn("config/sources.json", res["touched_files"])
            self.assertIn(".github/workflows/build-aosp.yml", res["touched_files"])
            self.assertIn("bot/worker.js", res["touched_files"])
            self.assertIn("- derpfest", (repo_copy / ".github" / "workflows" / "build-aosp.yml").read_text())

    def test_rejects_reserved_key_and_unknown_toolchain(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            repo_copy = Path(td)
            self._copy_minimal_repo(repo_copy)
            with self.assertRaises(mks.SourceToolError):
                mks.add_or_update_source(
                    root=repo_copy,
                    key="custom",
                    display="Custom",
                    rom="",
                    repo="o/r",
                    ref="main",
                    skip_probe=True,
                )
            with self.assertRaises(mks.SourceToolError):
                mks.add_or_update_source(
                    root=repo_copy,
                    key="voltage",
                    display="VoltageOS",
                    rom="",
                    repo="o/r",
                    ref="main",
                    toolchain="nonexistent-tc",
                    skip_probe=True,
                )


if __name__ == "__main__":
    unittest.main()
