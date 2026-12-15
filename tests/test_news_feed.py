"""Unit & integration tests for the automated Telegram News Feed."""

from __future__ import annotations

import copy
import datetime as dt
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
import urllib.error
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

import news_feed as nf  # noqa: E402
import prune_releases as pr  # noqa: E402
import telegram_channel_manager as tcm  # noqa: E402
import validate as validate_mod  # noqa: E402
import weekly_digest as wd  # noqa: E402

NODE = shutil.which("node")
EMOJI_RE = re.compile(r"[\U0001F000-\U0001FAFF\u2139\u2300-\u23FF\u2600-\u27BF\u2B00-\u2BFF\uFE0F]")

SAMPLE_PHORONIX_RSS = b"""<?xml version="1.0"?>
<rss version="2.0" xmlns:dc="http://purl.org/dc/elements/1.1/" xmlns:media="http://search.yahoo.com/mrss/">
  <channel>
    <title>Phoronix</title>
    <link>https://www.phoronix.com/</link>
    <item>
      <title>Linux 7.4-rc7 To Fix An LLC Scheduling Performance Regression \xf0\x9f\x94\xa5</title>
      <link>https://www.phoronix.com/news/Linux-7.4-rc7-LLC</link>
      <guid>https://www.phoronix.com/news/Linux-7.4-rc7-LLC</guid>
      <description>Tomorrow&amp;#039;s Linux 7.4-rc7 kernel is set to fix a performance regression around Last Level Cache scheduling.</description>
      <pubDate>Fri, 12 Dec 2026 22:12:00 +0000</pubDate>
      <media:content url="https://www.phoronix.com/assets/categories/linuxkernel.jpg" medium="image" />
    </item>
    <item>
      <title>FreeBSD Funding For AI Security</title>
      <link>https://www.phoronix.com/news/FreeBSD-AI</link>
      <guid>https://www.phoronix.com/news/FreeBSD-AI</guid>
      <description>Unrelated BSD announcement with no matching keyword.</description>
      <pubDate>Fri, 12 Dec 2026 20:00:00 +0000</pubDate>
    </item>
  </channel>
</rss>
"""

SAMPLE_KERNEL_ORG_RSS = b"""<?xml version="1.0" encoding="utf-8"?>
<rss version="2.0"><channel><title>Latest Linux Kernel Versions</title>
  <item>
    <title>7.3.9: stable</title>
    <link>https://www.kernel.org/</link>
    <description>
      &lt;table&gt;
        &lt;tr&gt;&lt;th align="right"&gt;Version:&lt;/th&gt;&lt;td&gt;&lt;strong&gt;7.3.9&lt;/strong&gt; (stable)&lt;/td&gt;&lt;/tr&gt;
        &lt;tr&gt;&lt;th align="right"&gt;Released:&lt;/th&gt;&lt;td&gt;2026-12-14&lt;/td&gt;&lt;/tr&gt;
        &lt;tr&gt;&lt;th align="right"&gt;Source:&lt;/th&gt;&lt;td&gt;&lt;a href="https://cdn.kernel.org/pub/linux/kernel/v7.x/linux-7.3.9.tar.xz"&gt;linux-7.3.9.tar.xz&lt;/a&gt;&lt;/td&gt;&lt;/tr&gt;
        &lt;tr&gt;&lt;th align="right"&gt;ChangeLog:&lt;/th&gt;&lt;td&gt;&lt;a href="https://cdn.kernel.org/pub/linux/kernel/v7.x/ChangeLog-7.3.9"&gt;ChangeLog-7.3.9&lt;/a&gt;&lt;/td&gt;&lt;/tr&gt;
      &lt;/table&gt;
    </description>
    <pubDate>Mon, 14 Dec 2026 10:19:44 -0000</pubDate>
    <guid isPermaLink="false">kernel.org,stable,7.3.9,2026-12-14</guid>
  </item>
</channel></rss>
"""

SAMPLE_ATOM_XML = b"""<?xml version="1.0" encoding="utf-8"?>
<feed xmlns="http://www.w3.org/2005/Atom">
  <title>Kernel Updates</title>
  <entry>
    <id>tag:kernel,2026:arm64-sched</id>
    <title>arm64: scheduler improvements &amp; fixes</title>
    <link rel="alternate" href="https://example.org/arm64-sched" />
    <updated>2026-12-15T12:00:00Z</updated>
    <category term="ARM64" />
    <summary>Scheduler tweaks improve ARM64 big.LITTLE efficiency.</summary>
  </entry>
</feed>
"""


class TestNewsFeedHelpers(unittest.TestCase):
    def test_resolve_telegram_targets_isolation_and_fallback(self) -> None:
        # Separate news channel must NOT inherit public build channel topic ID.
        self.assertEqual(
            nf.resolve_telegram_targets(
                news_chat_id="@news_chan, -100999:77, @news_chan",
                news_topic_id="",
                fallback_chat_id="-100111",
                fallback_topic_id="42",
            ),
            [("@news_chan", ""), ("-100999", "77")],
        )
        # Explicit TELEGRAM_NEWS_TOPIC_ID applies only to TELEGRAM_NEWS_CHAT_ID.
        self.assertEqual(
            nf.resolve_telegram_targets(
                news_chat_id="-100888",
                news_topic_id="55",
                fallback_chat_id="-100111",
                fallback_topic_id="42",
            ),
            [("-100888", "55")],
        )
        # Fallback inherits build channel topic when TELEGRAM_NEWS_CHAT_ID is empty.
        self.assertEqual(
            nf.resolve_telegram_targets(
                news_chat_id="",
                news_topic_id="55",
                fallback_chat_id="-100111",
                fallback_topic_id="42",
            ),
            [("-100111", "42")],
        )

    def test_sanitize_public_text_strips_emojis_and_self_repo_urls(self) -> None:
        raw = "Hot \U0001f525 update see https://github.com/tekocheng/kernel-builder/releases/tag/r1 and https://github.com/tiann/KernelSU/releases/tag/v3.3.2"
        cleaned = nf.sanitize_public_text(raw, self_repo="tekocheng/kernel-builder")
        self.assertNotRegex(cleaned, EMOJI_RE)
        self.assertNotIn("tekocheng/kernel-builder", cleaned)
        self.assertIn("https://github.com/tiann/KernelSU/releases/tag/v3.3.2", cleaned)

    def test_state_marker_roundtrip_and_comment_dash_escaping(self) -> None:
        state = {
            "v": 1,
            "updated_at": "2026-12-16T00:00:00Z",
            "feeds": {
                "llvm": {
                    "seen_ids": ["rel:llvmorg-23.1.8"],
                    "last_id": "rel:llvmorg-23.1.8",
                    "last_title": "foo -- bar",
                    "last_posted_at": "2026-12-15T12:20:00Z",
                    "last_checked_at": "2026-12-16T00:00:00Z",
                    "last_error": "",
                }
            },
        }
        body = nf.render_state_body(state)
        self.assertNotIn("foo -- bar", body)
        self.assertIn("<!-- telegram-news-state:", body)
        parsed = nf.parse_state_body(body)
        self.assertEqual(parsed["feeds"]["llvm"]["last_title"], "foo -- bar")
        self.assertEqual(parsed["feeds"]["llvm"]["seen_ids"], ["rel:llvmorg-23.1.8"])


class TestNewsFeedFetchAndFormat(unittest.TestCase):
    def test_github_release_llvm_and_kernelsu_formatting(self) -> None:
        llvm_feed = {
            "id": "llvm",
            "type": "github_release",
            "repo": "llvm/llvm-project",
            "title": "LLVM Update",
            "enabled": True,
            "hashtags": ["#LLVM"],
            "tag_display_strip_prefix": "llvmorg-",
            "tag_display_prefix": "LLVM ",
            "tag_exclude_regex": "(?i)(-rc|-init|alpha|beta)",
            "assets_inline_max": 5,
            "extra_links": [
                {"label": "Slim LLVM toolchains", "text": "Here", "url": "https://mirrors.edge.kernel.org/pub/tools/llvm/files/"}
            ],
        }
        ksu_feed = {
            "id": "kernelsu",
            "type": "github_release",
            "repo": "tiann/KernelSU",
            "title": "KernelSU Update",
            "enabled": True,
            "hashtags": ["#KernelSU"],
            "highlight_apk": True,
            "assets_inline_max": 5,
        }
        suki_feed = {
            "id": "sukisu-nova",
            "type": "github_release",
            "repo": "SukiSU-Nova/SukiSU-Nova",
            "title": "SukiSU Nova Update",
            "enabled": True,
            "hashtags": ["#SukiSU", "#KernelSU"],
            "highlight_apk": True,
            "apk_regex": r"(?i)(arm64-v8a|universal).*\.apk$",
            "assets_inline_max": 5,
        }

        def mock_get(url: str, headers: dict[str, str] | None = None) -> bytes:
            if "llvm/llvm-project" in url:
                return json.dumps(
                    [
                        {"tag_name": "llvmorg-24.0.0-rc1", "draft": False, "prerelease": True, "published_at": "2026-12-16T00:00:00Z", "assets": []},
                        {"tag_name": "llvmorg-23.1.9-init", "draft": False, "prerelease": False, "published_at": "2026-12-15T18:00:00Z", "assets": []},
                        {
                            "tag_name": "llvmorg-23.1.8",
                            "draft": False,
                            "prerelease": False,
                            "published_at": "2026-12-15T12:17:35Z",
                            "html_url": "https://github.com/llvm/llvm-project/releases/tag/llvmorg-23.1.8",
                            "assets": [{"name": f"asset-{i}.tar.xz", "size": 1024} for i in range(8)],
                        },
                    ]
                ).encode("utf-8")
            if "tiann/KernelSU" in url:
                return json.dumps(
                    [
                        {"tag_name": "draft-rel", "draft": True, "prerelease": False, "assets": []},
                        {
                            "tag_name": "v3.3.2",
                            "draft": False,
                            "prerelease": False,
                            "published_at": "2026-12-12T11:05:56Z",
                            "html_url": "https://github.com/tiann/KernelSU/releases/tag/v3.3.2",
                            "assets": [
                                *[
                                    {"name": f"boot-{i}.img.gz", "size": 1000, "browser_download_url": f"https://example.org/{i}"}
                                    for i in range(6)
                                ],
                                {
                                    "name": "KernelSU_v3.3.2_32767-release.apk",
                                    "size": int(14.2 * 1024 * 1024),
                                    "browser_download_url": "https://github.com/tiann/KernelSU/releases/download/v3.3.2/KernelSU_v3.3.2_32767-release.apk",
                                },
                            ],
                        },
                    ]
                ).encode("utf-8")
            if "SukiSU-Nova" in url:
                return json.dumps(
                    [
                        {
                            "tag_name": "v3.0.0",
                            "draft": False,
                            "prerelease": False,
                            "published_at": "2026-11-15T17:07:46Z",
                            "html_url": "https://github.com/SukiSU-Nova/SukiSU-Nova/releases/tag/v3.0.0",
                            "assets": [
                                {"name": "SukiSU_arm64-v8a.apk", "size": 10 * 1024 * 1024, "browser_download_url": "https://example.org/arm64.apk"},
                                {"name": "SukiSU_x86_64.apk", "size": 10 * 1024 * 1024, "browser_download_url": "https://example.org/x86.apk"},
                                {"name": "anykernel.zip", "size": 5 * 1024 * 1024, "browser_download_url": "https://example.org/ak3.zip"},
                            ],
                        }
                    ]
                ).encode("utf-8")
            raise AssertionError(f"Unexpected URL: {url}")

        llvm_posts = nf.fetch_github_release_posts(llvm_feed, getter=mock_get)
        self.assertEqual(len(llvm_posts), 1)
        lt = llvm_posts[0].text
        self.assertIn("<b>LLVM Update</b>\n2026-12-15\n#LLVM", lt)
        self.assertIn('<a href="https://github.com/llvm/llvm-project/releases/tag/llvmorg-23.1.8">LLVM 23.1.8</a>', lt)
        self.assertIn('There are too many, see <a href="https://github.com/llvm/llvm-project/releases/tag/llvmorg-23.1.8">here</a>', lt)
        self.assertIn('Slim LLVM toolchains:\n<a href="https://mirrors.edge.kernel.org/pub/tools/llvm/files/">Here</a>', lt)
        self.assertEqual(llvm_posts[0].link_preview_options["url"], "https://github.com/llvm/llvm-project/releases/tag/llvmorg-23.1.8")

        ksu_posts = nf.fetch_github_release_posts(ksu_feed, getter=mock_get)
        self.assertEqual(len(ksu_posts), 1)
        kt = ksu_posts[0].text
        self.assertIn("<b>KernelSU Update</b>\n2026-12-12\n#KernelSU", kt)
        self.assertIn("Download apk:\n<a href=\"https://github.com/tiann/KernelSU/releases/download/v3.3.2/KernelSU_v3.3.2_32767-release.apk\">KernelSU_v3.3.2_32767-release.apk</a> (14.2 MB)", kt)

        suki_posts = nf.fetch_github_release_posts(suki_feed, getter=mock_get)
        self.assertEqual(len(suki_posts), 1)
        self.assertIn("SukiSU_arm64-v8a.apk", suki_posts[0].text)
        self.assertNotIn("SukiSU_x86_64.apk", suki_posts[0].text)
        self.assertIn('<a href="https://example.org/ak3.zip">anykernel.zip</a> (5.0 MB)', suki_posts[0].text)

    def test_rss_phoronix_kernel_org_atom_and_photo_fallback(self) -> None:
        ph_feed = {
            "id": "phoronix-linux",
            "type": "rss",
            "url": "https://www.phoronix.com/rss.php",
            "title": "Phoronix",
            "subtitle": "Linux Kernel",
            "enabled": True,
            "hashtags": ["#Phoronix", "#LinuxKernel"],
            "include_keywords": ["kernel", "linux "],
        }
        korg_feed = {
            "id": "kernel-org",
            "type": "rss",
            "url": "https://www.kernel.org/feeds/kdist.xml",
            "title": "Linux Kernel Update",
            "format_style": "kernel_org",
            "enabled": True,
            "hashtags": ["#KernelOrg", "#LinuxKernel"],
            "include_keywords": ["stable"],
        }
        atom_feed = {
            "id": "atom-feed",
            "type": "rss",
            "url": "https://example.org/atom.xml",
            "title": "Atom",
            "enabled": True,
            "hashtags": ["#Linux"],
        }

        ph_posts = nf.fetch_rss_posts(ph_feed, raw_getter=lambda u, headers=None: SAMPLE_PHORONIX_RSS)
        self.assertEqual(len(ph_posts), 1)
        self.assertNotRegex(ph_posts[0].text, EMOJI_RE)
        self.assertIn("Tomorrow's Linux 7.4-rc7 kernel", ph_posts[0].text)
        self.assertIn("12 December 2026 - <i>Linux Kernel</i>", ph_posts[0].text)
        self.assertEqual(ph_posts[0].photo_url, "https://www.phoronix.com/assets/categories/linuxkernel.jpg")
        self.assertTrue(ph_posts[0].link_preview_options.get("show_above_text"))

        # Verify sendPhoto fails over to sendMessage cleanly.
        sent_methods: list[str] = []

        def fake_tg_post(url: str, payload: dict[str, Any]) -> dict[str, Any]:
            method = url.rsplit("/", 1)[-1]
            sent_methods.append(method)
            if method == "sendPhoto":
                raise RuntimeError("Telegram sendPhoto rejected URL")
            return {"ok": True, "result": {"message_id": 10}}

        delivered = nf.send_news_post("123:TOK", [("@news", "")], ph_posts[0], poster=fake_tg_post, post_delay=0)
        self.assertEqual(delivered, 1)
        self.assertEqual(sent_methods, ["sendPhoto", "sendMessage"])

        korg_posts = nf.fetch_rss_posts(korg_feed, raw_getter=lambda u, headers=None: SAMPLE_KERNEL_ORG_RSS)
        self.assertEqual(len(korg_posts), 1)
        self.assertIn("Release:\n7.3.9 (stable)", korg_posts[0].text)
        self.assertIn("linux-7.3.9.tar.xz", korg_posts[0].text)
        self.assertIn("ChangeLog-7.3.9", korg_posts[0].text)
        self.assertTrue(korg_posts[0].link_preview_options.get("is_disabled"))

        atom_posts = nf.fetch_rss_posts(atom_feed, raw_getter=lambda u, headers=None: SAMPLE_ATOM_XML)
        self.assertEqual(len(atom_posts), 1)
        self.assertIn("ARM64", atom_posts[0].text)

    def test_github_actions_pzqqt_ci_and_lazy_artifacts(self) -> None:
        ci_feed = {
            "id": "pzqqt-marble-ci",
            "type": "github_actions",
            "repo": "Pzqqt/android_kernel_xiaomi_marble",
            "title": "Bouquet / Melt CI",
            "enabled": True,
            "hashtags": ["#BouquetKernel"],
            "branch_hashtags": {"melt": ["#MeltKernel"]},
            "conclusions": ["success"],
            "workflows": [".github/workflows/build.yml"],
        }
        artifact_calls: list[int] = []

        def mock_get(url: str, headers: dict[str, str] | None = None) -> bytes:
            if "/actions/runs?" in url:
                return json.dumps(
                    {
                        "workflow_runs": [
                            {
                                "id": 102,
                                "conclusion": "success",
                                "head_branch": "melt",
                                "path": ".github/workflows/build.yml",
                                "created_at": "2026-12-12T10:00:00Z",
                                "run_started_at": "2026-12-12T10:00:00Z",
                                "updated_at": "2026-12-12T10:31:04Z",
                                "html_url": "https://github.com/Pzqqt/android_kernel_xiaomi_marble/actions/runs/102",
                                "head_commit": {"message": "Merge upstream updates\n\nDetails ignored"},
                            },
                            {
                                "id": 101,
                                "conclusion": "success",
                                "head_branch": "bouquet_ci",
                                "path": ".github/workflows/build.yml",
                                "created_at": "2026-12-11T10:00:00Z",
                                "run_started_at": "2026-12-11T10:00:00Z",
                                "updated_at": "2026-12-11T10:20:00Z",
                                "html_url": "https://github.com/Pzqqt/android_kernel_xiaomi_marble/actions/runs/101",
                                "head_commit": {"message": "Already seen run"},
                            },
                        ]
                    }
                ).encode("utf-8")
            m = re.search(r"/actions/runs/(\d+)/artifacts", url)
            if m:
                rid = int(m.group(1))
                artifact_calls.append(rid)
                return json.dumps(
                    {
                        "artifacts": [
                            {"name": "Melt-Kernel-ci-20261212.zip", "size_in_bytes": int(27.6 * 1024 * 1024), "expired": False}
                        ]
                    }
                ).encode("utf-8")
            raise AssertionError(f"Unexpected URL: {url}")

        posts = nf.fetch_github_actions_posts(ci_feed, {"run:101"}, getter=mock_get)
        self.assertEqual(len(posts), 2)
        # Artifacts should ONLY have been queried for unseen run 102, not already-seen run 101!
        self.assertEqual(artifact_calls, [102])
        txt = posts[0].text
        self.assertIn("New GitHub Actions job of android_kernel_xiaomi_marble is complete", txt)
        self.assertIn("#MeltKernel", txt)
        self.assertIn("<b>Cost time:</b> 31m 4s", txt)
        self.assertIn("Melt-Kernel-ci-20261212.zip (27.6 MB)", txt)


class TestNewsFeedOrchestrationAndSafety(unittest.TestCase):
    def _make_config(self, tmp: Path) -> Path:
        cfg_path = tmp / "news-feeds.json"
        cfg_path.write_text(
            json.dumps(
                {
                    "defaults": {"max_posts_per_run": 2},
                    "feeds": [
                        {"id": "llvm", "type": "github_release", "repo": "llvm/llvm-project", "title": "LLVM Update", "enabled": True, "hashtags": ["#LLVM"]},
                        {"id": "broken", "type": "rss", "url": "https://broken.invalid/rss", "title": "Broken", "enabled": True, "hashtags": ["#RSS"]},
                    ],
                }
            ),
            encoding="utf-8",
        )
        return cfg_path

    def test_cold_start_steady_state_force_dry_run_and_fault_isolation(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            cfg_path = self._make_config(tmp)
            state_path = tmp / "state.json"
            store = nf.FileStateStore(state_path)

            releases = [
                {"tag_name": "v2", "draft": False, "prerelease": False, "published_at": "2026-12-16T00:00:00Z", "html_url": "https://github.com/llvm/llvm-project/releases/tag/v2", "assets": []},
                {"tag_name": "v1", "draft": False, "prerelease": False, "published_at": "2026-12-15T00:00:00Z", "html_url": "https://github.com/llvm/llvm-project/releases/tag/v1", "assets": []},
            ]
            posted_msgs: list[str] = []

            def api_get(url: str, headers: dict[str, str] | None = None) -> bytes:
                return json.dumps(releases).encode("utf-8")

            def fail_rss(url: str, headers: dict[str, str] | None = None) -> bytes:
                raise urllib.error.URLError("DNS error")

            def tg_post(url: str, payload: dict[str, Any]) -> dict[str, Any]:
                posted_msgs.append(payload.get("text") or payload.get("caption") or "")
                return {"ok": True, "result": {"message_id": len(posted_msgs)}}

            # 1. Cold start: seeds llvm (posts 0), isolates broken RSS error, records error in state.
            res1 = nf.run_news_feed(
                config_path=cfg_path,
                state_store=store,
                bot_token="123:TOK",
                targets=[("@news", "")],
                api_getter=api_get,
                raw_getter=fail_rss,
                tg_poster=tg_post,
                post_delay=0,
            )
            self.assertEqual(res1["seeded"], 1)
            self.assertEqual(res1["posted"], 0)
            self.assertEqual(res1["failed"], 1)
            self.assertEqual(posted_msgs, [])
            st1 = store.load()
            self.assertIn("rel:v2", st1["feeds"]["llvm"]["seen_ids"])
            self.assertIn("DNS error", st1["feeds"]["broken"]["last_error"])

            # 2. Steady state with two new releases -> posts v3 then v4 (oldest-to-newest).
            releases.insert(
                0,
                {"tag_name": "v3", "draft": False, "prerelease": False, "published_at": "2026-12-16T02:00:00Z", "html_url": "https://github.com/llvm/llvm-project/releases/tag/v3", "assets": []},
            )
            releases.insert(
                0,
                {"tag_name": "v4", "draft": False, "prerelease": False, "published_at": "2026-12-16T04:00:00Z", "html_url": "https://github.com/llvm/llvm-project/releases/tag/v4", "assets": []},
            )
            res2 = nf.run_news_feed(
                config_path=cfg_path,
                state_store=store,
                feed_filter="llvm",
                bot_token="123:TOK",
                targets=[("@news", "")],
                api_getter=api_get,
                tg_poster=tg_post,
                post_delay=0,
            )
            self.assertEqual(res2["posted"], 2)
            self.assertIn(">v3<", posted_msgs[0])
            self.assertIn(">v4<", posted_msgs[1])

            # 3. Dry run on force_post mutates neither Telegram nor state.
            before_raw = state_path.read_text(encoding="utf-8")
            res3 = nf.run_news_feed(
                config_path=cfg_path,
                state_store=store,
                feed_filter="llvm",
                dry_run=True,
                force_post=True,
                bot_token="",
                targets=[],
                api_getter=api_get,
                tg_poster=tg_post,
                post_delay=0,
            )
            self.assertEqual(res3["posted"], 1)
            self.assertEqual(len(posted_msgs), 2)
            self.assertEqual(state_path.read_text(encoding="utf-8"), before_raw)

            # 4. Live force_post sends newest v4 once.
            res4 = nf.run_news_feed(
                config_path=cfg_path,
                state_store=store,
                feed_filter="llvm",
                force_post=True,
                bot_token="123:TOK",
                targets=[("@news", "")],
                api_getter=api_get,
                tg_poster=tg_post,
                post_delay=0,
            )
            self.assertEqual(res4["posted"], 1)
            self.assertEqual(len(posted_msgs), 3)

            # 5. Unconfigured live run skips cleanly without failing.
            res5 = nf.run_news_feed(
                config_path=cfg_path,
                state_store=store,
                bot_token="",
                targets=[],
                api_getter=api_get,
            )
            self.assertTrue(res5["skipped_unconfigured"])

    def test_validate_news_feeds_and_internal_tag_protection(self) -> None:
        # Validate shipped config/news-feeds.json cleanly.
        validate_mod.validate_news_feeds(ROOT / "config" / "news-feeds.json")

        # Validate malformed config rejection.
        with tempfile.TemporaryDirectory() as td:
            bad = Path(td) / "bad.json"
            cfg = json.loads((ROOT / "config" / "news-feeds.json").read_text(encoding="utf-8"))
            cfg_bad_re = copy.deepcopy(cfg)
            cfg_bad_re["feeds"][0]["tag_exclude_regex"] = "[unclosed"
            bad.write_text(json.dumps(cfg_bad_re), encoding="utf-8")
            with self.assertRaisesRegex(validate_mod.ValidationError, "tag_exclude_regex"):
                validate_mod.validate_news_feeds(bad)

            cfg_bad_type = copy.deepcopy(cfg)
            cfg_bad_type["feeds"][0]["type"] = "twitter"
            bad.write_text(json.dumps(cfg_bad_type), encoding="utf-8")
            with self.assertRaisesRegex(validate_mod.ValidationError, "unsupported type"):
                validate_mod.validate_news_feeds(bad)

        # Protect telegram-news-state everywhere.
        self.assertIn("telegram-news-state", pr.DEFAULT_PROTECTED_TAGS)
        self.assertIn("telegram-news-state", tcm.PROTECTED_INTERNAL_TAGS)
        p = subprocess.run(
            ["bash", str(ROOT / "scripts" / "promote_release.sh"), "telegram-news-state"],
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertNotEqual(p.returncode, 0)
        self.assertIn("telegram-news-state", p.stderr)

        digest_rows = wd.collect_weekly_releases(
            "o/r",
            since=dt.datetime(2026, 12, 10, tzinfo=dt.timezone.utc),
            releases_fetcher=lambda repo: [
                {"tag_name": "telegram-news-state", "draft": False, "published_at": "2026-12-16T00:00:00Z", "assets": []}
            ],
        )
        self.assertEqual(digest_rows, [])

        pub_action = (ROOT / ".github" / "actions" / "publish-release" / "action.yml").read_text(encoding="utf-8")
        self.assertIn("telegram-news-state", pub_action)
        app_js = (ROOT / "docs" / "app.js").read_text(encoding="utf-8")
        self.assertIn("telegram-news-state", app_js)


@unittest.skipUnless(NODE is not None, "node is required for Cloudflare bot worker tests")
class TestNewsFeedBotWorker(unittest.TestCase):
    def test_worker_news_commands_callbacks_and_menu(self) -> None:
        worker_url = (ROOT / "bot" / "worker.js").as_uri()
        feeds_json = (ROOT / "config" / "news-feeds.json").read_text(encoding="utf-8")
        feeds_b64 = json.dumps(feeds_json)

        js = f"""
        import {{
          default as worker,
          parseNewsCommand,
          parseNewsStateFromReleases,
          summarizeNewsState,
          isProtectedInternalTag,
          renderRootMenu,
          OPS_ACTIONS,
          HEALTH_WORKFLOW_NAMES,
        }} from {json.dumps(worker_url)};

        const parsed = {{
          view: parseNewsCommand(''),
          feed: parseNewsCommand('llvm'),
          check: parseNewsCommand('check'),
          checkFeed: parseNewsCommand('check kernelsu'),
          dry: parseNewsCommand('dry'),
          dryFeed: parseNewsCommand('dry phoronix-linux'),
          seed: parseNewsCommand('seed'),
          force: parseNewsCommand('force bakasu'),
          forceMissing: parseNewsCommand('force'),
          bad: parseNewsCommand('oops --bad!'),
        }};

        const stateObj = {{
          v: 1,
          updated_at: '2026-12-16T05:00:00Z',
          feeds: {{
            llvm: {{
              seen_ids: ['rel:llvmorg-23.1.8'],
              last_id: 'rel:llvmorg-23.1.8',
              last_title: 'LLVM <Script> & Co',
              last_posted_at: '2026-12-15T13:00:00Z',
              last_checked_at: '2026-12-16T05:00:00Z',
              last_error: '',
            }},
          }},
        }};
        const stateBody = 'Internal\\n\\n<!-- telegram-news-state:' + JSON.stringify(stateObj) + ' -->\\n';
        const parsedState = parseNewsStateFromReleases([
          {{ tag_name: 'telegram-news-state', draft: true, body: stateBody }},
        ]);
        const cfgObj = JSON.parse({feeds_b64});
        const overview = summarizeNewsState(parsedState, cfgObj.feeds, 'tekocheng/kernel-builder');
        const detail = summarizeNewsState(parsedState, cfgObj.feeds, 'tekocheng/kernel-builder', 'llvm');

        const calls = [];
        const cfgContentB64 = Buffer.from({feeds_b64}, 'utf8').toString('base64');
        globalThis.fetch = async (url, init) => {{
          const u = String(url);
          const body = init && init.body ? JSON.parse(init.body) : null;
          calls.push({{ url: u, method: (init && init.method) || 'GET', body }});
          if (u.includes('/releases?per_page=100')) {{
            return new Response(JSON.stringify([{{ tag_name: 'telegram-news-state', draft: true, body: stateBody }}]), {{ status: 200 }});
          }}
          if (u.includes('/contents/config/news-feeds.json')) {{
            return new Response(JSON.stringify({{ content: cfgContentB64 }}), {{ status: 200 }});
          }}
          if (u.includes('/dispatches')) {{
            return new Response(null, {{ status: 204 }});
          }}
          return new Response(JSON.stringify({{ ok: true, result: {{}} }}), {{ status: 200 }});
        }};

        const env = {{
          TELEGRAM_BOT_TOKEN: '123:TOK',
          TELEGRAM_WEBHOOK_SECRET: 'sec_news',
          ALLOWED_USER_IDS: '777',
          GH_TOKEN: 'ghp_test',
          GH_REPO: 'tekocheng/kernel-builder',
        }};

        async function sendUpdate(payload) {{
          return worker.fetch(new Request('https://w.example/', {{
            method: 'POST',
            headers: {{ 'X-Telegram-Bot-Api-Secret-Token': 'sec_news', 'Content-Type': 'application/json' }},
            body: JSON.stringify(payload),
          }}), env);
        }}

        await sendUpdate({{ message: {{ chat: {{ id: 777 }}, from: {{ id: 777 }}, text: '/help' }} }});
        await sendUpdate({{ message: {{ chat: {{ id: 777 }}, from: {{ id: 777 }}, text: '/news' }} }});
        await sendUpdate({{ message: {{ chat: {{ id: 777 }}, from: {{ id: 777 }}, text: '/news force kernelsu' }} }});
        await sendUpdate({{ callback_query: {{ id: 'c1', from: {{ id: 777 }}, data: 'news:feed:llvm', message: {{ chat: {{ id: 777 }}, message_id: 10 }} }} }});
        await sendUpdate({{ callback_query: {{ id: 'c2', from: {{ id: 777 }}, data: 'news:dry:llvm', message: {{ chat: {{ id: 777 }}, message_id: 10 }} }} }});

        const maxCbLen = Math.max(
          ...overview.reply_markup.inline_keyboard.flat().map((b) => (b.callback_data || '').length),
          ...detail.reply_markup.inline_keyboard.flat().map((b) => (b.callback_data || '').length)
        );
        const helpCall = calls.find((c) => c.url.includes('/sendMessage') && c.body && String(c.body.text || '').includes('/news'));

        console.log(JSON.stringify({{
          parsed,
          overview,
          detail,
          maxCbLen,
          protectedTag: isProtectedInternalTag('telegram-news-state'),
          rootHasNews: renderRootMenu().reply_markup.inline_keyboard.flat().some((b) => b.callback_data === 'news:view'),
          opsHasNews: OPS_ACTIONS.some((o) => o.id === 'news-check') && OPS_ACTIONS.some((o) => o.id === 'news-dry'),
          healthHasNews: HEALTH_WORKFLOW_NAMES.includes('Telegram News Feed'),
          helpHasNews: Boolean(helpCall),
          calls,
        }}));
        """
        proc = subprocess.run([NODE, "--input-type=module", "-e", js], capture_output=True, text=True, check=True)
        out = json.loads(proc.stdout)

        self.assertTrue(out["protectedTag"])
        self.assertTrue(out["rootHasNews"])
        self.assertTrue(out["opsHasNews"])
        self.assertTrue(out["healthHasNews"])
        self.assertTrue(out["helpHasNews"])
        self.assertLessEqual(out["maxCbLen"], 64)

        self.assertEqual(out["parsed"]["view"], {"mode": "view", "feedId": ""})
        self.assertEqual(out["parsed"]["feed"], {"mode": "view", "feedId": "llvm"})
        self.assertEqual(out["parsed"]["checkFeed"]["inputs"], {"feed_id": "kernelsu", "dry_run": "false", "force_post": "false", "seed_only": "false"})
        self.assertEqual(out["parsed"]["dryFeed"]["inputs"]["dry_run"], "true")
        self.assertEqual(out["parsed"]["seed"]["inputs"]["seed_only"], "true")
        self.assertEqual(out["parsed"]["force"]["inputs"]["force_post"], "true")
        self.assertIn("error", out["parsed"]["forceMissing"])
        self.assertIn("error", out["parsed"]["bad"])

        self.assertIn("Telegram News Feed", out["overview"]["text"])
        self.assertIn("rel:llvmorg-23.1.8", out["detail"]["text"])
        self.assertIn("LLVM &lt;Script&gt; &amp; Co", out["detail"]["text"])

        dispatches = [c for c in out["calls"] if "/dispatches" in c["url"]]
        self.assertEqual(len(dispatches), 2)
        self.assertEqual(dispatches[0]["body"]["inputs"]["feed_id"], "kernelsu")
        self.assertEqual(dispatches[0]["body"]["inputs"]["force_post"], "true")
        self.assertEqual(dispatches[1]["body"]["inputs"]["feed_id"], "llvm")
        self.assertEqual(dispatches[1]["body"]["inputs"]["dry_run"], "true")

        edits = [c for c in out["calls"] if "/editMessageText" in c["url"]]
        self.assertEqual(len(edits), 1)
        self.assertIn("llvm/llvm-project", edits[0]["body"]["text"])


if __name__ == "__main__":
    unittest.main()
