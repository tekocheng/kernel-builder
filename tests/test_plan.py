from __future__ import annotations

import contextlib
import importlib.util
import io
import json
import tempfile
import argparse
import unittest
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location("kernel_plan", ROOT / "scripts" / "plan.py")
assert SPEC and SPEC.loader
plan = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(plan)


class PlanResolutionTests(unittest.TestCase):
    def test_uname_parts_are_independent_for_every_source(self) -> None:
        for key, entry in plan.SOURCES.items():
            self.assertEqual(plan.resolve_uname_parts("true", "auto", entry), (True, "auto"), key)
            self.assertEqual(plan.resolve_uname_parts("true", "off", entry), (True, "off"), key)
            self.assertEqual(plan.resolve_uname_parts("false", "auto", entry), (False, "auto"), key)
            self.assertEqual(plan.resolve_uname_parts("false", "off", entry), (False, "off"), key)

    def test_uname_run_id_accepts_custom_text_and_old_values(self) -> None:
        self.assertEqual(plan.normalize_run_id("r35"), "r35")
        self.assertEqual(plan.normalize_run_id(" vertex.1 "), "vertex.1")
        self.assertEqual(plan.normalize_run_id("true"), "auto")
        self.assertEqual(plan.normalize_run_id("false"), "off")
        for preset in ("ab", "AB", "dirty", "DIRTY", "run", "RUN", "date", "DATE"):
            self.assertEqual(plan.normalize_run_id(preset), preset.lower(), preset)
        for word in ("off", "none", "None", " NO "):
            self.assertEqual(plan.normalize_run_id(word), "off", word)
        self.assertEqual(plan.normalize_run_id(""), "auto")
        for bad in ("a b", "x;y", "a" * 25, "$(id)"):
            with self.subTest(value=bad), contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
                plan.normalize_run_id(bad)

    def test_a_source_can_still_opt_out_of_both_uname_parts(self) -> None:
        self.assertEqual(plan.resolve_uname_parts("true", "r35", {"uname_suffix": False}), (False, "off"))

    def test_source_config_fragments_override_device_defaults(self) -> None:
        device = plan.load_device("marble")
        self.assertIn("vendor/xiaomi_GKI.config", plan.fragments_for(plan.SOURCES["lineage"], device))
        custom_frags = plan.fragments_for(
            {
                "config_fragments": [
                    "vendor/waipio_GKI.config",
                    "vendor/marble_GKI.config",
                    "vendor/extra.config",
                ]
            },
            device,
        ).split()
        self.assertNotIn("vendor/xiaomi_GKI.config", custom_frags)
        self.assertEqual(custom_frags[-1], "vendor/extra.config")

    def test_evolutionx_uses_66_fragments_and_susfs_branch(self) -> None:
        device = plan.load_device("marble")
        evox = plan.SOURCES["evolutionx"]
        self.assertEqual(
            plan.fragments_for(evox, device).split(),
            ["vendor/waipio_perf.config", "vendor/xiaomi_GKI.config", "vendor/marble_GKI.config"],
        )
        susfs = plan.resolve_patch("susfs", "latest", device, evox)
        self.assertEqual((susfs["enabled"], susfs["branch"]), (True, "gki-android15-6.6"))
        self.assertEqual(evox.get("build_user"), "kleaf")
        self.assertEqual(evox.get("build_host"), "build-host")

    def test_crdroid_and_pixelos_presets_resolve_expected_branches_and_fragments(self) -> None:
        device = plan.load_device("marble")
        crdroid = plan.SOURCES["crdroid"]
        self.assertEqual(crdroid["repo"], "crdroidandroid/android_kernel_xiaomi_sm8450")
        self.assertEqual(crdroid["ref"], "17.0")
        self.assertEqual(plan.fragments_for(crdroid, device), device["GKI_FRAGMENTS"])
        susfs_cr = plan.resolve_patch("susfs", "stable", device, crdroid)
        self.assertEqual((susfs_cr["enabled"], susfs_cr["branch"]), (True, "gki-android12-5.10"))

        pixelos = plan.SOURCES["pixelos"]
        self.assertEqual(pixelos["repo"], "tgiraud2007/android_kernel_xiaomi_sm8450-6.6")
        self.assertEqual(pixelos["ref"], "seventeen")
        self.assertEqual(
            plan.fragments_for(pixelos, device).split(),
            ["vendor/waipio_perf.config", "vendor/xiaomi_GKI.config", "vendor/marble_GKI.config"],
        )
        susfs_px = plan.resolve_patch("susfs", "stable", device, pixelos)
        self.assertEqual((susfs_px["enabled"], susfs_px["branch"]), (True, "gki-android15-6.6"))
        self.assertEqual(pixelos.get("build_user"), "kleaf")
        self.assertEqual(pixelos.get("build_host"), "build-host")

    def test_source_build_user_and_host_override_device_defaults(self) -> None:
        import subprocess
        with tempfile.TemporaryDirectory() as tmp:
            evox_plan = Path(tmp) / "evox.env"
            aospa_plan = Path(tmp) / "aospa.env"
            for src, out in (("evolutionx", evox_plan), ("aospa-shadedark", aospa_plan)):
                res = subprocess.run(
                    [
                        "python3", str(Path(plan.__file__)), "write-plan",
                        "--device", "marble", "--kernel-source", src,
                        "--manager", "kernelsu", "--lto", "thin",
                        "--build-scope", "image-only", "--out", str(out),
                    ],
                    capture_output=True, text=True, check=False,
                )
                self.assertEqual(res.returncode, 0, res.stderr)
            evox_text = evox_plan.read_text(encoding="utf-8")
            aospa_text = aospa_plan.read_text(encoding="utf-8")
            self.assertIn("KBUILD_BUILD_USER=kleaf\n", evox_text)
            self.assertIn("KBUILD_BUILD_HOST=build-host\n", evox_text)
            self.assertIn("KBUILD_BUILD_USER=tekocheng\n", aospa_text)
            self.assertIn("KBUILD_BUILD_HOST=build-host\n", aospa_text)

    def test_auto_toolchain_defaults_per_source(self) -> None:
        expected = {
            "aospa-shadedark": "android-r596125",
            "custom": "android-r596125",
            "lineage": "android-r596125",
            "crdroid": "android-r596125",
            "infinityx": "android-r596125",
            "lunaris": "android-r596125",
            "evolutionx": "android-r510928",
            "pixelos": "android-r510928",
        }
        for key, tc in expected.items():
            resolved, _ = plan.resolve_toolchain("auto", plan.SOURCES[key])
            self.assertEqual(resolved, tc, key)
        fallback, _ = plan.resolve_toolchain("auto", {})
        self.assertEqual(fallback, "android-r596125")

    def test_builtin_nomount_is_opt_in_per_source(self) -> None:
        self.assertFalse(plan.builtin_nomount({}))
        self.assertFalse(plan.builtin_nomount(plan.SOURCES["infinityx"]))
        self.assertTrue(plan.builtin_nomount({"builtin_nomount": True}))

    def test_renamed_managers_keep_their_upstream_config(self) -> None:
        nova = plan.resolve_manager("sukisu-nova", True, "")
        self.assertEqual(nova["MANAGER_DISPLAY"], "SukiSU Nova")
        self.assertEqual(nova["MANAGER_REPO"], "SukiSU-Nova/SukiSU-Nova")
        self.assertEqual(nova["MANAGER_REF"], "builtin")
        self.assertEqual(nova["ENABLE_SUSFS"], "true")

        baka = plan.resolve_manager("bakasu", True, "")
        self.assertEqual(baka["MANAGER_DISPLAY"], "BakaSU")
        self.assertEqual(baka["MANAGER_REPO"], "Baka-SU/BakaSU")
        self.assertEqual(baka["MANAGER_REF"], "main")
        self.assertEqual(baka["ENABLE_SUSFS"], "true")

    def test_parse_managers_takes_a_list_with_short_names(self) -> None:
        self.assertEqual(plan.parse_managers("kernelsu,kernelsu-next,sukisu-nova"), (["kernelsu", "kernelsu-next", "sukisu-nova"], False))
        self.assertEqual(plan.parse_managers(" KSU, ksunext  sukisu ")[0], ["kernelsu", "kernelsu-next", "sukisu-nova"])
        self.assertEqual(plan.parse_managers("ksu,kernelsu,ksu")[0], ["kernelsu"])
        self.assertEqual(plan.parse_managers("next;suki")[0], ["kernelsu-next", "sukisu-nova"])

    def test_parse_managers_default_all_and_unknown(self) -> None:
        self.assertEqual(plan.parse_managers(""), (["kernelsu"], False))
        managers, picked_all = plan.parse_managers("ksu, all")
        self.assertTrue(picked_all)
        self.assertEqual(managers, list(plan.MANAGERS))
        stderr = io.StringIO()
        with contextlib.redirect_stderr(stderr), self.assertRaises(SystemExit):
            plan.parse_managers("ksu,nope")
        self.assertIn("Unknown manager 'nope'", stderr.getvalue())

    def test_resolve_manager_accepts_a_short_name(self) -> None:
        self.assertEqual(plan.resolve_manager("ksunext", False, "")["MANAGER"], "kernelsu-next")

    def test_write_plan_takes_a_list_only_for_image_menu(self) -> None:
        import subprocess
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            base = ["python3", str(Path(plan.__file__)), "write-plan", "--device", "marble", "--kernel-source", "aospa-shadedark",
                    "--manager", "ksu,ksunext,sukisu", "--lto", "thin", "--out", f"{tmp}/plan.env"]
            refused = subprocess.run(base + ["--build-scope", "image-only"], capture_output=True, text=True)
            self.assertNotEqual(refused.returncode, 0)
            self.assertIn("needs build_scope=image-menu", refused.stderr)
            accepted = subprocess.run(base + ["--build-scope", "image-menu"], capture_output=True, text=True)
            self.assertEqual(accepted.returncode, 0, accepted.stderr)
            text = (Path(tmp) / "plan.env").read_text()
            self.assertIn("MANAGER=kernelsu\n", text)
            self.assertIn("MANAGER_LIST='kernelsu kernelsu-next sukisu-nova'", text)
            self.assertIn("SUSFS_REQUESTED=true", text)

    def test_manager_env_describes_one_manager(self) -> None:
        import subprocess
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "m.env"
            result = subprocess.run(
                ["python3", str(Path(plan.__file__)), "manager-env", "--manager", "next", "--susfs", "true", "--out", str(out)],
                capture_output=True, text=True,
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            text = out.read_text()
            self.assertIn("MANAGER=kernelsu-next", text)
            self.assertIn("ENABLE_SUSFS=true", text)

    def test_android_toolchain_is_the_official_google_git_checkout(self) -> None:
        for key, expected_branch, pinned_dir in (
            ("android-r510928", "android15-release", "clang-r510928"),
            ("android-r596125", "main-kernel", "clang-r596125"),
            ("android-r614150", "main-kernel", None),
        ):
            name, entry = plan.resolve_toolchain(key, {})
            self.assertEqual(name, key)
            self.assertEqual(entry["git"], "https://android.googlesource.com/platform/prebuilts/clang/host/linux-x86")
            self.assertEqual(entry["branch"], expected_branch)
            if pinned_dir is not None:
                self.assertEqual(entry["dir"], pinned_dir)
            else:
                self.assertRegex(entry["dir"], r"^clang-r\d+$")
            self.assertNotIn("url", entry)


    def test_susfs_stable_pins_official_kernelsu_per_branch_only(self) -> None:
        device = plan.load_device("marble")
        stable_cfg = plan.PATCHES["susfs"]["channels"]["stable"]
        expected_510 = stable_cfg["ksu_refs"]["gki-android12-5.10"]
        expected_66 = stable_cfg["ksu_refs"]["gki-android15-6.6"]
        self.assertTrue(expected_510)
        self.assertTrue(expected_66)

        susfs_510 = plan.resolve_patch("susfs", "stable", device, plan.SOURCES["aospa-shadedark"])
        self.assertEqual(susfs_510["ref"], stable_cfg["refs"]["gki-android12-5.10"])
        self.assertEqual(susfs_510["ksu_ref"], expected_510)
        ksu_510 = plan.resolve_manager("kernelsu", True, "", str(susfs_510["ksu_ref"]))
        self.assertEqual(ksu_510["MANAGER_REF"], expected_510)

        susfs_66 = plan.resolve_patch("susfs", "stable", device, plan.SOURCES["evolutionx"])
        self.assertEqual(susfs_66["ref"], stable_cfg["refs"]["gki-android15-6.6"])
        self.assertEqual(susfs_66["ksu_ref"], expected_66)
        ksu_66 = plan.resolve_manager("kernelsu", True, "", str(susfs_66["ksu_ref"]))
        self.assertEqual(ksu_66["MANAGER_REF"], expected_66)

        # Plain (non-SUSFS) official KernelSU stays on main even when susfs_ksu_ref is provided.
        ksu_plain = plan.resolve_manager("kernelsu", False, "", str(susfs_510["ksu_ref"]))
        self.assertEqual(ksu_plain["MANAGER_REF"], "main")

        # susfs=latest and susfs=none do not pin official KernelSU.
        susfs_latest = plan.resolve_patch("susfs", "latest", device, plan.SOURCES["aospa-shadedark"])
        self.assertEqual(susfs_latest["ksu_ref"], "")
        self.assertEqual(plan.resolve_manager("kernelsu", True, "", str(susfs_latest["ksu_ref"]))["MANAGER_REF"], "main")
        susfs_none = plan.resolve_patch("susfs", "none", device, plan.SOURCES["aospa-shadedark"])
        self.assertEqual(susfs_none["ksu_ref"], "")

        # Forks with built-in SUSFS are never overridden by susfs=stable ksu_ref.
        for fork in ("kernelsu-next", "sukisu-nova", "bakasu"):
            entry = plan.MANAGERS[fork]
            expected_ref = entry.get("susfs_ref") or entry["ref"]
            resolved_fork = plan.resolve_manager(fork, True, "", str(susfs_510["ksu_ref"]))
            self.assertEqual(resolved_fork["MANAGER_REF"], expected_ref)

        # Explicit manual manager_ref always takes precedence over susfs=stable pin.
        manual = plan.resolve_manager("kernelsu", True, "v3.3.1", str(susfs_510["ksu_ref"]))
        self.assertEqual(manual["MANAGER_REF"], "v3.3.1")

    def test_manager_env_separates_plain_and_susfs_stable_kernelsu_refs(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            plain_env = Path(tmp) / "plain.env"
            susfs_env = Path(tmp) / "susfs.env"
            pinned = "019a3c0103a8f8d56675546016c4073d0fd18352"
            plan.write_manager_env(
                argparse.Namespace(
                    manager="kernelsu",
                    susfs="false",
                    manager_ref="",
                    susfs_ksu_ref=pinned,
                    out=str(plain_env),
                )
            )
            plan.write_manager_env(
                argparse.Namespace(
                    manager="kernelsu",
                    susfs="true",
                    manager_ref="",
                    susfs_ksu_ref=pinned,
                    out=str(susfs_env),
                )
            )
            self.assertIn("MANAGER_REF=main", plain_env.read_text(encoding="utf-8"))
            self.assertIn(f"MANAGER_REF={pinned}", susfs_env.read_text(encoding="utf-8"))

    def test_path_traversal_is_rejected(self) -> None:
        with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
            plan.safe_relative_path("../../outside", "test path")


class ManifestParserTests(unittest.TestCase):
    def _manifest(self, root: Path) -> Path:
        (root / "parts").mkdir(parents=True)
        (root / "default.xml").write_text(
            """<manifest>
  <remote name="github" fetch="https://github.com/" />
  <default remote="github" revision="main" />
  <include name="parts/extra.xml" />
  <project name="vendor/kernel" path="kernel" revision="kernel-old" />
  <project name="vendor/remove-me" path="remove-me" />
  <extend-project name="vendor/kernel" path="kernel" revision="kernel-pinned" />
  <remove-project name="vendor/remove-me" />
</manifest>""",
            encoding="utf-8",
        )
        (root / "parts" / "extra.xml").write_text(
            """<manifest>
  <remote name="google" fetch="https://android.googlesource.com/" revision="refs/heads/main" />
  <project name="platform/build" path="build" remote="google" />
</manifest>""",
            encoding="utf-8",
        )
        return root / "default.xml"

    def test_include_extend_remove_and_non_github_remote(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            xml = self._manifest(root)
            rows = plan.manifest_project_rows(xml, [], "kernel", "", root)
        self.assertEqual(
            rows,
            [
                ("https://android.googlesource.com/platform/build", "refs/heads/main", "build"),
                ("https://github.com/vendor/kernel.git", "kernel-pinned", "kernel"),
            ],
        )

    def test_kernel_revision_override_applies_only_to_kernel_project(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            xml = self._manifest(root)
            rows = plan.manifest_project_rows(xml, [], "kernel", "fixed-kernel-sha", root)
        kernel = next(row for row in rows if row[2] == "kernel")
        self.assertEqual(kernel[1], "fixed-kernel-sha")

    def test_project_path_traversal_is_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            xml = root / "default.xml"
            xml.write_text(
                '<manifest><remote name="r" fetch="https://github.com/" />'
                '<default remote="r" revision="main" />'
                '<project name="owner/kernel" path="../outside" /></manifest>',
                encoding="utf-8",
            )
            with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
                plan.manifest_project_rows(xml, [], "kernel", "", root)

    def test_include_path_traversal_is_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            xml = root / "default.xml"
            xml.write_text('<manifest><include name="../outside.xml" /></manifest>', encoding="utf-8")
            with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
                plan.manifest_project_rows(xml, [], "", "", root)

    def test_include_cycle_is_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / "default.xml").write_text('<manifest><include name="part.xml" /></manifest>', encoding="utf-8")
            (root / "part.xml").write_text('<manifest><include name="default.xml" /></manifest>', encoding="utf-8")
            with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
                plan.manifest_project_rows(root / "default.xml", [], "", "", root)

    def test_overlapping_project_paths_are_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            xml = root / "default.xml"
            xml.write_text(
                '<manifest><remote name="r" fetch="https://github.com/" />'
                '<default remote="r" revision="main" />'
                '<project name="owner/parent" path="kernel" />'
                '<project name="owner/child" path="kernel/subtree" /></manifest>',
                encoding="utf-8",
            )
            with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
                plan.manifest_project_rows(xml, [], "", "", root)


class MatrixTests(unittest.TestCase):
    def matrix_args(self, **overrides) -> SimpleNamespace:
        values = dict(
            kernel_source="aospa-shadedark",
            manager="all",
            manager_ref="",
            toolchain="auto",
            device="marble",
            source_ref="",
            github_output="",
        )
        values.update(overrides)
        return SimpleNamespace(**values)

    def test_image_menu_skips_the_none_manager(self) -> None:
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            plan.emit_matrix(self.matrix_args(build_scope="image-menu"))
        rows = json.loads(output.getvalue())["include"]
        self.assertEqual(len(rows), 1)
        managers = rows[0]["manager"].split(",")
        self.assertNotIn("none", managers)
        expected = sorted(m for m in plan.MANAGERS if m != "none")
        self.assertEqual(sorted(managers), expected)

    def test_image_menu_rejects_manager_none(self) -> None:
        with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
            plan.emit_matrix(self.matrix_args(manager="none", build_scope="image-menu"))

    def test_a_manager_list_expands_to_those_managers_only(self) -> None:
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            plan.emit_matrix(self.matrix_args(manager="ksu,ksunext,sukisu"))
        rows = json.loads(output.getvalue())["include"]
        self.assertEqual([row["manager"] for row in rows], ["kernelsu", "kernelsu-next", "sukisu-nova"])

    def test_image_menu_leaves_none_out_of_a_list(self) -> None:
        output, stderr = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(output), contextlib.redirect_stderr(stderr):
            plan.emit_matrix(self.matrix_args(manager="none,ksu", build_scope="image-menu"))
        self.assertEqual([row["manager"] for row in json.loads(output.getvalue())["include"]], ["kernelsu"])
        self.assertIn("Leaving 'none' out", stderr.getvalue())

    def test_image_menu_is_one_job_per_source_with_every_manager(self) -> None:
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            plan.emit_matrix(self.matrix_args(manager="ksu,ksunext,sukisu", build_scope="image-menu"))
        rows = json.loads(output.getvalue())["include"]
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["source"], "aospa-shadedark")
        self.assertEqual(rows[0]["manager"], "kernelsu,kernelsu-next,sukisu-nova")
        # The toolchain name and id for the cache come with every row
        self.assertEqual(sorted(rows[0]), ["lto", "manager", "source", "toolchain", "toolchain_id"])

    def test_other_scopes_keep_the_none_manager(self) -> None:
        for scope in ("image-only", "full"):
            output = io.StringIO()
            with contextlib.redirect_stdout(output):
                plan.emit_matrix(self.matrix_args(build_scope=scope))
            managers = [row["manager"] for row in json.loads(output.getvalue())["include"]]
            self.assertIn("none", managers, scope)

    def test_emit_matrix_writes_toolchain_outputs_for_single_job_workflows(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            gh_out = Path(tmp) / "github_output.txt"
            with contextlib.redirect_stdout(io.StringIO()):
                plan.emit_matrix(self.matrix_args(manager="kernelsu", github_output=str(gh_out)))
            out_text = gh_out.read_text(encoding="utf-8")
            self.assertIn("toolchain=android-r596125\n", out_text)
            self.assertIn("toolchain_id=", out_text)

    def test_normalize_managers_handles_checkboxes_and_fallback_list(self) -> None:
        selected = plan.normalize_managers_from_env(
            {
                "BUILD_KERNELSU": "true",
                "BUILD_KERNELSU_NEXT": "false",
                "BUILD_SUKISU_NOVA": "true",
                "BUILD_BAKASU": "false",
            }
        )
        self.assertEqual(selected, ["kernelsu", "sukisu-nova"])

        # Fallback list works even when EVENT_NAME is workflow_dispatch and BUILD_* are empty
        selected_call = plan.normalize_managers_from_env(
            {
                "EVENT_NAME": "workflow_dispatch",
                "BUILD_KERNELSU": "",
                "BUILD_KERNELSU_NEXT": "",
                "BUILD_SUKISU_NOVA": "",
                "BUILD_BAKASU": "",
                "CALL_MANAGERS": "kernelsu,,sukisu-nova,",
            }
        )
        self.assertEqual(selected_call, ["kernelsu", "sukisu-nova"])

        with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
            plan.normalize_managers_from_env(
                {
                    "BUILD_KERNELSU": "false",
                    "BUILD_KERNELSU_NEXT": "false",
                    "BUILD_SUKISU_NOVA": "false",
                    "BUILD_BAKASU": "false",
                }
            )


if __name__ == "__main__":
    unittest.main()
