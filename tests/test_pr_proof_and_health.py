"""Unit tests for Commit 4: proof_susfs_pr.py, check_nomount_and_managers.py, and patch autofix."""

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
import check_nomount_and_managers as cnm  # noqa: E402
import check_patch_conflicts as cpc  # noqa: E402
import proof_susfs_pr as psp  # noqa: E402


def _init_git(path: Path) -> None:
    path.mkdir(parents=True, exist_ok=True)
    env = {
        **os.environ,
        "GIT_AUTHOR_NAME": "T",
        "GIT_AUTHOR_EMAIL": "t@e.com",
        "GIT_COMMITTER_NAME": "T",
        "GIT_COMMITTER_EMAIL": "t@e.com",
    }
    subprocess.run(["git", "init", "-q"], cwd=str(path), check=True, env=env)
    subprocess.run(["git", "config", "user.name", "T"], cwd=str(path), check=True, env=env)
    subprocess.run(["git", "config", "user.email", "t@e.com"], cwd=str(path), check=True, env=env)


def _commit(path: Path, msg: str) -> str:
    env = {
        **os.environ,
        "GIT_AUTHOR_NAME": "T",
        "GIT_AUTHOR_EMAIL": "t@e.com",
        "GIT_COMMITTER_NAME": "T",
        "GIT_COMMITTER_EMAIL": "t@e.com",
    }
    subprocess.run(["git", "add", "-A"], cwd=str(path), check=True, env=env)
    subprocess.run(["git", "commit", "-q", "-m", msg], cwd=str(path), check=True, env=env)
    return subprocess.run(["git", "rev-parse", "HEAD"], cwd=str(path), capture_output=True, text=True, check=True).stdout.strip()


class ProofAndHealthTests(unittest.TestCase):
    def test_nomount_stable_detects_newer_tag_and_validates_setup_sh(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "patch.json"
            p.write_text(
                json.dumps(
                    {
                        "nomount": {
                            "repo": "https://github.com/maxsteeel/nomount",
                            "default": "dev",
                            "channels": {"dev": {"ref": "dev"}, "stable": {"ref": "v2.3.1"}},
                        }
                    }
                ),
                encoding="utf-8",
            )

            def fake_get(url: str, **_kw):
                if url.endswith("/releases/latest"):
                    return json.dumps({"tag_name": "v2.4.0", "published_at": "2026-12-12T00:00:00Z"})
                if url.endswith("/kernel/setup.sh"):
                    return "#!/usr/bin/env bash\necho ok\n"
                raise AssertionError(url)

            info = cnm.check_nomount_stable(p, getter=fake_get)
            self.assertTrue(info["has_update"], info)
            self.assertEqual(info["latest"], "v2.4.0")
            self.assertTrue(info["setup_valid"])
            self.assertTrue(cnm.apply_nomount_update(p, "v2.4.0"))
            self.assertEqual(json.loads(p.read_text())["nomount"]["channels"]["stable"]["ref"], "v2.4.0")

    def test_nomount_stable_rejects_broken_setup_sh_syntax(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "patch.json"
            p.write_text(
                json.dumps({"nomount": {"repo": "maxsteeel/nomount", "channels": {"stable": {"ref": "v2.3.1"}}}}),
                encoding="utf-8",
            )

            def fake_get(url: str, **_kw):
                if url.endswith("/releases/latest"):
                    return json.dumps({"tag_name": "v2.5.0"})
                return "if then fi (\n"

            info = cnm.check_nomount_stable(p, getter=fake_get)
            self.assertFalse(info["has_update"])
            self.assertFalse(info["setup_valid"])
            self.assertIn("bash -n", info["error"])

    def test_managers_health_reports_ok_and_broken_upstreams(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            mgrs = Path(td) / "managers.json"
            mgrs.write_text(
                json.dumps(
                    {
                        "none": {"display": "None"},
                        "good": {"display": "GoodSU", "repo": "o/good", "ref": "main", "setup": "kernel/setup.sh"},
                        "bad": {"display": "BadSU", "repo": "o/bad", "ref": "gone", "setup": "kernel/setup.sh"},
                    }
                ),
                encoding="utf-8",
            )

            def fake_get(url: str, **_kw):
                if "o/good/commits/main" in url:
                    return json.dumps({"sha": "a" * 40})
                if "o/good/main/kernel/setup.sh" in url:
                    return "#!/usr/bin/env bash\necho ok\n"
                raise RuntimeError("HTTP 404 Not Found")

            rows = cnm.check_managers_health(mgrs, getter=fake_get)
            by_key = {r["key"]: r for r in rows}
            self.assertEqual(by_key["good"]["status"], "OK")
            self.assertEqual(by_key["bad"]["status"], "BROKEN")
            self.assertIn("404", by_key["bad"]["detail"])

    def test_retire_upstream_and_refresh_drifted_local_patches(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            repo = root / "kernel"
            _init_git(repo)
            (repo / "fs").mkdir(parents=True)
            # File already has patch A applied, and drifted outer context for patch B.
            (repo / "fs" / "a.c").write_text("int a = 1;\nint upstreamed = 2;\nint b = 3;\n", encoding="utf-8")
            (repo / "fs" / "b.c").write_text(
                "void f(void) {\n\tint new_outer = 1;\n\tint anchor = 2;\n\treturn;\n\tint new_tail = 3;\n}\n",
                encoding="utf-8",
            )
            _commit(repo, "init")

            pdir = root / "patches"
            (pdir / "lineage").mkdir(parents=True)
            p_up = pdir / "lineage" / "01-up.patch"
            p_up.write_text(
                "diff --git a/fs/a.c b/fs/a.c\n--- a/fs/a.c\n+++ b/fs/a.c\n@@ -1,2 +1,3 @@\n int a = 1;\n+int upstreamed = 2;\n int b = 3;\n",
                encoding="utf-8",
            )
            p_drift = pdir / "lineage" / "02-drift.patch"
            p_drift.write_text(
                "diff --git a/fs/b.c b/fs/b.c\n--- a/fs/b.c\n+++ b/fs/b.c\n"
                "@@ -1,5 +1,6 @@\n void f(void) {\n \tint old_outer = 0;\n \tint anchor = 2;\n+\tint added = 9;\n \treturn;\n \tint old_tail = 0;\n }\n",
                encoding="utf-8",
            )

            res = cpc.check_patches_on_repo(repo, [p_up, p_drift], patches_root=pdir, refresh_drifted=True)
            self.assertEqual(res[0]["status"], "already-upstream")
            self.assertEqual(res[1]["status"], "refreshed")
            self.assertIn("new_outer", p_drift.read_text(encoding="utf-8"))

            retired = cpc.retire_upstream_local_patches(pdir, [{"source": "lineage", "results": res}])
            self.assertEqual(retired, ["lineage/01-up.patch"])
            self.assertFalse(p_up.exists())
            self.assertTrue(p_drift.exists())

    def test_proof_markdown_renders_pass_and_conflict(self) -> None:
        md = psp.render_proof_markdown(
            True,
            [
                {
                    "branch": "gki-android12-5.10",
                    "rows": [
                        {"target": "tiann/KernelSU", "kind": "manager", "ref": "019a3c0103a8", "status": "CLEAN", "detail": "ok"},
                        {"target": "aospa-shadedark", "kind": "kernel", "ref": "calcite", "status": "ADAPTED", "detail": "compat v2"},
                    ],
                }
            ],
        )
        self.assertIn("PASS", md)
        self.assertIn("tiann/KernelSU", md)
        self.assertIn("ADAPTED", md)


if __name__ == "__main__":
    unittest.main()
