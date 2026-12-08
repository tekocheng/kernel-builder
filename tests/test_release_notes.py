#!/usr/bin/env python3
"""Unit tests for scripts/generate_release_notes.py and draft release wiring."""

from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "scripts" / "generate_release_notes.py"


class ReleaseNotesTests(unittest.TestCase):
    def test_generates_notes_for_standard_menu_and_pzqqt_manifests(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_str:
            tmp = Path(tmp_str)
            art = tmp / "artifacts"
            (art / "job-aospa").mkdir(parents=True)
            (art / "job-melt").mkdir(parents=True)

            std_manifest = {
                "device": {"key": "marble", "name1": "marble", "name2": "marblein"},
                "source": {
                    "display": "AOSPA",
                    "rom": "Paranoid Android calcite",
                    "manifest_repository": "aospa-shadedark/kernel_manifest",
                    "manifest_revision": "calcite-xiaomi-sm8450",
                    "commit": "1234567890abcdef1234567890abcdef12345678",
                },
                "manager": {
                    "key": "kernelsu",
                    "display": "KernelSU",
                    "commit": "kernelsu=aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa,kernelsu-susfs=019a3c0103a8f8d56675546016c4073d0fd18352",
                    "version": "kernelsu=32700,kernelsu-susfs=32620",
                },
                "features": {
                    "susfs": True,
                    "susfs_branch": "gki-android12-5.10",
                    "susfs_version": '#define SUSFS_VERSION "v2.4.0"',
                    "susfs_commit": "45a057536ddba12fd59fb583a8f5375f83be703e",
                    "nomount": True,
                    "nomount_revision": "dev",
                    "droidspaces": True,
                    "droidspaces_version": "gki-kabi",
                },
                "toolchain": {"name": "android-r596125"},
                "build": {
                    "scope": "image-only",
                    "lto": "thin",
                    "kernel_release": "5.10.240-aospa-g123456",
                    "menu_variants": "`kernelsu.p`, `kernelsu-susfs.p`",
                    "extra_kconfig": "bbr, ntfs3",
                },
                "artifacts": [
                    {"name": "marble-aospa-menu-r99.zip", "size_bytes": 24 * 1024 * 1024, "sha256": "f" * 64}
                ],
            }
            (art / "job-aospa" / "build-manifest.json").write_text(json.dumps(std_manifest), encoding="utf-8")

            pzqqt_manifest = {
                "variant_label": "Melt",
                "rom": "HyperOS",
                "kernel_repository": "Pzqqt/android_kernel_xiaomi_marble",
                "kernel_ref": "melt-rebase-4LazyGoogle",
                "short_sha": "abc123def456",
                "kernel_release": "5.10.240-Melt",
                "ksu_repo": "tiann/KernelSU",
                "ksu_ref": "main",
                "ksu_commit": "bbbbbbbbbbbb",
                "ksu_susfs_commit": "019a3c0103a8",
                "susfs_included": True,
                "susfs_channel": "stable",
                "susfs_branch": "gki-android12-5.10",
                "susfs_version": "v2.4.0",
                "susfs_commit": "45a057536ddb",
                "ak3_repo": "Pzqqt/AnyKernel3",
                "ak3_ref": "Marble-Melt",
                "melt_ak3_mode": "marble-melt",
                "zip_name": "Melt-marble-ci-20261208-abc123def456-multi.zip",
                "zip_size_bytes": 42 * 1024 * 1024,
                "zip_sha256": "e" * 64,
            }
            (art / "job-melt" / "pzqqt-manifest.json").write_text(json.dumps(pzqqt_manifest), encoding="utf-8")

            out = tmp / "release-notes.md"
            proc = subprocess.run(
                [
                    sys.executable,
                    str(SCRIPT),
                    "--artifacts-dir",
                    str(art),
                    "--output",
                    str(out),
                    "--run-number",
                    "99",
                    "--run-url",
                    "https://github.com/tekocheng/kernel-builder/actions/runs/99",
                ],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(proc.returncode, 0, proc.stderr)
            md = out.read_text(encoding="utf-8")
            self.assertIn("marble-aospa-menu-r99.zip", md)
            self.assertIn("https://t.me/KernelSU_group/3234", md)
            self.assertIn("Vol+", md)
            self.assertIn("Extra Kconfig (`bbr, ntfs3`)", md)
            self.assertIn("Melt-marble-ci-20261208-abc123def456-multi.zip", md)
            self.assertIn("`Melt` (**HyperOS**)", md)
            self.assertIn("`Pzqqt/AnyKernel3@Marble-Melt` (full modules + DTB)", md)
            self.assertIn("+SUSFS pin `019a3c0103a8`", md)
            self.assertIn("sha256sum -c", md)

    def test_workflows_use_generate_release_notes_notes_file(self) -> None:
        for wf_name in ("build-advanced.yml", "build-pzqqt.yml"):
            text = (ROOT / ".github" / "workflows" / wf_name).read_text(encoding="utf-8")
            self.assertIn("scripts/generate_release_notes.py", text)
            self.assertIn("--notes-file release-notes.md", text)


if __name__ == "__main__":
    unittest.main()
