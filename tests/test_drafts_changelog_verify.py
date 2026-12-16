"""Tests for Web Hub verified badge, reproduce plan mapping, release audit diff, and notifier hygiene."""

from __future__ import annotations

import json
import subprocess
import unittest
from pathlib import Path

from scripts import diff_release_audit, dispatch_reproduce, upstream_risk

ROOT = Path(__file__).resolve().parent.parent
HUB_APP = ROOT / "docs" / "app.js"
HUB_CSS = ROOT / "docs" / "style.css"


def run_node(code: str) -> dict:
    proc = subprocess.run(
        ["node", "--input-type=module", "-e", code],
        capture_output=True,
        text=True,
        check=False,
    )
    if proc.returncode != 0:
        raise AssertionError(f"Node failed ({proc.returncode}): {proc.stderr}\n{proc.stdout}")
    return json.loads(proc.stdout)


class HubAndBuilderRegressionTests(unittest.TestCase):
    def test_upstream_risk_prefixes_non_empty(self) -> None:
        self.assertTrue(upstream_risk.HIGH_RISK_PREFIXES)
        self.assertTrue(upstream_risk.MEDIUM_RISK_PREFIXES)

    def test_web_hub_verified_badge_and_css_integrity(self) -> None:
        out = run_node(
            f"""
            import {{ createRequire }} from 'node:module';
            const require = createRequire(import.meta.url);
            const hub = require({json.dumps(str(HUB_APP))});

            const verifiedBody = '| Device | `marble` |\\n<!-- kb-verified: {{"date":"2026-12-16","device":"marble","note":"boots fine"}} -->';
            const hubParsed = hub.parseVerifiedStamp(verifiedBody);
            const hubBad = hub.parseVerifiedStamp('<!-- kb-verified: bad -->');
            const wiz = hub.recommendWizardRelease(
              [
                {{
                  tag_name: 'marble-evox-untested',
                  name: 'EvoX Untested',
                  prerelease: false,
                  body: '| Kernel `uname` | `6.6.90` |',
                  assets: [{{ name: 'evox-a.zip', size: 100 }}],
                }},
                {{
                  tag_name: 'marble-evox-verified',
                  name: 'EvoX Verified',
                  prerelease: false,
                  body: '| Kernel `uname` | `6.6.90` |\\n<!-- kb-verified: {{"date":"2026-12-16","device":"marble","note":"clean"}} -->',
                  assets: [{{ name: 'evox-b.zip', size: 100 }}],
                }},
              ],
              {{ device: 'marble', rom: 'Evolution X', manager: 'Any', uname: '6.6.90' }}
            );
            console.log(JSON.stringify({{
              hubParsed,
              hubBad,
              wizBestTag: wiz.release && wiz.release.tag_name,
              wizBestReasons: wiz.reasons,
            }}));
            """
        )

        self.assertTrue(out["hubParsed"]["verified"])
        self.assertEqual(out["hubParsed"]["note"], "boots fine")
        self.assertIsNone(out["hubBad"])
        self.assertEqual(out["wizBestTag"], "marble-evox-verified")
        self.assertIn("Verified on device (2026-12-16)", out["wizBestReasons"])

        css = HUB_CSS.read_text(encoding="utf-8")
        self.assertIn(".badge-verified", css)
        self.assertIn(".verified-note", css)
        self.assertNotIn("innerHTML", HUB_APP.read_text(encoding="utf-8"))

    def test_regression_fixes_repro_audit_and_notifiers(self) -> None:
        git_item = dispatch_reproduce.plan_env_to_repro_item(
            {
                "DEVICE": "marble",
                "FETCH": "git",
                "KERNEL_REPO": "owner/kernel",
                "KERNEL_REF": "main",
                "MANAGER_LIST": "kernelsu",
                "UNAME_HASH": "false",
                "UNAME_RUN_ID": "12345",
                "LTO": "full",
            },
            "build-custom.yml",
        )
        self.assertEqual(git_item["inputs"]["custom_source"], "owner/kernel#main")
        self.assertEqual(git_item["inputs"]["uname_hash"], "false")
        self.assertEqual(git_item["inputs"]["uname_run_id"], "12345")

        man_item = dispatch_reproduce.plan_env_to_repro_item(
            {
                "DEVICE": "marble",
                "FETCH": "manifest",
                "MANIFEST_REPO": "owner/manifest",
                "MANIFEST_REF": "refs/heads/v1",
                "KERNEL_PATH": "kernel_platform/xiaomi/sm8450",
                "MANAGER_LIST": "kernelsu-next",
                "UNAME_HASH": "true",
            },
            "build-custom.yml",
        )
        self.assertEqual(man_item["inputs"]["custom_path"], "kernel_platform/xiaomi/sm8450")
        self.assertNotIn("custom_kernel_path", man_item["inputs"])

        cross = diff_release_audit.diff_snapshots(
            {"entries": [{"key": "aospa-shadedark/kernelsu", "image_size_bytes": 46 * 1024 * 1024, "zip_size_bytes": 22 * 1024 * 1024}]},
            {"entries": [{"key": "aospa-shadedark/multi", "image_size_bytes": 46 * 1024 * 1024, "zip_size_bytes": 45 * 1024 * 1024}]},
            "marble-aospa-r48",
        )
        self.assertEqual(cross["warnings"], [], cross["warnings"])

        same = diff_release_audit.diff_snapshots(
            {"entries": [{"key": "aospa-shadedark/kernelsu", "image_size_bytes": 46 * 1024 * 1024, "zip_size_bytes": 18 * 1024 * 1024}]},
            {"entries": [{"key": "aospa-shadedark/kernelsu", "image_size_bytes": 46 * 1024 * 1024, "zip_size_bytes": 23 * 1024 * 1024}]},
            "marble-aospa-r48",
        )
        self.assertTrue(any("ZIP size changed by -5.00 MiB" in w for w in same["warnings"]), same["warnings"])

        nt_lkm = (ROOT / "scripts" / "notify_lkm_telegram.sh").read_text(encoding="utf-8")
        nt_std = (ROOT / "scripts" / "notify_telegram.sh").read_text(encoding="utf-8")
        self.assertNotIn("$(mktemp)", nt_lkm)
        self.assertNotIn("$(mktemp)", nt_std)
        self.assertIn("meta_env", nt_lkm.split("EXIT", 1)[0])


if __name__ == "__main__":
    unittest.main()
