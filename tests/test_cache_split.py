from __future__ import annotations

import contextlib
import importlib.util
import io
import json
import re
import unittest
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location("kernel_plan_cache", ROOT / "scripts" / "plan.py")
assert SPEC and SPEC.loader
plan = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(plan)
WORKFLOW = (ROOT / ".github" / "workflows" / "build-advanced.yml").read_text(encoding="utf-8")


def rows(**overrides: str) -> list[dict]:
    values = dict(kernel_source="aospa-shadedark", manager="kernelsu,kernelsu-next", manager_ref="", toolchain="auto",
                  device="marble", source_ref="", github_output="", build_scope="image-only",
                  custom_type="manifest", custom_source="", custom_path="")
    values.update(overrides)
    output = io.StringIO()
    with contextlib.redirect_stdout(output):
        plan.emit_matrix(SimpleNamespace(**values))
    return json.loads(output.getvalue())["include"]


def step(name: str) -> str:
    match = re.search(rf"      - name: {re.escape(name)}\n(.*?)(?=\n      (?:- name|#)|\Z)", WORKFLOW, re.S)
    assert match, name
    return match.group(1)


class MatrixToolchainTests(unittest.TestCase):
    def test_every_row_names_the_resolved_toolchain(self) -> None:
        for row in rows():
            self.assertEqual(row["toolchain"], plan.SOURCES["aospa-shadedark"]["toolchain"])
            self.assertRegex(row["toolchain_id"], r"^[0-9a-f]{12}$")

    def test_a_chosen_toolchain_wins_over_auto(self) -> None:
        row = rows(toolchain="llvm-slim-23.1.7")[0]
        self.assertEqual(row["toolchain"], "llvm-slim-23.1.7")

    def test_the_id_follows_the_download_settings_only(self) -> None:
        base = {"url": "https://example.org/a.tar.xz", "sha256": "", "max_jobs": 2, "notes": "x"}
        same = plan.toolchain_cache_id({**base, "notes": "other words", "max_jobs": 4})
        self.assertEqual(plan.toolchain_cache_id(base), same)
        self.assertNotEqual(plan.toolchain_cache_id(base), plan.toolchain_cache_id({**base, "url": "https://example.org/b.tar.xz"}))
        self.assertNotEqual(plan.toolchain_cache_id(base), plan.toolchain_cache_id({**base, "sha256": "ab" * 32}))
        self.assertNotEqual(plan.toolchain_cache_id({"git": "g", "branch": "b", "dir": "d1"}), plan.toolchain_cache_id({"git": "g", "branch": "b", "dir": "d2"}))

    def test_the_default_llvm_and_the_slim_llvm_have_their_own_ids(self) -> None:
        ids = {name: plan.toolchain_cache_id(entry) for name, entry in plan.TOOLCHAINS.items()}
        self.assertEqual(len(set(ids.values())), len(ids))


class WorkflowCacheTests(unittest.TestCase):
    def test_the_toolchain_cache_is_keyed_by_the_toolchain_and_not_by_the_scripts(self) -> None:
        text = step("Restore toolchain")
        self.assertIn("path: toolchains/${{ matrix.toolchain }}", text)
        self.assertIn("matrix.toolchain }}-${{ matrix.toolchain_id }}", text)
        self.assertNotIn("hashFiles", text)
        self.assertNotIn("restore-keys", text)
        self.assertNotIn(".ccache", text)

    def test_the_ccache_rolls_forward_per_device_and_source(self) -> None:
        text = step("Restore ccache")
        self.assertIn("if: ${{ inputs.ccache }}", text)
        self.assertIn("/home/runner/.ccache", text)
        self.assertIn("/home/runner/.cache/thinlto", text)
        key = re.search(r"key: (ccache-v2-.*)", text).group(1)
        self.assertIn("github.run_id", key)
        self.assertIn("strategy.job-index", key)
        self.assertIn("inputs.device", key)
        self.assertIn("matrix.source", key)
        self.assertIn("matrix.toolchain", key)
        self.assertNotIn("hashFiles", text)
        prefix = re.search(r"restore-keys: \|\n\s+(ccache-v2-\S+)", text).group(1)
        self.assertTrue(key.startswith(prefix), "the restore prefix must match the start of the key")
        self.assertNotIn("toolchains", text)

    def test_cache_keys_never_hold_the_manager_list(self) -> None:
        # A menu job's manager is "kernelsu,kernelsu-next"; commas are not allowed in a cache key.
        for name in ("Restore toolchain", "Restore ccache"):
            self.assertNotIn("matrix.manager", step(name))

    def test_the_old_combined_cache_is_gone(self) -> None:
        self.assertNotIn("kernel-tools-v2", WORKFLOW)
        self.assertNotIn("Restore toolchain and ccache", WORKFLOW)


if __name__ == "__main__":
    unittest.main()
