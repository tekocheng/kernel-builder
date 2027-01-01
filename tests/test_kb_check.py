#!/usr/bin/env python3
"""Unit tests for on-device kernel health check script (ak3/extras/kb-check.sh)."""

from __future__ import annotations

import gzip
import os
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from scripts import render_ak3, verify_ak3_zip

ROOT = Path(__file__).resolve().parent.parent
KB_CHECK = ROOT / "ak3" / "extras" / "kb-check.sh"
PLAIN_TPL = ROOT / "ak3" / "anykernel.sh"


class KbCheckTests(unittest.TestCase):
    def setUp(self) -> None:
        self.dir = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.dir, True)

    def test_script_syntax_header_and_zero_emojis(self) -> None:
        self.assertTrue(KB_CHECK.is_file())
        text = KB_CHECK.read_text(encoding="utf-8")
        self.assertTrue(text.startswith("#!/system/bin/sh\n"))
        self.assertIn("# managed-by: kernel-builder-check", text)
        emoji_re = re.compile(r"[\U0001F000-\U0001FAFF\u2139\u2300-\u23FF\u2600-\u27BF\u2B00-\u2BFF\uFE0F]")
        self.assertIsNone(emoji_re.search(text), "kb-check.sh must contain zero emojis")
        subprocess.run(["sh", "-n", str(KB_CHECK)], check=True)

    def test_healthy_mocked_device_report(self) -> None:
        cfg_gz = self.dir / "config.gz"
        cfg_gz.write_bytes(
            gzip.compress(
                b"CONFIG_KSU=y\n"
                b"CONFIG_KSU_SUSFS=y\n"
                b"# CONFIG_NOMOUNT is not set\n"
                b"CONFIG_NTSYNC=y\n"
                b"CONFIG_LRU_GEN=y\n"
            )
        )
        ntsync_dev = self.dir / "ntsync"
        ntsync_dev.write_bytes(b"")
        ntsync_dev.chmod(0o666)
        proc_misc = self.dir / "misc"
        proc_misc.write_text("127 ntsync\n", encoding="utf-8")
        proc_mods = self.dir / "modules"
        proc_mods.write_text("kernelsu 12345 0 - Live 0x0\nnomount 4567 0 - Live 0x0\n", encoding="utf-8")

        lru_dir = self.dir / "lru_gen"
        lru_dir.mkdir()
        (lru_dir / "enabled").write_text("0x0003\n", encoding="utf-8")
        (lru_dir / "min_ttl_ms").write_text("1000\n", encoding="utf-8")

        tcp_cc = self.dir / "tcp_cc"
        tcp_cc.write_text("bbr\n", encoding="utf-8")
        tcp_avail = self.dir / "tcp_avail"
        tcp_avail.write_text("cubic bbr\n", encoding="utf-8")

        zram_dir = self.dir / "zram0"
        zram_dir.mkdir()
        (zram_dir / "comp_algorithm").write_text("lzo lz4 [zstd]\n", encoding="utf-8")
        (zram_dir / "disksize").write_text(str(4096 * 1024 * 1024) + "\n", encoding="utf-8")

        adb_dir = self.dir / "adb"
        (adb_dir / "service.d").mkdir(parents=True)
        ksud = adb_dir / "ksud"
        ksud.write_text("#!/bin/sh\necho 'ksud 32400'\n", encoding="utf-8")
        ksud.chmod(0o755)
        (adb_dir / "service.d" / "ntsync.sh").write_text("#!/system/bin/sh\n", encoding="utf-8")

        dmesg_file = self.dir / "dmesg.txt"
        dmesg_file.write_text("[ 1.000] Booting Linux on physical CPU 0x0\n", encoding="utf-8")

        bdir = self.dir / "marble-kernel-backup"
        bdir.mkdir()
        (bdir / "restore-kernel-marble_a-20261212-010000.zip").write_bytes(b"PK")
        (bdir / "last-flash.log").write_text(
            "device=marble\nslot=_a\nflashed_kernel=5.10.272-calcite\nflashed_sha1_a=deadbeef\n",
            encoding="utf-8",
        )

        env = dict(os.environ)
        env.update(
            {
                "KB_UNAME_TEXT": "Linux localhost 5.10.272-calcite #1 SMP PREEMPT aarch64",
                "KB_PROC_CONFIG": str(cfg_gz),
                "KB_DEV_NTSYNC": str(ntsync_dev),
                "KB_PROC_MISC": str(proc_misc),
                "KB_PROC_MODULES": str(proc_mods),
                "KB_SYS_LRU_DIR": str(lru_dir),
                "KB_PROC_TCP_CC": str(tcp_cc),
                "KB_PROC_TCP_AVAIL": str(tcp_avail),
                "KB_SYS_ZRAM_DIR": str(zram_dir),
                "KB_ADB_DIR": str(adb_dir),
                "KB_DMESG_FILE": str(dmesg_file),
                "KB_BACKUP_DIR": str(bdir),
            }
        )
        res = subprocess.run(["sh", str(KB_CHECK)], capture_output=True, text=True, env=env)
        self.assertEqual(res.returncode, 0, res.stderr)
        out = res.stdout
        self.assertIn("uname: Linux localhost 5.10.272-calcite", out)
        self.assertIn("ksud: ksud 32400", out)
        self.assertIn("config: KSU=y | SUSFS=y | NOMOUNT=n", out)
        self.assertIn("lkm loaded: kernelsu nomount", out)
        self.assertIn("service.d scripts: ntsync.sh", out)
        self.assertIn("device: OK (", out)
        self.assertIn("misc: 127 ntsync", out)
        self.assertIn("CONFIG_NTSYNC: y", out)
        self.assertIn("mglru: enabled=0x0003 | min_ttl_ms=1000 | CONFIG_LRU_GEN=y", out)
        self.assertIn("tcp_cong: bbr (available: cubic bbr)", out)
        self.assertIn("zram: lzo lz4 [zstd] | disksize=4096 MiB", out)
        self.assertIn("none detected", out)
        self.assertIn("1 restore file(s)", out)
        self.assertIn("flashed_kernel=5.10.272-calcite", out)
        self.assertNotIn("flashed_sha1_a=deadbeef", out)

    def test_restricted_ntsync_and_kmi_dmesg_error_detection(self) -> None:
        ntsync_dev = self.dir / "ntsync_0600"
        ntsync_dev.write_bytes(b"")
        ntsync_dev.chmod(0o600)
        dmesg_err = self.dir / "dmesg_err.txt"
        dmesg_err.write_text(
            "[ 4.12] foo: disagrees about version of symbol module_layout\n"
            "[ 4.15] bar: Unknown symbol ksu_handle (err -2)\n",
            encoding="utf-8",
        )
        env = dict(os.environ)
        env.update(
            {
                "KB_UNAME_TEXT": "Linux localhost 5.10.272-test",
                "KB_PROC_CONFIG": str(self.dir / "missing.gz"),
                "KB_DEV_NTSYNC": str(ntsync_dev),
                "KB_PROC_MISC": str(self.dir / "missing_misc"),
                "KB_PROC_MODULES": str(self.dir / "missing_mods"),
                "KB_SYS_LRU_DIR": str(self.dir / "missing_lru"),
                "KB_PROC_TCP_CC": str(self.dir / "missing_cc"),
                "KB_SYS_ZRAM_DIR": str(self.dir / "missing_zram"),
                "KB_ADB_DIR": str(self.dir / "missing_adb"),
                "KB_DMESG_FILE": str(dmesg_err),
                "KB_BACKUP_DIR": str(self.dir / "missing_backup"),
            }
        )
        res = subprocess.run(["sh", str(KB_CHECK)], capture_output=True, text=True, env=env)
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertIn("device: WARN (restricted perms:", res.stdout)
        self.assertIn("disagrees about version of symbol module_layout", res.stdout)
        self.assertIn("Unknown symbol ksu_handle", res.stdout)
        self.assertIn("backup_dir: not found", res.stdout)

    def test_write_flash_log_installs_kb_check_script(self) -> None:
        rendered = render_ak3.render_template(
            PLAIN_TPL,
            {"__KERNEL_STRING__": "test", "__DEVICE_NAME_1__": "marble", "__DEVICE_NAME_2__": "marblein"},
        )
        log_m = re.search(r"(?ms)^write_flash_log\(\) \{.*?^\}", rendered)
        self.assertIsNotNone(log_m)
        ak_home = self.dir / "ak"
        (ak_home / "extras").mkdir(parents=True)
        (ak_home / "anykernel.sh").write_text("device.name1=marble\nkernel.string=test\n", encoding="utf-8")
        shutil.copy2(KB_CHECK, ak_home / "extras" / "kb-check.sh")
        backup_base = self.dir / "sdcard"
        backup_base.mkdir()

        adb_dir = self.dir / "adb"
        adb_dir.mkdir()
        legacy_adb = adb_dir / "kb-check.sh"
        legacy_adb.write_text("#!/system/bin/sh\n# managed-by: kernel-builder-check\n", encoding="utf-8")
        script = (
            'ui_print() { echo "$1"; }\n'
            f'AKHOME="{ak_home}"\n'
            f'BACKUP_BASE_DIR="{backup_base}"\n'
            f'AK3_ADB_DIR="{adb_dir}"\n'
            'SLOT="_a"\n'
            f"{log_m.group(0)}\n"
            "write_flash_log\n"
        )
        proc = subprocess.run(["sh", "-c", script], capture_output=True, text=True, check=True)
        installed = backup_base / "marble-kernel-backup" / "kb-check.sh"
        self.assertTrue(installed.is_file())
        self.assertFalse(legacy_adb.exists(), "Legacy managed /data/adb/kb-check.sh must be cleaned up")
        self.assertIn("# managed-by: kernel-builder-check", installed.read_text(encoding="utf-8"))
        self.assertIn(f"Health check: su -c 'sh {installed}'", proc.stdout)

        # Unmanaged custom script in /data/adb/kb-check.sh must not be deleted
        legacy_adb.write_text("#!/system/bin/sh\necho custom\n", encoding="utf-8")
        subprocess.run(["sh", "-c", script], capture_output=True, text=True, check=True)
        self.assertTrue(legacy_adb.is_file())

    def test_verify_ak3_zip_validates_kb_check_header(self) -> None:
        import zipfile

        img = bytes((i * 73 + 19) & 0xFF for i in range(8192))
        img = img[:0x38] + b"ARMd" + img[0x3C:]
        zpath = self.dir / "bad_check.zip"
        with zipfile.ZipFile(zpath, "w") as zf:
            zf.writestr("META-INF/com/google/android/update-binary", "#!/sbin/sh\n")
            zf.writestr("META-INF/com/google/android/updater-script", "#MAGISK\n")
            zf.writestr("tools/ak3-core.sh", "# core\n")
            zf.writestr("anykernel.sh", "kernel.string=test\ndevice.name1=marble\n")
            zf.writestr("Image", img)
            zf.writestr("extras/kb-check.sh", "#!/system/bin/sh\necho bad\n")
        errs = verify_ak3_zip.verify_zip(zpath, kind="plain", expect_restore=False)
        self.assertTrue(any("extras/kb-check.sh" in e for e in errs), errs)

        zpath_ok = self.dir / "ok_check.zip"
        with zipfile.ZipFile(zpath_ok, "w") as zf:
            zf.writestr("META-INF/com/google/android/update-binary", "#!/sbin/sh\n")
            zf.writestr("META-INF/com/google/android/updater-script", "#MAGISK\n")
            zf.writestr("tools/ak3-core.sh", "# core\n")
            zf.writestr("tools/busybox", b"ELF-busybox")
            zf.writestr("tools/magiskboot", b"ELF-magiskboot")
            zf.writestr("anykernel.sh", "kernel.string=test\ndevice.name1=marble\nBLOCK=boot;\n")
            zf.writestr("Image", img)
            zf.writestr("extras/kb-check.sh", KB_CHECK.read_text(encoding="utf-8"))
        self.assertEqual(verify_ak3_zip.verify_zip(zpath_ok, kind="plain", expect_restore=False), [])

    def test_doctor_mode_fixes_perms_cleans_orphan_ntsync_and_legacy_markers(self) -> None:
        adb_dir = self.dir / "adb"
        svc_dir = adb_dir / "service.d"
        svc_dir.mkdir(parents=True)
        tweaks_sh = svc_dir / "kb-tweaks.sh"
        tweaks_sh.write_text("#!/system/bin/sh\n# managed-by: kernel-builder-tweaks\n", encoding="utf-8")
        tweaks_sh.chmod(0o644)
        orphan_nt = svc_dir / "ntsync.sh"
        orphan_nt.write_text("#!/system/bin/sh\n# managed-by: kernel-builder-ntsync\nchmod 0666 /dev/ntsync\n", encoding="utf-8")
        orphan_nt.chmod(0o644)
        legacy_marker = adb_dir / ".kb-last-flashed_a.sha1"
        legacy_marker.write_text("deadbeef\n", encoding="utf-8")

        cfg_gz = self.dir / "config_no_nt.gz"
        cfg_gz.write_bytes(gzip.compress(b"# CONFIG_NTSYNC is not set\n"))

        env = dict(os.environ)
        env.update(
            {
                "KB_UNAME_TEXT": "Linux localhost 5.10.272-test",
                "KB_PROC_CONFIG": str(cfg_gz),
                "KB_DEV_NTSYNC": str(self.dir / "missing_ntsync"),
                "KB_PROC_MISC": str(self.dir / "missing_misc"),
                "KB_PROC_MODULES": str(self.dir / "missing_mods"),
                "KB_SYS_LRU_DIR": str(self.dir / "missing_lru"),
                "KB_PROC_TCP_CC": str(self.dir / "missing_cc"),
                "KB_SYS_ZRAM_DIR": str(self.dir / "missing_zram"),
                "KB_ADB_DIR": str(adb_dir),
                "KB_DMESG_FILE": str(self.dir / "missing_dmesg"),
                "KB_BACKUP_DIR": str(self.dir / "missing_backup"),
            }
        )

        # Default mode must stay strictly read-only.
        ro = subprocess.run(["sh", str(KB_CHECK)], capture_output=True, text=True, env=env, check=True)
        self.assertNotIn("DOCTOR", ro.stdout)
        self.assertTrue(orphan_nt.exists())
        self.assertTrue(legacy_marker.exists())
        self.assertEqual(tweaks_sh.stat().st_mode & 0o777, 0o644)

        # --doctor mode fixes perms, removes orphan ntsync.sh and legacy marker.
        doc = subprocess.run(["sh", str(KB_CHECK), "--doctor"], capture_output=True, text=True, env=env, check=True)
        self.assertIn("=== DOCTOR (SAFE AUTO-FIX) ===", doc.stdout)
        self.assertIn("FIXED: chmod 0755", doc.stdout)
        self.assertIn("FIXED: removed orphaned", doc.stdout)
        self.assertIn("FIXED: removed legacy marker", doc.stdout)
        self.assertEqual(tweaks_sh.stat().st_mode & 0o777, 0o755)
        self.assertFalse(orphan_nt.exists())
        self.assertFalse(legacy_marker.exists())

    def test_doctor_mode_fixes_restricted_ntsync_device_perms(self) -> None:
        ntsync_dev = self.dir / "ntsync_0600"
        ntsync_dev.write_bytes(b"")
        ntsync_dev.chmod(0o600)
        cfg_gz = self.dir / "config_nt.gz"
        cfg_gz.write_bytes(gzip.compress(b"CONFIG_NTSYNC=y\n"))
        env = dict(os.environ)
        env.update(
            {
                "KB_UNAME_TEXT": "Linux localhost 5.10.272-test",
                "KB_PROC_CONFIG": str(cfg_gz),
                "KB_DEV_NTSYNC": str(ntsync_dev),
                "KB_PROC_MISC": str(self.dir / "missing_misc"),
                "KB_PROC_MODULES": str(self.dir / "missing_mods"),
                "KB_SYS_LRU_DIR": str(self.dir / "missing_lru"),
                "KB_PROC_TCP_CC": str(self.dir / "missing_cc"),
                "KB_SYS_ZRAM_DIR": str(self.dir / "missing_zram"),
                "KB_ADB_DIR": str(self.dir / "missing_adb"),
                "KB_DMESG_FILE": str(self.dir / "missing_dmesg"),
                "KB_BACKUP_DIR": str(self.dir / "missing_backup"),
            }
        )
        doc = subprocess.run(["sh", str(KB_CHECK), "--doctor"], capture_output=True, text=True, env=env, check=True)
        self.assertIn("FIXED: chmod 0666", doc.stdout)
        self.assertEqual(ntsync_dev.stat().st_mode & 0o777, 0o666)

    def test_brief_mode_healthy_and_read_only(self) -> None:
        cfg_gz = self.dir / "config_brief.gz"
        cfg_gz.write_bytes(
            gzip.compress(
                b"CONFIG_KSU=y\n"
                b"CONFIG_KSU_SUSFS=y\n"
                b"# CONFIG_NOMOUNT is not set\n"
                b"CONFIG_NTSYNC=y\n"
                b"CONFIG_LRU_GEN=y\n"
            )
        )
        ntsync_dev = self.dir / "ntsync_ok"
        ntsync_dev.write_bytes(b"")
        ntsync_dev.chmod(0o666)
        proc_mods = self.dir / "mods_ok"
        proc_mods.write_text("kernelsu 123 0 - Live 0x0\nnomount 456 0 - Live 0x0\n", encoding="utf-8")
        dmesg_ok = self.dir / "dmesg_ok.txt"
        dmesg_ok.write_text("[ 0.01] Linux booted cleanly\n", encoding="utf-8")
        adb_dir = self.dir / "adb_brief"
        (adb_dir / "service.d").mkdir(parents=True)
        orphan_nt = adb_dir / "service.d" / "ntsync.sh"
        orphan_nt.write_text("#!/system/bin/sh\n# managed-by: kernel-builder-ntsync\n", encoding="utf-8")
        orphan_nt.chmod(0o644)

        env = dict(os.environ)
        env.update(
            {
                "KB_UNAME_TEXT": "Linux localhost 5.10.272-calcite #1 SMP PREEMPT aarch64",
                "KB_DEVICE_TEXT": "marble",
                "KB_SLOT_TEXT": "_a",
                "KB_ANDROID_TEXT": "15",
                "KB_SELINUX_MODE": "Enforcing",
                "KB_PROC_CONFIG": str(cfg_gz),
                "KB_DEV_NTSYNC": str(ntsync_dev),
                "KB_PROC_MODULES": str(proc_mods),
                "KB_DMESG_FILE": str(dmesg_ok),
                "KB_ADB_DIR": str(adb_dir),
            }
        )
        res = subprocess.run(["sh", str(KB_CHECK), "--brief"], capture_output=True, text=True, env=env, check=True)
        lines = res.stdout.strip().splitlines()
        self.assertEqual(len(lines), 5, res.stdout)
        self.assertEqual(lines[0], "kb-check brief")
        self.assertEqual(lines[1], "device: marble (_a) | android: 15 | selinux: Enforcing")
        self.assertEqual(lines[2], "kernel: 5.10.272-calcite")
        self.assertEqual(lines[3], "features: KSU=y SUSFS=y NOMOUNT=n NTSYNC=OK MGLRU=y")
        self.assertEqual(lines[4], "dmesg_kmi: ok | lkm: kernelsu nomount")
        # Read-only guarantee: file permissions remain untouched in --brief mode.
        self.assertEqual(orphan_nt.stat().st_mode & 0o777, 0o644)

    def test_brief_mode_degraded_and_combined_doctor(self) -> None:
        ntsync_dev = self.dir / "ntsync_bad"
        ntsync_dev.write_bytes(b"")
        ntsync_dev.chmod(0o600)
        dmesg_err = self.dir / "dmesg_bad.txt"
        dmesg_err.write_text("[ 3.1] foo: disagrees about version of symbol module_layout\n", encoding="utf-8")
        adb_dir = self.dir / "adb_comb"
        (adb_dir / "service.d").mkdir(parents=True)
        tweaks_sh = adb_dir / "service.d" / "kb-tweaks.sh"
        tweaks_sh.write_text("#!/system/bin/sh\n# managed-by: kernel-builder-tweaks\n", encoding="utf-8")
        tweaks_sh.chmod(0o644)

        env = dict(os.environ)
        env.update(
            {
                "KB_UNAME_TEXT": "6.6.90-android15",
                "KB_DEVICE_TEXT": "marble",
                "KB_SLOT_TEXT": "_b",
                "KB_ANDROID_TEXT": "17",
                "KB_SELINUX_MODE": "Permissive",
                "KB_PROC_CONFIG": str(self.dir / "missing_cfg.gz"),
                "KB_DEV_NTSYNC": str(ntsync_dev),
                "KB_PROC_MODULES": str(self.dir / "missing_mods"),
                "KB_DMESG_FILE": str(dmesg_err),
                "KB_ADB_DIR": str(adb_dir),
            }
        )
        res = subprocess.run(["sh", str(KB_CHECK), "--brief", "--doctor"], capture_output=True, text=True, env=env, check=True)
        out = res.stdout
        self.assertIn("kb-check brief", out)
        self.assertIn("kernel: 6.6.90-android15", out)
        self.assertIn("features: KSU=n/a SUSFS=n/a NOMOUNT=n/a NTSYNC=WARN MGLRU=n/a", out)
        self.assertIn("dmesg_kmi: ERROR | lkm: n/a", out)
        self.assertIn("=== DOCTOR (SAFE AUTO-FIX) ===", out)
        self.assertIn("FIXED: chmod 0755", out)
        self.assertEqual(tweaks_sh.stat().st_mode & 0o777, 0o755)
        self.assertEqual(ntsync_dev.stat().st_mode & 0o777, 0o666)


if __name__ == "__main__":
    unittest.main()
