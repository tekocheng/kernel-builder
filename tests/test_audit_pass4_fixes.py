#!/usr/bin/env python3
"""Regression tests for Audit Pass 4 fixes across Hub, Bot, AK3, News, Telegram, Prune, and CI."""

from __future__ import annotations

import json
import os
import shutil
import stat
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

import check_autobuild  # noqa: E402
import check_patch_conflicts  # noqa: E402
import check_susfs_updates  # noqa: E402
import check_upstream_updates  # noqa: E402
import diff_release_audit as dra  # noqa: E402
import gh_http  # noqa: E402
import prune_releases as pr  # noqa: E402
import tg_release_format  # noqa: E402
import write_metadata  # noqa: E402
from channel_mgr import formatting as cm_fmt  # noqa: E402
from news import runner as news_runner  # noqa: E402
from news.common import NewsPost  # noqa: E402
from news.state import FileStateStore  # noqa: E402


class AuditPass4FixesTests(unittest.TestCase):
    def test_prune_releases_separates_root_managers_and_multi_per_source(self) -> None:
        def mk(rid: int, tag: str, pub: str, src: str, key: str, zname: str) -> dict:
            marker = dra.encode_marker(
                "release-audit",
                {"v": 1, "device": "marble", "source": src, "entries": [{"key": key, "zip_name": zname}]},
            )
            return {
                "id": rid,
                "tag_name": tag,
                "name": f"marble-{src}-{key.split('/')[-1]}",
                "published_at": pub,
                "created_at": pub,
                "draft": False,
                "body": marker,
                "assets": [{"name": zname}],
            }

        releases = [
            mk(1, "marble-aospa-r45", "2026-12-10T00:00:00Z", "aospa-shadedark", "aospa-shadedark/kernelsu", "marble-aospa-shadedark-kernelsu-20261210.zip"),
            mk(2, "marble-aospa-r47", "2026-12-13T00:00:00Z", "aospa-shadedark", "aospa-shadedark/kernelsu", "marble-aospa-shadedark-kernelsu-20261213.zip"),
            mk(3, "marble-aospa-r48", "2026-12-14T00:00:00Z", "aospa-shadedark", "aospa-shadedark/kernelsu-next,sukisu-nova", "marble-aospa-shadedark-multi-20261214.zip"),
            mk(4, "marble-aospa-r49", "2026-12-15T00:00:00Z", "aospa-shadedark", "aospa-shadedark/bakasu", "marble-aospa-shadedark-bakasu-20261215.zip"),
            mk(5, "marble-aospa-r50", "2026-12-15T12:00:00Z", "aospa-shadedark", "aospa-shadedark/sukisu-nova", "marble-aospa-shadedark-sukisu-nova-20261215.zip"),
            mk(6, "marble-aospa-r51", "2026-12-16T00:00:00Z", "aospa-shadedark", "aospa-shadedark/kernelsu-next", "marble-aospa-shadedark-kernelsu-next-20261216.zip"),
        ]
        plan = pr.plan_release_pruning(releases, keep_per_source=1, mode="per-source")
        pruned = [r["tag_name"] for r in plan["to_delete"]]
        self.assertEqual(pruned, ["marble-aospa-r45"])
        self.assertEqual(plan["groups"]["marble/aospa-shadedark/kernelsu"]["kept"], ["marble-aospa-r47"])
        self.assertEqual(plan["groups"]["marble/aospa-shadedark/multi"]["kept"], ["marble-aospa-r48"])
        self.assertEqual(plan["groups"]["marble/aospa-shadedark/bakasu"]["kept"], ["marble-aospa-r49"])
        self.assertEqual(plan["groups"]["marble/aospa-shadedark/sukisu-nova"]["kept"], ["marble-aospa-r50"])
        self.assertEqual(plan["groups"]["marble/aospa-shadedark/kernelsu-next"]["kept"], ["marble-aospa-r51"])

    def test_hub_compare_swap_button_wizard_rom_guard_and_fallback_targets(self) -> None:
        node = shutil.which("node")
        if not node:
            self.skipTest("node is not installed")
        proc = subprocess.run(
            [
                node,
                "-e",
                r"""
                const fs = require('fs');
                const vm = require('vm');
                const app = require('./docs/app.js');
                const wizardMod = require('./docs/js/wizard_compare.js');

                // 1. Wizard must NOT recommend an Evolution X 6.6 release when AOSPA is selected,
                // even if Evolution X release notes mention 'calcite'.
                const evoxRel = {
                  tag_name: 'marble-r6',
                  name: 'marble-evolutionx-kernelsu-next',
                  published_at: '2026-12-16T00:00:00Z',
                  body: '<!-- release-audit:{"device":"marble","source":"evolutionx","entries":[]} -->\nMentioning calcite in notes',
                  assets: [{ name: 'marble-evolutionx-kernelsu-next-20261216.zip', size: 16000000, browser_download_url: 'https://example.test/e.zip', download_count: 1 }],
                };
                const rec = app.recommendWizardRelease([evoxRel], { device: 'marble', rom: 'AOSPA', manager: 'KernelSU-Next', uname: '' });
                if (!rec || rec.release !== null || rec.matchQuality !== 'NO MATCH') {
                  throw new Error('Wizard falsely matched Evolution X for AOSPA: ' + JSON.stringify(rec));
                }

                // 2. Compare Swap button must call setCompareTagA / setCompareTagB without throwing ReferenceError
                const listeners = {};
                const els = {
                  'cmp-swap-btn': { addEventListener(ev, fn) { listeners[ev] = fn; } },
                  'cmp-select-a': { value: 'tag-a', addEventListener() {} },
                  'cmp-select-b': { value: 'tag-b', addEventListener() {} },
                  'compare-result': { textContent: '', appendChild() {}, replaceChildren() {} },
                };
                globalThis.document = {
                  getElementById: (id) => els[id] || null,
                  createElement: () => ({ className: '', textContent: '', appendChild() {}, setAttribute() {} }),
                };
                let tagA = 'tag-a', tagB = 'tag-b';
                const ctrl = wizardMod.createWizardCompareController({
                  getReleases: () => [],
                  getReleasesLoaded: () => true,
                  getReleasesError: () => '',
                  getCompareTagA: () => tagA,
                  setCompareTagA: (v) => { tagA = v; },
                  getCompareTagB: () => tagB,
                  setCompareTagB: (v) => { tagB = v; },
                  getFallbackDevices: () => ['marble'],
                  createLink: () => ({}),
                  createButton: () => ({}),
                  openQrModal: () => {},
                  copyText: () => {},
                  showToast: () => {},
                  switchTab: () => {},
                  syncUrlState: () => {},
                });
                ctrl.initCompare();
                listeners.click();
                if (tagA !== 'tag-b' || tagB !== 'tag-a') throw new Error(`Swap failed: ${tagA}/${tagB}`);

                // 3. Fallback controller notice must populate ALL targetIds (both #wiz-result and #compare-result)
                const noticeEls = { 'wiz-result': { textContent: '' }, 'compare-result': { textContent: '' } };
                const sb = {
                  URLSearchParams,
                  console,
                  setTimeout: () => 0,
                  clearTimeout: () => {},
                  matchMedia: () => ({ matches: false }),
                  fetch: async () => ({ ok: true, json: async () => [] }),
                  location: { search: '?tab=wizard', hostname: 'example.github.io', pathname: '/kernel-builder/', href: 'https://example.github.io/kernel-builder/?tab=wizard' },
                  history: { replaceState() {} },
                  document: {
                    documentElement: { getAttribute: () => null, setAttribute() {} },
                    getElementById: (id) => noticeEls[id] || { id, value: '', textContent: '', href: '', title: '', classList: { toggle() {}, add() {}, remove() {} }, addEventListener() {}, appendChild() {} },
                    createElement: () => ({ className: '', textContent: '', classList: { add() {}, toggle() {} }, addEventListener() {}, appendChild() {}, setAttribute() {} }),
                    addEventListener() {},
                  },
                };
                sb.globalThis = sb;
                sb.window = sb;
                sb.KBHubModules = {};
                vm.createContext(sb);
                vm.runInContext(fs.readFileSync('docs/app.js', 'utf8'), sb, { filename: 'docs/app.js' });
                if (!noticeEls['wiz-result'].textContent.includes('This section could not load') ||
                    !noticeEls['compare-result'].textContent.includes('This section could not load')) {
                  throw new Error('Fallback notice did not populate both wiz-result and compare-result');
                }
                console.log('OK');
                """,
            ],
            cwd=str(ROOT),
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertIn("OK", proc.stdout)

    def test_bot_aospa_lkm_filter_announce_silent_word_and_manager_aliases(self) -> None:
        node = shutil.which("node")
        if not node:
            self.skipTest("node is not installed")
        proc = subprocess.run(
            [
                node,
                "--input-type=module",
                "-e",
                r"""
                import { summarizeRomReleases, summarizeLatestReleases } from './bot/src/releases_diff.js';
                import { summarizeRollbackCandidates, summarizeBuildStats } from './bot/src/ops_health.js';
                import { sanitizeAnnounceBody } from './bot/src/channel_news.js';
                import { parseQuickCommand, parseDryRunCommand } from './bot/worker.js';

                const lkmRel = {
                  id: 99,
                  tag_name: 'lkm-calcite-r5',
                  name: 'AOSPA Marble LKM (calcite)',
                  published_at: '2026-12-15T00:00:00Z',
                  draft: false,
                  body: '<!-- release-audit:{"device":"marble","source":"aospa-lkm","entries":[]} -->',
                  assets: [{ name: 'kernelsu-lkm-KernelSU-Official-calcite-v3.3.2.zip', size: 120000, download_count: 5 }],
                };
                const r1 = summarizeRomReleases([lkmRel], 'o/r', 'AOSPA LKM');
                if (!r1.text.includes('lkm-calcite-r5')) throw new Error('summarizeRomReleases failed for AOSPA LKM: ' + r1.text);
                const r2 = summarizeRollbackCandidates([lkmRel], 'o/r', 'AOSPA LKM');
                if (!r2.text.includes('lkm-calcite-r5')) throw new Error('summarizeRollbackCandidates failed for AOSPA LKM: ' + r2.text);
                const r3 = summarizeLatestReleases([lkmRel], 'o/r', 'AOSPA LKM');
                const refreshBtn = r3.reply_markup.inline_keyboard.flat().find(b => b.callback_data && b.callback_data.startsWith('latest:r:'));
                if (!refreshBtn || refreshBtn.callback_data !== 'latest:r:aospa-lkm') {
                  throw new Error('Bad latest refresh callback: ' + JSON.stringify(refreshBtn));
                }
                const st = summarizeBuildStats([], [lkmRel], 'o/r', 'AOSPA LKM');
                const stBtn = st.reply_markup.inline_keyboard.flat().find(b => b.text === 'Refresh' && b.callback_data && b.callback_data.startsWith('stats:f:'));
                if (!stBtn || stBtn.callback_data !== 'stats:f:aospa-lkm') {
                  throw new Error('Bad stats refresh callback: ' + JSON.stringify(stBtn));
                }

                // sanitizeAnnounceBody must NOT swallow a leading 'silent' word in previewed body
                const san = sanitizeAnnounceBody('silent maintenance tonight');
                if (san.text !== 'silent maintenance tonight') throw new Error('Swallowed leading silent: ' + JSON.stringify(san));

                // Manager aliases ksunext & suki in /aospa and /dryrun
                const q = parseQuickCommand('aospa', 'ksunext');
                if (q.error || !q.inputs || q.inputs.build_kernelsu_next !== 'true') throw new Error('parseQuickCommand rejected ksunext: ' + JSON.stringify(q));
                const d = parseDryRunCommand('aospa suki');
                if (d.error || !d.inputs || d.inputs.manager !== 'sukisu-nova') throw new Error('parseDryRunCommand rejected suki: ' + JSON.stringify(d));
                console.log('OK');
                """,
            ],
            cwd=str(ROOT),
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertIn("OK", proc.stdout)

    def test_news_runner_global_cap_defers_unseen_and_cold_start_error_still_seeds(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            cfg = tmp / "feeds.json"
            cfg.write_text(
                json.dumps(
                    {
                        "defaults": {"global_max_posts_per_run": 1, "max_posts_per_run": 2, "auto_directory": False},
                        "feeds": [
                            {"id": "f1", "name": "Feed 1", "type": "github_release", "repo": "o/f1", "enabled": True},
                            {"id": "f2", "name": "Feed 2", "type": "github_release", "repo": "o/f2", "enabled": True},
                        ],
                    }
                ),
                encoding="utf-8",
            )
            store = FileStateStore(tmp / "state.json")
            # Seed initial state with old items so both f1 and f2 are warm
            store.save(
                {
                    "version": 1,
                    "feeds": {
                        "f1": {"seen_ids": ["v1"], "last_id": "v1", "seeded": True},
                        "f2": {"seen_ids": ["v1"], "last_id": "v1", "seeded": True},
                    },
                }
            )

            def fake_api(url: str, **_kw: object) -> str:
                if "o/f1" in url:
                    return json.dumps([{"tag_name": "v2", "name": "v2", "published_at": "2026-12-16T00:00:00Z", "html_url": "https://github.com/o/f1/releases/tag/v2"}])
                return json.dumps([{"tag_name": "v2", "name": "v2", "published_at": "2026-12-16T00:00:00Z", "html_url": "https://github.com/o/f2/releases/tag/v2"}])

            posted: list[str] = []

            def fake_tg(method: str, payload: dict) -> dict:
                if method == "sendMessage":
                    posted.append(str(payload.get("text", "")))
                return {"ok": True, "result": {"message_id": len(posted) + 1}}

            # Poll 1: global_max_posts=1 -> posts f1 v2, DEFERS f2 v2 (must NOT mark f2 v2 as seen!)
            res1 = news_runner.run_news_feed(
                config_path=cfg,
                state_store=store,
                bot_token="tok",
                targets=[("-1001", "")],
                api_getter=fake_api,
                tg_poster=fake_tg,
                global_max_posts=1,
                post_delay=0,
            )
            self.assertEqual(res1["posted"], 1)
            st1 = store.load()
            self.assertIn("rel:v2", st1["feeds"]["f1"]["seen_ids"])
            self.assertNotIn("rel:v2", st1["feeds"]["f2"]["seen_ids"])

            # Poll 2: f2 v2 MUST now be posted!
            res2 = news_runner.run_news_feed(
                config_path=cfg,
                state_store=store,
                bot_token="tok",
                targets=[("-1001", "")],
                api_getter=fake_api,
                tg_poster=fake_tg,
                post_delay=0,
            )
            self.assertEqual(res2["posted"], 1)
            self.assertIn("rel:v2", store.load()["feeds"]["f2"]["seen_ids"])

            # Cold-start fetch error -> next poll MUST still seed cleanly without flooding
            store2 = FileStateStore(tmp / "state2.json")
            fail_once = {"fail": True}

            def flaky_api(url: str, **_kw: object) -> str:
                if fail_once["fail"]:
                    raise RuntimeError("transient 502")
                return json.dumps([
                    {"tag_name": "v10", "name": "v10", "published_at": "2026-12-16T00:00:00Z", "html_url": "https://github.com/o/f1/releases/tag/v10"},
                    {"tag_name": "v9", "name": "v9", "published_at": "2026-12-15T00:00:00Z", "html_url": "https://github.com/o/f1/releases/tag/v9"},
                ])

            posted.clear()
            news_runner.run_news_feed(
                config_path=cfg,
                state_store=store2,
                feed_filter="f1",
                bot_token="tok",
                targets=[("-1001", "")],
                api_getter=flaky_api,
                tg_poster=fake_tg,
                post_delay=0,
            )
            self.assertFalse(store2.load()["feeds"]["f1"].get("seeded", True))
            fail_once["fail"] = False
            rec = news_runner.run_news_feed(
                config_path=cfg,
                state_store=store2,
                feed_filter="f1",
                bot_token="tok",
                targets=[("-1001", "")],
                api_getter=flaky_api,
                tg_poster=fake_tg,
                post_delay=0,
            )
            self.assertEqual(rec["posted"], 0)
            self.assertEqual(rec["seeded"], 1)
            self.assertEqual(posted, [])

    def test_telegram_html_escaping_and_truncation_safety(self) -> None:
        # 1. build_caption_with_note must never exceed 1020 UTF-16 units even with heavy <>& expansion
        base = "Build succeeded: marble / aospa\n" + ("x" * 800) + "\n#marble"
        note = "<script>&" * 200
        out = cm_fmt.build_caption_with_note(base, note, limit=1020)
        self.assertLessEqual(cm_fmt.u16len(out), 1020)

        # 2. hard_truncate_u16(..., ellipsis=True) must never leave broken &am... entity
        trunc = tg_release_format.hard_truncate_u16("hello &amp; world", 12, strip_html=False, ellipsis=True)
        self.assertNotIn("&am...", trunc)
        self.assertTrue(trunc.endswith("..."))

        # 3. gh_http._truncate_html_utf16 must close open tags and never split a tag
        long_html = "<b>Header</b>\n<pre>" + ("a < b & c\n" * 600) + "</pre>"
        clamped = gh_http._truncate_html_utf16(long_html, 4096)
        self.assertLessEqual(len(clamped.encode("utf-16-le")) // 2, 4096)
        self.assertTrue(clamped.endswith("</pre>"))
        self.assertNotIn("<pre><", clamped[-10:])

    def test_susfs_and_llvm_update_guards_never_downgrade(self) -> None:
        # 1. SUSFS evaluate_branch must NOT downgrade when pinned commit is ahead of an older release commit
        commits = [
            {"id": "333333333333", "title": "fix: hotfix", "message": "fix: hotfix"},
            {"id": "222222222222", "title": "pinned hotfix", "message": "pinned hotfix"},
            {"id": "111111111111", "title": "Bump version to v2.4.0", "message": "Bump version to v2.4.0\nSync with KernelSU commit aaaaaaaaaaaa"},
        ]
        ev = check_susfs_updates.evaluate_branch(
            "gki-android12-5.10",
            "222222222222",
            "bbbbbbbbbbbb",
            commits,
        )
        self.assertFalse(ev["has_update"])
        self.assertEqual(ev["status"], "tip_ahead")

        # 2. check_toolchains must NOT flag older llvmorg-22.1.9 maintenance release as update for llvm-23.1.8
        toolchains = {
            "llvm-23.1.8": {
                "url": "https://github.com/llvm/llvm-project/releases/download/llvmorg-23.1.8/LLVM-23.1.8-Linux-X64.tar.xz"
            }
        }

        def fake_get(url: str, **_kw: object) -> str:
            return json.dumps({"tag_name": "llvmorg-22.1.9", "html_url": "https://github.com/llvm/llvm-project/releases/tag/llvmorg-22.1.9"})

        rows = check_upstream_updates.check_toolchains(toolchains, getter=fake_get)
        self.assertEqual(len(rows), 1)
        self.assertFalse(rows[0]["has_update"])

    def test_patch_retire_filtered_sources_write_metadata_and_autobuild_sort(self) -> None:
        # 1. retire_upstream_local_patches skips common/ when filtered_sources=True
        with tempfile.TemporaryDirectory() as td:
            pdir = Path(td)
            common_p = pdir / "common" / "shared.patch"
            src_p = pdir / "evolutionx" / "only-evox.patch"
            common_p.parent.mkdir(parents=True)
            src_p.parent.mkdir(parents=True)
            common_p.write_text("diff", encoding="utf-8")
            src_p.write_text("diff", encoding="utf-8")
            reports = [
                {
                    "results": [
                        {"patch": "common/shared.patch", "status": "already-upstream"},
                        {"patch": "evolutionx/only-evox.patch", "status": "already-upstream"},
                    ]
                }
            ]
            retired = check_patch_conflicts.retire_upstream_local_patches(pdir, reports, filtered_sources=True)
            self.assertEqual(retired, ["evolutionx/only-evox.patch"])
            self.assertTrue(common_p.is_file())
            self.assertFalse(src_p.is_file())

        # 2. write_metadata emits builtin_nomount in build-manifest.json features
        wm_src = (ROOT / "scripts" / "write_metadata.py").read_text(encoding="utf-8")
        self.assertIn('"builtin_nomount": env.get("BUILTIN_NOMOUNT", "false") == "true"', wm_src)

        # 3. check_autobuild prefers newer published release over older draft that appears first in API
        draft_marker = dra.encode_marker("release-audit", {"kernel_repo": "o/k", "kernel_commit": "old_draft_sha"})
        pub_marker = dra.encode_marker("release-audit", {"kernel_repo": "o/k", "kernel_commit": "new_pub_sha"})
        repo, sha = check_autobuild._extract_prev_kernel_commit(
            [
                {"id": 1, "tag_name": "marble-aospa-r10", "draft": True, "created_at": "2026-12-01T00:00:00Z", "body": draft_marker},
                {"id": 2, "tag_name": "marble-aospa-r20", "draft": False, "published_at": "2026-12-16T00:00:00Z", "body": pub_marker},
            ],
            "marble-aospa-",
        )
        self.assertEqual((repo, sha), ("o/k", "new_pub_sha"))

    def test_telegram_upload_retries_and_lkm_source_branch_fallback(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            rel = tmp / "release"
            rel.mkdir()
            (rel / "marble-aospa.zip").write_bytes(b"PK\x03\x04test")
            (rel / "marble-aospa.zip.sha256").write_text("a" * 64 + "  marble-aospa.zip\n", encoding="utf-8")
            (rel / "plan.env").write_text(
                "DEVICE=marble\nSOURCE_KEY=aospa-shadedark\nMANAGER=kernelsu\nENABLE_SUSFS=false\n",
                encoding="utf-8",
            )
            fake_bin = tmp / "bin"
            fake_bin.mkdir()
            count_file = tmp / "attempts.txt"
            curl_stub = fake_bin / "curl"
            curl_stub.write_text(
                "#!/usr/bin/env bash\n"
                f'c=0; [ -f "{count_file}" ] && c="$(cat "{count_file}")"\n'
                f'c=$((c+1)); echo "$c" > "{count_file}"\n'
                'stdin="$(cat)"\n'
                'if [[ "$stdin" == *"sendDocument"* && "$c" -eq 1 ]]; then\n'
                '  echo "curl: (35) Recv failure: Connection reset by peer" >&2\n'
                '  exit 35\n'
                'fi\n'
                'echo \'{"ok":true,"result":{"message_id":42}}\' > "${@: -1}" 2>/dev/null || true\n'
                'exit 0\n',
                encoding="utf-8",
            )
            curl_stub.chmod(curl_stub.stat().st_mode | stat.S_IXUSR)
            env = {
                **os.environ,
                "PATH": f"{fake_bin}:{os.environ.get('PATH', '')}",
                "RELEASE_DIR": str(rel),
                "JOB_STATUS": "success",
                "TELEGRAM_BOT_TOKEN": "tok",
                "TELEGRAM_CHAT_ID": "123",
                "TELEGRAM_UPLOAD_RETRY_DELAY": "0",
            }
            proc = subprocess.run(
                ["bash", str(ROOT / "scripts" / "notify_telegram.sh")],
                env=env,
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            self.assertEqual(count_file.read_text(encoding="utf-8").strip(), "2")
            self.assertIn("retrying", proc.stdout)
            self.assertNotIn("zip upload failed; sending the text message instead", proc.stdout)

        # notify_lkm_telegram.sh must defer default calcite until after META_SOURCE_BRANCH
        lkm_sh = (ROOT / "scripts" / "notify_lkm_telegram.sh").read_text(encoding="utf-8")
        self.assertIn('SOURCE_BRANCH="${SOURCE_BRANCH:-}"', lkm_sh)
        self.assertIn('[[ -z "$SOURCE_BRANCH" && -n "$META_SOURCE_BRANCH" ]] && SOURCE_BRANCH="$META_SOURCE_BRANCH"', lkm_sh)
        self.assertGreater(
            lkm_sh.index('SOURCE_BRANCH="${SOURCE_BRANCH:-calcite}"'),
            lkm_sh.index('META_SOURCE_BRANCH="$META_SOURCE_BRANCH"') if 'META_SOURCE_BRANCH="$META_SOURCE_BRANCH"' in lkm_sh else lkm_sh.index('SOURCE_BRANCH="$META_SOURCE_BRANCH"'),
        )

    def test_ak3_magisk_bitmask_restore_log_cleanup_and_workflow_pr_token(self) -> None:
        # 1. ak3/common.sh uses bitmask check for magiskboot cpio test
        common_sh = (ROOT / "ak3" / "common.sh").read_text(encoding="utf-8")
        self.assertIn('[ $(( magisk_rc & 1 )) -ne 0 ]', common_sh)

        # 2. ak3/restore-boot.sh cleans flashed_sha1<slot>* entries from last-flash.log
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            bdir = tmp / "sdcard" / "marble-kernel-backup"
            bdir.mkdir(parents=True)
            log_file = bdir / "last-flash.log"
            log_file.write_text(
                "device=marble\nflashed_sha1_a=1111\nflashed_sha1_a_dec=2222\nflashed_sha1_b=3333\n",
                encoding="utf-8",
            )
            ak_home = tmp / "ak"
            ak_home.mkdir()
            (ak_home / "anykernel.sh").write_text("device.name1=marble\n", encoding="utf-8")
            restore_src = (ROOT / "ak3" / "restore-boot.sh").read_text(encoding="utf-8")
            tail = restore_src[restore_src.index("# Clean up builder-managed"):]
            proc = subprocess.run(
                [
                    "sh",
                    "-c",
                    f'ui_print() {{ :; }}\nAKHOME="{ak_home}"\nBACKUP_BASE_DIR="{tmp / "sdcard"}"\nSLOT="_a"\nRESTORE_SERVICE_DIR="{tmp / "svc"}"\nKB_ADB_DIR="{tmp / "adb"}"\n{tail}',
                ],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            remaining = log_file.read_text(encoding="utf-8")
            self.assertNotIn("flashed_sha1_a=", remaining)
            self.assertNotIn("flashed_sha1_a_dec=", remaining)
            self.assertIn("flashed_sha1_b=3333", remaining)

        # 3. Workflow-editing Auto-PR workflows wire WORKFLOW_PR_TOKEN || github.token
        for wf_name in ("add-device.yml", "add-manager.yml", "add-source.yml", "update-toolchain.yml"):
            wf_txt = (ROOT / ".github" / "workflows" / wf_name).read_text(encoding="utf-8")
            self.assertIn("secrets.WORKFLOW_PR_TOKEN || github.token", wf_txt, wf_name)

        # 4. patches.sh syncs non-symlink drivers/kernelsu after 10_enable_susfs_for_ksu.patch
        patches_sh = (ROOT / "scripts" / "lib" / "patches.sh").read_text(encoding="utf-8")
        self.assertGreaterEqual(patches_sh.count('cp -a "${manager_root}/kernel" "${KERNEL_DIR}/drivers/kernelsu"'), 2)


if __name__ == "__main__":
    unittest.main()
