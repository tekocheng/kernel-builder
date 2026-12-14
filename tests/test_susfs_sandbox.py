"""Unit tests for scripts/test_susfs_sandbox.py and sandbox/matrix workflows."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
import susfs_sandbox as tss  # noqa: E402


class SusfsSandboxTests(unittest.TestCase):
    def test_sandbox_markdown_rendering_pass_and_conflict(self) -> None:
        md_ok = tss.render_sandbox_markdown(
            {
                "ok": True,
                "source": "aospa-shadedark",
                "manager": "kernelsu",
                "branch": "gki-android12-5.10",
                "channel": "latest",
                "susfs_sha": "abcdef123456",
                "kernel_result": {"status": "CLEAN", "detail": "applies cleanly"},
                "manager_result": {"status": "AUTO-SYNCED", "detail": "auto-synced to 019a3c0103a8"},
            }
        )
        self.assertIn("(PASS)", md_ok)
        self.assertIn("AUTO-SYNCED", md_ok)

        md_fail = tss.render_sandbox_markdown(
            {
                "ok": False,
                "source": "melt",
                "manager": "kernelsu",
                "branch": "gki-android12-5.10",
                "channel": "latest",
                "susfs_sha": "abcdef123456",
                "kernel_result": {"status": "CONFLICT", "detail": "hunk 2 failed"},
                "manager_result": {"status": "CLEAN", "detail": "ok"},
            }
        )
        self.assertIn("(CONFLICT)", md_fail)
        self.assertIn("hunk 2 failed", md_fail)

    def test_matrix_markdown_rendering(self) -> None:
        md = tss.render_matrix_markdown(
            {
                "channels": [
                    {
                        "channel": "latest",
                        "susfs_commits": {"gki-android12-5.10": "111122223333"},
                        "kernel_rows": [{"target": "aospa-shadedark", "status": "CLEAN", "detail": "ok"}],
                        "manager_rows": [
                            {"branch": "gki-android12-5.10", "manager": "kernelsu", "status": "CLEAN", "detail": "ok"}
                        ],
                    }
                ]
            }
        )
        self.assertIn("Channel: `latest`", md)
        self.assertIn("`aospa-shadedark`", md)
        self.assertIn("`kernelsu`", md)

    def test_sandbox_rejects_unknown_source_or_manager(self) -> None:
        with self.assertRaises(ValueError):
            tss.run_sandbox(source_key="no-such-rom", manager_key="kernelsu")
        with self.assertRaises(ValueError):
            tss.run_sandbox(source_key="aospa-shadedark", manager_key="none")

    def test_workflows_exist_and_wire_sandbox_script(self) -> None:
        sb_wf = (ROOT / ".github" / "workflows" / "test-susfs.yml").read_text(encoding="utf-8")
        mx_wf = (ROOT / ".github" / "workflows" / "compat-matrix.yml").read_text(encoding="utf-8")
        self.assertIn("scripts/susfs_sandbox.py sandbox", sb_wf)
        self.assertIn("scripts/susfs_sandbox.py matrix", mx_wf)

    def test_sandbox_and_matrix_skip_susfs_false_managers(self) -> None:
        import json
        import tempfile
        from unittest import mock

        def fake_clone(_repo: str, branch: str, _ref: str, dest: Path) -> tuple[bool, str, str]:
            suffix = branch[len("gki-") :] if branch.startswith("gki-") else branch
            kp = dest / "kernel_patches" / f"50_add_susfs_in_gki-{suffix}.patch"
            hp = dest / "kernel_patches" / "KernelSU" / "10_enable_susfs_for_ksu.patch"
            kp.parent.mkdir(parents=True, exist_ok=True)
            hp.parent.mkdir(parents=True, exist_ok=True)
            kp.write_text("--- a/x\n+++ b/x\n", encoding="utf-8")
            hp.write_text("--- a/y\n+++ b/y\n", encoding="utf-8")
            return True, "cfa08c385724abcdef", ""

        with tempfile.TemporaryDirectory() as td:
            mgrs = json.loads((ROOT / "config" / "managers.json").read_text(encoding="utf-8"))
            mgrs["nosusfs-ksu"] = {
                "display": "NoSusfsKSU",
                "repo": "example/NoSusfsKSU",
                "ref": "main",
                "setup": "kernel/setup.sh",
                "susfs": False,
            }
            mgrs_path = Path(td) / "managers.json"
            mgrs_path.write_text(json.dumps(mgrs), encoding="utf-8")

            with (
                mock.patch.object(tss.psp, "_clone_susfs_commit", side_effect=fake_clone),
                mock.patch.object(
                    tss.psp,
                    "proof_target_tree",
                    return_value={"target": "aospa-shadedark", "kind": "kernel", "ref": "gki-android12-5.10", "status": "ADAPTED", "detail": "ok"},
                ),
                mock.patch.object(
                    tss.psp,
                    "proof_official_ksu",
                    return_value={"target": "https://github.com/example/NoSusfsKSU.git", "kind": "manager", "ref": "custom-susfs", "status": "CLEAN", "detail": "ok"},
                ) as mock_ksu,
            ):
                res = tss.run_sandbox(
                    source_key="aospa-shadedark",
                    manager_key="nosusfs-ksu",
                    managers_path=mgrs_path,
                )
                self.assertTrue(res["ok"])
                self.assertEqual(res["manager_result"]["status"], "SKIPPED")
                self.assertIn("susfs=false", res["manager_result"]["detail"])
                mock_ksu.assert_not_called()

                # Explicit ksu_ref override forces testing the manager hook even when susfs=false.
                forced = tss.run_sandbox(
                    source_key="aospa-shadedark",
                    manager_key="nosusfs-ksu",
                    ksu_ref_override="custom-susfs",
                    managers_path=mgrs_path,
                )
                self.assertTrue(forced["ok"])
                self.assertEqual(forced["manager_result"]["status"], "CLEAN")
                self.assertEqual(mock_ksu.call_count, 1)

                # Weekly matrix skips susfs=false managers without invoking proof_official_ksu.
                mock_ksu.reset_mock()
                mx = tss.run_matrix(
                    channels=["latest"],
                    sources=["aospa-shadedark"],
                    managers=["nosusfs-ksu"],
                    managers_path=mgrs_path,
                    max_workers=1,
                )
                rows = mx["channels"][0]["manager_rows"]
                self.assertEqual(len(rows), 1)
                self.assertEqual(rows[0]["manager"], "nosusfs-ksu")
                self.assertEqual(rows[0]["status"], "SKIPPED")
                mock_ksu.assert_not_called()


if __name__ == "__main__":
    unittest.main()
