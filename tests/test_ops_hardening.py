"""Unit tests for ops hardening: token expiry watchdog, state backup/restore, crons, and ops docs."""

from __future__ import annotations

import datetime as dt
import io
import json
import os
import re
import sys
import tempfile
import unittest
import urllib.error
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from typing import Any
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

import check_token_expiry as cte  # noqa: E402
import state_backup as sb  # noqa: E402
import validate as validate_mod  # noqa: E402

EMOJI_RE = re.compile(r"[\U0001F000-\U0001FAFF\u2139\u2300-\u23FF\u2600-\u27BF\u2B00-\u2BFF\uFE0F]")
CRON_RE = re.compile(r"""cron:\s*["']([^"']+)["']""")


class TestOpsHardening(unittest.TestCase):
    def test_parse_github_token_expiration_formats(self) -> None:
        self.assertEqual(
            cte.parse_github_token_expiration("2026-12-30 14:15:00 UTC"),
            dt.datetime(2026, 12, 30, 14, 15, 0, tzinfo=dt.timezone.utc),
        )
        self.assertEqual(
            cte.parse_github_token_expiration("2026-12-30 14:15:00 +0200"),
            dt.datetime(2026, 12, 30, 12, 15, 0, tzinfo=dt.timezone.utc),
        )
        self.assertEqual(
            cte.parse_github_token_expiration("2026-12-30T14:15:00Z"),
            dt.datetime(2026, 12, 30, 14, 15, 0, tzinfo=dt.timezone.utc),
        )
        self.assertIsNone(cte.parse_github_token_expiration(""))
        self.assertIsNone(cte.parse_github_token_expiration("not-a-date"))

    def test_inspect_token_expiry_all_statuses_and_no_secret_leak(self) -> None:
        now = dt.datetime(2026, 12, 16, 0, 0, tzinfo=dt.timezone.utc)
        secret_val = "github_pat_SUPER_SECRET_VALUE_98765"

        # 1. Unset
        res_unset = cte.inspect_token_expiry("   ", label="CORE_REPO_TOKEN", now_utc=now)
        self.assertEqual(res_unset["status"], "unset")

        # 2. OK (> warn_days)
        res_ok = cte.inspect_token_expiry(
            secret_val,
            label="CORE_REPO_TOKEN",
            warn_days=14,
            now_utc=now,
            header_getter=lambda u, h: (200, {"github-authentication-token-expiration": "2027-02-01 00:00:00 UTC"}),
        )
        self.assertEqual(res_ok["status"], "ok")
        self.assertGreater(res_ok["days_left"], 14)

        # 3. Expiring (<= warn_days)
        res_expiring = cte.inspect_token_expiry(
            secret_val,
            label="CORE_REPO_TOKEN",
            warn_days=14,
            now_utc=now,
            header_getter=lambda u, h: (200, {"GitHub-Authentication-Token-Expiration": "2026-12-26 00:00:00 UTC"}),
        )
        self.assertEqual(res_expiring["status"], "expiring")
        self.assertEqual(res_expiring["days_left"], 10)

        # 4. Expired (401 + past header)
        def raise_401(u: str, h: dict[str, str]) -> tuple[int, dict[str, str]]:
            raise urllib.error.HTTPError(u, 401, "Bad credentials", hdrs={}, fp=None)  # type: ignore[arg-type]

        res_401 = cte.inspect_token_expiry(secret_val, label="CORE_REPO_TOKEN", now_utc=now, header_getter=raise_401)
        self.assertEqual(res_401["status"], "expired")

        # 5. No-expiry (classic PAT or app token)
        res_no_exp = cte.inspect_token_expiry(
            secret_val,
            label="CORE_REPO_TOKEN",
            now_utc=now,
            header_getter=lambda u, h: (200, {}),
        )
        self.assertEqual(res_no_exp["status"], "no-expiry")

        # 6. Network/unexpected error
        def raise_err(u: str, h: dict[str, str]) -> tuple[int, dict[str, str]]:
            raise RuntimeError(f"leaked? {secret_val}")

        res_err = cte.inspect_token_expiry(secret_val, label="CORE_REPO_TOKEN", now_utc=now, header_getter=raise_err)
        self.assertEqual(res_err["status"], "error")
        self.assertNotIn(secret_val, res_err["detail"])

        # Summary & Telegram alert must be zero-emoji and never contain raw secret
        md = cte.render_markdown_summary([res_unset, res_ok, res_expiring, res_401, res_no_exp, res_err])
        self.assertIn("Token Expiry Watchdog", md)
        self.assertNotIn(secret_val, md)
        self.assertIsNone(EMOJI_RE.search(md))

        alert_ok = cte.render_telegram_alert([res_ok, res_no_exp])
        self.assertEqual(alert_ok, "")

        alert_bad = cte.render_telegram_alert([res_ok, res_expiring], run_url="https://example.org/run/1")
        self.assertIn("Token Expiry Alert", alert_bad)
        self.assertIn("CORE_REPO_TOKEN", alert_bad)
        self.assertNotIn(secret_val, alert_bad)
        self.assertIsNone(EMOJI_RE.search(alert_bad))

    def test_token_watchdog_cli_sends_only_to_admin_dm(self) -> None:
        sent_dms: list[tuple[str, str, str]] = []
        secret_val = "github_pat_NEVER_PRINT_ME_123"
        with tempfile.TemporaryDirectory() as td:
            summary_file = Path(td) / "summary.md"
            with (
                mock.patch.dict(
                    os.environ,
                    {
                        "CORE_REPO_TOKEN": secret_val,
                        "TELEGRAM_BOT_TOKEN": "123:TOK",
                        "TELEGRAM_ADMIN_CHAT_ID": "55555",
                        "TELEGRAM_CHAT_ID": "-10099999",
                    },
                    clear=False,
                ),
                mock.patch.object(
                    cte,
                    "_default_header_getter",
                    return_value=(200, {"github-authentication-token-expiration": "2020-01-01 00:00:00 UTC"}),
                ),
                mock.patch.object(
                    cte.gh_http,
                    "send_telegram_text",
                    side_effect=lambda tok, chat, text, **kw: sent_dms.append((tok, chat, text)),
                ),
            ):
                out_buf, err_buf = io.StringIO(), io.StringIO()
                with redirect_stdout(out_buf), redirect_stderr(err_buf):
                    rc = cte.main(
                        [
                            "--token-env",
                            "CORE_REPO_TOKEN",
                            "--repo",
                            "tekocheng/kernel-builder",
                            "--step-summary",
                            str(summary_file),
                            "--send-telegram",
                        ]
                    )
            self.assertEqual(rc, 0)
            self.assertEqual(len(sent_dms), 1)
            self.assertEqual(sent_dms[0][1], "55555")
            self.assertNotIn(secret_val, out_buf.getvalue() + err_buf.getvalue() + summary_file.read_text(encoding="utf-8"))

    def test_state_backup_export_validate_and_restore_roundtrip(self) -> None:
        news_body = '<!-- telegram-news-state:{"v":1,"feeds":{"kernelsu":{"seen_ids":["rel:v1.0"]}}} -->'
        chan_body = '<!-- telegram-channel-state:{"v":1,"targets":{"-1001":{"slots":{}}}} -->'
        fake_releases = [
            {"id": 101, "tag_name": "telegram-news-state", "name": "telegram-news-state", "body": news_body, "draft": True},
            {"id": 102, "tag_name": "telegram-channel-state", "name": "telegram-channel-state", "body": chan_body, "draft": True},
            {"id": 103, "tag_name": "marble-aospa-r1", "name": "Release 1", "body": "Notes", "draft": False},
        ]

        def mock_export_req(path: str, method: str = "GET", payload: Any = None) -> Any:
            if "page=1" in path and method == "GET":
                return fake_releases
            return []

        bundle = sb.export_state_bundle(
            "tekocheng/kernel-builder",
            "ghp_test",
            config_dir=ROOT / "config",
            gh_request=mock_export_req,
        )
        self.assertEqual(sorted(bundle["states"].keys()), ["telegram-channel-state", "telegram-news-state"])
        self.assertIn("news-feeds.json", bundle["configs"])
        self.assertIn("patch.json", bundle["configs"])
        self.assertEqual(sb.validate_state_bundle(bundle)["sha256"], sb.compute_states_sha256(bundle["states"]))

        # Tamper rejection
        tampered = json.loads(json.dumps(bundle))
        tampered["states"]["telegram-news-state"]["body"] += "x"
        with self.assertRaisesRegex(ValueError, "SHA-256"):
            sb.validate_state_bundle(tampered)

        # Invalid schema / tag rejection
        with self.assertRaisesRegex(ValueError, "schema_version"):
            sb.validate_state_bundle({**bundle, "schema_version": 99})

        bad_tag_states = {"evil-tag": {"body": "x"}}
        with self.assertRaisesRegex(ValueError, "Unsupported backup state tag"):
            sb.validate_state_bundle({**bundle, "states": bad_tag_states, "sha256": sb.compute_states_sha256(bad_tag_states)})

        # Invalid scope rejection
        with self.assertRaisesRegex(ValueError, "Invalid restore scope"):
            sb.restore_state_bundle(bundle, "tekocheng/kernel-builder", "ghp_test", only="invalid")

        # Dry run performs zero POST/PATCH mutations
        dry_calls: list[tuple[str, str, Any]] = []

        def mock_dry_req(path: str, method: str = "GET", payload: Any = None) -> Any:
            dry_calls.append((method, path, payload))
            return []

        res_dry = sb.restore_state_bundle(bundle, "tekocheng/kernel-builder", "ghp_test", only="all", dry_run=True, gh_request=mock_dry_req)
        self.assertTrue(res_dry["dry_run"])
        self.assertEqual(res_dry["restored"], ["telegram-news-state", "telegram-channel-state"])
        self.assertFalse(any(m in ("POST", "PATCH") for m, _, _ in dry_calls))

        # Selective restore: telegram-news-state patched (exists), telegram-channel-state skipped (only=news);
        # then only=channel creates (POST) with draft=True.
        live_calls: list[tuple[str, str, Any]] = []

        def mock_restore_req(path: str, method: str = "GET", payload: Any = None) -> Any:
            live_calls.append((method, path, payload))
            if method == "GET":
                return [fake_releases[0]]  # only telegram-news-state currently exists
            return {"ok": True}

        res_news = sb.restore_state_bundle(bundle, "tekocheng/kernel-builder", "ghp_test", only="news", gh_request=mock_restore_req)
        self.assertEqual(res_news["restored"], ["telegram-news-state"])
        patch_call = next((p, body) for m, p, body in live_calls if m == "PATCH")
        self.assertIn("/releases/101", patch_call[0])
        self.assertTrue(patch_call[1]["draft"])
        self.assertFalse(patch_call[1]["prerelease"])

        live_calls.clear()
        res_chan = sb.restore_state_bundle(bundle, "tekocheng/kernel-builder", "ghp_test", only="channel", gh_request=mock_restore_req)
        self.assertEqual(res_chan["restored"], ["telegram-channel-state"])
        post_call = next((p, body) for m, p, body in live_calls if m == "POST")
        self.assertTrue(post_call[1]["draft"])
        self.assertEqual(post_call[1]["tag_name"], "telegram-channel-state")

    def test_scheduled_workflows_use_off_peak_crons_and_ops_docs_exist(self) -> None:
        for wf_name in (
            "cleanup.yml",
            "check-updates.yml",
            "auto-build.yml",
            "compat-matrix.yml",
            "weekly-digest.yml",
            "news-feed.yml",
            "state-backup.yml",
        ):
            txt = (ROOT / ".github" / "workflows" / wf_name).read_text(encoding="utf-8")
            crons = CRON_RE.findall(txt)
            self.assertGreater(len(crons), 0, f"{wf_name} must declare at least one cron")
            for expr in crons:
                minute_field = expr.split()[0]
                self.assertNotEqual(minute_field, "0", f"{wf_name} uses top-of-hour cron {expr!r}")

        # state-backup.yml validation & actions check
        sb_wf = (ROOT / ".github" / "workflows" / "state-backup.yml").read_text(encoding="utf-8")
        self.assertIn("actions/upload-artifact@v7", sb_wf)
        self.assertIn("gh run download", sb_wf)
        self.assertIn("CORE_REPO_TOKEN", sb_wf)
        declared = set(validate_mod.section_inputs(sb_wf, "workflow_dispatch", "state-backup.yml"))
        self.assertEqual(declared, {"action", "backup_run_id", "scope", "dry_run"})

        for doc_rel in ("docs/operations/README.md", "docs/operations/README.id.md"):
            doc_path = ROOT / doc_rel
            self.assertTrue(doc_path.is_file(), f"Missing operations doc: {doc_rel}")
            self.assertGreater(len(doc_path.read_text(encoding="utf-8")), 500)


if __name__ == "__main__":
    unittest.main()
