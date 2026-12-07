"""Unit tests for the unified Bouquet / Melt workflow and Melt builder script."""

from __future__ import annotations

import json
import re
import subprocess
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
WORKFLOW = ROOT / ".github" / "workflows" / "build-pzqqt.yml"
MELT_SCRIPT = ROOT / "scripts" / "build_melt.sh"
SOURCES = json.loads((ROOT / "config" / "sources.json").read_text(encoding="utf-8"))


class PzqqtWorkflowTests(unittest.TestCase):
    def test_unified_workflow_replaces_split_bouquet_and_melt_files(self) -> None:
        self.assertTrue(WORKFLOW.is_file(), "build-pzqqt.yml must exist")
        self.assertFalse((ROOT / ".github" / "workflows" / "build-bouquet.yml").exists())
        self.assertFalse((ROOT / ".github" / "workflows" / "build-melt.yml").exists())

    def test_workflow_exposes_variant_choice_and_optional_custom_uname(self) -> None:
        text = WORKFLOW.read_text(encoding="utf-8")
        self.assertIn("name: Build Kernel Bouquet / Melt", text)
        self.assertIn("variant:", text)
        self.assertIn("          - bouquet", text)
        self.assertIn("          - melt", text)
        self.assertIn("kernel_name:", text)
        self.assertIn("CUSTOM_LOCALVERSION", text)
        self.assertIn("bouquet_ci", text)
        self.assertIn("Marble-Bouquet", text)
        self.assertIn("melt-rebase-4LazyGoogle", text)
        self.assertIn("Marble-Melt", text)
        self.assertIn("repository: Pzqqt/android_kernel_xiaomi_marble", text)
        self.assertIn("repository: Pzqqt/AnyKernel3", text)

        dispatch_block = re.search(r"(?ms)^  workflow_dispatch:\n    inputs:\n(.*?)(?=^\S|\Z)", text)
        self.assertIsNotNone(dispatch_block)
        inputs = re.findall(r"(?m)^      ([A-Za-z_][A-Za-z0-9_]*):\s*$", dispatch_block.group(1))
        self.assertLessEqual(len(inputs), 25)

    def test_workflow_uses_least_privilege_checksums_compat_and_telegram(self) -> None:
        text = WORKFLOW.read_text(encoding="utf-8")
        self.assertIn("permissions:\n  contents: read", text)
        self.assertIn("  release:\n", text)
        self.assertIn("    permissions:\n      contents: write", text)
        self.assertIn("2b55a30e714fb04e5e54d4952c14942eec8f1af5885bcd119ef32276d2200d72", text)
        self.assertIn("432886341e6099adeb5223427454e9bc0b565f81edfbe2e3387f804611c07e4a", text)
        self.assertIn("sha256sum -c -", text)
        self.assertIn("susfs_compat_fixup:", text)
        self.assertIn("scripts/apply_susfs_compat.py", text)
        self.assertIn("bash ./build_bouquet.sh", text)
        self.assertIn("bash scripts/build_melt.sh", text)
        self.assertIn("python3 ./make_package.py", text)
        self.assertIn("bash scripts/notify_telegram.sh", text)
        self.assertIn("GITHUB_STEP_SUMMARY", text)

    def test_bouquet_stays_outside_sources_and_melt_references_unified_workflow(self) -> None:
        self.assertNotIn("bouquet", SOURCES)
        self.assertIn("build-pzqqt.yml", SOURCES["melt"]["notes"])

    def test_build_melt_script_supports_custom_localversion_and_valid_syntax(self) -> None:
        self.assertTrue(MELT_SCRIPT.is_file(), "scripts/build_melt.sh missing")
        script = MELT_SCRIPT.read_text(encoding="utf-8")
        self.assertIn("CUSTOM_LOCALVERSION", script)
        self.assertIn("--set-str LOCALVERSION", script)
        proc = subprocess.run(
            ["bash", "-n", str(MELT_SCRIPT)],
            capture_output=True,
            text=True,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)


if __name__ == "__main__":
    unittest.main()
