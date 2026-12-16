"""Unit tests for scripts/promote_release.sh and .github/workflows/promote-release.yml."""

from __future__ import annotations

import hashlib
import json
import os
import stat
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PROMOTE_SCRIPT = ROOT / "scripts" / "promote_release.sh"


class PromoteReleaseTests(unittest.TestCase):
    def _setup_stubs(self, tmp: Path, *, zip_bytes: bytes, sha_override: str | None = None) -> dict[str, str]:
        bin_dir = tmp / "bin"
        bin_dir.mkdir(parents=True, exist_ok=True)
        real_sha = hashlib.sha256(zip_bytes).hexdigest()
        sha_val = sha_override if sha_override is not None else real_sha

        rel_json = {
            "tagName": "marble-aospa-r40",
            "name": "AOSPA marble r40",
            "isDraft": True,
            "isPrerelease": True,
            "body": "| Kernel `uname` | `5.10.272-calcite-4512be1ce8-ma71cee43-d3c821dc3` |\n",
            "assets": [
                {"name": "marble-aospa-kernelsu-20261212.zip"},
                {"name": "marble-aospa-kernelsu-20261212.zip.sha256"},
            ],
        }
        (tmp / "rel.json").write_text(json.dumps(rel_json), encoding="utf-8")
        (tmp / "payload.zip").write_bytes(zip_bytes)
        (tmp / "payload.zip.sha256").write_text(f"{sha_val}  marble-aospa-kernelsu-20261212.zip\n", encoding="utf-8")

        gh_stub = bin_dir / "gh"
        gh_stub.write_text(
            "#!/usr/bin/env bash\n"
            f'echo "gh $*" >> "{tmp}/gh.log"\n'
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
            f'  printf "%s\\n" "$a" >> "{tmp}/curl.log"\n'
            '  if [[ "$prev" == "-o" ]]; then out_file="$a"; fi\n'
            '  prev="$a"\n'
            "done\n"
            'cat >/dev/null || true\n'
            'if [[ -n "$out_file" && "$out_file" != "/dev/null" ]]; then\n'
            '  printf \'{"ok":true,"result":{"message_id":999}}\\n\' > "$out_file"\n'
            "fi\n"
            "exit 0\n",
            encoding="utf-8",
        )
        curl_stub.chmod(curl_stub.stat().st_mode | stat.S_IXUSR)

        env = dict(os.environ)
        env["PATH"] = f"{bin_dir}:{env.get('PATH', '')}"
        env["TMPDIR"] = str(tmp)
        env["RUNNER_TEMP"] = str(tmp)
        return env

    def test_script_syntax_and_workflow_wiring(self) -> None:
        subprocess.run(["bash", "-n", str(PROMOTE_SCRIPT)], check=True)
        wf = (ROOT / ".github" / "workflows" / "promote-release.yml").read_text(encoding="utf-8")
        self.assertIn("scripts/promote_release.sh", wf)
        self.assertIn("contents: write", wf)
        chan_wf = (ROOT / ".github" / "workflows" / "channel-manager.yml").read_text(encoding="utf-8")
        self.assertIn("group: telegram-channel-manager", wf)
        self.assertIn("group: telegram-channel-manager", chan_wf)

    def test_fallback_pin_pins_all_targets_when_channel_manager_sync_fails(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            env = self._setup_stubs(tmp, zip_bytes=b"PK\x03\x04multi-pin")
            env.update(
                {
                    "TELEGRAM_BOT_TOKEN": "123:TOK",
                    "TELEGRAM_CHAT_ID": "@chan1,@chan2",
                    "TELEGRAM_AUTO_PIN": "true",
                    "SEND_PUBLIC": "true",
                    "GITHUB_REPOSITORY": "tekocheng/kernel-builder",
                    "GH_TOKEN": "ghp_fake",
                    "GITHUB_API_URL": "http://127.0.0.1:1",
                    "TELEGRAM_API_BASE": "http://127.0.0.1:1",
                }
            )
            proc = subprocess.run(
                ["bash", str(PROMOTE_SCRIPT), "marble-aospa-r40"],
                capture_output=True,
                text=True,
                env=env,
            )
            self.assertEqual(proc.returncode, 0, proc.stderr)
            self.assertIn("falling back to direct pin", proc.stderr)
            curl_log = (tmp / "curl.log").read_text(encoding="utf-8")
            self.assertEqual(curl_log.count("disable_notification=true"), 2, curl_log)
            self.assertIn("chat_id=@chan1\n--data-urlencode\nmessage_id=999", curl_log)
            self.assertIn("chat_id=@chan2\n--data-urlencode\nmessage_id=999", curl_log)

    def test_refuses_melt_seed_and_invalid_tag(self) -> None:
        p1 = subprocess.run(["bash", str(PROMOTE_SCRIPT), "melt-seed"], capture_output=True, text=True)
        self.assertNotEqual(p1.returncode, 0)
        self.assertIn("melt-seed", p1.stderr)
        p2 = subprocess.run(["bash", str(PROMOTE_SCRIPT), "../bad tag"], capture_output=True, text=True)
        self.assertNotEqual(p2.returncode, 0)

    def test_promotes_verifies_sha_and_uploads_clean_public_caption(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            env = self._setup_stubs(tmp, zip_bytes=b"PK\x03\x04kernel-zip-content")
            env.update(
                {
                    "TELEGRAM_BOT_TOKEN": "123:TOK",
                    "TELEGRAM_CHAT_ID": "@publicchannel",
                    "TELEGRAM_ADMIN_CHAT_ID": "999ADMIN",
                    "TELEGRAM_AUTO_PIN": "true",
                    "SEND_PUBLIC": "true",
                }
            )
            proc = subprocess.run(
                ["bash", str(PROMOTE_SCRIPT), "marble-aospa-r40"],
                capture_output=True,
                text=True,
                env=env,
            )
            self.assertEqual(proc.returncode, 0, proc.stderr)
            gh_log = (tmp / "gh.log").read_text(encoding="utf-8")
            self.assertIn("gh release edit marble-aospa-r40 --draft=false --prerelease=false", gh_log)
            curl_log = (tmp / "curl.log").read_text(encoding="utf-8")
            self.assertIn("chat_id=@publicchannel", curl_log)
            self.assertIn("5.10.272-calcite-4512be1ce8-ma71cee43-d3c821dc3", curl_log)
            self.assertNotIn("actions/runs/", curl_log)
            self.assertNotIn("Run Logs", curl_log)
            self.assertIn("message_id=999", curl_log)
            self.assertIn("chat_id=999ADMIN", curl_log)

    def test_aborts_on_sha256_mismatch_before_publishing(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            env = self._setup_stubs(tmp, zip_bytes=b"corrupted-zip", sha_override="0" * 64)
            proc = subprocess.run(
                ["bash", str(PROMOTE_SCRIPT), "marble-aospa-r40"],
                capture_output=True,
                text=True,
                env=env,
            )
            self.assertNotEqual(proc.returncode, 0)
            self.assertIn("SHA-256 mismatch", proc.stderr)
            gh_log = (tmp / "gh.log").read_text(encoding="utf-8")
            self.assertNotIn("release edit", gh_log)

    def test_skips_already_published_release_without_force_preventing_duplicate_upload(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            env = self._setup_stubs(tmp, zip_bytes=b"PK\x03\x04kernel-zip-content")
            rel = json.loads((tmp / "rel.json").read_text(encoding="utf-8"))
            rel["isDraft"] = False
            rel["isPrerelease"] = False
            (tmp / "rel.json").write_text(json.dumps(rel), encoding="utf-8")
            env.update(
                {
                    "TELEGRAM_BOT_TOKEN": "123:TOK",
                    "TELEGRAM_CHAT_ID": "@publicchannel",
                    "TELEGRAM_ADMIN_CHAT_ID": "999ADMIN",
                    "SEND_PUBLIC": "true",
                    "FORCE_PROMOTE": "false",
                }
            )
            proc = subprocess.run(
                ["bash", str(PROMOTE_SCRIPT), "marble-aospa-r40"],
                capture_output=True,
                text=True,
                env=env,
            )
            self.assertEqual(proc.returncode, 0, proc.stderr)
            self.assertIn("already published", proc.stdout)
            curl_log = (tmp / "curl.log").read_text(encoding="utf-8")
            self.assertNotIn("@publicchannel", curl_log)
            self.assertIn("chat_id=999ADMIN", curl_log)

    def test_promotes_multi_zip_lkm_release_with_sha256sums(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            payload = b"PK\x03\x04lkm-zip-bytes"
            real_sha = hashlib.sha256(payload).hexdigest()
            env = self._setup_stubs(tmp, zip_bytes=payload)
            rel = {
                "tagName": "lkm-calcite-r12",
                "name": "AOSPA Marble LKM (calcite | KernelSU-Official | r12)",
                "isDraft": True,
                "isPrerelease": False,
                "body": "- **Vermagic:** `5.10.272-calcite-4512be1ce8`\n",
                "assets": [
                    {"name": "kernelsu-lkm-KernelSU-Official-calcite-r12.zip"},
                    {"name": "NoMount-marble-calcite-v2.3.1.zip"},
                    {"name": "SHA256SUMS.txt"},
                ],
            }
            (tmp / "rel.json").write_text(json.dumps(rel), encoding="utf-8")
            # Extend gh stub to serve SHA256SUMS.txt
            gh_stub = tmp / "bin" / "gh"
            sums_file = tmp / "SHA256SUMS.txt"
            sums_file.write_text(
                f"{real_sha}  kernelsu-lkm-KernelSU-Official-calcite-r12.zip\n"
                f"{real_sha}  NoMount-marble-calcite-v2.3.1.zip\n",
                encoding="utf-8",
            )
            gh_text = gh_stub.read_text(encoding="utf-8").replace(
                'if [[ "$pat" == *.sha256 ]]; then',
                f'if [[ "$pat" == "SHA256SUMS.txt" ]]; then\n    cp "{sums_file}" "$dir/$pat"\n  elif [[ "$pat" == *.sha256 ]]; then',
            )
            gh_stub.write_text(gh_text, encoding="utf-8")
            env.update(
                {
                    "TELEGRAM_BOT_TOKEN": "123:TOK",
                    "TELEGRAM_CHAT_ID": "@publicchannel",
                    "TELEGRAM_ADMIN_CHAT_ID": "999ADMIN",
                    "SEND_PUBLIC": "true",
                }
            )
            proc = subprocess.run(
                ["bash", str(PROMOTE_SCRIPT), "lkm-calcite-r12"],
                capture_output=True,
                text=True,
                env=env,
            )
            self.assertEqual(proc.returncode, 0, proc.stderr)
            curl_log = (tmp / "curl.log").read_text(encoding="utf-8")
            self.assertIn("kernelsu-lkm-KernelSU-Official-calcite-r12.zip", curl_log)
            self.assertIn("NoMount-marble-calcite-v2.3.1.zip", curl_log)
            self.assertNotIn("actions/runs/", curl_log)
            self.assertNotIn("Run Logs", curl_log)

    def test_promotes_single_and_multi_manager_with_tags_apk_links_and_clean_layout(self) -> None:
        # 1. Single manager with tag + Telegram APK link
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            env = self._setup_stubs(tmp, zip_bytes=b"PK\x03\x04single-ksu")
            rel = json.loads((tmp / "rel.json").read_text(encoding="utf-8"))
            rel["name"] = "marble-AOSPA-kernelsu"
            rel["body"] = (
                "| **Kernel `uname`** | `5.10.272-calcite-4512be1ce8-m61b331ee-d3c821dc3` |\n"
                "| **Root Manager** | KernelSU (`v3.3.2` · `fdd2012b8118` · ver `32767`) · APK: [KernelSU](https://t.me/KernelSU_group/3234) |\n"
                "| **SUSFS** | `gki-android12-5.10` · `v2.4.0` · (`cfa08c385724`) |\n"
            )
            (tmp / "rel.json").write_text(json.dumps(rel), encoding="utf-8")
            env.update({"TELEGRAM_BOT_TOKEN": "123:TOK", "TELEGRAM_CHAT_ID": "@publicchannel", "SEND_PUBLIC": "true"})
            proc = subprocess.run(["bash", str(PROMOTE_SCRIPT), "marble-aospa-r40"], capture_output=True, text=True, env=env)
            self.assertEqual(proc.returncode, 0, proc.stderr)
            curl_log = (tmp / "curl.log").read_text(encoding="utf-8")
            self.assertIn("Manager: KernelSU (v3.3.2 · fdd2012b8118 · ver 32767)", curl_log)
            self.assertIn("Manager APK: https://t.me/KernelSU_group/3234", curl_log)
            self.assertNotIn("actions/runs/", curl_log)
            self.assertNotIn("Run Logs", curl_log)

        # 2. New <br>-formatted multi-manager release notes match notify_telegram.sh multi layout
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            env = self._setup_stubs(tmp, zip_bytes=b"PK\x03\x04multi-new")
            rel = json.loads((tmp / "rel.json").read_text(encoding="utf-8"))
            rel["name"] = "marble-AOSPA-multi"
            rel["body"] = (
                "| **Device** | `marble` (`marble` / `marblein`) |\n"
                "| **Kernel `uname`** | `5.10.272-calcite-4512be1ce8-m228ad48b-d3c821dc3` |\n"
                "| **Root Manager** | KernelSU-Next (`v1.0.9` · `6f53fa665f1c` · ver `33764`) · APK: [KernelSU-Next](https://t.me/ksunext_ci)<br>"
                "SukiSU Nova (`v3.2.0` · `1439545f12bf` · ver `35192` · +SUSFS `v3.1.0` · `4bec532dd447` · ver `30007`) · APK: [SukiSU Nova](https://t.me/Sukiksu/7114) |\n"
                "| **SUSFS** | `gki-android12-5.10` · `v2.4.0` · (`cfa08c385724`) |\n"
                "| **Extra Patches** | NoMount (`v2.3.1 dcd77d031234`) · Droidspaces (`kabi-6_7_8+mq-1`) |\n"
                "| **Build Stats** | duration `1h 43m 29s` · ccache `99.2%` (13913/14028 hits, 0.6 / 4.0 GB (14.97%)) |\n"
            )
            (tmp / "rel.json").write_text(json.dumps(rel), encoding="utf-8")
            env.update({"TELEGRAM_BOT_TOKEN": "123:TOK", "TELEGRAM_CHAT_ID": "@publicchannel", "SEND_PUBLIC": "true"})
            proc = subprocess.run(["bash", str(PROMOTE_SCRIPT), "marble-aospa-r40"], capture_output=True, text=True, env=env)
            self.assertEqual(proc.returncode, 0, proc.stderr)
            curl_log = (tmp / "curl.log").read_text(encoding="utf-8")
            self.assertIn("KernelSU-Next app: https://t.me/ksunext_ci (v1.0.9 · 33764)", curl_log)
            self.assertIn("SukiSU Nova app: https://t.me/Sukiksu/7114 (v3.2.0 · 35192)", curl_log)
            self.assertIn("SUSFS: v2.4.0 (cfa08c38)", curl_log)
            self.assertIn("NoMount: v2.3.1 (dcd77d03)", curl_log)
            self.assertIn("Droidspaces: kabi-6_7_8+mq-1", curl_log)
            self.assertIn("Build: duration 1h 43m 29s · ccache 99.2% (13913/14028 hits, 0.6 / 4.0 GB (14.97%))", curl_log)
            self.assertIn("\n\nInstall: flash this ZIP in recovery or a flasher app.", curl_log)
            self.assertIn("#marble #aospa #ksunext #sukisu #menu #susfs #nomount #droidspaces", curl_log)
            self.assertNotIn(") , SukiSU Nova", curl_log)
            self.assertNotIn("kernelsu-next=", curl_log)
            self.assertNotIn("actions/runs/", curl_log)
            self.assertNotIn("Run Logs", curl_log)

        # 3. Legacy messy multi-manager release notes promoted cleanly in matching app-link layout
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            env = self._setup_stubs(tmp, zip_bytes=b"PK\x03\x04multi-legacy")
            rel = json.loads((tmp / "rel.json").read_text(encoding="utf-8"))
            rel["name"] = "marble-AOSPA-multi"
            rel["body"] = (
                "| **Device** | `marble` (`marble` / `marblein`) |\n"
                "| **Kernel `uname`** | `5.10.272-calcite-4512be1ce8-m228ad48b-d3c821dc3` |\n"
                "| **Root Manager** | KernelSU-Next, SukiSU Nova (`kernelsu-next=6f53fa665f1c, sukisu-nova=1439545f12bf, sukisu-nova-susfs=4bec532dd447` · ver `kernelsu-next=33764,sukisu-nova=35192,sukisu-nova-susfs=30007`) · APK: [KernelSU-Next](https://t.me/ksunext_ci), [SukiSU Nova](https://t.me/Sukiksu/7114) |\n"
                "| **SUSFS** | `gki-android12-5.10` · `v2.4.0` · (`cfa08c385724`) |\n"
            )
            (tmp / "rel.json").write_text(json.dumps(rel), encoding="utf-8")
            env.update({"TELEGRAM_BOT_TOKEN": "123:TOK", "TELEGRAM_CHAT_ID": "@publicchannel", "SEND_PUBLIC": "true"})
            proc = subprocess.run(["bash", str(PROMOTE_SCRIPT), "marble-aospa-r40"], capture_output=True, text=True, env=env)
            self.assertEqual(proc.returncode, 0, proc.stderr)
            curl_log = (tmp / "curl.log").read_text(encoding="utf-8")
            self.assertIn("KernelSU-Next app: https://t.me/ksunext_ci (33764)", curl_log)
            self.assertIn("SukiSU Nova app: https://t.me/Sukiksu/7114 (35192)", curl_log)
            self.assertIn("SUSFS: v2.4.0 (cfa08c38)", curl_log)
            self.assertIn("#marble #aospa #ksunext #sukisu #menu #susfs", curl_log)
            self.assertNotIn(") , SukiSU Nova", curl_log)
            self.assertNotIn("kernelsu-next=", curl_log)
            self.assertNotIn("actions/runs/", curl_log)
            self.assertNotIn("Run Logs", curl_log)

        # 4. GitHub APK fallback links are preserved in public captions
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            env = self._setup_stubs(tmp, zip_bytes=b"PK\x03\x04gh-allow")
            rel = json.loads((tmp / "rel.json").read_text(encoding="utf-8"))
            rel["body"] = (
                "| **Root Manager** | CustomSU (`v1.0.0` · `deadbeef1234`) · APK: [CustomSU](https://github.com/owner/custom/releases) |\n"
            )
            (tmp / "rel.json").write_text(json.dumps(rel), encoding="utf-8")
            env.update({"TELEGRAM_BOT_TOKEN": "123:TOK", "TELEGRAM_CHAT_ID": "@publicchannel", "SEND_PUBLIC": "true"})
            proc = subprocess.run(["bash", str(PROMOTE_SCRIPT), "marble-aospa-r40"], capture_output=True, text=True, env=env)
            self.assertEqual(proc.returncode, 0, proc.stderr)
            curl_log = (tmp / "curl.log").read_text(encoding="utf-8")
            self.assertIn("Manager: CustomSU (v1.0.0 · deadbeef1234)", curl_log)
            self.assertIn("Manager APK: https://github.com/owner/custom/releases", curl_log)

        # 5. LKM release gets Manager APK link from config/managers.json
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            env = self._setup_stubs(tmp, zip_bytes=b"PK\x03\x04lkm-apk")
            rel = json.loads((tmp / "rel.json").read_text(encoding="utf-8"))
            rel["body"] = (
                "- **Vermagic:** `5.10.272-calcite-4512be1ce8`\n"
                "- **KernelSU:** `KernelSU-Official v3.3.2` (`32767`)\n"
            )
            (tmp / "rel.json").write_text(json.dumps(rel), encoding="utf-8")
            env.update({"TELEGRAM_BOT_TOKEN": "123:TOK", "TELEGRAM_CHAT_ID": "@publicchannel", "SEND_PUBLIC": "true"})
            proc = subprocess.run(["bash", str(PROMOTE_SCRIPT), "lkm-calcite-r12"], capture_output=True, text=True, env=env)
            self.assertEqual(proc.returncode, 0, proc.stderr)
            curl_log = (tmp / "curl.log").read_text(encoding="utf-8")
            self.assertIn("KernelSU: KernelSU-Official v3.3.2 (32767)", curl_log)
            self.assertIn("Manager APK: https://t.me/KernelSU_group/3234", curl_log)

        # 6. Public channel receives [Releases, OTA, Hub] inline buttons without Run Logs, and honors TELEGRAM_INLINE_BUTTONS=false
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            env = self._setup_stubs(tmp, zip_bytes=b"PK\x03\x04pub-buttons")
            rel = json.loads((tmp / "rel.json").read_text(encoding="utf-8"))
            rel["assets"].append({"name": "ota.json"})
            (tmp / "rel.json").write_text(json.dumps(rel), encoding="utf-8")
            env.update(
                {
                    "TELEGRAM_BOT_TOKEN": "123:TOK",
                    "TELEGRAM_CHAT_ID": "@publicchannel",
                    "SEND_PUBLIC": "true",
                    "REPO_URL": "https://github.com/tekocheng/kernel-builder",
                    "KERNEL_HUB_URL": "https://tekocheng.github.io/kernel-builder/",
                }
            )
            proc = subprocess.run(["bash", str(PROMOTE_SCRIPT), "marble-aospa-r40"], capture_output=True, text=True, env=env)
            self.assertEqual(proc.returncode, 0, proc.stderr)
            curl_log = (tmp / "curl.log").read_text(encoding="utf-8")
            self.assertIn("reply_markup=", curl_log)
            self.assertIn('"text":"Releases"', curl_log)
            self.assertIn("https://github.com/tekocheng/kernel-builder/releases/tag/marble-aospa-r40", curl_log)
            self.assertIn('"text":"OTA"', curl_log)
            self.assertIn("https://github.com/tekocheng/kernel-builder/releases/download/marble-aospa-r40/ota.json", curl_log)
            self.assertIn('"text":"Hub"', curl_log)
            self.assertIn("https://tekocheng.github.io/kernel-builder/", curl_log)
            self.assertNotIn("Run Logs", curl_log)
            self.assertNotIn("actions/runs/", curl_log)

            (tmp / "curl.log").unlink()
            env["TELEGRAM_INLINE_BUTTONS"] = "false"
            proc_no_btn = subprocess.run(["bash", str(PROMOTE_SCRIPT), "marble-aospa-r40"], capture_output=True, text=True, env=env)
            self.assertEqual(proc_no_btn.returncode, 0, proc_no_btn.stderr)
            self.assertNotIn("reply_markup=", (tmp / "curl.log").read_text(encoding="utf-8"))

    def test_promotes_verified_stamp_in_public_caption_and_strips_urls_and_emojis(self) -> None:
        # 1. Single-manager with hostile emoji + GitHub URL in verified note -> stripped cleanly
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            env = self._setup_stubs(tmp, zip_bytes=b"PK\x03\x04verified-single")
            rel = json.loads((tmp / "rel.json").read_text(encoding="utf-8"))
            rel["body"] = (
                "| **Kernel `uname`** | `5.10.272-calcite-4512be1ce8-ma71cee43-d3c821dc3` |\n"
                "| **Root Manager** | KernelSU (`v3.3.2` · `fdd2012b8118` · ver `32767`) |\n\n"
                '<!-- kb-verified: {"date":"2026-12-16","device":"marble","note":"✅ KSU=y NTSYNC=OK https://github.com/tekocheng/kernel-builder 🚀"} -->\n'
                "> **Device Verified (2026-12-16):** `marble` — KSU=y NTSYNC=OK\n"
            )
            (tmp / "rel.json").write_text(json.dumps(rel), encoding="utf-8")
            env.update({"TELEGRAM_BOT_TOKEN": "123:TOK", "TELEGRAM_CHAT_ID": "@publicchannel", "SEND_PUBLIC": "true"})
            proc = subprocess.run(["bash", str(PROMOTE_SCRIPT), "marble-aospa-r40"], capture_output=True, text=True, env=env)
            self.assertEqual(proc.returncode, 0, proc.stderr)
            curl_log = (tmp / "curl.log").read_text(encoding="utf-8")
            self.assertIn("Status: Tested on device (KSU=y NTSYNC=OK)", curl_log)
            self.assertNotIn("Status: Tested on device (KSU=y NTSYNC=OK https://", curl_log)
            cap_section = curl_log.split("caption=", 1)[1].split("sha256:", 1)[0]
            self.assertNotIn("github.com", cap_section)
            self.assertNotIn("actions/runs/", curl_log)
            self.assertNotIn("✅", curl_log)
            self.assertNotIn("🚀", curl_log)

        # 2. Multi-manager places Status: Tested on device BEFORE Install instructions
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            env = self._setup_stubs(tmp, zip_bytes=b"PK\x03\x04verified-multi")
            rel = json.loads((tmp / "rel.json").read_text(encoding="utf-8"))
            rel["name"] = "marble-AOSPA-multi"
            rel["body"] = (
                "| **Kernel `uname`** | `5.10.272-calcite-4512be1ce8-m228ad48b-d3c821dc3` |\n"
                "| **Root Manager** | KernelSU-Next (`v1.0.9` · ver `33764`)<br>"
                "SukiSU Nova (`v3.2.0` · ver `35192`) |\n"
                "| **SUSFS** | `v2.4.0` (`cfa08c385724`) |\n"
                '<!-- kb-verified: {"date":"2026-12-16","device":"marble","note":""} -->\n'
            )
            (tmp / "rel.json").write_text(json.dumps(rel), encoding="utf-8")
            env.update({"TELEGRAM_BOT_TOKEN": "123:TOK", "TELEGRAM_CHAT_ID": "@publicchannel", "SEND_PUBLIC": "true"})
            proc = subprocess.run(["bash", str(PROMOTE_SCRIPT), "marble-aospa-r40"], capture_output=True, text=True, env=env)
            self.assertEqual(proc.returncode, 0, proc.stderr)
            curl_log = (tmp / "curl.log").read_text(encoding="utf-8")
            pos_status = curl_log.find("Status: Tested on device (marble)")
            pos_install = curl_log.find("Install: flash this ZIP")
            self.assertGreater(pos_status, -1, curl_log)
            self.assertGreater(pos_install, pos_status, curl_log)


if __name__ == "__main__":
    unittest.main()
