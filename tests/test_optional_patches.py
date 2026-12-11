#!/usr/bin/env python3
"""Unit tests for config/optional-patches.json and scripts/apply_optional_patches.py."""

from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
import apply_optional_patches as aop  # noqa: E402


class OptionalPatchesTests(unittest.TestCase):
    def test_shipped_registry_loads_and_matches_ntsync(self) -> None:
        registry = aop.load_optional_patches()
        self.assertIn("ntsync", registry)
        self.assertEqual(registry["ntsync"]["triggers"], ["NTSYNC"])
        self.assertEqual(registry["ntsync"]["handler"], "ntsync")
        self.assertTrue((ROOT / registry["ntsync"]["patch"]).is_file())

        matched = aop.matching_optional_patches([("TCP_CONG_BBR", "y"), ("NTSYNC", "y")], registry)
        self.assertEqual([k for k, _ in matched], ["ntsync"])
        self.assertEqual(aop.matching_optional_patches([("NTSYNC", "n")], registry), [])

    def test_declarative_optional_patch_applies_wires_and_skips_idempotently(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            patch_dir = root / "patches" / "optional"
            patch_dir.mkdir(parents=True)
            patch_file = patch_dir / "demo.patch"
            patch_file.write_text(
                "diff --git a/drivers/misc/demo_feat.c b/drivers/misc/demo_feat.c\n"
                "new file mode 100644\n"
                "--- /dev/null\n"
                "+++ b/drivers/misc/demo_feat.c\n"
                "@@ -0,0 +1,2 @@\n"
                "+/* demo feature */\n"
                "+int demo_feat(void) { return 0; }\n",
                encoding="utf-8",
            )
            reg_file = root / "optional-patches.json"
            reg_file.write_text(
                json.dumps(
                    {
                        "demo_feat": {
                            "description": "Demo declarative feature patch",
                            "triggers": ["CONFIG_DEMO_FEAT"],
                            "patch": "patches/optional/demo.patch",
                            "detect_files": ["drivers/misc/demo_feat.c"],
                            "kconfig_wire": {
                                "file": "drivers/misc/Kconfig",
                                "marker": "config DEMO_FEAT",
                                "anchor": "endmenu",
                                "snippet": 'config DEMO_FEAT\n\tbool "Demo feature"\n',
                            },
                            "makefile_wire": {
                                "file": "drivers/misc/Makefile",
                                "marker": "CONFIG_DEMO_FEAT",
                                "line": "obj-$(CONFIG_DEMO_FEAT) += demo_feat.o",
                            },
                        }
                    }
                ),
                encoding="utf-8",
            )

            kdir = root / "kernel"
            (kdir / "drivers" / "misc").mkdir(parents=True)
            (kdir / "drivers" / "misc" / "Kconfig").write_text('menu "Misc"\nendmenu\n', encoding="utf-8")
            (kdir / "drivers" / "misc" / "Makefile").write_text("obj-y += existing.o\n", encoding="utf-8")

            outcomes1 = aop.apply_requested_optional_patches(
                kdir, [("DEMO_FEAT", "y")], registry_file=reg_file, root=root
            )
            self.assertEqual(outcomes1, [("demo_feat", "applied")])
            self.assertTrue((kdir / "drivers" / "misc" / "demo_feat.c").is_file())
            self.assertIn("config DEMO_FEAT", (kdir / "drivers" / "misc" / "Kconfig").read_text(encoding="utf-8"))
            self.assertIn("obj-$(CONFIG_DEMO_FEAT) += demo_feat.o", (kdir / "drivers" / "misc" / "Makefile").read_text(encoding="utf-8"))

            # Re-running must detect files and stay idempotent
            outcomes2 = aop.apply_requested_optional_patches(
                kdir, [("DEMO_FEAT", "y")], registry_file=reg_file, root=root
            )
            self.assertEqual(outcomes2, [("demo_feat", "already_present")])
            self.assertEqual(
                (kdir / "drivers" / "misc" / "Makefile").read_text(encoding="utf-8").count("CONFIG_DEMO_FEAT"),
                1,
            )

    def test_rejects_unsafe_paths_and_unknown_handlers(self) -> None:
        with self.assertRaises(aop.OptionalPatchError):
            aop.validate_registry_data(
                {
                    "bad": {
                        "description": "Escape attempt",
                        "triggers": ["FOO"],
                        "patch": "patches/optional/../../etc/passwd",
                    }
                },
                check_files=False,
            )
        with self.assertRaises(aop.OptionalPatchError):
            aop.validate_registry_data(
                {
                    "bad": {
                        "description": "Unknown handler",
                        "triggers": ["FOO"],
                        "patch": "patches/optional/foo.patch",
                        "handler": "nonexistent",
                    }
                },
                check_files=False,
            )

    def test_cli_list_prints_ntsync(self) -> None:
        proc = subprocess.run(
            [sys.executable, str(ROOT / "scripts" / "apply_optional_patches.py"), "--list"],
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("ntsync\tNTSYNC\tpatches/optional/ntsync.patch", proc.stdout)

    def test_check_patch_conflicts_prechecks_optional_ntsync_and_rolls_back(self) -> None:
        import check_patch_conflicts as cpc

        registry = aop.load_optional_patches()
        with tempfile.TemporaryDirectory() as td:
            repo = Path(td) / "kernel"
            (repo / "drivers" / "misc").mkdir(parents=True)
            (repo / "drivers" / "misc" / "Kconfig").write_text('menu "Misc devices"\nendmenu\n', encoding="utf-8")
            (repo / "drivers" / "misc" / "Makefile").write_text("obj-y += dummy.o\n", encoding="utf-8")
            subprocess.run(["git", "init", "-q", str(repo)], check=True)
            subprocess.run(["git", "-C", str(repo), "add", "."], check=True)
            subprocess.run(
                ["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "-m", "init"],
                check=True,
            )

            res_clean = cpc.check_optional_patches_on_repo(repo, registry, root=ROOT)
            self.assertEqual(len(res_clean), 1)
            self.assertEqual(res_clean[0]["status"], "clean")
            self.assertEqual(res_clean[0]["patch"], "optional/ntsync.patch")
            # Repo must be rolled back cleanly
            self.assertFalse((repo / "drivers" / "misc" / "ntsync.c").exists())

            # When tree already carries ntsync upstream, report already-upstream
            (repo / "drivers" / "misc" / "ntsync.c").write_text("// upstream\n", encoding="utf-8")
            (repo / "include" / "uapi" / "linux").mkdir(parents=True)
            (repo / "include" / "uapi" / "linux" / "ntsync.h").write_text("// upstream\n", encoding="utf-8")
            res_up = cpc.check_optional_patches_on_repo(repo, registry, root=ROOT)
            self.assertEqual(res_up[0]["status"], "already-upstream")

    def test_unified_patch_applies_inside_non_git_subdir_of_parent_git_repo(self) -> None:
        # Regression: git apply inside a non-git subdir of a parent git repo exits 0
        # with "Skipped patch" without touching any file. _apply_unified_patch must
        # only invoke git apply when (kernel_dir / ".git").exists() and fall back to patch -p1.
        with tempfile.TemporaryDirectory() as td:
            parent_repo = Path(td) / "builder"
            parent_repo.mkdir()
            subprocess.run(["git", "init", "-q", str(parent_repo)], check=True)

            kdir = parent_repo / "src" / "kernel"
            (kdir / "drivers" / "misc").mkdir(parents=True)
            (kdir / "drivers" / "misc" / "hello.c").write_text("int hello(void) { return 1; }\n", encoding="utf-8")

            patch_file = parent_repo / "demo.patch"
            patch_file.write_text(
                "diff --git a/drivers/misc/hello.c b/drivers/misc/hello.c\n"
                "--- a/drivers/misc/hello.c\n"
                "+++ b/drivers/misc/hello.c\n"
                "@@ -1 +1 @@\n"
                "-int hello(void) { return 1; }\n"
                "+int hello(void) { return 42; }\n",
                encoding="utf-8",
            )

            status1 = aop._apply_unified_patch(kdir, patch_file)
            self.assertEqual(status1, "applied")
            self.assertIn("return 42;", (kdir / "drivers" / "misc" / "hello.c").read_text(encoding="utf-8"))

            status2 = aop._apply_unified_patch(kdir, patch_file)
            self.assertEqual(status2, "already_present")

    def test_check_patch_conflicts_cleans_clones_between_sources_and_supports_sha_refs(self) -> None:
        import check_patch_conflicts as cpc

        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            seed = tmp / "seed"
            seed.mkdir()
            (seed / "drivers" / "misc").mkdir(parents=True)
            (seed / "drivers" / "misc" / "Kconfig").write_text('menu "Misc"\nendmenu\n', encoding="utf-8")
            (seed / "drivers" / "misc" / "Makefile").write_text("obj-y += dummy.o\n", encoding="utf-8")
            subprocess.run(["git", "init", "-q", "-b", "main", str(seed)], check=True)
            subprocess.run(["git", "-C", str(seed), "add", "."], check=True)
            subprocess.run(
                ["git", "-C", str(seed), "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "-m", "init"],
                check=True,
            )
            head_sha = subprocess.check_output(["git", "-C", str(seed), "rev-parse", "HEAD"], text=True).strip()

            bare = tmp / "remote.git"
            subprocess.run(["git", "clone", "--bare", "-q", str(seed), str(bare)], check=True)

            sources_json = tmp / "sources.json"
            sources_json.write_text(
                json.dumps(
                    {
                        "src_branch": {"fetch": "git", "repo": f"file://{bare}", "ref": "refs/heads/main"},
                        "src_sha": {"fetch": "git", "repo": f"file://{bare}", "ref": head_sha},
                    }
                ),
                encoding="utf-8",
            )
            patches_dir = tmp / "patches"
            patches_dir.mkdir()

            observed_clone_counts: list[int] = []
            orig_opt = cpc.check_optional_patches_on_repo

            def spy_opt(repo_dir: Path, opt_reg: dict, *, root: Path = ROOT) -> list[dict[str, str]]:
                siblings = [p for p in repo_dir.parent.iterdir() if p.is_dir() and not p.name.startswith("manifest-")]
                observed_clone_counts.append(len(siblings))
                return orig_opt(repo_dir, opt_reg, root=root)

            cpc.check_optional_patches_on_repo = spy_opt
            try:
                has_conflicts, reports = cpc.run_check(
                    patches_dir,
                    sources_json,
                    only_sources=["src_branch", "src_sha"],
                    optional_registry=ROOT / "config" / "optional-patches.json",
                    root=ROOT,
                )
            finally:
                cpc.check_optional_patches_on_repo = orig_opt

            self.assertFalse(has_conflicts, reports)
            self.assertEqual(len(reports), 2)
            # Only 1 kernel checkout may exist at a time (previous clone deleted before next clone)
            self.assertEqual(observed_clone_counts, [1, 1])
            for rep in reports:
                self.assertEqual(rep["head"], head_sha[:12])
                self.assertEqual(rep["results"][0]["status"], "clean")

            # Parallel mode (--jobs > 1) and sparse path extraction also succeed with deterministic ordering
            paths = cpc._extract_patch_paths([], aop.load_optional_patches(), root=ROOT)
            self.assertIn("drivers/misc/Kconfig", paths)
            self.assertIn("drivers/misc/Makefile", paths)
            self.assertIn("drivers/misc/ntsync.c", paths)
            self.assertIn("include/uapi/linux/ntsync.h", paths)

            has_par_conflicts, par_reports = cpc.run_check(
                patches_dir,
                sources_json,
                only_sources=["src_branch", "src_sha"],
                optional_registry=ROOT / "config" / "optional-patches.json",
                root=ROOT,
                max_workers=2,
            )
            self.assertFalse(has_par_conflicts, par_reports)
            self.assertEqual([r["source"] for r in par_reports], ["src_branch", "src_sha"])
            for rep in par_reports:
                self.assertEqual(rep["results"][0]["status"], "clean")

        wf_text = (ROOT / ".github" / "workflows" / "check-updates.yml").read_text(encoding="utf-8")
        self.assertIn("--jobs 4", wf_text)


if __name__ == "__main__":
    unittest.main()
