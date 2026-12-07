from __future__ import annotations

import contextlib
import importlib.util
import io
import subprocess
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location("kernel_plan_custom", ROOT / "scripts" / "plan.py")
assert SPEC and SPEC.loader
plan = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(plan)

BERYL_MANIFEST = """<?xml version="1.0" encoding="UTF-8"?>
<manifest>
  <remote name="aosp" fetch="https://android.googlesource.com/" />
  <remote name="clo" fetch="https://git.codelinaro.org/clo/la" />
  <remote name="github" fetch="https://github.com/"/>
  <default remote="clo" revision="kernel.build.lnx.1.0" sync-j="8"/>
  <project name="pa-gr/android_kernel_build" path="kernel_platform/build" remote="github" revision="uvite-xiaomi-sm8450"/>
  <project name="aospa-shadedark/android_kernel_xiaomi_sm8450" path="kernel_platform/xiaomi/sm8450" remote="github" revision="beryl"/>
  <project name="aospa-shadedark/android_kernel_xiaomi_sm8450-modules" path="kernel_platform/xiaomi/sm8450-modules" remote="github" revision="beryl"/>
  <project name="platform/prebuilts/clang/host/linux-x86" path="kernel_platform/prebuilts-master/clang/host/linux-x86" remote="aosp" revision="refs/heads/main-kernel" clone-depth="1" />
</manifest>
"""


def args(**values: str) -> SimpleNamespace:
    base = {"custom_type": "manifest", "custom_source": "", "custom_path": "", "source_ref": ""}
    base.update(values)
    return SimpleNamespace(**base)


class CustomSourceTests(unittest.TestCase):
    def entry(self, **values: str) -> dict:
        return plan.source_entry("custom", args(**values))

    def test_the_template_has_no_location_of_its_own(self) -> None:
        template = plan.SOURCES["custom"]
        for field in ("manifest_repo", "manifest_ref", "repo", "ref"):
            self.assertNotIn(field, template)

    def test_an_empty_custom_source_is_refused(self) -> None:
        for kind in ("manifest", "git"):
            with self.subTest(kind=kind):
                self.assertIn("custom_source is empty", self._fail_entry(custom_type=kind))
        self.assertIn("custom_source is empty", self._fail_entry(custom_path="kernel/sm8450", custom_source="  "))

    def test_manifest_source_with_a_branch(self) -> None:
        entry = self.entry(custom_source="aospa-shadedark/kernel_manifest#beryl-xiaomi-sm8450")
        self.assertEqual(entry["manifest_repo"], "aospa-shadedark/kernel_manifest")
        self.assertEqual(entry["manifest_ref"], "beryl-xiaomi-sm8450")
        self.assertEqual(entry["kernel_path"], "kernel_platform/xiaomi/sm8450")
        self.assertIn("beryl-xiaomi-sm8450", entry["rom"])

    def test_manifest_url_and_kernel_path(self) -> None:
        entry = self.entry(custom_source="https://github.com/me/manifest.git#main", custom_path="kernel/sm8450")
        self.assertEqual(entry["manifest_repo"], "https://github.com/me/manifest.git")
        self.assertEqual(entry["manifest_ref"], "main")
        self.assertEqual(entry["kernel_path"], "kernel/sm8450")

    def test_a_new_manifest_does_not_inherit_the_template_branch(self) -> None:
        self.assertIn("needs a #branch", self._fail_entry(custom_source="me/manifest"))

    def _fail_entry(self, **values: str) -> str:
        stderr = io.StringIO()
        with contextlib.redirect_stderr(stderr), self.assertRaises(SystemExit):
            self.entry(**values)
        return stderr.getvalue()

    def test_git_source(self) -> None:
        entry = self.entry(custom_type="git", custom_source="me/android_kernel_xiaomi_sm8450#lineage-23.2")
        self.assertEqual(entry["fetch"], "git")
        self.assertEqual(entry["repo"], "me/android_kernel_xiaomi_sm8450")
        self.assertEqual(entry["ref"], "lineage-23.2")
        self.assertEqual(entry["kernel_path"], ".")
        for gone in ("manifest_repo", "manifest_ref", "modules_src", "modules_list", "manifest_skip"):
            self.assertNotIn(gone, entry)

    def test_git_source_defaults_to_the_default_branch_and_needs_a_repo(self) -> None:
        self.assertEqual(self.entry(custom_type="git", custom_source="me/kernel")["ref"], "HEAD")
        self.assertIn("custom_source is empty", self._fail_entry(custom_type="git"))

    def test_the_template_is_not_changed_by_a_custom_build(self) -> None:
        before = dict(plan.SOURCES["custom"])
        self.entry(custom_type="git", custom_source="me/kernel#x")
        self.assertEqual(plan.SOURCES["custom"], before)

    def test_unsafe_values_are_refused(self) -> None:
        bad = [
            {"custom_source": "ext::sh -c id"},
            {"custom_source": "--upload-pack=x"},
            {"custom_source": "http://github.com/me/repo"},
            {"custom_source": "https://user:token@github.com/me/repo#main"},
            {"custom_source": "https://github.com/me/repo?x=1#main"},
            {"custom_source": "me/repo with space#main"},
            {"custom_source": "me/repo#-x"},
            {"custom_source": "me/repo#a..b"},
            {"custom_source": "me/repo#$(id)"},
            {"custom_source": "me/repo#main", "custom_path": "../x"},
            {"custom_source": "me/repo#main", "custom_path": "/etc"},
            {"custom_type": "svn", "custom_source": "me/repo#main"},
        ]
        for values in bad:
            with self.subTest(values=values):
                self._fail_entry(**values)

    def test_scp_style_and_ssh_urls_are_allowed(self) -> None:
        self.assertEqual(self.entry(custom_source="git@github.com:me/manifest.git#main")["manifest_repo"], "git@github.com:me/manifest.git")
        self.assertEqual(self.entry(custom_source="ssh://git@example.org/me/manifest#main")["manifest_ref"], "main")

    def test_other_sources_ignore_the_custom_inputs(self) -> None:
        entry = plan.source_entry("lineage", args(custom_source="me/repo#x"))
        self.assertEqual(entry, plan.SOURCES["lineage"])

    def test_beryl_manifest_resolves_to_projects(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            xml = Path(tmp) / "default.xml"
            xml.write_text(BERYL_MANIFEST, encoding="utf-8")
            entry = self.entry(custom_source="aospa-shadedark/kernel_manifest#beryl-xiaomi-sm8450")
            rows = plan.manifest_project_rows(xml, entry["manifest_skip"], entry["kernel_path"], "")
        paths = {path: (url, rev) for url, rev, path in rows}
        self.assertEqual(paths["kernel_platform/xiaomi/sm8450"], ("https://github.com/aospa-shadedark/android_kernel_xiaomi_sm8450.git", "beryl"))
        self.assertNotIn("kernel_platform/prebuilts-master/clang/host/linux-x86", paths)

    def test_write_plan_for_a_custom_manifest_and_a_custom_git_source(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = ["python3", str(ROOT / "scripts" / "plan.py"), "write-plan", "--device", "marble", "--kernel-source", "custom",
                    "--manager", "kernelsu", "--build-scope", "image-menu", "--out", f"{tmp}/plan.env"]
            done = subprocess.run(base + ["--custom-source", "aospa-shadedark/kernel_manifest#beryl-xiaomi-sm8450"], capture_output=True, text=True)
            self.assertEqual(done.returncode, 0, done.stderr)
            text = (Path(tmp) / "plan.env").read_text()
            self.assertIn("SOURCE_KEY=custom\n", text)
            self.assertIn("FETCH=manifest\n", text)
            self.assertIn("MANIFEST_REPO=aospa-shadedark/kernel_manifest\n", text)
            self.assertIn("MANIFEST_REF=beryl-xiaomi-sm8450\n", text)
            done = subprocess.run(base + ["--custom-type", "git", "--custom-source", "me/kernel#main", "--source-ref", "dev"], capture_output=True, text=True)
            self.assertEqual(done.returncode, 0, done.stderr)
            text = (Path(tmp) / "plan.env").read_text()
            self.assertIn("FETCH=git\n", text)
            self.assertIn("KERNEL_REPO=me/kernel\n", text)
            self.assertIn("KERNEL_REF=dev\n", text)  # source_ref still overrides a Git kernel ref
            self.assertIn("MANIFEST_REPO=''\n", text)

    def test_matrix_stops_early_on_a_bad_custom_source(self) -> None:
        done = subprocess.run(
            ["python3", str(ROOT / "scripts" / "plan.py"), "matrix", "--kernel-source", "custom", "--custom-source", "ext::x", "--manager", "kernelsu"],
            capture_output=True, text=True,
        )
        self.assertNotEqual(done.returncode, 0)
        self.assertIn("custom_source", done.stderr)


if __name__ == "__main__":
    unittest.main()
