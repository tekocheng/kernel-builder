"""Unit tests for Pre-Flight Patch & Kconfig Conflict Guard (Patch 0006)."""

from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import preflight_check  # noqa: E402


def _init_git_tree(path: Path, files: dict[str, str]) -> Path:
    path.mkdir(parents=True, exist_ok=True)
    subprocess.run(["git", "init", "-q"], cwd=path, check=True)
    subprocess.run(["git", "config", "user.name", "Test"], cwd=path, check=True)
    subprocess.run(["git", "config", "user.email", "test@example.com"], cwd=path, check=True)
    for rel, content in files.items():
        fp = path / rel
        fp.parent.mkdir(parents=True, exist_ok=True)
        fp.write_text(content, encoding="utf-8")
    subprocess.run(["git", "add", "."], cwd=path, check=True)
    subprocess.run(["git", "commit", "-q", "-m", "init"], cwd=path, check=True)
    return path


class TestPreflightCheck(unittest.TestCase):
    def test_valid_kconfig_and_clean_local_patch(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            t = Path(tmp)
            kdir = _init_git_tree(
                t / "kernel",
                {
                    "fs/Makefile": "obj-y += open.o\n",
                    "kernel/sys.c": "int foo(void) {\n\treturn 1;\n}\n",
                },
            )
            pdir = t / "patches"
            (pdir / "evolutionx").mkdir(parents=True)
            (pdir / "evolutionx" / "01-clean.patch").write_text(
                "diff --git a/kernel/sys.c b/kernel/sys.c\n"
                "--- a/kernel/sys.c\n"
                "+++ b/kernel/sys.c\n"
                "@@ -1,3 +1,3 @@\n"
                " int foo(void) {\n"
                "-\treturn 1;\n"
                "+\treturn 2;\n"
                " }\n",
                encoding="utf-8",
            )
            rep = preflight_check.run_preflight(
                device="marble",
                source_key="evolutionx",
                susfs="none",
                extra_kconfig="bbr, CONFIG_TEST_PREFLIGHT=y",
                patches_dir=pdir,
                kernel_dir=kdir,
            )
            self.assertTrue(rep["ok"], rep)
            self.assertEqual(rep["kconfig"]["status"], "ok")
            self.assertEqual(len(rep["patches"]), 1)
            self.assertEqual(rep["patches"][0]["status"], "clean")
            md = preflight_check.render_markdown(rep)
            self.assertIn("**PASS**", md)
            self.assertIn("evolutionx/01-clean.patch", md)

    def test_invalid_extra_kconfig_fails_fast(self) -> None:
        rep = preflight_check.run_preflight(
            device="marble",
            source_key="evolutionx",
            susfs="none",
            extra_kconfig="nonexistent_preset_xyz",
        )
        self.assertFalse(rep["ok"])
        self.assertEqual(rep["kconfig"]["status"], "error")
        self.assertTrue(any("extra_kconfig" in e for e in rep["errors"]))

    def test_conflicting_local_patch_detected_and_cli_exits_nonzero(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            t = Path(tmp)
            kdir = _init_git_tree(
                t / "kernel",
                {"kernel/sys.c": "int bar(void) {\n\treturn 42;\n}\n"},
            )
            pdir = t / "patches"
            (pdir / "common").mkdir(parents=True)
            (pdir / "common" / "01-bad.patch").write_text(
                "diff --git a/kernel/sys.c b/kernel/sys.c\n"
                "--- a/kernel/sys.c\n"
                "+++ b/kernel/sys.c\n"
                "@@ -1,3 +1,3 @@\n"
                " int missing_fn(void) {\n"
                "-\treturn 1;\n"
                "+\treturn 2;\n"
                " }\n",
                encoding="utf-8",
            )
            rep = preflight_check.run_preflight(
                device="marble",
                source_key="evolutionx",
                susfs="none",
                patches_dir=pdir,
                kernel_dir=kdir,
            )
            self.assertFalse(rep["ok"])
            self.assertEqual(rep["patches"][0]["status"], "conflict")
            tg_html = preflight_check.render_telegram_html(rep, run_url="https://example.test/run/1")
            self.assertIn("BLOCKED", tg_html)
            self.assertIn("common/01-bad.patch", tg_html)

    def test_susfs_builtin_and_conflict_detection(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            t = Path(tmp)
            fake_susfs = t / "50_add_susfs.patch"
            fake_susfs.write_text(
                "diff --git a/fs/open.c b/fs/open.c\n"
                "--- a/fs/open.c\n"
                "+++ b/fs/open.c\n"
                "@@ -1,5 +1,6 @@\n"
                " /* open.c header */\n"
                "-int open_file(void) {\n"
                "+int open_file_susfs(void) {\n"
                "+/* susfs hook */\n"
                " return 0;\n"
                " }\n"
                " /* open.c footer */\n",
                encoding="utf-8",
            )
            # Built-in SUSFS detected via fs/Makefile
            k_builtin = _init_git_tree(
                t / "k-builtin",
                {"fs/Makefile": "obj-$(CONFIG_KSU_SUSFS) += susfs.o\n", "fs/open.c": "int x;\n"},
            )
            rep_b = preflight_check.run_preflight(
                device="marble",
                source_key="evolutionx",
                susfs="latest",
                patches_dir=t / "empty-patches",
                kernel_dir=k_builtin,
                susfs_patch_file=fake_susfs,
            )
            self.assertTrue(rep_b["ok"], rep_b)
            self.assertEqual(rep_b["susfs_result"]["status"], "builtin")

            # Conflicting SUSFS patch fails guard
            k_conflict = _init_git_tree(
                t / "k-conflict",
                {"fs/Makefile": "obj-y += open.o\n", "fs/open.c": "void completely_different(void) {}\n"},
            )
            rep_c = preflight_check.run_preflight(
                device="marble",
                source_key="evolutionx",
                susfs="latest",
                patches_dir=t / "empty-patches",
                kernel_dir=k_conflict,
                susfs_patch_file=fake_susfs,
            )
            self.assertFalse(rep_c["ok"])
            self.assertEqual(rep_c["susfs_result"]["status"], "conflict")

    def test_cli_json_output_and_soft_fail(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            t = Path(tmp)
            json_out = t / "report.json"
            gh_out = t / "gh.out"
            rc = preflight_check.main(
                [
                    "--device",
                    "marble",
                    "--source",
                    "evolutionx",
                    "--susfs",
                    "none",
                    "--extra-kconfig",
                    "invalid_tok_123",
                    "--json-out",
                    str(json_out),
                    "--github-output",
                    str(gh_out),
                    "--soft-fail",
                ]
            )
            self.assertEqual(rc, 0)
            data = json.loads(json_out.read_text(encoding="utf-8"))
            self.assertFalse(data["ok"])
            self.assertIn("preflight_ok=false", gh_out.read_text(encoding="utf-8"))

    def test_workflow_bot_and_hub_wiring(self) -> None:
        wf = (ROOT / ".github" / "workflows" / "preflight.yml").read_text(encoding="utf-8")
        self.assertIn("scripts/preflight_check.py", wf)
        ab = (ROOT / ".github" / "workflows" / "auto-build.yml").read_text(encoding="utf-8")
        self.assertIn("AUTOBUILD_PREFLIGHT_GUARD", ab)
        self.assertIn("scripts/preflight_check.py", ab)

        # Verify bot/worker.js parsePreflightCommand via Node
        js_bot = """
import { parsePreflightCommand, getOpsAction } from './bot/worker.js';
const a = parsePreflightCommand('evox stable kconfig=ntsync,bbr ref=main notg');
if (a.workflow !== 'preflight.yml') throw new Error('bad workflow');
if (a.inputs.kernel_source !== 'evolutionx') throw new Error('bad source');
if (a.inputs.susfs !== 'stable') throw new Error('bad susfs');
if (a.inputs.extra_kconfig !== 'ntsync,bbr') throw new Error('bad kconfig: ' + a.inputs.extra_kconfig);
if (a.inputs.source_ref !== 'main') throw new Error('bad ref');
if (a.inputs.notify_telegram !== 'false') throw new Error('bad notify');
const bad = parsePreflightCommand('source=doesnotexist');
if (!bad.error) throw new Error('expected error for bad source');
const op = getOpsAction('preflight');
if (!op || op.workflow !== 'preflight.yml') throw new Error('missing preflight ops action');
console.log('BOT_OK');
"""
        res = subprocess.run(["node", "--input-type=module", "-e", js_bot], cwd=ROOT, capture_output=True, text=True, check=False)
        self.assertEqual(res.returncode, 0, res.stderr + res.stdout)
        self.assertIn("BOT_OK", res.stdout)

        # Verify docs/app.js buildGhWorkflowCommand supports preflight.yml
        js_hub = """
const hub = require('./docs/app.js');
const cmd = hub.buildGhWorkflowCommand({
  workflow: 'preflight.yml',
  repo: 'tekocheng/kernel-builder',
  device: 'marble',
  source: 'lineage',
  susfs: 'stable',
  extraKconfig: 'ntsync',
  sendTelegram: true,
});
if (!cmd.includes('gh workflow run preflight.yml')) throw new Error('missing preflight.yml: ' + cmd);
if (!cmd.includes('kernel_source=lineage')) throw new Error('missing source: ' + cmd);
if (!cmd.includes('notify_telegram=true')) throw new Error('missing notify: ' + cmd);
console.log('HUB_OK');
"""
        res2 = subprocess.run(["node", "-e", js_hub], cwd=ROOT, capture_output=True, text=True, check=False)
        self.assertEqual(res2.returncode, 0, res2.stderr + res2.stdout)
        self.assertIn("HUB_OK", res2.stdout)


if __name__ == "__main__":
    unittest.main()
