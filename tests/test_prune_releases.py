#!/usr/bin/env python3
"""Unit tests for scripts/prune_releases.py and clean-releases.yml release pruning."""

from __future__ import annotations

import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
import diff_release_audit as dra  # noqa: E402
import prune_releases as pr  # noqa: E402


def _make_rel(rel_id: int, tag: str, pub: str, *, source: str = "", draft: bool = False) -> dict:
    body = ""
    if source:
        body = dra.encode_marker("release-audit", {"v": 1, "device": "marble", "source": source, "entries": []})
    return {
        "id": rel_id,
        "tag_name": tag,
        "name": tag,
        "published_at": pub,
        "created_at": pub,
        "draft": draft,
        "body": body,
        "assets": [],
    }


class PruneReleasesTests(unittest.TestCase):
    def test_retains_newest_n_per_source_and_protects_seed_and_drafts(self) -> None:
        releases = [
            _make_rel(1, "melt-seed", "2026-01-01T00:00:00Z"),
            _make_rel(2, "marble-aospa-r1", "2026-12-01T00:00:00Z", source="aospa-shadedark"),
            _make_rel(3, "marble-aospa-r2", "2026-12-02T00:00:00Z", source="aospa-shadedark"),
            _make_rel(4, "marble-aospa-r3", "2026-12-03T00:00:00Z", source="aospa-shadedark"),
            _make_rel(5, "marble-aospa-draft", "2026-11-01T00:00:00Z", source="aospa-shadedark", draft=True),
            _make_rel(6, "marble-melt-r1", "2026-12-01T00:00:00Z"),
            _make_rel(7, "marble-melt-r2", "2026-12-04T00:00:00Z"),
            _make_rel(8, "marble-melt-r3", "2026-12-05T00:00:00Z"),
        ]
        plan = pr.plan_release_pruning(releases, keep_per_source=2)
        self.assertEqual(plan["protected"], ["melt-seed"])
        self.assertEqual(plan["skipped_drafts"], ["marble-aospa-draft"])
        pruned_tags = sorted(r["tag_name"] for r in plan["to_delete"])
        self.assertEqual(pruned_tags, ["marble-aospa-r1", "marble-melt-r1"])
        self.assertEqual(plan["groups"]["marble/aospa-shadedark"]["kept"], ["marble-aospa-r3", "marble-aospa-r2"])
        self.assertEqual(plan["groups"]["marble/melt"]["kept"], ["marble-melt-r3", "marble-melt-r2"])

    def test_prune_releases_deletes_release_and_tag_and_honors_dry_run(self) -> None:
        releases = [
            _make_rel(10, "marble-evox-r1", "2026-12-01T00:00:00Z", source="evolutionx"),
            _make_rel(11, "marble-evox-r2", "2026-12-02T00:00:00Z", source="evolutionx"),
        ]

        def fake_get(url: str, **_kw: object) -> str:
            if "page=1" in url:
                return json.dumps(releases)
            return "[]"

        deleted_urls: list[str] = []

        def fake_del(url: str, **_kw: object) -> int:
            deleted_urls.append(url)
            return 204

        dry = pr.prune_releases("o/r", keep_per_source=1, dry_run=True, getter=fake_get, deleter=fake_del)
        self.assertEqual(deleted_urls, [])
        self.assertEqual(dry["deleted_releases"], ["marble-evox-r1"])

        live = pr.prune_releases("o/r", keep_per_source=1, dry_run=False, getter=fake_get, deleter=fake_del)
        self.assertEqual(live["deleted_releases"], ["marble-evox-r1"])
        self.assertEqual(live["deleted_tags"], ["marble-evox-r1"])
        self.assertEqual(
            deleted_urls,
            [
                "https://api.github.com/repos/o/r/releases/10",
                "https://api.github.com/repos/o/r/git/refs/tags/marble-evox-r1",
            ],
        )
        md = pr.render_step_summary(live)
        self.assertIn("`marble/evolutionx`", md)

    def test_cleanup_workflow_does_not_overlap_clean_releases(self) -> None:
        wf = (ROOT / ".github" / "workflows" / "cleanup.yml").read_text(encoding="utf-8")
        self.assertNotIn("prune_releases:", wf)
        self.assertNotIn("keep_releases_per_source:", wf)
        self.assertNotIn("RELEASE_RETENTION_KEEP", wf)
        self.assertNotIn("scripts/prune_releases.py", wf)
        self.assertNotIn("contents: write", wf)

    def test_global_latest_mode_keeps_only_github_latest_and_protected_tags(self) -> None:
        releases = [
            _make_rel(1, "melt-seed", "2026-01-01T00:00:00Z"),
            _make_rel(2, "latest", "2026-02-01T00:00:00Z"),
            _make_rel(3, "marble-aospa-r1", "2026-12-01T00:00:00Z", source="aospa-shadedark"),
            _make_rel(4, "marble-evox-r2", "2026-12-05T00:00:00Z", source="evolutionx"),
            {**_make_rel(5, "marble-evox-beta", "2026-12-06T00:00:00Z", source="evolutionx"), "prerelease": True},
            _make_rel(6, "marble-draft", "2026-12-07T00:00:00Z", source="evolutionx", draft=True),
        ]
        plan = pr.plan_release_pruning(releases, keep_per_source=1, mode="global-latest")
        self.assertEqual(sorted(plan["protected"]), ["latest", "melt-seed"])
        self.assertEqual(plan["skipped_drafts"], ["marble-draft"])
        # GitHub's actual Latest (newest non-prerelease = marble-evox-r2) MUST be kept even though prerelease is newer.
        self.assertEqual(plan["groups"]["global"]["kept"], ["marble-evox-r2"])
        pruned_tags = sorted(r["tag_name"] for r in plan["to_delete"])
        self.assertEqual(pruned_tags, ["marble-aospa-r1", "marble-evox-beta"])

        summary = pr.render_step_summary(
            {
                "mode": "global-latest",
                "keep_per_source": 1,
                "dry_run": True,
                "total_scanned": len(releases),
                "groups": plan["groups"],
                "protected": plan["protected"],
                "skipped_drafts": plan["skipped_drafts"],
                "deleted_releases": pruned_tags,
                "errors": [],
            }
        )
        self.assertIn("`global-latest`", summary)
        self.assertIn("`marble-evox-r2`", summary)
        self.assertIn("`melt-seed`", summary)

    def test_clean_releases_workflow_keeps_latest_and_melt_seed(self) -> None:
        wf = (ROOT / ".github" / "workflows" / "clean-releases.yml").read_text(encoding="utf-8")
        self.assertIn("uses: ./.github/actions/fetch-core", wf)
        self.assertIn("core_token: ${{ secrets.CORE_REPO_TOKEN }}", wf)
        self.assertIn("contents: write", wf)
        self.assertIn("per-source", wf)
        self.assertIn("global-latest", wf)
        self.assertIn('default: "1"', wf)
        self.assertIn("scripts/prune_releases.py", wf)
        self.assertIn("--mode", wf)
        self.assertIn("--protect-tag", wf)


if __name__ == "__main__":
    unittest.main()
