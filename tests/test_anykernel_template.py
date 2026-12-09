import re
import subprocess
import tempfile
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
TEMPLATE = ROOT / "ak3" / "anykernel.sh"
# AnyKernel3 reads only these UPPERCASE names. Lowercase ones are silently
# ignored, which leaves BLOCK empty and aborts with "Unable to determine
# partition" on every flash.
REQUIRED = ("BLOCK", "IS_SLOT_DEVICE", "RAMDISK_COMPRESSION", "PATCH_VBMETA_FLAG")
OLD_LOWERCASE = ("block", "is_slot_device", "ramdisk_compression", "patch_vbmeta_flag")


class AnyKernelTemplateTests(unittest.TestCase):
    def setUp(self):
        self.text = TEMPLATE.read_text(encoding="utf-8")

    def test_uses_uppercase_variables_only(self):
        for name in REQUIRED:
            self.assertRegex(self.text, rf"(?m)^{name}=", name)
        for name in OLD_LOWERCASE:
            self.assertIsNone(re.search(rf"(?m)^{name}=", self.text), name)

    def test_installs_kernel_only_and_sources_core_first(self):
        core = self.text.index(". tools/ak3-core.sh;")
        self.assertGreater(self.text.index("split_boot;"), core)
        self.assertGreater(self.text.index("flash_boot;"), self.text.index("split_boot;"))

    def test_rendered_script_parses(self):
        rendered = (
            self.text.replace("__KERNEL_STRING__", "test")
            .replace("__DEVICE_NAME_1__", "marble")
            .replace("__DEVICE_NAME_2__", "marblein")
        )
        self.assertEqual(re.findall(r"__[A-Z_0-9]+__", rendered), [])
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "anykernel.sh"
            path.write_text(rendered, encoding="utf-8")
            subprocess.run(["sh", "-n", str(path)], check=True)

    def test_backup_skips_when_backup_for_slot_already_exists(self):
        for tpl_path in (TEMPLATE, ROOT / "ak3" / "anykernel-patch.sh"):
            text = tpl_path.read_text(encoding="utf-8")
            match = re.search(r"(?ms)^backup_current_boot\(\) \{.*?^\}", text)
            self.assertIsNotNone(match, f"backup_current_boot() missing in {tpl_path.name}")
            with tempfile.TemporaryDirectory() as tmp_str:
                tmp = Path(tmp_str)
                backup_dir = tmp / "backup"
                boot_img = tmp / "boot.img"
                boot_img.write_bytes(b"original-stock-boot")
                func_body = match.group(0).replace("/sdcard/marble-kernel-backup", str(backup_dir))

                def run_backup(slot: str) -> subprocess.CompletedProcess[str]:
                    script = (
                        'ui_print() { echo "$1"; }\n'
                        f'BOOTIMG="{boot_img}"\n'
                        f'SLOT="{slot}"\n'
                        f"{func_body}\n"
                        "backup_current_boot\n"
                    )
                    return subprocess.run(["sh", "-c", script], capture_output=True, text=True, check=True)

                first = run_backup("_a")
                self.assertIn("Backup saved:", first.stdout)
                saved_a = list(backup_dir.glob("boot-marble_a-*.img"))
                self.assertEqual(len(saved_a), 1)
                self.assertEqual(saved_a[0].read_bytes(), b"original-stock-boot")

                # Modify boot_img to simulate flashing a second custom kernel on slot _a:
                # existing backup must NOT be overwritten and no second file created.
                boot_img.write_bytes(b"modified-custom-boot")
                second = run_backup("_a")
                self.assertIn("Existing boot backup found, skipping backup:", second.stdout)
                self.assertEqual(len(list(backup_dir.glob("boot-marble_a-*.img"))), 1)
                self.assertEqual(saved_a[0].read_bytes(), b"original-stock-boot")

                # Slot _b has no backup yet, so it should back up once.
                slot_b = run_backup("_b")
                self.assertIn("Backup saved:", slot_b.stdout)
                self.assertEqual(len(list(backup_dir.glob("boot-marble_b-*.img"))), 1)


if __name__ == "__main__":
    unittest.main()
