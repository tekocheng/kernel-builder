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
        for kind in ("susfs", "nomount"):
            self.assertIn(self.patches[kind]["default"], self.patches[kind]["variants"])

    def test_bad_files_are_refused(self) -> None:
        def broken(change) -> dict:
            data = copy.deepcopy(self.patches)
            change(data)
            return data

        cases = {
            "missing nomount": lambda d: d.pop("nomount"),
            "extra entry": lambda d: d.update(other={}),
            "default is not a variant": lambda d: d["susfs"].update(default="nope"),
            "no variants": lambda d: d["nomount"].update(variants={}),
            "variant named off": lambda d: d["susfs"]["variants"].update(off=d["susfs"]["variants"]["official"]),
            "upper-case variant": lambda d: d["susfs"]["variants"].update(Fork=d["susfs"]["variants"]["official"]),
            "http repo": lambda d: d["susfs"]["variants"]["official"].update(repo="http://example.org/x.git"),
            "repo with space": lambda d: d["nomount"]["variants"]["maxsteeel"].update(repo="https://example.org/a b"),
            "branch starts with dash": lambda d: d["susfs"]["variants"]["official"].update(branch="--upload-pack=x"),
            "kernel_patch without {branch}": lambda d: d["susfs"]["variants"]["official"].update(kernel_patch="kernel_patches/50.patch"),
            "path with ..": lambda d: d["susfs"]["variants"]["official"].update(manager_patch="../x.patch"),
            "absolute path": lambda d: d["nomount"]["variants"]["maxsteeel"].update(setup="/etc/passwd"),
            "copy without colon": lambda d: d["susfs"]["variants"]["official"].update(copy=["kernel_patches/fs"]),
            "empty copy": lambda d: d["susfs"]["variants"]["official"].update(copy=[]),
            "unknown field": lambda d: d["nomount"]["variants"]["maxsteeel"].update(extra="x"),
        }
        for name, change in cases.items():
            with self.subTest(name=name), self.assertRaises(validate.ValidationError):
                validate.validate_patches(broken(change))


class VariantAndRefTests(unittest.TestCase):
    def test_susfs_and_nomount_accept_off_on_and_variant_names(self) -> None:
        plan = load("kernel_plan_variants", "scripts/plan.py")
        for value in ("off", "false", "", "OFF", "no"):
            self.assertEqual(plan.patch_variant("susfs", value), "", value)
        for value in ("true", "on", "official", "Official"):
            self.assertEqual(plan.patch_variant("susfs", value), "official", value)
        for value in ("true", "maxsteeel"):
            self.assertEqual(plan.patch_variant("nomount", value), "maxsteeel", value)
        with self.assertRaises(SystemExit):
            plan.patch_variant("susfs", "somefork")

    def test_patch_refs_are_parsed(self) -> None:
        plan = load("kernel_plan_refs", "scripts/plan.py")
        self.assertEqual(plan.parse_patch_refs(""), {"susfs_branch": "", "susfs_ref": "", "nomount_ref": ""})
        self.assertEqual(plan.parse_patch_refs("susfs=gki-android13-5.15#abc123 nomount=v1.2"),
                         {"susfs_branch": "gki-android13-5.15", "susfs_ref": "abc123", "nomount_ref": "v1.2"})
        self.assertEqual(plan.parse_patch_refs("susfs=#abc123")["susfs_ref"], "abc123")
        self.assertEqual(plan.parse_patch_refs("nomount=dev")["susfs_branch"], "")

    def test_bad_patch_refs_are_refused(self) -> None:
        plan = load("kernel_plan_badrefs", "scripts/plan.py")
        for text in ("susfs", "kernel=x", "susfs=a susfs=b", "nomount=-x", "nomount=a..b", "susfs=$(id)", "nomount=a;b", "other=1"):
            with self.subTest(text=text), self.assertRaises(SystemExit):
                plan.parse_patch_refs(text)

    def test_the_plan_uses_the_variant_and_the_refs(self) -> None:
        values = plan_env("--susfs", "official", "--nomount", "maxsteeel", "--patch-refs", "susfs=gki-android13-5.15#abc nomount=v1")
        self.assertEqual(values["SUSFS_VARIANT"], "official")
        self.assertEqual(values["NOMOUNT_VARIANT"], "maxsteeel")
        self.assertEqual(values["SUSFS_BRANCH"], "gki-android13-5.15")
        self.assertEqual(values["SUSFS_REF"], "abc")
        self.assertEqual(values["NOMOUNT_REF"], "v1")
        self.assertEqual(values["SUSFS_KERNEL_PATCH"], "kernel_patches/50_add_susfs_in_gki-android13-5.15.patch")
        off = plan_env("--susfs", "off", "--nomount", "off")
        self.assertEqual((off["ENABLE_SUSFS"], off["ENABLE_NOMOUNT"], off["SUSFS_VARIANT"], off["NOMOUNT_VARIANT"]), ("false", "false", "off", "off"))
        self.assertEqual(off["NOMOUNT_REF"], "dev")  # a disabled patch still carries the default values

    def test_old_true_false_values_still_work(self) -> None:
        values = plan_env("--susfs", "true", "--nomount", "false")
        self.assertEqual((values["ENABLE_SUSFS"], values["ENABLE_NOMOUNT"]), ("true", "false"))

    def test_patch_refs_beat_the_older_arguments(self) -> None:
        values = plan_env("--susfs-branch", "gki-android12-5.10", "--nomount-ref", "old", "--patch-refs", "susfs=gki-android14-6.1 nomount=new")
        self.assertEqual(values["SUSFS_BRANCH"], "gki-android14-6.1")
        self.assertEqual(values["NOMOUNT_REF"], "new")


if __name__ == "__main__":
    unittest.main()
