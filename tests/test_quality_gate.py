"""Unit and integration tests for scripts/quality_gate.py using real audit_kernel & check_kmi_symvers schemas."""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
import audit_kernel  # noqa: E402
import check_kmi_symvers  # noqa: E402
import quality_gate as qg  # noqa: E402


class QualityGateTests(unittest.TestCase):
    def _write_real_release(
        self,
        rdir: Path,
        *,
        config_text: str,
        image_size_bytes: int = 52 * 1024 * 1024,
        boot_limit_bytes: int = audit_kernel.DEFAULT_BOOT_PARTITION_LIMIT_BYTES,
        manager_key: str = "kernelsu",
        susfs: bool = True,
        nomount: bool = True,
        scope: str = "image-only",
        menu_variants: str = "",
        kmi_result: dict | None = None,
    ) -> None:
        rdir.mkdir(parents=True, exist_ok=True)
        (rdir / "marble-aospa-shadedark-kernelsu-20261212.zip").write_bytes(b"Z" * (2 * 1024 * 1024))
        (rdir / "build-manifest.json").write_text(
            json.dumps(
                {
                    "manager": {"key": manager_key},
                    "features": {"susfs": susfs, "nomount": nomount, "droidspaces": True},
                    "build": {"scope": scope, "menu_variants": menu_variants},
                }
            ),
            encoding="utf-8",
        )
        cfg_file = rdir.parent / ".config"
        cfg_file.write_text(config_text, encoding="utf-8")
        # Create a sparse file for realistic Image size without burning disk space
        img_file = rdir.parent / "Image"
        with open(img_file, "wb") as fh:
            if image_size_bytes > 0:
                fh.seek(image_size_bytes - 1)
                fh.write(b"\x00")
        audit_payload = audit_kernel.build_kernel_audit(
            config_file=cfg_file,
            image_path=img_file,
            boot_limit_bytes=boot_limit_bytes,
        )
        (rdir / "kernel-audit.json").write_text(json.dumps(audit_payload, indent=2), encoding="utf-8")
        if kmi_result is not None:
            (rdir / "kmi-check.json").write_text(json.dumps(kmi_result, indent=2), encoding="utf-8")

    def test_passes_with_real_audit_kernel_and_kmi_ok_output(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            rdir = root / "release"
            base_sym = root / "symvers_stock"
            var_sym = root / "symvers_ksu"
            base_sym.write_text("0x12345678\tprintk\tvmlinux\tEXPORT_SYMBOL\n", encoding="utf-8")
            var_sym.write_text("0x12345678\tprintk\tvmlinux\tEXPORT_SYMBOL\n0xabcdef01\tksu_sym\tvmlinux\tEXPORT_SYMBOL\n", encoding="utf-8")
            kmi_res = check_kmi_symvers.run_check(base_sym, [("kernelsu", var_sym)])
            kmi_res["summary"] = check_kmi_symvers.summary_line(kmi_res)

            self._write_real_release(
                rdir,
                config_text="CONFIG_LTO_CLANG_FULL=y\nCONFIG_KSU=y\nCONFIG_KSU_SUSFS=y\nCONFIG_NOMOUNT=y\nCONFIG_NTSYNC=y\n",
                image_size_bytes=58 * 1024 * 1024,
                kmi_result=kmi_res,
            )
            rep = qg.evaluate_release_dir(rdir)
            self.assertTrue(rep["passed"], rep)
            self.assertEqual(rep["failures"], [])
            self.assertEqual(rep["warnings"], [])
            checks = {c["check"]: c for c in rep["checks"]}
            self.assertEqual(checks["Boot Budget"]["status"], "PASS")
            self.assertEqual(checks["Feature Verification"]["status"], "PASS")
            self.assertEqual(checks["KMI Symvers"]["status"], "PASS")

    def test_blocks_real_audit_when_feature_dropped_image_over_budget_or_kmi_mismatch(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            rdir = root / "release"
            base_sym = root / "symvers_stock"
            var_sym = root / "symvers_ksu"
            base_sym.write_text("0x12345678\tprintk\tvmlinux\tEXPORT_SYMBOL\n", encoding="utf-8")
            var_sym.write_text("0x99999999\tprintk\tvmlinux\tEXPORT_SYMBOL\n", encoding="utf-8")
            kmi_res = check_kmi_symvers.run_check(base_sym, [("kernelsu", var_sym)])
            kmi_res["summary"] = check_kmi_symvers.summary_line(kmi_res)

            self._write_real_release(
                rdir,
                config_text="CONFIG_KSU=y\n# CONFIG_KSU_SUSFS is not set\nCONFIG_NOMOUNT=y\n",
                image_size_bytes=200 * 1024 * 1024,
                kmi_result=kmi_res,
            )
            rep = qg.evaluate_release_dir(rdir)
            self.assertFalse(rep["passed"])
            joined = "\n".join(rep["failures"])
            self.assertIn("hard boot budget", joined)
            self.assertIn("CONFIG_KSU_SUSFS (got n)", joined)
            self.assertIn("KMI guard failed", joined)
            txt = qg.render_admin_text(rep)
            self.assertIn("BLOCKED public release", txt)

    def test_menu_build_with_real_stock_audit_and_skipped_kmi_passes(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            rdir = root / "release"
            self._write_real_release(
                rdir,
                config_text="# CONFIG_KSU is not set\n# CONFIG_KSU_SUSFS is not set\n",
                image_size_bytes=48 * 1024 * 1024,
                manager_key="kernelsu,bakasu",
                susfs=True,
                nomount=False,
                scope="image-menu",
                menu_variants="`kernelsu.p`",
                kmi_result={"status": "skipped", "reason": "no variants", "summary": "skipped (no variants)"},
            )
            rep = qg.evaluate_release_dir(rdir)
            self.assertTrue(rep["passed"], rep)
            checks = {c["check"]: c for c in rep["checks"]}
            self.assertEqual(checks["KMI Symvers"]["status"], "SKIP")

    def test_soft_warns_when_image_between_warn_and_hard_budget(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            rdir = Path(td) / "release"
            self._write_real_release(
                rdir,
                config_text="CONFIG_KSU=y\nCONFIG_KSU_SUSFS=y\nCONFIG_NOMOUNT=y\n",
                image_size_bytes=110 * 1024 * 1024,
            )
            rep = qg.evaluate_release_dir(rdir)
            self.assertTrue(rep["passed"], rep)
            self.assertEqual(len(rep["warnings"]), 1)
            self.assertIn("soft warning threshold", rep["warnings"][0])


if __name__ == "__main__":
    unittest.main()
