"""Regression tests for full-codebase audit fixes and zero-emoji hygiene."""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

import auto_retry_run  # noqa: E402
import generate_ota_json  # noqa: E402
import generate_release_notes  # noqa: E402
import preflight_check  # noqa: E402
import susfs_sandbox  # noqa: E402

EMOJI_RE = re.compile(r"[\U0001F000-\U0001FAFF\u2139\u2300-\u23FF\u2600-\u27BF\u2B00-\u2BFF\uFE0F]")


class AuditPass3FixesTests(unittest.TestCase):
    def test_build_pzqqt_passes_ksu_ref_to_susfs_step(self) -> None:
        wf = (ROOT / ".github" / "workflows" / "build-pzqqt.yml").read_text(encoding="utf-8")
        m = re.search(
            r"name:\s*Build kernel Image with KernelSU & SUSFS[\s\S]*?run:\s*bash scripts/pzqqt_ci\.sh build-susfs",
            wf,
        )
        self.assertIsNotNone(m)
        self.assertIn("INPUT_KSU_REF: ${{ inputs.ksu_ref }}", m.group(0))

    def test_auto_build_defers_promote_button_until_release_published(self) -> None:
        wf = (ROOT / ".github" / "workflows" / "auto-build.yml").read_text(encoding="utf-8")
        self.assertIn('defer_promote_button: "true"', wf)
        m = re.search(r"name:\s*Publish auto-build release[\s\S]*$", wf)
        self.assertIsNotNone(m)
        block = m.group(0)
        self.assertIn("telegram_bot_token:", block)
        self.assertIn("telegram_admin_chat_id:", block)
        self.assertIn('notify_promote_ready: "true"', block)

    def test_build_aospa_lkm_passes_topic_map_to_notify_steps(self) -> None:
        wf = (ROOT / ".github" / "workflows" / "build-aospa-lkm.yml").read_text(encoding="utf-8")
        self.assertGreaterEqual(wf.count("TELEGRAM_TOPIC_MAP: ${{ vars.TELEGRAM_TOPIC_MAP }}"), 2)
        script = (ROOT / "scripts" / "notify_lkm_telegram.sh").read_text(encoding="utf-8")
        self.assertIn('tg_resolve_topic_from_map "${TELEGRAM_TOPIC_MAP}" "aospa-lkm"', script)

    def test_bot_extract_release_sha256_and_compat_uname_with_g_prefix(self) -> None:
        script = r"""
import { summarizeLatestReleases, parseCompatUname } from './bot/worker.js';

const shaNm = 'a'.repeat(64);
const shaKsu = 'b'.repeat(64);
const body = [
  '## AOSPA Marble LKM (calcite | KernelSU-Official v3.3.2)',
  '',
  '- **Vermagic:** `5.10.272-calcite-4512be1ce8-m228ad48b-d3c821dc3 SMP preempt mod_unload modversions aarch64`',
  '',
  '### SHA-256 Checksums',
  '```text',
  `${shaNm}  NoMount-marble-calcite-v2.3.1.zip`,
  `${shaKsu}  kernelsu-lkm-KernelSU-Official-calcite-v3.3.2.zip`,
  '```',
  '<!-- release-audit:{"source":"aospa-lkm"} -->',
].join('\n');

const rel = {
  tag_name: 'lkm-calcite-r10',
  name: 'AOSPA Marble LKM (calcite | KernelSU-Official v3.3.2)',
  published_at: '2026-12-13T10:00:00Z',
  html_url: 'https://github.com/tekocheng/kernel-builder/releases/tag/lkm-calcite-r10',
  body,
  assets: [
    { name: 'NoMount-marble-calcite-v2.3.1.zip', size: 150000, download_count: 1 },
    { name: 'kernelsu-lkm-KernelSU-Official-calcite-v3.3.2.zip', size: 155000, download_count: 2 },
  ],
};

const summary = summarizeLatestReleases([rel], 'tekocheng/kernel-builder', 'lkm');
const parsed = parseCompatUname('5.10.226-calcite-g1a2b3c4d5e6f');
console.log(JSON.stringify({ text: summary.text, parsed }));
"""
        proc = subprocess.run(
            ["node", "--input-type=module", "-e", script],
            cwd=str(ROOT),
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        data = json.loads(proc.stdout)
        self.assertIn("aaaaaaaaaaaa", data["text"])
        self.assertNotIn("bbbbbbbbbbbb", data["text"])
        self.assertEqual(data["parsed"]["aospaBranch"], "calcite")
        self.assertEqual(data["parsed"]["aospaSha"], "1a2b3c4d5e6f")

    def test_web_hub_parses_aospa_lkm_vermagic_sha_and_source(self) -> None:
        script = r"""
const fs = require('fs');
const vm = require('vm');
const src = fs.readFileSync('docs/app.js', 'utf8');
const slice = src.slice(src.indexOf('function parseUname'), src.indexOf('function matchManager'));
const ctx = {};
vm.runInNewContext(slice + '\nthis.exports = { parseUname, parseShaMap, matchSource };', ctx);
const { parseUname, parseShaMap, matchSource } = ctx.exports;

const shaNm = 'a'.repeat(64);
const shaKsu = 'b'.repeat(64);
const body = [
  '## AOSPA Marble LKM (calcite | KernelSU-Official v3.3.2)',
  '',
  '- **Vermagic:** `5.10.272-calcite-4512be1ce8-m228ad48b-d3c821dc3 SMP preempt mod_unload modversions aarch64`',
  '',
  '### SHA-256 Checksums',
  '```text',
  `${shaNm}  NoMount-marble-calcite-v2.3.1.zip`,
  `${shaKsu}  kernelsu-lkm-KernelSU-Official-calcite-v3.3.2.zip`,
  '```',
].join('\n');

const out = {
  uname: parseUname(body),
  shaMap: parseShaMap(body),
  matchAospaNoMountOnly: matchSource('lkm-calcite-r9 aospa marble lkm (calcite | nomount) nomount-marble-calcite-v2.3.1.zip', 'AOSPA'),
  matchLkmNoMountOnly: matchSource('lkm-calcite-r9 aospa marble lkm (calcite | nomount) nomount-marble-calcite-v2.3.1.zip', 'AOSPA LKM'),
};
console.log(JSON.stringify(out));
"""
        proc = subprocess.run(
            ["node", "-e", script],
            cwd=str(ROOT),
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        data = json.loads(proc.stdout)
        self.assertTrue(data["uname"].startswith("5.10.272-calcite-4512be1ce8"))
        self.assertEqual(data["shaMap"].get("NoMount-marble-calcite-v2.3.1.zip"), "a" * 64)
        self.assertEqual(data["shaMap"].get("kernelsu-lkm-KernelSU-Official-calcite-v3.3.2.zip"), "b" * 64)
        self.assertEqual(len(data["shaMap"]), 2)
        self.assertFalse(data["matchAospaNoMountOnly"])
        self.assertTrue(data["matchLkmNoMountOnly"])

    def test_preflight_and_sandbox_do_not_apply_510_pin_to_other_branches(self) -> None:
        patch_cfg = {
            "susfs": {
                "repo": "https://gitlab.com/simonpunk/susfs4ksu.git",
                "channels": {
                    "stable": {
                        "ref": "510deadbeef",
                        "refs": {"gki-android12-5.10": "510deadbeef"},
                        "ksu_ref": "510ksucommit",
                        "ksu_refs": {"gki-android12-5.10": "510ksucommit"},
                    }
                },
            }
        }
        _, _, ref_other = preflight_check._resolve_susfs_spec(patch_cfg, "stable", "gki-android15-6.6")
        self.assertEqual(ref_other, "")
        _, ref_510, ksu_510 = susfs_sandbox._resolve_susfs_ref(
            patch_cfg, branch="gki-android12-5.10", channel="stable", susfs_ref_override=""
        )
        self.assertEqual(ref_510, "510deadbeef")
        self.assertEqual(ksu_510, "510ksucommit")
        _, ref_66, ksu_66 = susfs_sandbox._resolve_susfs_ref(
            patch_cfg, branch="gki-android15-6.6", channel="stable", susfs_ref_override=""
        )
        self.assertEqual(ref_66, "")
        self.assertEqual(ksu_66, "")

    def test_ota_and_release_notes_ignore_restore_boot_zip(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            art = root / "artifacts"
            out = root / "ota"
            art.mkdir()
            (art / "restore-boot-marble.zip").write_bytes(b"restore")
            (art / "sukisu-marble-20261213.zip").write_bytes(b"kernel")
            written = generate_ota_json.generate_ota_files(
                art, out, repository="tekocheng/kernel-builder", tag="marble-aospa-r1"
            )
            self.assertEqual([p.name for p in written], ["ota.json"])
            payload = json.loads((out / "ota.json").read_text(encoding="utf-8"))
            self.assertIn("sukisu-marble-20261213.zip", payload["kernel"]["link"])
            self.assertNotIn("restore-boot-marble.zip", payload["kernel"]["link"])

            notes = generate_release_notes.generate_release_notes(
                art,
                repository="tekocheng/kernel-builder",
            )
            self.assertIn("sukisu-marble-20261213.zip", notes)
            self.assertNotIn("restore-boot-marble.zip", notes)

    def test_auto_retry_preserves_manager_ref_from_plan_env(self) -> None:
        item = auto_retry_run._plan_env_to_repro_item(
            {
                "DEVICE": "marble",
                "LTO": "full",
                "SOURCE_KEY": "aospa-shadedark",
                "MANAGER_LIST": "kernelsu",
                "MANAGER_REF_OVERRIDE": "v3.3.2",
                "SUSFS_REQUESTED": "false",
            },
            "build-aospa.yml",
        )
        self.assertIsNotNone(item)
        self.assertEqual(item["inputs"].get("manager_ref"), "v3.3.2")

    def test_plan_cli_invalid_extra_kconfig_exits_cleanly_without_traceback(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            out_env = Path(td) / "plan.env"
            proc = subprocess.run(
                [
                    sys.executable,
                    str(ROOT / "scripts" / "plan.py"),
                    "write-plan",
                    "--device",
                    "marble",
                    "--kernel-source",
                    "aospa-shadedark",
                    "--manager",
                    "kernelsu",
                    "--extra-kconfig",
                    "INVALID_TOKEN!!!",
                    "--out",
                    str(out_env),
                ],
                cwd=str(ROOT),
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertNotEqual(proc.returncode, 0)
            self.assertIn("::error::", proc.stderr)
            self.assertNotIn("Traceback (most recent call last)", proc.stderr)

    def test_compile_sh_recreates_thinlto_cache_dir_after_clear(self) -> None:
        text = (ROOT / "scripts" / "lib" / "compile.sh").read_text(encoding="utf-8")
        self.assertIn('rm -rf "${HOME}/.cache/thinlto"\n          mkdir -p "${HOME}/.cache/thinlto"', text)

    def test_promote_release_fallback_source_key_parsing(self) -> None:
        script = (ROOT / "scripts" / "promote_release.sh").read_text(encoding="utf-8")
        m = re.search(r"python3 - .*?<<'PY'\n([\s\S]*?)\nPY", script)
        self.assertIsNotNone(m)
        py_src = m.group(1)
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            for tag, expected in (
                ("marble-evolutionx-r42", "evolutionx"),
                ("autobuild-marble-aospa-r42", "aospa"),
                ("marble-aospa-shadedark-r12", "aospa-shadedark"),
                ("lkm-calcite-r10", "aospa-lkm"),
            ):
                meta_p = root / f"{tag}.json"
                env_p = root / f"{tag}.env"
                zips_p = root / f"{tag}.zips"
                meta_p.write_text(
                    json.dumps(
                        {
                            "tagName": tag,
                            "name": "Test Release",
                            "isDraft": True,
                            "isPrerelease": False,
                            "body": "No audit marker body",
                            "assets": [{"name": "marble-test.zip"}],
                        }
                    ),
                    encoding="utf-8",
                )
                proc = subprocess.run(
                    [sys.executable, "-c", py_src, str(meta_p), str(env_p), str(zips_p)],
                    capture_output=True,
                    text=True,
                    check=False,
                )
                self.assertEqual(proc.returncode, 0, proc.stderr)
                env_txt = env_p.read_text(encoding="utf-8")
                self.assertIn(f"SOURCE_KEY={expected}", env_txt, f"tag={tag} env={env_txt}")

    def test_zero_emojis_across_scripts_workflows_and_docs(self) -> None:
        skip_dirs = {".git", "node_modules", "public", "__pycache__", ".aistudio", "patches", "preview-downloads", "tests"}
        offenders: list[str] = []
        for dirpath, dirnames, filenames in os.walk(ROOT):
            dirnames[:] = [d for d in sorted(dirnames) if d not in skip_dirs]
            for fn in sorted(filenames):
                if fn.endswith((".png", ".jpg", ".ico", ".woff2", ".bin", ".zip", ".patch")):
                    continue
                p = Path(dirpath) / fn
                try:
                    txt = p.read_text(encoding="utf-8")
                except UnicodeDecodeError:
                    continue
                if EMOJI_RE.search(txt):
                    offenders.append(str(p.relative_to(ROOT)))
        self.assertEqual(offenders, [], f"Found unexpected emojis in: {offenders}")


if __name__ == "__main__":
    unittest.main()
