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
                "ksu_version": "32762",
                "ksu_susfs_commit": "019a3c0103a8",
                "ksu_susfs_version": "32598",
                "susfs_included": True,
                "susfs_channel": "stable",
                "susfs_branch": "gki-android12-5.10",
                "susfs_version": "v2.4.0",
                "susfs_commit": "45a057536ddb",
                "ak3_repo": "Pzqqt/AnyKernel3",
                "ak3_ref": "Marble-Melt",
                "melt_ak3_mode": "marble-melt",
                "zip_name": "Melt-marble-ci-20261208-abc123def456.zip",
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
            self.assertIn("Melt-marble-ci-20261208-abc123def456.zip", md)
            self.assertIn("`Melt` (**HyperOS**)", md)
            self.assertIn("`Pzqqt/AnyKernel3@Marble-Melt` (full modules + DTB)", md)
            self.assertIn("ver `32762`", md)
            self.assertIn("+SUSFS pin `019a3c0103a8` · ver `32598`", md)
            self.assertIn("sha256sum -c", md)

    def test_workflows_use_generate_release_notes_notes_file(self) -> None:
        for wf_name in ("build-aospa.yml", "build-aosp.yml", "build-custom.yml", "build-pzqqt.yml", "auto-build.yml"):
            text = (ROOT / ".github" / "workflows" / wf_name).read_text(encoding="utf-8")
            self.assertIn("./.github/actions/publish-release", text)
        action_text = (ROOT / ".github" / "actions" / "publish-release" / "action.yml").read_text(encoding="utf-8")
        self.assertIn("scripts/generate_release_notes.py", action_text)
        self.assertIn("--notes-file release-notes.md", action_text)

    def test_renders_extra_kconfig_status_custom_patches_audit_and_stats(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_str:
            tmp = Path(tmp_str)
            art = tmp / "artifacts"
            (art / "std").mkdir(parents=True)
            (art / "pzqqt").mkdir(parents=True)

            std_manifest = {
                "device": {"key": "marble", "name1": "marble", "name2": "marblein"},
                "source": {
                    "display": "AOSPA",
                    "rom": "PA",
                    "repository": "o/r",
                    "requested_revision": "17",
                    "commit": "a" * 40,
                    "changelog": ["abc1234 arm64: test change"],
                },
                "manager": {"key": "none", "display": "None"},
                "features": {"susfs": False},
                "toolchain": {"name": "android-r596125"},
                "build": {
                    "scope": "image-only",
                    "lto": "thin",
                    "kernel_release": "5.10.240",
                    "extra_kconfig": "bbr",
                    "extra_kconfig_status": "5/5 kept",
                    "custom_patches": ["common/001-tweak.patch"],
                    "audit": {"summary": "Image 38.00 MiB · LTO=thin · TCP=bbr"},
                    "stats": {"summary": "5m 12s · ccache 88.5% hit"},
                },
                "artifacts": [{"name": "marble.zip", "size_bytes": 20 * 1024 * 1024, "sha256": "1" * 64}],
            }
            (art / "std" / "build-manifest.json").write_text(json.dumps(std_manifest), encoding="utf-8")

            pzqqt_manifest = {
                "variant_label": "Bouquet",
                "rom": "AOSP",
                "kernel_repository": "Pzqqt/android_kernel_xiaomi_marble",
                "kernel_ref": "bouquet",
                "short_sha": "deadbeef1234",
                "kernel_changelog": ["deadbee marble: pzqqt change"],
                "kernel_release": "5.10.240-Bouquet",
                "ksu_repo": "tiann/KernelSU",
                "ksu_ref": "main",
                "ksu_commit": "bbbbbbbbbbbb",
                "susfs_included": False,
                "ak3_repo": "Pzqqt/AnyKernel3",
                "ak3_ref": "Bouquet",
                "extra_kconfig": "wireguard",
                "extra_kconfig_status": "1/1 kept",
                "custom_patches": ["bouquet/001-fix.patch"],
                "kernel_audit": {"summary": "Image 39.10 MiB · 14 .ko · LTO=thin"},
                "build_stats": {"summary": "7m 05s · ccache 75.0% hit"},
                "zip_name": "Bouquet.zip",
                "zip_size_bytes": 30 * 1024 * 1024,
                "zip_sha256": "2" * 64,
            }
            (art / "pzqqt" / "pzqqt-manifest.json").write_text(json.dumps(pzqqt_manifest), encoding="utf-8")

            out = tmp / "notes.md"
            proc = subprocess.run(
                [sys.executable, str(SCRIPT), "--artifacts-dir", str(art), "--output", str(out)],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(proc.returncode, 0, proc.stderr)
            md = out.read_text(encoding="utf-8")
            self.assertIn("Extra Kconfig (`bbr`, 5/5 kept)", md)
            self.assertIn("Patches (`common/001-tweak.patch`)", md)
            self.assertIn("Image 38.00 MiB · LTO=thin · TCP=bbr", md)
            self.assertIn("5m 12s · ccache 88.5% hit", md)
            self.assertIn("`wireguard` (1/1 kept)", md)
            self.assertIn("`bouquet/001-fix.patch`", md)
            self.assertIn("Image 39.10 MiB · 14 .ko · LTO=thin", md)
            self.assertIn("7m 05s · ccache 75.0% hit", md)
            self.assertIn("- `abc1234` arm64: test change", md)
            self.assertIn("- `deadbee` marble: pzqqt change", md)

    def test_auto_generates_release_titles_for_aospa_lowercase_roms_and_pzqqt(self) -> None:
        cases = [
            (
                "build-manifest.json",
                {"device": {"key": "marble"}, "source": {"key": "aospa-shadedark", "display": "AOSPA"}, "manager": {"key": "kernelsu"}},
                "marble-AOSPA-kernelsu",
            ),
            (
                "build-manifest.json",
                {"device": {"key": "marble"}, "source": {"key": "lunaris", "display": "Lunaris"}, "manager": {"key": "kernelsu-next"}},
                "marble-lunaris-kernelsu-next",
            ),
            (
                "build-manifest.json",
                {"device": {"key": "marble"}, "source": {"key": "evolutionx", "display": "Evolution X"}, "manager": {"key": "none"}},
                "marble-evolutionx-stock",
            ),
            (
                "build-manifest.json",
                {"device": {"key": "marble"}, "source": {"key": "lineage", "display": "LineageOS"}, "manager": {"key": "kernelsu,kernelsu-next"}},
                "marble-lineage-multi",
            ),
            (
                "build-manifest.json",
                {"device": {"key": "marble"}, "source": {"key": "crdroid", "display": "crDroid"}, "manager": {"key": "kernelsu"}},
                "marble-crdroid-kernelsu",
            ),
            (
                "build-manifest.json",
                {"device": {"key": "marble"}, "source": {"key": "pixelos", "display": "PixelOS"}, "manager": {"key": "kernelsu-next"}},
                "marble-pixelos-kernelsu-next",
            ),
            (
                "pzqqt-manifest.json",
                {"variant_label": "Melt", "kernel_release": "5.10.275-Glow-v5.3-1", "zip_name": "Melt-marble-ci-20261210-82fe665b8ee1.zip"},
                "Melt-marble-v5.3-ci",
            ),
            (
                "pzqqt-manifest.json",
                {"variant_label": "Bouquet", "kernel_release": "5.10.275-Bouquet", "zip_name": "Bouquet-Kernel-ci-20261210-82fe665b8ee1.zip"},
                "Bouquet-marble-ci",
            ),
        ]
        for fname, payload, expected in cases:
            with self.subTest(expected=expected), tempfile.TemporaryDirectory() as tmp_str:
                tmp = Path(tmp_str)
                art = tmp / "artifacts" / "job"
                art.mkdir(parents=True)
                (art / fname).write_text(json.dumps(payload), encoding="utf-8")
                notes_out = tmp / "notes.md"
                title_out = tmp / "title.txt"
                proc = subprocess.run(
                    [
                        sys.executable,
                        str(SCRIPT),
                        "--artifacts-dir",
                        str(tmp / "artifacts"),
                        "--output",
                        str(notes_out),
                        "--title-out",
                        str(title_out),
                        "--fallback-title",
                        "fallback-title",
                    ],
                    capture_output=True,
                    text=True,
                    check=False,
                )
                self.assertEqual(proc.returncode, 0, proc.stderr)
                self.assertEqual(title_out.read_text(encoding="utf-8").strip(), expected)

        # Fallback title when no manifests exist
        with tempfile.TemporaryDirectory() as tmp_str:
            tmp = Path(tmp_str)
            art = tmp / "artifacts"
            art.mkdir()
            title_out = tmp / "title.txt"
            proc = subprocess.run(
                [
                    sys.executable,
                    str(SCRIPT),
                    "--artifacts-dir",
                    str(art),
                    "--output",
                    str(tmp / "notes.md"),
                    "--title-out",
                    str(title_out),
                    "--fallback-title",
                    "marble kernel r99",
                ],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(proc.returncode, 0, proc.stderr)
            self.assertEqual(title_out.read_text(encoding="utf-8").strip(), "marble kernel r99")

        # publish-release action wires --title-out release-title.txt into gh release create
        # and falls back to --target ${GITHUB_REF_NAME:-main} on HTTP 403 integration errors.
        pub_action = (ROOT / ".github" / "actions" / "publish-release" / "action.yml").read_text(encoding="utf-8")
        self.assertIn("--title-out release-title.txt", pub_action)
        self.assertIn('--title "${effective_title}"', pub_action)
        self.assertIn("Resource not accessible by integration|HTTP 403", pub_action)
        self.assertIn('--target "${fallback_target}"', pub_action)

    def test_renders_ksu_tags_and_clean_multi_manager_cell(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_str:
            tmp = Path(tmp_str)
            art = tmp / "artifacts"
            (art / "single").mkdir(parents=True)
            (art / "multi").mkdir(parents=True)
            (art / "pzqqt").mkdir(parents=True)

            (art / "single" / "build-manifest.json").write_text(
                json.dumps(
                    {
                        "device": {"key": "marble", "name1": "marble", "name2": "marblein"},
                        "source": {"display": "AOSPA", "rom": "PA", "repository": "o/r", "requested_revision": "calcite", "commit": "a" * 40},
                        "manager": {
                            "key": "kernelsu",
                            "display": "KernelSU",
                            "tag": "v3.3.2",
                            "commit": "fdd2012b81180000000000000000000000000000",
                            "version": "32767",
                        },
                        "features": {"susfs": False},
                        "toolchain": {"name": "android-r596125"},
                        "build": {"scope": "image-only", "lto": "thin", "kernel_release": "5.10.272-calcite"},
                        "artifacts": [{"name": "marble-aospa-kernelsu.zip", "size_bytes": 22 * 1024 * 1024, "sha256": "1" * 64}],
                    }
                ),
                encoding="utf-8",
            )
            (art / "multi" / "build-manifest.json").write_text(
                json.dumps(
                    {
                        "device": {"key": "marble", "name1": "marble", "name2": "marblein"},
                        "source": {"display": "AOSPA", "rom": "PA", "repository": "o/r", "requested_revision": "calcite", "commit": "a" * 40},
                        "manager": {
                            "key": "kernelsu-next,sukisu-nova",
                            "display": "KernelSU-Next, SukiSU Nova",
                            "tag": "kernelsu-next=v1.0.9,sukisu-nova=v3.2.0,sukisu-nova-susfs=v3.1.0",
                            "commit": "kernelsu-next=6f53fa665f1c0000000000000000000000000000,"
                            "sukisu-nova=1439545f12bf0000000000000000000000000000,"
                            "sukisu-nova-susfs=4bec532dd4470000000000000000000000000000",
                            "version": "kernelsu-next=33764,sukisu-nova=35192,sukisu-nova-susfs=30007",
                        },
                        "features": {"susfs": True, "susfs_branch": "gki-android12-5.10"},
                        "toolchain": {"name": "android-r596125"},
                        "build": {"scope": "image-only", "lto": "thin", "kernel_release": "5.10.272-calcite", "menu_variants": "`kernelsu-next.p`"},
                        "artifacts": [{"name": "marble-aospa-multi.zip", "size_bytes": 45 * 1024 * 1024, "sha256": "2" * 64}],
                    }
                ),
                encoding="utf-8",
            )
            (art / "pzqqt" / "pzqqt-manifest.json").write_text(
                json.dumps(
                    {
                        "variant_label": "Melt",
                        "rom": "HyperOS",
                        "kernel_repository": "Pzqqt/android_kernel_xiaomi_marble",
                        "kernel_ref": "melt",
                        "short_sha": "abc123def456",
                        "kernel_release": "5.10.275-Glow",
                        "ksu_repo": "tiann/KernelSU",
                        "ksu_ref": "main",
                        "ksu_tag": "v3.3.2",
                        "ksu_commit": "bbbbbbbbbbbb",
                        "ksu_version": "32767",
                        "ksu_susfs_tag": "v3.2.0",
                        "ksu_susfs_commit": "019a3c0103a8",
                        "ksu_susfs_version": "32598",
                        "susfs_included": True,
                        "ak3_repo": "Pzqqt/AnyKernel3",
                        "ak3_ref": "Marble-Melt",
                        "zip_name": "Melt-marble.zip",
                        "zip_size_bytes": 40 * 1024 * 1024,
                        "zip_sha256": "3" * 64,
                    }
                ),
                encoding="utf-8",
            )
            out = tmp / "notes.md"
            proc = subprocess.run(
                [sys.executable, str(SCRIPT), "--artifacts-dir", str(art), "--output", str(out)],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(proc.returncode, 0, proc.stderr)
            md = out.read_text(encoding="utf-8")
            self.assertIn(
                "KernelSU (`v3.3.2` · `fdd2012b8118` · ver `32767`) · APK: [KernelSU](https://t.me/KernelSU_group/3234)",
                md,
            )
            self.assertIn(
                "KernelSU-Next (`v1.0.9` · `6f53fa665f1c` · ver `33764`) · APK: [KernelSU-Next](https://t.me/ksunext_ci)<br>"
                "SukiSU Nova (`v3.2.0` · `1439545f12bf` · ver `35192` · +SUSFS `v3.1.0` · `4bec532dd447` · ver `30007`) · APK: [SukiSU Nova](https://t.me/Sukiksu/7114)",
                md,
            )
            self.assertNotIn("kernelsu-next=6f53fa665f1c", md)
            self.assertIn("`tiann/KernelSU@main` (`v3.3.2` · `bbbbbbbbbbbb` · ver `32767`) · +SUSFS pin `v3.2.0` · `019a3c0103a8` · ver `32598`", md)


if __name__ == "__main__":
    unittest.main()
