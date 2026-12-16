import json
import os
import shutil
import stat
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "notify_telegram.sh"
BASH_BIN = shutil.which("bash") or "/usr/bin/env bash"

STUB = f"""#!{BASH_BIN}
printf '%s\\n' "$@" >> "$STUB_DIR/args.txt"
cat > "$STUB_DIR/stdin_now.txt"
cat "$STUB_DIR/stdin_now.txt" >> "$STUB_DIR/stdin.txt"
out_file=""
prev=""
for arg in "$@"; do
  if [ "$prev" = "-o" ]; then out_file="$arg"; fi
  prev="$arg"
done
if [ -n "${{STUB_FAIL_ON:-}}" ] && grep -q "$STUB_FAIL_ON" "$STUB_DIR/stdin_now.txt"; then exit 22; fi
if [ -n "${{STUB_RESPONSE:-}}" ] && [ -n "$out_file" ] && [ "$out_file" != "/dev/null" ]; then
  printf '%s' "$STUB_RESPONSE" > "$out_file"
fi
exit "${{STUB_EXIT:-0}}"
"""


class NotifyTelegramTests(unittest.TestCase):
    def run_script(self, tmp: Path, **env: str) -> subprocess.CompletedProcess:
        bin_dir = tmp / "bin"
        bin_dir.mkdir()
        curl = bin_dir / "curl"
        curl.write_text(STUB)
        curl.chmod(curl.stat().st_mode | stat.S_IEXEC)
        full_env = {
            "PATH": f"{bin_dir}:{os.environ['PATH']}",
            "STUB_DIR": str(tmp),
            "RELEASE_DIR": str(tmp / "release"),
            "DEVICE": "marble",
            "SOURCE": "aospa-shadedark",
            "MANAGER": "kernelsu",
            "RUN_NUMBER": "62",
            "RUN_URL": "https://example.invalid/run/1",
        }
        full_env.update(env)
        return subprocess.run(["bash", str(SCRIPT)], env=full_env, capture_output=True, text=True)

    def test_skips_without_secrets(self) -> None:
        with tempfile.TemporaryDirectory() as d:
            tmp = Path(d)
            result = self.run_script(tmp, JOB_STATUS="success")
            self.assertEqual(result.returncode, 0)
            self.assertIn("skipped", result.stdout)
            self.assertFalse((tmp / "args.txt").exists())

    def test_failure_message_and_token_not_in_arguments(self) -> None:
        with tempfile.TemporaryDirectory() as d:
            tmp = Path(d)
            (tmp / "release").mkdir()
            (tmp / "release" / "kernel-release.txt").write_text("5.10.272-vertex-gabc-ab1\n")
            (tmp / "release" / "marble-aospa-shadedark-r62.zip").write_text("x")
            result = self.run_script(
                tmp, JOB_STATUS="failure", TELEGRAM_BOT_TOKEN="123:SECRET", TELEGRAM_CHAT_ID="42"
            )
            self.assertEqual(result.returncode, 0)
            args = (tmp / "args.txt").read_text()
            self.assertIn("Build failed: marble / aospa-shadedark / kernelsu", args)
            self.assertIn("uname: <code>5.10.272-vertex-gabc-ab1</code>", args)
            self.assertNotIn("zip:", args)  # the attachment already shows the file name
            self.assertNotIn("SECRET", args)
            self.assertIn("bot123:SECRET/sendMessage", (tmp / "stdin.txt").read_text())

    def test_image_menu_success_explains_the_installer(self) -> None:
        with tempfile.TemporaryDirectory() as d:
            tmp = Path(d)
            self.make_release(tmp)
            self.run_script(tmp, JOB_STATUS="success", BUILD_SCOPE="image-menu", MANAGERS_JSON=self.managers_file(tmp), TELEGRAM_BOT_TOKEN="t", TELEGRAM_CHAT_ID="1")
            args = (tmp / "args.txt").read_text()
            self.assertIn("Install: flash this ZIP", args)
            self.assertIn("Vol+ picks the manager shown", args)
            self.assertIn("backed up to /sdcard", args)

    def test_other_scopes_and_failures_have_no_install_note(self) -> None:
        for status, scope in (("success", "image-only"), ("success", "full"), ("failure", "image-menu")):
            with self.subTest(status=status, scope=scope), tempfile.TemporaryDirectory() as d:
                tmp = Path(d)
                self.make_release(tmp)
                self.run_script(tmp, JOB_STATUS=status, BUILD_SCOPE=scope, MANAGERS_JSON=self.managers_file(tmp), TELEGRAM_BOT_TOKEN="t", TELEGRAM_CHAT_ID="1")
                self.assertNotIn("Vol+", (tmp / "args.txt").read_text())

    def test_long_image_menu_caption_keeps_the_checksum(self) -> None:
        with tempfile.TemporaryDirectory() as d:
            tmp = Path(d)
            release = self.make_release(tmp).parent
            (release / "manager-commit.txt").write_text("kernelsu=" + "a" * 40 + ",kernelsu-next=" + "b" * 40 + ",sukisu-nova=" + "c" * 40 + "\n")
            (release / "susfs-version.txt").write_text('#define SUSFS_VERSION "v2.4.0"\n')
            (release / "susfs-commit.txt").write_text("6205b1e5" + "0" * 32 + "\n")
            (release / "nomount-version.txt").write_text("dev " + "d" * 40 + "\n")
            self.run_script(
                tmp, JOB_STATUS="success", BUILD_SCOPE="image-menu", MANAGER="kernelsu,kernelsu-next,sukisu-nova", MANAGERS_JSON=self.managers_file(tmp),
                TELEGRAM_BOT_TOKEN="t", TELEGRAM_CHAT_ID="1",
            )
            args = (tmp / "args.txt").read_text()
            # The checksum comes last. It is only there when the caption was not cut at 1000 characters.
            self.assertIn("Install: flash this ZIP", args)
            self.assertIn("sha256: <code>" + "a" * 64 + "</code>", args)

    def test_success_and_cancelled_icons(self) -> None:
        for status, expected in (("success", "Build succeeded"), ("cancelled", "Build cancelled")):
            with tempfile.TemporaryDirectory() as d:
                tmp = Path(d)
                self.run_script(tmp, JOB_STATUS=status, TELEGRAM_BOT_TOKEN="t", TELEGRAM_CHAT_ID="1")
                self.assertIn(expected, (tmp / "args.txt").read_text())

    def managers_file(self, tmp: Path) -> str:
        # A fixture, so these tests do not change when config/managers.json is edited.
        path = tmp / "managers.json"
        path.write_text(json.dumps({
            "none": {"display": "No manager", "repo": ""},
            "kernelsu": {"display": "KernelSU", "repo": "owner/ksu", "apk": "https://example.invalid/ksu", "aliases": ["ksu"]},
            "kernelsu-next": {"display": "KernelSU-Next", "repo": "owner/next", "apk": "https://example.invalid/next"},
            "sukisu-nova": {"display": "SukiSU Nova", "repo": "owner/nova"},
        }))
        return str(path)

    def test_success_message_links_the_manager_apps(self) -> None:
        with tempfile.TemporaryDirectory() as d:
            tmp = Path(d)
            self.run_script(
                tmp, JOB_STATUS="success", MANAGER="ksu,sukisu-nova",
                MANAGERS_JSON=self.managers_file(tmp), TELEGRAM_BOT_TOKEN="t", TELEGRAM_CHAT_ID="1",
            )
            args = (tmp / "args.txt").read_text()
            self.assertNotIn("artifact:", args)
            self.assertNotIn("example.invalid/run/1", args)
            self.assertIn("KernelSU app: https://example.invalid/ksu", args)
            # Public success captions now allow GitHub Releases fallback links (repo is protected by private core).
            self.assertIn("SukiSU Nova app: https://github.com/owner/nova/releases", args)

            # Admin DM may include the GitHub Releases fallback when no apk URL is configured.
            adm = tmp / "admin"
            adm.mkdir()
            self.run_script(
                adm, JOB_STATUS="success", NOTIFY_ADMIN_DM="1", MANAGER="ksu,sukisu-nova",
                MANAGERS_JSON=self.managers_file(adm), TELEGRAM_BOT_TOKEN="t", TELEGRAM_CHAT_ID="1",
            )
            self.assertIn("SukiSU Nova app: https://github.com/owner/nova/releases", (adm / "args.txt").read_text())

    def test_app_links_omit_commit_hashes_when_version_missing(self) -> None:
        sha_a, sha_b = "9041b540" + "a" * 32, "448405a1" + "b" * 32
        with tempfile.TemporaryDirectory() as d:
            tmp = Path(d)
            self.make_release(tmp)
            (tmp / "release" / "manager-commit.txt").write_text(f"kernelsu={sha_a},kernelsu-next={sha_b}\n")
            self.run_script(
                tmp, JOB_STATUS="success", MANAGER="kernelsu,kernelsu-next", MANAGERS_JSON=self.managers_file(tmp),
                TELEGRAM_BOT_TOKEN="t", TELEGRAM_CHAT_ID="1", SEND_ZIP="false",
            )
            args = (tmp / "args.txt").read_text()
            self.assertIn("KernelSU app: https://example.invalid/ksu\n", args)
            self.assertIn("KernelSU-Next app: https://example.invalid/next\n", args)
            self.assertNotIn("g9041b540", args)
            self.assertNotIn("g448405a1", args)

    def test_single_manager_commit_without_version_omits_hash_suffix(self) -> None:
        with tempfile.TemporaryDirectory() as d:
            tmp = Path(d)
            self.make_release(tmp)
            (tmp / "release" / "manager-commit.txt").write_text("339c2ac7" + "c" * 32 + "\n")
            self.run_script(
                tmp, JOB_STATUS="success", MANAGER="kernelsu", MANAGERS_JSON=self.managers_file(tmp),
                TELEGRAM_BOT_TOKEN="t", TELEGRAM_CHAT_ID="1", SEND_ZIP="false",
            )
            args = (tmp / "args.txt").read_text()
            self.assertIn("KernelSU app: https://example.invalid/ksu\n", args)
            self.assertNotIn("g339c2ac7", args)

    def test_unknown_manager_commit_adds_no_suffix(self) -> None:
        with tempfile.TemporaryDirectory() as d:
            tmp = Path(d)
            self.make_release(tmp)
            (tmp / "release" / "manager-commit.txt").write_text("unknown\n")
            self.run_script(
                tmp, JOB_STATUS="success", MANAGER="kernelsu", MANAGERS_JSON=self.managers_file(tmp),
                TELEGRAM_BOT_TOKEN="t", TELEGRAM_CHAT_ID="1", SEND_ZIP="false",
            )
            self.assertIn("KernelSU app: https://example.invalid/ksu\n", (tmp / "args.txt").read_text())

    def test_failure_message_keeps_the_run_link_and_has_no_app_links(self) -> None:
        with tempfile.TemporaryDirectory() as d:
            tmp = Path(d)
            self.run_script(
                tmp, JOB_STATUS="failure",
                MANAGERS_JSON=self.managers_file(tmp), TELEGRAM_BOT_TOKEN="t", TELEGRAM_CHAT_ID="1",
            )
            args = (tmp / "args.txt").read_text()
            self.assertIn("example.invalid/run/1", args)
            self.assertNotIn(" app: ", args)

    def make_release(self, tmp: Path, size: int = 10) -> Path:
        release = tmp / "release"
        release.mkdir()
        (release / "kernel-release.txt").write_text("5.10.272-vertex-gabc-ab1\n")
        zip_path = release / "marble-aospa-shadedark-r62.zip"
        zip_path.write_bytes(b"x" * size)
        (release / "marble-aospa-shadedark-r62.zip.sha256").write_text("a" * 64 + "  marble-aospa-shadedark-r62.zip\n")
        return zip_path

    def test_success_sends_the_zip_as_a_document(self) -> None:
        with tempfile.TemporaryDirectory() as d:
            tmp = Path(d)
            zip_path = self.make_release(tmp)
            result = self.run_script(tmp, JOB_STATUS="success", TELEGRAM_BOT_TOKEN="123:SECRET", TELEGRAM_CHAT_ID="42")
            self.assertEqual(result.returncode, 0)
            args = (tmp / "args.txt").read_text()
            stdin = (tmp / "stdin.txt").read_text()
            self.assertIn(f'document=@"{zip_path}"', args)
            self.assertIn("--http1.1", args)
            self.assertIn("Expect:", args)
            self.assertIn("--speed-time", args)
            self.assertIn("Build succeeded: marble / aospa-shadedark / kernelsu", args)
            self.assertIn("sha256: <code>" + "a" * 64 + "</code>", args)
            self.assertIn("bot123:SECRET/sendDocument", stdin)
            self.assertNotIn("sendMessage", stdin)
            self.assertNotIn("SECRET", args)

    def test_success_message_shows_susfs_and_nomount_versions(self) -> None:
        with tempfile.TemporaryDirectory() as d:
            tmp = Path(d)
            release = self.make_release(tmp).parent
            (release / "susfs-version.txt").write_text('#define SUSFS_VERSION "v2.1.0"\n')
            (release / "susfs-commit.txt").write_text("0123456789abcdef0123456789abcdef01234567\n")
            (release / "nomount-version.txt").write_text("dev fedcba9876543210fedcba9876543210fedcba98\n")
            self.run_script(tmp, JOB_STATUS="success", MANAGERS_JSON=self.managers_file(tmp), TELEGRAM_BOT_TOKEN="t", TELEGRAM_CHAT_ID="1", SEND_ZIP="false")
            args = (tmp / "args.txt").read_text()
            self.assertIn("SUSFS: v2.1.0 (01234567)", args)
            self.assertIn("NoMount: dev (fedcba98)", args)

    def test_nomount_without_a_commit_shows_only_the_ref(self) -> None:
        with tempfile.TemporaryDirectory() as d:
            tmp = Path(d)
            release = self.make_release(tmp).parent
            (release / "nomount-version.txt").write_text("dev \n")
            self.run_script(tmp, JOB_STATUS="success", MANAGERS_JSON=self.managers_file(tmp), TELEGRAM_BOT_TOKEN="t", TELEGRAM_CHAT_ID="1", SEND_ZIP="false")
            args = (tmp / "args.txt").read_text()
            self.assertIn("NoMount: dev\n", args)
            self.assertNotIn("SUSFS:", args)

    def test_failure_message_has_no_susfs_or_nomount_lines(self) -> None:
        with tempfile.TemporaryDirectory() as d:
            tmp = Path(d)
            release = self.make_release(tmp).parent
            (release / "susfs-commit.txt").write_text("0123456789abcdef0123456789abcdef01234567\n")
            (release / "nomount-version.txt").write_text("dev\n")
            self.run_script(tmp, JOB_STATUS="failure", MANAGERS_JSON=self.managers_file(tmp), TELEGRAM_BOT_TOKEN="t", TELEGRAM_CHAT_ID="1")
            args = (tmp / "args.txt").read_text()
            self.assertNotIn("SUSFS:", args)
            self.assertNotIn("NoMount:", args)

    def test_failure_does_not_send_the_zip(self) -> None:
        with tempfile.TemporaryDirectory() as d:
            tmp = Path(d)
            self.make_release(tmp)
            self.run_script(tmp, JOB_STATUS="failure", TELEGRAM_BOT_TOKEN="t", TELEGRAM_CHAT_ID="1")
            self.assertNotIn("document=@", (tmp / "args.txt").read_text())
            self.assertIn("sendMessage", (tmp / "stdin.txt").read_text())

    def test_manager_version_from_the_build_replaces_the_commit(self) -> None:
        with tempfile.TemporaryDirectory() as d:
            tmp = Path(d)
            release = self.make_release(tmp).parent
            (release / "manager-commit.txt").write_text("kernelsu=" + "a" * 40 + ",kernelsu-next=" + "b" * 40 + "\n")
            (release / "manager-version.txt").write_text("kernelsu=32746,kernelsu-next=33757\n")
            self.run_script(
                tmp, JOB_STATUS="success", MANAGER="kernelsu,kernelsu-next", MANAGERS_JSON=self.managers_file(tmp),
                TELEGRAM_BOT_TOKEN="t", TELEGRAM_CHAT_ID="1", SEND_ZIP="false",
            )
            args = (tmp / "args.txt").read_text()
            self.assertIn("KernelSU app: https://example.invalid/ksu (32746)", args)
            self.assertIn("KernelSU-Next app: https://example.invalid/next (33757)", args)

    def test_single_manager_version_is_a_plain_number(self) -> None:
        with tempfile.TemporaryDirectory() as d:
            tmp = Path(d)
            release = self.make_release(tmp).parent
            (release / "manager-commit.txt").write_text("a" * 40 + "\n")
            (release / "manager-version.txt").write_text("33757\n")
            self.run_script(tmp, JOB_STATUS="success", MANAGER="kernelsu-next", MANAGERS_JSON=self.managers_file(tmp), TELEGRAM_BOT_TOKEN="t", TELEGRAM_CHAT_ID="1", SEND_ZIP="false")
            self.assertIn("KernelSU-Next app: https://example.invalid/next (33757)", (tmp / "args.txt").read_text())

    def test_empty_manager_version_omits_hash_fallback(self) -> None:
        with tempfile.TemporaryDirectory() as d:
            tmp = Path(d)
            release = self.make_release(tmp).parent
            (release / "manager-commit.txt").write_text("9041b540" + "a" * 32 + "\n")
            (release / "manager-version.txt").write_text("\n")
            self.run_script(tmp, JOB_STATUS="success", MANAGER="kernelsu", MANAGERS_JSON=self.managers_file(tmp), TELEGRAM_BOT_TOKEN="t", TELEGRAM_CHAT_ID="1", SEND_ZIP="false")
            args = (tmp / "args.txt").read_text()
            self.assertIn("KernelSU app: https://example.invalid/ksu\n", args)
            self.assertNotIn("g9041b540", args)

    def test_send_zip_false_sends_only_the_message(self) -> None:
        with tempfile.TemporaryDirectory() as d:
            tmp = Path(d)
            self.make_release(tmp)
            self.run_script(tmp, JOB_STATUS="success", SEND_ZIP="false", TELEGRAM_BOT_TOKEN="t", TELEGRAM_CHAT_ID="1")
            self.assertNotIn("document=@", (tmp / "args.txt").read_text())
            self.assertIn("sendMessage", (tmp / "stdin.txt").read_text())

    def test_empty_send_zip_variable_still_sends_the_zip(self) -> None:
        # An unset repository variable reaches the script as an empty string.
        with tempfile.TemporaryDirectory() as d:
            tmp = Path(d)
            self.make_release(tmp)
            self.run_script(tmp, JOB_STATUS="success", SEND_ZIP="", TELEGRAM_BOT_TOKEN="t", TELEGRAM_CHAT_ID="1")
            self.assertIn("document=@", (tmp / "args.txt").read_text())

    def test_oversized_zip_is_not_uploaded(self) -> None:
        with tempfile.TemporaryDirectory() as d:
            tmp = Path(d)
            self.make_release(tmp, size=2 * 1048576)
            self.run_script(tmp, JOB_STATUS="success", MAX_ZIP_BYTES="1048576", TELEGRAM_BOT_TOKEN="t", TELEGRAM_CHAT_ID="1")
            args = (tmp / "args.txt").read_text()
            self.assertNotIn("document=@", args)
            self.assertIn("too large for Telegram", args)
            self.assertIn("sendMessage", (tmp / "stdin.txt").read_text())

    def test_failed_upload_falls_back_to_the_text_message(self) -> None:
        with tempfile.TemporaryDirectory() as d:
            tmp = Path(d)
            self.make_release(tmp)
            result = self.run_script(
                tmp, JOB_STATUS="success", STUB_FAIL_ON="sendDocument", TELEGRAM_BOT_TOKEN="t", TELEGRAM_CHAT_ID="1"
            )
            self.assertEqual(result.returncode, 0)
            stdin = (tmp / "stdin.txt").read_text()
            self.assertIn("sendDocument", stdin)
            self.assertIn("sendMessage", stdin)
            self.assertIn("zip upload failed", result.stdout)

    def test_send_failure_never_fails_the_job(self) -> None:
        with tempfile.TemporaryDirectory() as d:
            result = self.run_script(
                Path(d), JOB_STATUS="success", TELEGRAM_BOT_TOKEN="t", TELEGRAM_CHAT_ID="1", STUB_EXIT="22"
            )
            self.assertEqual(result.returncode, 0)
            self.assertIn("::warning::", result.stdout)

    def test_several_chat_ids_each_get_the_message(self) -> None:
        with tempfile.TemporaryDirectory() as d:
            tmp = Path(d)
            result = self.run_script(
                tmp, JOB_STATUS="failure", TELEGRAM_BOT_TOKEN="t", TELEGRAM_CHAT_ID="111, @mychannel",
                MANAGERS_JSON=self.managers_file(tmp),
            )
            self.assertEqual(result.returncode, 0)
            args = (tmp / "args.txt").read_text()
            self.assertIn("chat_id=111", args)
            self.assertIn("chat_id=@mychannel", args)
            self.assertEqual((tmp / "stdin.txt").read_text().count("sendMessage"), 2)
            self.assertNotIn("111", result.stdout)

    def test_one_chat_id_is_unchanged(self) -> None:
        with tempfile.TemporaryDirectory() as d:
            tmp = Path(d)
            self.run_script(tmp, JOB_STATUS="failure", TELEGRAM_BOT_TOKEN="t", TELEGRAM_CHAT_ID="111", MANAGERS_JSON=self.managers_file(tmp))
            self.assertEqual((tmp / "stdin.txt").read_text().count("sendMessage"), 1)


    def test_topic_id_sent_for_messages_and_documents(self) -> None:
        with tempfile.TemporaryDirectory() as d:
            tmp = Path(d)
            self.make_release(tmp)
            result = self.run_script(
                tmp,
                JOB_STATUS="success",
                TELEGRAM_BOT_TOKEN="t",
                TELEGRAM_CHAT_ID="-100123456",
                TELEGRAM_TOPIC_ID="42",
            )
            self.assertEqual(result.returncode, 0)
            args = (tmp / "args.txt").read_text()
            self.assertIn("chat_id=-100123456", args)
            self.assertIn("message_thread_id=42", args)

            tmp2 = Path(d) / "msg"
            tmp2.mkdir()
            result2 = self.run_script(
                tmp2,
                JOB_STATUS="failure",
                TELEGRAM_BOT_TOKEN="t",
                TELEGRAM_CHAT_ID="-100123456:77",
            )
            self.assertEqual(result2.returncode, 0)
            args2 = (tmp2 / "args.txt").read_text()
            self.assertIn("chat_id=-100123456", args2)
            self.assertIn("message_thread_id=77", args2)

    def test_multi_chat_with_per_chat_topic_override(self) -> None:
        with tempfile.TemporaryDirectory() as d:
            tmp = Path(d)
            result = self.run_script(
                tmp,
                JOB_STATUS="failure",
                TELEGRAM_BOT_TOKEN="t",
                TELEGRAM_CHAT_ID="-100999:15, @mychannel",
                MANAGERS_JSON=self.managers_file(tmp),
            )
            self.assertEqual(result.returncode, 0)
            args = (tmp / "args.txt").read_text()
            self.assertIn("chat_id=-100999", args)
            self.assertIn("message_thread_id=15", args)
            self.assertIn("chat_id=@mychannel", args)
            self.assertEqual(args.count("message_thread_id="), 1)

    def test_pinned_susfs_kernelsu_version_is_reported_without_hash(self) -> None:
        with tempfile.TemporaryDirectory() as d:
            tmp = Path(d)
            rel = self.make_release(tmp).parent
            (rel / "susfs-version.txt").write_text('#define SUSFS_VERSION "v2.4.0"\n', encoding="utf-8")
            (rel / "susfs-commit.txt").write_text("45a057536ddba12fd59fb583a8f5375f83be703e\n", encoding="utf-8")
            (rel / "manager-susfs-commit.txt").write_text("019a3c0103a8f8d56675546016c4073d0fd18352\n", encoding="utf-8")
            (rel / "manager-susfs-version.txt").write_text("32598\n", encoding="utf-8")
            result = self.run_script(
                tmp,
                JOB_STATUS="success",
                SEND_ZIP="false",
                MANAGER="kernelsu",
                MANAGERS_JSON=self.managers_file(tmp),
                TELEGRAM_BOT_TOKEN="t",
                TELEGRAM_CHAT_ID="1",
            )
            self.assertEqual(result.returncode, 0)
            args = (tmp / "args.txt").read_text()
            self.assertIn("KernelSU (+SUSFS pin): 32598", args)
            self.assertNotIn("g019a3c01", args)

            # Without manager-susfs-version.txt, never fall back to a commit hash
            tmp2 = Path(d) / "no-pin-ver"
            tmp2.mkdir()
            rel2 = self.make_release(tmp2).parent
            (rel2 / "manager-susfs-commit.txt").write_text("019a3c0103a8f8d56675546016c4073d0fd18352\n", encoding="utf-8")
            result2 = self.run_script(
                tmp2,
                JOB_STATUS="success",
                SEND_ZIP="false",
                MANAGER="kernelsu",
                MANAGERS_JSON=self.managers_file(tmp2),
                TELEGRAM_BOT_TOKEN="t",
                TELEGRAM_CHAT_ID="1",
            )
            self.assertEqual(result2.returncode, 0)
            args2 = (tmp2 / "args.txt").read_text()
            self.assertNotIn("KernelSU (+SUSFS pin):", args2)
            self.assertNotIn("g019a3c01", args2)

            # In image-menu mode, menu.sh stores kernelsu-susfs=<num> in manager-version.txt
            tmp3 = Path(d) / "menu-pin-ver"
            tmp3.mkdir()
            rel3 = self.make_release(tmp3).parent
            (rel3 / "manager-version.txt").write_text(
                "kernelsu=32762,kernelsu-susfs=32598,kernelsu-next=33760\n",
                encoding="utf-8",
            )
            result3 = self.run_script(
                tmp3,
                JOB_STATUS="success",
                BUILD_SCOPE="image-menu",
                SEND_ZIP="false",
                MANAGER="kernelsu,kernelsu-next",
                MANAGERS_JSON=self.managers_file(tmp3),
                TELEGRAM_BOT_TOKEN="t",
                TELEGRAM_CHAT_ID="1",
            )
            self.assertEqual(result3.returncode, 0)
            args3 = (tmp3 / "args.txt").read_text()
            self.assertIn("KernelSU app: https://example.invalid/ksu (32762)", args3)
            self.assertIn("KernelSU-Next app: https://example.invalid/next (33760)", args3)
            self.assertIn("KernelSU (+SUSFS pin): 32598", args3)

    def test_extra_kconfig_is_reported_on_success(self) -> None:
        with tempfile.TemporaryDirectory() as d:
            tmp = Path(d)
            result = self.run_script(
                tmp,
                JOB_STATUS="success",
                SEND_ZIP="false",
                EXTRA_KCONFIG="bbr,\n  CONFIG_ZRAM_DEF_COMP_LZ4=y  ",
                MANAGERS_JSON=self.managers_file(tmp),
                TELEGRAM_BOT_TOKEN="t",
                TELEGRAM_CHAT_ID="1",
            )
            self.assertEqual(result.returncode, 0)
            args = (tmp / "args.txt").read_text()
            self.assertIn("Extra Kconfig: bbr, CONFIG_ZRAM_DEF_COMP_LZ4=y", args)

            tmp_empty = Path(d) / "empty"
            tmp_empty.mkdir()
            result_empty = self.run_script(
                tmp_empty,
                JOB_STATUS="success",
                SEND_ZIP="false",
                EXTRA_KCONFIG="   ",
                MANAGERS_JSON=self.managers_file(tmp_empty),
                TELEGRAM_BOT_TOKEN="t",
                TELEGRAM_CHAT_ID="1",
            )
            self.assertEqual(result_empty.returncode, 0)
            self.assertNotIn("Extra Kconfig:", (tmp_empty / "args.txt").read_text())

    def test_reports_kconfig_status_patches_build_stats_and_failure_excerpt(self) -> None:
        with tempfile.TemporaryDirectory() as d:
            tmp = Path(d)
            rel = tmp / "release"
            rel.mkdir()
            (rel / "extra-kconfig-status.txt").write_text("5/5 kept\n", encoding="utf-8")
            (rel / "custom-patches.txt").write_text(
                "common/001-a.patch\ncommon/002-b.patch\nmarble/003-c.patch\nmarble/004-d.patch\n",
                encoding="utf-8",
            )
            (rel / "build-stats.json").write_text(
                '{"summary": "duration `6m 15s` · ccache `81.2%` hit"}\n',
                encoding="utf-8",
            )
            (rel / "kernel-audit.json").write_text(
                '{"summary": "Image `37.50 MiB` · LTO=thin · CFI=y"}\n',
                encoding="utf-8",
            )
            (rel / "kernel-changelog.txt").write_text(
                "abc1234 arm64: fix something important\ndef5678 net: tune tcp bbr\n999aaaa sched: tweak energy model\n888bbbb mm: fourth commit omitted\n",
                encoding="utf-8",
            )
            result = self.run_script(
                tmp,
                JOB_STATUS="success",
                SEND_ZIP="false",
                EXTRA_KCONFIG="bbr",
                MANAGERS_JSON=self.managers_file(tmp),
                TELEGRAM_BOT_TOKEN="t",
                TELEGRAM_CHAT_ID="1",
            )
            self.assertEqual(result.returncode, 0)
            args = (tmp / "args.txt").read_text()
            self.assertIn("Extra Kconfig: bbr (5/5 kept)", args)
            self.assertIn("Patches: 001-a.patch, 002-b.patch, 003-c.patch (+1 more)", args)
            self.assertIn("Build: duration 6m 15s · ccache 81.2% hit", args)
            self.assertNotIn("`6m 15s`", args)
            self.assertNotIn("Audit:", args)
            self.assertNotIn("Changes:", args)

            tmp_fail = Path(d) / "fail"
            rel_fail = tmp_fail / "release"
            rel_fail.mkdir(parents=True)
            (rel_fail / "build-error-summary.txt").write_text(
                "fs/namespace.c:412:10: error: undeclared identifier\nmake: *** [Makefile:123: vmlinux] Error 1\n",
                encoding="utf-8",
            )
            res_fail = self.run_script(
                tmp_fail,
                JOB_STATUS="failure",
                SEND_ZIP="false",
                RUN_URL="https://github.com/o/r/actions/runs/77",
                MANAGERS_JSON=self.managers_file(tmp_fail),
                TELEGRAM_BOT_TOKEN="t",
                TELEGRAM_CHAT_ID="1",
            )
            self.assertEqual(res_fail.returncode, 0)
            fail_args = (tmp_fail / "args.txt").read_text()
            self.assertIn("Error:", fail_args)
            self.assertIn("fs/namespace.c:412:10: error: undeclared identifier", fail_args)

    def test_whitespace_and_newline_separated_chat_ids_are_split(self) -> None:
        with tempfile.TemporaryDirectory() as d:
            tmp = Path(d)
            (tmp / "release").mkdir()
            result = self.run_script(
                tmp,
                JOB_STATUS="success",
                SEND_ZIP="false",
                MANAGERS_JSON=self.managers_file(tmp),
                TELEGRAM_BOT_TOKEN="t",
                TELEGRAM_CHAT_ID="111111 -100222222:42\n@channel3",
            )
            self.assertEqual(result.returncode, 0)
            self.assertIn("Telegram chat 1", result.stdout)
            self.assertIn("Telegram chat 2", result.stdout)
            self.assertIn("Telegram chat 3", result.stdout)
            args = (tmp / "args.txt").read_text()
            self.assertIn("chat_id=111111", args)
            self.assertIn("chat_id=-100222222", args)
            self.assertIn("message_thread_id=42", args)
            self.assertIn("chat_id=@channel3", args)

    def test_started_status_sends_minimalist_start_message_with_buttons(self) -> None:
        with tempfile.TemporaryDirectory() as d:
            tmp = Path(d)
            # Even if stale release files exist, started must not attach ZIP or read uname/error.
            self.make_release(tmp)
            result = self.run_script(
                tmp,
                JOB_STATUS="started",
                WORKFLOW_NAME="Build Kernel AOSPA",
                BUILD_SCOPE="image-only",
                LTO="full",
                TOOLCHAIN="android-r596125",
                SUSFS_CHOICE="stable",
                NOMOUNT_CHOICE="stable",
                ENABLE_DROIDSPACES="true",
                EXTRA_KCONFIG="ntsync, mglru",
                SOURCE_REF="uvite-staging",
                TRIGGER_ACTOR="tekocheng",
                RUN_URL="https://github.com/tekocheng/kernel-builder/actions/runs/999",
                KERNEL_HUB_URL="https://tekocheng.github.io/kernel-builder/",
                TELEGRAM_TOPIC_MAP="aospa-shadedark=12,evolutionx=34",
                TELEGRAM_BOT_TOKEN="123:SECRET",
                TELEGRAM_CHAT_ID="-100999",
            )
            self.assertEqual(result.returncode, 0)
            args = (tmp / "args.txt").read_text()
            stdin = (tmp / "stdin.txt").read_text()
            self.assertIn("sendMessage", stdin)
            self.assertNotIn("sendDocument", stdin)
            self.assertNotIn("SECRET", args)
            self.assertIn("message_thread_id=12", args)
            self.assertIn("Build started: marble / aospa-shadedark / kernelsu", args)
            self.assertIn("Workflow: Build Kernel AOSPA (#62)", args)
            self.assertIn("Config: image-only · lto=full · android-r596125", args)
            self.assertIn("Features: SUSFS=stable · NoMount=stable · Droidspaces", args)
            self.assertIn("Extra Kconfig: ntsync, mglru", args)
            self.assertIn("Ref: <code>uvite-staging</code>", args)
            self.assertIn("Trigger: tekocheng", args)
            self.assertNotIn("uname:", args)
            self.assertNotIn("app:", args)
            self.assertNotIn("Error:", args)
            # Public supergroup/channel without TELEGRAM_ADMIN_CHAT_ID must NOT receive GitHub/Hub links.
            self.assertNotIn("Run Logs", args)
            self.assertNotIn("https://github.com/tekocheng/kernel-builder/actions/runs/999", args)
            self.assertNotIn("https://tekocheng.github.io/kernel-builder/", args)

            # Private admin target DOES receive Run Logs and Hub buttons.
            adm = tmp / "admin-start"
            adm.mkdir()
            self.make_release(adm)
            res_adm = self.run_script(
                adm,
                JOB_STATUS="started",
                WORKFLOW_NAME="Build Kernel AOSPA",
                BUILD_SCOPE="image-only",
                LTO="full",
                TOOLCHAIN="android-r596125",
                RUN_URL="https://github.com/tekocheng/kernel-builder/actions/runs/999",
                KERNEL_HUB_URL="https://tekocheng.github.io/kernel-builder/",
                TELEGRAM_BOT_TOKEN="123:SECRET",
                TELEGRAM_CHAT_ID="-100999",
                TELEGRAM_ADMIN_CHAT_ID="999ADMIN",
            )
            self.assertEqual(res_adm.returncode, 0)
            adm_args = (adm / "args.txt").read_text()
            self.assertIn("chat_id=999ADMIN", adm_args)
            self.assertIn("Run Logs", adm_args)
            self.assertIn("https://github.com/tekocheng/kernel-builder/actions/runs/999", adm_args)
            self.assertIn("Hub", adm_args)
            self.assertIn("https://tekocheng.github.io/kernel-builder/", adm_args)

    def test_started_status_respects_opt_out_and_inline_buttons_false_and_redacts_url_creds(self) -> None:
        with tempfile.TemporaryDirectory() as d:
            tmp = Path(d)
            result = self.run_script(
                tmp,
                JOB_STATUS="started",
                TELEGRAM_NOTIFY_START="false",
                TELEGRAM_BOT_TOKEN="t",
                TELEGRAM_CHAT_ID="111, 222",
            )
            self.assertEqual(result.returncode, 0)
            self.assertIn("start notification skipped", result.stdout)
            self.assertFalse((tmp / "args.txt").exists())

            tmp2 = Path(d) / "no-buttons"
            tmp2.mkdir()
            res2 = self.run_script(
                tmp2,
                JOB_STATUS="started",
                SUSFS_CHOICE="none",
                NOMOUNT_CHOICE="none",
                ENABLE_DROIDSPACES="false",
                SOURCE_REF="https://user:secretpass@github.com/org/repo#main",
                TELEGRAM_INLINE_BUTTONS="false",
                RUN_URL="https://github.com/tekocheng/kernel-builder/actions/runs/555",
                TELEGRAM_BOT_TOKEN="t",
                TELEGRAM_CHAT_ID="1",
            )
            self.assertEqual(res2.returncode, 0)
            args2 = (tmp2 / "args.txt").read_text()
            self.assertNotIn("Features:", args2)
            self.assertNotIn("reply_markup=", args2)
            self.assertNotIn("secretpass", args2)
            self.assertIn("Ref: <code>https://github.com/org/repo#main</code>", args2)
            self.assertIn("https://github.com/tekocheng/kernel-builder/actions/runs/555", args2)

    def test_all_build_workflows_wire_notify_build_start_action(self) -> None:
        action = ROOT / ".github" / "actions" / "notify-build-start" / "action.yml"
        self.assertTrue(action.is_file(), "Missing .github/actions/notify-build-start/action.yml")
        action_text = action.read_text(encoding="utf-8")
        self.assertIn("JOB_STATUS: started", action_text)
        self.assertIn("bash scripts/notify_telegram.sh", action_text)
        for wf_name in (
            "build-aospa.yml",
            "build-aosp.yml",
            "build-custom.yml",
            "build-pzqqt.yml",
            "auto-build.yml",
        ):
            wf_text = (ROOT / ".github" / "workflows" / wf_name).read_text(encoding="utf-8")
            self.assertEqual(
                wf_text.count("./.github/actions/notify-build-start"),
                1,
                f"{wf_name} should invoke ./.github/actions/notify-build-start exactly once",
            )
            self.assertIn("telegram_notify_start: ${{ vars.TELEGRAM_NOTIFY_START }}", wf_text)

    def test_multiline_topic_map_and_case_insensitive_booleans(self) -> None:
        with tempfile.TemporaryDirectory() as d:
            tmp = Path(d)
            self.make_release(tmp)
            result = self.run_script(
                tmp,
                JOB_STATUS="success",
                SOURCE="melt",
                SEND_ZIP="FALSE ",
                TELEGRAM_INLINE_BUTTONS=" FALSE",
                TELEGRAM_TOPIC_MAP="aospa-shadedark=12\nevolutionx=34\nmelt=56\n",
                TELEGRAM_BOT_TOKEN="t",
                TELEGRAM_CHAT_ID="-100999",
            )
            self.assertEqual(result.returncode, 0)
            args = (tmp / "args.txt").read_text()
            stdin = (tmp / "stdin.txt").read_text()
            self.assertIn("message_thread_id=56", args)
            self.assertNotIn("reply_markup=", args)
            self.assertNotIn("sendDocument", stdin)
            self.assertIn("sendMessage", stdin)

    def test_admin_chat_routing_keeps_public_channel_for_success_only(self) -> None:
        with tempfile.TemporaryDirectory() as d:
            tmp = Path(d)
            self.make_release(tmp)
            # Success -> public channel (TELEGRAM_CHAT_ID) with topic map + concise completion DM to admin
            res_ok = self.run_script(
                tmp,
                JOB_STATUS="success",
                SEND_ZIP="false",
                TELEGRAM_BOT_TOKEN="t",
                TELEGRAM_CHAT_ID="-100PUBLIC",
                TELEGRAM_ADMIN_CHAT_ID="999ADMIN",
                TELEGRAM_TOPIC_MAP="aospa-shadedark=12",
            )
            self.assertEqual(res_ok.returncode, 0)
            args_ok = (tmp / "args.txt").read_text()
            self.assertIn("chat_id=-100PUBLIC", args_ok)
            self.assertIn("message_thread_id=12", args_ok)
            self.assertIn("chat_id=999ADMIN", args_ok)
            self.assertIn("ZIP: <code>marble-aospa-shadedark-r62.zip</code>", args_ok)

            # Opt-out: TELEGRAM_ADMIN_NOTIFY_SUCCESS=false skips success DM to admin
            sub_optout = tmp / "success_no_admin_dm"
            sub_optout.mkdir()
            self.make_release(sub_optout)
            res_optout = self.run_script(
                sub_optout,
                JOB_STATUS="success",
                SEND_ZIP="false",
                TELEGRAM_BOT_TOKEN="t",
                TELEGRAM_CHAT_ID="-100PUBLIC",
                TELEGRAM_ADMIN_CHAT_ID="999ADMIN",
                TELEGRAM_ADMIN_NOTIFY_SUCCESS="false",
                TELEGRAM_TOPIC_MAP="aospa-shadedark=12",
            )
            self.assertEqual(res_optout.returncode, 0)
            args_optout = (sub_optout / "args.txt").read_text()
            self.assertIn("chat_id=-100PUBLIC", args_optout)
            self.assertNotIn("999ADMIN", args_optout)

            # Started & failure -> admin chat only, without leaking public topic ID
            for status in ("started", "failure"):
                sub = tmp / status
                sub.mkdir()
                res = self.run_script(
                    sub,
                    JOB_STATUS=status,
                    TELEGRAM_BOT_TOKEN="t",
                    TELEGRAM_CHAT_ID="-100PUBLIC",
                    TELEGRAM_ADMIN_CHAT_ID="999ADMIN",
                    TELEGRAM_TOPIC_ID="42",
                    TELEGRAM_TOPIC_MAP="aospa-shadedark=12",
                )
                self.assertEqual(res.returncode, 0)
                sub_args = (sub / "args.txt").read_text()
                self.assertIn("chat_id=999ADMIN", sub_args)
                self.assertNotIn("-100PUBLIC", sub_args)
                self.assertNotIn("message_thread_id=", sub_args)

    def test_html_escaping_hashtags_and_auto_pin_on_success(self) -> None:
        with tempfile.TemporaryDirectory() as d:
            tmp = Path(d)
            rel = self.make_release(tmp).parent
            (rel / "susfs-version.txt").write_text('#define SUSFS_VERSION "v2.4.0"\n', encoding="utf-8")
            (rel / "nomount-version.txt").write_text("v2.3.1 dcd77d03\n", encoding="utf-8")
            (rel / "droidspaces-version.txt").write_text("kabi-6_7_8\n", encoding="utf-8")
            res = self.run_script(
                tmp,
                JOB_STATUS="success",
                SOURCE="melt",
                MANAGER="kernelsu",
                EXTRA_KCONFIG="ntsync, mglru, CONFIG_FOO=y",
                MANAGERS_JSON=self.managers_file(tmp),
                TELEGRAM_BOT_TOKEN="t",
                TELEGRAM_CHAT_ID="@mychannel",
                STUB_RESPONSE='{"ok":true,"result":{"message_id":777}}',
            )
            self.assertEqual(res.returncode, 0)
            args = (tmp / "args.txt").read_text()
            stdin = (tmp / "stdin.txt").read_text()
            self.assertIn("parse_mode=HTML", args)
            self.assertIn("#marble #melt #hyperos #ksu #susfs #nomount #droidspaces #ntsync #mglru", args)
            self.assertNotIn("#config_foo", args.lower())
            self.assertIn("pinChatMessage", stdin)
            self.assertIn("message_id=777", args)
            self.assertIn("disable_notification=true", args)

            # Opt-out: TELEGRAM_AUTO_PIN=false & TELEGRAM_HASHTAGS=false
            sub = tmp / "optout"
            sub.mkdir()
            self.make_release(sub)
            res2 = self.run_script(
                sub,
                JOB_STATUS="success",
                SEND_ZIP="false",
                TELEGRAM_AUTO_PIN="false",
                TELEGRAM_HASHTAGS="false",
                MANAGERS_JSON=self.managers_file(sub),
                TELEGRAM_BOT_TOKEN="t",
                TELEGRAM_CHAT_ID="@mychannel",
                STUB_RESPONSE='{"ok":true,"result":{"message_id":888}}',
            )
            self.assertEqual(res2.returncode, 0)
            self.assertNotIn("pinChatMessage", (sub / "stdin.txt").read_text())
            self.assertNotIn("#marble", (sub / "args.txt").read_text())

            # Failure HTML-escapes < & > and never pins
            sub_fail = tmp / "fail_html"
            rel_fail = sub_fail / "release"
            rel_fail.mkdir(parents=True)
            (rel_fail / "build-error-summary.txt").write_text("error: expected <int> & >0\n", encoding="utf-8")
            res3 = self.run_script(
                sub_fail,
                JOB_STATUS="failure",
                TELEGRAM_BOT_TOKEN="t",
                TELEGRAM_CHAT_ID="1",
                STUB_RESPONSE='{"ok":true,"result":{"message_id":999}}',
            )
            self.assertEqual(res3.returncode, 0)
            fail_args = (sub_fail / "args.txt").read_text()
            self.assertIn("<pre>error: expected &lt;int&gt; &amp; &gt;0</pre>", fail_args)
            self.assertNotIn("pinChatMessage", (sub_fail / "stdin.txt").read_text())

    def test_gh_http_send_telegram_text_prefers_admin_chat_id(self) -> None:
        import urllib.request
        from unittest import mock
        import scripts.gh_http as gh_http

        captured = []

        class FakeResp:
            status = 200
            def __enter__(self): return self
            def __exit__(self, *a): return False

        def fake_urlopen(req, timeout=20):
            captured.append(req.data.decode("utf-8"))
            return FakeResp()

        with mock.patch.dict(os.environ, {"TELEGRAM_ADMIN_CHAT_ID": "555ADMIN"}, clear=False):
            with mock.patch.object(urllib.request, "urlopen", side_effect=fake_urlopen):
                sent = gh_http.send_telegram_text("tok", "-100PUBLIC", "CI alert", default_topic="42")
        self.assertEqual(sent, 1)
        self.assertEqual(len(captured), 1)
        self.assertIn("chat_id=555ADMIN", captured[0])
        self.assertNotIn("PUBLIC", captured[0])
        self.assertNotIn("message_thread_id", captured[0])

    def test_audit_regressions_admin_only_topic_dedupe_and_finalize_wiring(self) -> None:
        # 1. Admin-only setup (TELEGRAM_CHAT_ID empty, TELEGRAM_ADMIN_CHAT_ID set) must still deliver success DM.
        with tempfile.TemporaryDirectory() as d:
            tmp = Path(d)
            self.make_release(tmp)
            res = self.run_script(
                tmp,
                JOB_STATUS="success",
                TELEGRAM_BOT_TOKEN="t",
                TELEGRAM_CHAT_ID="",
                TELEGRAM_ADMIN_CHAT_ID="777ADMIN",
                RUN_URL="https://github.com/o/r/actions/runs/88",
            )
            self.assertEqual(res.returncode, 0)
            args = (tmp / "args.txt").read_text()
            self.assertIn("chat_id=777ADMIN", args)
            self.assertIn("Run Logs", args)

            # 2. Same supergroup with different forum topics must NOT dedupe the admin DM.
            sub = tmp / "same-group-diff-topic"
            sub.mkdir()
            self.make_release(sub)
            res2 = self.run_script(
                sub,
                JOB_STATUS="success",
                SEND_ZIP="false",
                TELEGRAM_BOT_TOKEN="t",
                TELEGRAM_CHAT_ID="-100555:10",
                TELEGRAM_ADMIN_CHAT_ID="-100555:99",
            )
            self.assertEqual(res2.returncode, 0)
            args2 = (sub / "args.txt").read_text()
            self.assertIn("message_thread_id=10", args2)
            self.assertIn("message_thread_id=99", args2)

        # 3. All 5 build workflows wire telegram_admin_notify_success into finalize-build.
        for wf_name in ("build-aospa.yml", "build-aosp.yml", "build-custom.yml", "build-pzqqt.yml", "auto-build.yml"):
            text = (ROOT / ".github" / "workflows" / wf_name).read_text(encoding="utf-8")
            self.assertEqual(
                text.count("telegram_admin_notify_success:"),
                text.count("uses: ./.github/actions/finalize-build"),
                f"{wf_name} must pass telegram_admin_notify_success on every finalize-build call",
            )

    def test_regression_guard_sent_only_to_admin_dm_never_public_channel(self) -> None:
        with tempfile.TemporaryDirectory() as d:
            tmp = Path(d)
            self.make_release(tmp)
            (tmp / "release" / "regression-guard.txt").write_text(
                "Regression guard vs marble-aospa-r10:\n"
                "- aospa-shadedark/kernelsu: Image 43.00 MiB (+3.00 MiB) | Config +1/-1\n"
                "WARN: aospa-shadedark/kernelsu: Feature dropped: CONFIG_NTSYNC (was y)\n",
                encoding="utf-8",
            )
            res = self.run_script(
                tmp,
                JOB_STATUS="success",
                SEND_ZIP="false",
                TELEGRAM_BOT_TOKEN="t",
                TELEGRAM_CHAT_ID="@publicchannel",
                TELEGRAM_ADMIN_CHAT_ID="999ADMIN",
                TELEGRAM_AUTO_PIN="false",
                RUN_URL="https://github.com/o/r/actions/runs/99",
            )
            self.assertEqual(res.returncode, 0)
            args_text = (tmp / "args.txt").read_text(encoding="utf-8")
            # Split curl invocations by chat_id parameter
            calls = args_text.split("chat_id=")
            pub_calls = [c for c in calls if c.startswith("@publicchannel")]
            adm_calls = [c for c in calls if c.startswith("999ADMIN")]
            self.assertTrue(pub_calls, args_text)
            self.assertTrue(adm_calls, args_text)
            for pc in pub_calls:
                self.assertNotIn("Regression guard", pc)
                self.assertNotIn("CONFIG_NTSYNC", pc)
            self.assertIn("Regression guard vs marble-aospa-r10:", adm_calls[0])
            self.assertIn("Feature dropped: CONFIG_NTSYNC (was y)", adm_calls[0])

    def test_autofix_report_sent_only_to_admin_dm_never_public_channel(self) -> None:
        with tempfile.TemporaryDirectory() as d:
            tmp = Path(d)
            self.make_release(tmp)
            (tmp / "release" / "autofix-report.txt").write_text(
                "KernelSU auto-sync: switched official KernelSU aaaa11112222 -> bbbb33334444 to match 10_enable_susfs_for_ksu.patch\n"
                "Kconfig auto-heal: enabled CONFIG_TCP_CONG_ADVANCED=y for dropped CONFIG_TCP_CONG_BBR\n",
                encoding="utf-8",
            )
            res = self.run_script(
                tmp,
                JOB_STATUS="success",
                SEND_ZIP="false",
                TELEGRAM_BOT_TOKEN="t",
                TELEGRAM_CHAT_ID="@publicchannel",
                TELEGRAM_ADMIN_CHAT_ID="999ADMIN",
                TELEGRAM_AUTO_PIN="false",
                RUN_URL="https://github.com/o/r/actions/runs/100",
            )
            self.assertEqual(res.returncode, 0)
            args_text = (tmp / "args.txt").read_text(encoding="utf-8")
            calls = args_text.split("chat_id=")
            pub_calls = [c for c in calls if c.startswith("@publicchannel")]
            adm_calls = [c for c in calls if c.startswith("999ADMIN")]
            self.assertTrue(pub_calls, args_text)
            self.assertTrue(adm_calls, args_text)
            for pc in pub_calls:
                self.assertNotIn("Auto-fix:", pc)
                self.assertNotIn("KernelSU auto-sync", pc)
            self.assertIn("Auto-fix: KernelSU auto-sync:", adm_calls[0])
            self.assertIn("Auto-fix: Kconfig auto-heal:", adm_calls[0])

    def test_quality_gate_failure_holds_public_channel_and_alerts_admin_only(self) -> None:
        with tempfile.TemporaryDirectory() as d:
            tmp = Path(d)
            self.make_release(tmp)
            (tmp / "release" / "quality-gate.txt").write_text(
                "Quality gate BLOCKED public release (held as draft / admin only):\n"
                "- FAIL: Kernel Image size 110.00 MiB exceeds hard boot budget (96 MiB)\n",
                encoding="utf-8",
            )
            res = self.run_script(
                tmp,
                JOB_STATUS="success",
                SEND_ZIP="true",
                QUALITY_GATE_PASSED="false",
                TELEGRAM_BOT_TOKEN="t",
                TELEGRAM_CHAT_ID="@publicchannel",
                TELEGRAM_ADMIN_CHAT_ID="999ADMIN",
                TELEGRAM_AUTO_PIN="false",
                RUN_URL="https://github.com/o/r/actions/runs/101",
            )
            self.assertEqual(res.returncode, 0)
            args_text = (tmp / "args.txt").read_text(encoding="utf-8")
            calls = args_text.split("chat_id=")
            pub_calls = [c for c in calls if c.startswith("@publicchannel")]
            adm_calls = [c for c in calls if c.startswith("999ADMIN")]
            self.assertEqual(pub_calls, [], "Public channel MUST NOT receive quality-gate-failed builds")
            self.assertTrue(adm_calls, args_text)
            self.assertIn("Quality gate BLOCKED public release", adm_calls[0])

    def test_beta_channel_routes_only_to_beta_or_admin_never_public_channel(self) -> None:
        with tempfile.TemporaryDirectory() as d:
            tmp = Path(d)
            self.make_release(tmp)
            res = self.run_script(
                tmp,
                JOB_STATUS="success",
                SEND_ZIP="false",
                RELEASE_CHANNEL="beta",
                TELEGRAM_BOT_TOKEN="t",
                TELEGRAM_CHAT_ID="@publicchannel",
                TELEGRAM_BETA_CHAT_ID="@betachannel",
                TELEGRAM_ADMIN_CHAT_ID="999ADMIN",
                TELEGRAM_AUTO_PIN="false",
            )
            self.assertEqual(res.returncode, 0)
            args_text = (tmp / "args.txt").read_text(encoding="utf-8")
            calls = args_text.split("chat_id=")
            pub_calls = [c for c in calls if c.startswith("@publicchannel")]
            beta_calls = [c for c in calls if c.startswith("@betachannel")]
            self.assertEqual(pub_calls, [], "Beta build must never upload to public channel")
            self.assertTrue(beta_calls, args_text)

    def test_promote_only_uploads_zip_only_to_admin_dm_with_promote_button(self) -> None:
        with tempfile.TemporaryDirectory() as d:
            tmp = Path(d)
            self.make_release(tmp)
            res = self.run_script(
                tmp,
                JOB_STATUS="success",
                SEND_ZIP="true",
                TELEGRAM_PROMOTE_ONLY="true",
                RELEASE_TAG="marble-aospa-r45",
                REPO_URL="https://github.com/tekocheng/kernel-builder",
                RUN_URL="https://github.com/tekocheng/kernel-builder/actions/runs/999",
                TELEGRAM_BOT_TOKEN="t",
                TELEGRAM_CHAT_ID="@publicchannel",
                TELEGRAM_ADMIN_CHAT_ID="999ADMIN",
                TELEGRAM_AUTO_PIN="true",
            )
            self.assertEqual(res.returncode, 0, res.stderr)
            args_text = (tmp / "args.txt").read_text(encoding="utf-8")
            calls = args_text.split("chat_id=")
            pub_calls = [c for c in calls if c.startswith("@publicchannel")]
            adm_calls = [c for c in calls if c.startswith("999ADMIN")]
            self.assertEqual(pub_calls, [], "Promote-only build must NEVER touch public channel")
            self.assertEqual(len(adm_calls), 1, f"Expected exactly 1 ZIP upload DM to admin (no dup DM): {args_text}")
            self.assertIn("document=@", adm_calls[0])
            self.assertIn("Promote to Public", adm_calls[0])
            self.assertIn("promote:ask:marble-aospa-r45", adm_calls[0])
            self.assertIn("marble-aospa-r45", adm_calls[0])

    def test_promote_only_without_admin_chat_id_never_leaks_to_public(self) -> None:
        with tempfile.TemporaryDirectory() as d:
            tmp = Path(d)
            self.make_release(tmp)
            res = self.run_script(
                tmp,
                JOB_STATUS="success",
                SEND_ZIP="true",
                TELEGRAM_PROMOTE_ONLY="true",
                RELEASE_TAG="marble-aospa-r45",
                TELEGRAM_BOT_TOKEN="t",
                TELEGRAM_CHAT_ID="@publicchannel",
                TELEGRAM_ADMIN_CHAT_ID="",
            )
            self.assertEqual(res.returncode, 0, res.stderr)
            self.assertFalse((tmp / "args.txt").exists(), "Must not call Telegram API when admin ID is missing")

    def test_manager_tags_shown_for_single_and_multi_builds(self) -> None:
        with tempfile.TemporaryDirectory() as d:
            tmp = Path(d)
            rel = self.make_release(tmp).parent
            (rel / "manager-tag.txt").write_text("v3.3.2\n", encoding="utf-8")
            (rel / "manager-version.txt").write_text("32767\n", encoding="utf-8")
            res = self.run_script(
                tmp,
                JOB_STATUS="success",
                SEND_ZIP="false",
                MANAGER="kernelsu",
                MANAGERS_JSON=self.managers_file(tmp),
                TELEGRAM_BOT_TOKEN="t",
                TELEGRAM_CHAT_ID="1",
            )
            self.assertEqual(res.returncode, 0, res.stderr)
            self.assertIn("KernelSU app: https://example.invalid/ksu (v3.3.2 · 32767)", (tmp / "args.txt").read_text())

            multi = Path(d) / "multi"
            multi.mkdir()
            m_rel = self.make_release(multi).parent
            m_cfg = multi / "managers.json"
            m_cfg.write_text(
                json.dumps(
                    {
                        "kernelsu-next": {"display": "KernelSU-Next", "repo": "o/next", "apk": "https://t.me/ksunext_ci"},
                        "sukisu-nova": {"display": "SukiSU Nova", "repo": "o/nova", "apk": "https://t.me/Sukiksu/7114"},
                    }
                ),
                encoding="utf-8",
            )
            (m_rel / "manager-tag.txt").write_text(
                "kernelsu-next=v1.0.9,sukisu-nova=v3.2.0,sukisu-nova-susfs=v3.1.0\n",
                encoding="utf-8",
            )
            (m_rel / "manager-version.txt").write_text(
                "kernelsu-next=33764,sukisu-nova=35192,sukisu-nova-susfs=30007\n",
                encoding="utf-8",
            )
            res2 = self.run_script(
                multi,
                JOB_STATUS="success",
                BUILD_SCOPE="image-menu",
                SEND_ZIP="false",
                MANAGER="kernelsu-next,sukisu-nova",
                MANAGERS_JSON=str(m_cfg),
                TELEGRAM_BOT_TOKEN="t",
                TELEGRAM_CHAT_ID="1",
            )
            self.assertEqual(res2.returncode, 0, res2.stderr)
            args2 = (multi / "args.txt").read_text()
            self.assertIn("KernelSU-Next app: https://t.me/ksunext_ci (v1.0.9 · 33764)", args2)
            self.assertIn("SukiSU Nova app: https://t.me/Sukiksu/7114 (v3.2.0 · 35192)", args2)
            self.assertIn("SukiSU Nova (+SUSFS pin): v3.1.0 · 30007", args2)

    def test_failure_notification_attaches_diagnosis_and_one_tap_recovery_buttons(self) -> None:
        with tempfile.TemporaryDirectory() as d:
            tmp = Path(d)
            rel = tmp / "release"
            rel.mkdir()
            (rel / "build-error-summary.txt").write_text("SUSFS patch conflicted\n", encoding="utf-8")
            (rel / "build-diagnosis.json").write_text(
                json.dumps(
                    {
                        "category": "SUSFS_CONFLICT",
                        "label": "SUSFS Patch Conflict",
                        "hint": "SUSFS patch or config conflicted with this kernel tree.",
                        "actions": [
                            {"label": "Retry SUSFS=stable", "code": "sus_s"},
                            {"label": "Retry No SUSFS", "code": "sus_0"},
                        ],
                    }
                ),
                encoding="utf-8",
            )
            res = self.run_script(
                tmp,
                JOB_STATUS="failure",
                RUN_ID="777888",
                RUN_URL="https://github.com/tekocheng/kernel-builder/actions/runs/777888",
                TELEGRAM_BOT_TOKEN="t",
                TELEGRAM_CHAT_ID="@publicchannel",
                TELEGRAM_ADMIN_CHAT_ID="999ADMIN",
            )
            self.assertEqual(res.returncode, 0, res.stderr)
            args = (tmp / "args.txt").read_text(encoding="utf-8")
            self.assertNotIn("@publicchannel", args)
            self.assertIn("Diagnosis: <b>SUSFS Patch Conflict</b>", args)
            self.assertIn("fix:sus_s:777888", args)
            self.assertIn("fix:sus_0:777888", args)


if __name__ == "__main__":
    unittest.main()
