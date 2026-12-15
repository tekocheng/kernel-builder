import os
import subprocess
import tempfile
import unittest
from pathlib import Path

from tests.helpers import read_build_sources

ROOT = Path(__file__).resolve().parents[1]
BUILD = read_build_sources()
KERNEL_PATH = "kernel_platform/xiaomi/sm8450"

# The two helpers are plain functions, so they can be run on their own.
START = BUILD.index("aospa_uname_suffix() {")
END = BUILD.index("fetch_tree() {")
HELPERS = BUILD[START:END]


def run_helper(rows: list[tuple[str, str, str]], call: str, manifest_ref: str = "") -> str:
    with tempfile.TemporaryDirectory() as d:
        release = Path(d)
        lines = [f"{path}\thttps://example.invalid/{path}\t{ref}\t{commit}" for path, ref, commit in rows]
        (release / "project-commits.tsv").write_text("\n".join(lines) + "\n")
        script = f'RELEASE="{release}"\nKERNEL_PATH="{KERNEL_PATH}"\nMANIFEST_REF="{manifest_ref}"\n{HELPERS}\n{call}\n'
        return subprocess.run(["bash", "-c", script], check=True, capture_output=True, text=True).stdout


def official_rows(ref: str = "calcite") -> list[tuple[str, str, str]]:
    return [
        (KERNEL_PATH, ref, "4512be1ce87f" + "0" * 28),
        ("kernel_platform/xiaomi/sm8450-modules", "calcite", "a71cee43" + "1" * 32),
        ("kernel_platform/xiaomi/sm8450-devicetrees", "calcite", "3c821dc3" + "2" * 32),
        ("device/xiaomi/marble-kernel", "calcite", "ffffffff" + "3" * 32),
    ]


class AospaUnameTests(unittest.TestCase):
    def test_suffix_and_name_rebuild_the_official_release_string(self) -> None:
        suffix = run_helper(official_rows(), "aospa_uname_suffix")
        name = run_helper(official_rows(), "aospa_kernel_name")
        self.assertEqual(f"5.10.272-{name}{suffix}"[len("5.10.272"):], "-calcite-4512be1ce8-ma71cee43-d3c821dc3")

    def test_branch_name_loses_its_refs_prefix(self) -> None:
        self.assertEqual(run_helper(official_rows("refs/heads/calcite"), "aospa_kernel_name"), "calcite")

    def test_a_commit_id_is_not_used_as_a_name(self) -> None:
        self.assertEqual(run_helper(official_rows("a" * 40), "aospa_kernel_name"), "")
        self.assertEqual(run_helper(official_rows("4512be1ce87f"), "aospa_kernel_name"), "")

    def test_pinned_commit_id_falls_back_to_manifest_branch_for_rebuilds(self) -> None:
        self.assertEqual(run_helper(official_rows("a" * 40), "aospa_kernel_name", manifest_ref="calcite"), "calcite")
        self.assertEqual(
            run_helper(official_rows("4512be1ce87f"), "aospa_kernel_name", manifest_ref="refs/heads/calcite"),
            "calcite",
        )
        self.assertEqual(run_helper(official_rows("a" * 40), "aospa_kernel_name", manifest_ref="b" * 40), "")

    def test_missing_checkout_gives_no_suffix(self) -> None:
        rows = [row for row in official_rows() if not row[0].endswith("sm8450-devicetrees")]
        self.assertEqual(run_helper(rows, "aospa_uname_suffix"), "")

    def test_empty_project_list_gives_nothing(self) -> None:
        self.assertEqual(run_helper([], "aospa_uname_suffix"), "")

    def test_aospa_kernel_name_detects_android12_kmi_from_upstream_build_sh(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            kdir = Path(td)
            (kdir / "build.sh").write_text(
                'scripts/config --file out/.config \\\n    --set-str LOCALVERSION "-android12-$BRANCH"\n',
                encoding="utf-8",
            )
            release = Path(td) / "release"
            release.mkdir()
            rows = [
                f"{path}\thttps://example.invalid/{path}\t{ref}\t{commit}\n"
                for path, ref, commit in official_rows()
            ]
            (release / "project-commits.tsv").write_text("".join(rows), encoding="utf-8")
            script = (
                f'RELEASE="{release}"\nKERNEL_PATH="{KERNEL_PATH}"\n'
                f'KERNEL_DIR="{kdir}"\nMANIFEST_REF="calcite-xiaomi-sm8450"\n'
                f'{HELPERS}\naospa_kernel_name\n'
            )
            out = subprocess.run(["bash", "-c", script], check=True, capture_output=True, text=True).stdout
            self.assertEqual(out, "android12-calcite")

            # Legacy build.sh without -android12- returns plain branch name
            (kdir / "build.sh").write_text(
                'scripts/config --file out/.config \\\n    --set-str LOCALVERSION "-$BRANCH"\n',
                encoding="utf-8",
            )
            out_legacy = subprocess.run(["bash", "-c", script], check=True, capture_output=True, text=True).stdout
            self.assertEqual(out_legacy, "calcite")

    def test_unknown_style_is_rejected_early(self) -> None:
        result = subprocess.run(["bash", str(ROOT / "scripts" / "build.sh")], env={**os.environ, "USE_UNAME_STYLE": "bogus"}, capture_output=True, text=True)
        self.assertEqual(result.returncode, 1)
        self.assertIn("USE_UNAME_STYLE must be default or aospa", result.stderr)

    def test_build_aospa_workflow_declares_uname_hash_below_kernel_name_and_locks_aospa_style(self) -> None:
        wf = (ROOT / ".github" / "workflows" / "build-aospa.yml").read_text(encoding="utf-8")
        kn_pos = wf.index("      kernel_name:\n")
        uh_pos = wf.index("      uname_hash:\n")
        scope_pos = wf.index("      build_scope:\n")
        self.assertLess(kn_pos, uh_pos)
        self.assertLess(uh_pos, scope_pos)
        block = wf[uh_pos:scope_pos]
        self.assertIn("type: boolean", block)
        self.assertIn("default: true", block)
        self.assertIn("USE_UNAME_HASH: ${{ inputs.uname_hash }}", wf)
        self.assertIn('USE_UNAME_STYLE: "aospa"', wf)


if __name__ == "__main__":
    unittest.main()
