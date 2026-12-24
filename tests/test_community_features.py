from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "scripts"
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))

import apply_extra_kconfig  # noqa: E402
import check_autobuild  # noqa: E402
import check_patch_conflicts  # noqa: E402
import generate_ota_json  # noqa: E402
import generate_release_notes  # noqa: E402
import make_boot_img  # noqa: E402


class CommunityFeaturesTests(unittest.TestCase):
    def test_zero_edit_fork_build_identity_overrides(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            out_env = Path(tmp) / "plan.env"
            env = {
                **os.environ,
                "KBUILD_BUILD_USER_OVERRIDE": "forkowner",
                "KBUILD_BUILD_HOST_OVERRIDE": "custom-ci",
                "BUILD_BOOT_IMG": "true",
            }
            proc = subprocess.run(
                [
                    sys.executable,
                    str(SCRIPTS / "plan.py"),
                    "write-plan",
                    "--device",
                    "marble",
                    "--kernel-source",
                    "evolutionx",
                    "--manager",
                    "kernelsu-next",
                    "--susfs",
                    "none",
                    "--out",
                    str(out_env),
                ],
                env=env,
                capture_output=True,
                text=True,
                check=True,
            )
            self.assertEqual(proc.returncode, 0)
            content = out_env.read_text(encoding="utf-8")
            self.assertIn("KBUILD_BUILD_USER=forkowner", content)
            self.assertIn("KBUILD_BUILD_HOST=custom-ci", content)
            self.assertIn("BUILD_BOOT_IMG=true", content)

    def test_runner_disk_maximizer_config(self) -> None:
        cfg = json.loads((ROOT / "config" / "runner.json").read_text(encoding="utf-8"))
        agg = cfg["cleanup"]["aggressive"]
        self.assertEqual(cfg["cleanup"].get("rm_cmd"), "rmz")
        self.assertIn("/opt/hostedtoolcache/CodeQL", agg.get("remove_folders", ""))
        self.assertIn("/usr/local/share/boost", agg.get("remove_folders", ""))

    def test_new_gamer_and_power_user_kconfig_presets(self) -> None:
        expanded = apply_extra_kconfig.parse_extra_kconfig("hid_gadget, gamepads, docker_lxc, cifs_smb, usb_serial")
        directives = {f"CONFIG_{sym}={val}" for sym, val in expanded}
        for expected in (
            "CONFIG_USB_CONFIGFS_F_HID=y",
            "CONFIG_JOYSTICK_XPAD=y",
            "CONFIG_HID_PLAYSTATION=y",
            "CONFIG_HID_NINTENDO=y",
            "CONFIG_CGROUP_DEVICE=y",
            "CONFIG_VETH=y",
            "CONFIG_CIFS=y",
            "CONFIG_USB_SERIAL_CP210X=y",
            "CONFIG_USB_SERIAL_FTDI_SIO=y",
        ):
            self.assertIn(expected, directives)
        # GKI kABI-breaking options must stay out of curated presets
        self.assertNotIn("CONFIG_CGROUP_PIDS=y", directives)

    def test_make_boot_img_v4_round_trip(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            fake_kernel = tmp_path / "Image"
            payload = b"FAKE_ARM64_KERNEL_IMAGE" * 300
            fake_kernel.write_bytes(payload)
            boot_img = tmp_path / "boot-marble.img"

            info = make_boot_img.build_boot_img_v4(
                fake_kernel,
                boot_img,
                cmdline="console=ttyMSM0",
                os_version="17.0.0",
                os_patch_level="2026-11",
                write_sha256=True,
            )
            self.assertEqual(info["header_version"], 4)
            self.assertEqual(info["page_size"], 4096)
            self.assertEqual(info["ramdisk_size"], 0)
            self.assertEqual(info["kernel_size"], len(payload))
            self.assertEqual(info["os_version"], "17.0.0")
            self.assertEqual(info["os_patch_level"], "2026-11")
            self.assertEqual(info["cmdline"], "console=ttyMSM0")
            self.assertEqual(info["kernel_sha256"], hashlib.sha256(payload).hexdigest())
            self.assertEqual(boot_img.stat().st_size % 4096, 0)
            sha_file = tmp_path / "boot-marble.img.sha256"
            self.assertTrue(sha_file.is_file())
            self.assertIn(str(info["boot_img_sha256"]), sha_file.read_text(encoding="utf-8"))

            with self.assertRaises(make_boot_img.BootImageError):
                make_boot_img.pack_os_version("not-a-version", "")

    def test_generate_ota_json_and_release_notes_extensions(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            art_dir = tmp_path / "artifacts" / "job1"
            art_dir.mkdir(parents=True)
            zip_path = art_dir / "marble-evolutionx-kernelsu-next-20261209.zip"
            zip_bytes = b"PK\x03\x04dummy-zip-payload"
            zip_path.write_bytes(zip_bytes)
            boot_path = art_dir / "boot-marble-evolutionx-kernelsu-next-20261209.img"
            boot_bytes = b"ANDROID!boot"
            boot_path.write_bytes(boot_bytes)

            manifest = {
                "device": {"key": "marble", "name1": "marble", "name2": "marblein"},
                "source": {
                    "key": "evolutionx",
                    "display": "Evolution X",
                    "rom": "Evolution X (WIP 6.6)",
                    "repository": "Evolution-X-Devices/kernel_xiaomi_sm8450",
                    "requested_revision": "cnb-6.6",
                    "commit": "1234567890abcdef",
                    "changelog": ["abcdef123456 arm64: tune sched"],
                },
                "manager": {"key": "kernelsu-next", "display": "KernelSU-Next", "commit": "fedcba987654", "version": "33760"},
                "features": {"susfs": True, "susfs_branch": "gki-android15-6.6", "susfs_version": '"v2.4.0"', "susfs_commit": "d04eb3ae1234"},
                "toolchain": {"name": "android-r510928"},
                "build": {"kernel_release": "6.6.144-android15-8-g1234567890ab-4k", "scope": "image-only", "lto": "thin"},
                "artifacts": [
                    {"name": zip_path.name, "size_bytes": len(zip_bytes), "sha256": hashlib.sha256(zip_bytes).hexdigest()},
                    {"name": boot_path.name, "size_bytes": len(boot_bytes), "sha256": hashlib.sha256(boot_bytes).hexdigest()},
                ],
            }
            (art_dir / "build-manifest.json").write_text(json.dumps(manifest), encoding="utf-8")

            ota_dir = tmp_path / "ota"
            written = generate_ota_json.generate_ota_files(
                tmp_path / "artifacts",
                ota_dir,
                repository="tekocheng/kernel-builder",
                tag="marble-r99",
                date_str="2026-12-09",
            )
            self.assertEqual([p.name for p in written], ["ota.json"])
            ota_data = json.loads((ota_dir / "ota.json").read_text(encoding="utf-8"))
            self.assertEqual(ota_data["kernel"]["sha1"], hashlib.sha1(zip_bytes).hexdigest())
            self.assertEqual(ota_data["kernel"]["sha256"], hashlib.sha256(zip_bytes).hexdigest())
            self.assertEqual(ota_data["kernel"]["version"], "6.6.144-android15-8-g1234567890ab-4k")
            self.assertIn("/releases/download/marble-r99/" + zip_path.name, ota_data["kernel"]["link"])
            self.assertIn("/releases/download/marble-r99/" + boot_path.name, ota_data["meta"]["boot_img_link"])

            notes = generate_release_notes.generate_release_notes(
                tmp_path / "artifacts",
                run_number="99",
                run_url="https://github.com/tekocheng/kernel-builder/actions/runs/99",
                ota_url="https://github.com/tekocheng/kernel-builder/releases/download/marble-r99/ota.json",
                fingerprint="0123456789abcdef",
            )
            self.assertIn("Fastboot `boot.img`", notes)
            self.assertIn("In-App Kernel Flasher OTA", notes)
            self.assertIn("ota.json", notes)
            self.assertIn("<!-- autobuild-fingerprint:0123456789abcdef -->", notes)

    def test_check_autobuild_fingerprint_stability(self) -> None:
        fake_shas = {
            ("Evolution-X-Devices/kernel_xiaomi_sm8450", "cnb-6.6"): "a" * 40,
            ("pershoot/KernelSU-Next", "dev-susfs"): "b" * 40,
            ("https://gitlab.com/simonpunk/susfs4ksu.git", "gki-android15-6.6"): "c" * 40,
        }

        def fake_resolver(repo: str, ref: str) -> str:
            return fake_shas.get((repo, ref), "d" * 40)

        state1 = check_autobuild.resolve_upstream_state(
            device_key="marble",
            source_key="evolutionx",
            manager_key="kernelsu-next",
            susfs_choice="latest",
            resolver=fake_resolver,
        )
        state2 = check_autobuild.resolve_upstream_state(
            device_key="marble",
            source_key="evolutionx",
            manager_key="kernelsu-next",
            susfs_choice="latest",
            resolver=fake_resolver,
        )
        self.assertEqual(state1["fingerprint"], state2["fingerprint"])
        self.assertEqual(
            check_autobuild.extract_fingerprint(f"Notes\n<!-- autobuild-fingerprint:{state1['fingerprint']} -->\n"),
            state1["fingerprint"],
        )

    def test_check_patch_conflicts_clean_upstream_and_conflict(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            repo = tmp_path / "repo"
            repo.mkdir()
            git_env = {
                **os.environ,
                "GIT_AUTHOR_NAME": "Test",
                "GIT_AUTHOR_EMAIL": "test@example.com",
                "GIT_COMMITTER_NAME": "Test",
                "GIT_COMMITTER_EMAIL": "test@example.com",
            }
            subprocess.run(["git", "init", "-q", str(repo)], check=True)
            (repo / "hello.txt").write_text("line1\nline2\n", encoding="utf-8")
            subprocess.run(["git", "-C", str(repo), "add", "hello.txt"], check=True)
            subprocess.run(["git", "-C", str(repo), "commit", "-qm", "init"], env=git_env, check=True)

            patches_root = tmp_path / "patches"
            patches_root.mkdir()
            clean_patch = patches_root / "01-clean.patch"
            clean_patch.write_text(
                "--- a/hello.txt\n"
                "+++ b/hello.txt\n"
                "@@ -1,2 +1,3 @@\n"
                " line1\n"
                " line2\n"
                "+line3\n",
                encoding="utf-8",
            )
            bad_patch = patches_root / "02-conflict.patch"
            bad_patch.write_text(
                "--- a/hello.txt\n"
                "+++ b/hello.txt\n"
                "@@ -1,2 +1,2 @@\n"
                "-nonexistent\n"
                "+changed\n"
                " line2\n",
                encoding="utf-8",
            )

            res = check_patch_conflicts.check_patches_on_repo(repo, [clean_patch, bad_patch], patches_root=patches_root)
            self.assertEqual(res[0]["status"], "clean")
            self.assertEqual(res[1]["status"], "conflict")
            # Working tree must be restored clean after check
            self.assertEqual((repo / "hello.txt").read_text(encoding="utf-8"), "line1\nline2\n")

    def test_community_templates_present(self) -> None:
        for rel in (
            ".github/ISSUE_TEMPLATE/bug_report.yml",
            ".github/ISSUE_TEMPLATE/source_request.yml",
            ".github/ISSUE_TEMPLATE/config.yml",
            ".github/pull_request_template.md",
        ):
            path = ROOT / rel
            self.assertTrue(path.is_file(), f"Missing {rel}")
            self.assertGreater(path.stat().st_size, 50)

    def test_regression_fixes_across_workflows_and_scripts(self) -> None:
        # 1. auto-build.yml check job has contents: write to read draft release fingerprints
        #    and uses aospa uname style for aospa-shadedark
        ab_text = (ROOT / ".github" / "workflows" / "auto-build.yml").read_text(encoding="utf-8")
        check_section = ab_text.split("  build:\n", 1)[0]
        self.assertIn("contents: write", check_section)
        self.assertIn("matrix.source == 'aospa-shadedark' && 'aospa' || 'default'", ab_text)

        # 2 & 3. build-pzqqt.yml configures ccache AFTER Restore ccache with 4G, not 2G before restore,
        #        and scripts/pzqqt_ci.sh stages SUSFS metadata outside release/ until Image_susfs succeeds.
        pz_text = (ROOT / ".github" / "workflows" / "build-pzqqt.yml").read_text(encoding="utf-8")
        pz_ci = (ROOT / "scripts" / "pzqqt_ci.sh").read_text(encoding="utf-8")
        self.assertNotIn("ccache --max-size=2G", pz_text)
        self.assertLess(pz_text.index("name: Restore ccache"), pz_text.index("name: Configure ccache after restore"))
        self.assertIn("pzqqt-susfs-meta", pz_ci)
        self.assertIn('rm -f release/susfs-commit.txt release/susfs-version.txt release/manager-susfs-commit.txt', pz_ci)

        # 4. cleanup.yml prunes legacy ccache-v1-* entries completely
        cl_text = (ROOT / ".github" / "workflows" / "cleanup.yml").read_text(encoding="utf-8")
        self.assertIn(r'r"^ccache-(?:bouquet-)?v1-"', cl_text)

        # 5 & 7. build.sh zeroes ccache once per job, keeps ld-thinlto-wrapper out of release/,
        #        and uses render_ak3.py in package_zip.
        from tests.helpers import read_build_sources
        build_sh = read_build_sources()
        self.assertIn(".ccache-zeroed", build_sh)
        self.assertIn('local wrapper="${SRC}/ld-thinlto-wrapper"', build_sh)
        self.assertNotIn('local wrapper="${RELEASE}/ld-thinlto-wrapper"', build_sh)
        self.assertNotIn("<<'PYAK'", build_sh)

        # 6. check_patch_conflicts.py discovers patches for manifest sources (e.g. aospa-shadedark)
        with tempfile.TemporaryDirectory() as tmp:
            pdir = Path(tmp) / "patches"
            (pdir / "aospa-shadedark").mkdir(parents=True)
            (pdir / "aospa-shadedark" / "01-test.patch").write_text("diff\n", encoding="utf-8")
            sources_cfg = json.loads((ROOT / "config" / "sources.json").read_text(encoding="utf-8"))
            targets = check_patch_conflicts.discover_patch_targets(pdir, sources_cfg)
            self.assertIn("aospa-shadedark", targets)

        # 8. build_melt.sh sets compression_level=6
        melt_sh = (ROOT / "scripts" / "build_melt.sh").read_text(encoding="utf-8")
        self.assertIn("compression_level=6", melt_sh)

    def test_second_audit_fixes(self) -> None:
        # Manifest source in check_autobuild tracks underlying kernel repo SHA, not only manifest SHA
        manifest_calls: list[tuple[str, str]] = []

        def fake_resolver(repo: str, ref: str) -> str:
            manifest_calls.append((repo, ref))
            if "kernel_manifest" in repo:
                return "1" * 40
            if "kernel_xiaomi_sm8450" in repo:
                return "2" * 40
            return "3" * 40

        state = check_autobuild.resolve_upstream_state(
            device_key="marble",
            source_key="aospa-shadedark",
            manager_key="kernelsu",
            susfs_choice="none",
            resolver=fake_resolver,
            manifest_resolver=lambda _src: ("https://github.com/aospa-shadedark/kernel_xiaomi_sm8450.git", "calcite"),
        )
        self.assertEqual(state["manifest_sha"], "1" * 40)
        self.assertEqual(state["kernel_sha"], "2" * 40)

        # build.sh uses --retry for manager/nomount curl and hardens reset_kernel_tree
        from tests.helpers import read_build_sources
        build_sh = read_build_sources()
        self.assertIn('curl -fsSL --retry 3 --retry-all-errors "${url}" -o "${SRC}/manager-setup.sh"', build_sh)
        self.assertIn('curl -fsSL --retry 3 --retry-all-errors --path-as-is "${raw}" -o "${SRC}/nomount-setup.sh"', build_sh)
        self.assertIn('git -C "${KERNEL_DIR}" clean -ffdq -e out', build_sh)
        self.assertIn("${KERNEL_DIR}/out/common/drivers/kernelsu", build_sh)

        # generate_ota_json matches Pzqqt suffixed boot.img names (boot-<stem>-ksu-susfs.img)
        with tempfile.TemporaryDirectory() as tmp:
            d = Path(tmp)
            zp = d / "Melt-marble-20261209.zip"
            zp.write_bytes(b"zip")
            other = d / "boot-aaa-other.img"
            other.write_bytes(b"other")
            matched = d / "boot-Melt-marble-20261209-ksu-susfs.img"
            matched.write_bytes(b"melt")
            self.assertEqual(generate_ota_json._find_boot_img_for_zip(zp), matched)

        # apply_kcfi_full_lto handles same-line opening brace
        import apply_kcfi_full_lto
        sample = "static inline void cpu_replace_ttbr1(pgd_t *pgdp) {\n\tfoo();\n}\n"
        self.assertIsNotNone(apply_kcfi_full_lto.INLINE_DEF_RE.search(sample))

    def test_third_audit_fixes(self) -> None:
        # 1. All release workflows use the shared publish-release action, which restricts
        #    checksum uploads to *.zip.sha256 / *.img.sha256 (never internal *.sha256 files)
        for wf_name in ("build-aospa.yml", "build-aosp.yml", "build-custom.yml", "build-pzqqt.yml", "auto-build.yml"):
            text = (ROOT / ".github" / "workflows" / wf_name).read_text(encoding="utf-8")
            self.assertNotIn("-o -name '*.sha256'", text, f"{wf_name} should not upload internal *.sha256 files")
            self.assertIn("./.github/actions/publish-release", text)
        pub_action = (ROOT / ".github" / "actions" / "publish-release" / "action.yml").read_text(encoding="utf-8")
        self.assertNotIn("-o -name '*.sha256'", pub_action)
        self.assertIn("-name '*.zip.sha256'", pub_action)
        self.assertIn("-name '*.img.sha256'", pub_action)

        # 2. write_metadata reproduces nomount=stable (choice value), not raw tag v2.3.1
        with tempfile.TemporaryDirectory() as tmp:
            rel = Path(tmp) / "release"
            rel.mkdir()
            (rel / "test.zip").write_bytes(b"zipdata")
            (rel / "kernel-commit.txt").write_text("a" * 40 + "\n", encoding="utf-8")
            (rel / "manager-commit.txt").write_text("b" * 40 + "\n", encoding="utf-8")
            env = {
                **os.environ,
                "WORKFLOW_FILE": "build-aospa.yml",
                "DEVICE": "marble",
                "ARCH": "arm64",
                "DEVICE_NAME_1": "marble",
                "DEVICE_NAME_2": "marblein",
                "SOURCE_KEY": "aospa-shadedark",
                "SOURCE_DISPLAY": "AOSPA",
                "FETCH": "manifest",
                "MANAGER": "kernelsu-next",
                "MANAGER_DISPLAY": "KernelSU-Next",
                "ENABLE_NOMOUNT": "true",
                "NOMOUNT_CHOICE": "stable",
                "NOMOUNT_REF": "v2.3.1",
                "TOOLCHAIN": "android-r596125",
                "LTO": "thin",
                "BUILD_SCOPE": "image-only",
            }
            subprocess.run(
                [sys.executable, str(SCRIPTS / "write_metadata.py"), "--release-dir", str(rel), "--zip-name", "test.zip"],
                env=env,
                check=True,
                capture_output=True,
                text=True,
            )
            repro = json.loads((rel / "reproduce.json").read_text(encoding="utf-8"))
            self.assertEqual(repro["inputs"]["nomount"], "stable")
            self.assertTrue(any("v2.3.1" in n for n in repro.get("notes", [])))

        # 3. audit_kernel counts Marble-Melt dtb / dtbo.img files inside --dtbs-dir
        import audit_kernel
        with tempfile.TemporaryDirectory() as tmp:
            dtb_dir = Path(tmp) / "_dtb"
            dtb_dir.mkdir()
            (dtb_dir / "dtb").write_bytes(b"dtb")
            (dtb_dir / "dtbo.img").write_bytes(b"dtbo")
            audit = audit_kernel.build_kernel_audit(dtbs_dirs=[dtb_dir])
            self.assertEqual(audit["dtbs_count"], 2)

        # 4 & 5. build.sh exports RELEASE + set -euo pipefail in xargs and retries git fetch
        from tests.helpers import read_build_sources
        build_sh = read_build_sources()
        self.assertIn("git_fetch_retry()", build_sh)
        self.assertIn("export SRC ROOT RELEASE KERNEL_PATH", build_sh)

        # 6. render_ak3 allows kernel_name containing __UPPER__ without false-positive abort
        with tempfile.TemporaryDirectory() as tmp:
            out_sh = Path(tmp) / "anykernel.sh"
            env = {
                **os.environ,
                "AK_KERNEL_STRING": "marble __PRO__ KernelSU",
                "AK_DEVICE_NAME_1": "marble",
                "AK_DEVICE_NAME_2": "marblein",
            }
            subprocess.run(
                [sys.executable, str(SCRIPTS / "render_ak3.py"), str(ROOT / "ak3" / "anykernel.sh"), str(out_sh)],
                env=env,
                check=True,
            )
            self.assertIn("marble __PRO__ KernelSU", out_sh.read_text(encoding="utf-8"))

    def test_autobuild_supports_nomount_droidspaces_kconfig_and_uname_hash(self) -> None:
        calls: list[tuple[str, str]] = []

        def fake_resolver(repo: str, ref: str) -> str:
            calls.append((repo, ref))
            if "nomount" in repo.lower():
                return "9" * 40
            if "susfs" in repo.lower():
                return "2" * 40
            return "1" * 40

        base = check_autobuild.resolve_upstream_state(
            device_key="marble",
            source_key="evolutionx",
            manager_key="kernelsu-next",
            susfs_choice="stable",
            resolver=fake_resolver,
        )
        with_features = check_autobuild.resolve_upstream_state(
            device_key="marble",
            source_key="evolutionx",
            manager_key="kernelsu-next",
            susfs_choice="stable",
            nomount_choice="stable",
            droidspaces=True,
            extra_kconfig="  ntsync,   mglru ",
            uname_hash=False,
            resolver=fake_resolver,
        )
        self.assertNotEqual(base["fingerprint"], with_features["fingerprint"])
        self.assertEqual(with_features["nomount"], "stable")
        self.assertEqual(with_features["nomount_sha"], "9" * 40)
        self.assertEqual(with_features["droidspaces"], "true")
        self.assertEqual(with_features["extra_kconfig"], "ntsync, mglru")
        self.assertEqual(with_features["uname_hash"], "false")

        matrix, rows = check_autobuild.evaluate_autobuild_matrix(
            device_key="marble",
            sources_list=["evolutionx"],
            manager_key="kernelsu-next",
            susfs_choice="stable",
            nomount_choice="stable",
            droidspaces=True,
            extra_kconfig="ntsync, mglru",
            uname_hash=False,
            state_resolver=lambda **kw: with_features,
            fp_fetcher=lambda r, p, t: ("", ""),
        )
        self.assertEqual(len(matrix), 1)
        entry = matrix[0]
        self.assertEqual(entry["nomount"], "stable")
        self.assertEqual(entry["droidspaces"], "true")
        self.assertEqual(entry["extra_kconfig"], "ntsync, mglru")
        self.assertEqual(entry["uname_hash"], "false")
        self.assertEqual(len(rows), 1)

    def test_ci_and_autobuild_audit_regressions(self) -> None:
        # 1. finalize-build composite steps must run under always() on failed jobs.
        finalize_text = (ROOT / ".github" / "actions" / "finalize-build" / "action.yml").read_text(encoding="utf-8")
        self.assertIn("always() && inputs.job_status == 'failure'", finalize_text)
        self.assertRegex(finalize_text, r"(?m)name: Upload build outputs\n\s+if: \$\{\{ always\(\) \}\}")

        # 2. auto-build disables -ab<run_id> when uname_hash is false, normalizes boolean vars, and dry-run skips summary when cancelled.
        ab_wf = (ROOT / ".github" / "workflows" / "auto-build.yml").read_text(encoding="utf-8")
        self.assertIn("USE_UNAME_RUN_ID: ${{ matrix.uname_hash == 'true' && 'auto' || 'off' }}", ab_wf)
        self.assertIn("is_true_flag()", ab_wf)
        self.assertIn("is_false_flag()", ab_wf)
        self.assertIn('is_true_flag "${publish}"', ab_wf)
        dry_wf = (ROOT / ".github" / "workflows" / "dry-run.yml").read_text(encoding="utf-8")
        self.assertIn("if: ${{ !cancelled() && needs.plan.result == 'success' }}", dry_wf)

        # 3. cleanup.yml ccache regex must keep numeric suffixes (e.g. -23) on single-suffix keys.
        import re as _re
        cleanup_wf = (ROOT / ".github" / "workflows" / "cleanup.yml").read_text(encoding="utf-8")
        self.assertIn(r"-\d{6,}(?:-\d+)?$", cleanup_wf)
        m1 = _re.match(r"^(ccache-(?:bouquet-)?v\d+-.+?)-\d{6,}(?:-\d+)?$", "ccache-v2-Linux-marble-evolutionx-custom-llvm-23-48690960354")
        m2 = _re.match(r"^(ccache-(?:bouquet-)?v\d+-.+?)-\d{6,}(?:-\d+)?$", "ccache-v2-Linux-marble-evolutionx-custom-llvm-23-48690960354-0")
        self.assertIsNotNone(m1)
        self.assertIsNotNone(m2)
        self.assertEqual(m1.group(1), m2.group(1))
        self.assertTrue(m1.group(1).endswith("custom-llvm-23"))

        # 4. check_autobuild fingerprint covers lto & build_boot_img, sorts drafts by date, and flags manifest failures.
        def fake_resolver(repo: str, ref: str) -> str:
            return "a" * 40

        s_thin = check_autobuild.resolve_upstream_state(
            device_key="marble", source_key="evolutionx", manager_key="kernelsu-next",
            susfs_choice="stable", lto="thin", build_boot_img=False, resolver=fake_resolver,
        )
        s_full = check_autobuild.resolve_upstream_state(
            device_key="marble", source_key="evolutionx", manager_key="kernelsu-next",
            susfs_choice="stable", lto="full", build_boot_img=False, resolver=fake_resolver,
        )
        s_boot = check_autobuild.resolve_upstream_state(
            device_key="marble", source_key="evolutionx", manager_key="kernelsu-next",
            susfs_choice="stable", lto="thin", build_boot_img=True, resolver=fake_resolver,
        )
        self.assertNotEqual(s_thin["fingerprint"], s_full["fingerprint"])
        self.assertNotEqual(s_thin["fingerprint"], s_boot["fingerprint"])

        # Stale draft returned first by GitHub API must not shadow a newer published release.
        releases = [
            {
                "id": 10,
                "draft": True,
                "tag_name": "autobuild-marble-evolutionx-r1",
                "created_at": "2026-12-01T00:00:00Z",
                "published_at": None,
                "body": "<!-- autobuild-fingerprint:1111111111111111 -->",
            },
            {
                "id": 20,
                "draft": False,
                "tag_name": "autobuild-marble-evolutionx-r2",
                "created_at": "2026-12-10T00:00:00Z",
                "published_at": "2026-12-10T00:00:00Z",
                "body": "<!-- autobuild-fingerprint:2222222222222222 -->",
            },
        ]
        tag, fp = check_autobuild.fetch_last_release_fingerprint(
            "tekocheng/kernel-builder", "autobuild-marble-evolutionx-r", releases=releases
        )
        self.assertEqual(tag, "autobuild-marble-evolutionx-r2")
        self.assertEqual(fp, "2222222222222222")

        # Manifest kernel lookup failure must yield unresolved:manifest-kernel instead of manifest_sha.
        s_manifest_fail = check_autobuild.resolve_upstream_state(
            device_key="marble",
            source_key="aospa-shadedark",
            manager_key="kernelsu",
            susfs_choice="stable",
            resolver=fake_resolver,
            manifest_resolver=lambda _src: ("", ""),
        )
        self.assertTrue(s_manifest_fail["kernel_sha"].startswith("unresolved:"))

        # 5. validate.workflow_choice_options must not bleed into jobs:.
        import validate as validate_mod
        wf_sample = (
            "on:\n"
            "  workflow_dispatch:\n"
            "    inputs:\n"
            "      last_str:\n"
            "        type: string\n"
            "jobs:\n"
            "  build:\n"
            "    steps:\n"
            "      - name: x\n"
            "        type: choice\n"
        )
        self.assertEqual(validate_mod.workflow_choice_options(wf_sample, "last_str"), [])


if __name__ == "__main__":
    unittest.main()
