"""Unit tests for scripts/test_susfs_sandbox.py and sandbox/matrix workflows."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
import test_susfs_sandbox as tss  # noqa: E402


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
        self.assertIn("scripts/test_susfs_sandbox.py sandbox", sb_wf)
        self.assertIn("scripts/test_susfs_sandbox.py matrix", mx_wf)


if __name__ == "__main__":
    unittest.main()
