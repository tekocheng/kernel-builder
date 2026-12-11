#!/usr/bin/env python3
"""Unit tests for the flashable boot-backup restore ZIP (ak3/restore-boot.sh & scripts/build_restore_zip.py)."""

from __future__ import annotations

import hashlib
import json
import re
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
import build_restore_zip as brz  # noqa: E402
import generate_release_notes as grn  # noqa: E402


def _make_donor_zip(path: Path) -> None:
    with zipfile.ZipFile(path, "w") as zf:
        zf.writestr("META-INF/com/google/android/update-binary", "#!/sbin/sh\n")
        zf.writestr("META-INF/com/google/android/updater-script", "#Dummy\n")
        zf.writestr("tools/ak3-core.sh", "# core\n")
        zf.writestr("tools/busybox", b"ELF-busybox")
        zf.writestr("tools/hpatchz", b"should-not-copy")
        zf.writestr("Image", b"kernel-image-should-not-copy")
        zf.writestr("anykernel.sh", "# old\n")


def _extract_restore_function(script_text: str) -> str:
    m = re.search(r"(?ms)^restore_boot_backup\(\) \{.*?^\}", script_text)
    if not m:
        raise AssertionError("restore_boot_backup() not found in rendered script")
    return m.group(0)


class RestoreBootZipTests(unittest.TestCase):
    def test_build_restore_zip_reuses_donor_scaffold_and_renders_device_names(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            artifacts = tmp / "artifacts" / "job1"
            artifacts.mkdir(parents=True)
            _make_donor_zip(artifacts / "marble-aospa-kernelsu-20261211.zip")
            (artifacts / "build-manifest.json").write_text(
                json.dumps({"device": {"key": "marble"}}),
                encoding="utf-8",
            )
            out_dir = tmp / "restore-out"
            zip_path = brz.build_restore_zip(tmp / "artifacts", out_dir, allow_clone_fallback=False)
            self.assertEqual(zip_path.name, "restore-boot-marble.zip")
            self.assertTrue(zip_path.is_file())

            sha_file = out_dir / "restore-boot-marble.zip.sha256"
            self.assertTrue(sha_file.is_file())
            expected_sha = hashlib.sha256(zip_path.read_bytes()).hexdigest()
            self.assertEqual(sha_file.read_text(encoding="utf-8").strip(), f"{expected_sha}  restore-boot-marble.zip")

            with zipfile.ZipFile(zip_path, "r") as zf:
                names = set(zf.namelist())
                self.assertIn("META-INF/com/google/android/update-binary", names)
                self.assertIn("tools/ak3-core.sh", names)
                self.assertIn("tools/busybox", names)
                self.assertIn("anykernel.sh", names)
                self.assertNotIn("Image", names)
                self.assertNotIn("tools/hpatchz", names)
                ak_text = zf.read("anykernel.sh").decode("utf-8")
                self.assertIn("device.name1=marble", ak_text)
                self.assertIn("device.name2=marblein", ak_text)
                self.assertNotIn("__DEVICE_NAME_1__", ak_text)

            # Verify release notes document the restore ZIP cleanly
            notes = grn.generate_release_notes(tmp / "artifacts", restore_zip=zip_path)
            self.assertIn("### Recovery / Restore Backup", notes)
            self.assertIn("restore-boot-marble.zip", notes)
            self.assertIn(expected_sha, notes)

    def test_restore_script_validates_backup_restores_boot_and_cleans_service_scripts(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            ak_home = tmp / "ak"
            ak_home.mkdir()
            rendered = brz._render_restore_script(ROOT / "ak3" / "restore-boot.sh", "marble", "marble", "marblein")
            (ak_home / "anykernel.sh").write_text(rendered, encoding="utf-8")
            fn_src = _extract_restore_function(rendered)

            backup_base = tmp / "sdcard"
            backup_dir = backup_base / "marble-kernel-backup"
            backup_dir.mkdir(parents=True)
            target_blk = tmp / "fake_boot_a.img"
            target_blk.write_bytes(b"CURRENT!" + b"\x00" * 4088)
            service_dir = tmp / "adb" / "service.d"
            service_dir.mkdir(parents=True)
            (service_dir / "ntsync.sh").write_text("#!/system/bin/sh\n", encoding="utf-8")
            (service_dir / "kb-tweaks.sh").write_text("#!/system/bin/sh\n", encoding="utf-8")

            def run_restore() -> subprocess.CompletedProcess[str]:
                return subprocess.run(
                    [
                        "sh",
                        "-c",
                        (
                            'ui_print() { echo "$1"; }\n'
                            'abort() { echo "$1" >&2; exit 1; }\n'
                            f'AKHOME="{ak_home}"\n'
                            'SLOT="_a"\n'
                            f'BLOCK="{target_blk}"\n'
                            f'BACKUP_BASE_DIR="{backup_base}"\n'
                            f'RESTORE_SERVICE_DIR="{service_dir}"\n'
                            'RESTORE_MIN_BYTES="64"\n'
                            'RESTORE_ALLOW_FILE_TARGET="1"\n'
                            f"{fn_src}\n"
                            "restore_boot_backup\n"
                        ),
                    ],
                    capture_output=True,
                    text=True,
                    check=False,
                )

            # 1. Missing backup aborts safely without modifying target_blk
            res_missing = run_restore()
            self.assertNotEqual(res_missing.returncode, 0)
            self.assertIn("No boot backup found", res_missing.stderr)
            self.assertTrue(target_blk.read_bytes().startswith(b"CURRENT!"))

            # 2. Invalid magic header aborts safely without modifying target_blk
            bad_backup = backup_dir / "boot-marble_a-20261211-000001.img"
            bad_backup.write_bytes(b"NOTABOOT" + b"\x11" * 128)
            res_bad = run_restore()
            self.assertNotEqual(res_bad.returncode, 0)
            self.assertIn("Invalid Android boot image header", res_bad.stderr)
            self.assertTrue(target_blk.read_bytes().startswith(b"CURRENT!"))

            # 3. Valid ANDROID! backup restores boot and deletes managed service.d scripts
            good_payload = b"ANDROID!" + b"\x42" * 2040
            bad_backup.write_bytes(good_payload)
            res_ok = run_restore()
            self.assertEqual(res_ok.returncode, 0, res_ok.stderr + res_ok.stdout)
            self.assertEqual(target_blk.read_bytes(), good_payload)
            self.assertFalse((service_dir / "ntsync.sh").exists())
            self.assertFalse((service_dir / "kb-tweaks.sh").exists())
            self.assertIn("Boot image restored successfully!", res_ok.stdout)


if __name__ == "__main__":
    unittest.main()
