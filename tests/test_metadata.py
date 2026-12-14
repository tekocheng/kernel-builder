from __future__ import annotations

import importlib.util
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location("write_metadata", ROOT / "scripts" / "write_metadata.py")
assert SPEC and SPEC.loader
metadata = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(metadata)


class MetadataTests(unittest.TestCase):
    def test_writes_build_manifest_and_checksum_summary(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            release = Path(temp)
            (release / "sample.zip").write_bytes(b"kernel zip")
            (release / "kernel-commit.txt").write_text("abc123\n", encoding="utf-8")
            (release / "manager-commit.txt").write_text("def456\n", encoding="utf-8")
            (release / "project-commits.tsv").write_text(
                "kernel\thttps://example.invalid/kernel.git\tmain\tabc123\n", encoding="utf-8"
            )
            env = {
                "DEVICE": "marble",
                "ARCH": "arm64",
                "DEVICE_NAME_1": "marble",
                "SOURCE_KEY": "aosp",
                "SOURCE_DISPLAY": "AOSP",
                "FETCH": "git",
                "KERNEL_REPO": "owner/kernel",
                "KERNEL_REF": "main",
                "KERNEL_PATH": ".",
                "MANAGER": "kernelsu",
                "MANAGER_DISPLAY": "KernelSU",
                "MANAGER_REPO": "tiann/KernelSU",
                "MANAGER_REF": "main",
                "ENABLE_SUSFS": "false",
                "ENABLE_NOMOUNT": "false",
                "TOOLCHAIN": "llvm-23.1.5",
                "LTO": "thin",
                "BUILD_SCOPE": "image-only",
                "USE_CCACHE": "true",
            }
            with patch.dict(os.environ, env), patch("sys.argv", ["write_metadata.py", "--release-dir", str(release), "--zip-name", "sample.zip"]):
                metadata.main()
            result = json.loads((release / "build-manifest.json").read_text(encoding="utf-8"))
            self.assertEqual(result["source"]["commit"], "abc123")
            self.assertEqual(result["manager"]["commit"], "def456")
            self.assertEqual(result["manager"]["repository"], "tiann/KernelSU")
            self.assertEqual(result["manager"]["requested_revision"], "main")
            self.assertNotIn("effective_repository", result["manager"])
            self.assertNotIn("effective_revision", result["manager"])
            self.assertEqual(result["source"]["manifest_projects"][0]["path"], "kernel")
            info = (release / "build-info.txt").read_text(encoding="utf-8")
            self.assertIn("zip_sha256:", info)
            self.assertIn("build_manifest: build-manifest.json", info)



class ManagerVersionTests(unittest.TestCase):
    def run_metadata(self, version: str | None) -> tuple[dict, str]:
        with tempfile.TemporaryDirectory() as temp:
            release = Path(temp)
            (release / "sample.zip").write_bytes(b"kernel zip")
            if version is not None:
                (release / "manager-version.txt").write_text(version, encoding="utf-8")
            env = {"DEVICE": "marble", "MANAGER": "kernelsu", "MANAGER_DISPLAY": "KernelSU", "TOOLCHAIN": "t", "LTO": "thin", "BUILD_SCOPE": "image-only"}
            with patch.dict(os.environ, env), patch("sys.argv", ["write_metadata.py", "--release-dir", str(release), "--zip-name", "sample.zip"]):
                metadata.main()
            manifest = json.loads((release / "build-manifest.json").read_text(encoding="utf-8"))
            return manifest["manager"], (release / "build-info.txt").read_text(encoding="utf-8")

    def test_version_printed_by_the_build_is_recorded(self) -> None:
        manager, info = self.run_metadata("33757\n")
        self.assertEqual(manager["version"], "33757")
        self.assertIn("manager_version: 33757\n", info)

    def test_several_managers_keep_their_pairs(self) -> None:
        _, info = self.run_metadata("kernelsu=32746,kernelsu-next=33757\n")
        self.assertIn("manager_version: kernelsu=32746,kernelsu-next=33757\n", info)

    def test_missing_or_empty_version_reads_n_a(self) -> None:
        for content in (None, "\n"):
            with self.subTest(content=content):
                manager, info = self.run_metadata(content)
                self.assertEqual(manager["version"], "")
                self.assertIn("manager_version: n/a\n", info)

    def test_manager_tag_recorded_for_standard_multi_and_pzqqt(self) -> None:
        import subprocess

        with tempfile.TemporaryDirectory() as temp:
            release = Path(temp) / "rel"
            release.mkdir()
            (release / "sample.zip").write_bytes(b"kernel zip")
            (release / "manager-commit.txt").write_text(
                "kernelsu-next=6f53fa665f1c0000000000000000000000000000,"
                "sukisu-nova=1439545f12bf0000000000000000000000000000,"
                "sukisu-nova-susfs=4bec532dd4470000000000000000000000000000\n",
                encoding="utf-8",
            )
            (release / "manager-tag.txt").write_text(
                "kernelsu-next=v1.0.9,sukisu-nova=v3.2.0,sukisu-nova-susfs=v3.1.0\n",
                encoding="utf-8",
            )
            (release / "manager-version.txt").write_text(
                "kernelsu-next=33764,sukisu-nova=35192,sukisu-nova-susfs=30007\n",
                encoding="utf-8",
            )
            summary = Path(temp) / "summary.md"
            env = {
                "DEVICE": "marble",
                "MANAGER": "kernelsu-next,sukisu-nova",
                "MANAGER_DISPLAY": "KernelSU-Next, SukiSU Nova",
                "TOOLCHAIN": "android-r596125",
                "LTO": "thin",
                "BUILD_SCOPE": "image-only",
            }
            with patch.dict(os.environ, env), patch(
                "sys.argv",
                [
                    "write_metadata.py",
                    "--release-dir",
                    str(release),
                    "--zip-name",
                    "sample.zip",
                    "--step-summary",
                    str(summary),
                ],
            ):
                metadata.main()
            manifest = json.loads((release / "build-manifest.json").read_text(encoding="utf-8"))
            self.assertEqual(manifest["manager"]["tag"], "kernelsu-next=v1.0.9,sukisu-nova=v3.2.0,sukisu-nova-susfs=v3.1.0")
            info = (release / "build-info.txt").read_text(encoding="utf-8")
            self.assertIn("manager_tag: kernelsu-next=v1.0.9,sukisu-nova=v3.2.0,sukisu-nova-susfs=v3.1.0\n", info)
            summary_md = summary.read_text(encoding="utf-8")
            mgr_row = next(line for line in summary_md.splitlines() if line.startswith("| **Root Manager** |"))
            self.assertIn("KernelSU-Next (`v1.0.9` · `6f53fa665f1c` · ver `33764`)", mgr_row)
            self.assertIn("SukiSU Nova (`v3.2.0` · `1439545f12bf` · ver `35192` · +SUSFS `v3.1.0` · `4bec532dd447` · ver `30007`)", mgr_row)
            self.assertNotIn("kernelsu-next=6f53", mgr_row)

            # Pzqqt manifest records ksu_tag and ksu_susfs_tag
            prel = Path(temp) / "pzqqt"
            prel.mkdir()
            (prel / "Melt.zip").write_bytes(b"zip")
            (prel / "manager-commit.txt").write_text("bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb\n", encoding="utf-8")
            (prel / "manager-tag.txt").write_text("v3.3.2\n", encoding="utf-8")
            (prel / "manager-version.txt").write_text("32767\n", encoding="utf-8")
            (prel / "manager-susfs-commit.txt").write_text("019a3c0103a80000000000000000000000000000\n", encoding="utf-8")
            (prel / "manager-susfs-tag.txt").write_text("v3.2.0\n", encoding="utf-8")
            (prel / "manager-susfs-version.txt").write_text("32598\n", encoding="utf-8")
            with patch.dict(
                os.environ,
                {"VARIANT_LABEL": "Melt", "SUSFS_INCLUDED": "true", "KSU_REPO": "tiann/KernelSU", "KSU_REF": "main"},
            ):
                metadata.write_pzqqt_summary(prel, "Melt.zip", None)
            p_manifest = json.loads((prel / "pzqqt-manifest.json").read_text(encoding="utf-8"))
            self.assertEqual(p_manifest["ksu_tag"], "v3.3.2")
            self.assertEqual(p_manifest["ksu_susfs_tag"], "v3.2.0")

            # patches.sh record_manager_commit detects git tag into manager-tag.txt
            kdir = Path(temp) / "kernel"
            ksu_dir = kdir / "KernelSU"
            ksu_dir.mkdir(parents=True)
            subprocess.run(["git", "init", "-q"], cwd=ksu_dir, check=True)
            subprocess.run(["git", "config", "user.email", "ci@test.local"], cwd=ksu_dir, check=True)
            subprocess.run(["git", "config", "user.name", "CI"], cwd=ksu_dir, check=True)
            (ksu_dir / "README.md").write_text("ksu\n", encoding="utf-8")
            subprocess.run(["git", "add", "README.md"], cwd=ksu_dir, check=True)
            subprocess.run(["git", "commit", "-q", "-m", "init"], cwd=ksu_dir, check=True)
            subprocess.run(["git", "tag", "v3.3.2"], cwd=ksu_dir, check=True)
            out_rel = Path(temp) / "out_rel"
            out_rel.mkdir()
            subprocess.run(
                [
                    "bash",
                    "-c",
                    f'set -euo pipefail; log() {{ :; }}; MANAGER=kernelsu; MANAGER_REF=main; KERNEL_DIR="{kdir}"; RELEASE="{out_rel}"; '
                    f'source "{ROOT / "scripts" / "lib" / "patches.sh"}"; record_manager_commit',
                ],
                check=True,
            )
            self.assertEqual((out_rel / "manager-tag.txt").read_text(encoding="utf-8").strip(), "v3.3.2")


if __name__ == "__main__":
    unittest.main()
