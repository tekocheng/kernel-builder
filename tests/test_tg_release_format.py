"""Unit tests for shared scripts/tg_release_format.py helpers and CLI."""

from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

import tg_release_format as trf  # noqa: E402


class TestTgReleaseFormat(unittest.TestCase):
    def test_truncate_html_preserves_short_and_closes_pre_tag(self) -> None:
        self.assertEqual(trf.truncate_html_text("hello", 20), "hello")
        raw = "<pre>\n" + "\n".join(f"line {i} value" for i in range(40)) + "\n</pre>"
        out = trf.truncate_html_text(raw, 120)
        self.assertLessEqual(trf.utf16_len(out), 120)
        self.assertEqual(out.count("<pre>"), out.count("</pre>"))

        # Single oversized line falls back cleanly without breaking HTML entities
        long_line = "&amp; " + ("x" * 80) + "&gt;"
        fallback = trf.truncate_html_text(long_line, 25)
        self.assertLessEqual(trf.utf16_len(fallback), 25)
        self.assertFalse(fallback.endswith("&"))

    def test_build_safe_caption_preserves_footer_and_utf16_cap(self) -> None:
        base = "\n".join([f"Line {i}: details" for i in range(60)])
        footer = "#marble #aospa\nsha256: <code>" + ("a" * 64) + "</code>"
        out = trf.build_safe_caption(base, footer, max_len=240)
        self.assertLessEqual(trf.utf16_len(out), 240)
        self.assertTrue(out.endswith(footer))

        # Extreme tight cap degrades gracefully
        tight = trf.build_safe_caption("Header text here", "F" * 230, max_len=120)
        self.assertLessEqual(trf.utf16_len(tight), 120)

    def test_build_safe_caption_never_exceeds_limit_with_unclosed_pre_tag(self) -> None:
        footer = "#marble"
        max_len = 90
        # budget = 90 - (len("#marble") + 1) = 82; "<pre>\nok\n" + 73 chars == 82 UTF-16 units
        base = "<pre>\nok\n" + ("a" * 73) + "\n" + ("b" * 50) + "\n</pre>"
        out = trf.build_safe_caption(base, footer, max_len=max_len)
        self.assertLessEqual(trf.utf16_len(out), max_len)
        self.assertEqual(out.count("<pre>"), out.count("</pre>"))
        self.assertTrue(out.endswith(footer))

    def test_render_promote_caption_strips_emojis_keeps_github_urls_and_handles_multi_zip(self) -> None:
        cap = trf.render_promote_caption(
            rel_name="marble-AOSPA-multi",
            uname_val="5.10.276-calcite",
            extra_meta="Manager: KernelSU & SukiSU\nSUSFS: v2.4.0\n\nExtra info",
            zip_name="marble-aospa-multi.zip",
            sha256="b" * 64,
            zip_count=2,
            hashtags_line="#marble #aospa",
            custom_note="Daily build \U0001F680 https://github.com/tekocheng/kernel-builder/releases/1 ready & tested",
        )
        self.assertIn("<b>marble-AOSPA-multi</b>", cap)
        self.assertIn("File: <code>marble-aospa-multi.zip</code>", cap)
        self.assertIn("Note: Daily build https://github.com/tekocheng/kernel-builder/releases/1 ready &amp; tested", cap)
        self.assertIsNone(trf.EMOJI_RE.search(cap))
        self.assertLessEqual(trf.utf16_len(cap), 1020)

    def test_cli_subcommands_handle_negative_chat_id_and_jsonl_pack(self) -> None:
        cli = ROOT / "scripts" / "tg_release_format.py"
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            jsonl = tmp / "posts.jsonl"
            packed = tmp / "posts.json"
            p1 = subprocess.run(
                [
                    sys.executable,
                    str(cli),
                    "append-post",
                    f"--jsonl={jsonl}",
                    "--chat-id=-1001234567890",
                    "--chat-username=chan",
                    "--topic-id=42",
                    "--message-id=501",
                    "--kind=document",
                    "--file=kernel.zip",
                    f"--sha256={'c' * 64}",
                    "--device=marble",
                    "--source=aospa-shadedark",
                    "--variant=kernelsu",
                    "--title=marble-AOSPA",
                    "--uname=5.10.276",
                ],
                capture_output=True,
                text=True,
                check=True,
            )
            self.assertEqual(p1.returncode, 0)
            subprocess.run(
                [sys.executable, str(cli), "pack-posts", f"--jsonl={jsonl}", f"--json={packed}"],
                capture_output=True,
                text=True,
                check=True,
            )
            rows = json.loads(packed.read_text(encoding="utf-8"))
            self.assertEqual(len(rows), 1)
            self.assertEqual(rows[0]["chat_id"], "-1001234567890")
            self.assertEqual(rows[0]["message_id"], 501)

            cap_proc = subprocess.run(
                [
                    sys.executable,
                    str(cli),
                    "promote-caption",
                    "--rel-name=-dash-title",
                    "--note=-starts-with-dash",
                    "--zip-count=1",
                ],
                capture_output=True,
                text=True,
                check=True,
            )
            self.assertIn("<b>-dash-title</b>", cap_proc.stdout)
            self.assertIn("Note: -starts-with-dash", cap_proc.stdout)

    def test_file_excerpt_helper_and_cli(self) -> None:
        cli = ROOT / "scripts" / "tg_release_format.py"
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            missing = tmp / "missing.txt"
            self.assertEqual(trf.read_file_excerpt(missing), "")

            sample = tmp / "autofix.txt"
            sample.write_text(
                "\n  first finding  \n\n  " + ("x" * 20) + "  \nthird\nfourth\n",
                encoding="utf-8",
            )
            self.assertEqual(
                trf.read_file_excerpt(sample, max_lines=2, max_chars=10, prefix="Auto-fix: "),
                "Auto-fix: first find\nAuto-fix: xxxxxxxxxx",
            )

            proc = subprocess.run(
                [
                    sys.executable,
                    str(cli),
                    "file-excerpt",
                    f"--file={sample}",
                    "--max-lines=3",
                    "--max-chars=15",
                    "--prefix=Note: ",
                ],
                capture_output=True,
                text=True,
                check=True,
            )
            self.assertEqual(
                proc.stdout.strip().splitlines(),
                ["Note: first finding", "Note: " + ("x" * 15), "Note: third"],
            )

            empty_proc = subprocess.run(
                [sys.executable, str(cli), "file-excerpt", f"--file={missing}"],
                capture_output=True,
                text=True,
                check=True,
            )
            self.assertEqual(empty_proc.stdout, "")

    def test_shared_sanitizer_constants_stay_in_sync(self) -> None:
        import news_feed as nf  # noqa: PLC0415
        import telegram_channel_manager as tcm  # noqa: PLC0415

        self.assertIs(trf.EMOJI_RE, nf.EMOJI_RE)
        self.assertIs(trf.EMOJI_RE, tcm.EMOJI_RE)
        self.assertIs(trf.GITHUB_URL_RE, tcm.GITHUB_URL_RE)
        self.assertIs(trf.utc_now_iso, nf.utc_now_iso)
        self.assertIs(trf.utc_now_iso, tcm.utc_now_iso)

        sample = "Hello \U0001F680\uFE0E\uFE0F world https://github.com/tekocheng/kernel-builder/releases/tag/v1 done"
        cleaned = tcm.sanitize_public_text(sample)
        self.assertEqual(cleaned, "Hello world https://github.com/tekocheng/kernel-builder/releases/tag/v1 done")
        self.assertEqual(nf.strip_emojis("Icon\u2600\uFE0E\uFE0F test"), "Icon test")


if __name__ == "__main__":
    unittest.main()
