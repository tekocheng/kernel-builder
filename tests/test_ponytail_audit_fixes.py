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

    def test_dwarves_and_btf_kmi_guard_present(self) -> None:
        common_sh = SCRIPTS / "lib" / "common.sh"
        compile_sh = SCRIPTS / "lib" / "compile.sh"
        if not common_sh.is_file() or not compile_sh.is_file():
            self.skipTest("Private scripts/ not hydrated")
        self.assertIn("dwarves", common_sh.read_text(encoding="utf-8"))
        ctext = compile_sh.read_text(encoding="utf-8")
        self.assertIn('want_btf="true"', ctext)
        self.assertIn("CONFIG_DEBUG_INFO_BTF_MODULES=y", ctext)

    def test_ak3_uninstall_ksu_lkm_removes_ksu_config(self) -> None:
        common = (ROOT / "ak3" / "common.sh").read_text(encoding="utf-8")
        self.assertIn('exists ksu_config', common)
        self.assertIn('rm ksu_config', common)


if __name__ == "__main__":
    unittest.main()
