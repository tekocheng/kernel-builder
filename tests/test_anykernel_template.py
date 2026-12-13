import re
import subprocess
import tempfile
import unittest
from pathlib import Path

from scripts import render_ak3


ROOT = Path(__file__).resolve().parents[1]
TEMPLATE = ROOT / "ak3" / "anykernel.sh"
COMMON = ROOT / "ak3" / "common.sh"
RENDER_VALUES = {
    "__KERNEL_STRING__": "test",
    "__DEVICE_NAME_1__": "marble",
    "__DEVICE_NAME_2__": "marblein",
}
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
        rendered = render_ak3.render_template(TEMPLATE, RENDER_VALUES)
        self.assertEqual(re.findall(r"__[A-Z_0-9]+__", rendered), [])
        self.assertNotIn("@include", rendered)
        self.assertIn("backup_current_boot()", rendered)
        self.assertIn("show_flash_info()", rendered)
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "anykernel.sh"
            path.write_text(rendered, encoding="utf-8")
            subprocess.run(["sh", "-n", str(path)], check=True)

    def test_include_rejects_path_traversal(self):
        with self.assertRaises(SystemExit):
            render_ak3.expand_includes("# @include ../README.md\n", TEMPLATE.parent)

    def test_backup_skips_when_backup_for_slot_already_exists(self):
        for tpl_path in (TEMPLATE, ROOT / "ak3" / "anykernel-patch.sh"):
            text = render_ak3.render_template(tpl_path, RENDER_VALUES)
            match = re.search(r"(?ms)^backup_current_boot\(\) \{.*?^\}", text)
            self.assertIsNotNone(match, f"backup_current_boot() missing in {tpl_path.name}")
            func_body = match.group(0)
            with tempfile.TemporaryDirectory() as tmp_str:
                tmp = Path(tmp_str)
                ak_home = tmp / "ak"
                ak_home.mkdir()
                (ak_home / "anykernel.sh").write_text("device.name1=marble\n", encoding="utf-8")
                backup_base = tmp / "sdcard"
                backup_dir = backup_base / "marble-kernel-backup"
                boot_img = tmp / "boot.img"
                boot_img.write_bytes(b"original-stock-boot")

                def run_backup(slot: str, dev_ak: Path = ak_home) -> subprocess.CompletedProcess[str]:
                    script = (
                        'ui_print() { echo "$1"; }\n'
                        f'AKHOME="{dev_ak}"\n'
                        f'BACKUP_BASE_DIR="{backup_base}"\n'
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
                self.assertIn("Existing restore backup found, skipping backup:", second.stdout)
                self.assertEqual(len(list(backup_dir.glob("boot-marble_a-*.img"))), 1)
                self.assertEqual(saved_a[0].read_bytes(), b"original-stock-boot")

                # Slot _b has no backup yet, so it should back up once.
                slot_b = run_backup("_b")
                self.assertIn("Backup saved:", slot_b.stdout)
                self.assertEqual(len(list(backup_dir.glob("boot-marble_b-*.img"))), 1)

                # Multi-device support: another device codename uses its own backup directory and filename.
                ak_other = tmp / "ak-garnet"
                ak_other.mkdir()
                (ak_other / "anykernel.sh").write_text("device.name1=garnet\n", encoding="utf-8")
                other_res = run_backup("_a", dev_ak=ak_other)
                self.assertIn("Backup saved:", other_res.stdout)
                self.assertEqual(len(list((backup_base / "garnet-kernel-backup").glob("boot-garnet_a-*.img"))), 1)

    def test_show_flash_info_warns_on_major_version_mismatch(self):
        for tpl_path in (TEMPLATE, ROOT / "ak3" / "anykernel-patch.sh"):
            text = render_ak3.render_template(tpl_path, RENDER_VALUES)
            ext_m = re.search(r"(?ms)^extract_kernel_ver\(\) \{.*?^\}", text)
            show_m = re.search(r"(?ms)^show_flash_info\(\) \{.*?^\}", text)
            conf_m = re.search(r"(?ms)^confirm_major_change\(\) \{.*?^\}", text)
            self.assertIsNotNone(ext_m, f"extract_kernel_ver() missing in {tpl_path.name}")
            self.assertIsNotNone(show_m, f"show_flash_info() missing in {tpl_path.name}")
            self.assertIsNotNone(conf_m, f"confirm_major_change() missing in {tpl_path.name}")
            helpers = ext_m.group(0) + "\n" + show_m.group(0) + "\n" + conf_m.group(0)

            with tempfile.TemporaryDirectory() as tmp_str:
                tmp = Path(tmp_str)
                split_dir = tmp / "split_img"
                split_dir.mkdir()
                tools = tmp / "tools"
                tools.mkdir()
                (split_dir / "kernel").write_bytes(
                    b"\x00\x015Linux version 5.10.272-calcite (user@host)\x00"
                )
                (tmp / "Image").write_bytes(
                    b"\x00\x02Linux version 6.6.144-android15-8-g123456-4k (kleaf@build-host)\x00"
                )
                override = tmp / "allow-major"
                script = (
                    'ui_print() { echo "$1"; }\n'
                    'abort() { echo "ABORT: $1"; exit 3; }\n'
                    f'AKHOME="{tmp}"\n'
                    f'BIN="{tools}"\n'
                    f'MAJOR_OVERRIDE_FILE="{override}"\n'
                    "MAJOR_KEY_TIMEOUT=2\n"
                    'SLOT="_a"\n'
                    f"{helpers}\n"
                    "show_flash_info\n"
                    'echo "FLASH_CONTINUES"\n'
                )

                # 1) No keycheck available -> hard block (abort, nothing flashed).
                blocked = subprocess.run(["sh", "-c", script], capture_output=True, text=True, check=False)
                self.assertEqual(blocked.returncode, 3, blocked.stdout + blocked.stderr)
                self.assertIn("Active slot: _a", blocked.stdout)
                self.assertIn("Current kernel: 5.10.272-calcite", blocked.stdout)
                self.assertIn("Flashing kernel: 6.6.144-android15-8-g123456-4k", blocked.stdout)
                self.assertIn("WARNING: Kernel major version changed (5.10 -> 6.6)!", blocked.stdout)
                self.assertIn("ABORT: ! Aborted: kernel 6.6", blocked.stdout)
                self.assertNotIn("FLASH_CONTINUES", blocked.stdout)

                # 2) One-shot override file -> continues and the file is removed.
                override.write_text("", encoding="utf-8")
                allowed = subprocess.run(["sh", "-c", script], capture_output=True, text=True, check=True)
                self.assertIn("FLASH_CONTINUES", allowed.stdout)
                self.assertFalse(override.exists())

                # 3) Vol+ (42 press + 42 release) confirms; Vol- (41) aborts.
                keycheck = tools / "keycheck"
                for code, should_continue in (("42", True), ("41", False)):
                    keycheck.write_text(f"#!/bin/sh\nexit {code}\n", encoding="utf-8")
                    keycheck.chmod(0o755)
                    res = subprocess.run(["sh", "-c", script], capture_output=True, text=True, check=False)
                    if should_continue:
                        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
                        self.assertIn("Confirmed. Continuing with 6.6", res.stdout)
                        self.assertIn("FLASH_CONTINUES", res.stdout)
                    else:
                        self.assertEqual(res.returncode, 3, res.stdout + res.stderr)
                        self.assertNotIn("FLASH_CONTINUES", res.stdout)
                keycheck.unlink()

                # Same major.minor (5.10 -> 5.10) should NOT print the mismatch warning or block.
                (tmp / "Image").write_bytes(b"\x00\x02Linux version 5.10.276-lunaris (user@host)\x00")
                same = subprocess.run(["sh", "-c", script], capture_output=True, text=True, check=True)
                self.assertIn("Flashing kernel: 5.10.276-lunaris", same.stdout)
                self.assertIn("Kernel image size:", same.stdout)
                self.assertNotIn("WARNING: Kernel major version changed", same.stdout)
                self.assertIn("FLASH_CONTINUES", same.stdout)

    def test_plain_zip_ships_keycheck_for_major_change_confirmation(self):
        pkg = (ROOT / "scripts" / "lib" / "package.sh").read_text(encoding="utf-8")
        self.assertIn('cp -f "${ROOT}/ak3/tools-extra/keycheck" "${ak}/tools/keycheck"', pkg)
        self.assertTrue((ROOT / "ak3" / "tools-extra" / "keycheck").is_file())

    def test_backup_checks_free_space_and_prints_restore_hint(self):
        text = render_ak3.render_template(TEMPLATE, RENDER_VALUES)
        match = re.search(r"(?ms)^backup_current_boot\(\) \{.*?^\}", text)
        self.assertIsNotNone(match)
        func_body = match.group(0)

        with tempfile.TemporaryDirectory() as tmp_str:
            tmp = Path(tmp_str)
            ak_home = tmp / "ak"
            ak_home.mkdir()
            (ak_home / "anykernel.sh").write_text("device.name1=marble\n", encoding="utf-8")
            backup_base = tmp / "sdcard"
            backup_base.mkdir()
            boot_img = tmp / "boot.img"
            boot_img.write_bytes(b"original-stock-boot")

            # Simulate an impossibly high free-space requirement -> skips cleanly without partial file
            low_space = subprocess.run(
                [
                    "sh",
                    "-c",
                    (
                        'ui_print() { echo "$1"; }\n'
                        f'AKHOME="{ak_home}"\n'
                        f'BACKUP_BASE_DIR="{backup_base}"\n'
                        'BACKUP_MIN_FREE_KB="999999999999"\n'
                        f'BOOTIMG="{boot_img}"\n'
                        'SLOT="_a"\n'
                        f"{func_body}\n"
                        "backup_current_boot\n"
                    ),
                ],
                capture_output=True,
                text=True,
                check=True,
            )
            self.assertIn("low free space", low_space.stdout)
            self.assertEqual(list((backup_base / "marble-kernel-backup").glob("*")) if (backup_base / "marble-kernel-backup").exists() else [], [])

            # Normal run prints restore hint both on first backup and on subsequent skip
            ok_run = subprocess.run(
                [
                    "sh",
                    "-c",
                    (
                        'ui_print() { echo "$1"; }\n'
                        f'AKHOME="{ak_home}"\n'
                        f'BACKUP_BASE_DIR="{backup_base}"\n'
                        'BACKUP_MIN_FREE_KB="1"\n'
                        f'BOOTIMG="{boot_img}"\n'
                        'SLOT="_a"\n'
                        f"{func_body}\n"
                        "backup_current_boot\n"
                    ),
                ],
                capture_output=True,
                text=True,
                check=True,
            )
            self.assertIn("Backup saved:", ok_run.stdout)
            self.assertIn("Restore: fastboot flash boot_a ", ok_run.stdout)
            self.assertEqual(list((backup_base / "marble-kernel-backup").glob("*.tmp")), [])

    def test_handle_ntsync_boot_script_install_skip_and_silent_cleanup(self) -> None:
        common_text = (ROOT / "ak3" / "common.sh").read_text(encoding="utf-8")
        ntsync_src = ROOT / "ak3" / "extras" / "ntsync.sh"
        self.assertTrue(ntsync_src.is_file())
        self.assertIn("handle_ntsync_boot_script;", TEMPLATE.read_text(encoding="utf-8"))
        self.assertIn("handle_ntsync_boot_script;", (ROOT / "ak3" / "anykernel-patch.sh").read_text(encoding="utf-8"))

        with tempfile.TemporaryDirectory() as tmp:
            t = Path(tmp)
            ak_home = t / "ak"
            tools_dir = ak_home / "tools"
            extras_dir = ak_home / "extras"
            tools_dir.mkdir(parents=True)
            extras_dir.mkdir(parents=True)
            (extras_dir / "ntsync.sh").write_text(ntsync_src.read_text(encoding="utf-8"), encoding="utf-8")

            service_dir = t / "adb" / "service.d"
            fake_dev = t / "dev_ntsync"
            fake_dev.write_text("", encoding="utf-8")
            fake_dev.chmod(0o600)

            keycheck = tools_dir / "keycheck"
            keycheck.write_text("#!/bin/sh\nexit \"${STUB_KEY:-42}\"\n", encoding="utf-8")
            keycheck.chmod(0o755)

            # 1. Vol+ (42) installs service.d/ntsync.sh (0755) and chmods dev node to 0666
            yes_run = subprocess.run(
                [
                    "sh",
                    "-c",
                    (
                        'ui_print() { echo "$1"; }\n'
                        f'AKHOME="{ak_home}"\n'
                        f'BIN="{tools_dir}"\n'
                        f'NTSYNC_SERVICE_DIR="{service_dir}"\n'
                        f'NTSYNC_DEV_NODE="{fake_dev}"\n'
                        'NTSYNC_KEY_TIMEOUT="5"\n'
                        'export STUB_KEY="42"\n'
                        f"{common_text}\n"
                        "handle_ntsync_boot_script\n"
                    ),
                ],
                capture_output=True,
                text=True,
                check=True,
            )
            installed = service_dir / "ntsync.sh"
            self.assertTrue(installed.is_file())
            self.assertEqual(installed.stat().st_mode & 0o777, 0o755)
            self.assertEqual(fake_dev.stat().st_mode & 0o777, 0o666)
            self.assertIn("Installed", yes_run.stdout)

            # 1b. Re-flashing an NTSYNC ZIP when service.d/ntsync.sh already exists refreshes quietly without prompting
            installed.write_text("#!/system/bin/sh\n# managed-by: kernel-builder-ntsync\n# old version\n", encoding="utf-8")
            installed.chmod(0o644)
            fake_dev.chmod(0o600)
            keycheck.write_text("#!/bin/sh\necho SHOULD_NOT_PROMPT >&2\nexit 99\n", encoding="utf-8")
            keycheck.chmod(0o755)
            refresh_run = subprocess.run(
                [
                    "sh",
                    "-c",
                    (
                        'ui_print() { echo "$1"; }\n'
                        f'AKHOME="{ak_home}"\n'
                        f'BIN="{tools_dir}"\n'
                        f'NTSYNC_SERVICE_DIR="{service_dir}"\n'
                        f'NTSYNC_DEV_NODE="{fake_dev}"\n'
                        'NTSYNC_KEY_TIMEOUT="5"\n'
                        f"{common_text}\n"
                        "handle_ntsync_boot_script\n"
                    ),
                ],
                capture_output=True,
                text=True,
                check=True,
            )
            self.assertEqual(installed.read_text(encoding="utf-8"), ntsync_src.read_text(encoding="utf-8"))
            self.assertEqual(installed.stat().st_mode & 0o777, 0o755)
            self.assertEqual(fake_dev.stat().st_mode & 0o777, 0o666)
            self.assertIn("already installed", refresh_run.stdout)
            self.assertNotIn("Install NTSYNC auto-permission boot script?", refresh_run.stdout)
            self.assertEqual(refresh_run.stderr.strip(), "")

            # Restore keycheck stub for the Vol- test
            keycheck.write_text("#!/bin/sh\nexit \"${STUB_KEY:-42}\"\n", encoding="utf-8")
            keycheck.chmod(0o755)

            # 2. Vol- (41) skips installing without touching service.d
            installed.unlink()
            no_run = subprocess.run(
                [
                    "sh",
                    "-c",
                    (
                        'ui_print() { echo "$1"; }\n'
                        f'AKHOME="{ak_home}"\n'
                        f'BIN="{tools_dir}"\n'
                        f'NTSYNC_SERVICE_DIR="{service_dir}"\n'
                        f'NTSYNC_DEV_NODE="{fake_dev}"\n'
                        'NTSYNC_KEY_TIMEOUT="5"\n'
                        'export STUB_KEY="41"\n'
                        f"{common_text}\n"
                        "handle_ntsync_boot_script\n"
                    ),
                ],
                capture_output=True,
                text=True,
                check=True,
            )
            self.assertFalse(installed.exists())
            self.assertIn("Skipping NTSYNC boot script", no_run.stdout)

            # 3. Non-NTSYNC ZIP (no extras/ntsync.sh) silently removes leftover service.d/ntsync.sh
            installed.write_text("#!/system/bin/sh\nchmod 0666 /dev/ntsync\n", encoding="utf-8")
            (extras_dir / "ntsync.sh").unlink()
            silent_run = subprocess.run(
                [
                    "sh",
                    "-c",
                    (
                        'ui_print() { echo "$1"; }\n'
                        f'AKHOME="{ak_home}"\n'
                        f'BIN="{tools_dir}"\n'
                        f'NTSYNC_SERVICE_DIR="{service_dir}"\n'
                        f'NTSYNC_DEV_NODE="{fake_dev}"\n'
                        f"{common_text}\n"
                        "handle_ntsync_boot_script\n"
                    ),
                ],
                capture_output=True,
                text=True,
                check=True,
            )
            self.assertFalse(installed.exists(), "Non-NTSYNC kernel flash must silently remove leftover ntsync.sh")
            self.assertEqual(silent_run.stdout.strip(), "", "Cleanup must be completely silent")

    def test_handle_post_boot_tweaks_configure_keep_and_silent_cleanup(self) -> None:
        common_text = (ROOT / "ak3" / "common.sh").read_text(encoding="utf-8")
        self.assertIn("handle_post_boot_tweaks;", TEMPLATE.read_text(encoding="utf-8"))
        self.assertIn("handle_post_boot_tweaks;", (ROOT / "ak3" / "anykernel-patch.sh").read_text(encoding="utf-8"))

        with tempfile.TemporaryDirectory() as tmp:
            t = Path(tmp)
            ak_home = t / "ak"
            tools_dir = ak_home / "tools"
            extras_dir = ak_home / "extras"
            tools_dir.mkdir(parents=True)
            extras_dir.mkdir(parents=True)
            (extras_dir / "tweaks.env").write_text(
                "HAS_MGLRU=1\nHAS_BBR=1\nHAS_ZSTD=1\nHAS_LZ4=1\n",
                encoding="utf-8",
            )
            service_dir = t / "adb" / "service.d"
            keycheck = tools_dir / "keycheck"
            keycheck.write_text("#!/bin/sh\nexit \"${STUB_KEY:-42}\"\n", encoding="utf-8")
            keycheck.chmod(0o755)

            # 1. Vol+ to all prompts installs kb-tweaks.sh with MGLRU, BBR, and zstd
            yes_run = subprocess.run(
                [
                    "sh",
                    "-c",
                    (
                        'ui_print() { echo "$1"; }\n'
                        f'AKHOME="{ak_home}"\n'
                        f'BIN="{tools_dir}"\n'
                        f'TWEAKS_SERVICE_DIR="{service_dir}"\n'
                        'TWEAKS_KEY_TIMEOUT="5"\n'
                        'export STUB_KEY="42"\n'
                        f"{common_text}\n"
                        "handle_post_boot_tweaks\n"
                    ),
                ],
                capture_output=True,
                text=True,
                check=True,
            )
            installed = service_dir / "kb-tweaks.sh"
            self.assertTrue(installed.is_file())
            self.assertEqual(installed.stat().st_mode & 0o777, 0o755)
            body = installed.read_text(encoding="utf-8")
            self.assertIn("# managed-by: kernel-builder-tweaks", body)
            self.assertIn("/sys/kernel/mm/lru_gen/enabled", body)
            self.assertIn("tcp_congestion_control", body)
            self.assertIn('TARGET_ZRAM_ALGO="zstd"', body)
            self.assertIn(") >/dev/null 2>&1 &", body)
            self.assertNotIn('"$orig_size" -gt 0', body)
            self.assertIn("backing_dev", body)
            self.assertIn("Installed", yes_run.stdout)
            subprocess.run(["sh", "-n", str(installed)], check=True)

            # 2. Vol- when already installed keeps existing script untouched
            installed.write_text("#!/system/bin/sh\n# managed-by: kernel-builder-tweaks\n# custom-keep\n", encoding="utf-8")
            keep_run = subprocess.run(
                [
                    "sh",
                    "-c",
                    (
                        'ui_print() { echo "$1"; }\n'
                        f'AKHOME="{ak_home}"\n'
                        f'BIN="{tools_dir}"\n'
                        f'TWEAKS_SERVICE_DIR="{service_dir}"\n'
                        'TWEAKS_KEY_TIMEOUT="5"\n'
                        'export STUB_KEY="41"\n'
                        f"{common_text}\n"
                        "handle_post_boot_tweaks\n"
                    ),
                ],
                capture_output=True,
                text=True,
                check=True,
            )
            self.assertIn("# custom-keep", installed.read_text(encoding="utf-8"))
            self.assertIn("Keeping existing post-boot tweaks", keep_run.stdout)

            # 3. ZIP without extras/tweaks.env silently removes leftover kb-tweaks.sh
            (extras_dir / "tweaks.env").unlink()
            clean_run = subprocess.run(
                [
                    "sh",
                    "-c",
                    (
                        'ui_print() { echo "$1"; }\n'
                        f'AKHOME="{ak_home}"\n'
                        f'BIN="{tools_dir}"\n'
                        f'TWEAKS_SERVICE_DIR="{service_dir}"\n'
                        f"{common_text}\n"
                        "handle_post_boot_tweaks\n"
                    ),
                ],
                capture_output=True,
                text=True,
                check=True,
            )
            self.assertFalse(installed.exists())
            self.assertEqual(clean_run.stdout.strip(), "")

    def test_post_boot_tweaks_is_opt_in_at_build_time(self) -> None:
        pkg_sh = (ROOT / "scripts" / "lib" / "package.sh").read_text(encoding="utf-8")
        self.assertIn('[[ "${ENABLE_POST_BOOT_TWEAKS:-false}" == "true" ]] || return 0', pkg_sh)
        for wf_name in ("build-aospa.yml", "build-aosp.yml", "build-custom.yml", "auto-build.yml"):
            wf_text = (ROOT / ".github" / "workflows" / wf_name).read_text(encoding="utf-8")
            self.assertIn("post_boot_tweaks:", wf_text, f"{wf_name} missing post_boot_tweaks input")
            self.assertIn("ENABLE_POST_BOOT_TWEAKS:", wf_text, f"{wf_name} missing ENABLE_POST_BOOT_TWEAKS env")
        pzqqt_wf = (ROOT / ".github" / "workflows" / "build-pzqqt.yml").read_text(encoding="utf-8")
        self.assertNotIn("post_boot_tweaks:", pzqqt_wf)
        self.assertNotIn("ENABLE_POST_BOOT_TWEAKS:", pzqqt_wf)

        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            ak_dir = tmp / "ak"
            ak_dir.mkdir()
            cfg = tmp / ".config"
            cfg.write_text("CONFIG_LRU_GEN=y\nCONFIG_TCP_CONG_BBR=y\nCONFIG_ZRAM=y\nCONFIG_CRYPTO_ZSTD=y\n", encoding="utf-8")

            # Default (false): does NOT bundle extras/tweaks.env
            subprocess.run(
                ["bash", "-c", f'log() {{ :; }}\nsource "{ROOT}/scripts/lib/package.sh"\nbundle_tweaks_extra "{ak_dir}" "{cfg}"'],
                check=True,
            )
            self.assertFalse((ak_dir / "extras" / "tweaks.env").exists())

            # Opt-in (true): bundles extras/tweaks.env
            subprocess.run(
                ["bash", "-c", f'log() {{ :; }}\nENABLE_POST_BOOT_TWEAKS=true\nsource "{ROOT}/scripts/lib/package.sh"\nbundle_tweaks_extra "{ak_dir}" "{cfg}"'],
                check=True,
            )
            self.assertTrue((ak_dir / "extras" / "tweaks.env").is_file())
            self.assertIn("HAS_MGLRU=1", (ak_dir / "extras" / "tweaks.env").read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
