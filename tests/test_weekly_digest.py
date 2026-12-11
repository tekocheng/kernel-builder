#!/usr/bin/env python3
"""Unit tests for scripts/weekly_digest.py and .github/workflows/weekly-digest.yml."""

from __future__ import annotations

import datetime as dt
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
import weekly_digest as wd  # noqa: E402


class WeeklyDigestTests(unittest.TestCase):
    def test_collect_weekly_releases_filters_by_window_draft_and_seed(self) -> None:
        now = dt.datetime(2026, 12, 11, 12, 0, tzinfo=dt.timezone.utc)
        since = now - dt.timedelta(days=7)

        fake_releases = [
            {
                "tag_name": "melt-seed",
                "name": "Melt Seed",
                "draft": False,
                "published_at": "2026-12-10T00:00:00Z",
                "assets": [{"name": "Melt-marble-seed.zip", "download_count": 99}],
            },
            {
                "tag_name": "draft-rel",
                "name": "Draft",
                "draft": True,
                "published_at": "2026-12-10T00:00:00Z",
                "assets": [],
            },
            {
                "tag_name": "marble-aospa-r30",
                "name": "marble-AOSPA-kernelsu",
                "draft": False,
                "published_at": "2026-12-09T10:00:00Z",
                "html_url": "https://github.com/tekocheng/kernel-builder/releases/tag/marble-aospa-r30",
                "assets": [
                    {"name": "restore-boot-marble.zip", "download_count": 1},
                    {"name": "marble-aospa-shadedark-kernelsu-20261209.zip", "download_count": 14},
                ],
            },
            {
                "tag_name": "marble-old-r1",
                "name": "Old Release",
                "draft": False,
                "published_at": "2026-11-01T00:00:00Z",
                "assets": [{"name": "old.zip", "download_count": 50}],
            },
        ]

        rows = wd.collect_weekly_releases("tekocheng/kernel-builder", since=since, releases_fetcher=lambda _r: fake_releases)
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["tag"], "marble-aospa-r30")
        self.assertEqual(rows[0]["primary_zip"], "marble-aospa-shadedark-kernelsu-20261209.zip")
        self.assertEqual(rows[0]["downloads"], 15)

    def test_collect_upstream_ecosystem_and_render_html_and_markdown(self) -> None:
        now = dt.datetime(2026, 12, 11, 12, 0, tzinfo=dt.timezone.utc)
        since = now - dt.timedelta(days=7)
        sources = {
            "crdroid": {"display": "crDroid", "fetch": "git", "repo": "crdroidandroid/android_kernel_xiaomi_sm8450", "ref": "17.0"},
            "custom": {"display": "Custom"},
        }
        managers = {
            "none": {"display": "Stock"},
            "kernelsu": {"display": "KernelSU", "repo": "tiann/KernelSU", "ref": "main"},
        }
        patch_cfg = {
            "susfs": {
                "channels": {
                    "stable": {
                        "ref": "45a057536ddba12fd59fb583a8f5375f83be703e",
                        "refs": {"gki-android12-5.10": "45a057536ddba12fd59fb583a8f5375f83be703e"},
                    }
                }
            },
            "nomount": {"channels": {"stable": {"ref": "v2.3.1"}}},
        }

        def fake_json(url: str):
            if "crdroidandroid" in url:
                return [
                    {"sha": "1234567890abcdef", "commit": {"message": "Merge 5.10.277 <tag>\n\ndetails"}},
                    {"sha": "abcdef1234567890", "commit": {"message": "fix: touch"}},
                ]
            if "tiann/KernelSU" in url:
                return [{"sha": "9999999abcdef", "commit": {"message": "kernel: bump"}}]
            return []

        upstream = wd.collect_upstream_activity(sources, since=since, json_getter=fake_json)
        ecosystem = wd.collect_ecosystem_status(managers, patch_cfg, since=since, json_getter=fake_json)
        releases = [
            {
                "tag": "marble-crdroid-r1",
                "title": "marble-crdroid-kernelsu",
                "date": "2026-12-10",
                "url": "https://github.com/tekocheng/kernel-builder/releases/tag/marble-crdroid-r1",
                "downloads": 12,
                "primary_zip": "marble-crdroid-kernelsu-20261210.zip",
            }
        ]

        tg_html = wd.render_telegram_html(
            repo="tekocheng/kernel-builder",
            since=since,
            now=now,
            releases=releases,
            upstream=upstream,
            ecosystem=ecosystem,
        )
        self.assertIn("<b>Weekly Kernel Digest</b>", tg_html)
        self.assertIn("marble-crdroid-kernelsu", tg_html)
        self.assertNotIn("github.com", tg_html)
        self.assertIn("crDroid", tg_html)
        self.assertIn("2 commits", tg_html)
        self.assertIn("Merge 5.10.277 &lt;tag&gt;", tg_html)
        self.assertIn("KernelSU (1)", tg_html)
        self.assertIn("45a05753", tg_html)
        self.assertIn("v2.3.1", tg_html)
        self.assertIn("#weekly #digest #marble", tg_html)
        for emoji in ("🗞", "📦", "🔥", "🛡"):
            self.assertNotIn(emoji, tg_html)

        md = wd.render_markdown_summary(
            repo="tekocheng/kernel-builder",
            since=since,
            now=now,
            releases=releases,
            upstream=upstream,
            ecosystem=ecosystem,
        )
        self.assertIn("## Weekly Kernel Digest", md)
        self.assertIn("crdroidandroid/android_kernel_xiaomi_sm8450@17.0", md)

    def test_weekly_digest_workflow_has_safe_schedule_gate(self) -> None:
        wf = (ROOT / ".github" / "workflows" / "weekly-digest.yml").read_text(encoding="utf-8")
        self.assertIn("vars.WEEKLY_DIGEST_ENABLED == 'true'", wf)
        self.assertIn("scripts/weekly_digest.py", wf)

    def test_fetch_json_calls_http_get_json_and_admin_target_never_falls_back_to_public_channel(self) -> None:
        from unittest import mock

        called = {}

        def fake_get_json(url, **kwargs):
            called["url"] = url
            called["kwargs"] = kwargs
            return [{"sha": "abc1234"}]

        with mock.patch.object(wd.gh_http, "http_get_json", side_effect=fake_get_json):
            res = wd._fetch_json("https://api.github.com/repos/o/r/commits", token="tok123")
        self.assertEqual(res, [{"sha": "abc1234"}])
        self.assertEqual(called["kwargs"]["token"], "tok123")

        # --target admin without TELEGRAM_ADMIN_CHAT_ID must NOT send to public TELEGRAM_CHAT_ID
        with (
            mock.patch.object(wd, "collect_weekly_releases", return_value=[]),
            mock.patch.object(wd, "collect_upstream_activity", return_value=[]),
            mock.patch.object(wd, "collect_ecosystem_status", return_value={"managers": [], "susfs_stable": "", "nomount_stable": ""}),
            mock.patch.object(wd, "send_digest_telegram") as mock_send,
            mock.patch.dict("os.environ", {"TELEGRAM_BOT_TOKEN": "123:TOK", "TELEGRAM_CHAT_ID": "@pubchan", "TELEGRAM_ADMIN_CHAT_ID": ""}, clear=False),
        ):
            rc = wd.main(["--target", "admin", "--send-telegram"])
        self.assertEqual(rc, 0)
        mock_send.assert_not_called()


if __name__ == "__main__":
    unittest.main()
