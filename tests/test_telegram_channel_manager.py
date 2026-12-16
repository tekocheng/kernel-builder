"""Unit & integration tests for Telegram Channel Manager (core engine, promote flow, workflow, and bot)."""

from __future__ import annotations

import hashlib
import http.server
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

import prune_releases  # noqa: E402
import telegram_channel_manager as tcm  # noqa: E402
import validate as validate_mod  # noqa: E402

NODE = shutil.which("node")
EMOJI_RE = re.compile(r"[\U0001F000-\U0001FAFF\u2139\u2300-\u23FF\u2600-\u27BF\u2B00-\u2BFF\uFE0F]")


class _MockTelegramServer:
    """In-process fake Telegram Bot API server for deterministic testing."""

    def __init__(self) -> None:
        self.calls: list[dict[str, Any]] = []
        self.next_mid = 500
        self.fail_edit_missing_once = False
        self.return_not_modified = False
        server = self

        class Handler(http.server.BaseHTTPRequestHandler):
            def log_message(self, format: str, *args: Any) -> None:
                return

            def do_POST(self) -> None:
                length = int(self.headers.get("Content-Length", "0"))
                raw = self.rfile.read(length).decode("utf-8", errors="replace")
                payload = json.loads(raw) if raw.strip() else {}
                method = self.path.rsplit("/", 1)[-1]
                server.calls.append({"method": method, "payload": payload})

                if method == "editMessageText" and server.fail_edit_missing_once:
                    server.fail_edit_missing_once = False
                    body = json.dumps(
                        {"ok": False, "error_code": 400, "description": "Bad Request: message to edit not found"}
                    ).encode("utf-8")
                    self.send_response(400)
                    self.send_header("Content-Type", "application/json")
                    self.end_headers()
                    self.wfile.write(body)
                    return

                if method in {"editMessageCaption", "editMessageText"} and server.return_not_modified:
                    body = json.dumps(
                        {"ok": False, "error_code": 400, "description": "Bad Request: message is not modified"}
                    ).encode("utf-8")
                    self.send_response(400)
                    self.send_header("Content-Type", "application/json")
                    self.end_headers()
                    self.wfile.write(body)
                    return

                result: dict[str, Any] = {}
                if method == "sendMessage":
                    server.next_mid += 1
                    result = {
                        "message_id": server.next_mid,
                        "chat": {"id": -1001234567890, "username": "cloudpeople_builds"},
                    }
                elif method in {"editMessageText", "editMessageCaption"}:
                    result = {"message_id": payload.get("message_id", 1)}
                else:
                    result = {"ok": True}

                body = json.dumps({"ok": True, "result": result}).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(body)

        self._httpd = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.base_url = f"http://127.0.0.1:{self._httpd.server_port}"
        self._thread = threading.Thread(target=self._httpd.serve_forever, daemon=True)
        self._thread.start()

    def close(self) -> None:
        self._httpd.shutdown()
        self._httpd.server_close()


class TelegramChannelManagerTests(unittest.TestCase):
    def test_message_links_and_public_sanitization(self) -> None:
        self.assertEqual(
            tcm.build_message_link("-1001234567890", 42, chat_username="@mychannel"),
            "https://t.me/mychannel/42",
        )
        self.assertEqual(
            tcm.build_message_link("-1001234567890", 42, chat_username="mychannel", topic_id="9"),
            "https://t.me/mychannel/9/42",
        )
        self.assertEqual(
            tcm.build_message_link("-1001234567890", 42),
            "https://t.me/c/1234567890/42",
        )
        self.assertEqual(
            tcm.build_message_link("-1001234567890", 42, topic_id="15"),
            "https://t.me/c/1234567890/15/42",
        )
        self.assertEqual(tcm.build_message_link("invalid", 42), "")

        sanitized = tcm.sanitize_public_text("Hotfix 🚀 see https://github.com/tekocheng/kernel-builder/releases/1 ok")
        self.assertIn("https://github.com/tekocheng/kernel-builder/releases/1", sanitized)
        self.assertIsNone(EMOJI_RE.search(sanitized))
        self.assertIn("Hotfix", sanitized)

    def test_state_and_promote_meta_roundtrip(self) -> None:
        state = tcm.make_empty_state()
        state["targets"]["-100123456"] = {
            "chat_id": "-100123456",
            "topic_id": "",
            "chat_username": "testchan",
            "index_message_id": 77,
            "slots": {},
        }
        rendered = tcm.render_state_body(state)
        parsed = tcm.parse_state_body(rendered)
        self.assertEqual(parsed["targets"]["-100123456"]["index_message_id"], 77)

        body = "## Release\n\nSome notes."
        posts = [{"chat_id": "-100123456", "message_id": 88, "kind": "document", "file": "a.zip"}]
        marked = tcm.upsert_promote_meta_marker(body, posts)
        self.assertEqual(tcm.extract_promote_meta_marker(marked), posts)
        # Re-upserting replaces old marker without duplicating
        marked2 = tcm.upsert_promote_meta_marker(marked, posts)
        self.assertEqual(marked2.count("telegram-promote-meta:"), 1)

        # Titles/notes containing '--' or '-->' must be escaped inside HTML comments so markers never break.
        state["targets"]["-100123456"]["slots"]["marble:aospa:ksu"] = {
            "tag": "marble-aospa-r99",
            "title": "AOSPA -- hotfix --> test",
            "message_id": 501,
        }
        rendered_dash = tcm.render_state_body(state)
        state_marker_line = [ln for ln in rendered_dash.splitlines() if "telegram-channel-state:" in ln][0]
        inner_state_json = state_marker_line.split("telegram-channel-state:", 1)[1].rsplit(" -->", 1)[0]
        self.assertNotIn("--", inner_state_json)
        self.assertEqual(
            tcm.parse_state_body(rendered_dash)["targets"]["-100123456"]["slots"]["marble:aospa:ksu"]["title"],
            "AOSPA -- hotfix --> test",
        )

        dash_posts = [{"chat_id": "-100123456", "message_id": 88, "kind": "document", "file": "a--b-->c.zip"}]
        marked_dash = tcm.upsert_promote_meta_marker(body, dash_posts)
        inner_meta_json = marked_dash.split("telegram-promote-meta:", 1)[1].rsplit(" -->", 1)[0]
        self.assertNotIn("--", inner_meta_json)
        self.assertEqual(tcm.extract_promote_meta_marker(marked_dash), dash_posts)

    def test_render_index_html_groups_variants_with_zero_emojis_and_zero_github_links(self) -> None:
        target = {
            "chat_id": "-100999888",
            "topic_id": "",
            "chat_username": "marble_kernels",
            "slots": {
                "marble:aospa-shadedark:kernelsu": {
                    "tag": "marble-aospa-r40",
                    "device": "marble",
                    "source": "aospa-shadedark",
                    "variant": "kernelsu",
                    "label": "KernelSU",
                    "message_id": 101,
                    "link": "https://t.me/marble_kernels/101",
                    "uname": "5.10.272-calcite-4512be1ce8",
                    "promoted_at": "2026-12-14T08:00:00Z",
                },
                "marble:aospa-shadedark:multi": {
                    "tag": "marble-aospa-multi-r41",
                    "device": "marble",
                    "source": "aospa-shadedark",
                    "variant": "multi",
                    "label": "Multi",
                    "message_id": 105,
                    "link": "https://t.me/marble_kernels/105",
                    "uname": "5.10.272-calcite-4512be1ce8",
                    "promoted_at": "2026-12-14T09:00:00Z",
                },
                "marble:aospa-lkm:kernelsu": {
                    "tag": "lkm-calcite-r12",
                    "device": "marble",
                    "source": "aospa-lkm",
                    "variant": "kernelsu",
                    "label": "KernelSU",
                    "message_id": 109,
                    "link": "https://t.me/marble_kernels/109",
                    "uname": "5.10.272-calcite-4512be1ce8",
                    "promoted_at": "2026-12-14T10:00:00Z",
                },
            },
        }
        html_out = tcm.render_index_html(target, title="Latest Releases Index", updated_at="2026-12-14T10:30:00Z")
        self.assertIsNone(EMOJI_RE.search(html_out))
        self.assertNotIn("github.com", html_out)
        self.assertIn("<b>Latest Releases Index</b>", html_out)
        self.assertIn("<b>marble / AOSPA</b>", html_out)
        self.assertIn("<b>marble / AOSPA LKM</b>", html_out)
        self.assertIn('<a href="https://t.me/marble_kernels/105">Multi</a>', html_out)
        # Multi must appear before KernelSU within AOSPA group
        self.assertLess(html_out.index("Multi"), html_out.index("https://t.me/marble_kernels/101"))
        self.assertIn("Updated: 2026-12-14 10:30:00 UTC", html_out)

    def test_record_promote_creates_pins_edits_recovers_and_removes_index_slots(self) -> None:
        mock_tg = _MockTelegramServer()
        try:
            with tempfile.TemporaryDirectory() as td:
                tmp = Path(td)
                state_file = tmp / "state.json"
                rel_file = tmp / "rel.json"
                rel_file.write_text(
                    json.dumps(
                        {
                            "id": 42,
                            "tagName": "marble-aospa-multi-r41",
                            "name": "marble-AOSPA-multi",
                            "isDraft": False,
                            "isPrerelease": False,
                            "body": (
                                "| Kernel `uname` | `5.10.272-calcite-4512be1ce8` |\n"
                                "| Manager | `KernelSU-Next` (`v3.1.0` · `6f53fa66` · ver `33764`) · APK: [KernelSU-Next](https://t.me/ksunext/1)<br>`SukiSU Nova` (`v4.1.0` · `1439545f` · ver `35192`) · APK: [SukiSU Nova](https://t.me/sukisu/2) |\n"
                                "| SUSFS | `gki-android12-5.10` (`v2.4.0` · `cfa08c38`) |\n"
                            ),
                            "assets": [{"name": "marble-aospa-shadedark-multi-20261214.zip"}],
                        }
                    ),
                    encoding="utf-8",
                )
                store = tcm.LocalFileStateStore(state_file, release_json_path=rel_file)

                # 1. First promote creates index message and pins it once
                res1 = tcm.handle_record_promote(
                    store,
                    tag="marble-aospa-multi-r41",
                    posts=[
                        {
                            "chat_id": "-1001234567890",
                            "chat_username": "cloudpeople_builds",
                            "message_id": 201,
                            "kind": "document",
                            "file": "marble-aospa-shadedark-multi-20261214.zip",
                            "sha256": "a" * 64,
                            "device": "marble",
                            "source": "aospa-shadedark",
                            "variant": "multi",
                            "title": "marble-AOSPA-multi",
                            "uname": "5.10.272-calcite-4512be1ce8",
                        }
                    ],
                    pin_mode="index",
                    token="123:TOK",
                    api_base=mock_tg.base_url,
                )
                self.assertEqual(res1["recorded_posts"], 1)
                self.assertEqual(res1["index_results"][0]["action"], "created")
                first_index_mid = res1["index_results"][0]["index_message_id"]
                self.assertEqual(first_index_mid, 501)
                # Confirm pinChatMessage was called for the index message, and fallback marker embedded on release
                methods = [c["method"] for c in mock_tg.calls]
                self.assertEqual(methods, ["sendMessage", "pinChatMessage"])
                updated_rel = json.loads(rel_file.read_text(encoding="utf-8"))
                self.assertIn("telegram-promote-meta:", updated_rel["body"])

                # 2. Second promote edits existing index in-place WITHOUT another pin
                mock_tg.calls.clear()
                res2 = tcm.handle_record_promote(
                    store,
                    tag="marble-aospa-ksu-r42",
                    posts=[
                        {
                            "chat_id": "-1001234567890",
                            "chat_username": "cloudpeople_builds",
                            "message_id": 202,
                            "kind": "document",
                            "file": "marble-aospa-shadedark-kernelsu-20261214.zip",
                            "sha256": "b" * 64,
                            "device": "marble",
                            "source": "aospa-shadedark",
                            "variant": "kernelsu",
                            "title": "marble-AOSPA-kernelsu",
                            "uname": "5.10.272-calcite-4512be1ce8",
                        }
                    ],
                    pin_mode="index",
                    token="123:TOK",
                    api_base=mock_tg.base_url,
                )
                self.assertEqual(res2["index_results"][0]["action"], "edited")
                self.assertEqual([c["method"] for c in mock_tg.calls], ["editMessageText"])
                self.assertIn("https://t.me/cloudpeople_builds/201", mock_tg.calls[0]["payload"]["text"])
                self.assertIn("https://t.me/cloudpeople_builds/202", mock_tg.calls[0]["payload"]["text"])

                # 3. Edit caption in-place with custom Note (and verify multi layout + sanitization)
                mock_tg.calls.clear()
                edit_res = tcm.handle_edit_caption(
                    store,
                    tag="marble-aospa-multi-r41",
                    note="Tested on AOSPA Calcite 🚀 https://github.com/leak/url",
                    token="123:TOK",
                    api_base=mock_tg.base_url,
                )
                self.assertEqual(edit_res["edited"][0]["status"], "updated")
                self.assertEqual(mock_tg.calls[0]["method"], "editMessageCaption")
                edited_cap = mock_tg.calls[0]["payload"]["caption"]
                self.assertIn("KernelSU-Next app: https://t.me/ksunext/1", edited_cap)
                self.assertIn("Note: Tested on AOSPA Calcite https://github.com/leak/url", edited_cap)
                self.assertIsNone(EMOJI_RE.search(edited_cap))

                # 4. Idempotent "message is not modified" does not error
                mock_tg.calls.clear()
                mock_tg.return_not_modified = True
                same_res = tcm.handle_edit_caption(
                    store,
                    tag="marble-aospa-multi-r41",
                    note="Tested on AOSPA Calcite",
                    token="123:TOK",
                    api_base=mock_tg.base_url,
                )
                self.assertEqual(same_res["edited"][0]["status"], "unchanged")
                mock_tg.return_not_modified = False

                # 5. Recovery when old index message was deleted manually in Telegram
                mock_tg.calls.clear()
                mock_tg.fail_edit_missing_once = True
                ref_res = tcm.handle_refresh_index(
                    store,
                    token="123:TOK",
                    api_base=mock_tg.base_url,
                )
                self.assertEqual(ref_res["results"][0]["action"], "created")
                self.assertEqual(ref_res["results"][0]["index_message_id"], 502)
                self.assertEqual([c["method"] for c in mock_tg.calls], ["editMessageText", "sendMessage", "pinChatMessage"])

                # 6. Remove slot updates live index without deleting channel ZIPs
                mock_tg.calls.clear()
                rm_res = tcm.handle_remove_slot(
                    store,
                    slot="marble-aospa-ksu-r42",
                    token="123:TOK",
                    api_base=mock_tg.base_url,
                )
                self.assertEqual(len(rm_res["removed"]), 1)
                self.assertEqual(mock_tg.calls[0]["method"], "editMessageText")
                self.assertNotIn("/202", mock_tg.calls[0]["payload"]["text"])
                self.assertIn("/201", mock_tg.calls[0]["payload"]["text"])
        finally:
            mock_tg.close()

    def test_pin_mode_latest_unpins_previous_slot_message(self) -> None:
        mock_tg = _MockTelegramServer()
        try:
            with tempfile.TemporaryDirectory() as td:
                store = tcm.LocalFileStateStore(Path(td) / "state.json")
                tcm.handle_record_promote(
                    store,
                    tag="marble-aospa-r40",
                    posts=[
                        {
                            "chat_id": "-1001234567890",
                            "message_id": 301,
                            "device": "marble",
                            "source": "aospa-shadedark",
                            "variant": "kernelsu",
                            "title": "marble-AOSPA-kernelsu",
                        }
                    ],
                    pin_mode="latest",
                    unpin_previous=True,
                    token="123:TOK",
                    api_base=mock_tg.base_url,
                )
                mock_tg.calls.clear()
                tcm.handle_record_promote(
                    store,
                    tag="marble-aospa-r41",
                    posts=[
                        {
                            "chat_id": "-1001234567890",
                            "message_id": 302,
                            "device": "marble",
                            "source": "aospa-shadedark",
                            "variant": "kernelsu",
                            "title": "marble-AOSPA-kernelsu",
                        }
                    ],
                    pin_mode="latest",
                    unpin_previous=True,
                    token="123:TOK",
                    api_base=mock_tg.base_url,
                )
                self.assertEqual([c["method"] for c in mock_tg.calls], ["unpinChatMessage", "pinChatMessage"])
                self.assertEqual(mock_tg.calls[0]["payload"]["message_id"], 301)
                self.assertEqual(mock_tg.calls[1]["payload"]["message_id"], 302)
        finally:
            mock_tg.close()

    def test_protected_internal_tag_is_guarded_everywhere(self) -> None:
        self.assertIn("telegram-channel-state", prune_releases.DEFAULT_PROTECTED_TAGS)
        p = subprocess.run(
            ["bash", str(ROOT / "scripts" / "promote_release.sh"), "telegram-channel-state"],
            capture_output=True,
            text=True,
        )
        self.assertNotEqual(p.returncode, 0)
        self.assertIn("telegram-channel-state", p.stderr)

    def test_promote_script_records_state_and_pins_index_when_state_file_configured(self) -> None:
        mock_tg = _MockTelegramServer()
        try:
            with tempfile.TemporaryDirectory() as td:
                tmp = Path(td)
                bin_dir = tmp / "bin"
                bin_dir.mkdir(parents=True, exist_ok=True)
                zip_bytes = b"PK\x03\x04promote-index-test"
                real_sha = hashlib.sha256(zip_bytes).hexdigest()
                (tmp / "payload.zip").write_bytes(zip_bytes)
                (tmp / "payload.zip.sha256").write_text(
                    f"{real_sha}  marble-aospa-shadedark-multi-20261214.zip\n", encoding="utf-8"
                )
                rel_json = {
                    "tagName": "marble-aospa-multi-r50",
                    "name": "marble-AOSPA-multi",
                    "isDraft": True,
                    "isPrerelease": False,
                    "body": "| Kernel `uname` | `5.10.272-calcite-4512be1ce8` |\n",
                    "assets": [
                        {"name": "marble-aospa-shadedark-multi-20261214.zip"},
                        {"name": "marble-aospa-shadedark-multi-20261214.zip.sha256"},
                    ],
                }
                (tmp / "rel.json").write_text(json.dumps(rel_json), encoding="utf-8")

                gh_stub = bin_dir / "gh"
                gh_stub.write_text(
                    "#!/usr/bin/env bash\n"
                    'if [[ "$1" == "release" && "$2" == "view" ]]; then\n'
                    f'  cat "{tmp}/rel.json"\n'
                    "  exit 0\n"
                    "fi\n"
                    'if [[ "$1" == "release" && "$2" == "download" ]]; then\n'
                    '  dir="" pat=""\n'
                    "  shift 3\n"
                    "  while [[ $# -gt 0 ]]; do\n"
                    '    case "$1" in --dir) dir="$2"; shift 2;; --pattern) pat="$2"; shift 2;; *) shift;; esac\n'
                    "  done\n"
                    '  if [[ "$pat" == *.sha256 ]]; then\n'
                    f'    cp "{tmp}/payload.zip.sha256" "$dir/$pat"\n'
                    "  else\n"
                    f'    cp "{tmp}/payload.zip" "$dir/$pat"\n'
                    "  fi\n"
                    "  exit 0\n"
                    "fi\n"
                    "exit 0\n",
                    encoding="utf-8",
                )
                gh_stub.chmod(gh_stub.stat().st_mode | stat.S_IXUSR)

                curl_stub = bin_dir / "curl"
                curl_stub.write_text(
                    "#!/usr/bin/env bash\n"
                    "out_file=''\n"
                    'prev=""\n'
                    'for a in "$@"; do\n'
                    '  if [[ "$prev" == "-o" ]]; then out_file="$a"; fi\n'
                    '  prev="$a"\n'
                    "done\n"
                    'cat >/dev/null || true\n'
                    'if [[ -n "$out_file" && "$out_file" != "/dev/null" ]]; then\n'
                    '  printf \'{"ok":true,"result":{"message_id":777,"chat":{"id":-1001234567890,"username":"cloudpeople_builds"}}}\\n\' > "$out_file"\n'
                    "fi\n"
                    "exit 0\n",
                    encoding="utf-8",
                )
                curl_stub.chmod(curl_stub.stat().st_mode | stat.S_IXUSR)

                state_file = tmp / "channel-state.json"
                env = dict(os.environ)
                env.update(
                    {
                        "PATH": f"{bin_dir}:{env.get('PATH', '')}",
                        "TMPDIR": str(tmp),
                        "RUNNER_TEMP": str(tmp),
                        "TELEGRAM_BOT_TOKEN": "123:TOK",
                        "TELEGRAM_CHAT_ID": "@cloudpeople_builds",
                        "TELEGRAM_PIN_MODE": "index",
                        "CHANNEL_STATE_FILE": str(state_file),
                        "TELEGRAM_API_BASE": mock_tg.base_url,
                        "SEND_PUBLIC": "true",
                    }
                )
                proc = subprocess.run(
                    ["bash", str(ROOT / "scripts" / "promote_release.sh"), "marble-aospa-multi-r50"],
                    capture_output=True,
                    text=True,
                    env=env,
                )
                self.assertEqual(proc.returncode, 0, proc.stderr)
                saved = json.loads(state_file.read_text(encoding="utf-8"))
                self.assertIn("marble-aospa-multi-r50", saved["posts_by_tag"])
                self.assertEqual(saved["posts_by_tag"]["marble-aospa-multi-r50"][0]["message_id"], 777)
                self.assertEqual([c["method"] for c in mock_tg.calls], ["sendMessage", "pinChatMessage"])
                self.assertIn("https://t.me/cloudpeople_builds/777", mock_tg.calls[0]["payload"]["text"])
        finally:
            mock_tg.close()

    def test_channel_manager_workflow_wiring_and_zero_emojis(self) -> None:
        wf_path = ROOT / ".github" / "workflows" / "channel-manager.yml"
        self.assertTrue(wf_path.is_file())
        wf_txt = wf_path.read_text(encoding="utf-8")
        self.assertIsNone(EMOJI_RE.search(wf_txt))
        self.assertIn("uses: ./.github/actions/fetch-core", wf_txt)
        self.assertIn("scripts/telegram_channel_manager.py", wf_txt)
        declared = set(validate_mod.section_inputs(wf_txt, "workflow_dispatch", "channel-manager.yml"))
        self.assertEqual(declared, {"action", "tag", "note", "clear_note", "slot", "announce_yank", "dry_run"})

    @unittest.skipUnless(NODE, "node is required to test bot/worker.js")
    def test_bot_channel_commands_and_callbacks(self) -> None:
        wf_txt = (ROOT / ".github" / "workflows" / "channel-manager.yml").read_text(encoding="utf-8")
        declared = set(validate_mod.section_inputs(wf_txt, "workflow_dispatch", "channel-manager.yml"))

        script = """
        import worker, * as w from './bot/worker.js';

        const parsed = {
          editNote: w.parseEditCaptionCommand('marble-aospa-r40 Hotfix WiFi driver'),
          editProseWords: w.parseEditCaptionCommand('marble-aospa-r40 Clear Dalvik cache and fix audio sync'),
          editSync: w.parseEditCaptionCommand('marble-aospa-r40 --sync'),
          editSyncBareDry: w.parseEditCaptionCommand('marble-aospa-r40 --sync dry'),
          editBareDryOnly: w.parseEditCaptionCommand('marble-aospa-r40 dry'),
          editClear: w.parseEditCaptionCommand('marble-aospa-r40 --clear --dry'),
          editGithubAllowed: w.parseEditCaptionCommand('marble-aospa-r40 see https://github.com/a/b'),
          editProtected: w.parseEditCaptionCommand('telegram-channel-state hello'),
          pinRefresh: w.parsePinIndexCommand(''),
          pinRepin: w.parsePinIndexCommand('repin dry'),
        };

        const sampleState = {
          v: 1,
          updated_at: '2026-12-14T10:00:00Z',
          targets: {
            '-1001234567890': {
              chat_id: '-1001234567890',
              chat_username: 'cloudpeople_builds',
              index_message_id: 501,
              slots: {
                'marble:aospa-shadedark:multi': {
                  tag: 'marble-aospa-multi-r41',
                  title: 'marble-AOSPA-multi',
                  message_id: 201,
                  link: 'https://t.me/cloudpeople_builds/201',
                  promoted_at: '2026-12-14T09:00:00Z',
                },
              },
            },
          },
          posts_by_tag: {
            'marble-aospa-multi-r41': [
              {
                chat_id: '-1001234567890',
                chat_username: 'cloudpeople_builds',
                message_id: 201,
                kind: 'document',
                file: 'marble-aospa-shadedark-multi-20261214.zip',
                slot_key: 'marble:aospa-shadedark:multi',
                link: 'https://t.me/cloudpeople_builds/201',
                custom_note: 'Verified boot',
              },
            ],
          },
        };

        const stateBody = 'Internal\\n\\n<!-- telegram-channel-state:' + JSON.stringify(sampleState) + ' -->\\n';
        const parsedState = w.parseChannelStateFromReleases([
          { tag_name: 'telegram-channel-state', draft: true, body: stateBody },
        ]);
        const chanView = w.summarizeChannelState(parsedState, 'tekocheng/kernel-builder');
        const tagView = w.summarizeChannelTag(parsedState, 'marble-aospa-multi-r41');

        const calls = [];
        globalThis.fetch = async (url, init) => {
          const u = String(url);
          calls.push({ url: u, method: (init && init.method) || 'GET', body: init && init.body ? JSON.parse(init.body) : null });
          if (u.includes('/releases?per_page=100')) {
            return new Response(JSON.stringify([{ tag_name: 'telegram-channel-state', draft: true, body: stateBody }]), { status: 200 });
          }
          if (u.includes('/dispatches')) {
            return new Response(null, { status: 204 });
          }
          return new Response(JSON.stringify({ ok: true, result: {} }), { status: 200 });
        };

        const env = {
          TELEGRAM_BOT_TOKEN: '123:TOK',
          TELEGRAM_WEBHOOK_SECRET: 'sec_chan',
          ALLOWED_USER_IDS: '777',
          GH_TOKEN: 'ghp_test',
          GH_REPO: 'tekocheng/kernel-builder',
        };

        async function sendUpdate(payload) {
          return worker.fetch(new Request('https://w.example/', {
            method: 'POST',
            headers: { 'X-Telegram-Bot-Api-Secret-Token': 'sec_chan', 'Content-Type': 'application/json' },
            body: JSON.stringify(payload),
          }), env);
        }

        await sendUpdate({ message: { chat: { id: 777 }, from: { id: 777 }, text: '/channel' } });
        await sendUpdate({ message: { chat: { id: 777 }, from: { id: 777 }, text: '/editcaption marble-aospa-multi-r41 Verified on Calcite' } });
        await sendUpdate({ message: { chat: { id: 777 }, from: { id: 777 }, text: '/pinindex repin' } });
        await sendUpdate({
          callback_query: {
            id: 'cb1',
            from: { id: 777 },
            data: 'chan:rmgo:marble-aospa-multi-r41',
            message: { chat: { id: 777 }, message_id: 55 },
          },
        });

        console.log(JSON.stringify({ parsed, chanView, tagView, calls }));
        """
        proc = subprocess.run([NODE, "--input-type=module", "-e", script], cwd=str(ROOT), capture_output=True, text=True)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        out = json.loads(proc.stdout)

        for key in ("editNote", "editSync", "editClear", "pinRefresh", "pinRepin"):
            p = out["parsed"][key]
            self.assertNotIn("error", p, p)
            self.assertEqual(p["workflow"], "channel-manager.yml")
            self.assertEqual(set(p["inputs"].keys()) - declared, set())

        self.assertEqual(out["parsed"]["editNote"]["inputs"]["note"], "Hotfix WiFi driver")
        self.assertEqual(out["parsed"]["editProseWords"]["inputs"]["action"], "edit-caption")
        self.assertEqual(out["parsed"]["editProseWords"]["inputs"]["clear_note"], "false")
        self.assertEqual(
            out["parsed"]["editProseWords"]["inputs"]["note"],
            "Clear Dalvik cache and fix audio sync",
        )
        self.assertEqual(out["parsed"]["editSync"]["inputs"]["action"], "sync-caption")
        self.assertEqual(out["parsed"]["editSyncBareDry"]["inputs"]["action"], "sync-caption")
        self.assertEqual(out["parsed"]["editSyncBareDry"]["inputs"]["dry_run"], "true")
        self.assertEqual(out["parsed"]["editBareDryOnly"]["inputs"]["action"], "sync-caption")
        self.assertEqual(out["parsed"]["editBareDryOnly"]["inputs"]["dry_run"], "true")
        self.assertEqual(out["parsed"]["editClear"]["inputs"]["clear_note"], "true")
        self.assertEqual(out["parsed"]["editClear"]["inputs"]["dry_run"], "true")
        self.assertNotIn("error", out["parsed"]["editGithubAllowed"])
        self.assertEqual(out["parsed"]["editGithubAllowed"]["inputs"]["note"], "see https://github.com/a/b")
        self.assertIn("error", out["parsed"]["editProtected"])
        self.assertEqual(out["parsed"]["pinRepin"]["inputs"]["action"], "repin-index")

        self.assertIn("Telegram Channel Manager", out["chanView"]["text"])
        self.assertIn("https://t.me/cloudpeople_builds/201", out["chanView"]["text"])
        self.assertIn("Clear Note", json.dumps(out["tagView"]["reply_markup"]))

        dispatches = [c for c in out["calls"] if "/workflows/channel-manager.yml/dispatches" in c["url"]]
        self.assertEqual(len(dispatches), 3)
        self.assertEqual(dispatches[0]["body"]["inputs"]["action"], "edit-caption")
        self.assertEqual(dispatches[1]["body"]["inputs"]["action"], "repin-index")
        self.assertEqual(dispatches[2]["body"]["inputs"]["action"], "remove-slot")
        self.assertEqual(dispatches[2]["body"]["inputs"]["slot"], "marble-aospa-multi-r41")

    @unittest.skipUnless(NODE, "node is required to test bot/worker.js")
    def test_bot_empty_channel_escapes_html_and_tgapi_falls_back_on_parse_error(self) -> None:
        script = """
        import worker, * as w from './bot/worker.js';

        const emptyView = w.summarizeChannelState(
          { v: 1, updated_at: '', targets: {}, posts_by_tag: {} },
          'tekocheng/kernel-builder'
        );

        const emptyCalls = [];
        globalThis.fetch = async (url, init) => {
          const u = String(url);
          const body = init && init.body ? JSON.parse(init.body) : null;
          emptyCalls.push({ url: u, body });
          if (u.includes('/releases?per_page=100')) {
            return new Response(JSON.stringify([]), { status: 200 });
          }
          return new Response(JSON.stringify({ ok: true, result: { message_id: 1 } }), { status: 200 });
        };

        const env = {
          TELEGRAM_BOT_TOKEN: '123:TOK',
          TELEGRAM_WEBHOOK_SECRET: 'sec_chan',
          ALLOWED_USER_IDS: '777',
          GH_TOKEN: 'ghp_test',
          GH_REPO: 'tekocheng/kernel-builder',
        };

        await worker.fetch(new Request('https://w.example/', {
          method: 'POST',
          headers: { 'X-Telegram-Bot-Api-Secret-Token': 'sec_chan', 'Content-Type': 'application/json' },
          body: JSON.stringify({ message: { chat: { id: 777 }, from: { id: 777 }, text: '/channel' } }),
        }), env);

        // Simulate Telegram rejecting malformed HTML entities and verify plain-text retry fallback.
        const fallbackCalls = [];
        globalThis.fetch = async (url, init) => {
          const u = String(url);
          const body = init && init.body ? JSON.parse(init.body) : null;
          fallbackCalls.push({ url: u, body });
          if (u.includes('/releases?per_page=100')) {
            return new Response(JSON.stringify([]), { status: 200 });
          }
          if (u.includes('/sendMessage') && body && body.parse_mode === 'HTML') {
            return new Response(
              JSON.stringify({
                ok: false,
                error_code: 400,
                description: 'Bad Request: can\\'t parse entities: Unsupported start tag "tag"',
              }),
              { status: 400 }
            );
          }
          return new Response(JSON.stringify({ ok: true, result: { message_id: 2 } }), { status: 200 });
        };

        await worker.fetch(new Request('https://w.example/', {
          method: 'POST',
          headers: { 'X-Telegram-Bot-Api-Secret-Token': 'sec_chan', 'Content-Type': 'application/json' },
          body: JSON.stringify({ message: { chat: { id: 777 }, from: { id: 777 }, text: '/channel' } }),
        }), env);

        console.log(JSON.stringify({ emptyView, emptyCalls, fallbackCalls }));
        """
        proc = subprocess.run([NODE, "--input-type=module", "-e", script], cwd=str(ROOT), capture_output=True, text=True)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        out = json.loads(proc.stdout)

        self.assertIn("&lt;tag&gt;", out["emptyView"]["text"])
        self.assertNotIn("<tag>", out["emptyView"]["text"])
        empty_sends = [c for c in out["emptyCalls"] if "/sendMessage" in c["url"]]
        self.assertEqual(len(empty_sends), 1)
        self.assertIn("&lt;tag&gt;", empty_sends[0]["body"]["text"])
        self.assertNotIn("<tag>", empty_sends[0]["body"]["text"])

        fb_sends = [c for c in out["fallbackCalls"] if "/sendMessage" in c["url"]]
        self.assertEqual(len(fb_sends), 2)
        self.assertEqual(fb_sends[0]["body"].get("parse_mode"), "HTML")
        self.assertNotIn("parse_mode", fb_sends[1]["body"])
        self.assertIn("Telegram Channel Manager", fb_sends[1]["body"]["text"])


    def test_refresh_index_and_remove_slot_resolve_username_and_tracked_topics(self) -> None:
        mock_tg = _MockTelegramServer()
        try:
            with tempfile.TemporaryDirectory() as td:
                state_path = Path(td) / "state.json"
                store = tcm.LocalFileStateStore(state_path)
                tcm.handle_record_promote(
                    store,
                    tag="marble-aospa-multi-r80",
                    posts=[
                        {
                            "chat_id": "-100999888777",
                            "chat_username": "cloudpeople_builds",
                            "topic_id": "42",
                            "message_id": 310,
                            "kind": "document",
                            "file": "marble-aospa-multi-20261214.zip",
                            "device": "marble",
                            "source": "aospa-shadedark",
                            "variant": "multi",
                            "title": "marble-AOSPA-multi",
                        }
                    ],
                    pin_mode="index",
                    token="123:TOK",
                    api_base=mock_tg.base_url,
                )
                mock_tg.calls.clear()

                # Default refresh with fallback TELEGRAM_CHAT_ID=@username must update the existing
                # numeric+topic target instead of spawning a duplicate empty "@cloudpeople_builds" target.
                res = tcm.handle_refresh_index(
                    store,
                    chat_id="",
                    fallback_chat_id="@cloudpeople_builds",
                    token="123:TOK",
                    api_base=mock_tg.base_url,
                )
                self.assertEqual(len(res["results"]), 1)
                self.assertEqual(res["results"][0]["target"], "-100999888777:42")
                self.assertEqual([c["method"] for c in mock_tg.calls], ["editMessageText"])
                self.assertIn("https://t.me/cloudpeople_builds/42/310", mock_tg.calls[0]["payload"]["text"])
                saved = json.loads(state_path.read_text(encoding="utf-8"))
                self.assertEqual(list(saved["targets"].keys()), ["-100999888777:42"])

                # Explicit @username targeting on refresh-index and remove-slot must resolve to the tracked target.
                mock_tg.calls.clear()
                res_explicit = tcm.handle_refresh_index(
                    store,
                    chat_id="@CLOUDPEOPLE_BUILDS",
                    token="123:TOK",
                    api_base=mock_tg.base_url,
                )
                self.assertEqual(res_explicit["results"][0]["target"], "-100999888777:42")

                rm = tcm.handle_remove_slot(
                    store,
                    slot="marble-aospa-multi-r80",
                    chat_id="@cloudpeople_builds",
                    token="123:TOK",
                    api_base=mock_tg.base_url,
                )
                self.assertEqual(len(rm["removed"]), 1)
                self.assertEqual(rm["removed"][0]["target"], "-100999888777:42")
        finally:
            mock_tg.close()

    def test_multi_zip_lkm_variant_inference_and_long_note_caption_clamping(self) -> None:
        self.assertEqual(
            tcm.infer_variant_from_release(
                "AOSPA LKM (calcite) - KernelSU-Next + NoMount",
                "NoMount-marble-calcite-20261214.zip",
                "aospa-lkm",
            ),
            "nomount",
        )
        self.assertEqual(
            tcm.infer_variant_from_release(
                "AOSPA LKM (calcite) - All",
                "KernelSU-LKM-marble-calcite-KOWX712-20261214.zip",
                "aospa-lkm",
            ),
            "kowx712",
        )

        # Very long custom_note must be clamped so Telegram editMessageCaption stays <= 1020 UTF-16 units.
        rel = {
            "tag_name": "marble-aospa-r99",
            "name": "marble-AOSPA-BakaSU",
            "draft": False,
            "prerelease": False,
            "body": "Kernel `uname` | `5.10.226-calcite-g1234567`\n",
            "assets": [{"name": "marble-aospa-bakasu-20261214.zip"}],
        }
        long_note = ("Fixed scheduler & GPU thermal throttling <test> " * 35).strip()
        caption = tcm.render_promote_caption(
            "marble-aospa-r99",
            rel,
            zip_name="marble-aospa-bakasu-20261214.zip",
            sha256="a" * 64,
            note=long_note,
        )
        self.assertLessEqual(tcm.u16len(caption), 1020)
        self.assertIn("Note:", caption)
        self.assertIn("a" * 64, caption)

    @unittest.skipUnless(NODE, "node is required to test bot/worker.js")
    def test_bot_channel_paginates_past_100_releases(self) -> None:
        script = """
        import worker from './bot/worker.js';

        const state = {
          v: 1,
          updated_at: '2026-12-14T12:00:00Z',
          targets: {
            '-100555': {
              chat_id: '-100555',
              chat_username: 'paged_chan',
              index_message_id: 99,
              slots: {
                'marble:aospa-shadedark:kernelsu': {
                  tag: 'marble-aospa-r101',
                  title: 'marble-AOSPA-KSU',
                  message_id: 300,
                  link: 'https://t.me/paged_chan/300',
                  promoted_at: '2026-12-14T11:00:00Z',
                },
              },
            },
          },
          posts_by_tag: {},
        };
        const stateRel = {
          tag_name: 'telegram-channel-state',
          draft: true,
          body: '<!-- telegram-channel-state:' + JSON.stringify(state) + ' -->',
        };
        const page1 = Array.from({ length: 100 }, (_, i) => ({ tag_name: `rel-${i}`, draft: false, body: '' }));

        const calls = [];
        globalThis.fetch = async (url, init) => {
          const u = String(url);
          const body = init && init.body ? JSON.parse(init.body) : null;
          calls.push({ url: u, body });
          if (u.includes('/releases?per_page=100&page=2')) {
            return new Response(JSON.stringify([stateRel]), { status: 200 });
          }
          if (u.includes('/releases?per_page=100')) {
            return new Response(JSON.stringify(page1), { status: 200 });
          }
          return new Response(JSON.stringify({ ok: true, result: { message_id: 1 } }), { status: 200 });
        };

        const env = {
          TELEGRAM_BOT_TOKEN: '123:TOK',
          TELEGRAM_WEBHOOK_SECRET: 'sec_page',
          ALLOWED_USER_IDS: '777',
          GH_TOKEN: 'ghp_test',
          GH_REPO: 'tekocheng/kernel-builder',
        };

        await worker.fetch(new Request('https://w.example/', {
          method: 'POST',
          headers: { 'X-Telegram-Bot-Api-Secret-Token': 'sec_page', 'Content-Type': 'application/json' },
          body: JSON.stringify({ message: { chat: { id: 777 }, from: { id: 777 }, text: '/channel' } }),
        }), env);

        console.log(JSON.stringify({ calls }));
        """
        proc = subprocess.run([NODE, "--input-type=module", "-e", script], cwd=str(ROOT), capture_output=True, text=True)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        out = json.loads(proc.stdout)
        gh_urls = [c["url"] for c in out["calls"] if "/releases?per_page=100" in c["url"]]
        self.assertEqual(len(gh_urls), 2)
        self.assertTrue(gh_urls[1].endswith("&page=2"))
        tg_sends = [c for c in out["calls"] if "/sendMessage" in c["url"]]
        self.assertEqual(len(tg_sends), 1)
        self.assertIn("@paged_chan", tg_sends[0]["body"]["text"])
        self.assertIn("https://t.me/paged_chan/300", tg_sends[0]["body"]["text"])

    def test_yank_release_reverts_draft_prunes_slot_and_optional_advisory(self) -> None:
        mock_tg = _MockTelegramServer()
        try:
            with tempfile.TemporaryDirectory() as td:
                tmp = Path(td)
                state_file = tmp / "state.json"
                rel_file = tmp / "rel.json"
                rel_file.write_text(
                    json.dumps(
                        {
                            "id": 77,
                            "tagName": "marble-aospa-multi-r41",
                            "name": "marble-AOSPA-multi",
                            "isDraft": False,
                            "isPrerelease": False,
                            "body": "## Kernel\nOriginal release notes.",
                            "assets": [{"name": "marble-aospa-multi.zip"}],
                        }
                    ),
                    encoding="utf-8",
                )
                store = tcm.LocalFileStateStore(state_file, release_json_path=rel_file)
                tcm.handle_record_promote(
                    store,
                    tag="marble-aospa-multi-r41",
                    posts=[
                        {
                            "chat_id": "-1001234567890",
                            "chat_username": "cloudpeople_builds",
                            "message_id": 201,
                            "kind": "document",
                            "file": "marble-aospa-multi.zip",
                            "sha256": "a" * 64,
                            "device": "marble",
                            "source": "aospa-shadedark",
                            "variant": "multi",
                            "title": "marble-AOSPA-multi",
                            "uname": "5.10.272-calcite",
                        }
                    ],
                    pin_mode="index",
                    token="123:TOK",
                    api_base=mock_tg.base_url,
                )

                # Protected internal tags must always be rejected.
                with self.assertRaises(ValueError):
                    tcm.handle_yank_release(store, tag="telegram-news-state", token="123:TOK", api_base=mock_tg.base_url)

                # Dry run leaves release and state untouched without Telegram calls.
                mock_tg.calls.clear()
                rel_before = rel_file.read_text(encoding="utf-8")
                state_before = state_file.read_text(encoding="utf-8")
                tcm.handle_yank_release(
                    store,
                    tag="marble-aospa-multi-r41",
                    reason="Critical regression",
                    announce_yank=True,
                    dry_run=True,
                    token="123:TOK",
                    api_base=mock_tg.base_url,
                )
                self.assertEqual(mock_tg.calls, [])
                self.assertEqual(rel_file.read_text(encoding="utf-8"), rel_before)
                self.assertEqual(state_file.read_text(encoding="utf-8"), state_before)

                # Live yank reverts release to draft, prefixes [YANKED], prunes slot, and sends zero-emoji advisory.
                mock_tg.calls.clear()
                res = tcm.handle_yank_release(
                    store,
                    tag="marble-aospa-multi-r41",
                    reason="Bootloop report 🚀 see https://github.com/leak/url",
                    chat_id="-1001234567890",
                    announce_yank=True,
                    token="123:TOK",
                    api_base=mock_tg.base_url,
                )
                self.assertIsInstance(res, dict)
                updated_rel = json.loads(rel_file.read_text(encoding="utf-8"))
                self.assertTrue(updated_rel.get("isDraft") or updated_rel.get("draft"))
                self.assertTrue(str(updated_rel.get("name") or "").startswith("[YANKED] "))
                self.assertIn("kb-yanked:", updated_rel.get("body") or "")

                parsed_state = tcm.parse_state_body(state_file.read_text(encoding="utf-8"))
                target = parsed_state["targets"]["-1001234567890"]
                self.assertEqual(target["slots"], {})

                methods = [c["method"] for c in mock_tg.calls]
                self.assertNotIn("unpinAllChatMessages", methods)
                self.assertIn("editMessageText", methods)
                advisories = [c["payload"]["text"] for c in mock_tg.calls if c["method"] == "sendMessage"]
                self.assertEqual(len(advisories), 1)
                self.assertIsNone(EMOJI_RE.search(advisories[0]))
                self.assertIn("https://github.com/leak/url", advisories[0])
                self.assertIn("marble-aospa-multi-r41", advisories[0])
        finally:
            mock_tg.close()

    def test_admin_alert_scripts_honor_telegram_admin_chat_id(self) -> None:
        for script_name in (
            "check_susfs_updates.py",
            "check_upstream_updates.py",
            "check_nomount_and_managers.py",
            "check_patch_conflicts.py",
            "summarize_dry_run.py",
            "susfs_sandbox.py",
            "check_token_expiry.py",
            "state_backup.py",
        ):
            txt = (ROOT / "scripts" / script_name).read_text(encoding="utf-8")
            self.assertIn("TELEGRAM_ADMIN_CHAT_ID", txt, f"{script_name} must honor TELEGRAM_ADMIN_CHAT_ID")


if __name__ == "__main__":
    unittest.main()
