from __future__ import annotations

import json
import os
import re
import stat
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

import check_susfs_updates as csu  # noqa: E402
import lkm_repack_nomount as lrn  # noqa: E402
import manage_root_manager as mrm  # noqa: E402
import proof_susfs_pr as psp  # noqa: E402
import write_metadata as wm  # noqa: E402


class AuditPass2FixesTests(unittest.TestCase):
    def test_proof_official_ksu_uses_unique_temp_dir_and_cleans_parent(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            work_dir = Path(tmp) / "work"
            hook_patch = Path(tmp) / "10_enable.patch"
            hook_patch.write_text("diff --git a/kernel/Kconfig b/kernel/Kconfig\n", encoding="utf-8")
            seen_dirs: list[Path] = []

            def fake_clone(url: str, ref: str, dest: Path, sparse_paths=None):
                seen_dirs.append(dest)
                dest.mkdir(parents=True, exist_ok=True)
                (dest / "kernel").mkdir(parents=True, exist_ok=True)
                (dest / "kernel" / "Kconfig").write_text("config KSU_SUSFS\n", encoding="utf-8")
                return True, ""

            with (
                mock.patch.object(psp.cpc, "_shallow_clone", side_effect=fake_clone),
                mock.patch.object(psp.sa, "_git_head", return_value="abcdef1234567890"),
            ):
                r1 = psp.proof_official_ksu(ksu_repo="tiann/KernelSU", ksu_ref="main", hook_patch=hook_patch, work_dir=work_dir)
                r2 = psp.proof_official_ksu(ksu_repo="tiann/KernelSU", ksu_ref="main", hook_patch=hook_patch, work_dir=work_dir)

            self.assertEqual(r1["status"], "BUILTIN")
            self.assertEqual(r2["status"], "BUILTIN")
            self.assertEqual(len(seen_dirs), 2)
            self.assertNotEqual(seen_dirs[0], seen_dirs[1])
            # Both unique parent directories must be cleaned up cleanly.
            self.assertEqual(list(work_dir.iterdir()), [])

    def test_defer_promote_button_and_publish_release_wiring(self) -> None:
        finalize_yml = (ROOT / ".github/actions/finalize-build/action.yml").read_text(encoding="utf-8")
        publish_yml = (ROOT / ".github/actions/publish-release/action.yml").read_text(encoding="utf-8")
        self.assertIn("defer_promote_button:", finalize_yml)
        self.assertIn("DEFER_PROMOTE_BUTTON: ${{ inputs.defer_promote_button }}", finalize_yml)
        self.assertIn("notify_promote_ready:", publish_yml)
        self.assertIn("allow_empty_on_partial:", publish_yml)
        self.assertIn("promote:ask:", publish_yml)
        self.assertLess(publish_yml.index("gh release create"), publish_yml.index("promote:ask:"))

        for wf_name in ("build-aospa.yml", "build-aosp.yml", "build-custom.yml", "build-pzqqt.yml"):
            txt = (ROOT / ".github/workflows" / wf_name).read_text(encoding="utf-8")
            self.assertIn('defer_promote_button: "true"', txt, wf_name)
            self.assertIn('notify_promote_ready: "true"', txt, wf_name)

        for wf_name in ("build-aospa.yml", "build-aosp.yml", "build-custom.yml", "build-aospa-lkm.yml"):
            txt = (ROOT / ".github/workflows" / wf_name).read_text(encoding="utf-8")
            self.assertIn("needs.build.result == 'failure'", txt, wf_name)

        auto_retry_yml = (ROOT / ".github/workflows/auto-retry.yml").read_text(encoding="utf-8")
        self.assertNotIn("TELEGRAM_CHAT_ID:", auto_retry_yml)
        self.assertIn("TELEGRAM_ADMIN_CHAT_ID: ${{ secrets.TELEGRAM_ADMIN_CHAT_ID || vars.TELEGRAM_ADMIN_CHAT_ID }}", auto_retry_yml)
        self.assertIn("TELEGRAM_TOPIC_ID: ${{ secrets.TELEGRAM_TOPIC_ID || vars.TELEGRAM_TOPIC_ID }}", auto_retry_yml)

        promote_yml = (ROOT / ".github/workflows/promote-release.yml").read_text(encoding="utf-8")
        self.assertIn("TELEGRAM_TOPIC_MAP: ${{ vars.TELEGRAM_TOPIC_MAP }}", promote_yml)

    def test_notify_telegram_defer_promote_button_and_cwd_independent_managers_json(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            bin_dir = tmp_path / "bin"
            bin_dir.mkdir()
            curl_log = tmp_path / "curl.log"
            stub_curl = bin_dir / "curl"
            stub_curl.write_text(
                f"""#!/usr/bin/env bash
cat >> "{curl_log}"
printf 'ARGS: %s\\n---\\n' "$*" >> "{curl_log}"
out=""
while (( $# > 0 )); do
  if [[ "$1" == "-o" ]]; then out="$2"; shift 2; continue; fi
  shift
done
[[ -n "$out" ]] && printf '{{"ok":true,"result":{{"message_id":42}}}}' > "$out"
""",
                encoding="utf-8",
            )
            stub_curl.chmod(0o755)

            rel_dir = tmp_path / "release"
            rel_dir.mkdir()
            (rel_dir / "kernel-release.txt").write_text("5.10.200-AOSPA\n", encoding="utf-8")
            zip_file = rel_dir / "AOSPA-marble-test.zip"
            zip_file.write_bytes(b"PK\x05\x06" + b"\x00" * 18)

            custom_mgrs = tmp_path / "managers.json"
            custom_mgrs.write_text(
                json.dumps({"myksu": {"display": "MyKSU", "repo": "org/myksu", "aliases": ["mk"]}}),
                encoding="utf-8",
            )

            env = {
                **os.environ,
                "PATH": f"{bin_dir}:{os.environ.get('PATH', '')}",
                "TELEGRAM_BOT_TOKEN": "123:tok",
                "TELEGRAM_CHAT_ID": "@publicchan",
                "TELEGRAM_ADMIN_CHAT_ID": "999999",
                "TELEGRAM_PROMOTE_ONLY": "true",
                "DEFER_PROMOTE_BUTTON": "true",
                "RELEASE_TAG": "aospa-test-1",
                "JOB_STATUS": "success",
                "DEVICE": "marble",
                "SOURCE": "aospa-shadedark",
                "MANAGER": "mk",
                "RELEASE_DIR": str(rel_dir),
                "MANAGERS_JSON": str(custom_mgrs),
                "REPO_URL": "https://github.com/tekocheng/kernel-builder",
            }
            # Run from outside the repo root to prove config/managers.json lookup is CWD-independent.
            res = subprocess.run(
                ["bash", str(ROOT / "scripts/notify_telegram.sh")],
                cwd=str(tmp_path),
                env=env,
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(res.returncode, 0, res.stderr)
            logged = curl_log.read_text(encoding="utf-8")
            self.assertNotIn("Promote to Public", logged)
            self.assertIn("draft pending", logged)
            self.assertIn("#myksu", logged)

    def test_aospa_lkm_ksu_version_regex_parses_all_variants(self) -> None:
        aospa_sh = (ROOT / "scripts/aospa_lkm.sh").read_text(encoding="utf-8")
        m = re.search(r'ksu_version="\$\((grep[^\n]+)\)"', aospa_sh)
        self.assertIsNotNone(m, "Could not locate ksu_version parser in scripts/aospa_lkm.sh")
        cmd_tpl = m.group(1)

        samples = {
            "-- KernelSU version: 12345\n": "12345",
            "-- SukiSU version: 42310 [v3.0.0-abc123]\n": "42310",
            "-- BakaSU version code: 31850\n": "31850",
            "-- KernelSU-Next version: 32010  \n": "32010",
        }
        with tempfile.TemporaryDirectory() as tmp:
            for idx, (line, expected) in enumerate(samples.items()):
                lf = Path(tmp) / f"build-{idx}.log"
                lf.write_text(f"compiling...\n{line}done\n", encoding="utf-8")
                res = subprocess.run(
                    ["bash", "-c", f'log_file="$1"; {cmd_tpl}', "_", str(lf)],
                    capture_output=True,
                    text=True,
                    check=True,
                )
                self.assertEqual(res.stdout.strip(), expected, line)

    def test_promote_release_topic_map_multichat_admin_topic_and_50mb_guard(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            bin_dir = tmp_path / "bin"
            bin_dir.mkdir()
            curl_log = tmp_path / "curl.log"
            zip_payload = b"PK\x05\x06" + b"A" * 64
            import hashlib

            zip_sha = hashlib.sha256(zip_payload).hexdigest()
            asset_src = tmp_path / "assets"
            asset_src.mkdir()
            (asset_src / "AOSPA-marble.zip").write_bytes(zip_payload)
            (asset_src / "SHA256SUMS.txt").write_text(f"{zip_sha}  AOSPA-marble.zip\n", encoding="utf-8")

            release_json = {
                "tagName": "aospa-shadedark-marble-r5",
                "name": "AOSPA Marble r5",
                "isDraft": True,
                "isPrerelease": False,
                "body": (
                    "| Kernel `uname` | `5.10.200-AOSPA` |\n"
                    "| Manager | KernelSU |\n"
                    '<!-- release-audit: {"source":"aospa-shadedark"} -->\n'
                ),
                "assets": [{"name": "AOSPA-marble.zip"}, {"name": "SHA256SUMS.txt"}],
            }
            rel_json_path = tmp_path / "rel.json"
            rel_json_path.write_text(json.dumps(release_json), encoding="utf-8")

            (bin_dir / "gh").write_text(
                f"""#!/usr/bin/env bash
if [[ "$1" == "release" && "$2" == "view" ]]; then
  cat "{rel_json_path}"
  exit 0
fi
if [[ "$1" == "release" && "$2" == "download" ]]; then
  dir=""; pat=""
  while (( $# > 0 )); do
    case "$1" in
      --dir) dir="$2"; shift 2 ;;
      --pattern) pat="$2"; shift 2 ;;
      *) shift ;;
    esac
  done
  cp "{asset_src}/${{pat}}" "${{dir}}/${{pat}}"
  exit 0
fi
exit 0
""",
                encoding="utf-8",
            )
            (bin_dir / "gh").chmod(0o755)

            (bin_dir / "curl").write_text(
                f"""#!/usr/bin/env bash
url_cfg="$(cat)"
printf 'URL: %s\\nARGS: %s\\n===\\n' "$url_cfg" "$*" >> "{curl_log}"
out=""
while (( $# > 0 )); do
  if [[ "$1" == "-o" ]]; then out="$2"; shift 2; continue; fi
  shift
done
[[ -n "$out" && "$out" != "/dev/null" ]] && printf '{{"ok":true,"result":{{"message_id":77}}}}' > "$out"
""",
                encoding="utf-8",
            )
            (bin_dir / "curl").chmod(0o755)

            # 1) Normal upload: multi-chat + TELEGRAM_TOPIC_MAP + inline override + multi-admin with :topic
            env = {
                **os.environ,
                "PATH": f"{bin_dir}:{os.environ.get('PATH', '')}",
                "TELEGRAM_BOT_TOKEN": "123:tok",
                "TELEGRAM_CHAT_ID": "-100111,-100222:77",
                "TELEGRAM_TOPIC_MAP": "aospa-shadedark=42,evolutionx=99",
                "TELEGRAM_ADMIN_CHAT_ID": "-100999:55,12345",
                "TELEGRAM_AUTO_PIN": "true",
            }
            res = subprocess.run(
                ["bash", str(ROOT / "scripts/promote_release.sh"), "aospa-shadedark-marble-r5"],
                env=env,
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(res.returncode, 0, res.stderr + res.stdout)
            log1 = curl_log.read_text(encoding="utf-8")
            self.assertIn("chat_id=-100111", log1)
            self.assertIn("message_thread_id=42", log1)
            self.assertIn("chat_id=-100222", log1)
            self.assertIn("message_thread_id=77", log1)
            self.assertIn("chat_id=-100999", log1)
            self.assertIn("message_thread_id=55", log1)
            self.assertIn("chat_id=12345", log1)
            self.assertNotIn("actions/runs/", log1)
            self.assertNotIn("Run Logs", log1)

            # 2) >50 MB guard triggers text fallback instead of sendDocument
            curl_log.unlink()
            env_big = {**env, "MAX_ZIP_BYTES": "10", "TELEGRAM_CHAT_ID": "-100111"}
            res2 = subprocess.run(
                ["bash", str(ROOT / "scripts/promote_release.sh"), "aospa-shadedark-marble-r5"],
                env=env_big,
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(res2.returncode, 0, res2.stderr + res2.stdout)
            log2 = curl_log.read_text(encoding="utf-8")
            self.assertNotIn("sendDocument", log2)
            self.assertIn("too large for Telegram", log2)
            self.assertNotIn("actions/runs/", log2)
            self.assertNotIn("Run Logs", log2)

    def test_notify_lkm_telegram_honors_admin_inline_topic(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            bin_dir = tmp_path / "bin"
            bin_dir.mkdir()
            curl_log = tmp_path / "curl.log"
            (bin_dir / "curl").write_text(
                f"""#!/usr/bin/env bash
cat >/dev/null
printf 'ARGS: %s\\n===\\n' "$*" >> "{curl_log}"
out=""
while (( $# > 0 )); do
  if [[ "$1" == "-o" ]]; then out="$2"; shift 2; continue; fi
  shift
done
[[ -n "$out" ]] && printf '{{"ok":true,"result":{{"message_id":9}}}}' > "$out"
""",
                encoding="utf-8",
            )
            (bin_dir / "curl").chmod(0o755)

            env = {
                **os.environ,
                "PATH": f"{bin_dir}:{os.environ.get('PATH', '')}",
                "TELEGRAM_BOT_TOKEN": "123:tok",
                "TELEGRAM_TOPIC_ID": "111",
                "TELEGRAM_ADMIN_CHAT_ID": "-100999:88,55555",
                "JOB_STATUS": "failure",
                "SOURCE_BRANCH": "calcite",
                "KSU_VARIANT": "KernelSU-Official",
                "RUN_NUMBER": "7",
            }
            res = subprocess.run(
                ["bash", str(ROOT / "scripts/notify_lkm_telegram.sh")],
                env=env,
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(res.returncode, 0, res.stderr)
            logged = curl_log.read_text(encoding="utf-8")
            self.assertIn("chat_id=-100999", logged)
            self.assertIn("message_thread_id=88", logged)
            self.assertIn("chat_id=55555", logged)
            # Admin without inline :topic must NOT inherit public TELEGRAM_TOPIC_ID=111.
            self.assertNotIn("message_thread_id=111", logged)

    def test_check_susfs_updates_prefers_recommended_ref_on_rollback(self) -> None:
        results = [
            {
                "branch": "gki-android12-5.10",
                "status_label": "Update available (rolled back)",
                "has_update": True,
                "has_daily_tip_commits": False,
                "pinned_ref": "111111111111",
                "latest_release_ref": "999999999999",
                "latest_release_version": "v2.0.0",
                "latest_tip_ref": "999999999999",
                "recommended_susfs_ref": "222222222222",
                "pinned_ksu_ref": "aaaa1111",
                "recommended_ksu_ref": "bbbb2222",
                "ksu_changed": True,
                "susfs_rollback": {"rolled_back": True, "depth": 2},
            }
        ]
        md = csu.render_step_summary(results)
        tg = csu.render_telegram_message(results)
        self.assertIn('"gki-android12-5.10": "222222222222"', md)
        self.assertIn("222222222222", tg)
        self.assertNotIn("999999999999", tg)

    def test_write_metadata_filters_undeclared_manager_inputs(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            fake_root = Path(tmp)
            (fake_root / "config").mkdir(parents=True)
            (fake_root / ".github/workflows").mkdir(parents=True)
            (fake_root / "config/managers.json").write_text(
                json.dumps(
                    {
                        "kernelsu": {"display": "KernelSU", "repo": "tiann/KernelSU"},
                        "extra-mgr": {"display": "ExtraMgr", "repo": "org/extramgr"},
                    }
                ),
                encoding="utf-8",
            )
            (fake_root / ".github/workflows/build-custom.yml").write_text(
                (ROOT / ".github/workflows/build-custom.yml").read_text(encoding="utf-8"),
                encoding="utf-8",
            )
            ctx = {
                "device": {"key": "marble"},
                "source": {
                    "key": "custom",
                    "fetch_method": "git",
                    "repository": "org/kernel",
                    "requested_revision": "main",
                    "manifest_repository": "",
                    "manifest_revision": "",
                    "kernel_path": ".",
                    "commit": "abcdef123456",
                },
                "manager": {"key": "extra-mgr", "commit": ""},
                "features": {
                    "susfs": False,
                    "susfs_requested_revision": "",
                    "nomount": False,
                    "nomount_revision": "",
                    "droidspaces": False,
                    "extra_kconfig": "",
                    "custom_patches": [],
                },
                "compiler": {"name": "android-r596125"},
                "build": {
                    "scope": "image-menu",
                    "lto": "thin",
                    "uname_hash": True,
                    "uname_run_id": "auto",
                    "kernel_name": "",
                    "extra_kconfig": "",
                },
            }
            fake_file = fake_root / "scripts/write_metadata.py"
            fake_file.parent.mkdir(parents=True, exist_ok=True)
            with mock.patch.object(wm, "__file__", str(fake_file)):
                payload, _ = wm.build_reproduce_spec(ctx, {"WORKFLOW_FILE": "build-custom.yml"}, "")
            self.assertNotIn("build_extra_mgr", payload["inputs"])
            self.assertIn("build_kernelsu", payload["inputs"])

    def test_manage_root_manager_respects_25_input_cap_and_presets(self) -> None:
        custom_text = (ROOT / ".github/workflows/build-custom.yml").read_text(encoding="utf-8")
        self.assertEqual(mrm._count_dispatch_inputs(custom_text), 25)
        with tempfile.TemporaryDirectory() as tmp:
            wf_copy = Path(tmp) / "build-custom.yml"
            wf_copy.write_text(custom_text, encoding="utf-8")
            changed, msg = mrm._add_checkbox_to_build_workflow(wf_copy, key="extra-mgr", display="ExtraMgr")
            self.assertFalse(changed)
            self.assertIn("25/25", msg)

    def test_lkm_repack_rejects_zip_symlinks_and_leading_slash(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            bad_link_zip = tmp_path / "symlink.zip"
            with zipfile.ZipFile(bad_link_zip, "w") as zf:
                zi = zipfile.ZipInfo("evil-link")
                zi.create_system = 3
                zi.external_attr = (stat.S_IFLNK | 0o777) << 16
                zf.writestr(zi, "/etc/passwd")
            with self.assertRaises(SystemExit) as ctx_link:
                lrn._safe_extract_zip(bad_link_zip, tmp_path / "out1")
            self.assertIn("Symlink", str(ctx_link.exception))

            bad_abs_zip = tmp_path / "abs.zip"
            with zipfile.ZipFile(bad_abs_zip, "w") as zf:
                zf.writestr("/etc/evil", "nope")
            with self.assertRaises(SystemExit) as ctx_abs:
                lrn._safe_extract_zip(bad_abs_zip, tmp_path / "out2")
            self.assertIn("Unsafe", str(ctx_abs.exception))

    def test_cleanup_workflow_regex_matches_aospa_lkm_ccache_not_clang(self) -> None:
        cleanup_yml = (ROOT / ".github/workflows/cleanup.yml").read_text(encoding="utf-8")
        m = re.search(r'm = re\.match\(r"([^"]+)", key\)', cleanup_yml)
        self.assertIsNotNone(m)
        pat = re.compile(m.group(1))

        m_lkm = pat.match("aospa-lkm-calcite-ccache-kernelsu-official-123456789")
        self.assertIsNotNone(m_lkm)
        self.assertEqual(m_lkm.group(1), "aospa-lkm-calcite-ccache-kernelsu-official")

        m_std = pat.match("ccache-v2-marble-aospa-shadedark-thin-123456789-1")
        self.assertIsNotNone(m_std)
        self.assertEqual(m_std.group(1), "ccache-v2-marble-aospa-shadedark-thin")

        self.assertIsNone(pat.match("aospa-lkm-calcite-clang-r596125"))
        self.assertIsNone(pat.match("toolchain-v1-android-r596125"))

    def test_fetch_sh_tsv_split_preserves_empty_middle_column(self) -> None:
        script = r"""
set -euo pipefail
row=$'https://github.com/org/repo\t\tkernel/path'
row="${row%$'\r'}"
u="${row%%$'\t'*}"
rest="${row#*$'\t'}"
r="${rest%%$'\t'*}"
p="${rest#*$'\t'}"
printf 'u=[%s] r=[%s] p=[%s]\n' "$u" "$r" "$p"
"""
        res = subprocess.run(["bash", "-c", script], capture_output=True, text=True, check=True)
        self.assertEqual(res.stdout.strip(), "u=[https://github.com/org/repo] r=[] p=[kernel/path]")

    def test_worker_js_fixes_via_node(self) -> None:
        worker_url = (ROOT / "bot/worker.js").as_uri()
        node_code = f"""
import assert from 'node:assert/strict';
import worker, {{ summarizeRunLogs, renderCompatMessage, renderMenu }} from '{worker_url}';

// 1) Bug #5: summarizeRunLogs truncates on line boundaries with balanced HTML tags
const bigJobs = Array.from({{ length: 4 }}, (_, i) => ({{
  id: 100 + i,
  name: `build-job-${{i}} <very-long-name>`,
  conclusion: 'failure',
  steps: [{{ number: 1, name: 'Compile <kernel>', conclusion: 'failure' }}],
}}));
const anns = {{}};
for (const j of bigJobs) {{
  anns[String(j.id)] = [
    {{ annotation_level: 'failure', message: 'error: ' + 'x<y>&z '.repeat(50) }},
    {{ annotation_level: 'failure', message: 'error: ' + 'a<b>&c '.repeat(50) }},
    {{ annotation_level: 'failure', message: 'error: ' + 'm<n>&p '.repeat(50) }},
  ];
}}
const logMsg = summarizeRunLogs(
  {{ id: 99, name: 'Build Kernel', run_number: 5, conclusion: 'failure', html_url: 'https://github.com/o/r/actions/runs/99' }},
  bigJobs,
  anns,
  'o/r',
);
assert.ok(logMsg.text.length <= 3900);
assert.equal((logMsg.text.match(/<b>/g) || []).length, (logMsg.text.match(/<\\/b>/g) || []).length);
assert.equal((logMsg.text.match(/<code>/g) || []).length, (logMsg.text.match(/<\\/code>/g) || []).length);

// 2) Bug #16: renderMenu for kind 'z' works without dead nested code
const menuZ = renderMenu({{ kind: 'z', v: 0, s: 1, h: 1, tw: 0, dr: 0, k: 0 }});
assert.ok(menuZ.text.includes('Build Kernel Bouquet / Melt'));

// 3) Bug #6: renderCompatMessage falls back anonymously when Actions-only GH_TOKEN gets 403
const origFetch = globalThis.fetch;
try {{
  globalThis.fetch = async (url, init = {{}}) => {{
    if (String(url).includes('/releases?per_page=30')) {{
      const auth = init.headers && (init.headers.Authorization || init.headers.authorization);
      if (auth) {{
        return new Response(JSON.stringify({{ message: 'Resource not accessible by personal access token' }}), {{ status: 403 }});
      }}
      return new Response(JSON.stringify([
        {{ tag_name: 'lkm-calcite-r1', name: 'AOSPA LKM calcite', draft: false, body: 'aospa-lkm kernelsu.ko calcite deadbeef1234' }},
      ]), {{ status: 200, headers: {{ 'content-type': 'application/json' }} }});
    }}
    return new Response('not found', {{ status: 404 }});
  }};
  const compat = await renderCompatMessage({{ GH_TOKEN: 'ghp_actions_only', GITHUB_REPO: 'tekocheng/kernel-builder' }}, '5.10.209-calcite-deadbeef12');
  assert.ok(compat.text.includes('lkm-calcite-r1'));

  // 4) Bug #15 & #17: promote:go preserves message_thread_id, compat:lkm rejects invalid branch/sha
  const tgCalls = [];
  const ghDispatches = [];
  globalThis.fetch = async (url, init = {{}}) => {{
    const u = String(url);
    if (u.startsWith('https://api.telegram.org/')) {{
      const method = u.split('/').pop();
      tgCalls.push({{ method, body: JSON.parse(init.body || '{{}}') }});
      return new Response(JSON.stringify({{ ok: true, result: {{}} }}), {{ status: 200 }});
    }}
    if (u.includes('/dispatches')) {{
      ghDispatches.push({{ url: u, body: JSON.parse(init.body || '{{}}') }});
      return new Response(null, {{ status: 204 }});
    }}
    return new Response(JSON.stringify({{}}), {{ status: 200 }});
  }};

  const env = {{
    TELEGRAM_BOT_TOKEN: '123:tok',
    TELEGRAM_WEBHOOK_SECRET: 'sec',
    ALLOWED_USER_IDS: '100',
    GH_TOKEN: 'ghp_test',
    GITHUB_REPO: 'tekocheng/kernel-builder',
  }};

  // Invalid compat:lkm callback must be rejected without dispatching
  await worker.fetch(new Request('https://bot.test/webhook', {{
    method: 'POST',
    headers: {{ 'x-telegram-bot-api-secret-token': 'sec', 'content-type': 'application/json' }},
    body: JSON.stringify({{
      callback_query: {{
        id: 'cb1',
        from: {{ id: 100 }},
        data: 'compat:lkm:evilbranch:not-a-sha',
        message: {{ chat: {{ id: -1001 }}, message_id: 10, message_thread_id: 55 }},
      }},
    }}),
  }}), env);
  assert.equal(ghDispatches.length, 0);
  assert.ok(tgCalls.some((c) => c.method === 'answerCallbackQuery' && c.body.show_alert === true));

  // promote:go confirmation must carry message_thread_id=55
  tgCalls.length = 0;
  await worker.fetch(new Request('https://bot.test/webhook', {{
    method: 'POST',
    headers: {{ 'x-telegram-bot-api-secret-token': 'sec', 'content-type': 'application/json' }},
    body: JSON.stringify({{
      callback_query: {{
        id: 'cb2',
        from: {{ id: 100 }},
        data: 'promote:go:aospa-r5',
        message: {{ chat: {{ id: -1001 }}, message_id: 11, message_thread_id: 55, reply_markup: {{ inline_keyboard: [] }} }},
      }},
    }}),
  }}), env);
  assert.equal(ghDispatches.length, 1);
  const sent = tgCalls.find((c) => c.method === 'sendMessage');
  assert.ok(sent, 'Expected promote confirmation sendMessage');
  assert.equal(sent.body.message_thread_id, 55);
}} finally {{
  globalThis.fetch = origFetch;
}}
console.log('NODE_OK');
"""
        res = subprocess.run(
            ["node", "--input-type=module", "-e", node_code],
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(res.returncode, 0, res.stderr + res.stdout)
        self.assertIn("NODE_OK", res.stdout)


if __name__ == "__main__":
    unittest.main()
