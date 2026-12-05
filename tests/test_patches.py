from __future__ import annotations

import copy
import importlib.util
import json
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def load(name: str, path: str):
    spec = importlib.util.spec_from_file_location(name, ROOT / path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


validate = load("kernel_validate_patches", "scripts/validate.py")


def plan_env(*extra: str) -> dict[str, str]:
    with tempfile.TemporaryDirectory() as tmp:
        out = Path(tmp) / "plan.env"
        done = subprocess.run(
            ["python3", str(ROOT / "scripts" / "plan.py"), "write-plan", "--device", "marble", "--kernel-source", "aospa-shadedark",
             "--manager", "kernelsu", "--build-scope", "image-menu", "--out", str(out), *extra],
            capture_output=True, text=True,
        )
        assert done.returncode == 0, done.stderr
        values = {}
        for line in out.read_text().splitlines():
            key, _, value = line.partition("=")
            values[key] = value.strip("'")
        return values


class PatchesJsonTests(unittest.TestCase):
    def setUp(self) -> None:
        self.patches = json.loads((ROOT / "config" / "patches.json").read_text(encoding="utf-8"))

    def test_plan_keeps_the_values_that_were_hardcoded_before(self) -> None:
        values = plan_env("--susfs", "true", "--nomount", "true")
        self.assertEqual(values["SUSFS_REPO"], "https://gitlab.com/simonpunk/susfs4ksu.git")
        self.assertEqual(values["SUSFS_BRANCH"], "gki-android12-5.10")
        self.assertEqual(values["SUSFS_MANAGER_PATCH"], "kernel_patches/KernelSU/10_enable_susfs_for_ksu.patch")
        self.assertEqual(values["SUSFS_KERNEL_PATCH"], "kernel_patches/50_add_susfs_in_gki-android12-5.10.patch")
        self.assertEqual(values["SUSFS_COPY"], "kernel_patches/fs:fs kernel_patches/include/linux:include/linux")
        self.assertEqual(values["SUSFS_VERSION_HEADER"], "kernel_patches/include/linux/susfs.h")
        self.assertEqual(values["NOMOUNT_REPO"], "https://github.com/maxsteeel/nomount")
        self.assertEqual(values["NOMOUNT_REF"], "dev")
        self.assertEqual(values["NOMOUNT_SETUP"], "kernel/setup.sh")
        self.assertEqual(values["NOMOUNT_LINK"], "fs/nomount")

    def test_the_susfs_branch_input_still_changes_the_kernel_patch_name(self) -> None:
        values = plan_env("--susfs-branch", "gki-android13-5.15", "--nomount-ref", "v1.2")
        self.assertEqual(values["SUSFS_BRANCH"], "gki-android13-5.15")
        self.assertEqual(values["SUSFS_KERNEL_PATCH"], "kernel_patches/50_add_susfs_in_gki-android13-5.15.patch")
        self.assertEqual(values["NOMOUNT_REF"], "v1.2")

    def test_a_branch_without_the_gki_prefix_keeps_the_old_file_name(self) -> None:
        values = plan_env("--susfs-branch", "main")
        self.assertEqual(values["SUSFS_KERNEL_PATCH"], "kernel_patches/50_add_susfs_in_gki-main.patch")

    def test_build_script_has_no_patch_paths_left(self) -> None:
        text = (ROOT / "scripts" / "build.sh").read_text(encoding="utf-8")
        for literal in ("10_enable_susfs_for_ksu.patch\"", "50_add_susfs_in_gki-${", "kernel_patches/fs", "kernel_patches/include", "kernel/setup.sh", "fs/nomount\" 2"):
            self.assertNotIn(literal, text)

    def test_the_shipped_file_is_valid(self) -> None:
        validate.validate_patches(self.patches)

    def test_bad_files_are_refused(self) -> None:
        def broken(change) -> dict:
            data = copy.deepcopy(self.patches)
            change(data)
            return data

        cases = {
            "missing nomount": lambda d: d.pop("nomount"),
            "extra entry": lambda d: d.update(other={}),
            "http repo": lambda d: d["susfs"].update(repo="http://example.org/x.git"),
            "repo with space": lambda d: d["nomount"].update(repo="https://example.org/a b"),
            "branch starts with dash": lambda d: d["susfs"].update(branch="--upload-pack=x"),
            "kernel_patch without {branch}": lambda d: d["susfs"].update(kernel_patch="kernel_patches/50.patch"),
            "path with ..": lambda d: d["susfs"].update(manager_patch="../x.patch"),
            "absolute path": lambda d: d["nomount"].update(setup="/etc/passwd"),
            "copy without colon": lambda d: d["susfs"].update(copy=["kernel_patches/fs"]),
            "empty copy": lambda d: d["susfs"].update(copy=[]),
            "unknown field": lambda d: d["nomount"].update(extra="x"),
        }
        for name, change in cases.items():
            with self.subTest(name=name), self.assertRaises(validate.ValidationError):
                validate.validate_patches(broken(change))


if __name__ == "__main__":
    unittest.main()
