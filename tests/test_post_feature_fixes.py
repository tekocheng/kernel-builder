import contextlib
import io
import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import sys

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT / "scripts") not in sys.path:
    sys.path.insert(0, str(ROOT / "scripts"))

import auto_retry_run  # noqa: E402
import diff_release_audit  # noqa: E402
import gh_http  # noqa: E402
import manage_device  # noqa: E402
import manage_kernel_source  # noqa: E402
import preflight_check  # noqa: E402


def run_node_json(expr: str):
    script = (
        f"const hub = require({json.dumps(str(ROOT / 'docs' / 'app.js'))});\n"
        f"const result = (() => {{ {expr} }})();\n"
        "process.stdout.write(JSON.stringify(result));\n"
    )
    proc = subprocess.run(["node", "-e", script], capture_output=True, text=True, check=False)
    if proc.returncode != 0:
        raise AssertionError(f"Node script failed ({proc.returncode}): {proc.stderr}\n{proc.stdout}")
    return json.loads(proc.stdout)


def run_worker_json(expr: str):
    worker_url = (ROOT / "bot" / "worker.js").as_uri()
    script = (
        f"import * as w from {json.dumps(worker_url)};\n"
        f"const result = await (async () => {{ {expr} }})();\n"
        "process.stdout.write(JSON.stringify(result));\n"
    )
    proc = subprocess.run(["node", "--input-type=module", "-e", script], capture_output=True, text=True, check=False)
    if proc.returncode != 0:
        raise AssertionError(f"Worker script failed ({proc.returncode}): {proc.stderr}\n{proc.stdout}")
    return json.loads(proc.stdout)


class TestPostFeatureAuditFixes(unittest.TestCase):
    def test_create_auto_pr_detects_untracked_new_files(self):
        script_txt = (ROOT / "scripts" / "create_auto_pr.sh").read_text(encoding="utf-8")
        self.assertIn("git status --porcelain --", script_txt)
        self.assertNotIn("if git diff --quiet --", script_txt)

        # Functional test: verify porcelain check detects a brand-new untracked file
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp) / "repo"
            repo.mkdir()
            subprocess.run(["git", "-C", str(repo), "init", "-q"], check=True)
            subprocess.run(["git", "-C", str(repo), "config", "user.name", "t"], check=True)
            subprocess.run(["git", "-C", str(repo), "config", "user.email", "t@e.com"], check=True)
            (repo / "README.md").write_text("hi\n", encoding="utf-8")
            subprocess.run(["git", "-C", str(repo), "add", "README.md"], check=True)
            subprocess.run(["git", "-C", str(repo), "commit", "-q", "-m", "init"], check=True)

            # Create an untracked file only
            new_file = repo / "new-device.env"
            new_file.write_text("ARCH=arm64\n", encoding="utf-8")
            porcelain = subprocess.run(
                ["git", "-C", str(repo), "status", "--porcelain", "--", "new-device.env"],
                capture_output=True,
                text=True,
                check=True,
            ).stdout.strip()
            self.assertIn("new-device.env", porcelain)

    def test_preflight_refuses_public_telegram_chat_fallback(self):
        preflight_wf = (ROOT / ".github" / "workflows" / "preflight.yml").read_text(encoding="utf-8")
        autobuild_wf = (ROOT / ".github" / "workflows" / "auto-build.yml").read_text(encoding="utf-8")
        self.assertNotIn("TELEGRAM_CHAT_ID:", preflight_wf)
        # Ensure Pre-flight step in auto-build.yml does not pass TELEGRAM_CHAT_ID
        pf_block = autobuild_wf.split("- name: Pre-flight patch & Kconfig guard", 1)[1].split("- name: Configure runner", 1)[0]
        self.assertNotIn("TELEGRAM_CHAT_ID:", pf_block)

        sent = []
        with mock.patch.object(preflight_check, "run_preflight") as mock_run, \
             mock.patch.object(preflight_check.gh_http, "send_telegram_text", side_effect=lambda *a, **kw: sent.append((a, kw))):
            mock_run.return_value = {
                "ok": False,
                "device": "marble",
                "source": "evolutionx",
                "ref": "main",
                "head": "abc",
                "susfs": "latest",
                "kconfig": {"status": "error", "detail": "bad"},
                "patches": [],
                "susfs_result": {"status": "skipped", "detail": "none"},
                "errors": ["bad"],
                "warnings": [],
            }
            buf = io.StringIO()
            with mock.patch.dict(
                os.environ,
                {"TELEGRAM_BOT_TOKEN": "123:TOK", "TELEGRAM_CHAT_ID": "-100999", "TELEGRAM_ADMIN_CHAT_ID": ""},
                clear=False,
            ), contextlib.redirect_stdout(buf):
                rc = preflight_check.main(["--source", "evolutionx", "--notify-telegram", "--soft-fail"])
        self.assertEqual(rc, 0)
        self.assertEqual(sent, [], "Must never fall back to public TELEGRAM_CHAT_ID")
        self.assertIn("TELEGRAM_ADMIN_CHAT_ID", buf.getvalue())

    def test_preflight_prefers_target_branch_susfs_patch(self):
        src = (ROOT / "scripts" / "preflight_check.py").read_text(encoding="utf-8")
        self.assertIn('f"50_add_susfs_in_{target_branch}.patch"', src)
        self.assertNotIn('"50_add_susfs_in_gki-android12-5.10.patch"', src)

    def test_add_device_normalizes_branch_and_syncs_both_hub_selects(self):
        wf = (ROOT / ".github" / "workflows" / "add-device.yml").read_text(encoding="utf-8")
        self.assertIn('clean_code="$(printf \'%s\' "${IN_CODENAME}"', wf)
        self.assertIn('--branch "feat/add-device-${clean_code}"', wf)

        with tempfile.TemporaryDirectory() as tmp:
            idx = Path(tmp) / "index.html"
            idx.write_text(
                (ROOT / "docs" / "index.html").read_text(encoding="utf-8"),
                encoding="utf-8",
            )
            changed = manage_device._sync_hub_device_select(idx, "peridot")
            self.assertTrue(changed)
            updated = idx.read_text(encoding="utf-8")
            # Both #cmp-device and #wiz-device must contain peridot
            self.assertEqual(updated.count('<option value="peridot">peridot</option>'), 2)

    def test_hub_uname_date_not_sha_and_kmi_skipped_label(self):
        res = run_node_json(
            """
            return {
              dateUname: hub.parseWizardUname("5.10.226-android12-9-20260412"),
              explicitDigitSha: hub.parseWizardUname("5.10.226-calcite-g12345678"),
              hexSha: hub.parseWizardUname("5.10.226-calcite-deadbeef"),
              kmiOk: hub.formatKmiStatusLabel({ status: "ok", changedCount: 0, removedCount: 0 }),
              kmiSkipped: hub.formatKmiStatusLabel({ status: "skipped", changedCount: 0, removedCount: 0 }),
              kmiMismatch: hub.formatKmiStatusLabel({ status: "mismatch", changedCount: 2, removedCount: 0 }),
              kmiNone: hub.formatKmiStatusLabel(null),
              metrics: hub.parseBuildMetrics({
                tag_name: "evo-1",
                body: "",
                assets: [
                  { name: "restore-boot-marble.zip", size: 1048576 },
                  { name: "EvoX-marble-KSUN.zip", size: 20971520 },
                ],
              }),
            };
            """
        )
        self.assertEqual(res["dateUname"]["commitSha"], "")
        self.assertEqual(res["explicitDigitSha"]["commitSha"], "12345678")
        self.assertEqual(res["hexSha"]["commitSha"], "deadbeef")
        self.assertEqual(res["kmiOk"], "KMI OK")
        self.assertEqual(res["kmiSkipped"], "KMI SKIPPED")
        self.assertEqual(res["kmiMismatch"], "KMI MISMATCH")
        self.assertEqual(res["kmiNone"], "KMI N/A")
        self.assertEqual(res["metrics"]["zipMiB"], 20.0)

    def test_diff_audit_skips_restore_boot_zip(self):
        with tempfile.TemporaryDirectory() as tmp:
            art = Path(tmp) / "art"
            art.mkdir()
            manifest = {
                "device": {"key": "marble"},
                "source": {"key": "evolutionx"},
                "manager": {"key": "kernelsu-next"},
                "build": {"audit": {"image_size_bytes": 20_000_000}},
                "artifacts": [
                    {"name": "restore-boot-marble.zip", "size_bytes": 1_000_000},
                    {"name": "EvoX-marble-KSUN.zip", "size_bytes": 22_000_000},
                ],
            }
            (art / "build-manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
            snap = diff_release_audit.collect_audit_snapshot(art)
            self.assertEqual(len(snap["entries"]), 1)
            self.assertEqual(snap["entries"][0]["zip_name"], "EvoX-marble-KSUN.zip")
            self.assertEqual(snap["entries"][0]["zip_size_bytes"], 22_000_000)

    def test_worker_preflight_device_and_restore_zip_filtering(self):
        res = run_worker_json(
            """
            const badDev = w.parsePreflightCommand("evolutionx device=unknown_phone");
            const goodDev = w.parsePreflightCommand("evolutionx device=marble");
            const rb = w.summarizeRollbackCandidates(
              [
                {
                  tag_name: "restore-only-r1",
                  name: "Restore only",
                  published_at: "2026-04-12T10:00:00Z",
                  assets: [{ name: "restore-boot-marble.zip", size: 1000 }],
                },
                {
                  tag_name: "evo-r2",
                  name: "Evolution X r2",
                  published_at: "2026-04-12T10:00:00Z",
                  assets: [
                    { name: "restore-boot-marble.zip", size: 1000 },
                    { name: "EvoX-marble-KSUN.zip", size: 22000000 },
                  ],
                },
              ],
              "tekocheng/kernel-builder",
              ""
            );
            const diff = w.formatReleaseDiff(
              {
                tag_name: "evo-r1",
                body: '<!-- release-audit: {"source":"evolutionx","entries":[{"key":"evolutionx/ksun","image_size_bytes":20971520}]} -->',
                assets: [
                  { name: "restore-boot-marble.zip", size: 1048576 },
                  { name: "EvoX-r1.zip", size: 20971520 },
                ],
              },
              {
                tag_name: "evo-r2",
                body: '<!-- release-audit: {"source":"evolutionx","entries":[{"key":"evolutionx/ksun","image_size_bytes":20971520}]} -->',
                assets: [
                  { name: "restore-boot-marble.zip", size: 1048576 },
                  { name: "EvoX-r2.zip", size: 22020096 },
                ],
              },
              "tekocheng/kernel-builder"
            );
            return { badDev, goodDev, rbText: rb.text, diffText: diff.text };
            """
        )
        self.assertIn("Unknown device", res["badDev"]["error"])
        self.assertEqual(res["goodDev"]["inputs"]["device"], "marble")
        self.assertNotIn("restore-only-r1", res["rbText"])
        self.assertIn("evo-r2", res["rbText"])
        self.assertIn("1 ZIP", res["rbText"])
        self.assertIn("20.0 MiB -&gt; 21.0 MiB", res["diffText"])

    def test_manage_kernel_source_syncs_preflight_workflow(self):
        src = (ROOT / "scripts" / "manage_kernel_source.py").read_text(encoding="utf-8")
        self.assertIn('"preflight.yml"', src)
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "config").mkdir(parents=True)
            (root / ".github" / "workflows").mkdir(parents=True)
            (root / "bot").mkdir(parents=True)
            for cfg in ("sources.json", "toolchains.json"):
                (root / "config" / cfg).write_text(
                    (ROOT / "config" / cfg).read_text(encoding="utf-8"),
                    encoding="utf-8",
                )
            for wf in ("build-aosp.yml", "auto-build.yml", "dry-run.yml", "preflight.yml"):
                (root / ".github" / "workflows" / wf).write_text(
                    (ROOT / ".github" / "workflows" / wf).read_text(encoding="utf-8"),
                    encoding="utf-8",
                )
            (root / "bot" / "worker.js").write_text(
                (ROOT / "bot" / "worker.js").read_text(encoding="utf-8"),
                encoding="utf-8",
            )
            res = manage_kernel_source.add_or_update_source(
                root=root,
                key="derpfest",
                display="DerpFest",
                rom="DerpFest A16",
                repo="DerpFest-Devices/kernel_xiaomi_sm8450",
                ref="16",
                skip_probe=True,
            )
            self.assertIn(".github/workflows/preflight.yml", res["touched_files"])
            pf_txt = (root / ".github" / "workflows" / "preflight.yml").read_text(encoding="utf-8")
            self.assertIn("- derpfest", pf_txt)

    def test_worker_quick_and_dryrun_device_option(self):
        res = run_worker_json(
            """
            return {
              aospOk: w.parseQuickCommand("aosp", "evolutionx next device=marble"),
              aospBad: w.parseQuickCommand("aosp", "evolutionx device=unknown_phone"),
              aospaOk: w.parseQuickCommand("aospa", "next dev=marble"),
              pzqqtBlocked: w.parseQuickCommand("melt", "device=marble"),
              dryOk: w.parseDryRunCommand("evolutionx device=marble"),
              dryBad: w.parseDryRunCommand("evolutionx dev=unknown_phone"),
            };
            """
        )
        self.assertEqual(res["aospOk"]["inputs"]["device"], "marble")
        self.assertIn("Unknown device", res["aospBad"]["error"])
        self.assertEqual(res["aospaOk"]["inputs"]["device"], "marble")
        self.assertIn("marble", res["pzqqtBlocked"]["error"])
        self.assertEqual(res["dryOk"]["inputs"]["device"], "marble")
        self.assertIn("Unknown device", res["dryBad"]["error"])

    def test_auto_retry_refuses_public_telegram_fallback_and_gh_http_parse_mode(self):
        wf = (ROOT / ".github" / "workflows" / "auto-retry.yml").read_text(encoding="utf-8")
        self.assertNotIn("TELEGRAM_CHAT_ID:", wf)

        sent = []
        with mock.patch.object(auto_retry_run, "evaluate_and_retry") as mock_eval, \
             mock.patch.object(auto_retry_run.gh_http, "send_telegram_text", side_effect=lambda *a, **kw: sent.append((a, kw))):
            mock_eval.return_value = {
                "action": "rerun-failed-jobs",
                "workflow": "Build Kernel AOSP",
                "run_number": 99,
                "run_id": "12345",
                "reason": "runner crash",
                "html_url": "https://github.com/o/r/actions/runs/12345",
            }
            buf = io.StringIO()
            with mock.patch.dict(
                os.environ,
                {"TELEGRAM_BOT_TOKEN": "123:TOK", "TELEGRAM_CHAT_ID": "-100999", "TELEGRAM_ADMIN_CHAT_ID": ""},
                clear=False,
            ), contextlib.redirect_stdout(buf):
                rc = auto_retry_run.main(["--repository", "o/r", "--run-id", "12345", "--send-telegram"])
        self.assertEqual(rc, 0)
        self.assertEqual(sent, [], "auto-retry must never fall back to public TELEGRAM_CHAT_ID")
        self.assertIn("TELEGRAM_ADMIN_CHAT_ID", buf.getvalue())

        # Verify gh_http.send_telegram_text accepts parse_mode='HTML' and encodes it in the POST body
        captured_bodies = []

        class FakeResp:
            status = 200

            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

        def fake_urlopen(req, timeout=20):
            captured_bodies.append(req.data.decode("utf-8"))
            return FakeResp()

        with mock.patch.dict(os.environ, {"TELEGRAM_ADMIN_CHAT_ID": ""}, clear=False), \
             mock.patch.object(gh_http.urllib.request, "urlopen", side_effect=fake_urlopen):
            count = gh_http.send_telegram_text("123:TOK", "999", "<b>ok</b>", parse_mode="HTML")
        self.assertEqual(count, 1)
        self.assertEqual(len(captured_bodies), 1)
        self.assertIn("parse_mode=HTML", captured_bodies[0])

    def test_create_auto_pr_blocks_private_core_and_unsafe_paths(self):
        script = ROOT / "scripts" / "create_auto_pr.sh"
        with tempfile.TemporaryDirectory() as tmp:
            body = Path(tmp) / "body.md"
            body.write_text("test\n", encoding="utf-8")
            for bad_path in ("scripts", "scripts/plan.py", "./scripts/x.sh", ".private-core/a", ".", "..", "../secret", "/etc/passwd"):
                proc = subprocess.run(
                    [
                        "bash",
                        str(script),
                        "--branch",
                        "bot/test",
                        "--title",
                        "test",
                        "--body-file",
                        str(body),
                        "--file",
                        bad_path,
                    ],
                    capture_output=True,
                    text=True,
                    check=False,
                )
                self.assertNotEqual(proc.returncode, 0, f"Expected failure for protected path: {bad_path}")
                self.assertIn("Refusing to stage protected or unsafe path", proc.stderr)


if __name__ == "__main__":
    unittest.main()
