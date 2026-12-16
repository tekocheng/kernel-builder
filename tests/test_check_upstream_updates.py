#!/usr/bin/env python3
"""Unit tests for scripts/check_upstream_updates.py."""

from __future__ import annotations

import json
import re
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
import check_upstream_updates as cuu  # noqa: E402


class CheckUpstreamUpdatesTests(unittest.TestCase):
    def test_checks_aosp_github_and_kernel_org_toolchains(self) -> None:
        toolchains = {
            "android-r596125": {
                "git": "https://android.googlesource.com/platform/prebuilts/clang/host/linux-x86",
                "branch": "main-kernel",
                "dir": "clang-r596125",
            },
            "android-r614150": {
                "git": "https://android.googlesource.com/platform/prebuilts/clang/host/linux-x86",
                "branch": "main-kernel",
                "dir": "clang-r614150",
            },
            "llvm-23.1.7": {
                "url": "https://github.com/llvm/llvm-project/releases/download/llvmorg-23.1.7/LLVM-23.1.7-Linux-X64.tar.xz",
            },
            "llvm-slim-23.1.7": {
                "url": "https://mirrors.edge.kernel.org/pub/tools/llvm/files/llvm-23.1.7-x86_64.tar.xz",
            },
            "llvm-slim-cdn-23.1.7": {
                "url": "https://cdn.kernel.org/pub/tools/llvm/files/llvm-23.1.7-x86_64.tar.xz",
            },
            "custom-llvm-23": {
                "url": "https://github.com/example/custom-llvm/releases/download/lto-20261105/Custom-LLVM-23-20261105.tar.xz",
            },
        }

        def fake_getter(url: str, **_kwargs: object) -> str:
            if "googlesource.com" in url:
                return ")]}'\n" + json.dumps(
                    {
                        "entries": [
                            {"name": "clang-r596125"},
                            {"name": "clang-r614150"},
                            {"name": "README.md"},
                        ]
                    }
                )
            if "llvm/llvm-project/releases/latest" in url:
                return json.dumps({"tag_name": "llvmorg-23.1.8", "published_at": "2026-12-01T00:00:00Z"})
            if "custom-llvm/releases/latest" in url:
                return json.dumps({"tag_name": "lto-20261105", "published_at": "2026-11-05T00:00:00Z"})
            raise AssertionError(f"Unexpected URL: {url}")

        rows = {r["key"]: r for r in cuu.check_toolchains(toolchains, getter=fake_getter)}
        self.assertTrue(rows["android-r596125"]["has_update"])
        self.assertEqual(rows["android-r596125"]["latest"], "clang-r614150")
        self.assertFalse(rows["android-r614150"]["has_update"])
        self.assertTrue(rows["llvm-23.1.7"]["has_update"])
        self.assertEqual(rows["llvm-23.1.7"]["latest"], "llvmorg-23.1.8")
        self.assertTrue(rows["llvm-slim-23.1.7"]["has_update"])
        self.assertEqual(rows["llvm-slim-23.1.7"]["latest"], "llvm-23.1.8")
        self.assertTrue(rows["llvm-slim-cdn-23.1.7"]["has_update"])
        self.assertEqual(rows["llvm-slim-cdn-23.1.7"]["latest"], "llvm-23.1.8")
        self.assertFalse(rows["custom-llvm-23"]["has_update"])

    def test_checks_sources_pzqqt_and_renders_markdown_and_telegram(self) -> None:
        sources = {
            "aospa-shadedark": {
                "display": "AOSPA",
                "manifest_repo": "aospa-shadedark/kernel_manifest",
                "manifest_ref": "calcite-xiaomi-sm8450",
            },
            "custom": {"display": "Custom"},
            "lineage": {
                "display": "LineageOS",
                "repo": "LineageOS/android_kernel_xiaomi_sm8450",
                "ref": "lineage-24.0",
            },
        }

        def fake_getter(url: str, **_kwargs: object) -> str:
            if "releases/latest" in url:
                return json.dumps({"tag_name": "v2026.12.08", "published_at": "2026-12-08T10:00:00Z"})
            if "commits/" in url:
                return json.dumps(
                    {
                        "sha": "abcdef1234567890",
                        "commit": {
                            "committer": {"date": "2026-12-08T08:00:00Z"},
                            "message": "marble: update defconfig\n\nbody",
                        },
                    }
                )
            raise AssertionError(f"Unexpected URL: {url}")

        src_rows = cuu.check_sources(sources, getter=fake_getter)
        self.assertEqual([r["key"] for r in src_rows], ["aospa-shadedark", "lineage"])
        self.assertEqual(src_rows[0]["sha"], "abcdef123456")
        self.assertEqual(src_rows[0]["subject"], "marble: update defconfig")

        pzqqt_info = cuu.check_pzqqt(getter=fake_getter)
        self.assertEqual(pzqqt_info["latest_release"]["tag"], "v2026.12.08")
        self.assertEqual([b["branch"] for b in pzqqt_info["branches"]], ["melt-rebase-4LazyGoogle", "bouquet_ci"])

        tc_rows = [
            {"key": "android-r510928", "current": "clang-r510928", "latest": "clang-r522817", "pinned": True, "has_update": False, "error": ""},
            {"key": "llvm-23.1.7", "current": "llvmorg-23.1.7", "latest": "llvmorg-23.1.8", "pinned": False, "has_update": True, "error": ""},
        ]
        md = cuu.render_markdown_summary(tc_rows, src_rows, pzqqt_info)
        self.assertIn("Upstream Toolchain & Source Monitor", md)
        self.assertIn("| Pinned |", md)
        self.assertIn("| Update available |", md)
        self.assertIn("v2026.12.08", md)

        tg = cuu.render_telegram_message(tc_rows, pzqqt_info, run_url="https://example.invalid/run/1")
        self.assertIn("llvm-23.1.7: llvmorg-23.1.7 -> llvmorg-23.1.8", tg)
        self.assertNotIn("android-r510928", tg)
        self.assertIn("Latest Pzqqt release: v2026.12.08", tg)
        self.assertIn("https://example.invalid/run/1", tg)

    def test_handles_network_errors_gracefully_per_row(self) -> None:
        def failing_getter(_url: str, **_kwargs: object) -> str:
            raise RuntimeError("API rate limit")

        rows = cuu.check_toolchains(
            {"llvm-23.1.7": {"url": "https://github.com/llvm/llvm-project/releases/download/llvmorg-23.1.7/a.tar.xz"}},
            getter=failing_getter,
        )
        self.assertEqual(len(rows), 1)
        self.assertIn("API rate limit", rows[0]["error"])
        self.assertFalse(rows[0]["has_update"])

    def test_pinned_toolchain_suppresses_has_update(self) -> None:
        toolchains = {
            "android-r510928": {
                "git": "https://android.googlesource.com/platform/prebuilts/clang/host/linux-x86",
                "branch": "android15-release",
                "dir": "clang-r510928",
                "pinned": True,
            },
        }

        def fake_getter(_url: str, **_kwargs: object) -> str:
            return ")]}'\n" + json.dumps({"entries": [{"name": "clang-r510928"}, {"name": "clang-r522817"}]})

        rows = cuu.check_toolchains(toolchains, getter=fake_getter)
        self.assertEqual(rows[0]["latest"], "clang-r522817")
        self.assertTrue(rows[0]["pinned"])
        self.assertFalse(rows[0]["has_update"])

    def test_checks_managers_including_susfs_branch_and_renders_section(self) -> None:
        managers = {
            "none": {"display": "No manager", "repo": "", "ref": ""},
            "kernelsu": {"display": "KernelSU", "repo": "tiann/KernelSU", "ref": "main"},
            "sukisu-nova": {
                "display": "SukiSU Nova",
                "repo": "SukiSU-Nova/SukiSU-Nova",
                "ref": "main",
                "susfs_ref": "builtin",
            },
        }

        def fake_getter(url: str, **_kwargs: object) -> str:
            if "tiann/KernelSU/releases/latest" in url:
                return json.dumps({"tag_name": "v1.0.5", "published_at": "2026-12-01T00:00:00Z"})
            if "SukiSU-Nova/releases/latest" in url:
                raise RuntimeError("HTTP 404")
            if "commits/builtin" in url:
                return json.dumps(
                    {
                        "sha": "9999888877776666",
                        "commit": {"committer": {"date": "2026-12-09T00:00:00Z"}, "message": "susfs: sync builtin"},
                    }
                )
            if "commits/main" in url:
                return json.dumps(
                    {
                        "sha": "1111222233334444",
                        "commit": {"committer": {"date": "2026-12-10T00:00:00Z"}, "message": "manager: bump version"},
                    }
                )
            raise AssertionError(f"Unexpected URL: {url}")

        mgr_rows = cuu.check_managers(managers, getter=fake_getter)
        self.assertEqual([r["key"] for r in mgr_rows], ["kernelsu", "sukisu-nova", "sukisu-nova (susfs)"])
        self.assertEqual(mgr_rows[0]["release_tag"], "v1.0.5")
        self.assertEqual(mgr_rows[1]["release_tag"], "")
        self.assertEqual(mgr_rows[2]["sha"], "999988887777")

        md = cuu.render_markdown_summary([], [], {"latest_release": {}, "branches": []}, manager_rows=mgr_rows)
        self.assertIn("### Root Managers (HEAD & Release Snapshot)", md)
        self.assertIn("`v1.0.5`", md)
        self.assertIn("sukisu-nova (susfs)", md)

        tg = cuu.render_telegram_message([], {"latest_release": {}}, manager_rows=mgr_rows)
        self.assertIn("Managers: kernelsu=11112222/v1.0.5, sukisu-nova=11112222", tg)

    def test_upstream_risk_and_aospa_lkm_triple_tracker(self) -> None:
        sources = {
            "lineage": {
                "display": "LineageOS",
                "repo": "LineageOS/android_kernel_xiaomi_sm8450",
                "ref": "lineage-24.0",
            },
        }

        def fake_getter(url: str, **_kwargs: object) -> str:
            if "LineageOS/android_kernel_xiaomi_sm8450/commits/" in url:
                return json.dumps(
                    {
                        "sha": "1234567890abcdef1234567890abcdef12345678",
                        "commit": {"committer": {"date": "2026-12-15T00:00:00Z"}, "message": "fs: update namespace"},
                        "files": [{"filename": "fs/namespace.c"}],
                    }
                )
            if "aospa-shadedark/android_kernel_xiaomi_sm8450-modules/commits/" in url:
                return json.dumps({"sha": "bbbbbbbb22222222", "commit": {"committer": {"date": "2026-12-12T00:00:00Z"}, "message": "mod"}})
            if "aospa-shadedark/android_kernel_xiaomi_sm8450-devicetrees/commits/" in url:
                return json.dumps({"sha": "cccccccc33333333", "commit": {"committer": {"date": "2026-12-12T00:00:00Z"}, "message": "dt"}})
            if "aospa-shadedark/android_kernel_xiaomi_sm8450/commits/" in url:
                return json.dumps(
                    {
                        "sha": "ad050a73069999999999",
                        "commit": {"committer": {"date": "2026-12-12T22:36:27Z"}, "message": "Goodbye in-tree KernelSU"},
                        "files": [{"filename": "scripts/mod/modpost.c"}],
                    }
                )
            if "tekocheng/kernel-builder/releases?per_page=40" in url:
                return json.dumps(
                    [
                        {
                            "id": 99,
                            "tag_name": "lkm-calcite-r12",
                            "name": "AOSPA Marble LKM (calcite)",
                            "body": "Old triple 1111111111-m22222222-d33333333",
                            "published_at": "2026-12-11T00:00:00Z",
                        }
                    ]
                )
            raise AssertionError(f"Unexpected URL: {url}")

        src_rows = cuu.check_sources(sources, getter=fake_getter)
        self.assertEqual(src_rows[0]["risk"], "HIGH")
        self.assertIn("fs/namespace.c", src_rows[0]["risk_files"])

        lkm_info = cuu.check_aospa_lkm_triple(branch="calcite", own_repo="tekocheng/kernel-builder", getter=fake_getter)
        self.assertTrue(lkm_info["has_update"])
        self.assertEqual(lkm_info["triple"], "ad050a7306-mbbbbbbbb-dcccccccc")
        self.assertEqual(lkm_info["risk"], "HIGH")

        markup = cuu.build_lkm_reply_markup(lkm_info)
        self.assertIsNotNone(markup)
        btn = markup["inline_keyboard"][0][0]
        self.assertEqual(btn["callback_data"], "lkm:go:calcite:ad050a7306-mbbbbbbbb-dcccccccc")
        self.assertLessEqual(len(btn["callback_data"].encode("utf-8")), 64)

        md = cuu.render_markdown_summary([], src_rows, {"latest_release": {}, "branches": []}, lkm_info=lkm_info)
        self.assertIn("### AOSPA LKM Triple Tracker", md)
        self.assertIn("ad050a7306-mbbbbbbbb-dcccccccc", md)
        self.assertIn("**HIGH**", md)

        tg = cuu.render_telegram_message([], {"latest_release": {}}, source_rows=src_rows, lkm_info=lkm_info)
        self.assertIn("High-risk upstream changes:", tg)
        self.assertIn("fs/namespace.c", tg)
        self.assertIn("AOSPA LKM (calcite): new triple ad050a7306-mbbbbbbbb-dcccccccc", tg)

    def test_check_updates_workflow_uses_write_scope_for_draft_lkm_and_scripts_are_admin_only(self) -> None:
        wf = (ROOT / ".github" / "workflows" / "check-updates.yml").read_text(encoding="utf-8")
        # Bug 1A: check-upstream must have contents: write so GitHub API returns draft LKM releases.
        m_job = re.search(r"(?ms)^  check-upstream:\n(.*?)(?=^  \S|\Z)", wf)
        self.assertIsNotNone(m_job)
        self.assertIn("permissions:\n      contents: write", m_job.group(1))

        # Bug 1B: admin monitoring & pre-flight scripts must NEVER fall back to public TELEGRAM_CHAT_ID.
        for name in (
            "check_upstream_updates.py",
            "check_susfs_updates.py",
            "check_nomount_and_managers.py",
            "check_patch_conflicts.py",
            "summarize_dry_run.py",
            "susfs_sandbox.py",
        ):
            src = (ROOT / "scripts" / name).read_text(encoding="utf-8")
            self.assertNotIn("TELEGRAM_CHAT_ID", src, f"{name} leaked fallback to TELEGRAM_CHAT_ID")


if __name__ == "__main__":
    unittest.main()
