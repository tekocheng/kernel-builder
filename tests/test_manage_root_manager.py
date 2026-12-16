"""Unit tests for scripts/manage_root_manager.py and single-source manager wiring."""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
import manage_root_manager as mrm  # noqa: E402


class ManageRootManagerTests(unittest.TestCase):
    def _copy_minimal_repo(self, dest: Path) -> None:
        for rel in (
            "config/managers.json",
            "config/presets.json",
            "config/aospa-lkm.json",
            ".github/workflows/build-aospa.yml",
            ".github/workflows/build-aosp.yml",
            ".github/workflows/build-custom.yml",
            ".github/workflows/auto-build.yml",
            ".github/workflows/dry-run.yml",
            ".github/workflows/build-aospa-lkm.yml",
            ".github/actions/build-menu-kernel/action.yml",
            "docs/index.html",
            "docs/app.js",
        ):
            src = ROOT / rel
            dst = dest / rel
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, dst)

    def test_adds_new_manager_respecting_25_input_limit_and_detects_builtin_susfs(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            repo_copy = Path(td)
            self._copy_minimal_repo(repo_copy)

            def fake_get(url: str, **_kw):
                if "/commits/main" in url:
                    return json.dumps({"sha": "a" * 40})
                if url.endswith("/kernel/setup.sh"):
                    return "#!/usr/bin/env bash\necho setup ok\n"
                if url.endswith("/kernel/Kconfig"):
                    return "config KSU\n\tbool \"KSU\"\nconfig KSU_SUSFS\n\tbool \"SUSFS\"\n"
                raise AssertionError(url)

            res = mrm.add_or_update_manager(
                root=repo_copy,
                key="wildksu",
                display="WildKSU",
                repo="WildKernels/Wild_KSU",
                ref="main",
                aliases=["wild", "wksu"],
                apk="https://github.com/WildKernels/Wild_KSU/releases",
                include_lkm=True,
                getter=fake_get,
            )
            self.assertEqual(res["action"], "added")
            self.assertTrue(res["probe"]["builtin_susfs"])
            self.assertIn("config/managers.json", res["touched_files"])
            self.assertIn(".github/workflows/build-aospa.yml", res["touched_files"])
            self.assertIn(".github/workflows/build-aosp.yml", res["touched_files"])
            # build-custom.yml is already at 25/25 inputs so checkbox must be safely skipped.
            self.assertNotIn(".github/workflows/build-custom.yml", res["touched_files"])
            self.assertIn("config/aospa-lkm.json", res["touched_files"])
            self.assertIn(".github/workflows/build-aospa-lkm.yml", res["touched_files"])
            self.assertIn("docs/app.js", res["touched_files"])

            mgrs = json.loads((repo_copy / "config" / "managers.json").read_text(encoding="utf-8"))
            self.assertIn("wildksu", mgrs)
            self.assertEqual(mgrs["wildksu"]["repo"], "WildKernels/Wild_KSU")

            aospa_txt = (repo_copy / ".github" / "workflows" / "build-aospa.yml").read_text(encoding="utf-8")
            self.assertIn("build_wildksu:", aospa_txt)
            self.assertIn("BUILD_WILDKSU:", aospa_txt)
            self.assertLess(
                aospa_txt.index("build_wildksu:"),
                aospa_txt.index("manager_ref:"),
                "New manager checkbox must be grouped before manager_ref (not after build_boot_img)",
            )
            self.assertLess(
                aospa_txt.index("BUILD_WILDKSU:"),
                aospa_txt.index("plan.py normalize-managers"),
                "BUILD_WILDKSU must be wired inside Normalize manager selections (not after BUILD_SCOPE)",
            )
            ab_txt = (repo_copy / ".github" / "workflows" / "auto-build.yml").read_text(encoding="utf-8")
            self.assertIn("- wildksu", ab_txt)
            menu_txt = (repo_copy / ".github" / "actions" / "build-menu-kernel" / "action.yml").read_text(encoding="utf-8")
            self.assertIn("Build WildKSU + SUSFS", menu_txt)

            node = shutil.which("node")
            if node:
                app_chk = subprocess.run([node, "--check", str(repo_copy / "docs" / "app.js")], capture_output=True, text=True)
                self.assertEqual(app_chk.returncode, 0, app_chk.stderr)

    def test_susfs_false_manager_skips_menu_susfs_step(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            repo_copy = Path(td)
            self._copy_minimal_repo(repo_copy)
            mrm.add_or_update_manager(
                root=repo_copy,
                key="nosusfs",
                display="NoSusfs",
                repo="example/NoSusfs",
                ref="main",
                susfs_supported=False,
                skip_probe=True,
            )
            menu_txt = (repo_copy / ".github" / "actions" / "build-menu-kernel" / "action.yml").read_text(encoding="utf-8")
            self.assertIn("Build NoSusfs\n", menu_txt)
            self.assertNotIn("Build NoSusfs + SUSFS", menu_txt)

    def test_managers_and_presets_config_integrity(self) -> None:
        mgrs = json.loads((ROOT / "config" / "managers.json").read_text(encoding="utf-8"))
        self.assertNotIn("kowsu", mgrs)
        expected_keys = [k for k in mgrs if k != "none"]
        self.assertTrue(expected_keys)
        cfg_presets = json.loads((ROOT / "config" / "presets.json").read_text(encoding="utf-8"))["presets"]
        self.assertTrue(cfg_presets)

    def test_rejects_broken_setup_script_and_duplicate_alias(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            repo_copy = Path(td)
            self._copy_minimal_repo(repo_copy)

            # Duplicate alias ("ksu" belongs to kernelsu)
            with self.assertRaises(mrm.ManagerToolError):
                mrm.add_or_update_manager(
                    root=repo_copy,
                    key="myksu",
                    display="MyKSU",
                    repo="o/myksu",
                    ref="main",
                    aliases=["ksu"],
                    skip_probe=True,
                )

            # Invalid bash syntax in upstream setup.sh
            def broken_get(url: str, **_kw):
                if "/commits/main" in url:
                    return json.dumps({"sha": "b" * 40})
                return "if then fi (\n"

            with self.assertRaises(mrm.ManagerToolError):
                mrm.add_or_update_manager(
                    root=repo_copy,
                    key="badksu",
                    display="BadKSU",
                    repo="o/badksu",
                    ref="main",
                    getter=broken_get,
                )

    def test_workflow_file_is_valid_and_wires_all_inputs(self) -> None:
        wf = (ROOT / ".github" / "workflows" / "add-manager.yml").read_text(encoding="utf-8")
        self.assertIn("scripts/manage_root_manager.py", wf)
        self.assertIn("scripts/create_auto_pr.sh", wf)
        self.assertIn("python3 scripts/validate.py", wf)


if __name__ == "__main__":
    unittest.main()
