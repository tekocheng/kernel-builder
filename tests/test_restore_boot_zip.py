#!/usr/bin/env python3
"""Unit tests for on-device first-install flashable restore ZIP backup in ak3/common.sh."""

from __future__ import annotations

import gzip
import subprocess
import tempfile
import unittest
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
COMMON_SH = ROOT / "ak3" / "common.sh"
RESTORE_TPL = ROOT / "ak3" / "restore-boot.sh"


def _make_ak3_env(root: Path, *, build_identity: str = "tekocheng@build-host") -> tuple[Path, Path, Path, Path]:
    ak_home = root / "ak"
    tools_dir = ak_home / "tools"
    split_dir = ak_home / "split_img"
    restore_dir = ak_home / "extras" / "restore"
    meta_dir = restore_dir / "META-INF" / "com" / "google" / "android"
    for d in (tools_dir, split_dir, meta_dir):
        d.mkdir(parents=True, exist_ok=True)

    (ak_home / "anykernel.sh").write_text("device.name1=marble\ndevice.name2=marblein\n", encoding="utf-8")
    (meta_dir / "update-binary").write_text("#!/sbin/sh\necho ak3\n", encoding="utf-8")
    (meta_dir / "updater-script").write_text("#Dummy\n", encoding="utf-8")
    (tools_dir / "ak3-core.sh").write_text("# core\n", encoding="utf-8")
    (tools_dir / "busybox").write_bytes(b"ELF-busybox-stub")
    (tools_dir / "magiskboot").write_bytes(b"ELF-magiskboot-stub")

    rendered_restore = (
        RESTORE_TPL.read_text(encoding="utf-8")
        .replace("__KERNEL_STRING__", "Restore Original Kernel (marble)")
        .replace("__DEVICE_NAME_1__", "marble")
        .replace("__DEVICE_NAME_2__", "marblein")
    )
    (restore_dir / "anykernel.sh").write_text(rendered_restore, encoding="utf-8")
    if build_identity:
        (restore_dir / "builder-identity.txt").write_text(build_identity + "\n", encoding="utf-8")
    return ak_home, tools_dir, split_dir, restore_dir


class OnDeviceRestoreZipBackupTests(unittest.TestCase):
    def test_first_install_builds_valid_flashable_zip_and_skips_when_our_kernel_or_existing(self) -> None:
        common_text = COMMON_SH.read_text(encoding="utf-8")
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            ak_home, tools_dir, split_dir, _ = _make_ak3_env(tmp)
            backup_base = tmp / "sdcard"
            adb_dir = tmp / "adb"
            backup_base.mkdir()
            adb_dir.mkdir()

            stock_kernel = b"\x00\x01Linux version 5.10.200-stock (android-build@abfarm) #1 SMP\x00" + b"\x5a" * 8192
            our_new_kernel = b"\x00\x01Linux version 5.10.272-calcite (tekocheng@build-host) #1 SMP\x00" + b"\xa5" * 8192
            (split_dir / "kernel").write_bytes(stock_kernel)
            (ak_home / "Image").write_bytes(our_new_kernel)

            def run_ak(cmd_tail: str) -> subprocess.CompletedProcess[str]:
                return subprocess.run(
                    [
                        "sh",
                        "-c",
                        (
                            'ui_print() { echo "$1"; }\n'
                            f'AKHOME="{ak_home}"\n'
                            f'BIN="{tools_dir}"\n'
                            f'SPLITIMG="{split_dir}"\n'
                            f'BACKUP_BASE_DIR="{backup_base}"\n'
                            f'KB_ADB_DIR="{adb_dir}"\n'
                            'BACKUP_MIN_FREE_KB="1"\n'
                            'SLOT="_a"\n'
                            f"{common_text}\n"
                            f"{cmd_tail}\n"
                        ),
                    ],
                    capture_output=True,
                    text=True,
                    check=True,
                )

            # 1. First install over stock kernel creates a self-contained flashable restore .zip
            first = run_ak("backup_current_boot\nrecord_flashed_kernel_marker")
            self.assertIn("First install detected: creating flashable restore ZIP", first.stdout)
            self.assertIn("Restore ZIP saved:", first.stdout)
            backup_dir = backup_base / "marble-kernel-backup"
            zips = list(backup_dir.glob("restore-kernel-marble_a-*.zip"))
            self.assertEqual(len(zips), 1, first.stdout)
            self.assertEqual(list(backup_dir.glob("*.tmp")), [])
            self.assertEqual(list(backup_dir.glob("*.work")), [])

            with zipfile.ZipFile(zips[0], "r") as zf:
                self.assertIsNone(zf.testzip())
                names = set(zf.namelist())
                self.assertEqual(
                    names,
                    {
                        "META-INF/com/google/android/update-binary",
                        "META-INF/com/google/android/updater-script",
                        "anykernel.sh",
                        "tools/ak3-core.sh",
                        "tools/busybox",
                        "tools/magiskboot",
                        "Image",
                    },
                )
                self.assertEqual(zf.read("Image"), stock_kernel)
                self.assertEqual((zf.getinfo("META-INF/com/google/android/update-binary").external_attr >> 16) & 0o777, 0o755)
                self.assertEqual((zf.getinfo("anykernel.sh").external_attr >> 16) & 0o777, 0o755)
                ak_inside = zf.read("anykernel.sh").decode("utf-8")
                self.assertIn("device.name1=marble", ak_inside)
                self.assertIn("flash_boot;", ak_inside)

            # 2. Updating while already running our flashed kernel skips backup EVEN if backup ZIP was moved off /sdcard
            zips[0].unlink()
            (split_dir / "kernel").write_bytes(our_new_kernel)
            second = run_ak("backup_current_boot")
            self.assertIn("Current kernel is already from this builder; skipping backup.", second.stdout)
            self.assertEqual(list(backup_dir.glob("restore-kernel-*.zip")), [])

            # 3. Even without SHA-1 markers, builder-identity.txt match skips backup for our kernel
            for marker in (backup_dir / ".last-flashed_a.sha1", adb_dir / ".kb-last-flashed_a.sha1"):
                if marker.exists():
                    marker.unlink()
            third = run_ak("backup_current_boot")
            self.assertIn("Current kernel is already from this builder; skipping backup.", third.stdout)
            self.assertEqual(list(backup_dir.glob("restore-kernel-*.zip")), [])

            # 4. Flashing over a gzip-compressed foreign kernel packs it as Image.gz
            gz_stock = gzip.compress(stock_kernel)
            (split_dir / "kernel").write_bytes(gz_stock)
            fourth = run_ak("backup_current_boot")
            self.assertIn("Restore ZIP saved:", fourth.stdout)
            gz_zips = list(backup_dir.glob("restore-kernel-marble_a-*.zip"))
            self.assertEqual(len(gz_zips), 1)
            with zipfile.ZipFile(gz_zips[0], "r") as zf:
                self.assertIsNone(zf.testzip())
                self.assertIn("Image.gz", zf.namelist())
                self.assertEqual(zf.read("Image.gz"), gz_stock)

            # 5. Re-flashing over another stock kernel while a restore ZIP already exists skips duplicating
            fifth = run_ak("backup_current_boot")
            self.assertIn("Existing restore backup found, skipping backup:", fifth.stdout)
            self.assertEqual(len(list(backup_dir.glob("restore-kernel-marble_a-*.zip"))), 1)

    def test_banner_skips_rodata_format_string_and_image_gz_marker_matches_unpacked_kernel(self) -> None:
        common_text = COMMON_SH.read_text(encoding="utf-8")
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            ak_home, tools_dir, split_dir, _ = _make_ak3_env(tmp, build_identity="tekocheng@build-host")
            backup_base = tmp / "sdcard"
            adb_dir = tmp / "adb"
            backup_base.mkdir()
            adb_dir.mkdir()

            # Simulate real Linux kernel .rodata containing format string BEFORE actual linux_banner
            raw_our = (
                b"\x00\x01Linux version %s (%s)\x00"
                b"\x00Linux version 6.6.144-android15 (tekocheng@build-host) #1 SMP\x00"
                + b"\x42" * 4096
            )
            (ak_home / "Image.gz").write_bytes(gzip.compress(raw_our))
            (split_dir / "kernel").write_bytes(raw_our)

            # 1. record_flashed_kernel_marker hashes both Image.gz and decompressed raw Image
            proc = subprocess.run(
                [
                    "sh",
                    "-c",
                    (
                        'ui_print() { echo "$1"; }\n'
                        f'AKHOME="{ak_home}"\n'
                        f'BIN="{tools_dir}"\n'
                        f'SPLITIMG="{split_dir}"\n'
                        f'BACKUP_BASE_DIR="{backup_base}"\n'
                        f'KB_ADB_DIR="{adb_dir}"\n'
                        'SLOT="_a"\n'
                        f"{common_text}\n"
                        "record_flashed_kernel_marker\n"
                        "backup_current_boot\n"
                    ),
                ],
                capture_output=True,
                text=True,
                check=True,
            )
            self.assertIn("Current kernel is already from this builder; skipping backup.", proc.stdout)
            marker_lines = (backup_base / "marble-kernel-backup" / ".last-flashed_a.sha1").read_text().splitlines()
            self.assertEqual(len(marker_lines), 2)

            # 2. Removing markers still detects our kernel via banner even with format string first
            for mf in (backup_base / "marble-kernel-backup" / ".last-flashed_a.sha1", adb_dir / ".kb-last-flashed_a.sha1"):
                mf.unlink(missing_ok=True)
            proc2 = subprocess.run(
                [
                    "sh",
                    "-c",
                    (
                        'ui_print() { echo "$1"; }\n'
                        f'AKHOME="{ak_home}"\n'
                        f'BIN="{tools_dir}"\n'
                        f'SPLITIMG="{split_dir}"\n'
                        f'BACKUP_BASE_DIR="{backup_base}"\n'
                        f'KB_ADB_DIR="{adb_dir}"\n'
                        'SLOT="_a"\n'
                        f"{common_text}\n"
                        "backup_current_boot\n"
                    ),
                ],
                capture_output=True,
                text=True,
                check=True,
            )
            self.assertIn("Current kernel is already from this builder; skipping backup.", proc2.stdout)

            # 3. Missing magiskboot causes _ak3_build_restore_zip to fail cleanly without committing corrupt ZIP
            (tools_dir / "magiskboot").unlink()
            bad_zip = backup_base / "bad.zip"
            proc3 = subprocess.run(
                [
                    "sh",
                    "-c",
                    (
                        f'AKHOME="{ak_home}"\n'
                        f'BIN="{tools_dir}"\n'
                        f"{common_text}\n"
                        f'_ak3_build_restore_zip "{split_dir}/kernel" "{bad_zip}"\n'
                    ),
                ],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertNotEqual(proc3.returncode, 0)
            self.assertFalse(bad_zip.exists())


if __name__ == "__main__":
    unittest.main()
