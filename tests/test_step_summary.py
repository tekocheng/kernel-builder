#!/usr/bin/env python3
"""Tests for structured GitHub Step Summary rendering in scripts/write_metadata.py."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "scripts" / "write_metadata.py"


class StepSummaryTests(unittest.TestCase):
    def test_standard_and_menu_step_summary_renders_markdown_table(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            release = Path(tmp) / "release"
            release.mkdir()
            zip_name = "marble-aospa-shadedark-multi-20261208.zip"
            (release / zip_name).write_bytes(b"PK\x05\x06" + b"\x00" * 1024)
            (release / "kernel-commit.txt").write_text("1234567890abcdef1234567890abcdef12345678\n", encoding="utf-8")
            (release / "kernel-release.txt").write_text("5.10.240-aospa-g123456\n", encoding="utf-8")
            (release / "proc-version.txt").write_text("Linux version 5.10.240-aospa-g123456 (marble@github-actions)\n", encoding="utf-8")
            (release / "manager-commit.txt").write_text(
                "kernelsu=aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa,kernelsu-susfs=019a3c0103a8f8d56675546016c4073d0fd18352\n",
                encoding="utf-8",
            )
            (release / "manager-version.txt").write_text("kernelsu=32700,kernelsu-susfs=32620\n", encoding="utf-8")
            (release / "susfs-commit.txt").write_text("45a057536ddba12fd59fb583a8f5375f83be703e\n", encoding="utf-8")
            (release / "susfs-version.txt").write_text('#define SUSFS_VERSION "v2.4.0"\n', encoding="utf-8")
            (release / "droidspaces-version.txt").write_text("gki-kabi\n", encoding="utf-8")
            (release / "extra-kconfig-status.txt").write_text("5/5 kept\n", encoding="utf-8")
            (release / "custom-patches.txt").write_text("common/01-fix.patch\n", encoding="utf-8")
            (release / "kernel-changelog.txt").write_text("1234567 arm64: test commit one\n89abcde mm: test commit two\n", encoding="utf-8")
            (release / "build-stats.json").write_text(
                json.dumps({"duration_seconds": 425, "duration_human": "7m 05s", "summary": "duration `7m 05s` · ccache `85.0%` (170/200 hits)"}),
                encoding="utf-8",
            )
            summary = Path(tmp) / "summary.md"

            env = os.environ.copy()
            env.update(
                {
                    "DEVICE": "marble",
                    "ARCH": "arm64",
                    "DEVICE_NAME_1": "marble",
                    "DEVICE_NAME_2": "marblein",
                    "SOURCE_KEY": "aospa-shadedark",
                    "SOURCE_DISPLAY": "AOSPA",
                    "ROM_LABEL": "Paranoid Android calcite",
                    "FETCH": "manifest",
                    "MANIFEST_REPO": "aospa-shadedark/kernel_manifest",
                    "MANIFEST_REF": "calcite-xiaomi-sm8450",
                    "MANAGER": "kernelsu",
                    "MANAGER_DISPLAY": "KernelSU",
                    "MANAGER_REPO": "tiann/KernelSU",
                    "MANAGER_REF": "main",
                    "ENABLE_SUSFS": "true",
                    "SUSFS_BRANCH": "gki-android12-5.10",
                    "SUSFS_REF": "45a057536ddba12fd59fb583a8f5375f83be703e",
                    "ENABLE_NOMOUNT": "true",
                    "NOMOUNT_REF": "dev",
                    "EXTRA_KCONFIG": "bbr",
                    "TOOLCHAIN": "android-r596125",
                    "LTO": "thin",
                    "BUILD_SCOPE": "image-only",
                    "USE_CCACHE": "true",
                }
            )
            proc = subprocess.run(
                [
                    sys.executable,
                    str(SCRIPT),
                    "--release-dir",
                    str(release),
                    "--zip-name",
                    zip_name,
                    "--menu-variants",
                    "`kernelsu.p`, `kernelsu-susfs.p`",
                    "--step-summary",
                    str(summary),
                ],
                env=env,
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(proc.returncode, 0, proc.stderr)
            md = summary.read_text(encoding="utf-8")
            self.assertIn(f"### {zip_name}", md)
            self.assertIn("| Field | Value |", md)
            self.assertIn("`image-menu`", md)
            self.assertIn(
                "| **Root Manager** | KernelSU (`aaaaaaaaaaaa` · ver `32700` · +SUSFS `019a3c0103a8` · ver `32620`) |",
                md,
            )
            self.assertIn("`v2.4.0`", md)
            self.assertIn("NoMount (`dev`) · Droidspaces (`gki-kabi`)", md)
            self.assertIn("Extra Kconfig (`bbr`, 5/5 kept)", md)
            self.assertIn("Patches (`common/01-fix.patch`)", md)
            self.assertIn("Recent kernel commits (2)", md)
            self.assertIn("- `1234567` arm64: test commit one", md)
            self.assertIn("| **Build Stats** | duration `7m 05s` · ccache `85.0%` (170/200 hits) |", md)
            self.assertIn("SHA-256", md)
            manifest = json.loads((release / "build-manifest.json").read_text(encoding="utf-8"))
            self.assertTrue(manifest["features"]["droidspaces"])
            self.assertEqual(manifest["build"]["extra_kconfig_status"], "5/5 kept")
            self.assertEqual(manifest["build"]["custom_patches"], ["common/01-fix.patch"])
            self.assertEqual(manifest["build"]["stats"]["duration_seconds"], 425)
            self.assertEqual(manifest["source"]["changelog"], ["1234567 arm64: test commit one", "89abcde mm: test commit two"])
            self.assertNotIn("susfs_ref", manifest["reproduce"]["inputs"])

    def test_standalone_aospa_reproduce_uses_build_aospa_inputs(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            release = Path(tmp) / "release"
            release.mkdir()
            zip_name = "marble-aospa-shadedark-kernelsu-20261209.zip"
            (release / zip_name).write_bytes(b"PK\x05\x06" + b"\x00" * 512)
            (release / "kernel-commit.txt").write_text("1234567890abcdef1234567890abcdef12345678\n", encoding="utf-8")
            (release / "manager-commit.txt").write_text("aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa\n", encoding="utf-8")
            (release / "susfs-commit.txt").write_text("45a057536ddba12fd59fb583a8f5375f83be703e\n", encoding="utf-8")
            summary = Path(tmp) / "summary.md"

            env = os.environ.copy()
            env.update(
                {
                    "WORKFLOW_FILE": "build-aospa.yml",
                    "DEVICE": "marble",
                    "ARCH": "arm64",
                    "DEVICE_NAME_1": "marble",
                    "DEVICE_NAME_2": "marblein",
                    "SOURCE_KEY": "aospa-shadedark",
                    "SOURCE_DISPLAY": "AOSPA",
                    "ROM_LABEL": "Paranoid Android",
                    "FETCH": "manifest",
                    "MANIFEST_REPO": "https://github.com/aospa-shadedark/kernel_manifest.git",
                    "MANIFEST_REF": "calcite-xiaomi-sm8450",
                    "MANAGER": "kernelsu",
                    "MANAGER_DISPLAY": "KernelSU",
                    "MANAGER_REPO": "tiann/KernelSU",
                    "MANAGER_REF": "main",
                    "ENABLE_SUSFS": "true",
                    "SUSFS_CHOICE": "stable",
                    "SUSFS_BRANCH": "gki-android12-5.10",
                    "TOOLCHAIN": "android-r596125",
                    "LTO": "thin",
                    "BUILD_SCOPE": "image-only",
                    "USE_CCACHE": "true",
                    "USE_UNAME_STYLE": "aospa",
                    "UNAME_HASH": "false",
                }
            )
            proc = subprocess.run(
                [sys.executable, str(SCRIPT), "--release-dir", str(release), "--zip-name", zip_name, "--step-summary", str(summary)],
                env=env,
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(proc.returncode, 0, proc.stderr)
            repro = json.loads((release / "reproduce.json").read_text(encoding="utf-8"))
            self.assertEqual(repro["workflow"], "build-aospa.yml")
            self.assertEqual(repro["inputs"]["build_kernelsu"], "true")
            self.assertEqual(repro["inputs"]["build_kernelsu_next"], "false")
            self.assertEqual(repro["inputs"]["build_scope"], "image-only")
            self.assertEqual(repro["inputs"]["source_ref"], "1234567890abcdef1234567890abcdef12345678")
            self.assertEqual(repro["inputs"]["uname_hash"], "false")
            self.assertNotIn("kernel_source", repro["inputs"])
            self.assertNotIn("susfs_ref", repro["inputs"])

    def test_pzqqt_summary_shows_pinned_susfs_kernelsu_commit(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            release = Path(tmp) / "release"
            release.mkdir()
            zip_name = "Bouquet-Kernel-ci-20261208-abc123def456.zip"
            (release / zip_name).write_bytes(b"PK\x05\x06" + b"\x00" * 2048)
            (release / "kernel-release.txt").write_text("5.10.240-Bouquet\n", encoding="utf-8")
            (release / "proc-version.txt").write_text("Linux version 5.10.240-Bouquet\n", encoding="utf-8")
            (release / "manager-commit.txt").write_text("bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb\n", encoding="utf-8")
            (release / "manager-version.txt").write_text("32762\n", encoding="utf-8")
            (release / "manager-susfs-commit.txt").write_text("019a3c0103a8f8d56675546016c4073d0fd18352\n", encoding="utf-8")
            (release / "manager-susfs-version.txt").write_text("32598\n", encoding="utf-8")
            (release / "susfs-commit.txt").write_text("45a057536ddba12fd59fb583a8f5375f83be703e\n", encoding="utf-8")
            (release / "susfs-version.txt").write_text('#define SUSFS_VERSION "v2.4.0"\n', encoding="utf-8")
            summary = Path(tmp) / "summary.md"

            env = os.environ.copy()
            env.update(
                {
                    "VARIANT_LABEL": "Bouquet",
                    "KERNEL_REF": "bouquet_ci",
                    "SHORT_SHA": "abc123def456",
                    "AK3_REPO": "Pzqqt/AnyKernel3",
                    "AK3_REF": "Marble-Bouquet",
                    "CUSTOM_LOCALVERSION": "",
                    "KSU_REPO": "tiann/KernelSU",
                    "KSU_REF": "main",
                    "SUSFS_CHANNEL": "stable",
                    "SUSFS_BRANCH": "gki-android12-5.10",
                    "SUSFS_INCLUDED": "true",
                }
            )
            proc = subprocess.run(
                [
                    sys.executable,
                    str(SCRIPT),
                    "--release-dir",
                    str(release),
                    "--zip-name",
                    zip_name,
                    "--pzqqt-summary",
                    "--step-summary",
                    str(summary),
                ],
                env=env,
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(proc.returncode, 0, proc.stderr)
            md = summary.read_text(encoding="utf-8")
            self.assertIn("### Bouquet-Kernel-ci-20261208-abc123def456.zip", md)
            self.assertIn("`Bouquet` (AOSP)", md)
            self.assertIn("ver `32762`", md)
            self.assertIn("+SUSFS pinned: `019a3c0103a8` · ver `32598`", md)
            self.assertIn("`stable` · `gki-android12-5.10` · `v2.4.0` · (`45a057536ddb`)", md)
            self.assertIn("SHA-256", md)

    def test_pzqqt_melt_marble_melt_summary_reports_hyperos_and_mode(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            release = Path(tmp) / "release"
            release.mkdir()
            zip_name = "Melt-marble-ci-20261208-abc123def456.zip"
            (release / zip_name).write_bytes(b"PK\x05\x06" + b"\x00" * 2048)
            (release / "kernel-release.txt").write_text("5.10.240-Melt\n", encoding="utf-8")
            (release / "manager-commit.txt").write_text("bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb\n", encoding="utf-8")
            (release / "kernel-audit.json").write_text(
                json.dumps({"summary": "Image 37.50 MiB · 12 .ko · LTO=thin · KSU=y"}) + "\n",
                encoding="utf-8",
            )
            summary = Path(tmp) / "summary.md"

            env = os.environ.copy()
            env.update(
                {
                    "VARIANT_LABEL": "Melt",
                    "KERNEL_REF": "melt-rebase-4LazyGoogle",
                    "SHORT_SHA": "abc123def456",
                    "AK3_REPO": "Pzqqt/AnyKernel3",
                    "AK3_REF": "Marble-Melt",
                    "MELT_AK3_MODE": "marble-melt",
                    "CUSTOM_LOCALVERSION": "",
                    "KSU_REPO": "tiann/KernelSU",
                    "KSU_REF": "main",
                    "SUSFS_CHANNEL": "none",
                    "SUSFS_INCLUDED": "false",
                }
            )
            proc = subprocess.run(
                [
                    sys.executable,
                    str(SCRIPT),
                    "--release-dir",
                    str(release),
                    "--zip-name",
                    zip_name,
                    "--pzqqt-summary",
                    "--step-summary",
                    str(summary),
                ],
                env=env,
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(proc.returncode, 0, proc.stderr)
            md = summary.read_text(encoding="utf-8")
            self.assertIn("`Melt` (HyperOS)", md)
            self.assertIn("`Pzqqt/AnyKernel3@Marble-Melt` (full modules + DTB)", md)
            self.assertIn("Kernel Audit", md)
            self.assertIn("Image 37.50 MiB · 12 .ko · LTO=thin · KSU=y", md)
            self.assertIn("Reproduce this exact build (pinned refs)", md)
            self.assertIn("gh workflow run build-pzqqt.yml", md)
            repro = json.loads((release / "reproduce.json").read_text(encoding="utf-8"))
            self.assertEqual(repro["workflow"], "build-pzqqt.yml")
            self.assertEqual(repro["inputs"]["ksu_ref"], "bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb")

    def test_pzqqt_summary_writes_manifests_even_without_step_summary(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            release = Path(tmp) / "release"
            release.mkdir()
            zip_name = "Melt-marble-ci-20261210-abc123def456.zip"
            (release / zip_name).write_bytes(b"PK\x05\x06" + b"\x00" * 512)
            (release / "kernel-release.txt").write_text("5.10.275-Glow\n", encoding="utf-8")
            (release / "manager-commit.txt").write_text("cccccccccccccccccccccccccccccccccccccccc\n", encoding="utf-8")

            env = {
                **os.environ,
                "VARIANT_LABEL": "Melt",
                "KERNEL_REF": "melt-rebase-4LazyGoogle",
                "SHORT_SHA": "abc123def456",
                "AK3_REPO": "Pzqqt/AnyKernel3",
                "AK3_REF": "Marble-Melt",
                "KSU_REPO": "tiann/KernelSU",
                "KSU_REF": "main",
                "SUSFS_CHANNEL": "none",
                "SUSFS_INCLUDED": "false",
            }
            proc = subprocess.run(
                [
                    sys.executable,
                    str(SCRIPT),
                    "--release-dir",
                    str(release),
                    "--zip-name",
                    zip_name,
                    "--pzqqt-summary",
                ],
                env=env,
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(proc.returncode, 0, proc.stderr)
            self.assertTrue((release / "pzqqt-manifest.json").is_file())
            self.assertTrue((release / "reproduce.json").is_file())


if __name__ == "__main__":
    unittest.main()
