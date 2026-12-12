"""Unit tests for Inter-Release KMI / Symbol CRC & Binary Size Auto-Diff (Patch 0007)."""

from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import check_kmi_symvers  # noqa: E402
import diff_release_audit  # noqa: E402


class TestKmiSizeAutoDiff(unittest.TestCase):
    def test_symvers_digest_and_compact_summary(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            t = Path(tmp)
            base = t / "base.symvers"
            ok_var = t / "ok.symvers"
            bad_var = t / "bad.symvers"
            base.write_text(
                "0x11111111\tsym_a\tvmlinux\tEXPORT_SYMBOL\n"
                "0x22222222\tsym_b\tvmlinux\tEXPORT_SYMBOL\n",
                encoding="utf-8",
            )
            ok_var.write_text(
                "0x11111111\tsym_a\tvmlinux\tEXPORT_SYMBOL\n"
                "0x22222222\tsym_b\tvmlinux\tEXPORT_SYMBOL\n"
                "0x33333333\tksu_extra\tvmlinux\tEXPORT_SYMBOL\n",
                encoding="utf-8",
            )
            bad_var.write_text(
                "0x99999999\tsym_a\tvmlinux\tEXPORT_SYMBOL\n",
                encoding="utf-8",
            )

            res_ok = check_kmi_symvers.run_check(base, [("ksu-next", ok_var)])
            self.assertEqual(res_ok["status"], "ok")
            self.assertEqual(len(res_ok["base_digest"]), 16)
            self.assertEqual(res_ok["changed_total"], 0)
            self.assertEqual(res_ok["removed_total"], 0)
            self.assertEqual(res_ok["added_total"], 1)

            c_ok = check_kmi_symvers.compact_kmi_summary(res_ok)
            self.assertIsNotNone(c_ok)
            assert c_ok is not None
            self.assertEqual(c_ok["status"], "ok")
            self.assertEqual(c_ok["digest"], res_ok["base_digest"])

            res_bad = check_kmi_symvers.run_check(base, [("ksu-next", bad_var)])
            self.assertEqual(res_bad["status"], "mismatch")
            c_bad = check_kmi_symvers.compact_kmi_summary(res_bad)
            assert c_bad is not None
            self.assertEqual(c_bad["changed_count"], 1)
            self.assertEqual(c_bad["removed_count"], 1)
            self.assertEqual(c_bad["changed_sample"], ["sym_a"])
            self.assertEqual(c_bad["removed_sample"], ["sym_b"])

            cmp = check_kmi_symvers.compare_kmi_summaries(c_ok, c_bad)
            self.assertTrue(cmp["has_data"])
            self.assertEqual(cmp["prev_status"], "ok")
            self.assertEqual(cmp["cur_status"], "mismatch")
            self.assertTrue(any("KMI ABI regressed" in w for w in cmp["warnings"]))

    def test_collect_snapshot_and_diff_kmi_and_zip_size(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            t = Path(tmp)
            art = t / "artifacts" / "evo"
            art.mkdir(parents=True)
            zip_file = art / "Kernel-EvoX.zip"
            zip_file.write_bytes(b"Z" * (28 * 1024 * 1024))
            (art / "kmi-check.json").write_text(
                json.dumps(
                    {
                        "status": "mismatch",
                        "base_symbols": 4200,
                        "base_digest": "abcdef0123456789",
                        "variants": {
                            "kernelsu-next": {
                                "ok": False,
                                "changed": ["vfs_read"],
                                "removed": ["filp_open"],
                                "added_count": 3,
                            }
                        },
                    }
                ),
                encoding="utf-8",
            )
            (art / "build-manifest.json").write_text(
                json.dumps(
                    {
                        "device": {"key": "marble"},
                        "source": {"key": "evolutionx", "commit": "1234567890ab"},
                        "manager": {"key": "kernelsu-next"},
                        "artifacts": [{"name": "Kernel-EvoX.zip"}],
                        "build": {
                            "audit": {
                                "image_size_bytes": 20 * 1024 * 1024,
                                "modules_count": 12,
                                "dtbs_count": 2,
                                "config": {"lto": "thin", "cfi": "y", "tracked": {"KSU": "y"}},
                            }
                        },
                    }
                ),
                encoding="utf-8",
            )

            cur = diff_release_audit.collect_audit_snapshot(t / "artifacts")
            self.assertEqual(len(cur["entries"]), 1)
            e = cur["entries"][0]
            self.assertEqual(e["zip_size_bytes"], 28 * 1024 * 1024)
            self.assertEqual(e["kmi"]["status"], "mismatch")
            self.assertEqual(e["kmi"]["changed_count"], 1)

            prev = {
                "v": 1,
                "device": "marble",
                "source": "evolutionx",
                "entries": [
                    {
                        "key": "evolutionx/kernelsu-next",
                        "zip_name": "Kernel-EvoX.zip",
                        "image_size_bytes": 19 * 1024 * 1024,
                        "zip_size_bytes": 25 * 1024 * 1024,
                        "modules_count": 12,
                        "dtbs_count": 2,
                        "lto": "thin",
                        "cfi": "y",
                        "tracked": {"KSU": "y"},
                        "kmi": {
                            "status": "ok",
                            "base_symbols": 4200,
                            "changed_count": 0,
                            "removed_count": 0,
                            "added_count": 2,
                            "digest": "abcdef0123456789",
                        },
                    }
                ],
            }

            diff = diff_release_audit.diff_snapshots(cur, prev, "evo-r10")
            self.assertTrue(any("ZIP size changed by +3.00 MiB" in w for w in diff["warnings"]), diff["warnings"])
            self.assertTrue(any("KMI ABI regressed" in w for w in diff["warnings"]), diff["warnings"])

            md = diff_release_audit.render_diff_markdown(diff)
            self.assertIn("| ZIP Size |", md)
            self.assertIn("| KMI / ABI |", md)
            self.assertIn("+3.00 MiB", md)
            self.assertIn("**MISMATCH**", md)

            dm = diff_release_audit.render_admin_summary(diff)
            self.assertIn("ZIP 28.00 MiB (+3.00 MiB)", dm)
            self.assertIn("KMI OK->MISMATCH (1ch/1rm)", dm)

    def test_bot_diff_and_hub_kmi_zip_parsing(self) -> None:
        js_bot = """
import { formatReleaseDiff } from './bot/worker.js';
const oldAudit = {
  v: 1, device: 'marble', source: 'evolutionx', kernel_commit: 'aaaa11112222',
  entries: [{
    key: 'evolutionx/kernelsu-next', zip_name: 'Evo.zip',
    image_size_bytes: 20 * 1024 * 1024, zip_size_bytes: 25 * 1024 * 1024,
    modules_count: 10, lto: 'thin', cfi: 'y', tracked: { KSU: 'y' },
    kmi: { status: 'ok', base_symbols: 4000, changed_count: 0, removed_count: 0, digest: '1111222233334444' }
  }]
};
const newAudit = {
  v: 1, device: 'marble', source: 'evolutionx', kernel_commit: 'bbbb33334444',
  entries: [{
    key: 'evolutionx/kernelsu-next', zip_name: 'Evo.zip',
    image_size_bytes: 21 * 1024 * 1024, zip_size_bytes: 28 * 1024 * 1024,
    modules_count: 10, lto: 'thin', cfi: 'y', tracked: { KSU: 'y' },
    kmi: { status: 'mismatch', base_symbols: 4000, changed_count: 2, removed_count: 1, digest: '1111222233334444' }
  }]
};
const older = { tag_name: 'evo-r1', published_at: '2026-01-01T00:00:00Z', body: `<!-- release-audit:${JSON.stringify(oldAudit)} -->`, assets: [] };
const newer = { tag_name: 'evo-r2', published_at: '2026-01-02T00:00:00Z', body: `<!-- release-audit:${JSON.stringify(newAudit)} -->`, assets: [] };
const out = formatReleaseDiff(older, newer, 'tekocheng/kernel-builder', 'evolutionx');
if (!out.text.includes('ZIP 25.0 MiB -&gt; 28.0 MiB (+3.00 MiB)')) throw new Error('missing ZIP delta: ' + out.text);
if (!out.text.includes('KMI OK -&gt; MISMATCH (2 CRC / 1 rm)')) throw new Error('missing KMI transition: ' + out.text);
if (!out.text.includes('KMI ABI regressed')) throw new Error('missing KMI alert: ' + out.text);
console.log('BOT_DIFF_OK');
"""
        res = subprocess.run(["node", "--input-type=module", "-e", js_bot], cwd=ROOT, capture_output=True, text=True, check=False)
        self.assertEqual(res.returncode, 0, res.stderr + res.stdout)
        self.assertIn("BOT_DIFF_OK", res.stdout)

        js_hub = """
const hub = require('./docs/app.js');
const audit = {
  v: 1, source: 'evolutionx',
  entries: [{
    key: 'evolutionx/kernelsu-next',
    image_size_bytes: 20 * 1024 * 1024,
    zip_size_bytes: 26 * 1024 * 1024,
    kmi: { status: 'ok', base_symbols: 4100, changed_count: 0, removed_count: 0, digest: 'aabbccdd11223344' }
  }]
};
const rel = { tag_name: 'evo-r2', published_at: '2026-01-02T00:00:00Z', body: `<!-- release-audit:${JSON.stringify(audit)} -->`, assets: [] };
const m = hub.parseBuildMetrics(rel);
if (m.zipMiB !== 26) throw new Error('bad zipMiB: ' + m.zipMiB);
if (m.kmiStatus !== 'ok' || m.kmiDigest !== 'aabbccdd11223344') throw new Error('bad kmi: ' + JSON.stringify(m));
const k = hub.parseKmiInfo(rel);
if (!k || k.baseSymbols !== 4100) throw new Error('bad parseKmiInfo: ' + JSON.stringify(k));
console.log('HUB_KMI_OK');
"""
        res2 = subprocess.run(["node", "-e", js_hub], cwd=ROOT, capture_output=True, text=True, check=False)
        self.assertEqual(res2.returncode, 0, res2.stderr + res2.stdout)
        self.assertIn("HUB_KMI_OK", res2.stdout)


if __name__ == "__main__":
    unittest.main()
