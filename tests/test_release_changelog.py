#!/usr/bin/env python3
"""Unit tests for inter-release kernel changelog generation in scripts/diff_release_audit.py."""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
import diff_release_audit as dra  # noqa: E402


class InterReleaseChangelogTests(unittest.TestCase):
    def test_collect_audit_snapshot_extracts_kernel_repo_commit_and_stats(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            art = Path(td)
            (art / "build-manifest.json").write_text(
                json.dumps(
                    {
                        "device": {"key": "marble"},
                        "source": {
                            "key": "aospa-shadedark",
                            "kernel_path": "kernel_platform/xiaomi/sm8450",
                            "commit": "a" * 40,
                            "manifest_projects": [
                                {
                                    "path": "kernel_platform/xiaomi/sm8450",
                                    "url": "https://github.com/aospa-shadedark/android_kernel_xiaomi_sm8450.git",
                                    "commit": "a" * 40,
                                }
                            ],
                        },
                        "manager": {"key": "kernelsu-next"},
                        "build": {
                            "audit": {"image_size_bytes": 40_000_000, "config": {"lto": "thin"}},
                            "stats": {"duration_seconds": 612, "ccache_hit_rate_pct": 84.5},
                        },
                        "artifacts": [{"name": "marble-aospa.zip"}],
                    }
                ),
                encoding="utf-8",
            )
            snap = dra.collect_audit_snapshot(art)
            self.assertEqual(snap["kernel_repo"], "aospa-shadedark/android_kernel_xiaomi_sm8450")
            self.assertEqual(snap["kernel_commit"], "a" * 40)
            self.assertEqual(snap["entries"][0]["duration_seconds"], 612)
            self.assertEqual(snap["entries"][0]["ccache_hit_rate_pct"], 84.5)

    def test_legacy_release_fallback_extracts_repo_and_commit_from_table(self) -> None:
        marker = dra.encode_marker("release-audit", {"v": 1, "device": "marble", "source": "evolutionx", "entries": []})
        body = (
            "| **Kernel Source** | `Evolution-X-Devices/kernel_xiaomi_sm8450@cnb-6.6` (`4512be1ce87f`) |\n"
            f"{marker}\n"
        )
        fake_releases = [
            {"tag_name": "marble-r40-draft", "draft": True, "body": body},
            {"tag_name": "marble-r40", "draft": False, "body": body},
        ]
        found = dra.find_previous_release_audit(
            "o/r",
            device="marble",
            source="evolutionx",
            current_tag="marble-r41",
            getter=lambda _u, **_kw: json.dumps(fake_releases),
        )
        self.assertIsNotNone(found)
        assert found is not None
        tag, snap = found
        self.assertEqual(tag, "marble-r40")
        self.assertEqual(snap["kernel_repo"], "Evolution-X-Devices/kernel_xiaomi_sm8450")
        self.assertEqual(snap["kernel_commit"], "4512be1ce87f")

    def test_fetch_and_render_inter_release_changelog_commits_and_identical(self) -> None:
        compare_resp = {
            "status": "ahead",
            "total_commits": 3,
            "html_url": "https://github.com/org/kernel/compare/111111111111...222222222222",
            "commits": [
                {
                    "sha": "aaaa111122223333",
                    "html_url": "https://github.com/org/kernel/commit/aaaa111122223333",
                    "parents": [{"sha": "0000"}],
                    "commit": {"message": "mm: tune page reclaim\n\nDetails"},
                },
                {
                    "sha": "bbbb444455556666",
                    "html_url": "https://github.com/org/kernel/commit/bbbb444455556666",
                    "parents": [{"sha": "aaaa"}, {"sha": "cccc"}],
                    "commit": {"message": "Merge tag 'v5.10.277'"},
                },
                {
                    "sha": "dddd777788889999",
                    "html_url": "https://github.com/org/kernel/commit/dddd777788889999",
                    "parents": [{"sha": "bbbb"}],
                    "commit": {"message": "arm64: fix <asm/kcfi.h> stub </details>"},
                },
            ],
        }
        cl = dra.fetch_inter_release_changelog(
            "org/kernel",
            "111111111111",
            "222222222222",
            getter=lambda _u, **_kw: json.dumps(compare_resp),
        )
        self.assertIsNotNone(cl)
        assert cl is not None
        # Non-merge commits only, newest first; filtered merge commit must not produce bogus "+1 more"
        self.assertEqual([c["sha"] for c in cl["commits"]], ["dddd777788", "aaaa111122"])
        self.assertEqual(cl["omitted_commits"], 0)

        md = dra.render_diff_markdown({"previous_tag": "marble-r40", "rows": [], "warnings": []}, changelog=cl)
        self.assertIn("<details>", md)
        self.assertIn("Changes since marble-r40 (2 kernel commit(s))", md)
        self.assertIn(
            "[`dddd777788`](https://github.com/org/kernel/commit/dddd777788889999) arm64: fix &lt;asm/kcfi.h&gt; stub &lt;/details&gt;",
            md,
        )
        self.assertNotIn("more commit(s)", md)
        self.assertIn("Full compare:", md)

        same = dra.fetch_inter_release_changelog("org/kernel", "aaaa11112222", "aaaa111122223333")
        assert same is not None
        self.assertEqual(same["status"], "identical")
        same_md = dra.render_changelog_markdown(same, "marble-r40")
        self.assertIn("No new upstream kernel commits since `marble-r40`", same_md)

    def test_regression_guard_detects_dropped_critical_features_and_renders_admin_summary(self) -> None:
        prev = {
            "v": 1,
            "device": "marble",
            "source": "aospa-shadedark",
            "entries": [
                {
                    "key": "aospa-shadedark/kernelsu",
                    "image_size_bytes": 40 * 1024 * 1024,
                    "modules_count": 20,
                    "dtbs_count": 5,
                    "lto": "full",
                    "cfi": "y",
                    "tracked": {
                        "KSU": "y",
                        "KSU_SUSFS": "y",
                        "NTSYNC": "y",
                        "LRU_GEN": "y",
                        "LRU_GEN_ENABLED": "y",
                        "TCP_CONG_BBR": "y",
                    },
                }
            ],
        }
        cur = {
            "v": 1,
            "device": "marble",
            "source": "aospa-shadedark",
            "entries": [
                {
                    "key": "aospa-shadedark/kernelsu",
                    "image_size_bytes": 43 * 1024 * 1024,
                    "modules_count": 20,
                    "dtbs_count": 5,
                    "lto": "thin",
                    "cfi": "y",
                    "tracked": {
                        "KSU": "y",
                        "KSU_SUSFS": "y",
                        "LRU_GEN": "y",
                        "TCP_CONG_BBR": "y",
                        "EXFAT_FS": "y",
                    },
                }
            ],
        }
        diff = dra.diff_snapshots(cur, prev, "marble-aospa-r10")
        warnings_text = "\n".join(diff["warnings"])
        self.assertIn("Image size changed by +3.00 MiB", warnings_text)
        self.assertIn("LTO downgraded (full -> thin)", warnings_text)
        self.assertIn("Feature dropped: CONFIG_NTSYNC (was y)", warnings_text)
        self.assertIn("Feature dropped: CONFIG_LRU_GEN_ENABLED (was y)", warnings_text)

        admin_txt = dra.render_admin_summary(diff)
        self.assertIn("Regression guard vs marble-aospa-r10:", admin_txt)
        self.assertIn("Image 43.00 MiB (+3.00 MiB)", admin_txt)
        self.assertIn("Config +1/-2", admin_txt)
        self.assertIn("WARN:", admin_txt)
        self.assertNotIn("`", admin_txt)

    def test_regression_guard_skips_manager_scoped_drops_on_different_manager_fallback(self) -> None:
        prev = {
            "v": 1,
            "device": "marble",
            "source": "aospa-shadedark",
            "entries": [
                {
                    "key": "aospa-shadedark/kernelsu",
                    "image_size_bytes": 40 * 1024 * 1024,
                    "modules_count": 0,
                    "dtbs_count": 0,
                    "lto": "full",
                    "cfi": "y",
                    "tracked": {"KSU": "y", "KSU_SUSFS": "y", "NOMOUNT": "y", "NTSYNC": "y"},
                }
            ],
        }
        cur = {
            "v": 1,
            "device": "marble",
            "source": "aospa-shadedark",
            "entries": [
                {
                    "key": "aospa-shadedark/none",
                    "image_size_bytes": 40 * 1024 * 1024,
                    "modules_count": 0,
                    "dtbs_count": 0,
                    "lto": "full",
                    "cfi": "y",
                    "tracked": {},
                }
            ],
        }
        diff = dra.diff_snapshots(cur, prev, "marble-aospa-r10")
        warnings_text = "\n".join(diff["warnings"])
        self.assertNotIn("CONFIG_KSU", warnings_text)
        self.assertNotIn("CONFIG_KSU_SUSFS", warnings_text)
        self.assertNotIn("CONFIG_NOMOUNT", warnings_text)
        self.assertIn("Feature dropped: CONFIG_NTSYNC (was y)", warnings_text)


if __name__ == "__main__":
    unittest.main()
