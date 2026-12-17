#!/usr/bin/env python3
"""Regression tests for the 3-repo swarm audit pass 5 fixes."""

from __future__ import annotations

import json
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
import urllib.request
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

import apply_ntsync  # noqa: E402
import gh_http  # noqa: E402
import plan  # noqa: E402
import prune_releases  # noqa: E402
import verify_ak3_zip  # noqa: E402

NODE = shutil.which("node")


class SwarmAuditPass5Tests(unittest.TestCase):
    def test_prune_per_source_preserves_newest_stable_over_newer_prerelease_or_draft(self) -> None:
        releases = [
            {
                "id": 3,
                "tag_name": "aospa-beta-3",
                "name": "AOSPA Beta 3",
                "draft": False,
                "prerelease": True,
                "published_at": "2026-12-17T12:00:00Z",
                "body": "<!-- source: aospa-shadedark -->",
            },
            {
                "id": 2,
                "tag_name": "aospa-stable-2",
                "name": "AOSPA Stable 2",
                "draft": False,
                "prerelease": False,
                "published_at": "2026-12-16T12:00:00Z",
                "body": "<!-- source: aospa-shadedark -->",
            },
            {
                "id": 1,
                "tag_name": "aospa-stable-1",
                "name": "AOSPA Stable 1",
                "draft": False,
                "prerelease": False,
                "published_at": "2026-12-15T12:00:00Z",
                "body": "<!-- source: aospa-shadedark -->",
            },
        ]
        res = prune_releases.plan_release_pruning(
            releases,
            keep_per_source=1,
            mode="per-source",
            include_drafts=True,
        )
        pruned_tags = {r["tag_name"] for r in res["to_delete"]}
        self.assertNotIn("aospa-stable-2", pruned_tags)
        self.assertIn("aospa-beta-3", pruned_tags)
        self.assertIn("aospa-stable-1", pruned_tags)

    def test_gh_http_cross_origin_redirect_strips_auth_and_cookie(self) -> None:
        handler = gh_http._CrossOriginSafeRedirectHandler()
        orig = urllib.request.Request(
            "https://api.github.com/repos/a/b/actions/artifacts/1/zip",
            headers={
                "Authorization": "Bearer ghp_secret",
                "Cookie": "sid=123",
                "Accept": "application/octet-stream",
            },
        )
        same_origin = handler.redirect_request(
            orig, None, 302, "Found", {}, "https://api.github.com/other"
        )
        self.assertIsNotNone(same_origin)
        self.assertEqual(same_origin.get_header("Authorization"), "Bearer ghp_secret")

        cross_origin = handler.redirect_request(
            orig, None, 302, "Found", {}, "https://pipelines.actions.githubusercontent.com/blob?sig=xyz"
        )
        self.assertIsNotNone(cross_origin)
        self.assertIsNone(cross_origin.get_header("Authorization"))
        self.assertIsNone(cross_origin.get_header("Cookie"))
        self.assertEqual(cross_origin.get_header("Accept"), "application/octet-stream")

    def test_plan_rejects_traversal_and_leading_dash_refs_and_handles_manifest_remove_replace(self) -> None:
        with self.assertRaises(SystemExit):
            plan.custom_ref("../../evil/repo/main", "manager_ref")
        with self.assertRaises(SystemExit):
            plan.custom_ref("--upload-pack=sh", "source_ref")
        self.assertEqual(plan.custom_ref("v1.2.3-rc1", "manager_ref"), "v1.2.3-rc1")

        xml_text = """<?xml version="1.0" encoding="UTF-8"?>
<manifest>
  <remote name="aosp" fetch="https://android.googlesource.com" revision="refs/heads/main" />
  <remote name="fork" fetch="https://github.com/example" revision="refs/heads/custom" />
  <default remote="aosp" revision="refs/heads/main" />
  <project name="kernel/common" path="common" />
  <remove-project name="kernel/common" />
  <project name="kernel/common" path="common" remote="fork" />
  <project name="kernel/mod" path="mod" />
  <extend-project name="kernel/mod" remote="fork" />
</manifest>
"""
        with tempfile.TemporaryDirectory() as td:
            mpath = Path(td) / "default.xml"
            mpath.write_text(xml_text, encoding="utf-8")
            rows = plan.manifest_project_rows(mpath, [], "common", "")
        by_path = {path: (url, rev) for (url, rev, path) in rows}
        self.assertIn("common", by_path)
        self.assertEqual(by_path["common"][0], "https://github.com/example/kernel/common.git")
        self.assertEqual(by_path["common"][1], "refs/heads/custom")
        self.assertEqual(by_path["mod"][0], "https://github.com/example/kernel/mod.git")
        self.assertEqual(by_path["mod"][1], "refs/heads/custom")

    def test_apply_ntsync_kconfig_trailing_blank_lines_no_endmenu(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            kcfg = Path(td) / "Kconfig"
            kcfg.write_text("config FOO\n\tbool \"Foo\"\n\n", encoding="utf-8")
            apply_ntsync._wire_kconfig(kcfg)
            result = kcfg.read_text(encoding="utf-8")
        self.assertIn('bool "Foo"\n\nconfig NTSYNC\n', result)

    def test_verify_ak3_zip_menu_missing_image_does_not_raise_unbound_local(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            zpath = Path(td) / "broken-menu.zip"
            with zipfile.ZipFile(zpath, "w") as zf:
                zf.writestr("anykernel.sh", "#!/sbin/sh\n")
                zf.writestr("META-INF/com/google/android/update-binary", "#!/sbin/sh\n")
                zf.writestr("META-INF/com/google/android/updater-script", "#MAGISK\n")
                zf.writestr("bs_patches/managers.txt", "ksu;KernelSU;0;1;abcd\n")
            errors = verify_ak3_zip.verify_zip(zpath, kind="menu")
        self.assertTrue(any("Image" in e for e in errors))

    def test_hub_asset_version_synced_and_zero_emoji_in_patches_readmes(self) -> None:
        app_js = (ROOT / "docs" / "app.js").read_text(encoding="utf-8")
        index_html = (ROOT / "docs" / "index.html").read_text(encoding="utf-8")
        sw_js = (ROOT / "docs" / "sw.js").read_text(encoding="utf-8")
        m_app = re.search(r'const\s+HUB_ASSET_VERSION\s*=\s*"([^"]+)"', app_js)
        m_idx = re.search(r'app\.js\?v=([A-Za-z0-9_.-]+)', index_html)
        m_sw = re.search(r'app\.js\?v=([A-Za-z0-9_.-]+)', sw_js)
        self.assertIsNotNone(m_app)
        self.assertIsNotNone(m_idx)
        self.assertIsNotNone(m_sw)
        self.assertEqual(m_app.group(1), m_idx.group(1))
        self.assertEqual(m_app.group(1), m_sw.group(1))
        self.assertIn('req.mode === "navigate"', sw_js)

        emoji_re = re.compile(r"[\U0001F300-\U0001FAFF\u2600-\u27BF]")
        for rel in ("patches/README.md", "patches/README.id.md"):
            self.assertIsNone(emoji_re.search((ROOT / rel).read_text(encoding="utf-8")), rel)

    @unittest.skipUnless(NODE, "node is required for Hub JS tests")
    def test_hub_aospa_lkm_manager_matching_and_primary_asset_selection(self) -> None:
        script = f"""
const fs = require('fs');
const vm = require('vm');
const appSrc = fs.readFileSync({json.dumps(str(ROOT / "docs" / "app.js"))}, 'utf8');
const matchBlock = appSrc.match(/  function matchManager\\([\\s\\S]*?\\n  \\}}/);
if (!matchBlock) throw new Error('matchManager not found');
const sandbox = {{}};
vm.createContext(sandbox);
vm.runInContext(matchBlock[0], sandbox);
const w = require({json.dumps(str(ROOT / "docs" / "js" / "wizard_compare.js"))});
w.initWizardCore({{
  matchManager: sandbox.matchManager,
  classifySourceText: (r) => `${{r.tag_name || ''}} ${{r.name || ''}}`.toLowerCase(),
  matchSource: (hay, src) => src === 'AOSPA LKM' && hay.includes('lkm'),
  isGki510Uname: () => true,
  normalizeTargetKey: (s) => String(s || ''),
  extractTarget: () => 'AOSPA',
  extractShaFromBody: () => '',
  shQuote: (s) => "'" + String(s).replace(/'/g, "'\\\\''") + "'",
}});
const rel = {{
  tag_name: 'lkm-vauxite-20261217',
  name: 'AOSPA LKM 20261217',
  body: '',
  assets: [
    {{ name: 'NoMount-marble-v1.zip', browser_download_url: 'https://example.com/nomount.zip' }},
    {{ name: 'kernelsu-lkm-BakaSU-v1.zip', browser_download_url: 'https://example.com/bakasu.zip' }},
    {{ name: 'kernelsu-lkm-KernelSU-v1.zip', browser_download_url: 'https://example.com/ksu.zip' }},
  ],
}};
const out = {{
  bakasuMatchesKsu: sandbox.matchManager('kernelsu-lkm-BakaSU-v1.zip', 'KernelSU'),
  officialMatchesKsu: sandbox.matchManager('kernelsu-lkm-KernelSU-v1.zip', 'KernelSU'),
  pickedKsu: w.pickPrimaryAsset(rel, 'KernelSU')?.name || null,
  pickedAny: w.pickPrimaryAsset(rel, 'All')?.name || null,
  lkmSteps: w.detectInstallMethod(rel, rel.assets[2]).steps.join(' '),
}};
console.log(JSON.stringify(out));
"""
        proc = subprocess.run([NODE, "-e", script], capture_output=True, text=True, check=True)
        out = json.loads(proc.stdout.strip())
        self.assertFalse(out["bakasuMatchesKsu"])
        self.assertTrue(out["officialMatchesKsu"])
        self.assertEqual(out["pickedKsu"], "kernelsu-lkm-KernelSU-v1.zip")
        self.assertTrue(out["pickedAny"].startswith("kernelsu-lkm-"))
        self.assertIn("ksud boot-patch", out["lkmSteps"])
        self.assertNotIn("TWRP", out["lkmSteps"])


if __name__ == "__main__":
    unittest.main()
