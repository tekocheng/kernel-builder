#!/usr/bin/env python3
"""Unit tests for scripts/check_susfs_updates.py and .github/workflows/check-updates.yml."""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
import check_susfs_updates as checker  # noqa: E402


class CheckSusfsUpdatesTests(unittest.TestCase):
    def _write_patch_config(self, tmp: Path) -> Path:
        cfg = {
            "susfs": {
                "repo": "https://gitlab.com/simonpunk/susfs4ksu",
                "channels": {
                    "stable": {
                        "ref": "45a057536ddba12fd59fb583a8f5375f83be703e",
                        "refs": {
                            "gki-android12-5.10": "45a057536ddba12fd59fb583a8f5375f83be703e",
                            "gki-android15-6.6": "b74a5a2b4c8a4b0fe2835fbb53869d1f55fa8a85",
                        },
                        "ksu_ref": "019a3c0103a8f8d56675546016c4073d0fd18352",
                        "ksu_refs": {
                            "gki-android12-5.10": "019a3c0103a8f8d56675546016c4073d0fd18352",
                            "gki-android15-6.6": "019a3c0103a8f8d56675546016c4073d0fd18352",
                        },
                    }
                },
            }
        }
        path = tmp / "patch.json"
        path.write_text(json.dumps(cfg), encoding="utf-8")
        return path

    def test_detects_up_to_date_and_new_release_with_synced_ksu(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_str:
            cfg = self._write_patch_config(Path(tmp_str))
            new_susfs = "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"
            new_ksu = "bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb"

            def fake_fetch(_repo: str, branch: str) -> list[dict]:
                if branch == "gki-android12-5.10":
                    return [
                        {
                            "id": new_susfs,
                            "title": "Bump version to 2.5.0",
                            "message": f"Bump version to 2.5.0\n- Latest synced KernelSU commit: https://github.com/tiann/KernelSU/commit/{new_ksu}\n",
                        }
                    ]
                return [
                    {
                        "id": "b74a5a2b4c8a4b0fe2835fbb53869d1f55fa8a85",
                        "title": "Bump version to 2.4.0",
                        "message": "Bump version to 2.4.0\n- Latest synced KernelSU commit: https://github.com/tiann/KernelSU/commit/019a3c0103a8f8d56675546016c4073d0fd18352\n",
                    }
                ]

            results = checker.check_all_branches(cfg, fetcher=fake_fetch)
            self.assertEqual(len(results), 2)
            self.assertEqual(results[0]["status"], "new_release")
            self.assertTrue(results[0]["has_update"])
            self.assertEqual(results[0]["latest_release_version"], "v2.5.0")
            self.assertEqual(results[0]["recommended_ksu_ref"], new_ksu)
            self.assertEqual(results[1]["status"], "current")
            self.assertFalse(results[1]["has_update"])

            md = checker.render_step_summary(results)
            self.assertIn("Updates detected", md)
            self.assertIn("New release (v2.5.0)", md)
            self.assertIn(new_susfs, md)
            self.assertIn(new_ksu, md)

            tg = checker.render_telegram_message(results, run_url="https://github.com/example/run/1")
            self.assertIn("SUSFS Stable update detected", tg)
            self.assertIn("gki-android12-5.10", tg)
            self.assertIn(new_ksu[:12], tg)

    def test_detects_upstream_kernelsu_sync_without_version_bump(self) -> None:
        new_ksu = "de71f67fd018ab68cbefa73426ad986e4fcf2d75"
        res = checker.evaluate_branch(
            "gki-android12-5.10",
            "45a057536ddba12fd59fb583a8f5375f83be703e",
            "019a3c0103a8f8d56675546016c4073d0fd18352",
            [
                {
                    "id": "f71782b891390000000000000000000000000000",
                    "title": "KernelSU: Sync with upstream",
                    "message": f"KernelSU: Sync with upstream\n- See https://github.com/tiann/KernelSU/commit/{new_ksu}\n",
                },
                {
                    "id": "45a057536ddba12fd59fb583a8f5375f83be703e",
                    "title": "Bump version to 2.4.0",
                    "message": "Bump version to 2.4.0\n",
                },
            ],
        )
        self.assertEqual(res["status"], "ksu_sync")
        self.assertTrue(res["has_update"])
        self.assertEqual(res["recommended_ksu_ref"], new_ksu)

    def test_extract_ksu_commit_picks_last_commit_when_multiple_listed(self) -> None:
        older1 = "28e7f5edcb1cf5b8384b6b6fcb6f8ab9792591ca"
        older2 = "3a9ade2f2682cadcf6891c8953a4fc88ba3e5ec8"
        newest = "a3958a6a5f0349feda5ee86e65cc95ad62e55f20"
        msg = (
            "kernel & KernelSU: Sync with upstream\n\n"
            f"- See https://github.com/tiann/KernelSU/commit/{older1}\n"
            f"- See https://github.com/tiann/KernelSU/commit/{older2}\n"
            f"- See https://github.com/tiann/KernelSU/commit/{newest}\n"
        )
        self.assertEqual(checker.extract_ksu_commit(msg), newest)
        res = checker.evaluate_branch(
            "gki-android12-5.10",
            "10182e277155b9b9f3875f1578711ab87da3c991",
            "a142d89611cdc1accbb633da050fee30673f4a2b",
            [
                {
                    "id": "22cb310d506c77c81df6901724abf9fb28302690",
                    "title": "kernel & KernelSU: Sync with upstream",
                    "message": msg,
                },
                {
                    "id": "10182e277155b9b9f3875f1578711ab87da3c991",
                    "title": "KernelSU: Sync with upstream",
                    "message": "KernelSU: Sync with upstream\n- See https://github.com/tiann/KernelSU/commit/a142d89611cdc1accbb633da050fee30673f4a2b\n",
                },
            ],
        )
        self.assertEqual(res["status"], "ksu_sync")
        self.assertEqual(res["recommended_ksu_ref"], newest)

    def test_parse_telegram_targets_supports_topics_and_multi_chat(self) -> None:
        self.assertEqual(
            checker.parse_telegram_targets("-100123:42, @mychannel, 999", default_topic="7"),
            [("-100123", "42"), ("@mychannel", "7"), ("999", "7")],
        )
        self.assertEqual(
            checker.parse_telegram_targets("12345", default_topic="not-a-number"),
            [("12345", "")],
        )

    def test_workflow_file_is_least_privilege_and_wired(self) -> None:
        wf = (ROOT / ".github" / "workflows" / "check-updates.yml").read_text(encoding="utf-8")
        self.assertIn("permissions:\n  contents: read", wf)
        self.assertIn("scripts/check_susfs_updates.py", wf)
        self.assertIn("scripts/check_token_expiry.py", wf)
        self.assertIn('cron: "23 5 * * *"', wf)
        self.assertIn('cron: "23 17 * * *"', wf)
        self.assertIn("github.event.schedule == '23 5 * * *'", wf)
        self.assertIn("--notify-tip-hours 13", wf)
        self.assertIn("TELEGRAM_ADMIN_CHAT_ID", wf)
        self.assertNotIn("TELEGRAM_CHAT_ID", wf)
        self.assertNotIn("TELEGRAM_TOPIC_ID", wf)
        self.assertIn("GITHUB_STEP_SUMMARY", wf)
        self.assertIn("create_pr:", wf)
        self.assertIn("open-pr:", wf)
        self.assertIn("pull-requests: write", wf)
        self.assertIn("--write-config", wf)

    def test_apply_updates_to_patch_config_writes_new_pins_and_pr_body(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_str:
            cfg = self._write_patch_config(Path(tmp_str))
            new_susfs = "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"
            new_ksu = "bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb"
            results = [
                {
                    "branch": "gki-android12-5.10",
                    "pinned_ref": "45a057536ddba12fd59fb583a8f5375f83be703e",
                    "pinned_ksu_ref": "019a3c0103a8f8d56675546016c4073d0fd18352",
                    "latest_tip_ref": new_susfs,
                    "latest_tip_title": "Bump version to 2.5.0",
                    "latest_release_ref": new_susfs,
                    "latest_release_version": "v2.5.0",
                    "recommended_ksu_ref": new_ksu,
                    "status": "new_release",
                    "status_label": "New release (v2.5.0)",
                    "has_update": True,
                }
            ]
            changed = checker.apply_updates_to_patch_config(cfg, results)
            self.assertTrue(changed)
            updated = json.loads(cfg.read_text(encoding="utf-8"))
            stable = updated["susfs"]["channels"]["stable"]
            self.assertEqual(stable["ref"], new_susfs)
            self.assertEqual(stable["refs"]["gki-android12-5.10"], new_susfs)
            self.assertEqual(stable["ksu_ref"], new_ksu)
            self.assertEqual(stable["ksu_refs"]["gki-android12-5.10"], new_ksu)
            # Re-applying the same results is a clean no-op.
            self.assertFalse(checker.apply_updates_to_patch_config(cfg, results))

            body = checker.render_pr_body(results, run_url="https://github.com/example/run/9")
            self.assertIn("config/patch.json", body)
            self.assertIn("https://github.com/example/run/9", body)
            self.assertIn("Validate Builder", body)

    def test_daily_tip_commits_notify_only_within_window_without_triggering_pr(self) -> None:
        import datetime as dt

        now = dt.datetime(2026, 12, 11, 12, 0, tzinfo=dt.timezone.utc)
        pinned_susfs = "a" * 40
        pinned_ksu = "b" * 40
        fresh_sha = "1" * 40
        stale_sha = "2" * 40

        fresh_commits = [
            {
                "id": fresh_sha,
                "title": "KernelSU: sucompat: Fix cred leak",
                "message": "KernelSU: sucompat: Fix cred leak",
                "committed_date": "2026-12-11T08:00:00Z",
            },
            {
                "id": pinned_susfs,
                "title": "Bump version to v2.4.0",
                "message": f"Bump version to v2.4.0\nhttps://github.com/tiann/KernelSU/commit/{pinned_ksu}",
                "committed_date": "2026-12-01T00:00:00Z",
            },
        ]
        res_fresh = checker.evaluate_branch(
            "gki-android12-5.10", pinned_susfs, pinned_ksu, fresh_commits, now=now, tip_window_hours=13
        )
        self.assertFalse(res_fresh["has_update"])
        self.assertTrue(res_fresh["has_daily_tip_commits"])
        msg = checker.render_telegram_message([res_fresh])
        self.assertIn("SUSFS daily commit(s) detected", msg)
        self.assertIn(f"{fresh_sha[:8]} KernelSU: sucompat: Fix cred leak", msg)

        stale_commits = [
            {
                "id": stale_sha,
                "title": "Old non-release fix",
                "message": "Old non-release fix",
                "committed_date": "2026-12-09T00:00:00Z",
            },
            fresh_commits[1],
        ]
        res_stale = checker.evaluate_branch(
            "gki-android12-5.10", pinned_susfs, pinned_ksu, stale_commits, now=now, tip_window_hours=13
        )
        self.assertFalse(res_stale["has_update"])
        self.assertFalse(res_stale["has_daily_tip_commits"])


if __name__ == "__main__":
    unittest.main()
