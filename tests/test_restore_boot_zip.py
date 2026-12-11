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
            # Also verify zero standalone .sha1 marker files were created in /data/adb or backup_dir
            self.assertEqual(list(adb_dir.glob(".kb-last-flashed*.sha1")), [])
            self.assertEqual(list(backup_dir.glob(".last-flashed*.sha1")), [])
            self.assertTrue((backup_dir / "last-flash.log").is_file())
            zips[0].unlink()
            (split_dir / "kernel").write_bytes(our_new_kernel)
            second = run_ak("backup_current_boot")
            self.assertIn("Current kernel is already from this builder; skipping backup.", second.stdout)
            self.assertEqual(list(backup_dir.glob("restore-kernel-*.zip")), [])

            # 3. Even without last-flash.log, builder-identity.txt match skips backup for our kernel
            (backup_dir / "last-flash.log").unlink(missing_ok=True)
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

            # 1. record_flashed_kernel_marker hashes both Image.gz and decompressed raw Image into last-flash.log
            #    (never creating standalone .sha1 files in /data/adb or backup_dir)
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
                        "write_flash_log\n"
                        "backup_current_boot\n"
                    ),
                ],
                capture_output=True,
                text=True,
                check=True,
            )
            self.assertIn("Current kernel is already from this builder; skipping backup.", proc.stdout)
            self.assertEqual(list(adb_dir.glob(".kb-last-flashed*.sha1")), [])
            self.assertEqual(list((backup_base / "marble-kernel-backup").glob(".last-flashed*.sha1")), [])
            log_text = (backup_base / "marble-kernel-backup" / "last-flash.log").read_text(encoding="utf-8")
            sha_lines = [ln for ln in log_text.splitlines() if ln.startswith("flashed_sha1_a")]
            self.assertEqual(len(sha_lines), 2, log_text)
            self.assertTrue(any(ln.startswith("flashed_sha1_a=") for ln in sha_lines))
            self.assertTrue(any(ln.startswith("flashed_sha1_a_dec=") for ln in sha_lines))

            # 2. Removing last-flash.log still detects our kernel via banner even with format string first
            (backup_base / "marble-kernel-backup" / "last-flash.log").unlink(missing_ok=True)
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

    def test_multi_slot_sha1_preserved_and_legacy_adb_markers_cleaned_silently(self) -> None:
        common_text = COMMON_SH.read_text(encoding="utf-8")
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            # No builder-identity.txt (simulates generic KBUILD_BUILD_USER like android-build)
            ak_home, tools_dir, split_dir, _ = _make_ak3_env(tmp, build_identity="")
            backup_base = tmp / "sdcard"
            backup_dir = backup_base / "marble-kernel-backup"
            adb_dir = tmp / "adb"
            backup_dir.mkdir(parents=True)
            adb_dir.mkdir()

            kern_a = b"\x00Linux version 5.10.272-slot-a (android-build@abfarm) #1 SMP\x00" + b"\x11" * 4096
            kern_b = b"\x00Linux version 5.10.272-slot-b (android-build@abfarm) #1 SMP\x00" + b"\x22" * 4096
            import hashlib

            sha_b = hashlib.sha1(kern_b).hexdigest()
            # Plant legacy markers from an older install on slot _b
            legacy_adb = adb_dir / ".kb-last-flashed_b.sha1"
            legacy_sd = backup_dir / ".last-flashed_b.sha1"
            legacy_adb.write_text(sha_b + "\n", encoding="utf-8")
            legacy_sd.write_text(sha_b + "\n", encoding="utf-8")

            def run_slot(slot: str, img: bytes, old_img: bytes, tail: str) -> subprocess.CompletedProcess[str]:
                (ak_home / "Image").write_bytes(img)
                (split_dir / "kernel").write_bytes(old_img)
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
                            f'SLOT="{slot}"\n'
                            f"{common_text}\n"
                            f"{tail}\n"
                        ),
                    ],
                    capture_output=True,
                    text=True,
                    check=True,
                )

            # 1. Upgrading slot _b reads legacy marker first (skips duplicate backup), then silently cleans both legacy files
            up_b = run_slot("_b", kern_b, kern_b, "backup_current_boot\nrecord_flashed_kernel_marker\nwrite_flash_log")
            self.assertIn("Current kernel is already from this builder; skipping backup.", up_b.stdout)
            self.assertFalse(legacy_adb.exists())
            self.assertFalse(legacy_sd.exists())
            self.assertEqual(list(adb_dir.glob(".kb-last-flashed*.sha1")), [])

            # 2. Flashing slot _a afterwards preserves slot _b's SHA-1 inside last-flash.log with zero duplicates
            run_slot("_a", kern_a, kern_a, "record_flashed_kernel_marker\nwrite_flash_log")
            log_lines = (backup_dir / "last-flash.log").read_text(encoding="utf-8").splitlines()
            sha_a_lines = [ln for ln in log_lines if ln.startswith("flashed_sha1_a=")]
            sha_b_lines = [ln for ln in log_lines if ln.startswith("flashed_sha1_b=")]
            self.assertEqual(len(sha_a_lines), 1, log_lines)
            self.assertEqual(len(sha_b_lines), 1, log_lines)

            # 3. Switching back to slot _b still recognizes kern_b via last-flash.log alone (no /data/adb marker, no builder-identity.txt)
            back_b = run_slot("_b", kern_b, kern_b, "backup_current_boot")
            self.assertIn("Current kernel is already from this builder; skipping backup.", back_b.stdout)

    def test_preflash_info_and_backup_dir_auto_cleanup(self) -> None:
        common_text = COMMON_SH.read_text(encoding="utf-8")
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            ak_home, tools_dir, split_dir, _ = _make_ak3_env(tmp)
            backup_base = tmp / "sdcard"
            backup_dir = backup_base / "marble-kernel-backup"
            backup_dir.mkdir(parents=True)
            adb_dir = tmp / "adb"
            adb_dir.mkdir()

            stub_bin = tmp / "bin"
            stub_bin.mkdir()
            getprop = stub_bin / "getprop"
            getprop.write_text(
                '#!/bin/sh\n'
                'case "$1" in\n'
                '  ro.product.device) echo "marble" ;;\n'
                '  ro.build.version.release) echo "15" ;;\n'
                '  ro.build.display.id) echo "aospa_marble-user 15 AP4A" ;;\n'
                'esac\n',
                encoding="utf-8",
            )
            getprop.chmod(0o755)

            stock_k = b"\x00Linux version 5.10.200-stock (android@abfarm)\x00" + b"\x11" * 4096
            our_k = b"\x00Linux version 5.10.272-calcite (tekocheng@build-host)\x00" + b"\x22" * 4096
            (split_dir / "kernel").write_bytes(stock_k)
            (ak_home / "Image").write_bytes(our_k)

            # Seed stale temp files/dirs + 4 timestamped slot _a backups + 1 slot _b backup + legacy boot img + log
            (backup_dir / "restore-kernel-marble_a-20261201-010000.zip").write_bytes(b"oldest-stock")
            (backup_dir / "restore-kernel-marble_a-20261202-010000.zip").write_bytes(b"mid-1")
            (backup_dir / "boot-marble_a-20261203-010000.img").write_bytes(b"mid-2")
            (backup_dir / "restore-kernel-marble_a-20261204-010000.zip").write_bytes(b"newest")
            (backup_dir / "restore-kernel-marble_b-20261202-010000.zip").write_bytes(b"other-slot")
            (backup_dir / "boot-marble_a.img").write_bytes(b"legacy-unmarked")
            (backup_dir / "last-flash.log").write_text("device=marble\n", encoding="utf-8")
            (backup_dir / "restore-kernel-marble_a-stale.zip.tmp").write_bytes(b"stale")
            (backup_dir / "boot-marble_a-stale.img.tmp").write_bytes(b"stale")
            (backup_dir / "last-flash.log.tmp").write_bytes(b"stale")
            work_dir = backup_dir / "restore-kernel-marble_a-stale.zip.work"
            work_dir.mkdir()
            (work_dir / "cd.bin").write_bytes(b"partial")

            def run_sh(cmd: str) -> subprocess.CompletedProcess[str]:
                return subprocess.run(
                    [
                        "sh",
                        "-c",
                        (
                            'ui_print() { echo "$1"; }\n'
                            'abort() { echo "ABORT: $1"; exit 3; }\n'
                            f'PATH="{stub_bin}:$PATH"\n'
                            f'AKHOME="{ak_home}"\n'
                            f'BIN="{tools_dir}"\n'
                            f'SPLITIMG="{split_dir}"\n'
                            f'BACKUP_BASE_DIR="{backup_base}"\n'
                            f'KB_ADB_DIR="{adb_dir}"\n'
                            'BACKUP_MIN_FREE_KB="1"\n'
                            'SLOT="_a"\n'
                            f"{common_text}\n"
                            f"{cmd}\n"
                        ),
                    ],
                    capture_output=True,
                    text=True,
                    check=True,
                )

            # 1. Pre-flash info detects first install + device/Android/ROM + runs backup cleanup
            res1 = run_sh("show_flash_info\nbackup_current_boot")
            self.assertIn("Device: marble | Android 15", res1.stdout)
            self.assertIn("ROM: aospa_marble-user 15 AP4A", res1.stdout)
            self.assertIn("Install mode: first install (stock/other kernel)", res1.stdout)

            # Stale temp artifacts removed
            self.assertFalse((backup_dir / "restore-kernel-marble_a-stale.zip.tmp").exists())
            self.assertFalse((backup_dir / "boot-marble_a-stale.img.tmp").exists())
            self.assertFalse((backup_dir / "last-flash.log.tmp").exists())
            self.assertFalse(work_dir.exists())

            # Oldest stock backup + newest kept; middle 2 pruned; other slot, legacy img, and flash log untouched
            self.assertTrue((backup_dir / "restore-kernel-marble_a-20261201-010000.zip").is_file())
            self.assertFalse((backup_dir / "restore-kernel-marble_a-20261202-010000.zip").exists())
            self.assertFalse((backup_dir / "boot-marble_a-20261203-010000.img").exists())
            self.assertTrue((backup_dir / "restore-kernel-marble_a-20261204-010000.zip").is_file())
            self.assertTrue((backup_dir / "restore-kernel-marble_b-20261202-010000.zip").is_file())
            self.assertTrue((backup_dir / "boot-marble_a.img").is_file())
            self.assertTrue((backup_dir / "last-flash.log").is_file())

            # 2. Pre-flash info detects upgrade when builder kernel is already installed
            (split_dir / "kernel").write_bytes(our_k)
            res2 = run_sh("show_flash_info")
            self.assertIn("Install mode: upgrade (builder kernel detected)", res2.stdout)


if __name__ == "__main__":
    unittest.main()
