"""Regression tests for ponytail-audit fixes across kernel-builder and kernel-builder-core."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "scripts"
if SCRIPTS.is_dir() and str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))


class PonytailAuditFixesTests(unittest.TestCase):
    def test_kb1_kb2_existing_release_draft_guards(self) -> None:
        pub = (ROOT / ".github" / "actions" / "publish-release" / "action.yml").read_text(encoding="utf-8")
        self.assertIn('gh release edit "${RELEASE_TAG}" --draft', pub)
        self.assertIn('[[ "${RELEASE_DRAFT}" == "true" ]] && edit_flags+=(--draft)', pub)

        lkm = (ROOT / ".github" / "workflows" / "build-aospa-lkm.yml").read_text(encoding="utf-8")
        self.assertIn('[[ "$DRAFT_RELEASE" == "true" ]] && edit_extra+=(--draft)', lkm)
        self.assertIn('gh release edit "$tag" "${edit_extra[@]}"', lkm)

    def test_kb3_wizard_does_not_misclassify_ak3_mentioning_lkm(self) -> None:
        wiz_path = (ROOT / "docs" / "js" / "wizard_compare.js").as_posix()
        script = f"""
        const core = {{
          classifySourceText: (rel) => `${{rel.name || ''}} ${{rel.body || ''}}`.toLowerCase(),
          matchSource: (hay, label) => label === 'AOSPA LKM' && hay.includes('lkm'),
          matchManager: () => false,
          detectReleaseSourceLabel: (rel) => (String(rel.tag_name || '').startsWith('lkm-') ? 'AOSPA LKM' : 'AOSPA'),
          parseAuditMarker: () => null,
        }};
        const wiz = require({json.dumps(wiz_path)});
        wiz.initWizardCore(core);
        const ak3Rel = {{
          tag_name: 'marble-aospa-r99',
          name: 'AOSPA Marble r99',
          body: 'Supports KernelSU LKM and GKI modules.',
          assets: [{{ name: 'marble-aospa-shadedark-ksu-20261224.zip' }}],
        }};
        const lkmRel = {{
          tag_name: 'lkm-vauxite-r12',
          name: 'AOSPA Marble LKM',
          body: 'LKM release',
          assets: [{{ name: 'kernelsu-lkm-vauxite.zip' }}],
        }};
        console.log(JSON.stringify({{
          ak3Method: wiz.detectInstallMethod(ak3Rel, ak3Rel.assets[0]).method,
          lkmMethod: wiz.detectInstallMethod(lkmRel, lkmRel.assets[0]).method,
        }}));
        """
        proc = subprocess.run(["node", "-e", script], capture_output=True, text=True, check=False)
        self.assertEqual(proc.returncode, 0, f"node failed: {proc.stderr}")
        out = json.loads(proc.stdout.strip())
        self.assertNotEqual(out["ak3Method"], "aospa-lkm")
        self.assertEqual(out["lkmMethod"], "aospa-lkm")

    def test_core_fixes_when_scripts_hydrated(self) -> None:
        if not (SCRIPTS / "gh_http.py").is_file():
            self.skipTest("Private scripts/ not hydrated")
        if str(SCRIPTS) not in sys.path:
            sys.path.insert(0, str(SCRIPTS))

        import gh_http
        import prune_releases
        import state_backup
        from channel_mgr import store as ch_store

        # CORE-5: double-truncated HTML must never leave orphaned closing tags
        nested = "<b><i><u>" + ("x" * 200) + "</u></i></b>"
        truncated = gh_http._truncate_html_utf16(nested, 40)
        self.assertLessEqual(len(truncated.encode("utf-16-le")) // 2, 40)
        self.assertEqual(truncated.count("<b>"), truncated.count("</b>"))
        self.assertEqual(truncated.count("<i>"), truncated.count("</i>"))
        self.assertEqual(truncated.count("<u>"), truncated.count("</u>"))

        # CORE-1: render_state_body caps posts_by_tag to MAX_TRACKED_TAGS while keeping active slot tags
        state = ch_store.make_empty_state()
        state["targets"]["@chan"] = {"slots": {"aospa|ksu": {"tag": "tag-000"}}}
        for i in range(120):
            state["posts_by_tag"][f"tag-{i:03d}"] = [{"chat_id": "@chan", "message_id": i + 1}]
        rendered = ch_store.render_state_body(state)
        parsed = ch_store.parse_state_body(rendered)
        self.assertLessEqual(len(parsed["posts_by_tag"]), ch_store.MAX_TRACKED_TAGS)
        self.assertIn("tag-000", parsed["posts_by_tag"])
        self.assertIn("tag-119", parsed["posts_by_tag"])

        # CORE-4: prune_releases.main exits 1 when errors are reported
        with mock.patch.object(
            prune_releases,
            "prune_releases",
            return_value={
                "mode": "per-source",
                "keep_per_source": 3,
                "total_scanned": 5,
                "groups": {"aospa": 5},
                "deleted_releases": [],
                "deleted_tags": [],
                "errors": ["tag-1: HTTP 403"],
            },
        ):
            rc = prune_releases.main(["--repository", "tekocheng/kernel-builder"])
        self.assertEqual(rc, 1)

        # CORE-7: state_backup raises on corrupt config JSON and invalid repo slug
        with tempfile.TemporaryDirectory() as td:
            cfg_dir = Path(td)
            (cfg_dir / "patch.json").write_text("{corrupt", encoding="utf-8")
            with self.assertRaises(ValueError):
                state_backup.export_state_bundle(
                    "tekocheng/kernel-builder",
                    "tok",
                    config_dir=cfg_dir,
                    config_files=("patch.json",),
                    gh_request=lambda *_a, **_kw: [],
                )
        with self.assertRaises(ValueError):
            state_backup.restore_state_bundle(
                {"schema_version": 1, "sha256": state_backup.compute_states_sha256({}), "states": {}},
                "../bad/repo",
                "tok",
            )

        # CORE-11: create_auto_pr.sh blocks ././scripts/build.sh
        with tempfile.TemporaryDirectory() as td:
            body_file = Path(td) / "body.md"
            body_file.write_text("test\n", encoding="utf-8")
            proc = subprocess.run(
                [
                    "bash",
                    str(SCRIPTS / "create_auto_pr.sh"),
                    "--branch",
                    "test-branch",
                    "--title",
                    "test",
                    "--body-file",
                    str(body_file),
                    "--file",
                    "././scripts/build.sh",
                ],
                cwd=ROOT,
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertNotEqual(proc.returncode, 0)
            self.assertIn("Refusing to stage protected", proc.stderr)

    def test_bianca_uname_suffix_matches_stock_order_without_hash(self) -> None:
        if not (SCRIPTS / "lib" / "patches.sh").is_file():
            self.skipTest("Private scripts/ not hydrated")
        with tempfile.TemporaryDirectory() as td:
            kdir = Path(td) / "kernel"
            out = kdir / "out"
            (kdir / "scripts").mkdir(parents=True)
            out.mkdir(parents=True)
            # Minimal Linux 6.6 setlocalversion (no .scmversion) and scripts/config stub
            (kdir / "scripts" / "setlocalversion").write_text("#!/bin/sh\necho ok\n", encoding="utf-8")
            cfg_stub = kdir / "scripts" / "config"
            cfg_stub.write_text(
                "#!/usr/bin/env bash\n"
                "file=''\n"
                "while [[ $# -gt 0 ]]; do\n"
                "  case \"$1\" in\n"
                "    --file) file=\"$2\"; shift 2 ;;\n"
                "    --set-str) sed -i -E \"s|^CONFIG_${2}=.*|CONFIG_${2}=\\\"${3}\\\"|\" \"$file\"; shift 3 ;;\n"
                "    -d) sed -i -E \"s|^CONFIG_${2}=.*|# CONFIG_${2} is not set|\" \"$file\"; shift 2 ;;\n"
                "    *) shift ;;\n"
                "  esac\n"
                "done\n",
                encoding="utf-8",
            )
            cfg_stub.chmod(0o755)
            (kdir / "build.config.common").write_text("BRANCH=android15-6.6\nKMI_GENERATION=8\n", encoding="utf-8")
            (out / ".config").write_text(
                'CONFIG_LOCALVERSION="-[Re]Shinomiya"\n# CONFIG_LOCALVERSION_AUTO is not set\n',
                encoding="utf-8",
            )
            script = (
                f'KERNEL_DIR="{kdir}"\n'
                'UNAME_HASH="true"\n'
                'UNAME_RUN_ID="auto"\n'
                'KERNEL_NAME=""\n'
                'log() { :; }\n'
                f'source "{SCRIPTS / "lib" / "patches.sh"}"\n'
                f'configure_uname_suffix "{out}" ""\n'
                'printf "SUFFIX=%s\\n" "${UNAME_SCM_SUFFIX}"\n'
                f'grep "^CONFIG_LOCALVERSION=" "{out}/.config"\n'
            )
            proc = subprocess.run(["bash", "-c", script], capture_output=True, text=True, check=False)
            self.assertEqual(proc.returncode, 0, proc.stderr)
            self.assertIn("SUFFIX=-android15-8-[Re]Shinomiya", proc.stdout)
            self.assertIn('CONFIG_LOCALVERSION=""', proc.stdout)

    def test_check_patch_conflicts_exits_nonzero_and_annotates_on_error(self) -> None:
        if not (SCRIPTS / "check_patch_conflicts.py").is_file():
            self.skipTest("Private scripts/ not hydrated")
        import io
        from contextlib import redirect_stdout
        from unittest import mock
        import check_patch_conflicts as cpc

        fake_reports = [
            {
                "source": "lunaris",
                "ref": "5.10.276",
                "head": "clone-error",
                "results": [{"patch": "*", "status": "error", "detail": "fatal: couldn't find remote ref 5.10.276"}],
            }
        ]
        buf = io.StringIO()
        with mock.patch.object(cpc, "run_check", return_value=(True, fake_reports)):
            with redirect_stdout(buf):
                rc = cpc.main(["--patches-dir", str(ROOT / "patches"), "--sources", str(ROOT / "config" / "sources.json")])
        self.assertEqual(rc, 1)
        self.assertIn("::error::lunaris (clone-error): *", buf.getvalue())

        buf_ok = io.StringIO()
        ok_reports = [
            {
                "source": "lunaris",
                "ref": "16.2",
                "head": "659697747281",
                "results": [{"patch": "optional/ntsync.patch", "status": "clean", "detail": "ok"}],
            }
        ]
        with mock.patch.object(cpc, "run_check", return_value=(False, ok_reports)):
            with redirect_stdout(buf_ok):
                rc_ok = cpc.main(["--patches-dir", str(ROOT / "patches"), "--sources", str(ROOT / "config" / "sources.json")])
        self.assertEqual(rc_ok, 0)
        self.assertNotIn("::error::", buf_ok.getvalue())

    def test_dwarves_and_btf_kmi_guard_catches_defconfig_drop(self) -> None:
        common_sh = SCRIPTS / "lib" / "common.sh"
        compile_sh = SCRIPTS / "lib" / "compile.sh"
        if not common_sh.is_file() or not compile_sh.is_file():
            self.skipTest("Private scripts/ not hydrated")
        self.assertIn("dwarves", common_sh.read_text(encoding="utf-8"))

        # Behavioral test: stub `make` drops CONFIG_DEBUG_INFO_BTF during gki_defconfig
        # (simulating missing/old pahole). make_kernel must still detect want_btf from
        # source gki_defconfig and abort.
        with tempfile.TemporaryDirectory() as td:
            root_d = Path(td)
            kdir = root_d / "kernel"
            bin_d = root_d / "bin"
            rel_d = root_d / "release"
            src_d = root_d / "src"
            for d in (kdir / "arch" / "arm64" / "configs" / "vendor", kdir / "scripts" / "kconfig", bin_d, rel_d, src_d):
                d.mkdir(parents=True, exist_ok=True)
            (kdir / "arch" / "arm64" / "configs" / "gki_defconfig").write_text(
                "CONFIG_MODULES=y\nCONFIG_MODVERSIONS=y\nCONFIG_DEBUG_INFO_BTF=y\nCONFIG_MODULE_ALLOW_BTF_MISMATCH=y\n",
                encoding="utf-8",
            )
            (kdir / "arch" / "arm64" / "configs" / "vendor" / "extra.config").write_text(
                'CONFIG_LOCALVERSION="-[Re]Shinomiya"\n',
                encoding="utf-8",
            )
            (kdir / "scripts" / "config").write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
            (kdir / "scripts" / "config").chmod(0o755)
            (kdir / "scripts" / "kconfig" / "merge_config.sh").write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
            (kdir / "scripts" / "kconfig" / "merge_config.sh").chmod(0o755)
            # Fake make writes .config WITHOUT CONFIG_DEBUG_INFO_BTF on gki_defconfig
            (bin_d / "make").write_text(
                "#!/usr/bin/env bash\n"
                "out=''; target=''\n"
                "for a in \"$@\"; do\n"
                "  case \"$a\" in O=*) out=\"${a#O=}\" ;; esac\n"
                "  target=\"$a\"\n"
                "done\n"
                "if [[ \"$target\" == \"gki_defconfig\" ]]; then\n"
                "  printf 'CONFIG_MODULES=y\\nCONFIG_MODVERSIONS=y\\n# CONFIG_DEBUG_INFO_BTF is not set\\n' > \"${out}/.config\"\n"
                "fi\n"
                "exit 0\n",
                encoding="utf-8",
            )
            (bin_d / "make").chmod(0o755)
            script = (
                f'PATH="{bin_d}:$PATH"\n'
                f'ROOT="{ROOT}"\n'
                f'KERNEL_DIR="{kdir}"\n'
                f'SRC="{src_d}"\n'
                f'RELEASE="{rel_d}"\n'
                f'TOOLCHAIN_BIN="{bin_d}"\n'
                'ARCH=arm64 DEFCONFIG_MODE=gki_fragments GKI_FRAGMENTS="vendor/extra.config"\n'
                'USE_CCACHE=false TOOLCHAIN_MAX_JOBS="" USE_UNAME_STYLE=default KERNEL_NAME=""\n'
                'MANAGER=none ENABLE_SUSFS=false BUILTIN_NOMOUNT=false ENABLE_NOMOUNT=false\n'
                'ENABLE_DROIDSPACES=false LTO=none EXTRA_KCONFIG="" CONFIG_ONLY=1\n'
                'KBUILD_BUILD_USER=kleaf KBUILD_BUILD_HOST=build-host\n'
                'log() { printf "%s\\n" "$*"; }\n'
                'die() { printf "::error::%s\\n" "$*" >&2; exit 1; }\n'
                'configure_uname_suffix() { :; }\n'
                f'source "{compile_sh}"\n'
                'make_kernel\n'
            )
            proc = subprocess.run(["bash", "-c", script], capture_output=True, text=True, check=False)
            self.assertNotEqual(proc.returncode, 0, "make_kernel must abort when gki_defconfig drops BTF")
            self.assertIn("CONFIG_DEBUG_INFO_BTF/BTF_MODULES dropped", proc.stderr)

    def test_in_tree_nomount_skips_external_setup(self) -> None:
        patches_sh = SCRIPTS / "lib" / "patches.sh"
        if not patches_sh.is_file():
            self.skipTest("Private scripts/ not hydrated")
        with tempfile.TemporaryDirectory() as td:
            kdir = Path(td) / "kernel"
            rel_d = Path(td) / "release"
            (kdir / "fs" / "nomount").mkdir(parents=True)
            rel_d.mkdir(parents=True)
            script = (
                f'KERNEL_DIR="{kdir}" RELEASE="{rel_d}"\n'
                'BUILTIN_NOMOUNT=false ENABLE_NOMOUNT=true NOMOUNT_REF=dev NOMOUNT_REPO=https://invalid.example/nomount\n'
                'log() { printf "%s\\n" "$*"; }\n'
                'die() { printf "%s\\n" "$*" >&2; exit 1; }\n'
                f'source "{patches_sh}"\n'
                'apply_nomount\n'
            )
            proc = subprocess.run(["bash", "-c", script], capture_output=True, text=True, check=False)
            self.assertEqual(proc.returncode, 0, proc.stderr)
            self.assertIn("in-tree", (rel_d / "nomount-version.txt").read_text(encoding="utf-8"))

    def test_audit_kernel_records_symvers_and_btf_keys(self) -> None:
        if not (SCRIPTS / "audit_kernel.py").is_file():
            self.skipTest("Private scripts/ not hydrated")
        import audit_kernel

        with tempfile.TemporaryDirectory() as td:
            cfg = Path(td) / ".config"
            sv = Path(td) / "vmlinux.symvers"
            cfg.write_text(
                "CONFIG_MODULES=y\nCONFIG_MODVERSIONS=y\nCONFIG_DEBUG_INFO_BTF=y\n"
                "CONFIG_DEBUG_INFO_BTF_MODULES=y\nCONFIG_MODULE_ALLOW_BTF_MISMATCH=y\nCONFIG_PAHOLE_VERSION=131\n",
                encoding="utf-8",
            )
            sv.write_text("0x12345678\tprintk\tvmlinux\tEXPORT_SYMBOL\n", encoding="utf-8")
            rep = audit_kernel.build_kernel_audit(config_file=cfg, symvers_path=sv)
            self.assertEqual(rep["symvers"]["symbols"], 1)
            self.assertTrue(rep["symvers"]["modversions_active"])
            self.assertEqual(rep["config"]["tracked"]["DEBUG_INFO_BTF_MODULES"], "y")
            self.assertEqual(rep["config"]["tracked"]["PAHOLE_VERSION"], "131")

    def test_quality_gate_actions_fail_closed(self) -> None:
        fin = (ROOT / ".github" / "actions" / "finalize-build" / "action.yml").read_text(encoding="utf-8")
        pub = (ROOT / ".github" / "actions" / "publish-release" / "action.yml").read_text(encoding="utf-8")
        self.assertIn("inputs.job_status == 'success' && 'false'", fin)
        self.assertIn('not (m.parent / "quality-gate.json").is_file()', pub)
        self.assertIn("is not True", pub)

    def test_autobuild_matrix_lto_auto_resolves_per_source(self) -> None:
        if not (SCRIPTS / "check_autobuild.py").is_file():
            self.skipTest("Private scripts/ not hydrated")
        import check_autobuild

        def fake_state(**kw):
            return {
                "device": kw["device_key"],
                "source": kw["source_key"],
                "kernel_sha": "a" * 40,
                "manager": kw["manager_key"],
                "manager_sha": "b" * 40,
                "susfs": kw["susfs_choice"],
                "susfs_sha": "c" * 40,
                "fingerprint": "deadbeef12345678",
            }

        matrix, _ = check_autobuild.evaluate_autobuild_matrix(
            device_key="marble",
            sources_list=["bianca", "evolutionx", "pixelos", "lineage"],
            manager_key="kernelsu-next",
            susfs_choice="stable",
            lto="auto",
            force=True,
            state_resolver=fake_state,
            fp_fetcher=lambda _r, _p, _t: ("", ""),
        )
        by_src = {m["source"]: m["lto"] for m in matrix}
        self.assertEqual(by_src["bianca"], "none")
        self.assertEqual(by_src["evolutionx"], "none")
        self.assertEqual(by_src["pixelos"], "none")
        self.assertEqual(by_src["lineage"], "thin")

    def test_quality_gate_fails_single_variant_zero_symvers(self) -> None:
        if not (SCRIPTS / "quality_gate.py").is_file():
            self.skipTest("Private scripts/ not hydrated")
        import quality_gate

        with tempfile.TemporaryDirectory() as td:
            rdir = Path(td)
            (rdir / "marble-bianca-kernelsu-20261226.zip").write_bytes(b"PK" + b"\x00" * (2 * 1024 * 1024))
            (rdir / "build-manifest.json").write_text(
                json.dumps({"build": {"scope": "image-only"}, "manager": {"key": "kernelsu"}, "features": {}}),
                encoding="utf-8",
            )
            (rdir / "kernel-audit.json").write_text(
                json.dumps({
                    "image_size_bytes": 40 * 1024 * 1024,
                    "config": {"ksu": "y", "tracked": {"MODVERSIONS": "y"}},
                    "symvers": {"symbols": 10, "digest": "abc", "modversions_active": False},
                }),
                encoding="utf-8",
            )
            rep = quality_gate.evaluate_release_dir(rdir)
            self.assertFalse(rep["passed"])
            self.assertTrue(any("0x00000000" in f for f in rep["failures"]))

    def test_web_hub_breksu_filter_no_false_positives_and_lto_auto(self) -> None:
        app_js = (ROOT / "docs" / "app.js").read_text(encoding="utf-8")
        self.assertNotIn('includes("bre")', app_js)
        self.assertIn('h.includes("breksu")', app_js)
        self.assertIn('opts.lto || "auto"', app_js)
        idx_html = (ROOT / "docs" / "index.html").read_text(encoding="utf-8")
        self.assertIn('<option value="auto" selected>', idx_html)

    def test_ak3_uninstall_ksu_lkm_removes_ksu_config(self) -> None:
        common = (ROOT / "ak3" / "common.sh").read_text(encoding="utf-8")
        self.assertIn('exists ksu_config', common)
        self.assertIn('rm ksu_config', common)

    def test_yank_release_saves_posts_by_tag_and_respects_topic_id(self) -> None:
        if not (SCRIPTS / "channel_mgr" / "handlers.py").is_file():
            self.skipTest("Private scripts/ not hydrated")
        from channel_mgr import handlers as ch_handlers
        from channel_mgr.store import LocalFileStateStore

        with tempfile.TemporaryDirectory() as td:
            st_file = Path(td) / "state.json"
            rel_file = Path(td) / "rel.json"
            rel_file.write_text(json.dumps({"id": 7, "tag_name": "marble-r1", "name": "R1", "body": "ok"}), encoding="utf-8")
            st_file.write_text(json.dumps({
                "v": 1,
                "targets": {
                    "-1001:12": {"chat_id": "-1001", "topic_id": "12", "slots": {"s1": {"tag": "marble-r1"}}},
                    "-1001:34": {"chat_id": "-1001", "topic_id": "34", "slots": {"s1": {"tag": "marble-r1"}}},
                },
                "posts_by_tag": {"marble-r1": [{"chat_id": "-1001", "message_id": 9}], "marble-old": [{"chat_id": "-1001", "message_id": 5}]},
            }), encoding="utf-8")
            store = LocalFileStateStore(st_file, release_json_path=rel_file)
            ch_handlers.handle_yank_release(store, tag="marble-r1", chat_id="-1001", topic_id="12")
            saved = store.load()
            self.assertNotIn("s1", saved["targets"]["-1001:12"]["slots"])
            self.assertIn("s1", saved["targets"]["-1001:34"]["slots"])
            self.assertNotIn("marble-r1", saved["posts_by_tag"])

            rel_file.write_text(json.dumps({"id": 8, "tag_name": "marble-old", "name": "Old", "body": "ok"}), encoding="utf-8")
            ch_handlers.handle_yank_release(store, tag="marble-old")
            self.assertNotIn("marble-old", store.load()["posts_by_tag"])

    def test_prune_releases_normalizes_bre_and_baka_aliases(self) -> None:
        if not (SCRIPTS / "prune_releases.py").is_file():
            self.skipTest("Private scripts/ not hydrated")
        import prune_releases

        self.assertEqual(prune_releases._normalize_variant_token("bre"), "breksu")
        self.assertEqual(prune_releases._normalize_variant_token("baka"), "bakasu")

    def test_dispatch_reproduce_accepts_lto_auto_and_rejects_zero_checkboxes(self) -> None:
        if not (SCRIPTS / "dispatch_reproduce.py").is_file():
            self.skipTest("Private scripts/ not hydrated")
        import dispatch_reproduce

        with tempfile.TemporaryDirectory() as td:
            repro = Path(td) / "repro.json"
            repro.write_text(json.dumps({
                "workflow": "build-aosp.yml",
                "inputs": {"kernel_source": "bianca", "build_kernelsu": "true", "lto": "thin"},
            }), encoding="utf-8")
            rc = dispatch_reproduce.main([
                "--repository", "tekocheng/kernel-builder",
                "--reproduce-file", str(repro),
                "--override-lto", "auto",
                "--dry-run",
            ])
            self.assertEqual(rc, 0)

        resolved_custom, _ = dispatch_reproduce.filter_and_apply_overrides(
            "build-custom.yml",
            {"managers": "kernelsu"},
            workflows_dir=ROOT / ".github" / "workflows",
            override_manager="breksu",
        )
        self.assertEqual(resolved_custom["managers"], "breksu")
        with self.assertRaises(SystemExit):
            dispatch_reproduce.filter_and_apply_overrides(
                "build-custom.yml",
                {"managers": "kernelsu"},
                workflows_dir=ROOT / ".github" / "workflows",
                override_manager="nonexistent-mgr",
            )

    def test_plan_matrix_resolves_lto_auto_for_66_sources(self) -> None:
        if not (SCRIPTS / "plan.py").is_file():
            self.skipTest("Private scripts/ not hydrated")
        import io
        from contextlib import redirect_stdout
        from types import SimpleNamespace
        import plan

        expected_tc = {
            "bianca": "alchemist-24",
            "evolutionx": "android-r510928",
            "pixelos": "android-r510928",
        }
        for src, tc in expected_tc.items():
            with tempfile.TemporaryDirectory() as td:
                gh_out = Path(td) / "gh_out.txt"
                buf = io.StringIO()
                args = SimpleNamespace(
                    device="marble",
                    kernel_source=src,
                    source_ref="",
                    custom_type="manifest",
                    custom_source="",
                    custom_path="",
                    manager="kernelsu",
                    manager_ref="",
                    toolchain="auto",
                    lto="auto",
                    build_scope="image-only",
                    github_output=str(gh_out),
                )
                with redirect_stdout(buf):
                    plan.emit_matrix(args)
                rows = json.loads(buf.getvalue())["include"]
                self.assertEqual(rows[0]["lto"], "none", src)
                self.assertEqual(rows[0]["toolchain"], tc, src)
                self.assertIn("lto=none\n", gh_out.read_text(encoding="utf-8"))

    def test_preflight_susfs_stable_fails_on_unpinned_branch(self) -> None:
        if not (SCRIPTS / "preflight_check.py").is_file():
            self.skipTest("Private scripts/ not hydrated")
        import preflight_check

        patch_cfg = {
            "susfs": {
                "repo": "https://gitlab.com/simonpunk/susfs4ksu.git",
                "channels": {"stable": {"refs": {"gki-android12-5.10": "abc123"}}},
            }
        }
        with self.assertRaises(ValueError):
            preflight_check._resolve_susfs_spec(patch_cfg, "stable", "gki-android15-6.6")

    def test_tools_directory_normalizes_static_snapshot_and_hub_filters(self) -> None:
        import shutil
        node = shutil.which("node")
        if not node:
            self.skipTest("node not installed")
        script = (
            "const fs = require('fs');\n"
            "const tools = require('./docs/js/tools_directory.js');\n"
            "const metrics = require('./docs/js/metrics.js');\n"
            "const snap = JSON.parse(fs.readFileSync('./docs/data/tools-releases.json', 'utf8'));\n"
            "const ksuRaw = snap.items.find(i => i.id === 'kernelsu');\n"
            "const card = tools.normalizeSnapshotToolItem(ksuRaw);\n"
            "if (!card || card.title !== 'KernelSU' || !card.version || !card.downloadUrl || !card.releaseUrl) {\n"
            "  throw new Error('Bad normalized card: ' + JSON.stringify(card));\n"
            "}\n"
            "metrics.initMetricsCore({ SOURCES: ['All', 'AOSPA LKM', 'Bianca Project'], classifySourceText: () => 'lkm', matchSource: (h, s) => s === 'AOSPA LKM' });\n"
            "const lbl = metrics.detectReleaseSourceLabel({ body: '' }, { source: 'bianca' });\n"
            "if (lbl !== 'Bianca Project') throw new Error('Wrong metrics label: ' + lbl);\n"
            "const appSrc = fs.readFileSync('./docs/app.js', 'utf8');\n"
            "if (!appSrc.includes('if (mgr === \"Menu\") return h.includes(\"menu\") || h.includes(\"image-menu\");')) {\n"
            "  throw new Error('Menu filter not using lowercased h');\n"
            "}\n"
        )
        proc = subprocess.run([node, "-e", script], cwd=str(ROOT), capture_output=True, text=True, check=False)
        self.assertEqual(proc.returncode, 0, proc.stderr)

    def test_susfs_seccomp_backport_fix_removes_null_sighand_only_when_locked(self) -> None:
        if not (SCRIPTS / "apply_susfs_compat.py").is_file():
            self.skipTest("Private scripts/ not hydrated")
        import apply_susfs_compat as asc

        app_profile_src = (
            "#elif LINUX_VERSION_CODE >= KERNEL_VERSION(6, 6, 0)\n"
            "    fake->flags |= PF_EXITING;\n"
            "    fake->sighand = NULL;\n"
            "#endif\n"
        )
        with tempfile.TemporaryDirectory() as td:
            kdir = Path(td) / "kernel"
            ksu_dir = Path(td) / "ksu"
            (kdir / "kernel").mkdir(parents=True)
            (ksu_dir / "kernel" / "policy").mkdir(parents=True)
            ap = ksu_dir / "kernel" / "policy" / "app_profile.c"

            # 1. Kernel without sighand->siglock backport stays untouched
            (kdir / "kernel" / "seccomp.c").write_text(
                "void seccomp_filter_release(struct task_struct *tsk)\n{\n\tWARN_ON(tsk->sighand != NULL);\n}\n",
                encoding="utf-8",
            )
            ap.write_text(app_profile_src, encoding="utf-8")
            self.assertFalse(asc.fix_seccomp_release_backport(kdir, ksu_dir))
            self.assertIn("fake->sighand = NULL;", ap.read_text(encoding="utf-8"))

            # 2. Kernel with 6.6/6.11 sighand->siglock backport strips fake->sighand = NULL
            (kdir / "kernel" / "seccomp.c").write_text(
                "void seccomp_filter_release(struct task_struct *tsk)\n{\n\tif (WARN_ON((tsk->flags & PF_EXITING) == 0)) return;\n\tspin_lock_irq(&tsk->sighand->siglock);\n}\n",
                encoding="utf-8",
            )
            self.assertTrue(asc.fix_seccomp_release_backport(kdir, ksu_dir))
            patched = ap.read_text(encoding="utf-8")
            self.assertIn("fake->flags |= PF_EXITING;", patched)
            self.assertNotIn("fake->sighand = NULL;", patched)


if __name__ == "__main__":
    unittest.main()
