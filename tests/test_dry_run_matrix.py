#!/usr/bin/env python3
"""Unit tests for multi-source compatibility matrix dry-run planning & summary."""

from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
import summarize_dry_run as sdr  # noqa: E402


class DryRunMatrixTests(unittest.TestCase):
    def test_resolve_matrix_sources_expands_all_and_single(self) -> None:
        all_sources = sdr.resolve_matrix_sources("all")
        self.assertEqual(
            all_sources,
            ["aospa-shadedark", "bianca", "crdroid", "evolutionx", "infinityx", "lineage", "lunaris", "pixelos"],
        )
        self.assertNotIn("custom", all_sources)
        self.assertEqual(sdr.resolve_matrix_sources("pixelos"), ["pixelos"])
        with self.assertRaises(SystemExit):
            sdr.resolve_matrix_sources("custom")
        with self.assertRaises(SystemExit):
            sdr.resolve_matrix_sources("nonexistent")

    def test_record_and_summarize_matrix_markdown_and_telegram(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            res_dir = tmp / "results"
            rel_ok = res_dir / "dry-run-marble-aospa-shadedark-r1"
            rel_ok.mkdir(parents=True)
            (rel_ok / "kernel-audit.json").write_text(
                json.dumps({"summary": "LTO=thin · CFI=y · KSU=y · SUSFS=y · NTSYNC=y", "warnings": []}),
                encoding="utf-8",
            )
            (rel_ok / "extra-kconfig-status.txt").write_text("12/12 kept\n", encoding="utf-8")
            sdr.record_result(
                rel_ok,
                source="aospa-shadedark",
                device="marble",
                manager="kernelsu-next",
                susfs="latest",
                nomount="none",
                droidspaces="false",
                extra_kconfig="gaming",
                toolchain="android-r596125",
                lto="thin",
                outcome="success",
            )

            rel_fail = res_dir / "dry-run-marble-evolutionx-r1"
            rel_fail.mkdir(parents=True)
            (rel_fail / "build-error-summary.txt").write_text(
                "drivers/misc/ntsync.c:402: error: undeclared identifier\n",
                encoding="utf-8",
            )
            sdr.record_result(
                rel_fail,
                source="evolutionx",
                device="marble",
                manager="kernelsu-next",
                susfs="latest",
                nomount="none",
                droidspaces="false",
                extra_kconfig="gaming",
                toolchain="android-r510928",
                lto="thin",
                outcome="failure",
            )

            summary_md = tmp / "summary.md"
            proc = subprocess.run(
                [
                    sys.executable,
                    str(ROOT / "scripts" / "summarize_dry_run.py"),
                    "--summarize",
                    "--results-dir",
                    str(res_dir),
                    "--expected-sources-json",
                    json.dumps(["aospa-shadedark", "evolutionx", "pixelos"]),
                    "--step-summary",
                    str(summary_md),
                ],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(proc.returncode, 0, proc.stderr)
            md = summary_md.read_text(encoding="utf-8")
            self.assertIn("## Compatibility Matrix (Fast Dry-Run)", md)
            self.assertIn("**1/3 passed**", md)
            self.assertIn("| `aospa-shadedark` | PASS | `android-r596125` |", md)
            self.assertIn("| `evolutionx` | FAIL | `android-r510928` |", md)
            self.assertIn("drivers/misc/ntsync.c:402", md)
            self.assertIn("| `pixelos` | FAIL | n/a | n/a | — | No result artifact produced |", md)

            records = sdr.load_results(res_dir)
            tg_fail = sdr.render_telegram_summary(
                records,
                expected_sources=["aospa-shadedark", "evolutionx"],
                run_url="https://example.invalid/run/9",
            )
            self.assertIn("[FAIL] Dry-Run Matrix: 1/2 passed", tg_fail)
            self.assertIn("Failed: evolutionx", tg_fail)
            self.assertIn("Extra Kconfig: gaming", tg_fail)

            tg_ok = sdr.render_telegram_summary([records[0]], expected_sources=["aospa-shadedark"])
            self.assertIn("[PASS] Dry-Run Matrix: 1/1 passed", tg_ok)
            self.assertIn("Sources: aospa-shadedark", tg_ok)

    def test_dry_run_workflow_wires_parallel_matrix_and_summary(self) -> None:
        wf = (ROOT / ".github" / "workflows" / "dry-run.yml").read_text(encoding="utf-8")
        self.assertIn("          - all\n", wf)
        self.assertIn("fail-fast: false", wf)
        self.assertIn("max-parallel: 4", wf)
        self.assertIn("fromJson(needs.plan.outputs.sources)", wf)
        self.assertIn("scripts/summarize_dry_run.py", wf)
        self.assertIn("send_telegram:", wf)
        self.assertIn("inputs.kernel_source != 'all' && inputs.source_ref || ''", wf)
        self.assertNotIn("inputs.kernel_source == 'all' && '' ||", wf)


if __name__ == "__main__":
    unittest.main()
