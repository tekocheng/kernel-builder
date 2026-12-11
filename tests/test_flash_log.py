import os
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from scripts import render_ak3

ROOT = Path(__file__).resolve().parents[1]
PLAIN_TPL = ROOT / "ak3" / "anykernel.sh"
MENU_TPL = ROOT / "ak3" / "anykernel-patch.sh"
RENDER_VALUES = {
    "__KERNEL_STRING__": "marble AOSPA KernelSU-Next",
    "__DEVICE_NAME_1__": "marble",
    "__DEVICE_NAME_2__": "marblein",
}


class FlashLogTests(unittest.TestCase):
    def setUp(self) -> None:
        self.dir = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.dir, True)

    def test_rendered_templates_include_write_flash_log_and_parse(self) -> None:
        for tpl in (PLAIN_TPL, MENU_TPL):
            rendered = render_ak3.render_template(tpl, RENDER_VALUES)
            self.assertIn("write_flash_log()", rendered)
            self.assertIn("write_flash_log;", rendered)
            out = self.dir / f"{tpl.stem}.sh"
            out.write_text(rendered, encoding="utf-8")
            subprocess.run(["sh", "-n", str(out)], check=True)

    def test_write_flash_log_records_expected_diagnostic_fields(self) -> None:
        rendered = render_ak3.render_template(PLAIN_TPL, RENDER_VALUES)
        ext_m = re.search(r"(?ms)^extract_kernel_ver\(\) \{.*?^\}", rendered)
        log_m = re.search(r"(?ms)^write_flash_log\(\) \{.*?^\}", rendered)
        self.assertIsNotNone(ext_m)
        self.assertIsNotNone(log_m)

        ak_home = self.dir / "ak"
        ak_home.mkdir()
        (ak_home / "anykernel.sh").write_text(
            "kernel.string=marble AOSPA KernelSU-Next\ndevice.name1=marble\n",
            encoding="utf-8",
        )
        (ak_home / "Image").write_bytes(b"\x00" * 64 + b"Linux version 5.10.272-calcite-abc (user@host)\x00")
        backup_base = self.dir / "sdcard"
        backup_base.mkdir()

        stub_bin = self.dir / "bin"
        stub_bin.mkdir()
        getprop = stub_bin / "getprop"
        getprop.write_text(
            '#!/bin/sh\n'
            'case "$1" in\n'
            '  ro.build.fingerprint) echo "POCO/marble_global/marble:15/AP4A/test:user/release-keys" ;;\n'
            '  ro.build.version.release) echo "15" ;;\n'
            'esac\n',
            encoding="utf-8",
        )
        getprop.chmod(0o755)

        script = (
            'ui_print() { echo "$1"; }\n'
            f'PATH="{stub_bin}:$PATH"\n'
            f'AKHOME="{ak_home}"\n'
            f'BACKUP_BASE_DIR="{backup_base}"\n'
            'SLOT="_a"\n'
            'AK3_OLD_VER="5.10.240-stock"\n'
            'AK3_SELECTED_VARIANT="KernelSU-Next + SUSFS"\n'
            'AK3_BACKUP_STATUS="saved (/sdcard/marble-kernel-backup/restore-kernel-marble_a-20261211.zip)"\n'
            'AK3_NTSYNC_STATUS="installed"\n'
            'AK3_TWEAKS_STATUS="not-bundled"\n'
            f"{ext_m.group(0)}\n"
            f"{log_m.group(0)}\n"
            "write_flash_log\n"
        )
        proc = subprocess.run(["sh", "-c", script], capture_output=True, text=True, check=True)
        log_path = backup_base / "marble-kernel-backup" / "last-flash.log"
        self.assertTrue(log_path.is_file(), proc.stdout + proc.stderr)
        self.assertIn("Flash log saved:", proc.stdout)

        content = log_path.read_text(encoding="utf-8")
        self.assertIn("device=marble\n", content)
        self.assertIn("slot=_a\n", content)
        self.assertIn("kernel_string=marble AOSPA KernelSU-Next\n", content)
        self.assertIn("selected_variant=KernelSU-Next + SUSFS\n", content)
        self.assertIn("previous_kernel=5.10.240-stock\n", content)
        self.assertIn("flashed_kernel=5.10.272-calcite-abc\n", content)
        self.assertIn("android_version=15\n", content)
        self.assertIn("rom_fingerprint=POCO/marble_global/marble:15/AP4A/test:user/release-keys\n", content)
        self.assertIn("ntsync_script=installed\n", content)
        self.assertIn("post_boot_tweaks=not-bundled\n", content)

    def test_write_flash_log_is_non_fatal_when_storage_unavailable(self) -> None:
        rendered = render_ak3.render_template(PLAIN_TPL, RENDER_VALUES)
        log_m = re.search(r"(?ms)^write_flash_log\(\) \{.*?^\}", rendered)
        self.assertIsNotNone(log_m)

        ak_home = self.dir / "ak"
        ak_home.mkdir()
        (ak_home / "anykernel.sh").write_text("device.name1=marble\n", encoding="utf-8")

        # Simulate _ak3_backup_base_dir returning empty (unmounted storage)
        script = (
            'ui_print() { echo "$1"; }\n'
            '_ak3_backup_base_dir() { return 1; }\n'
            f'AKHOME="{ak_home}"\n'
            f"{log_m.group(0)}\n"
            "write_flash_log\n"
        )
        proc = subprocess.run(["sh", "-c", script], capture_output=True, text=True)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(proc.stdout.strip(), "")


if __name__ == "__main__":
    unittest.main()
