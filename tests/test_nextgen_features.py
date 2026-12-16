"""Unit tests for Web Kernel Hub, SLSA attestation wiring, Telegram buttons/topic map,
dry-run stage, release audit diff, one-click reproduce, and toolchain auto-bump."""

from __future__ import annotations

import contextlib
import io
import json
import os
import shutil
import stat
import subprocess
import tempfile
import unittest
import zipfile
from pathlib import Path

from scripts import audit_kernel, bump_toolchain, diff_release_audit, dispatch_reproduce, generate_release_notes

ROOT = Path(__file__).resolve().parents[1]


class TestReleaseDiffAndAudit(unittest.TestCase):
    def test_audit_records_tracked_config(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            cfg = Path(td) / ".config"
            cfg.write_text(
                "\n".join(
                    [
                        "CONFIG_LTO_CLANG=y",
                        "CONFIG_LTO_CLANG_THIN=y",
                        "CONFIG_CFI_CLANG=y",
                        "CONFIG_KSU=y",
                        "CONFIG_KSU_SUSFS=y",
                        '# CONFIG_NOMOUNT is not set',
                        'CONFIG_DEFAULT_TCP_CONG="bbr"',
                        "CONFIG_MI_THERMAL_MULTI_CHARGE=y",
                    ]
                )
                + "\n",
                encoding="utf-8",
            )
            audit = audit_kernel.build_kernel_audit(config_file=cfg)
            tracked = audit["config"]["tracked"]
            self.assertEqual(tracked["LTO_CLANG_THIN"], "y")
            self.assertEqual(tracked["DEFAULT_TCP_CONG"], "bbr")
            self.assertEqual(tracked["MI_THERMAL_MULTI_CHARGE"], "y")
            self.assertNotIn("NOMOUNT", tracked)

    def test_marker_roundtrip_and_diff_regression_warnings(self) -> None:
        prev_snap = {
            "v": 1,
            "device": "marble",
            "source": "evolutionx",
            "entries": [
                {
                    "key": "evolutionx/kernelsu-next",
                    "zip_name": "marble-evox-1.zip",
                    "image_size_bytes": 40 * 1024 * 1024,
                    "modules_count": 42,
                    "dtbs_count": 3,
                    "lto": "full",
                    "cfi": "y",
                    "tracked": {"LTO_CLANG_FULL": "y", "CFI_CLANG": "y", "TCP_CONG_BBR": "y"},
                }
            ],
        }
        cur_snap = {
            "v": 1,
            "device": "marble",
            "source": "evolutionx",
            "entries": [
                {
                    "key": "evolutionx/kernelsu-next",
                    "zip_name": "marble-evox-2.zip",
                    "image_size_bytes": 43 * 1024 * 1024,
                    "modules_count": 40,
                    "dtbs_count": 3,
                    "lto": "thin",
                    "cfi": "n",
                    "tracked": {"LTO_CLANG_THIN": "y", "MI_THERMAL_MULTI_CHARGE": "y"},
                }
            ],
        }
        marker = diff_release_audit.encode_marker("release-audit", prev_snap)
        parsed = diff_release_audit.parse_audit_marker(f"hello\n{marker}\n")
        self.assertEqual(parsed, prev_snap)

        diff = diff_release_audit.diff_snapshots(cur_snap, prev_snap, "marble-r10")
        self.assertEqual(len(diff["rows"]), 1)
        warnings_text = "\n".join(diff["warnings"])
        self.assertIn("+3.00 MiB", warnings_text)
        self.assertIn("Modules dropped (42 -> 40)", warnings_text)
        self.assertIn("CFI disabled (y -> n)", warnings_text)
        self.assertIn("LTO downgraded (full -> thin)", warnings_text)

        md = diff_release_audit.render_diff_markdown(diff)
        self.assertIn("Diff vs Previous Release (`marble-r10`)", md)
        self.assertIn("> [!WARNING]", md)
        self.assertIn("+CONFIG_MI_THERMAL_MULTI_CHARGE=y", md)
        self.assertIn("-CONFIG_TCP_CONG_BBR (was y)", md)

    def test_find_previous_release_skips_current_tag(self) -> None:
        prev_marker = diff_release_audit.encode_marker(
            "release-audit",
            {"v": 1, "device": "marble", "source": "aospa-shadedark", "entries": [{"key": "aospa"}]},
        )
        fake_releases = [
            {"tag_name": "marble-aospa-r50", "body": prev_marker},
            {"tag_name": "marble-aospa-r49", "body": f"notes\n{prev_marker}"},
        ]
        found = diff_release_audit.find_previous_release_audit(
            "owner/repo",
            device="marble",
            source="aospa-shadedark",
            current_tag="marble-aospa-r50",
            getter=lambda _u, **_kw: json.dumps(fake_releases),
        )
        self.assertIsNotNone(found)
        assert found is not None
        self.assertEqual(found[0], "marble-aospa-r49")

    def test_generate_release_notes_embeds_markers_diff_and_slsa(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            art = Path(td) / "art"
            art.mkdir()
            (art / "build-manifest.json").write_text(
                json.dumps(
                    {
                        "device": {"key": "marble", "name1": "marble", "name2": "marblein"},
                        "source": {"key": "evolutionx", "display": "Evolution X", "rom": "EvoX", "commit": "abcdef123456"},
                        "manager": {"key": "kernelsu-next", "display": "KernelSU-Next", "commit": "1234567890ab"},
                        "features": {"susfs": False},
                        "toolchain": {"name": "android-r510928"},
                        "build": {
                            "scope": "image-only",
                            "lto": "thin",
                            "kernel_release": "6.6.144",
                            "audit": {"image_size_bytes": 42_000_000, "modules_count": 0, "dtbs_count": 0, "config": {"lto": "thin", "cfi": "y", "tracked": {"KSU": "y"}}},
                        },
                        "artifacts": [{"name": "marble-evox.zip", "size_bytes": 18_000_000, "sha256": "a" * 64}],
                    }
                ),
                encoding="utf-8",
            )
            (art / "reproduce.json").write_text(
                json.dumps({"workflow": "build-aosp.yml", "inputs": {"device": "marble", "kernel_source": "evolutionx"}}),
                encoding="utf-8",
            )
            notes = generate_release_notes.generate_release_notes(
                art,
                diff_markdown="### Diff vs Previous Release (`marble-r9`)\n\nAll good.",
                repository="tekocheng/kernel-builder",
            )
            self.assertIn("gh attestation verify <filename>.zip -R tekocheng/kernel-builder", notes)
            self.assertIn("Diff vs Previous Release (`marble-r9`)", notes)
            self.assertIsNotNone(diff_release_audit.parse_audit_marker(notes))
            repro = diff_release_audit.parse_reproduce_marker(notes)
            self.assertIsNotNone(repro)
            assert repro is not None
            self.assertEqual(repro["items"][0]["workflow"], "build-aosp.yml")


class TestDispatchReproduce(unittest.TestCase):
    def test_load_from_release_tag_marker_and_run_fallback(self) -> None:
        marker = diff_release_audit.encode_marker(
            "release-reproduce",
            {"v": 1, "items": [{"workflow": "build-aospa.yml", "inputs": {"device": "marble", "manager": "kernelsu"}}]},
        )
        fake = [
            {"tag_name": "marble-aospa-r10", "body": f"notes\n{marker}"},
            {"tag_name": "marble-aospa-r9", "body": "Built from workflow run [#9](https://github.com/o/r/actions/runs/987654321)."},
        ]
        items, fallback = dispatch_reproduce.load_from_release_tag(
            "o/r", "marble-aospa-r10", getter=lambda _u, **_kw: json.dumps(fake).encode()
        )
        self.assertEqual(fallback, "")
        self.assertEqual(items[0]["workflow"], "build-aospa.yml")

        items2, fallback2 = dispatch_reproduce.load_from_release_tag(
            "o/r", "marble-aospa-r9", getter=lambda _u, **_kw: json.dumps(fake).encode()
        )
        self.assertEqual(items2, [])
        self.assertEqual(fallback2, "987654321")

        # Fallback to /releases/tags/<tag> when tag is older than the first 50 releases.
        def fake_older(url: str, **_kw: object) -> bytes:
            if "/releases/tags/old-tag" in url:
                return json.dumps({"tag_name": "old-tag", "body": f"notes\n{marker}"}).encode()
            return json.dumps(fake).encode()

        items3, fallback3 = dispatch_reproduce.load_from_release_tag("o/r", "old-tag", getter=fake_older)
        self.assertEqual(fallback3, "")
        self.assertEqual(items3[0]["workflow"], "build-aospa.yml")

    def test_load_from_run_id_reads_artifact_zip(self) -> None:
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as zf:
            zf.writestr(
                "reproduce.json",
                json.dumps({"workflow": "build-aospa.yml", "inputs": {"device": "marble", "manager": "bakasu"}}),
            )
        zip_bytes = buf.getvalue()

        def fake_get(url: str, **_kw: object) -> bytes:
            if "/artifacts" in url:
                return json.dumps(
                    {"artifacts": [{"expired": False, "archive_download_url": "https://example.invalid/art.zip"}]}
                ).encode()
            return zip_bytes

        items = dispatch_reproduce.load_from_run_id("o/r", "12345", getter=fake_get)
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0]["inputs"]["manager"], "bakasu")

    def test_filter_and_apply_overrides_across_workflows(self) -> None:
        # Legacy build-advanced.yml auto-maps to build-aosp.yml (or build-aospa.yml for aospa-shadedark)
        wf_aosp, _, map_notices = dispatch_reproduce.resolve_workflow_target(
            "build-advanced.yml", {"device": "marble", "kernel_source": "evolutionx", "uname_style": "default"}
        )
        self.assertEqual(wf_aosp, "build-aosp.yml")
        self.assertTrue(any("build-aosp.yml" in n for n in map_notices))

        wf_aospa, mapped_aospa_in, _ = dispatch_reproduce.resolve_workflow_target(
            "build-advanced.yml", {"device": "marble", "kernel_source": "aospa-shadedark", "build_kernelsu": "true"}
        )
        self.assertEqual(wf_aospa, "build-aospa.yml")
        self.assertNotIn("kernel_source", mapped_aospa_in)

        resolved, warnings = dispatch_reproduce.filter_and_apply_overrides(
            "build-advanced.yml",
            {
                "device": "marble",
                "kernel_source": "evolutionx",
                "build_kernelsu": "true",
                "manager_ref": "abcdef1234567890",
                "bogus_key": "x",
            },
            override_manager="kernelsu-next,bakasu",
            override_susfs="stable",
            override_extra_kconfig="bbr",
        )
        self.assertEqual(resolved["build_kernelsu"], "false")
        self.assertEqual(resolved["build_kernelsu_next"], "true")
        self.assertEqual(resolved["build_bakasu"], "true")
        self.assertEqual(resolved["build_sukisu_nova"], "false")
        self.assertNotIn("manager_ref", resolved)
        self.assertEqual(resolved["susfs"], "stable")
        self.assertEqual(resolved["extra_kconfig"], "bbr")
        self.assertNotIn("bogus_key", resolved)
        self.assertTrue(any("bogus_key" in w for w in warnings))

        # Legacy single-manager build-aospa.yml inputs convert to checkboxes cleanly
        resolved_aospa, aospa_warnings = dispatch_reproduce.filter_and_apply_overrides(
            "build-aospa.yml",
            {"device": "marble", "manager": "kernelsu", "manager_ref": "abcdef1234567890"},
            override_manager="sukisu",
        )
        self.assertEqual(resolved_aospa["build_sukisu_nova"], "true")
        self.assertEqual(resolved_aospa["build_kernelsu"], "false")
        self.assertNotIn("manager", resolved_aospa)
        self.assertNotIn("manager_ref", resolved_aospa)
        self.assertTrue(any("checkbox" in w for w in aospa_warnings))

        resolved_pzqqt, pzqqt_warnings = dispatch_reproduce.filter_and_apply_overrides(
            "build-pzqqt.yml",
            {"variant": "melt", "susfs": "stable", "susfs_ref": "1234567890abcdef"},
            override_manager="bakasu",
            override_susfs="latest",
        )
        self.assertEqual(resolved_pzqqt["susfs"], "latest")
        self.assertNotIn("susfs_ref", resolved_pzqqt)
        self.assertTrue(any("override_manager" in w for w in pzqqt_warnings))

        with self.assertRaises(SystemExit) as ctx:
            dispatch_reproduce.filter_and_apply_overrides(
                "build-aospa.yml",
                {"device": "marble", "build_kernelsu": "true"},
                override_manager="none",
            )
        self.assertIn("Invalid value 'none'", str(ctx.exception))


class TestBumpToolchain(unittest.TestCase):
    SAMPLE_TOOLCHAINS = {
        "android-r614150": {
            "git": "https://android.googlesource.com/platform/prebuilts/clang/host/linux-x86",
            "branch": "main-kernel",
            "dir": "clang-r614150",
            "notes": "Official Google AOSP clang-r614150.",
        },
        "custom-llvm-23": {
            "url": "https://github.com/example/custom-llvm/releases/download/lto-20261105/Custom-LLVM-23-20261105.tar.xz",
            "sha256": "0" * 64,
            "max_jobs": 2,
            "notes": "Custom LLVM 23, release lto-20261105.",
        },
        "llvm-slim-23.1.7": {
            "url": "https://mirrors.edge.kernel.org/pub/tools/llvm/files/llvm-23.1.7-x86_64.tar.xz",
            "sha256": "1" * 64,
            "max_jobs": 2,
            "notes": "Slim LLVM 23.1.7 from kernel.org.",
        },
    }

    def test_bump_aosp_clang(self) -> None:
        toolchains = json.loads(json.dumps(self.SAMPLE_TOOLCHAINS))
        gitiles_json = ")]}'\n" + json.dumps({"entries": [{"name": "clang-r614150"}, {"name": "clang-r639965"}]})
        res = bump_toolchain.compute_toolchain_bump(
            toolchains,
            "android-r614150",
            getter=lambda _u, **_kw: gitiles_json,
        )
        self.assertTrue(res["changed"])
        self.assertEqual(res["old_version"], "clang-r614150")
        self.assertEqual(res["new_version"], "clang-r639965")
        self.assertEqual(res["updated_entry"]["dir"], "clang-r639965")
        self.assertIn("clang-r639965", res["updated_entry"]["notes"])

    def test_bump_github_release_toolchain(self) -> None:
        toolchains = json.loads(json.dumps(self.SAMPLE_TOOLCHAINS))
        fake_rel = {
            "tag_name": "lto-20261128",
            "assets": [
                {"name": "Custom-LLVM-23-20261128.tar.xz.sha256", "browser_download_url": "https://github.com/example/custom-llvm/releases/download/lto-20261128/Custom-LLVM-23-20261128.tar.xz.sha256"},
                {"name": "Custom-LLVM-23-20261128.tar.xz", "browser_download_url": "https://github.com/example/custom-llvm/releases/download/lto-20261128/Custom-LLVM-23-20261128.tar.xz"},
            ],
        }
        res = bump_toolchain.compute_toolchain_bump(
            toolchains,
            "custom-llvm-23",
            getter=lambda _u, **_kw: json.dumps(fake_rel),
            hasher=lambda _u: ("f" * 64, 150 * 1024 * 1024),
        )
        self.assertTrue(res["changed"])
        self.assertEqual(res["new_version"], "lto-20261128")
        self.assertEqual(res["updated_entry"]["sha256"], "f" * 64)
        self.assertTrue(res["updated_entry"]["url"].endswith("Custom-LLVM-23-20261128.tar.xz"))

    def test_bump_kernel_org_slim_llvm(self) -> None:
        toolchains = json.loads(json.dumps(self.SAMPLE_TOOLCHAINS))
        fake_rel = {"tag_name": "llvmorg-23.1.8", "published_at": "2026-12-01T00:00:00Z", "html_url": "https://github.com/llvm/llvm-project/releases/tag/llvmorg-23.1.8"}
        res = bump_toolchain.compute_toolchain_bump(
            toolchains,
            "llvm-slim-23.1.7",
            getter=lambda _u, **_kw: json.dumps(fake_rel),
            hasher=lambda _u: ("e" * 64, 80 * 1024 * 1024),
        )
        self.assertTrue(res["changed"])
        self.assertEqual(res["new_version"], "23.1.8")
        self.assertIn("llvm-23.1.8-x86_64.tar.xz", res["updated_entry"]["url"])


class TestTelegramTopicMapAndButtons(unittest.TestCase):
    def _run_notify(self, extra_env: dict[str, str]) -> str:
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            bin_dir = tmp / "bin"
            bin_dir.mkdir()
            log_file = tmp / "curl.log"
            fake_curl = bin_dir / "curl"
            fake_curl.write_text(
                f"#!/usr/bin/env bash\nprintf '%s\\n' \"$@\" > {log_file}\n",
                encoding="utf-8",
            )
            fake_curl.chmod(fake_curl.stat().st_mode | stat.S_IEXEC)
            rel_dir = tmp / "release"
            rel_dir.mkdir()
            (rel_dir / "kernel-release.txt").write_text("6.6.144-test\n", encoding="utf-8")
            env = {
                **os.environ,
                "PATH": f"{bin_dir}:{os.environ.get('PATH', '')}",
                "TELEGRAM_BOT_TOKEN": "123:abc",
                "TELEGRAM_CHAT_ID": "-1001234567890",
                "JOB_STATUS": "success",
                "DEVICE": "marble",
                "SOURCE": "evolutionx",
                "MANAGER": "kernelsu-next",
                "RELEASE_DIR": str(rel_dir),
                "SEND_ZIP": "false",
                "REPO_URL": "https://github.com/tekocheng/kernel-builder",
                "RUN_URL": "https://github.com/tekocheng/kernel-builder/actions/runs/42",
                "KERNEL_HUB_URL": "https://tekocheng.github.io/kernel-builder/",
                **extra_env,
            }
            res = subprocess.run(
                ["bash", str(ROOT / "scripts" / "notify_telegram.sh")],
                env=env,
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(res.returncode, 0, res.stderr)
            return log_file.read_text(encoding="utf-8") if log_file.is_file() else ""

    def test_topic_map_and_inline_buttons(self) -> None:
        # Public channel success post includes Releases and Hub buttons, while keeping Run Logs/Promote admin-only.
        logged = self._run_notify({"TELEGRAM_TOPIC_MAP": "aospa-shadedark=11,evolutionx=77\r,melt=99"})
        self.assertIn("message_thread_id=77", logged)
        self.assertIn("reply_markup=", logged)
        self.assertIn("Releases", logged)
        self.assertIn("https://github.com/tekocheng/kernel-builder/releases", logged)
        self.assertIn("Hub", logged)
        self.assertIn("https://tekocheng.github.io/kernel-builder/", logged)
        self.assertNotIn("Run Logs", logged)
        self.assertNotIn("Promote to Public", logged)
        # Minimalist caption guarantee: no Audit: or Changes: lines added.
        self.assertNotIn("Audit:", logged)
        self.assertNotIn("Changes:", logged)

        # Private admin DM still receives Releases, Run Logs, and Hub buttons.
        dm_logged = self._run_notify({"NOTIFY_ADMIN_DM": "1", "NOTIFY_ONE_CHAT": "1"})
        self.assertIn("reply_markup=", dm_logged)
        self.assertIn("Releases", dm_logged)
        self.assertIn("Run Logs", dm_logged)
        self.assertIn("Hub", dm_logged)

    def test_inline_buttons_can_be_disabled(self) -> None:
        pub_logged = self._run_notify({"TELEGRAM_INLINE_BUTTONS": "false"})
        self.assertNotIn("reply_markup=", pub_logged)
        logged = self._run_notify({"NOTIFY_ADMIN_DM": "1", "NOTIFY_ONE_CHAT": "1", "TELEGRAM_INLINE_BUTTONS": "false"})
        self.assertNotIn("reply_markup=", logged)


class TestHubAndWorkflowWiring(unittest.TestCase):
    def test_web_kernel_hub_exists_and_is_xss_safe(self) -> None:
        docs_dir = ROOT / "docs"
        hub = docs_dir / "index.html"
        css = docs_dir / "style.css"
        qr_js = docs_dir / "qr.js"
        app_js = docs_dir / "app.js"
        for path in (hub, css, qr_js, app_js, docs_dir / ".nojekyll"):
            self.assertTrue(path.is_file(), str(path))

        html_text = hub.read_text(encoding="utf-8")
        qr_text = qr_js.read_text(encoding="utf-8")
        app_text = app_js.read_text(encoding="utf-8")
        for text in (html_text, qr_text, app_text):
            self.assertNotIn("innerHTML", text)

        self.assertIn('href="style.css"', html_text)
        self.assertRegex(html_text, r'src="qr\.js(?:\?v=[A-Za-z0-9._-]+)?"')
        self.assertRegex(html_text, r'src="app\.js(?:\?v=[A-Za-z0-9._-]+)?"')
        self.assertIn("latest-strip", html_text)
        self.assertIn("tab-stats", html_text)
        self.assertIn("tab-composer", html_text)
        self.assertIn("tab-catalog", html_text)
        self.assertIn("share-filter-btn", html_text)
        self.assertIn("gh attestation verify", app_text)
        self.assertIn("ota.json", app_text)
        self.assertIn("openQrModal", app_text)
        self.assertIn("buildGhWorkflowCommand", app_text)
        self.assertIn("parseFeatureBadges", app_text)
        self.assertIn("parseBuildMetrics", app_text)

        node = shutil.which("node")
        if node:
            js_check = (
                "const qr = require('./docs/qr.js');"
                "const app = require('./docs/app.js');"
                "const mat = qr.encode('https://github.com/tekocheng/kernel-builder/releases/download/v1/ota.json');"
                "if (!mat || mat.length < 21 || mat.length !== mat[0].length) process.exit(2);"
                "const sha = app.parseShaMap('### `k.zip`\\n`aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa`\\n`boot-k.img` `bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb`');"
                "if (sha['k.zip'] !== 'a'.repeat(64) || sha['boot-k.img'] !== 'b'.repeat(64)) process.exit(3);"
                "if (app.parseUname('| Kernel `uname` | `6.6.144-test` |') !== '6.6.144-test') process.exit(4);"
                "if (!app.matchSource('marble-evolutionx-ksunext', 'Evolution X')) process.exit(5);"
                "if (!app.matchSource('marble-crdroid-kernelsu', 'crDroid')) process.exit(11);"
                "if (!app.matchSource('marble-pixelos-kernelsu-next', 'PixelOS')) process.exit(12);"
                "if (!app.matchManager('marble-evolutionx-kernelsu-next', 'KernelSU-Next')) process.exit(6);"
                "if (app.matchManager('marble-evolutionx-kernelsu-next', 'KernelSU')) process.exit(7);"
                "if (!app.matchManager('marble-aospa-multi kernelsu, kernelsu-next', 'KernelSU')) process.exit(8);"
                "const evoxRel = { tag_name: 'marble-r10', name: 'Evolution X', assets: [{ name: 'marble-evolutionx-20261210.zip', download_count: 15 }, { name: 'boot-evox.img', download_count: 4 }], body: '| Target ROM | Evolution X |\\n| Kernel `uname` | `6.6.144-android15` |\\n| Scope & LTO | `image-only · lto=thin` |\\n| SUSFS | `latest` |\\n| Kernel Audit | Image 40.00 MiB · NTSYNC=y · MGLRU=y |\\n<details>\\n- abc1234 Merge aospa and melt backports\\n</details>' };"
                "const srcHay = app.classifySourceText(evoxRel);"
                "if (!app.matchSource(srcHay, 'Evolution X')) process.exit(9);"
                "if (app.matchSource(srcHay, 'AOSPA') || app.matchSource(srcHay, 'Melt')) process.exit(10);"
                "if (app.totalDownloads(evoxRel) !== 19) process.exit(13);"
                "const badges = app.parseFeatureBadges(evoxRel).map(b => b.label);"
                "for (const want of ['Linux 6.6', 'LTO=thin', 'SUSFS', 'NTSYNC', 'MGLRU', 'boot.img']) { if (!badges.includes(want)) process.exit(14); }"
                "const cmd = app.buildGhWorkflowCommand({ workflow: 'dry-run.yml', repo: 'tekocheng/kernel-builder', source: 'all', manager: 'kernelsu-next', susfs: 'latest', extraKconfig: 'gaming, bbr', sendTelegram: true });"
                "if (!cmd.includes('gh workflow run dry-run.yml') || !cmd.includes('kernel_source=all') || !cmd.includes(\"'extra_kconfig=gaming, bbr'\") || !cmd.includes('send_telegram=true')) process.exit(15);"
                "const sum = app.formatPresetSummary({ includes: ['bbr', 'ntsync'] });"
                "if (!sum.includes('bbr + ntsync')) process.exit(16);"
                # Bold Markdown keys produced by generate_release_notes.py must match parseUname & parseFeatureBadges
                "const boldBody = '| **Kernel `uname`** | `5.10.275-Glow-v5.3-1` |\\n| **SUSFS** | `latest` · `gki-android12-5.10` |\\n| **Extra Patches** | NoMount (`v2.3.1`) · Droidspaces (`v1.0`) · Extra Kconfig (`ntsync`, 0/1 kept (dropped: CONFIG_NTSYNC)) |\\n| **Kernel Audit** | Image 40.00 MiB · LTO=thin |';"
                "if (app.parseUname(boldBody) !== '5.10.275-Glow-v5.3-1') process.exit(17);"
                "if (app.parseUname('| **Kernel `uname`** | `n/a` |') !== '') process.exit(18);"
                "const boldBadges = app.parseFeatureBadges({ assets: [], body: boldBody }).map(b => b.label);"
                "for (const want of ['Linux 5.10', 'LTO=thin', 'SUSFS', 'NoMount', 'Droidspaces']) { if (!boldBadges.includes(want)) process.exit(19); }"
                "if (boldBadges.includes('NTSYNC')) process.exit(20);"
                # draft_release defaults to false in workflows; only emit true when requested
                "const cmdDraft = app.buildGhWorkflowCommand({ workflow: 'build-aospa.yml', manager: 'none', draftRelease: true, postBootTweaks: true });"
                "if (!cmdDraft.includes('draft_release=true') || !cmdDraft.includes('post_boot_tweaks=true')) process.exit(21);"
                "if (cmdDraft.includes('manager=') || !cmdDraft.includes('build_kernelsu_next=true')) process.exit(22);"
                "const cmdNoDraft = app.buildGhWorkflowCommand({ workflow: 'build-pzqqt.yml', source: 'melt', draftRelease: false, postBootTweaks: true });"
                "if (cmdNoDraft.includes('draft_release=') || cmdNoDraft.includes('post_boot_tweaks=')) process.exit(23);"
                "const cmdAospNone = app.buildGhWorkflowCommand({ workflow: 'build-aosp.yml', source: 'aospa-shadedark', manager: 'none', draftRelease: true });"
                "if (!cmdAospNone.includes('build_kernelsu_next=true') || !cmdAospNone.includes('draft_release=true') || !cmdAospNone.includes('kernel_source=evolutionx')) process.exit(24);"
                "const cmdDryNone = app.buildGhWorkflowCommand({ workflow: 'dry-run.yml', manager: 'none' });"
                "if (!cmdDryNone.includes('manager=none')) process.exit(25);"
                # Build Stats parser & chart math (both Markdown fallback and release-audit marker)
                "if (app.parseDurationText('1h 02m 15s') !== 3735 || app.parseDurationText('12m 34s') !== 754) process.exit(26);"
                "const mdMetrics = app.parseBuildMetrics({ tag_name: 'marble-r50', published_at: '2026-12-10T00:00:00Z', name: 'Evolution X', assets: [], body: '| **Kernel Audit** | Image 41.25 MiB · LTO=thin |\\n| **Build Stats** | duration `12m 34s` · ccache `82.3%` (100/121 hits) |' });"
                "if (mdMetrics.source !== 'Evolution X' || mdMetrics.durationSeconds !== 754 || mdMetrics.imageMiB !== 41.25 || mdMetrics.ccachePct !== 82.3) process.exit(27);"
                "const markerMetrics = app.parseBuildMetrics({ tag_name: 'marble-aospa-r30', published_at: '2026-12-10T00:00:00Z', name: 'AOSPA', assets: [], body: '<!-- release-audit:{\"v\":1,\"source\":\"infinityx\",\"entries\":[{\"image_size_bytes\":41943040,\"duration_seconds\":600,\"ccache_hit_rate_pct\":91.5}]} -->' });"
                "if (markerMetrics.source !== 'InfinityX' || markerMetrics.durationSeconds !== 600 || markerMetrics.imageMiB !== 40 || markerMetrics.ccachePct !== 91.5) process.exit(28);"
                "const gzMetrics = app.parseBuildMetrics({ tag_name: 'marble-r99', name: 'LineageOS', assets: [], body: '| **Kernel Audit** | Image.gz-dtb 21.50 MiB |' });"
                "if (gzMetrics.imageMiB !== 21.5) process.exit(30);"
                "const chart = app.computeChartPoints([10, 20, 30], 440, 180, {top:14, right:16, bottom:26, left:48}, 0, 100);"
                "if (chart.points.length !== 3 || chart.points[0].y <= chart.points[2].y) process.exit(29);"
            )
            proc = subprocess.run([node, "-e", js_check], cwd=ROOT, capture_output=True, text=True)
            self.assertEqual(proc.returncode, 0, proc.stderr)

            # End-to-end verification: real generate_release_notes.py output parsed by docs/app.js
            with tempfile.TemporaryDirectory() as td:
                art = Path(td)
                (art / "build-manifest.json").write_text(
                    json.dumps(
                        {
                            "device": {"key": "marble", "name1": "marble", "name2": "marblein"},
                            "source": {"key": "evolutionx", "display": "Evolution X", "rom": "EvoX", "commit": "abcdef123456"},
                            "manager": {"key": "kernelsu-next", "display": "KernelSU-Next", "commit": "1234567890ab"},
                            "features": {"susfs": True, "susfs_branch": "gki-android15-6.6", "nomount": True, "nomount_revision": "v2.3.1", "droidspaces": True},
                            "toolchain": {"name": "android-r510928"},
                            "build": {
                                "scope": "image-only",
                                "lto": "thin",
                                "kernel_release": "6.6.144-android15-8-g1234-4k",
                                "extra_kconfig": "gaming",
                                "extra_kconfig_status": "5/5 kept",
                                "audit": {"summary": "Image 40.00 MiB · LTO=thin · KSU=y · SUSFS=y · NoMount=y · NTSYNC=y"},
                            },
                            "artifacts": [{"name": "marble-evox.zip", "size_bytes": 18_000_000, "sha256": "a" * 64}],
                        }
                    ),
                    encoding="utf-8",
                )
                real_notes = generate_release_notes.generate_release_notes(art, repository="tekocheng/kernel-builder")
                e2e_check = (
                    "const app = require('./docs/app.js');"
                    "const notes = process.argv[1];"
                    "if (app.parseUname(notes) !== '6.6.144-android15-8-g1234-4k') process.exit(31);"
                    "const badges = app.parseFeatureBadges({ assets: [], body: notes }).map(b => b.label);"
                    "for (const w of ['Linux 6.6', 'LTO=thin', 'SUSFS', 'NoMount', 'NTSYNC', 'Droidspaces']) {"
                    "  if (!badges.includes(w)) { console.error('Missing badge:', w, badges); process.exit(32); }"
                    "}"
                )
                e2e = subprocess.run([node, "-e", e2e_check, real_notes], cwd=ROOT, capture_output=True, text=True)
                self.assertEqual(e2e.returncode, 0, e2e.stderr)

    def test_all_release_workflows_wire_publish_release_slsa_and_diff(self) -> None:
        for name in ("build-aospa.yml", "build-aosp.yml", "build-custom.yml", "build-pzqqt.yml", "auto-build.yml"):
            text = (ROOT / ".github" / "workflows" / name).read_text(encoding="utf-8")
            self.assertIn("id-token: write", text, name)
            self.assertIn("attestations: write", text, name)
            self.assertIn("./.github/actions/publish-release", text, name)
            self.assertIn("./.github/actions/finalize-build", text, name)
            self.assertIn("TELEGRAM_TOPIC_MAP", text, name)

        fin = (ROOT / ".github" / "actions" / "finalize-build" / "action.yml").read_text(encoding="utf-8")
        self.assertIn("scripts/extract_build_error.py", fin)
        self.assertIn("actions/upload-artifact@v7", fin)
        self.assertIn("scripts/notify_telegram.sh", fin)

        pub = (ROOT / ".github" / "actions" / "publish-release" / "action.yml").read_text(encoding="utf-8")
        self.assertIn("actions/attest@v4", pub)
        self.assertIn("scripts/generate_ota_json.py", pub)
        self.assertIn("scripts/diff_release_audit.py", pub)
        self.assertIn("scripts/generate_release_notes.py", pub)

        pz = (ROOT / ".github" / "workflows" / "build-pzqqt.yml").read_text(encoding="utf-8")
        self.assertIn("lto: thin", pz)

    def test_auto_pr_workflows_have_graceful_permission_fallback(self) -> None:
        helper = ROOT / "scripts" / "create_auto_pr.sh"
        self.assertTrue(helper.is_file())
        proc = subprocess.run(["bash", "-n", str(helper)], capture_output=True, text=True)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        helper_text = helper.read_text(encoding="utf-8")
        self.assertIn("not permitted to create or approve pull requests", helper_text)
        self.assertIn("/pull/new/", helper_text)
        self.assertIn('--force-with-lease=refs/heads/${branch}:${remote_sha}', helper_text)
        for name in ("update-toolchain.yml", "check-updates.yml"):
            text = (ROOT / ".github" / "workflows" / name).read_text(encoding="utf-8")
            self.assertIn("bash scripts/create_auto_pr.sh", text, name)

        if shutil.which("git"):
            with tempfile.TemporaryDirectory() as tmp_str:
                tmp = Path(tmp_str)
                remote = tmp / "remote.git"
                seed = tmp / "seed"
                work = tmp / "work"
                bin_dir = tmp / "bin"
                bin_dir.mkdir()
                gh_stub = bin_dir / "gh"
                gh_stub.write_text("#!/usr/bin/env bash\nexit 0\n", encoding="utf-8")
                gh_stub.chmod(0o755)

                subprocess.run(["git", "init", "--bare", "-q", str(remote)], check=True)
                subprocess.run(["git", "init", "-q", "-b", "main", str(seed)], check=True)
                (seed / "tracked.txt").write_text("v1\n", encoding="utf-8")
                subprocess.run(["git", "-C", str(seed), "add", "tracked.txt"], check=True)
                subprocess.run(
                    ["git", "-C", str(seed), "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "-m", "init"],
                    check=True,
                )
                subprocess.run(["git", "-C", str(seed), "remote", "add", "origin", str(remote)], check=True)
                subprocess.run(["git", "-C", str(seed), "push", "-q", "origin", "main"], check=True)
                # Pre-create an existing PR branch on remote
                subprocess.run(["git", "-C", str(seed), "checkout", "-q", "-b", "chore/bot-pr"], check=True)
                (seed / "tracked.txt").write_text("v2\n", encoding="utf-8")
                subprocess.run(
                    ["git", "-C", str(seed), "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "-am", "old pr"],
                    check=True,
                )
                subprocess.run(["git", "-C", str(seed), "push", "-q", "origin", "chore/bot-pr"], check=True)

                # Single-branch shallow clone mimicking actions/checkout@v7
                subprocess.run(
                    ["git", "clone", "-q", "--depth=1", "--single-branch", "--branch", "main", f"file://{remote}", str(work)],
                    check=True,
                )
                (work / "tracked.txt").write_text("v3\n", encoding="utf-8")
                body = tmp / "body.md"
                body.write_text("PR body\n", encoding="utf-8")
                env = os.environ.copy()
                env["PATH"] = f"{bin_dir}:{env.get('PATH', '')}"
                for target_branch in ("chore/bot-pr", "chore/new-pr"):
                    subprocess.run(["git", "-C", str(work), "checkout", "-q", "main"], check=True)
                    (work / "tracked.txt").write_text(f"v3-{target_branch}\n", encoding="utf-8")
                    res = subprocess.run(
                        [
                            "bash",
                            str(helper),
                            "--branch",
                            target_branch,
                            "--base",
                            "main",
                            "--title",
                            "chore: update",
                            "--body-file",
                            str(body),
                            "--file",
                            "tracked.txt",
                            "--force-with-lease",
                        ],
                        cwd=work,
                        env=env,
                        capture_output=True,
                        text=True,
                        check=False,
                    )
                    self.assertEqual(res.returncode, 0, res.stderr + res.stdout)
                    pushed_content = subprocess.check_output(
                        ["git", "--git-dir", str(remote), "show", f"{target_branch}:tracked.txt"], text=True
                    )
                    self.assertEqual(pushed_content, f"v3-{target_branch}\n")

    def test_multi_source_autobuild_matrix_filters_unchanged(self) -> None:
        from scripts import check_autobuild

        self.assertEqual(
            check_autobuild.parse_source_list("aospa-shadedark, evolutionx, aospa-shadedark"),
            ["aospa-shadedark", "evolutionx"],
        )
        with self.assertRaises(SystemExit):
            check_autobuild.parse_source_list("custom")

        fake_states = {
            "aospa-shadedark": {
                "kernel_sha": "1" * 40,
                "manager": "kernelsu-next",
                "manager_sha": "2" * 40,
                "susfs": "stable",
                "susfs_sha": "3" * 40,
                "fingerprint": "aaaa1111bbbb2222",
            },
            "evolutionx": {
                "kernel_sha": "4" * 40,
                "manager": "kernelsu-next",
                "manager_sha": "2" * 40,
                "susfs": "stable",
                "susfs_sha": "5" * 40,
                "fingerprint": "cccc3333dddd4444",
            },
        }

        def fake_fp(_repo: str, tag_prefix: str, _token: str) -> tuple[str, str]:
            if "aospa-shadedark" in tag_prefix:
                return ("autobuild-marble-aospa-shadedark-r1", "aaaa1111bbbb2222")
            return ("autobuild-marble-evolutionx-r1", "0000000000000000")

        matrix, rows = check_autobuild.evaluate_autobuild_matrix(
            device_key="marble",
            sources_list=["aospa-shadedark", "evolutionx"],
            manager_key="kernelsu-next",
            susfs_choice="stable",
            state_resolver=lambda **kw: fake_states[kw["source_key"]],
            fp_fetcher=fake_fp,
        )
        self.assertEqual(len(rows), 2)
        self.assertEqual(len(matrix), 1)
        self.assertEqual(matrix[0]["source"], "evolutionx")
        self.assertEqual(matrix[0]["toolchain"], "android-r510928")

        # Unresolved ls-remote ref must NOT trigger a spurious rebuild unless forced.
        unresolved_state = {
            **fake_states["evolutionx"],
            "kernel_sha": "unresolved:cnb-6.6",
            "fingerprint": "deadbeef12345678",
        }
        warn_buf = io.StringIO()
        with contextlib.redirect_stdout(warn_buf):
            matrix_unres, rows_unres = check_autobuild.evaluate_autobuild_matrix(
                device_key="marble",
                sources_list=["evolutionx"],
                manager_key="kernelsu-next",
                susfs_choice="stable",
                state_resolver=lambda **_kw: unresolved_state,
                fp_fetcher=fake_fp,
            )
        self.assertEqual(matrix_unres, [])
        self.assertFalse(rows_unres[0]["needs_build"])
        self.assertIn("unresolved upstream ref", str(rows_unres[0]["reason"]))
        self.assertIn("unresolved:cnb-6.6", warn_buf.getvalue())

    def test_audit_round4_regressions(self) -> None:
        # 1. override_susfs clears stale manager_ref and render_summary quotes spaced args via shlex.join
        resolved, warnings = dispatch_reproduce.filter_and_apply_overrides(
            "build-aospa.yml",
            {"device": "marble", "manager": "sukisu-nova", "manager_ref": "a" * 40, "susfs": "none"},
            override_susfs="stable",
            override_extra_kconfig="bbr, ntfs3",
        )
        self.assertNotIn("manager_ref", resolved)
        self.assertTrue(any("Cleared pinned manager_ref" in w for w in warnings))
        cmd = dispatch_reproduce.build_dispatch_command("build-aospa.yml", resolved)
        summary = dispatch_reproduce.render_summary(
            source_label="test",
            workflow="build-aospa.yml",
            inputs=resolved,
            warnings=warnings,
            dry_run=True,
            cmd=cmd,
        )
        self.assertIn("'extra_kconfig=bbr, ntfs3'", summary)

        # 2. docs/app.js uses /HEAD/config, Escape closes QR modal, and boot.img SHA-256 is parsed
        app_js = (ROOT / "docs" / "app.js").read_text(encoding="utf-8")
        self.assertIn("/HEAD/config", app_js)
        self.assertNotIn("/main/config", app_js)
        self.assertIn('e.key === "Escape"', app_js)
        self.assertIn("bootRegex", app_js)

        # 3. dry-run.yml wires extract_build_error.py on failure and release lookups use per_page=100
        dry = (ROOT / ".github" / "workflows" / "dry-run.yml").read_text(encoding="utf-8")
        self.assertIn("scripts/extract_build_error.py", dry)
        self.assertIn("per_page=100", (ROOT / "scripts" / "diff_release_audit.py").read_text(encoding="utf-8"))
        self.assertIn("per_page: int = 100", (ROOT / "scripts" / "check_autobuild.py").read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
