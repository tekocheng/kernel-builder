#!/usr/bin/env python3
"""Unit tests for scripts/record_build_stats.py."""

from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
import record_build_stats as rbs  # noqa: E402


CCACHE4_SAMPLE = """\
Summary:
  Hits:             1234 / 1500 (82.27 %)
    Direct:         1100 / 1500 (73.33 %)
    Preprocessed:    134 /  400 (33.50 %)
  Misses:            266
  Cache size (GB):  1.23 / 2.00 (61.50 %)
"""

CCACHE3_SAMPLE = """\
cache directory                     /home/runner/.ccache
cache hit (direct)                 120
cache hit (preprocessed)            30
cache miss                          50
cache size                       512.0 Mbytes
max cache size                     2.0 Gbytes
"""


class BuildStatsTests(unittest.TestCase):
    def test_format_duration_variants(self) -> None:
        self.assertEqual(rbs.format_duration(0), "0s")
        self.assertEqual(rbs.format_duration(45), "45s")
        self.assertEqual(rbs.format_duration(125), "2m 05s")
        self.assertEqual(rbs.format_duration(3661), "1h 01m 01s")
        self.assertEqual(rbs.format_duration(None), "")

    def test_parse_ccache_v4_stats(self) -> None:
        parsed = rbs.parse_ccache_stats(CCACHE4_SAMPLE)
        self.assertEqual(parsed["hits"], 1234)
        self.assertEqual(parsed["misses"], 266)
        self.assertEqual(parsed["total"], 1500)
        self.assertEqual(parsed["hit_rate_pct"], 82.3)
        self.assertIn("1.23 / 2.00 GB", str(parsed["cache_size"]))

    def test_parse_ccache_v3_stats(self) -> None:
        parsed = rbs.parse_ccache_stats(CCACHE3_SAMPLE)
        self.assertEqual(parsed["hits"], 150)
        self.assertEqual(parsed["misses"], 50)
        self.assertEqual(parsed["total"], 200)
        self.assertEqual(parsed["hit_rate_pct"], 75.0)
        self.assertEqual(parsed["cache_size"], "512.0 Mbytes")

    def test_cli_writes_json_summary(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_str:
            tmp = Path(tmp_str)
            cc_file = tmp / "ccache.txt"
            cc_file.write_text(CCACHE4_SAMPLE, encoding="utf-8")
            out = tmp / "build-stats.json"
            proc = subprocess.run(
                [
                    sys.executable,
                    str(ROOT / "scripts" / "record_build_stats.py"),
                    "--output",
                    str(out),
                    "--start-epoch",
                    "1000",
                    "--end-epoch",
                    "1425",
                    "--ccache-stats-file",
                    str(cc_file),
                ],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(proc.returncode, 0, proc.stderr)
            data = json.loads(out.read_text(encoding="utf-8"))
            self.assertEqual(data["duration_seconds"], 425)
            self.assertEqual(data["duration_human"], "7m 05s")
            self.assertEqual(data["ccache_hit_rate_pct"], 82.3)
            self.assertIn("duration `7m 05s`", data["summary"])
            self.assertIn("ccache `82.3%`", data["summary"])


if __name__ == "__main__":
    unittest.main()
