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
            vol_m = re.search(r"(?ms)^_ak3_vol_read\(\) \{.*?^\}", text)
            conf_m = re.search(r"(?ms)^confirm_major_change\(\) \{.*?^\}", text)
            self.assertIsNotNone(ext_m, f"extract_kernel_ver() missing in {tpl_path.name}")
            self.assertIsNotNone(show_m, f"show_flash_info() missing in {tpl_path.name}")
            self.assertIsNotNone(vol_m, f"_ak3_vol_read() missing in {tpl_path.name}")
            self.assertIsNotNone(conf_m, f"confirm_major_change() missing in {tpl_path.name}")
            helpers = ext_m.group(0) + "\n" + show_m.group(0) + "\n" + vol_m.group(0) + "\n" + conf_m.group(0)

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

            # 3. Non-NTSYNC ZIP (no extras/ntsync.sh) preserves custom user script and removes managed leftover
            installed.write_text("#!/system/bin/sh\nchmod 0666 /dev/ntsync\n", encoding="utf-8")
            (extras_dir / "ntsync.sh").unlink()
            subprocess.run(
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
            self.assertTrue(installed.exists(), "Custom unmanaged ntsync.sh must not be deleted")

            installed.write_text("#!/system/bin/sh\n# managed-by: kernel-builder-ntsync\nchmod 0666 /dev/ntsync\n", encoding="utf-8")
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
            self.assertFalse(installed.exists(), "Non-NTSYNC kernel flash must silently remove managed ntsync.sh")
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

    def test_ksu_lkm_protection_compat_incompat_builtin_compressed_and_magisk(self) -> None:
        import gzip  # noqa: PLC0415
        import json  # noqa: PLC0415
        import stat  # noqa: PLC0415
        import sys  # noqa: PLC0415

        common_text = (ROOT / "ak3" / "common.sh").read_text(encoding="utf-8")

        fake_mb_code = f"""#!{sys.executable}
import gzip, json, sys
from pathlib import Path

args = sys.argv[1:]
cmd = args[0]

if cmd == "decompress":
    src = Path(args[1])
    dst = Path(args[2]) if len(args) > 2 else None
    raw = src.read_bytes()
    if raw.startswith(b"\\x1f\\x8b"):
        sys.stderr.write("Detected format: [gzip]\\n")
        if dst is not None:
            dst.write_bytes(gzip.decompress(raw))
        sys.exit(0)
    sys.stderr.write("Detected format: [raw]\\n")
    sys.exit(1)

if cmd.startswith("compress="):
    fmt = cmd.split("=", 1)[1]
    src = Path(args[1])
    dst = Path(args[2])
    if fmt == "gzip":
        dst.write_bytes(gzip.compress(src.read_bytes()))
        sys.exit(0)
    sys.exit(1)

if cmd == "cpio":
    cpio_path = Path(args[1])
    data = json.loads(cpio_path.read_text(encoding="utf-8"))
    files = data.setdefault("files", {{}})
    for op in args[2:]:
        parts = op.split()
        act = parts[0]
        if act == "test":
            sys.exit(1 if data.get("magisk") else 0)
        elif act == "exists":
            sys.exit(0 if parts[1] in files else 1)
        elif act == "extract":
            if parts[1] not in files:
                sys.exit(1)
            Path(parts[2]).write_text(files[parts[1]], encoding="utf-8")
        elif act == "rm":
            if parts[1] not in files:
                sys.exit(1)
            del files[parts[1]]
        elif act == "mv":
            if parts[1] not in files:
                sys.exit(1)
            files[parts[2]] = files.pop(parts[1])
        else:
            sys.exit(1)
    cpio_path.write_text(json.dumps(data), encoding="utf-8")
    sys.exit(0)

sys.exit(1)
"""

        def run_check(
            tmp: Path,
            *,
            mode: str,
            img_bytes: bytes,
            cpio_state: dict | None,
            compressed: bool = False,
            build_meta: str | None = None,
        ) -> tuple[subprocess.CompletedProcess[str], dict | None, str]:
            ak_home = tmp / "ak"
            split_dir = ak_home / "split_img"
            tools_dir = ak_home / "tools"
            backup_base = tmp / "sdcard"
            for d in (ak_home, split_dir, tools_dir, backup_base):
                d.mkdir(parents=True, exist_ok=True)
            (ak_home / "anykernel.sh").write_text("device.name1=marble\nkernel.string=TestKernel\n", encoding="utf-8")
            (ak_home / "Image").write_bytes(img_bytes)
            if build_meta is not None:
                (ak_home / "extras").mkdir(exist_ok=True)
                (ak_home / "extras" / "build-meta.env").write_text(build_meta, encoding="utf-8")
            mb = tools_dir / "magiskboot"
            mb.write_text(fake_mb_code, encoding="utf-8")
            mb.chmod(mb.stat().st_mode | stat.S_IXUSR)
            rd = split_dir / "ramdisk.cpio"
            if cpio_state is not None:
                raw_json = json.dumps(cpio_state).encode("utf-8")
                rd.write_bytes(gzip.compress(raw_json) if compressed else raw_json)

            proc = subprocess.run(
                [
                    "sh",
                    "-c",
                    (
                        'ui_print() { echo "$1"; }\n'
                        'abort() { echo "ABORT: $1"; exit 1; }\n'
                        f'AKHOME="{ak_home}"\n'
                        f'SPLITIMG="{split_dir}"\n'
                        f'BIN="{tools_dir}"\n'
                        f'BACKUP_BASE_DIR="{backup_base}"\n'
                        f"{common_text}\n"
                        f'check_ksu_lkm_compat "{mode}"\n'
                        'echo "COMPAT=${AK3_KSU_LKM_COMPAT} STATUS=${AK3_KSU_LKM_STATUS} MAGISK=${AK3_MAGISK_DETECTED}"\n'
                        "write_flash_log\n"
                    ),
                ],
                capture_output=True,
                text=True,
                check=False,
            )
            after_state = None
            if rd.is_file():
                raw_after = rd.read_bytes()
                if compressed:
                    self.assertTrue(raw_after.startswith(b"\x1f\x8b"), "Compressed ramdisk must stay gzip-compressed")
                    raw_after = gzip.decompress(raw_after)
                after_state = json.loads(raw_after.decode("utf-8"))
            log_file = backup_base / "marble-kernel-backup" / "last-flash.log"
            log_txt = log_file.read_text(encoding="utf-8") if log_file.is_file() else ""
            return proc, after_state, log_txt

        ver = "5.10.276-android12-calcite-ad050a7306"
        stock_img = f"\x00Linux version {ver} (builder@host) #1 SMP\x00".encode("utf-8")
        gki_ksu_img = stock_img + b"\x00/data/adb/ksud\x00"

        # 1. Compatible LKM + stock single ZIP -> kept, Magisk warning shown when Magisk present
        with tempfile.TemporaryDirectory() as td:
            p, st, log_txt = run_check(
                Path(td),
                mode="single",
                img_bytes=stock_img,
                cpio_state={
                    "magisk": True,
                    "files": {"kernelsu.ko": f"vermagic={ver} SMP preempt mod_unload aarch64", "init": "ksuinit", "init.real": "real"},
                },
                build_meta="HAS_BUILTIN_KSU=0\n",
            )
            self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
            self.assertIn("COMPAT=1 STATUS=kept_compatible MAGISK=1", p.stdout)
            self.assertIn("Warning: Magisk detected alongside KernelSU LKM", p.stdout)
            assert st is not None
            self.assertIn("kernelsu.ko", st["files"])
            self.assertIn("ksu_lkm_status=kept_compatible", log_txt)
            self.assertIn("magisk_detected=1", log_txt)

        # 2. Incompatible LKM with init.real + .backup/.ksud -> cleanly uninstalled & init.real restored
        with tempfile.TemporaryDirectory() as td:
            p, st, log_txt = run_check(
                Path(td),
                mode="menu",
                img_bytes=stock_img,
                cpio_state={
                    "magisk": False,
                    "files": {
                        "kernelsu.ko": "vermagic=5.10.209-other-kernel SMP preempt aarch64",
                        "init": "ksuinit binary",
                        "init.real": "original-init",
                        ".backup/.ksud": "meta",
                    },
                },
            )
            self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
            self.assertIn("COMPAT=0 STATUS=uninstalled_incompatible MAGISK=0", p.stdout)
            assert st is not None
            self.assertNotIn("kernelsu.ko", st["files"])
            self.assertNotIn("init.real", st["files"])
            self.assertNotIn(".backup/.ksud", st["files"])
            self.assertEqual(st["files"].get("init"), "original-init")
            self.assertIn("ksu_lkm_status=uninstalled_incompatible", log_txt)

        # 3. Incompatible LKM WITHOUT init.real (ksuinit only) + compressed gzip ramdisk -> uninstalled & recompressed
        with tempfile.TemporaryDirectory() as td:
            p, st, _ = run_check(
                Path(td),
                mode="menu",
                img_bytes=stock_img,
                cpio_state={
                    "magisk": False,
                    "files": {
                        "kernelsu.ko": "vermagic=6.6.90-other SMP aarch64",
                        "init": "ELF ksuinit loader kernelsu.ko",
                    },
                },
                compressed=True,
            )
            self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
            self.assertIn("COMPAT=0 STATUS=uninstalled_incompatible MAGISK=0", p.stdout)
            assert st is not None
            self.assertNotIn("kernelsu.ko", st["files"])
            self.assertNotIn("init", st["files"])

        # 4. Single ZIP with built-in GKI KSU (via build-meta.env AND via binary /data/adb/ksud fallback) uninstalls even matching LKM
        for meta_arg, img_arg in (("HAS_BUILTIN_KSU=1\n", stock_img), (None, gki_ksu_img)):
            with tempfile.TemporaryDirectory() as td:
                p, st, _ = run_check(
                    Path(td),
                    mode="single",
                    img_bytes=img_arg,
                    cpio_state={
                        "magisk": True,
                        "files": {"kernelsu.ko": f"vermagic={ver} SMP aarch64", "init": "ksuinit", "init.real": "orig"},
                    },
                    build_meta=meta_arg,
                )
                self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
                self.assertIn("COMPAT=0 STATUS=uninstalled_builtin_conflict MAGISK=1", p.stdout)
                self.assertIn("Using Magisk and KernelSU at the same time is not recommended", p.stdout)
                assert st is not None
                self.assertNotIn("kernelsu.ko", st["files"])
                self.assertEqual(st["files"].get("init"), "orig")

        # 5. Missing ramdisk.cpio (init_boot device) -> skips safely without abort
        with tempfile.TemporaryDirectory() as td:
            p, st, _ = run_check(Path(td), mode="single", img_bytes=stock_img, cpio_state=None)
            self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
            self.assertIn("COMPAT=0 STATUS=none MAGISK=0", p.stdout)
            self.assertIsNone(st)

        # 6. Bouquet/Melt-style GKI generation compatibility:
        #    - KowSU android12-5.10 LKM kept on AOSPA 5.10 menu & custom 5.10 Glow stock
        #    - Stripped android12-5.10 LKM (clang 12.0.5, no vermagic) kept on 5.10, uninstalled on 6.6
        #    - android15-6.6 LKM kept on 6.6 kernel, android12-5.10 uninstalled on 6.6, android13-5.10 uninstalled on android12-5.10
        glow_510_img = b"\x00Linux version 5.10.276-Glow (builder@host) #1 SMP\x00"
        img_66 = b"\x00Linux version 6.6.80-android15-8-g123456789abc (builder@host) #1 SMP\x00"

        for label, mode_arg, img_arg, ko_payload, want_compat, want_status in (
            (
                "kowsu-510-on-aospa-menu",
                "menu",
                stock_img,
                "vermagic=5.10.209-android12-9-00018-g1234 SMP preempt mod_unload aarch64\x00Android clang version 12.0.5",
                "1",
                "kept_compatible",
            ),
            (
                "kowsu-510-on-custom-glow-stock",
                "single",
                glow_510_img,
                "vermagic=5.10.209-android12-9-00018-g1234 SMP preempt aarch64",
                "1",
                "kept_compatible",
            ),
            (
                "stripped-clang12-on-aospa-510",
                "menu",
                stock_img,
                "ELF binary compiled with Android clang version 12.0.5 (no vermagic)",
                "1",
                "kept_compatible",
            ),
            (
                "stripped-clang12-on-66-uninstalled",
                "menu",
                img_66,
                "ELF binary compiled with Android clang version 12.0.5 (no vermagic)",
                "0",
                "uninstalled_incompatible",
            ),
            (
                "android15-66-on-66-kept",
                "menu",
                img_66,
                "vermagic=6.6.50-android15-8-gabcdef SMP preempt mod_unload aarch64",
                "1",
                "kept_compatible",
            ),
            (
                "android12-510-on-66-uninstalled",
                "menu",
                img_66,
                "vermagic=5.10.209-android12-9-00018 SMP preempt aarch64\x00clang version 12.0.5",
                "0",
                "uninstalled_incompatible",
            ),
            (
                "android13-510-on-android12-510-uninstalled",
                "menu",
                stock_img,
                "vermagic=5.10.198-android13-4-00001 SMP preempt aarch64",
                "0",
                "uninstalled_incompatible",
            ),
        ):
            with self.subTest(case=label), tempfile.TemporaryDirectory() as td:
                p, st, _ = run_check(
                    Path(td),
                    mode=mode_arg,
                    img_bytes=img_arg,
                    cpio_state={
                        "magisk": False,
                        "files": {
                            "kernelsu.ko": ko_payload,
                            "init": "ksuinit",
                            "init.real": "orig-init",
                        },
                    },
                    build_meta="HAS_BUILTIN_KSU=0\n" if mode_arg == "single" else None,
                )
                self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
                self.assertIn(f"COMPAT={want_compat} STATUS={want_status}", p.stdout)
                assert st is not None
                if want_compat == "1":
                    self.assertIn("kernelsu.ko", st["files"])
                else:
                    self.assertNotIn("kernelsu.ko", st["files"])
                    self.assertEqual(st["files"].get("init"), "orig-init")

        # 7. bundle_build_meta_extra in scripts/lib/package.sh writes HAS_BUILTIN_KSU accurately
        with tempfile.TemporaryDirectory() as td:
            ak_dir = Path(td) / "ak"
            ak_dir.mkdir()
            for mgr, expected in (("none", "HAS_BUILTIN_KSU=0"), ("kernelsu", "HAS_BUILTIN_KSU=1")):
                subprocess.run(
                    ["bash", "-c", f'log() {{ :; }}\nsource "{ROOT}/scripts/lib/package.sh"\nbundle_build_meta_extra "{ak_dir}" "{mgr}"'],
                    check=True,
                )
                self.assertEqual((ak_dir / "extras" / "build-meta.env").read_text(encoding="utf-8").strip(), expected)


if __name__ == "__main__":
    unittest.main()
