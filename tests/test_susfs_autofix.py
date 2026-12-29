"""Unit tests for scripts/susfs_autofix.py (official KSU auto-sync & SUSFS auto-rollback)."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
import susfs_autofix as sa  # noqa: E402


def _git(repo: Path, *args: str) -> str:
    env = {
        **os.environ,
        "GIT_AUTHOR_NAME": "Test",
        "GIT_AUTHOR_EMAIL": "test@example.com",
        "GIT_COMMITTER_NAME": "Test",
        "GIT_COMMITTER_EMAIL": "test@example.com",
        "GIT_TERMINAL_PROMPT": "0",
    }
    proc = subprocess.run(["git", *args], cwd=str(repo), capture_output=True, text=True, check=True, env=env)
    return proc.stdout.strip()


def _init_repo(repo: Path) -> None:
    repo.mkdir(parents=True, exist_ok=True)
    _git(repo, "init", "-q")
    _git(repo, "config", "user.name", "Test")
    _git(repo, "config", "user.email", "test@example.com")


def _commit_all(repo: Path, message: str) -> str:
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "--allow-empty", "-m", message)
    return _git(repo, "rev-parse", "HEAD")


def _make_kernel_repo(path: Path) -> Path:
    (path / "fs").mkdir(parents=True, exist_ok=True)
    (path / "fs" / "Makefile").write_text("obj-y += open.o\n", encoding="utf-8")
    (path / "fs" / "open.c").write_text(
        "int do_sys_open(void)\n"
        "{\n"
        "\tint fd = 0;\n"
        "\treturn fd;\n"
        "}\n",
        encoding="utf-8",
    )
    return path


GOOD_KERNEL_PATCH = (
    "diff --git a/fs/open.c b/fs/open.c\n"
    "--- a/fs/open.c\n"
    "+++ b/fs/open.c\n"
    "@@ -1,5 +1,8 @@\n"
    " int do_sys_open(void)\n"
    " {\n"
    " \tint fd = 0;\n"
    "+#ifdef CONFIG_KSU_SUSFS\n"
    "+\tsusfs_open_hook();\n"
    "+#endif\n"
    " \treturn fd;\n"
    " }\n"
)

BROKEN_KERNEL_PATCH = (
    "diff --git a/fs/open.c b/fs/open.c\n"
    "--- a/fs/open.c\n"
    "+++ b/fs/open.c\n"
    "@@ -1,5 +1,5 @@\n"
    " int do_sys_open(void)\n"
    " {\n"
    "-\tint completely_missing_symbol = 999;\n"
    "+\tint replaced = 1;\n"
    " \treturn fd;\n"
    " }\n"
)

GOOD_KSU_HOOK_PATCH = (
    "diff --git a/kernel/sucompat.c b/kernel/sucompat.c\n"
    "--- a/kernel/sucompat.c\n"
    "+++ b/kernel/sucompat.c\n"
    "@@ -1,5 +1,5 @@\n"
    " int ksu_handle_stat(void)\n"
    " {\n"
    "-\tif (!ksu_sucompat_old)\n"
    "+\tif (!ksu_sucompat_old || susfs_is_current_proc_umounted())\n"
    " \t\treturn 0;\n"
    " }\n"
)


class SusfsAutofixTests(unittest.TestCase):
    def _build_ksu_upstream_and_clone(self, root: Path) -> tuple[Path, str, str]:
        origin = root / "ksu-origin"
        _init_repo(origin)
        (origin / "kernel").mkdir(parents=True, exist_ok=True)
        (origin / "kernel" / "Kconfig").write_text("config KSU\n\tbool \"KernelSU\"\n", encoding="utf-8")
        (origin / "kernel" / "sucompat.c").write_text(
            "int ksu_handle_stat(void)\n"
            "{\n"
            "\tif (!ksu_sucompat_old)\n"
            "\t\treturn 0;\n"
            "}\n",
            encoding="utf-8",
        )
        synced_sha = _commit_all(origin, "KSU synced commit")

        # Newer main commit changes the hooked line so official SUSFS hook conflicts on main.
        (origin / "kernel" / "sucompat.c").write_text(
            "int ksu_handle_stat(void)\n"
            "{\n"
            "\tif (!ksu_sucompat_refactored_v2)\n"
            "\t\treturn 0;\n"
            "}\n",
            encoding="utf-8",
        )
        main_sha = _commit_all(origin, "KSU newer main refactor")

        clone = root / "KernelSU"
        subprocess.run(["git", "clone", "-q", "--depth=1", f"file://{origin}", str(clone)], check=True)
        return clone, synced_sha, main_sha

    def _build_susfs_repo(
        self,
        root: Path,
        commits: list[tuple[str, str, str]],
    ) -> tuple[Path, list[str]]:
        """Create a local susfs4ksu repo from ``[(commit_msg, kernel_patch, hook_patch), ...]``."""
        repo = root / "susfs4ksu"
        _init_repo(repo)
        (repo / "kernel_patches" / "KernelSU").mkdir(parents=True, exist_ok=True)
        shas: list[str] = []
        for msg, kpatch, hpatch in commits:
            (repo / "kernel_patches" / "50_add_susfs_in_gki-android12-5.10.patch").write_text(kpatch, encoding="utf-8")
            (repo / "kernel_patches" / "KernelSU" / "10_enable_susfs_for_ksu.patch").write_text(hpatch, encoding="utf-8")
            shas.append(_commit_all(repo, msg))
        return repo, shas

    def test_auto_syncs_official_ksu_from_susfs_commit_message(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            kdir = _make_kernel_repo(root / "kernel")
            ksu_dir, synced_sha, main_sha = self._build_ksu_upstream_and_clone(root)
            susfs_dir, _ = self._build_susfs_repo(
                root,
                [
                    (
                        f"Update SUSFS\nSynced with https://github.com/tiann/KernelSU/commit/{synced_sha}",
                        GOOD_KERNEL_PATCH,
                        GOOD_KSU_HOOK_PATCH,
                    )
                ],
            )
            report = root / "autofix-report.txt"
            ok, state = sa.resolve_susfs_and_ksu(
                kernel_dir=kdir,
                susfs_dir=susfs_dir,
                susfs_branch="gki-android12-5.10",
                manager_dir=ksu_dir,
                manager_repo="tiann/KernelSU",
                patch_config_path=root / "missing-patch.json",
                allow_ksu_sync=True,
                allow_susfs_rollback=True,
                strict_git_apply=True,
                report_out=report,
            )
            self.assertTrue(ok, state)
            self.assertTrue(state["ksu_synced"])
            self.assertEqual(state["orig_ksu_commit"], main_sha)
            self.assertEqual(state["ksu_commit"], synced_sha)
            self.assertEqual(_git(ksu_dir, "rev-parse", "HEAD"), synced_sha)
            self.assertIn("KernelSU auto-sync", report.read_text(encoding="utf-8"))

    def test_respects_disabled_ksu_sync_when_user_pinned_manager_ref(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            kdir = _make_kernel_repo(root / "kernel")
            ksu_dir, synced_sha, main_sha = self._build_ksu_upstream_and_clone(root)
            susfs_dir, _ = self._build_susfs_repo(
                root,
                [
                    (
                        f"Synced with https://github.com/tiann/KernelSU/commit/{synced_sha}",
                        GOOD_KERNEL_PATCH,
                        GOOD_KSU_HOOK_PATCH,
                    )
                ],
            )
            ok, state = sa.resolve_susfs_and_ksu(
                kernel_dir=kdir,
                susfs_dir=susfs_dir,
                susfs_branch="gki-android12-5.10",
                manager_dir=ksu_dir,
                manager_repo="tiann/KernelSU",
                patch_config_path=root / "missing-patch.json",
                allow_ksu_sync=False,
                allow_susfs_rollback=False,
                strict_git_apply=True,
            )
            self.assertFalse(ok)
            self.assertFalse(state["ksu_synced"])
            self.assertEqual(_git(ksu_dir, "rev-parse", "HEAD"), main_sha)

    def test_auto_rolls_back_broken_susfs_latest_tip_to_clean_ancestor(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            kdir = _make_kernel_repo(root / "kernel")
            ksu_dir, synced_sha, _ = self._build_ksu_upstream_and_clone(root)
            susfs_dir, shas = self._build_susfs_repo(
                root,
                [
                    (
                        f"Clean release\nhttps://github.com/tiann/KernelSU/commit/{synced_sha}",
                        GOOD_KERNEL_PATCH,
                        GOOD_KSU_HOOK_PATCH,
                    ),
                    (
                        "WIP broken tip",
                        BROKEN_KERNEL_PATCH,
                        GOOD_KSU_HOOK_PATCH,
                    ),
                ],
            )
            clean_sha, broken_tip = shas[0], shas[1]
            report = root / "autofix-report.txt"
            ok, state = sa.resolve_susfs_and_ksu(
                kernel_dir=kdir,
                susfs_dir=susfs_dir,
                susfs_branch="gki-android12-5.10",
                manager_dir=ksu_dir,
                manager_repo="tiann/KernelSU",
                patch_config_path=root / "missing-patch.json",
                allow_ksu_sync=True,
                allow_susfs_rollback=True,
                strict_git_apply=True,
                report_out=report,
            )
            self.assertTrue(ok, state)
            self.assertTrue(state["susfs_rolled_back"])
            self.assertEqual(state["orig_susfs_commit"], broken_tip)
            self.assertEqual(state["susfs_commit"], clean_sha)
            self.assertEqual(_git(susfs_dir, "rev-parse", "HEAD"), clean_sha)
            self.assertTrue(state["ksu_synced"])
            rep_txt = report.read_text(encoding="utf-8")
            self.assertIn("SUSFS auto-rollback", rep_txt)
            self.assertIn("KernelSU auto-sync", rep_txt)

    def test_falls_back_to_patch_json_stable_pin_when_ancestors_broken(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            kdir = _make_kernel_repo(root / "kernel")
            ksu_dir, synced_sha, _ = self._build_ksu_upstream_and_clone(root)
            susfs_dir, shas = self._build_susfs_repo(
                root,
                [
                    ("Stable clean pin", GOOD_KERNEL_PATCH, GOOD_KSU_HOOK_PATCH),
                    ("Broken 1", BROKEN_KERNEL_PATCH, GOOD_KSU_HOOK_PATCH),
                    ("Broken 2", BROKEN_KERNEL_PATCH, GOOD_KSU_HOOK_PATCH),
                    ("Broken 3", BROKEN_KERNEL_PATCH, GOOD_KSU_HOOK_PATCH),
                ],
            )
            stable_sha = shas[0]
            patch_cfg = root / "patch.json"
            patch_cfg.write_text(
                json.dumps(
                    {
                        "susfs": {
                            "channels": {
                                "stable": {
                                    "ref": stable_sha,
                                    "refs": {"gki-android12-5.10": stable_sha},
                                    "ksu_ref": synced_sha,
                                    "ksu_refs": {"gki-android12-5.10": synced_sha},
                                }
                            }
                        }
                    }
                ),
                encoding="utf-8",
            )
            # max_rollback=1 only walks back 1 ancestor (Broken 2), then must fall back to patch.json stable pin.
            ok, state = sa.resolve_susfs_and_ksu(
                kernel_dir=kdir,
                susfs_dir=susfs_dir,
                susfs_branch="gki-android12-5.10",
                manager_dir=ksu_dir,
                manager_repo="tiann/KernelSU",
                patch_config_path=patch_cfg,
                allow_ksu_sync=True,
                allow_susfs_rollback=True,
                max_rollback=1,
                strict_git_apply=True,
            )
            self.assertTrue(ok, state)
            self.assertTrue(state["susfs_rolled_back"])
            self.assertEqual(state["susfs_commit"], stable_sha)
            self.assertEqual(state["ksu_commit"], synced_sha)

    def test_restores_original_checkouts_when_every_candidate_fails(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            kdir = _make_kernel_repo(root / "kernel")
            ksu_dir, _, main_sha = self._build_ksu_upstream_and_clone(root)
            susfs_dir, shas = self._build_susfs_repo(
                root,
                [
                    ("Broken older", BROKEN_KERNEL_PATCH, GOOD_KSU_HOOK_PATCH),
                    ("Broken tip", BROKEN_KERNEL_PATCH, GOOD_KSU_HOOK_PATCH),
                ],
            )
            tip_sha = shas[1]
            ok, state = sa.resolve_susfs_and_ksu(
                kernel_dir=kdir,
                susfs_dir=susfs_dir,
                susfs_branch="gki-android12-5.10",
                manager_dir=ksu_dir,
                manager_repo="tiann/KernelSU",
                patch_config_path=root / "missing-patch.json",
                allow_ksu_sync=True,
                allow_susfs_rollback=True,
                strict_git_apply=True,
            )
            self.assertFalse(ok)
            self.assertEqual(_git(susfs_dir, "rev-parse", "HEAD"), tip_sha)
            self.assertEqual(_git(ksu_dir, "rev-parse", "HEAD"), main_sha)
            self.assertTrue(state["errors"])

    def test_skips_manager_patch_for_builtin_susfs_managers(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            kdir = _make_kernel_repo(root / "kernel")
            ksu_dir, _, main_sha = self._build_ksu_upstream_and_clone(root)
            susfs_dir, shas = self._build_susfs_repo(
                root,
                [("Clean kernel patch", GOOD_KERNEL_PATCH, BROKEN_KERNEL_PATCH)],
            )
            ok, state = sa.resolve_susfs_and_ksu(
                kernel_dir=kdir,
                susfs_dir=susfs_dir,
                susfs_branch="gki-android12-5.10",
                manager_dir=ksu_dir,
                manager_repo="SukiSU-Nova/SukiSU-Nova",
                skip_manager_patch=True,
                allow_ksu_sync=False,
                allow_susfs_rollback=True,
                strict_git_apply=True,
            )
            self.assertTrue(ok, state)
            self.assertEqual(state["susfs_commit"], shas[0])
            self.assertEqual(_git(ksu_dir, "rev-parse", "HEAD"), main_sha)

    def test_discover_synced_ksu_commits_prefers_last_commit_in_multi_sync_message(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            prev_ksu = "a" * 40
            older1 = "1" * 40
            older2 = "2" * 40
            newest = "3" * 40
            susfs_dir, _ = self._build_susfs_repo(
                root,
                [
                    (
                        f"KernelSU: Sync with upstream\n- See https://github.com/tiann/KernelSU/commit/{prev_ksu}",
                        GOOD_KERNEL_PATCH,
                        GOOD_KSU_HOOK_PATCH,
                    ),
                    (
                        "kernel & KernelSU: Sync with upstream\n\n"
                        f"- See https://github.com/tiann/KernelSU/commit/{older1}\n"
                        f"- See https://github.com/tiann/KernelSU/commit/{older2}\n"
                        f"- See https://github.com/tiann/KernelSU/commit/{newest}\n",
                        GOOD_KERNEL_PATCH,
                        GOOD_KSU_HOOK_PATCH,
                    ),
                ],
            )
            cands = sa.discover_synced_ksu_commits(susfs_dir, "HEAD")
            self.assertEqual(cands, [newest, older2, older1, prev_ksu])


if __name__ == "__main__":
    unittest.main()
