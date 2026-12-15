import json
import subprocess
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def run_node_json(expr: str):
    script = (
        f"const hub = require({json.dumps(str(ROOT / 'docs' / 'app.js'))});\n"
        f"const result = (() => {{ {expr} }})();\n"
        "process.stdout.write(JSON.stringify(result));\n"
    )
    proc = subprocess.run(
        ["node", "-e", script],
        capture_output=True,
        text=True,
        check=False,
    )
    if proc.returncode != 0:
        raise AssertionError(f"Node script failed ({proc.returncode}): {proc.stderr}\n{proc.stdout}")
    return json.loads(proc.stdout)


class TestHubWizardCompare(unittest.TestCase):
    def test_app_js_syntax_valid(self):
        proc = subprocess.run(
            ["node", "--check", str(ROOT / "docs" / "app.js")],
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)

    def test_html_and_css_expose_wizard_and_compare_hooks(self):
        html = (ROOT / "docs" / "index.html").read_text(encoding="utf-8")
        css = (ROOT / "docs" / "style.css").read_text(encoding="utf-8")

        for dom_id in (
            'id="tab-wizard"',
            'id="tab-compare"',
            'id="panel-wizard"',
            'id="panel-compare"',
            'id="wiz-device"',
            'id="wiz-rom"',
            'id="wiz-manager"',
            'id="wiz-uname"',
            'id="wiz-result"',
            'id="cmp-rel-a"',
            'id="cmp-rel-b"',
            'id="cmp-swap-btn"',
            'id="cmp-share-btn"',
            'id="compare-result"',
        ):
            self.assertIn(dom_id, html)

        self.assertIn("Plus+Jakarta+Sans", html)
        self.assertIn("JetBrains+Mono", html)
        for token in ("--display:", "tabular-nums", ".wizard-form-grid", ".compare-table", ".status-ok"):
            self.assertIn(token, css)

    def test_parse_wizard_uname(self):
        res = run_node_json(
            """
            return {
              aospa: hub.parseWizardUname("5.10.226-calcite-g1a2b3c4d5e6f"),
              gki: hub.parseWizardUname("5.10.233-android12-9-00012-gabcdef12"),
              empty: hub.parseWizardUname("   "),
            };
            """
        )
        self.assertTrue(res["aospa"]["valid"])
        self.assertEqual(res["aospa"]["linuxVersion"], "5.10.226")
        self.assertEqual(res["aospa"]["kernelSeries"], "5.10")
        self.assertEqual(res["aospa"]["aospaBranch"], "calcite")
        self.assertEqual(res["aospa"]["commitSha"], "1a2b3c4d5e6f")

        self.assertTrue(res["gki"]["valid"])
        self.assertEqual(res["gki"]["linuxVersion"], "5.10.233")
        self.assertEqual(res["gki"]["commitSha"], "abcdef12")
        self.assertFalse(res["empty"]["valid"])

    def test_detect_install_method_variants(self):
        res = run_node_json(
            """
            return {
              lkm: hub.detectInstallMethod(
                { tag_name: "lkm-calcite-r2", name: "AOSPA LKM", body: "kernelsu.ko" },
                { name: "aospa-lkm-calcite-1a2b3c4.zip" }
              ),
              menu: hub.detectInstallMethod(
                { tag_name: "evo-20260410", name: "Evolution X Menu", body: "" },
                { name: "EvoX-marble-menu.zip" }
              ),
              boot: hub.detectInstallMethod(
                { tag_name: "evo-boot", name: "Evolution X", body: "" },
                { name: "boot-marble-ksun.img" }
              ),
              ak3: hub.detectInstallMethod(
                { tag_name: "aospa-20260410", name: "AOSPA KernelSU-Next", body: "" },
                { name: "AOSPA-marble-KSUN.zip" }
              ),
            };
            """
        )
        self.assertEqual(res["lkm"]["method"], "aospa-lkm")
        self.assertEqual(res["menu"]["method"], "image-menu")
        self.assertEqual(res["boot"]["method"], "fastboot-boot")
        self.assertEqual(res["ak3"]["method"], "anykernel3")
        for key in ("lkm", "menu", "boot", "ak3"):
            self.assertGreaterEqual(len(res[key]["backupChecklist"]), 2)
            self.assertGreaterEqual(len(res[key]["steps"]), 3)

    def test_recommend_wizard_release_exact_sha_and_manager_selection(self):
        res = run_node_json(
            """
            const shaHex = "a".repeat(64);
            const releases = [
              {
                tag_name: "lkm-calcite-r3",
                name: "AOSPA LKM calcite r3",
                published_at: "2026-04-12T10:00:00Z",
                body: `<!-- release-audit: {"source":"aospa-lkm","device":"marble","entries":[{"kmi":{"status":"ok","digest":"1111aaaa"}}]} -->\\n**Kernel \\`uname\\`** | \\`5.10.226-calcite-g99999999\\``,
                assets: [
                  { name: "aospa-lkm-calcite-99999999.zip", size: 5242880, download_count: 10, browser_download_url: "https://example.com/r3.zip" },
                ],
              },
              {
                tag_name: "lkm-calcite-r2",
                name: "AOSPA LKM calcite r2",
                published_at: "2026-04-10T10:00:00Z",
                body: `<!-- release-audit: {"source":"aospa-lkm","device":"marble","entries":[{"kmi":{"status":"ok","digest":"2222bbbb"}}]} -->\\n**Kernel \\`uname\\`** | \\`5.10.226-calcite-g1a2b3c4d\\`\\n### \\`aospa-lkm-calcite-1a2b3c4d.zip\\`\\n| **ZIP & SHA-256** | \\`${shaHex}\\` |`,
                assets: [
                  { name: "aospa-lkm-calcite-1a2b3c4d.zip", size: 5242880, download_count: 42, browser_download_url: "https://example.com/r2.zip" },
                ],
              },
              {
                tag_name: "evo-20260412",
                name: "Evolution X marble",
                published_at: "2026-04-12T12:00:00Z",
                body: `<!-- release-audit: {"source":"evolutionx","device":"marble","entries":[{"kmi":{"status":"ok","digest":"3333cccc"}}]} -->\\n**Kernel \\`uname\\`** | \\`5.10.233-EvoX\\``,
                assets: [
                  { name: "restore-boot-marble.zip", size: 1048576, download_count: 2, browser_download_url: "https://example.com/restore.zip" },
                  { name: "EvoX-marble-KernelSU.zip", size: 22020096, download_count: 15, browser_download_url: "https://example.com/ksu.zip" },
                  { name: "EvoX-marble-KernelSU-Next.zip", size: 22544384, download_count: 35, browser_download_url: "https://example.com/ksun.zip" },
                ],
              },
            ];
            return {
              lkmExact: hub.recommendWizardRelease(releases, {
                device: "marble",
                rom: "AOSPA LKM",
                manager: "Any",
                uname: "5.10.226-calcite-g1a2b3c4d",
              }),
              evoKsun: hub.recommendWizardRelease(releases, {
                device: "marble",
                rom: "Evolution X",
                manager: "KernelSU-Next",
                uname: "6.1.99-android14",
              }),
              missingRom: hub.recommendWizardRelease(releases, {
                device: "marble",
                rom: "Melt",
                manager: "Any",
                uname: "",
              }),
            };
            """
        )

        self.assertEqual(res["lkmExact"]["matchQuality"], "EXACT SHA MATCH")
        self.assertEqual(res["lkmExact"]["release"]["tag_name"], "lkm-calcite-r2")
        self.assertEqual(res["lkmExact"]["installGuide"]["method"], "aospa-lkm")
        self.assertIn("sha256sum -c -", res["lkmExact"]["shaCommand"])
        self.assertEqual(len(res["lkmExact"]["alternatives"]), 1)

        self.assertEqual(res["evoKsun"]["release"]["tag_name"], "evo-20260412")
        self.assertEqual(res["evoKsun"]["primaryAsset"]["name"], "EvoX-marble-KernelSU-Next.zip")
        self.assertTrue(any("Kernel series mismatch" in w for w in res["evoKsun"]["warnings"]))

        self.assertEqual(res["missingRom"]["matchQuality"], "NO MATCH")
        self.assertIsNone(res["missingRom"]["release"])

    def test_build_release_comparison_deltas_kmi_and_features(self):
        res = run_node_json(
            """
            const relA = {
              tag_name: "aospa-20260401",
              name: "AOSPA KernelSU-Next",
              published_at: "2026-04-01T10:00:00Z",
              body: `<!-- release-audit: {"source":"aospa-shadedark","entries":[{"duration_seconds":600,"image_size_bytes":20971520,"zip_size_bytes":23068672,"kmi":{"status":"ok","base_symbols":500,"changed_count":0,"removed_count":0,"added_count":0,"digest":"aaaa11112222"}}]} -->\\n**Kernel \\`uname\\`** | \\`5.10.226-AOSPA-g1111111\\`\\n| **SUSFS** | latest |\\nSUSFS=y MGLRU=y lto=thin`,
              assets: [{ name: "AOSPA-KSUN.zip", size: 23068672, download_count: 100 }],
            };
            const relB = {
              tag_name: "aospa-20260412",
              name: "AOSPA KernelSU-Next",
              published_at: "2026-04-12T10:00:00Z",
              body: `<!-- release-audit: {"source":"aospa-shadedark","entries":[{"duration_seconds":540,"image_size_bytes":24117248,"zip_size_bytes":26214400,"kmi":{"status":"mismatch","base_symbols":500,"changed_count":3,"removed_count":1,"added_count":2,"digest":"bbbb33334444"}}]} -->\\n**Kernel \\`uname\\`** | \\`5.10.233-AOSPA-g2222222\\`\\n| **SUSFS** | latest |\\n| **NoMount** | dev |\\nSUSFS=y NoMount=y NTSYNC=y lto=thin`,
              assets: [{ name: "AOSPA-KSUN.zip", size: 26214400, download_count: 145 }],
            };
            return hub.buildReleaseComparison(relA, relB);
            """
        )

        self.assertEqual(res["imageDeltaMiB"], 3.0)
        self.assertTrue(res["imageGrowthWarn"])
        self.assertEqual(res["zipDeltaMiB"], 3.0)
        self.assertTrue(res["zipGrowthWarn"])
        self.assertEqual(res["durationDeltaSec"], -60)
        self.assertEqual(res["downloadsDelta"], 45)
        self.assertTrue(res["kmiTransition"]["regression"])
        self.assertTrue(res["kmiTransition"]["digestChanged"])
        self.assertIn("NoMount", res["featuresAdded"])
        self.assertIn("NTSYNC", res["featuresAdded"])
        self.assertIn("MGLRU", res["featuresRemoved"])
        self.assertIn("SUSFS", res["featuresShared"])
        codes = {w["code"] for w in res["warnings"]}
        self.assertEqual(codes, {"kmi_regression", "image_growth", "zip_growth"})

    def test_parse_wizard_android12_kmi_and_clean_readmes(self):
        res = run_node_json(
            """
            return hub.parseWizardUname("5.10.272-android12-calcite-ad050a7306-ma71cee43-d3c821dc3");
            """
        )
        self.assertTrue(res["valid"])
        self.assertEqual(res["kmiTag"], "android12")
        self.assertEqual(res["aospaBranch"], "calcite")
        self.assertEqual(res["commitSha"], "ad050a7306")

        for fname in ("README.md", "README.id.md"):
            txt = (ROOT / fname).read_text(encoding="utf-8")
            self.assertNotIn("](LICENSE)", txt, f"{fname} must not link to removed LICENSE file")
            self.assertIn("build-aospa-lkm.yml", txt)


if __name__ == "__main__":
    unittest.main()
