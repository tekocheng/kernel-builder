"""Unit tests for the unified Bouquet / Melt workflow and Melt builder script."""
from __future__ import annotations

import json
import os
import re
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
WORKFLOW = ROOT / ".github" / "workflows" / "build-pzqqt.yml"
PZQQT_CI = ROOT / "scripts" / "pzqqt_ci.sh"
MELT_SCRIPT = ROOT / "scripts" / "build_melt.sh"
RENDER_AK3 = ROOT / "scripts" / "render_ak3.py"
PATCH_TEMPLATE = ROOT / "ak3" / "anykernel-patch.sh"
SOURCES = json.loads((ROOT / "config" / "sources.json").read_text(encoding="utf-8"))


class PzqqtWorkflowTests(unittest.TestCase):
    def test_unified_workflow_replaces_split_bouquet_and_melt_files(self) -> None:
        self.assertTrue(WORKFLOW.is_file(), "build-pzqqt.yml must exist")
        self.assertFalse((ROOT / ".github" / "workflows" / "build-bouquet.yml").exists())
        self.assertFalse((ROOT / ".github" / "workflows" / "build-melt.yml").exists())

    def test_workflow_exposes_variant_choice_and_optional_custom_uname(self) -> None:
        text = WORKFLOW.read_text(encoding="utf-8")
        ci_text = PZQQT_CI.read_text(encoding="utf-8")
        combined = text + "\n" + ci_text
        self.assertIn("name: Build Kernel Bouquet / Melt", text)
        self.assertIn("variant:", text)
        self.assertIn("          - bouquet", text)
        self.assertIn("          - melt", text)
        self.assertIn("kernel_name:", text)
        self.assertIn("CUSTOM_LOCALVERSION", combined)
        self.assertIn("bouquet_ci", combined)
        self.assertIn("Marble-Bouquet", combined)
        self.assertIn("melt-rebase-4LazyGoogle", combined)
        self.assertIn('ak3_repo="Pzqqt/AnyKernel3"', ci_text)
        self.assertNotIn("osm0sis/AnyKernel3", combined)
        self.assertIn("repository: Pzqqt/android_kernel_xiaomi_marble", text)
        self.assertIn("repository: ${{ steps.resolve.outputs.ak3_repo }}", text)
        # Melt strictly uses Pzqqt/AnyKernel3@Marble-Melt seeded from this repo's
        # published 'melt-seed' release (no melt_release_zip_url input or osm0sis fallback).
        self.assertNotIn("melt_release_zip_url:", text)
        self.assertIn('default_ak3_ref="Marble-Melt"', ci_text)
        self.assertIn('melt_ak3_mode="marble-melt"', ci_text)
        self.assertNotIn("osm0sis-menu", ci_text)
        self.assertIn("scripts/prepare_marble_melt.py", ci_text)
        dispatch_block = re.search(r"(?ms)^  workflow_dispatch:\n    inputs:\n(.*?)(?=^\S|\Z)", text)
        self.assertIsNotNone(dispatch_block)
        inputs = re.findall(r"(?m)^      ([A-Za-z_][A-Za-z0-9_]*):\s*$", dispatch_block.group(1))
        self.assertLessEqual(len(inputs), 25)

    def test_workflow_uses_least_privilege_checksums_compat_and_telegram(self) -> None:
        text = WORKFLOW.read_text(encoding="utf-8")
        ci_text = PZQQT_CI.read_text(encoding="utf-8")
        self.assertIn("permissions:\n  contents: read", text)
        self.assertIn("  release:\n", text)
        self.assertIn("    permissions:\n      contents: write", text)
        self.assertIn("bash scripts/pzqqt_ci.sh resolve", text)
        self.assertIn("bash scripts/pzqqt_ci.sh package", text)
        self.assertIn("config/toolchains.json", ci_text)
        self.assertIn("config/runner.json", text)
        self.assertIn("config/patch.json", ci_text)
        self.assertIn("SUSFS_KSU_REF", ci_text)
        toolchains = json.loads((ROOT / "config" / "toolchains.json").read_text(encoding="utf-8"))
        runner = json.loads((ROOT / "config" / "runner.json").read_text(encoding="utf-8"))
        self.assertEqual(
            toolchains["llvm-slim-23.1.8"]["sha256"],
            "ef4a96c6c9efecfd76c628c7a49c2c46190a1f00446520afb6a2fb975059a9fd",
        )
        self.assertEqual(
            runner["hdiffpatch"]["sha256"],
            "432886341e6099adeb5223427454e9bc0b565f81edfbe2e3387f804611c07e4a",
        )
        self.assertIn("sha256sum -c -", ci_text)
        self.assertIn("susfs_compat_fixup:", text)
        self.assertIn("scripts/susfs_autofix.py", ci_text)
        self.assertIn("SUSFS auto-fix did not resolve all hunks", ci_text)
        self.assertIn("bash ./build_bouquet.sh", ci_text)
        self.assertIn("bash scripts/build_melt.sh -- Image", ci_text)
        self.assertIn("python3 ./make_package.py", ci_text)
        self.assertIn("scripts/fetch_hdiffpatch.py", ci_text)
        self.assertIn("gh release download melt-seed", ci_text)
        self.assertIn("bs_patches/ksu.p", ci_text)
        self.assertIn("bs_patches/susfs.p", ci_text)
        self.assertNotIn("ak3/anykernel-patch.sh", ci_text)
        self.assertIn("./.github/actions/finalize-build", text)
        fin = (ROOT / ".github" / "actions" / "finalize-build" / "action.yml").read_text(encoding="utf-8")
        self.assertIn("bash scripts/notify_telegram.sh", fin)
        self.assertIn("GITHUB_STEP_SUMMARY", ci_text)

    def test_melt_anykernel_patch_template_renders_cleanly(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            dest = Path(tmp) / "anykernel.sh"
            env = {
                **os.environ,
                "AK_KERNEL_STRING": "marble Melt (MyKernel) menu: KernelSU + susfs v2.0.0",
                "AK_DEVICE_NAME_1": "marble",
                "AK_DEVICE_NAME_2": "marblein",
            }
            proc = subprocess.run(
                ["python3", str(RENDER_AK3), str(PATCH_TEMPLATE), str(dest)],
                env=env,
                capture_output=True,
                text=True,
            )
            self.assertEqual(proc.returncode, 0, proc.stderr)
            rendered = dest.read_text(encoding="utf-8")
            self.assertIn("kernel.string=marble Melt (MyKernel) menu: KernelSU + susfs v2.0.0", rendered)
            self.assertIn("device.name1=marble", rendered)
            self.assertIn("device.name2=marblein", rendered)
            self.assertNotIn("__KERNEL_STRING__", rendered)

    def test_bouquet_and_melt_stay_outside_sources_json(self) -> None:
        self.assertNotIn("bouquet", SOURCES)
        self.assertNotIn("melt", SOURCES)

    def test_build_melt_script_supports_custom_localversion_and_valid_syntax(self) -> None:
        self.assertTrue(MELT_SCRIPT.is_file(), "scripts/build_melt.sh missing")
        script = MELT_SCRIPT.read_text(encoding="utf-8")
        self.assertIn("CUSTOM_LOCALVERSION", script)
        self.assertIn("--set-str LOCALVERSION", script)
        self.assertIn("CONFIG_KSU=", script)
        self.assertIn("CONFIG_KSU_SUSFS=y", script)
        self.assertIn("TOOLCHAIN_MAX_JOBS", script)
        self.assertIn("clean -fdq -e out", script)
        proc = subprocess.run(
            ["bash", "-n", str(MELT_SCRIPT)],
            capture_output=True,
            text=True,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)

    def test_workflow_supports_toolchain_dropdown_extracted_cache_and_patch_reapply(self) -> None:
        text = WORKFLOW.read_text(encoding="utf-8")
        ci_text = PZQQT_CI.read_text(encoding="utf-8")
        self.assertIn("      toolchain:\n", text)
        self.assertIn("CCACHE_COMPILERCHECK: content", text)
        self.assertIn("CCACHE_NOHASHDIR: \"true\"", text)
        self.assertIn("path: toolchains/${{ steps.resolve.outputs.toolchain }}", text)
        self.assertGreaterEqual(ci_text.count("scripts/apply_custom_patches.py"), 3)
        self.assertIn("--seed-tag melt-seed", ci_text)
        self.assertIn("--seed-only", ci_text)
        self.assertNotIn("--allow-missing", ci_text)
        self.assertNotIn("VAR_MELT_RELEASE_ZIP_URL", text)
        self.assertIn("GH_TOKEN: ${{ github.token }}", text)

    def test_pzqqt_ci_resolve_runs_cleanly_for_bouquet_and_melt(self) -> None:
        import sys as _sys

        proc = subprocess.run(["bash", "-n", str(PZQQT_CI)], capture_output=True, text=True)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        with tempfile.TemporaryDirectory() as tmp:
            gh_out = Path(tmp) / "out.txt"
            gh_env = Path(tmp) / "env.txt"
            gh_out.write_text("", encoding="utf-8")
            gh_env.write_text("", encoding="utf-8")
            base_env = {
                **os.environ,
                "GITHUB_OUTPUT": str(gh_out),
                "GITHUB_ENV": str(gh_env),
                "GITHUB_REPOSITORY": "tekocheng/kernel-builder",
                "INPUT_TOOLCHAIN": "llvm-slim-23.1.8",
                "INPUT_KSU_REPO": "tiann/KernelSU",
                "INPUT_KSU_REF": "main",
                "INPUT_SUSFS": "latest",
            }
            res_bouquet = subprocess.run(
                ["bash", str(PZQQT_CI), "resolve"],
                cwd=ROOT,
                env={**base_env, "INPUT_VARIANT": "bouquet", "INPUT_KERNEL_NAME": "MyBouquet"},
                capture_output=True,
                text=True,
            )
            self.assertEqual(res_bouquet.returncode, 0, res_bouquet.stderr)
            out_bouquet = gh_out.read_text(encoding="utf-8")
            self.assertIn("variant=bouquet", out_bouquet)
            self.assertIn("ak3_repo=Pzqqt/AnyKernel3", out_bouquet)
            self.assertIn("ak3_ref=Marble-Bouquet", out_bouquet)
            self.assertIn("custom_localversion=-MyBouquet", out_bouquet)
            self.assertIn("toolchain=llvm-slim-23.1.8", out_bouquet)

            # Stub python3 for prepare_marble_melt.py so Melt resolve runs offline
            # while verifying --seed-tag melt-seed and --seed-only are passed.
            shim_dir = Path(tmp) / "bin"
            shim_dir.mkdir()
            seed_url = "https://github.com/tekocheng/kernel-builder/releases/download/melt-seed/Glow-Kernel-seed.zip"
            shim = shim_dir / "python3"
            shim.write_text(
                f"#!{_sys.executable}\n"
                "import os, sys\n"
                "if len(sys.argv) > 1 and sys.argv[1] == 'scripts/prepare_marble_melt.py':\n"
                "    assert '--seed-tag' in sys.argv and 'melt-seed' in sys.argv, sys.argv\n"
                "    assert '--seed-only' in sys.argv, sys.argv\n"
                f"    print({seed_url!r})\n"
                "    sys.exit(0)\n"
                f"os.execv({_sys.executable!r}, [{_sys.executable!r}, *sys.argv[1:]])\n",
                encoding="utf-8",
            )
            shim.chmod(0o755)
            gh_out.write_text("", encoding="utf-8")
            gh_env.write_text("", encoding="utf-8")
            melt_env = {
                **base_env,
                "PATH": f"{shim_dir}:{os.environ.get('PATH', '')}",
                "INPUT_VARIANT": "melt",
                "INPUT_KERNEL_NAME": "MyMelt",
            }
            res_melt = subprocess.run(
                ["bash", str(PZQQT_CI), "resolve"],
                cwd=ROOT,
                env=melt_env,
                capture_output=True,
                text=True,
            )
            self.assertEqual(res_melt.returncode, 0, res_melt.stderr)
            out_melt = gh_out.read_text(encoding="utf-8")
            self.assertIn("variant=melt", out_melt)
            self.assertIn("ak3_repo=Pzqqt/AnyKernel3", out_melt)
            self.assertIn("ak3_ref=Marble-Melt", out_melt)
            self.assertIn("melt_ak3_mode=marble-melt", out_melt)
            self.assertIn(f"melt_release_zip_url={seed_url}", out_melt)
            self.assertIn("custom_localversion=-MyMelt", out_melt)
            self.assertIn("toolchain=llvm-slim-23.1.8", out_melt)

    def test_pzqqt_ci_resolve_pins_susfs_ksu_ref_during_reproduce_replay(self) -> None:
        patch_cfg = json.loads((ROOT / "config" / "patch.json").read_text(encoding="utf-8"))
        stable = patch_cfg["susfs"]["channels"]["stable"]
        stable_susfs_ref = stable["refs"]["gki-android12-5.10"]
        stable_ksu_ref = stable["ksu_refs"]["gki-android12-5.10"]

        with tempfile.TemporaryDirectory() as tmp:
            gh_out = Path(tmp) / "out.txt"
            gh_env = Path(tmp) / "env.txt"
            gh_out.write_text("", encoding="utf-8")
            gh_env.write_text("", encoding="utf-8")
            # Reproducing a prior build-pzqqt.yml susfs=stable run passes the resolved 40-char
            # main KSU SHA alongside the pinned stable susfs_ref.
            env = {
                **os.environ,
                "GITHUB_OUTPUT": str(gh_out),
                "GITHUB_ENV": str(gh_env),
                "GITHUB_REPOSITORY": "tekocheng/kernel-builder",
                "INPUT_VARIANT": "bouquet",
                "INPUT_TOOLCHAIN": "llvm-slim-23.1.8",
                "INPUT_KSU_REPO": "tiann/KernelSU",
                "INPUT_KSU_REF": "bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb",
                "INPUT_SUSFS": "stable",
                "INPUT_SUSFS_REF": stable_susfs_ref,
            }
            res = subprocess.run(["bash", str(PZQQT_CI), "resolve"], cwd=ROOT, env=env, capture_output=True, text=True)
            self.assertEqual(res.returncode, 0, res.stderr)
            out_text = gh_out.read_text(encoding="utf-8")
            self.assertIn(f"susfs_ref={stable_susfs_ref}", out_text)
            self.assertIn(f"susfs_ksu_ref={stable_ksu_ref}", out_text)

            # A custom susfs_ref paired with a custom ksu_ref must not be overridden
            gh_out.write_text("", encoding="utf-8")
            gh_env.write_text("", encoding="utf-8")
            env_custom = {
                **env,
                "INPUT_KSU_REF": "v1.0.5",
                "INPUT_SUSFS_REF": "deadbeefdeadbeefdeadbeefdeadbeefdeadbeef",
            }
            res2 = subprocess.run(["bash", str(PZQQT_CI), "resolve"], cwd=ROOT, env=env_custom, capture_output=True, text=True)
            self.assertEqual(res2.returncode, 0, res2.stderr)
            self.assertIn("susfs_ksu_ref=\n", gh_out.read_text(encoding="utf-8"))

    def test_uname_hash_toggle_disables_trailing_hash_for_melt_and_bouquet(self) -> None:
        wf_text = WORKFLOW.read_text(encoding="utf-8")
        melt_text = MELT_SCRIPT.read_text(encoding="utf-8")
        ci_text = PZQQT_CI.read_text(encoding="utf-8")
        self.assertIn("      uname_hash:\n", wf_text)
        self.assertIn("USE_UNAME_HASH: ${{ inputs.uname_hash }}", wf_text)
        self.assertIn('USE_UNAME_HASH="${USE_UNAME_HASH:-true}"', melt_text)
        self.assertIn('LOCALVERSION="${LOCALVERSION}"', melt_text)
        self.assertIn('export LOCALVERSION=""', ci_text)

        # Runtime check of build_melt.sh LOCALVERSION computation with USE_UNAME_HASH=false vs true
        with tempfile.TemporaryDirectory() as tmp_str:
            tmp = Path(tmp_str)
            repo = tmp / "kernel"
            repo.mkdir()
            subprocess.run(["git", "init", "-q", str(repo)], check=True)
            (repo / "README").write_text("x\n", encoding="utf-8")
            subprocess.run(["git", "-C", str(repo), "add", "README"], check=True)
            subprocess.run(
                ["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "-m", "init"],
                check=True,
            )
            short_sha = subprocess.run(
                ["git", "-C", str(repo), "rev-parse", "--short", "HEAD"],
                capture_output=True,
                text=True,
                check=True,
            ).stdout.strip()
            snippet = melt_text[melt_text.index('if [ "${USE_UNAME_HASH}" = "true" ]; then'):melt_text.index("make_flags=")]

            def eval_localversion(use_hash: str, with_ksu: str) -> str:
                script = (
                    f'cd "{repo}"\n'
                    f'USE_UNAME_HASH="{use_hash}"\n'
                    f'with_ksu={with_ksu}\n'
                    f"{snippet}\n"
                    'printf "%s|%s\\n" "${LOCALVERSION+set}" "${LOCALVERSION}"\n'
                )
                return subprocess.run(["bash", "-c", script], capture_output=True, text=True, check=True).stdout.strip()

            self.assertEqual(eval_localversion("false", "false"), "set|")
            self.assertEqual(eval_localversion("false", "true"), "set|")
            self.assertEqual(eval_localversion("true", "false"), f"set|-{short_sha}")
            self.assertRegex(eval_localversion("true", "true"), rf"^set\|-{re.escape(short_sha)}-[A-Za-z]{{3}}$")

    def test_configure_bouquet_defconfig_preserves_user_host_max_jobs_and_exit_code(self) -> None:
        ci_text = PZQQT_CI.read_text(encoding="utf-8")
        fn_match = re.search(r"(?ms)^configure_bouquet_defconfig\(\) \{.*?^\}\n", ci_text)
        self.assertIsNotNone(fn_match)
        fn_src = fn_match.group(0)

        with tempfile.TemporaryDirectory() as tmp_str:
            tmp = Path(tmp_str)
            kdir = tmp / "pzqqt-kernel"
            kdir.mkdir()
            bouquet_sh = kdir / "build_bouquet.sh"
            bouquet_sh.write_text(
                '#!/usr/bin/env bash\n'
                'if [ "$USER" == "runner" ]; then\n'
                '\texport KBUILD_BUILD_HOST="ubuntu"\n'
                '\texport KBUILD_BUILD_USER="github"\n'
                '\texport LOCALVERSION=-abc1234\n'
                'else\n'
                '\texport KBUILD_BUILD_HOST="wsl2"\n'
                '\texport KBUILD_BUILD_USER="pzqqt"\n'
                '\texport LOCALVERSION=-v5.3\n'
                'fi\n'
                'kernel_tree_cleanup() { true; }\n'
                'if ${with_ksu:-false}; then\n'
                '\ttrap "kernel_tree_cleanup; exit" 0 SIGINT SIGTERM SIGQUIT SIGHUP\n'
                'fi\n'
                'echo "USER=$KBUILD_BUILD_USER HOST=$KBUILD_BUILD_HOST LV=$LOCALVERSION"\n'
                'echo "MAKE=-j$(nproc --all)"\n'
                'if ${fail_build:-false}; then exit 42; fi\n',
                encoding="utf-8",
            )
            bouquet_sh.chmod(0o755)

            # Call configure_bouquet_defconfig twice to verify idempotency
            patch_script = (
                f'cd "{tmp}"\n'
                f'USE_UNAME_HASH=false\n'
                f'TOOLCHAIN_MAX_JOBS=1\n'
                f'{fn_src}\n'
                'configure_bouquet_defconfig\n'
                'configure_bouquet_defconfig\n'
            )
            subprocess.run(["bash", "-euo", "pipefail", "-c", patch_script], check=True)
            patched = bouquet_sh.read_text(encoding="utf-8")
            self.assertIn('export KBUILD_BUILD_USER="${KBUILD_BUILD_USER:-github}"', patched)
            self.assertIn('export KBUILD_BUILD_HOST="${KBUILD_BUILD_HOST:-ubuntu}"', patched)
            self.assertIn("MAKE=-j1", patched)
            self.assertIn('export LOCALVERSION=""', patched)

            # Verify runtime user/host preservation and non-zero exit propagation under trap
            env = {
                **os.environ,
                "USER": "runner",
                "KBUILD_BUILD_USER": "tekocheng",
                "KBUILD_BUILD_HOST": "build-host",
                "with_ksu": "true",
                "fail_build": "true",
            }
            res = subprocess.run(["bash", str(bouquet_sh)], env=env, capture_output=True, text=True, check=False)
            self.assertEqual(res.returncode, 42, res.stderr + res.stdout)
            self.assertIn("USER=tekocheng HOST=build-host LV=", res.stdout)
            self.assertIn("MAKE=-j1", res.stdout)

    def test_bouquet_and_melt_zip_names_omit_multi_suffix(self) -> None:
        ci_text = PZQQT_CI.read_text(encoding="utf-8")
        assigned = re.findall(r'^\s*zip_name="([^"]+)"', ci_text, flags=re.MULTILINE)
        self.assertEqual(
            assigned,
            [
                "Bouquet-Kernel-${build_ver}.zip",
                "Glow-Kernel-${build_ver}.zip",
            ],
        )
        for name in assigned:
            self.assertNotIn("multi", name)

    def test_extract_ksu_version_and_record_manager_version_support_all_managers(self) -> None:
        ci_text = PZQQT_CI.read_text(encoding="utf-8")
        self.assertIn("release/manager-version.txt", ci_text)
        self.assertIn("manager-susfs-version.txt", ci_text)
        fn_match = re.search(r"(?ms)^extract_ksu_version\(\) \{.*?^\}\n", ci_text)
        self.assertIsNotNone(fn_match)
        fn_src = fn_match.group(0)

        patches_text = (ROOT / "scripts" / "lib" / "patches.sh").read_text(encoding="utf-8")
        rec_match = re.search(r"(?ms)^record_manager_version\(\) \{.*?^\}\n", patches_text)
        self.assertIsNotNone(rec_match)
        rec_src = rec_match.group(0)

        samples = [
            ("-- KernelSU version: 32762\n", "32762"),
            ("-- KernelSU-Next version: 33760\n", "33760"),
            ("-- SukiSU version: 42310 [v3.0.0-abcdef0@main]\n", "42310"),
            ("-- BakaSU version code: 31850\n-- BakaSU version name: v3.0.0\n", "31850"),
            ("-- KernelSU-Next version fallback: 1\n", ""),
        ]
        with tempfile.TemporaryDirectory() as tmp_str:
            tmp = Path(tmp_str)
            for idx, (log_body, expected) in enumerate(samples):
                log_file = tmp / f"build-{idx}.log"
                log_file.write_text(log_body, encoding="utf-8")
                out = subprocess.run(
                    ["bash", "-euo", "pipefail", "-c", f'{fn_src}\nextract_ksu_version "{log_file}"'],
                    capture_output=True,
                    text=True,
                    check=True,
                ).stdout.strip()
                self.assertEqual(out, expected, f"extract_ksu_version failed on {log_body!r}")

                kdir = tmp / f"kdir-{idx}"
                (kdir / "out").mkdir(parents=True)
                (kdir / "out" / "make-output.log").write_text(log_body, encoding="utf-8")
                rel = tmp / f"rel-{idx}"
                rel.mkdir()
                subprocess.run(
                    ["bash", "-euo", "pipefail", "-c", f'KERNEL_DIR="{kdir}" RELEASE="{rel}"\n{rec_src}\nrecord_manager_version'],
                    check=True,
                )
                self.assertEqual((rel / "manager-version.txt").read_text(encoding="utf-8").strip(), expected)

            # Fallback to git commit count when build log has no version line
            repo = tmp / "ksu-git"
            repo.mkdir()
            subprocess.run(["git", "init", "-q", str(repo)], check=True)
            for n in range(3):
                (repo / "f").write_text(f"{n}\n", encoding="utf-8")
                subprocess.run(["git", "-C", str(repo), "add", "f"], check=True)
                subprocess.run(
                    ["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "-m", f"c{n}"],
                    check=True,
                )
            empty_log = tmp / "empty.log"
            empty_log.write_text("  LD vmlinux\n", encoding="utf-8")
            fallback_out = subprocess.run(
                ["bash", "-euo", "pipefail", "-c", f'{fn_src}\nextract_ksu_version "{empty_log}" "{repo}"'],
                capture_output=True,
                text=True,
                check=True,
            ).stdout.strip()
            self.assertEqual(fallback_out, "30003")

    def test_pzqqt_and_melt_audit_regressions(self) -> None:
        patch_cfg = json.loads((ROOT / "config" / "patch.json").read_text(encoding="utf-8"))
        stable = patch_cfg["susfs"]["channels"]["stable"]
        stable_susfs_ref = stable["refs"]["gki-android12-5.10"]

        with tempfile.TemporaryDirectory() as tmp:
            gh_out = Path(tmp) / "out.txt"
            gh_env = Path(tmp) / "env.txt"
            base_env = {
                **os.environ,
                "GITHUB_OUTPUT": str(gh_out),
                "GITHUB_ENV": str(gh_env),
                "GITHUB_REPOSITORY": "tekocheng/kernel-builder",
                "INPUT_VARIANT": "bouquet",
                "INPUT_TOOLCHAIN": "llvm-slim-23.1.8",
                "INPUT_KSU_REPO": "tiann/KernelSU",
                "INPUT_SUSFS": "stable",
            }
            # 1. Explicit custom ksu_ref with blank susfs_ref must NOT be overridden by stable ksu pin.
            gh_out.write_text("", encoding="utf-8")
            gh_env.write_text("", encoding="utf-8")
            res1 = subprocess.run(
                ["bash", str(PZQQT_CI), "resolve"],
                cwd=ROOT,
                env={**base_env, "INPUT_KSU_REF": "v1.0.5", "INPUT_SUSFS_REF": ""},
                capture_output=True,
                text=True,
            )
            self.assertEqual(res1.returncode, 0, res1.stderr)
            self.assertIn("susfs_ksu_ref=\n", gh_out.read_text(encoding="utf-8"))

            # 2. Explicit custom susfs_ref with default ksu_ref=main must NOT force old stable ksu pin.
            gh_out.write_text("", encoding="utf-8")
            gh_env.write_text("", encoding="utf-8")
            res2 = subprocess.run(
                ["bash", str(PZQQT_CI), "resolve"],
                cwd=ROOT,
                env={**base_env, "INPUT_KSU_REF": "main", "INPUT_SUSFS_REF": "deadbeef" * 5},
                capture_output=True,
                text=True,
            )
            self.assertEqual(res2.returncode, 0, res2.stderr)
            self.assertIn("susfs_ksu_ref=\n", gh_out.read_text(encoding="utf-8"))
            self.assertNotIn(f"susfs_ref={stable_susfs_ref}", gh_out.read_text(encoding="utf-8"))

        # 3. prepare_marble_melt Pass 2 skips osm0sis-menu fallback releases and allows './'
        import sys as _sys
        _sys.path.insert(0, str(ROOT / "scripts"))
        import prepare_marble_melt as prep

        self.assertTrue(prep._is_safe_relpath("./"))
        self.assertTrue(prep._is_safe_relpath("."))
        url = prep._pick_melt_asset_url(
            [
                {
                    "draft": False,
                    "tag_name": "marble-melt-r9",
                    "body": "| **AnyKernel3** | `osm0sis/AnyKernel3@master` (boot-image menu) |",
                    "assets": [
                        {
                            "name": "Melt-marble-ci-20261211-abc.zip",
                            "browser_download_url": "https://github.com/tekocheng/kernel-builder/releases/download/marble-melt-r9/Melt-marble-ci-20261211-abc.zip",
                        }
                    ],
                },
                {
                    "draft": False,
                    "tag_name": "marble-melt-r8",
                    "body": "| **AnyKernel3** | `Pzqqt/AnyKernel3@Marble-Melt` (full modules + DTB) |",
                    "assets": [
                        {
                            "name": "Melt-marble-ci-20261210-def.zip",
                            "browser_download_url": "https://github.com/tekocheng/kernel-builder/releases/download/marble-melt-r8/Melt-marble-ci-20261210-def.zip",
                        }
                    ],
                },
            ]
        )
        self.assertTrue(url.endswith("Melt-marble-ci-20261210-def.zip"))


if __name__ == "__main__":
    unittest.main()
