"""Unit tests for Multi-Device Profile Templates & Add-Device Workflow (Patch 0008)."""

from __future__ import annotations

import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import manage_device  # noqa: E402
import validate as validate_mod  # noqa: E402


class TestManageDevice(unittest.TestCase):
    def test_templates_load_cleanly(self) -> None:
        tpls = manage_device.load_device_templates(ROOT / "config" / "device-templates.json")
        for expected in ("sm8450-gki-5.10", "sm8550-gki-5.15", "sm8650-gki-6.1", "generic-gki-6.6", "single-defconfig"):
            self.assertIn(expected, tpls)
            self.assertEqual(tpls[expected]["arch"], "arm64")

    def test_invalid_inputs_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            t = Path(tmp)
            shutil.copytree(ROOT / "config", t / "config")
            with self.assertRaises(manage_device.DeviceToolError):
                manage_device.add_or_update_device(root=t, codename="Bad Name!", template="sm8450-gki-5.10")
            with self.assertRaises(manage_device.DeviceToolError):
                manage_device.add_or_update_device(root=t, codename="peridot", template="nonexistent-tpl")
            with self.assertRaises(manage_device.DeviceToolError):
                manage_device.add_or_update_device(
                    root=t,
                    codename="peridot",
                    template="sm8650-gki-6.1",
                    anykernel_repo="http://insecure.example/ak3.git",
                )

    def test_end_to_end_add_device_syncs_workflows_bot_hub_and_passes_validate(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            t = Path(tmp)
            for sub in ("config", ".github", "ak3", "bot", "docs", "lkm", "patches", "scripts"):
                src = ROOT / sub
                if src.is_dir():
                    shutil.copytree(src, t / sub)

            res = manage_device.add_or_update_device(
                root=t,
                codename="peridot",
                display_name="Poco F6",
                alt_codename="peridotin",
                template="sm8650-gki-6.1",
            )
            self.assertEqual(res["codename"], "peridot")
            self.assertFalse(res["is_update"])

            env_path = t / "config" / "devices" / "peridot.env"
            self.assertTrue(env_path.is_file())
            parsed = {}
            for line in env_path.read_text(encoding="utf-8").splitlines():
                line = line.split("#", 1)[0].strip()
                if "=" in line:
                    k, v = line.split("=", 1)
                    parsed[k.strip()] = v.strip().strip('"')
            self.assertEqual(parsed["ARCH"], "arm64")
            self.assertEqual(parsed["DEVICE_NAME_1"], "peridot")
            self.assertEqual(parsed["DEVICE_NAME_2"], "peridotin")
            self.assertEqual(parsed["DEFCONFIG_SINGLE"], "peridot_defconfig")
            self.assertIn("vendor/peridot_GKI.config", parsed["GKI_FRAGMENTS"])
            self.assertEqual(parsed["SUSFS_BRANCH"], "gki-android14-6.1")

            # Verify all device workflows received 'peridot'
            for wf in manage_device.DEVICE_WORKFLOWS:
                wf_text = (t / ".github" / "workflows" / wf).read_text(encoding="utf-8")
                opts = validate_mod.workflow_choice_options(wf_text, "device")
                self.assertIn("marble", opts, wf)
                self.assertIn("peridot", opts, wf)

            # Verify Bot & Hub updated and pass Node syntax check
            self.assertIn('"peridot"', (t / "bot" / "worker.js").read_text(encoding="utf-8"))
            self.assertIn('"peridot"', (t / "docs" / "app.js").read_text(encoding="utf-8"))
            self.assertIn('value="peridot"', (t / "docs" / "index.html").read_text(encoding="utf-8"))

            n1 = subprocess.run(["node", "--check", str(t / "bot" / "worker.js")], capture_output=True, text=True)
            self.assertEqual(n1.returncode, 0, n1.stderr)
            n2 = subprocess.run(["node", "--check", str(t / "docs" / "app.js")], capture_output=True, text=True)
            self.assertEqual(n2.returncode, 0, n2.stderr)

            # Run scripts/validate.py on the modified temporary repo copy!
            vproc = subprocess.run([sys.executable, str(t / "scripts" / "validate.py")], capture_output=True, text=True)
            self.assertEqual(vproc.returncode, 0, vproc.stderr + vproc.stdout)
            self.assertIn("2 device(s)", vproc.stdout)


if __name__ == "__main__":
    unittest.main()
