import json
import shutil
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
        files = [ROOT / "docs" / "app.js", *sorted((ROOT / "docs" / "js").glob("*.js"))]
        for path in files:
            proc = subprocess.run(
                ["node", "--check", str(path)],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(proc.returncode, 0, f"{path.name}: {proc.stderr}")

        import re
        html = (ROOT / "docs" / "index.html").read_text(encoding="utf-8")
        scripts_found = re.findall(r'src="([^"]+)"', html)
        expected_scripts = [
            "qr.js",
            "js/tools_directory.js",
            "js/metrics.js",
            "js/wizard_compare.js",
            "js/composer_catalog.js",
            "app.js",
        ]
        versions = set()
        positions = {}
        for mod_rel in expected_scripts:
            m = re.search(rf'src="{re.escape(mod_rel)}\?v=([A-Za-z0-9._-]+)"', html)
            self.assertIsNotNone(m, f"Missing ?v= cache-buster on {mod_rel} in docs/index.html: {scripts_found}")
            assert m is not None
            versions.add(m.group(1))
            positions[mod_rel] = m.start()
        self.assertEqual(len(versions), 1, f"Inconsistent script ?v= versions: {versions}")
        for mod_rel in expected_scripts[:-1]:
            self.assertLess(positions[mod_rel], positions["app.js"])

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

        txt = (ROOT / "README.md").read_text(encoding="utf-8")
        self.assertNotIn("](LICENSE)", txt, "README.md must not link to removed LICENSE file")
        self.assertIn("build-aospa-lkm.yml", txt)

    def test_hub_tools_directory_tab_and_helpers(self) -> None:
        html_txt = (ROOT / "docs" / "index.html").read_text(encoding="utf-8")
        css_txt = (ROOT / "docs" / "style.css").read_text(encoding="utf-8")
        for needle in ("tab-tools", "panel-tools", "tools-refresh-btn", "tools-grid"):
            self.assertIn(needle, html_txt)
        self.assertIn(".tools-bar", css_txt)

        import shutil
        import subprocess

        node = shutil.which("node")
        if not node:
            self.skipTest("node required for JS helper tests")

        tools_js = (ROOT / "docs" / "js" / "tools_directory.js").read_text(encoding="utf-8")
        self.assertIn("tekocheng/telegram-artifact/main/config/news-feeds.json", tools_js)
        news_cfg = {
            "feeds": [
                {"id": "kernelsu", "type": "github_release", "repo": "tiann/KernelSU", "title": "KernelSU Update", "enabled": True, "directory": True, "highlight_apk": True},
                {"id": "llvm", "type": "github_release", "repo": "llvm/llvm-project", "title": "LLVM Update", "enabled": True, "directory": True},
            ]
        }
        proc = subprocess.run(
            [
                node,
                "-e",
                f"""
                const app = require('./docs/app.js');
                const selected = app.selectDirectoryFeeds({json.dumps(news_cfg)});
                const fallback = app.selectDirectoryFeeds({{ feeds: [] }});
                const ksuFeed = selected.find((f) => f.id === 'kernelsu') || app.FALLBACK_DIRECTORY_TOOLS[0];
                const apkRel = {{
                  tag_name: 'v3.3.2',
                  html_url: 'https://github.com/tiann/KernelSU/releases/tag/v3.3.2',
                  published_at: '2026-12-16T00:00:00Z',
                  assets: [
                    {{ name: 'notes.txt', browser_download_url: 'https://example.org/notes.txt', size: 120 }},
                    {{ name: 'KernelSU_v3.3.2-release.apk', browser_download_url: 'https://example.org/ksu.apk', size: 5242880 }}
                  ]
                }};
                const apkPick = app.pickToolDownloadAsset(ksuFeed, apkRel);
                const apkCard = app.formatToolDirectoryCardData(ksuFeed, apkRel);

                const extraFeed = {{
                  id: 'llvm',
                  repo: 'llvm/llvm-project',
                  title: 'LLVM Update',
                  extra_links: [{{ label: 'Slim', text: 'Here', url: 'https://mirrors.edge.kernel.org/pub/tools/llvm/files/' }}]
                }};
                const noAssetRel = {{ tag_name: 'llvmorg-23.1.8', html_url: 'https://github.com/llvm/llvm-project/releases/tag/llvmorg-23.1.8', published_at: '2026-12-15T12:00:00Z', assets: [] }};
                const extraPick = app.pickToolDownloadAsset(extraFeed, noAssetRel);
                const extraCard = app.formatToolDirectoryCardData(extraFeed, noAssetRel);
                const offlineCard = app.formatToolDirectoryCardData(extraFeed, null);
                console.log(JSON.stringify({{ selectedIds: selected.map((f) => f.id), fallbackLen: fallback.length, apkPick, apkCard, extraPick, extraCard, offlineCard }}));
                """,
            ],
            cwd=str(ROOT),
            capture_output=True,
            text=True,
            check=True,
        )
        out = json.loads(proc.stdout)
        self.assertEqual(out["selectedIds"][0], "bootkit")
        self.assertIn("nagi", out["selectedIds"])
        self.assertIn("hone", out["selectedIds"])
        self.assertIn("kernelsu", out["selectedIds"])
        self.assertGreater(out["fallbackLen"], 0)
        self.assertEqual(out["apkPick"]["name"], "KernelSU_v3.3.2-release.apk")
        self.assertEqual(out["apkCard"]["downloadUrl"], "https://example.org/ksu.apk")
        self.assertEqual(out["extraPick"]["url"], "https://mirrors.edge.kernel.org/pub/tools/llvm/files/")
        self.assertEqual(out["offlineCard"]["version"], "Latest releases")

        # Also verify UMD browser-mode loading into globalThis.KBHubModules without require()
        browser_probe = subprocess.run(
            [
                node,
                "-e",
                """
                const fs = require('fs');
                const vm = require('vm');
                const sandbox = {
                  globalThis: null,
                  URLSearchParams,
                  console,
                };
                sandbox.globalThis = sandbox;
                sandbox.window = sandbox;
                vm.createContext(sandbox);
                for (const rel of [
                  'docs/js/tools_directory.js',
                  'docs/js/metrics.js',
                  'docs/js/wizard_compare.js',
                  'docs/js/composer_catalog.js',
                ]) {
                  vm.runInContext(fs.readFileSync(rel, 'utf8'), sandbox, { filename: rel });
                }
                const km = sandbox.KBHubModules;
                if (!km || !km.tools || !km.metrics || !km.wizard || !km.composer) {
                  throw new Error('Missing KBHubModules namespaces: ' + JSON.stringify(Object.keys(km || {})));
                }
                km.tools.initToolsCore({ fmtMiB: (b) => `${(b / 1048576).toFixed(1)} MiB` });
                const card = km.tools.formatToolDirectoryCardData({ id: 'kernelsu', repo: 'tiann/KernelSU', title: 'KernelSU Update' }, null);
                console.log(JSON.stringify({ ns: Object.keys(km).sort(), version: card.version }));
                """,
            ],
            cwd=str(ROOT),
            capture_output=True,
            text=True,
            check=True,
        )
        b_out = json.loads(browser_probe.stdout)
        self.assertEqual(b_out["ns"], ["composer", "metrics", "tools", "wizard"])
        self.assertEqual(b_out["version"], "Latest releases")

        # Also verify docs/app.js degrades gracefully in browser DOM when one module fails to load
        degraded_probe = subprocess.run(
            [
                node,
                "-e",
                """
                const fs = require('fs');
                const vm = require('vm');
                const elements = new Map();
                const getEl = (id) => {
                  if (!elements.has(id)) {
                    elements.set(id, {
                      id,
                      value: '',
                      textContent: '',
                      href: '',
                      title: '',
                      checked: false,
                      className: '',
                      classList: { toggle() {}, add() {}, remove() {} },
                      addEventListener() {},
                      appendChild() {},
                    });
                  }
                  return elements.get(id);
                };
                let fetchUrls = [];
                const sandbox = {
                  globalThis: null,
                  URLSearchParams,
                  console,
                  setTimeout: () => 0,
                  clearTimeout: () => {},
                  matchMedia: () => ({ matches: false }),
                  fetch: (u) => {
                    fetchUrls.push(String(u));
                    return Promise.resolve({ ok: true, json: async () => [] });
                  },
                  document: {
                    getElementById: getEl,
                    createElement: (tag) => getEl(`el:${tag}`),
                    addEventListener() {},
                    documentElement: { getAttribute: () => null, setAttribute() {} },
                  },
                  location: { search: '', hostname: 'example.github.io', pathname: '/kernel-builder/', href: 'https://example.github.io/kernel-builder/' },
                  history: { replaceState() {} },
                };
                sandbox.globalThis = sandbox;
                sandbox.window = sandbox;
                sandbox.KBHubModules = {};
                vm.createContext(sandbox);
                for (const rel of ['docs/js/metrics.js', 'docs/js/wizard_compare.js']) {
                  vm.runInContext(fs.readFileSync(rel, 'utf8'), sandbox, { filename: rel });
                }
                // Intentionally leave KBHubModules.tools & KBHubModules.composer missing
                vm.runInContext(fs.readFileSync('docs/app.js', 'utf8'), sandbox, { filename: 'docs/app.js' });
                console.log(JSON.stringify({ fetchUrls, repoPill: getEl('repo-pill').textContent }));
                """,
            ],
            cwd=str(ROOT),
            capture_output=True,
            text=True,
            check=True,
        )
        d_out = json.loads(degraded_probe.stdout)
        self.assertEqual(d_out["repoPill"], "example/kernel-builder")
        self.assertTrue(any("/repos/example/kernel-builder/releases" in u for u in d_out["fetchUrls"]))

    def test_app_js_self_heals_missing_modules_on_stale_cached_html(self) -> None:
        node = shutil.which("node")
        if not node:
            self.skipTest("node is not installed")
        probe = subprocess.run(
            [
                node,
                "-e",
                r"""
                const fs = require('fs');
                const path = require('path');
                const vm = require('vm');
                const html = fs.readFileSync('docs/index.html', 'utf8');
                const ids = [...html.matchAll(/\bid="([^"]+)"/g)].map(m => m[1]);
                const elements = new Map();
                function makeEl(id = '') {
                  const classes = new Set();
                  const children = [];
                  const attrs = {};
                  return {
                    id,
                    value: '',
                    textContent: '',
                    innerHTML: '',
                    href: '',
                    title: '',
                    src: '',
                    checked: false,
                    disabled: false,
                    className: '',
                    dataset: {},
                    style: {},
                    children,
                    classList: {
                      add(...c) { c.forEach(x => classes.add(x)); },
                      remove(...c) { c.forEach(x => classes.delete(x)); },
                      toggle(x, force) {
                        if (force === undefined) { classes.has(x) ? classes.delete(x) : classes.add(x); }
                        else if (force) classes.add(x);
                        else classes.delete(x);
                      },
                      contains(x) { return classes.has(x); },
                    },
                    setAttribute(k, v) { attrs[k] = String(v); },
                    getAttribute(k) { return attrs[k] ?? null; },
                    appendChild(c) { children.push(c); return c; },
                    replaceChildren(...c) { children.length = 0; children.push(...c); },
                    addEventListener() {},
                    querySelector() { return null; },
                    querySelectorAll() { return []; },
                    focus() {},
                  };
                }
                for (const id of ids) elements.set(id, makeEl(id));
                const loadedScripts = [];
                const sandbox = {
                  globalThis: null,
                  URL,
                  URLSearchParams,
                  console,
                  setTimeout,
                  clearTimeout,
                  matchMedia: () => ({ matches: false }),
                  fetch: async () => ({ ok: true, status: 200, json: async () => [], text: async () => '[]' }),
                  navigator: { clipboard: { writeText: async () => {} } },
                  history: { replaceState() {}, pushState() {} },
                  localStorage: { getItem: () => null, setItem() {} },
                  location: {
                    search: '?tab=wizard',
                    hostname: 'example.github.io',
                    pathname: '/kernel-builder/',
                    href: 'https://example.github.io/kernel-builder/?tab=wizard',
                  },
                };
                sandbox.document = {
                  currentScript: { src: 'https://example.github.io/kernel-builder/app.js' },
                  documentElement: makeEl('html'),
                  head: {
                    appendChild(scriptEl) {
                      const src = String(scriptEl.src || '');
                      loadedScripts.push(src);
                      const clean = src.replace(/^https?:\/\/[^/]+\/kernel-builder\//, '').split('?')[0];
                      const diskPath = path.join('docs', clean);
                      setTimeout(() => {
                        try {
                          vm.runInContext(fs.readFileSync(diskPath, 'utf8'), sandbox, { filename: diskPath });
                          if (typeof scriptEl.onload === 'function') scriptEl.onload();
                        } catch (err) {
                          if (typeof scriptEl.onerror === 'function') scriptEl.onerror(err);
                        }
                      }, 5);
                      return scriptEl;
                    },
                  },
                  getElementById: (id) => elements.get(id) || null,
                  createElement: (tag) => makeEl(`el:${tag}`),
                  createTextNode: (t) => ({ textContent: String(t) }),
                  querySelector: () => null,
                  querySelectorAll: () => [],
                  addEventListener() {},
                };
                sandbox.globalThis = sandbox;
                sandbox.window = sandbox;
                vm.createContext(sandbox);
                // Simulate stale cached index.html: ONLY app.js is loaded, no docs/js/*.js preloaded
                vm.runInContext(fs.readFileSync('docs/app.js', 'utf8'), sandbox, { filename: 'docs/app.js' });
                setTimeout(() => {
                  const wizEl = elements.get('wiz-result');
                  const collectText = (n) => {
                    if (!n) return '';
                    return [n.textContent || '', ...(n.children || []).map(collectText)].join(' ');
                  };
                  console.log(JSON.stringify({
                    loadedScripts,
                    kbKeys: Object.keys(sandbox.KBHubModules || {}).sort(),
                    wizText: collectText(wizEl).trim(),
                  }));
                }, 80);
                """,
            ],
            cwd=str(ROOT),
            capture_output=True,
            text=True,
            check=True,
        )
        out = json.loads(probe.stdout)
        self.assertEqual(out["kbKeys"], ["composer", "metrics", "tools", "wizard"])
        self.assertEqual(len(out["loadedScripts"]), 4)
        self.assertNotIn("This section could not load", out["wizText"])


if __name__ == "__main__":
    unittest.main()
