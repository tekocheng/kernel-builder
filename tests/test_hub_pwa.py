#!/usr/bin/env python3
"""Unit tests for Bootkit PWA manifest, icons, service worker, and HTML hooks."""

from __future__ import annotations

import json
import shutil
import struct
import subprocess
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DOCS = ROOT / "docs"


class TestHubPwa(unittest.TestCase):
    def test_manifest_and_png_icons_are_valid(self) -> None:
        manifest_path = DOCS / "manifest.webmanifest"
        self.assertTrue(manifest_path.is_file())
        data = json.loads(manifest_path.read_text(encoding="utf-8"))
        self.assertEqual(data["short_name"], "Bootkit")
        self.assertEqual(data["theme_color"], "#151313")
        self.assertEqual(data["display"], "standalone")
        self.assertEqual(data["start_url"], "./")
        self.assertEqual(data["scope"], "./")
        icons = data.get("icons") or []
        self.assertGreaterEqual(len(icons), 3)
        for icon in icons:
            p = DOCS / icon["src"]
            self.assertTrue(p.is_file(), f"Missing icon referenced in manifest: {icon['src']}")
            if p.suffix == ".png":
                raw = p.read_bytes()
                self.assertEqual(raw[:8], b"\x89PNG\r\n\x1a\n")
                w, h = struct.unpack(">II", raw[16:24])
                expected = int(icon["sizes"].split("x")[0])
                self.assertEqual((w, h), (expected, expected))

    def test_service_worker_syntax_and_network_first_policy(self) -> None:
        sw_path = DOCS / "sw.js"
        self.assertTrue(sw_path.is_file())
        sw = sw_path.read_text(encoding="utf-8")
        self.assertIn("url.origin !== self.location.origin", sw)
        self.assertIn("fetch(req)", sw)
        self.assertIn("caches.delete", sw)
        self.assertIn("skipWaiting", sw)
        node = shutil.which("node")
        if node:
            proc = subprocess.run([node, "--check", str(sw_path)], capture_output=True, text=True, check=False)
            self.assertEqual(proc.returncode, 0, proc.stderr)

    def test_index_html_and_app_js_wire_pwa_and_android_app_link(self) -> None:
        html = (DOCS / "index.html").read_text(encoding="utf-8")
        app = (DOCS / "app.js").read_text(encoding="utf-8")
        tools_js = (DOCS / "js" / "tools_directory.js").read_text(encoding="utf-8")
        self.assertIn('rel="manifest" href="manifest.webmanifest"', html)
        self.assertIn('<h1 id="hub-title">Bootkit</h1>', html)
        self.assertIn('id="pwa-install-btn"', html)
        self.assertIn("https://github.com/tekocheng/bootkit/releases/latest", html)
        self.assertNotIn("https://github.com/tekocheng/kuro/releases", html)
        self.assertNotIn("https://github.com/tekocheng/kuro-releases", html)
        self.assertIn('repo: "tekocheng/bootkit"', tools_js)
        self.assertIn('repo: "tekocheng/nagi"', tools_js)
        self.assertIn('repo: "tekocheng/hone"', tools_js)
        self.assertNotIn('"tekocheng/kuro"', tools_js)
        self.assertIn('navigator.serviceWorker.register("sw.js"', app)
        self.assertIn("beforeinstallprompt", app)

        # Ensure asset version stays synced across index.html, app.js, and sw.js
        import re
        sw = (DOCS / "sw.js").read_text(encoding="utf-8")
        m_app = re.search(r'const\s+HUB_ASSET_VERSION\s*=\s*"([^"]+)"', app)
        m_idx = re.search(r'js/tools_directory\.js\?v=([A-Za-z0-9._-]+)', html)
        m_sw = re.search(r'js/tools_directory\.js\?v=([A-Za-z0-9._-]+)', sw)
        self.assertIsNotNone(m_app)
        self.assertIsNotNone(m_idx)
        self.assertIsNotNone(m_sw)
        self.assertEqual(m_app.group(1), m_idx.group(1))
        self.assertEqual(m_app.group(1), m_sw.group(1))

        # Verify legacy Kuro/KerneLab feed entries are remapped to public bootkit and Nagi/Hone are appended
        node = shutil.which("node")
        if node:
            probe = subprocess.run(
                [
                    node,
                    "-e",
                    """
                    const tools = require('./docs/js/tools_directory.js');
                    const out = tools.selectDirectoryFeeds({
                      feeds: [
                        { id: 'kuro', type: 'github_release', repo: 'tekocheng/kuro', title: 'Kuro Android App', enabled: true, directory: true },
                        { id: 'kuro-git', type: 'github_release', repo: 'Tekocheng/Kuro.git/', title: 'Kuro Alt', enabled: true, directory: true },
                      ],
                    });
                    console.log(JSON.stringify(out.map((f) => f.repo)));
                    """,
                ],
                cwd=str(ROOT),
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(probe.returncode, 0, probe.stderr)
            self.assertEqual(json.loads(probe.stdout), ["tekocheng/nagi", "tekocheng/hone", "tekocheng/bootkit", "tekocheng/bootkit"])


if __name__ == "__main__":
    unittest.main()
