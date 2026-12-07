"""Unit tests for the standalone Melt workflow and builder script."""

from __future__ import annotations

import subprocess
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
MELT_WORKFLOW = ROOT / ".github" / "workflows" / "build-melt.yml"
MELT_SCRIPT = ROOT / "scripts" / "build_melt.sh"


class MeltWorkflowTests(unittest.TestCase):
    def test_melt_workflow_exists_and_uses_least_privilege(self) -> None:
        text = MELT_WORKFLOW.read_text(encoding="utf-8")
        self.assertIn("name: Build Kernel Melt", text)
        self.assertIn("melt-rebase-4LazyGoogle", text)
        self.assertIn("Marble-Melt", text)
        self.assertIn("permissions:\n  contents: read", text)
        self.assertIn("  release:\n", text)
        self.assertIn("    permissions:\n      contents: write", text)

    def test_melt_workflow_pins_checksums_and_wires_compat_and_telegram(self) -> None:
        text = MELT_WORKFLOW.read_text(encoding="utf-8")
        self.assertIn("2b55a30e714fb04e5e54d4952c14942eec8f1af5885bcd119ef32276d2200d72", text)
        self.assertIn("432886341e6099adeb5223427454e9bc0b565f81edfbe2e3387f804611c07e4a", text)
        self.assertIn("sha256sum -c -", text)
        self.assertIn("susfs_compat_fixup:", text)
        self.assertIn("scripts/apply_susfs_compat.py", text)
        self.assertIn("scripts/build_melt.sh", text)
        self.assertIn("scripts/notify_telegram.sh", text)
        self.assertIn("GITHUB_STEP_SUMMARY", text)

    def test_build_melt_script_has_valid_bash_syntax(self) -> None:
        self.assertTrue(MELT_SCRIPT.is_file(), "scripts/build_melt.sh missing")
        proc = subprocess.run(
            ["bash", "-n", str(MELT_SCRIPT)],
            capture_output=True,
            text=True,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)


if __name__ == "__main__":
    unittest.main()
