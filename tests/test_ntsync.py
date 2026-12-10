#!/usr/bin/env python3
"""Unit tests for patches/optional/ntsync.patch, scripts/apply_ntsync.py, and extra_kconfig integration."""

from __future__ import annotations

import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
import apply_custom_patches  # noqa: E402
import apply_extra_kconfig as ek  # noqa: E402
import apply_ntsync  # noqa: E402
import audit_kernel  # noqa: E402

SAMPLE_KCONFIG_510 = """menu "Misc devices"

source "drivers/misc/uacce/Kconfig"
source "drivers/misc/hdcp/Kconfig"
source "drivers/misc/hwid/Kconfig"
endmenu
"""

SAMPLE_MAKEFILE_510 = """obj-$(CONFIG_KINECTICS_XR_NORDIC) += kxrctrl/
obj-y\t\t\t\t+= hwid/
obj-$(CONFIG_LDO_WL2866D)\t+= wl2866d.o
"""

SAMPLE_KCONFIG_66 = """menu "Misc devices"

source "drivers/misc/pvpanic/Kconfig"
source "drivers/misc/mchp_pci1xxxx/Kconfig"
source "drivers/misc/hwid/Kconfig"
endmenu
"""

SAMPLE_MAKEFILE_66 = """obj-$(CONFIG_PKVM_SMC_FILTER)  += pkvm-smc/
obj-y\t\t\t\t+= hwid/
wl2866d_ldo-y\t\t\t+= wl2866d.o
obj-$(CONFIG_LDO_WL2866D)\t+= wl2866d_ldo.o
"""


def _init_mock_kernel(
    root: Path,
    *,
    kconfig: str,
    makefile: str,
    use_git: bool = True,
    with_scripts_config: bool = False,
) -> Path:
    kdir = root / "kernel"
    (kdir / "drivers" / "misc").mkdir(parents=True)
    (kdir / "include" / "uapi" / "linux").mkdir(parents=True)
    (kdir / "drivers" / "misc" / "Kconfig").write_text(kconfig, encoding="utf-8")
    (kdir / "drivers" / "misc" / "Makefile").write_text(makefile, encoding="utf-8")
    if with_scripts_config:
        (kdir / "scripts").mkdir(parents=True)
        stub = kdir / "scripts" / "config"
        recorded = root / "recorded-config-args.txt"
        stub.write_text(
            f"#!/usr/bin/env python3\nimport sys\nopen({str(recorded)!r}, 'w').write(' '.join(sys.argv[1:]))\n",
            encoding="utf-8",
        )
        stub.chmod(0o755)
    if use_git and shutil.which("git"):
        subprocess.run(["git", "init", "-q"], cwd=kdir, check=True)
        subprocess.run(["git", "add", "."], cwd=kdir, check=True)
        subprocess.run(
            ["git", "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "-m", "base"],
            cwd=kdir,
            check=True,
        )
    return kdir


class NtsyncPatchTests(unittest.TestCase):
    def test_optional_patch_contains_full_driver_uapi_and_compat_fixes(self) -> None:
        patch_path = ROOT / "patches" / "optional" / "ntsync.patch"
        self.assertTrue(patch_path.is_file())
        text = patch_path.read_text(encoding="utf-8")
        self.assertIn("diff --git a/drivers/misc/ntsync.c b/drivers/misc/ntsync.c", text)
        self.assertIn("diff --git a/include/uapi/linux/ntsync.h b/include/uapi/linux/ntsync.h", text)
        self.assertIn("+\t.mode\t\t= 0666,", text)
        self.assertIn("_schedule_hrtimeout_range_clock", text)
        self.assertIn("#include <linux/sched/rt.h>", text)
        self.assertIn("#include <linux/lockdep.h>", text)
        self.assertIn("#ifndef LOCK_STATE_NOT_HELD", text)
        self.assertIn("#ifndef lockdep_assert", text)
        self.assertIn("LINUX_VERSION_CODE < KERNEL_VERSION(6, 12, 0)", text)
        self.assertIn("NTSYNC_IOC_WAIT_ANY", text)
        self.assertIn("NTSYNC_IOC_CREATE_EVENT", text)

    def test_optional_patch_is_not_auto_discovered_by_custom_patches(self) -> None:
        for source in ("aospa-shadedark", "evolutionx", "bouquet", "melt"):
            discovered = apply_custom_patches.discover_patches(ROOT / "patches", source)
            labels = [label for label, _ in discovered]
            self.assertFalse(
                any("ntsync.patch" in label for label in labels),
                f"patches/optional/ntsync.patch must not be auto-applied for {source}",
            )

    @unittest.skipUnless(shutil.which("git"), "needs git")
    def test_apply_ntsync_works_cleanly_on_linux_5_10_and_6_6_and_is_idempotent(self) -> None:
        for label, kcfg, mk in (
            ("5.10", SAMPLE_KCONFIG_510, SAMPLE_MAKEFILE_510),
            ("6.6", SAMPLE_KCONFIG_66, SAMPLE_MAKEFILE_66),
        ):
            with self.subTest(kernel=label), tempfile.TemporaryDirectory() as tmp_str:
                kdir = _init_mock_kernel(Path(tmp_str), kconfig=kcfg, makefile=mk, use_git=True)
                outcome1 = apply_ntsync.apply_ntsync(kdir)
                self.assertEqual(outcome1, "applied")
                self.assertTrue((kdir / "drivers" / "misc" / "ntsync.c").is_file())
                self.assertTrue((kdir / "include" / "uapi" / "linux" / "ntsync.h").is_file())

                kconfig_after = (kdir / "drivers" / "misc" / "Kconfig").read_text(encoding="utf-8")
                self.assertIn("config NTSYNC\n", kconfig_after)
                self.assertLess(kconfig_after.index("config NTSYNC"), kconfig_after.rindex("endmenu"))

                makefile_after = (kdir / "drivers" / "misc" / "Makefile").read_text(encoding="utf-8")
                self.assertIn("obj-$(CONFIG_NTSYNC)\t\t+= ntsync.o", makefile_after)

                # Re-running is idempotent and leaves files unchanged
                outcome2 = apply_ntsync.apply_ntsync(kdir)
                self.assertEqual(outcome2, "already_present")
                self.assertEqual(kconfig_after.count("config NTSYNC"), 1)
                self.assertEqual(makefile_after.count("CONFIG_NTSYNC"), 1)

    @unittest.skipUnless(shutil.which("patch"), "needs patch")
    def test_apply_ntsync_works_without_git_via_patch_fallback(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_str:
            kdir = _init_mock_kernel(
                Path(tmp_str),
                kconfig=SAMPLE_KCONFIG_510,
                makefile=SAMPLE_MAKEFILE_510,
                use_git=False,
            )
            self.assertEqual(apply_ntsync.apply_ntsync(kdir), "applied")
            self.assertTrue((kdir / "drivers" / "misc" / "ntsync.c").is_file())
            self.assertTrue((kdir / "include" / "uapi" / "linux" / "ntsync.h").is_file())

    def test_apply_ntsync_skips_trees_with_upstream_ntsync(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_str:
            kdir = _init_mock_kernel(
                Path(tmp_str),
                kconfig=SAMPLE_KCONFIG_510.replace("endmenu", "config NTSYNC\n\ttristate \"ntsync\"\nendmenu"),
                makefile=SAMPLE_MAKEFILE_510 + "obj-$(CONFIG_NTSYNC) += ntsync.o\n",
                use_git=True,
            )
            upstream_marker = "/* upstream bouquet/melt or 6.14+ ntsync */\n"
            (kdir / "drivers" / "misc" / "ntsync.c").write_text(upstream_marker, encoding="utf-8")
            (kdir / "include" / "uapi" / "linux" / "ntsync.h").write_text("/* upstream uapi */\n", encoding="utf-8")

            outcome = apply_ntsync.apply_ntsync(kdir)
            self.assertEqual(outcome, "already_present")
            self.assertEqual((kdir / "drivers" / "misc" / "ntsync.c").read_text(encoding="utf-8"), upstream_marker)

    @unittest.skipUnless(shutil.which("git"), "needs git")
    def test_extra_kconfig_ntsync_preset_patches_and_enables_config(self) -> None:
        parsed = dict(ek.parse_extra_kconfig("bbr, ntsync"))
        self.assertEqual(parsed["NTSYNC"], "y")
        self.assertEqual(parsed["TCP_CONG_BBR"], "y")

        with tempfile.TemporaryDirectory() as tmp_str:
            tmp = Path(tmp_str)
            kdir = _init_mock_kernel(
                tmp,
                kconfig=SAMPLE_KCONFIG_66,
                makefile=SAMPLE_MAKEFILE_66,
                use_git=True,
                with_scripts_config=True,
            )
            cfg = tmp / ".config"
            cfg.write_text("# base config\n", encoding="utf-8")

            # Unrelated preset must NOT patch ntsync into the tree
            ek.apply_extra_kconfig(kdir, cfg, "bbr")
            self.assertFalse((kdir / "drivers" / "misc" / "ntsync.c").exists())

            # Requesting ntsync preset auto-patches the tree and enables CONFIG_NTSYNC=y
            applied = ek.apply_extra_kconfig(kdir, cfg, "bbr, ntsync")
            self.assertEqual(dict(applied)["NTSYNC"], "y")
            self.assertTrue((kdir / "drivers" / "misc" / "ntsync.c").is_file())
            self.assertTrue((kdir / "include" / "uapi" / "linux" / "ntsync.h").is_file())
            recorded_args = (tmp / "recorded-config-args.txt").read_text(encoding="utf-8")
            self.assertIn("-e NTSYNC", recorded_args)

            # Raw CONFIG_NTSYNC=m also works cleanly
            ek.apply_extra_kconfig(kdir, cfg, "CONFIG_NTSYNC=m")
            recorded_args = (tmp / "recorded-config-args.txt").read_text(encoding="utf-8")
            self.assertIn("-m NTSYNC", recorded_args)

    def test_audit_kernel_tracks_ntsync_feature(self) -> None:
        summary = audit_kernel.summarize_config_highlights({"NTSYNC": "y", "LTO_CLANG_THIN": "y"})
        self.assertIn("ntsync", summary["features"])
        self.assertEqual(summary["tracked"]["NTSYNC"], "y")


if __name__ == "__main__":
    unittest.main()
