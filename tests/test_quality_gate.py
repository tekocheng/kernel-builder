"""Unit tests for scripts/quality_gate.py and public-channel hold behavior."""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
import quality_gate as qg  # noqa: E402


class QualityGateTests(unittest.TestCase):
    def _write_good_release(self, rdir: Path) -> None:
        rdir.mkdir(parents=True, exist_ok=True)
        (rdir / "marble-aospa-kernelsu-20261212.zip").write_bytes(b"Z" * (2 * 1024 * 1024))
        (rdir / "build-manifest.json").write_text(
            json.dumps(
                {
                    "manager": {"key": "kernelsu"},
                    "features": {"susfs": True, "nomount": True, "droidspaces": False},
                    "build": {"scope": "image-only", "menu_variants": ""},
                }
            ),
            encoding="utf-8",
        )
        (rdir / "kernel-audit.json").write_text(
            json.dumps(
                {
                    "image": {"size_bytes": 42 * 1024 * 1024},
                    "config": {"KSU": "y", "KSU_SUSFS": "y", "NOMOUNT": "y"},
                }
            ),
            encoding="utf-8",
        )
        (rdir / "kmi-check.json").write_text(json.dumps({"ok": True, "summary": "0 broken"}), encoding="utf-8")

    def test_passes_clean_release_within_budget(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            rdir = Path(td) / "release"
            self._write_good_release(rdir)
            rep = qg.evaluate_release_dir(rdir)
            self.assertTrue(rep["passed"], rep)
            self.assertEqual(rep["failures"], [])
            self.assertEqual(rep["warnings"], [])

    def test_blocks_when_image_exceeds_boot_budget_or_feature_missing_or_kmi_broken(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            rdir = Path(td) / "release"
            self._write_good_release(rdir)
            (rdir / "kernel-audit.json").write_text(
                json.dumps(
                    {
                        "image": {"size_bytes": 110 * 1024 * 1024},
                        "config": {"KSU": "y", "KSU_SUSFS": "n", "NOMOUNT": "y"},
                    }
                ),
                encoding="utf-8",
            )
            (rdir / "kmi-check.json").write_text(
                json.dumps({"ok": False, "summary": "3 symbol CRCs changed"}),
                encoding="utf-8",
            )
            rep = qg.evaluate_release_dir(rdir)
            self.assertFalse(rep["passed"])
            joined = "\n".join(rep["failures"])
            self.assertIn("hard boot budget", joined)
            self.assertIn("CONFIG_KSU_SUSFS", joined)
            self.assertIn("KMI guard failed", joined)
            txt = qg.render_admin_text(rep)
            self.assertIn("BLOCKED public release", txt)

    def test_menu_build_does_not_false_positive_on_stock_config_ksu_disabled(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            rdir = Path(td) / "release"
            self._write_good_release(rdir)
            (rdir / "build-manifest.json").write_text(
                json.dumps(
                    {
                        "manager": {"key": "kernelsu,bakasu"},
                        "features": {"susfs": True, "nomount": False},
                        "build": {"scope": "image-menu", "menu_variants": "`kernelsu.p`"},
                    }
                ),
                encoding="utf-8",
            )
            (rdir / "kernel-audit.json").write_text(
                json.dumps(
                    {
                        "image": {"size_bytes": 44 * 1024 * 1024},
                        "config": {"KSU": "n", "KSU_SUSFS": "n"},
                    }
                ),
                encoding="utf-8",
            )
            rep = qg.evaluate_release_dir(rdir)
            self.assertTrue(rep["passed"], rep)


if __name__ == "__main__":
    unittest.main()
