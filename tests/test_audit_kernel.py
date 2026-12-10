#!/usr/bin/env python3
"""Unit tests for scripts/audit_kernel.py."""

from __future__ import annotations

import json
import subprocess
import sys
import tarfile
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
import audit_kernel as ak  # noqa: E402


class AuditKernelTests(unittest.TestCase):
    def test_audit_reads_image_tarballs_and_config_highlights(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_str:
            tmp = Path(tmp_str)
            img = tmp / "Image"
            img.write_bytes(b"\x00" * (4 * 1024 * 1024))

            cfg = tmp / ".config"
            cfg.write_text(
                "\n".join(
                    [
                        "CONFIG_LTO_CLANG_THIN=y",
                        "CONFIG_CFI_CLANG=y",
                        "CONFIG_SHADOW_CALL_STACK=y",
                        "CONFIG_KSU=y",
                        "CONFIG_KSU_SUSFS=y",
                        "# CONFIG_NOMOUNT is not set",
                        'CONFIG_DEFAULT_TCP_CONG="bbr"',
                        "CONFIG_TCP_CONG_BBR=y",
                        "CONFIG_WIREGUARD=y",
                        "CONFIG_ZRAM=y",
                    ]
                )
                + "\n",
                encoding="utf-8",
            )

            mod_a = tmp / "wlan.ko"
            mod_b = tmp / "audio.ko"
            mod_a.write_bytes(b"ko")
            mod_b.write_bytes(b"ko")
            mod_tar = tmp / "modules.tar.gz"
            with tarfile.open(mod_tar, "w:gz") as tf:
                tf.add(mod_a, arcname="wlan.ko")
                tf.add(mod_b, arcname="audio.ko")

            dtb_file = tmp / "ukee.dtb"
            dtb_file.write_bytes(b"dtb")
            dtb_tar = tmp / "dtbs.tar.gz"
            with tarfile.open(dtb_tar, "w:gz") as tf:
                tf.add(dtb_file, arcname="ukee.dtb")

            out_json = tmp / "kernel-audit.json"
            proc = subprocess.run(
                [
                    sys.executable,
                    str(ROOT / "scripts" / "audit_kernel.py"),
                    "--config-file",
                    str(cfg),
                    "--image",
                    str(img),
                    "--modules-tar",
                    str(mod_tar),
                    "--dtbs-tar",
                    str(dtb_tar),
                    "--output",
                    str(out_json),
                ],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(proc.returncode, 0, proc.stderr)
            data = json.loads(out_json.read_text(encoding="utf-8"))
            self.assertEqual(data["image_name"], "Image")
            self.assertEqual(data["image_size_bytes"], 4 * 1024 * 1024)
            self.assertEqual(data["modules_count"], 2)
            self.assertEqual(data["dtbs_count"], 1)
            self.assertEqual(data["config"]["lto"], "thin")
            self.assertEqual(data["config"]["cfi"], "y")
            self.assertEqual(data["config"]["ksu"], "y")
            self.assertEqual(data["config"]["susfs"], "y")
            self.assertEqual(data["config"]["tcp_cong"], "bbr")
            self.assertIn("wireguard", data["config"]["features"])
            self.assertIn("Image 4.00 MiB", data["summary"])
            self.assertIn("2 .ko", data["summary"])
            self.assertIn("LTO=thin", data["summary"])
            self.assertIn("KSU=y", data["summary"])
            self.assertIn("SUSFS=y", data["summary"])
            self.assertIn("TCP=bbr", data["summary"])

    def test_audit_counts_modules_and_dtbs_from_directories(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_str:
            tmp = Path(tmp_str)
            mdir = tmp / "vendor_boot_modules"
            ddir = tmp / "devicetree"
            mdir.mkdir()
            ddir.mkdir()
            (mdir / "a.ko").write_bytes(b"1")
            (mdir / "b.ko").write_bytes(b"2")
            (mdir / "modules.dep").write_text("", encoding="utf-8")
            (ddir / "ukee.dtb").write_bytes(b"d")

            data = ak.build_kernel_audit(modules_dirs=[mdir], dtbs_dirs=[ddir])
            self.assertEqual(data["modules_count"], 2)
            self.assertEqual(data["dtbs_count"], 1)
            self.assertEqual(data["summary"], "2 .ko · 1 dtb")

    def test_audit_menu_patches_omits_variant_ksu_flag_on_stock_base_image(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_str:
            tmp = Path(tmp_str)
            img = tmp / "Image_stock"
            img.write_bytes(b"\x00" * (2 * 1024 * 1024))
            cfg = tmp / ".config"
            cfg.write_text("CONFIG_LTO_CLANG_THIN=y\nCONFIG_KSU=y\nCONFIG_KSU_SUSFS=y\n", encoding="utf-8")
            pdir = tmp / "bs_patches"
            pdir.mkdir()
            (pdir / "kernelsu.p").write_bytes(b"p" * 4096)
            (pdir / "kernelsu-susfs.p").write_bytes(b"s" * 8192)

            data = ak.build_kernel_audit(config_file=cfg, image_path=img, patch_dir=pdir)
            self.assertEqual(len(data["menu_patches"]), 2)
            self.assertIn("Image 2.00 MiB", data["summary"])
            self.assertIn("2 menu diff(s) (12 KiB)", data["summary"])
            self.assertIn("LTO=thin", data["summary"])
            self.assertNotIn("KSU=y", data["summary"])

    def test_audit_reports_boot_budget_warnings_and_new_features(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_str:
            tmp = Path(tmp_str)
            img = tmp / "Image"
            img.write_bytes(b"\x00" * (3 * 1024 * 1024))
            cfg = tmp / ".config"
            cfg.write_text(
                "\n".join(
                    [
                        "CONFIG_LTO_CLANG_THIN=y",
                        "CONFIG_KSU_SUSFS=y",
                        "# CONFIG_KSU is not set",
                        "CONFIG_NTSYNC=y",
                        "CONFIG_LRU_GEN=y",
                        "CONFIG_LRU_GEN_ENABLED=y",
                        "CONFIG_INPUT_UINPUT=y",
                        "CONFIG_UHID=y",
                    ]
                )
                + "\n",
                encoding="utf-8",
            )

            # Force small boot limit (2 MiB) so 3 MiB Image triggers budget warning
            data = ak.build_kernel_audit(
                config_file=cfg,
                image_path=img,
                boot_limit_bytes=2 * 1024 * 1024,
            )
            self.assertFalse(data["boot_budget"]["within_budget"])
            self.assertEqual(data["boot_budget"]["image_percent"], 150.0)
            self.assertTrue(any("exceeds boot partition limit" in w for w in data["warnings"]))
            self.assertTrue(any("without CONFIG_KSU" in w for w in data["warnings"]))
            self.assertIn("NTSYNC=y", data["summary"])
            self.assertIn("MGLRU=y", data["summary"])
            for feat in ("ntsync", "mglru", "uinput", "uhid"):
                self.assertIn(feat, data["config"]["features"])

    def test_audit_mglru_requires_lru_gen_enabled_and_recognizes_lto_clang_none(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_str:
            tmp = Path(tmp_str)
            cfg = tmp / ".config"
            cfg.write_text(
                "\n".join(
                    [
                        "CONFIG_LTO_CLANG_NONE=y",
                        "CONFIG_LRU_GEN=y",
                        "# CONFIG_LRU_GEN_ENABLED is not set",
                    ]
                )
                + "\n",
                encoding="utf-8",
            )
            data = ak.build_kernel_audit(config_file=cfg)
            self.assertEqual(data["config"]["lto"], "none")
            self.assertIn("LTO=none", data["summary"])
            self.assertEqual(data["config"]["tracked"].get("LTO_CLANG_NONE"), "y")
            self.assertNotIn("mglru", data["config"]["features"])
            self.assertNotIn("MGLRU=y", data["summary"])


if __name__ == "__main__":
    unittest.main()
