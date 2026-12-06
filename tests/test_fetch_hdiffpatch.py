from __future__ import annotations

import hashlib
import os
import platform
import re
import subprocess
import tempfile
import unittest
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "fetch_hdiffpatch.py"
BUILD = (ROOT / "scripts" / "build.sh").read_text(encoding="utf-8")


def make_zip(path: Path, names: dict[str, bytes]) -> str:
    with zipfile.ZipFile(path, "w") as bundle:
        for name, data in names.items():
            bundle.writestr(name, data)
    return hashlib.sha256(path.read_bytes()).hexdigest()


GOOD = {"linux64/hdiffz": b"#!/bin/sh\necho hdiffz\n", "linux64/hpatchz": b"#!/bin/sh\necho hpatchz\n", "linux64/README": b"x"}


def run(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run(["python3", str(SCRIPT), *args], capture_output=True, text=True)


class FetchScriptTests(unittest.TestCase):
    def test_the_two_tools_are_extracted_and_executable(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            archive = Path(tmp) / "h.zip"
            digest = make_zip(archive, GOOD)
            done = run(str(archive), f"{tmp}/out")
            self.assertEqual(done.returncode, 0, done.stderr)
            self.assertEqual(done.stdout.strip(), f"sha256={digest}")
            for tool in ("hdiffz", "hpatchz"):
                path = Path(tmp, "out", tool)
                self.assertTrue(os.access(path, os.X_OK), tool)
            self.assertEqual(sorted(p.name for p in Path(tmp, "out").iterdir()), ["hdiffz", "hpatchz"])

    def test_a_matching_sha256_passes_and_a_wrong_one_stops(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            archive = Path(tmp) / "h.zip"
            digest = make_zip(archive, GOOD)
            self.assertEqual(run(str(archive), f"{tmp}/ok", "--sha256", digest.upper()).returncode, 0)
            bad = run(str(archive), f"{tmp}/bad", "--sha256", "0" * 64)
            self.assertNotEqual(bad.returncode, 0)
            self.assertIn("mismatch", bad.stderr)
            self.assertFalse(Path(tmp, "bad").exists())

    def test_a_missing_tool_or_a_bad_zip_stops(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            archive = Path(tmp) / "h.zip"
            make_zip(archive, {"linux64/hdiffz": b"x"})
            self.assertIn("hpatchz", run(str(archive), f"{tmp}/a").stderr)
            junk = Path(tmp) / "junk.zip"
            junk.write_bytes(b"not a zip")
            self.assertNotEqual(run(str(junk), f"{tmp}/b").returncode, 0)
            self.assertNotEqual(run(f"{tmp}/none.zip", f"{tmp}/c").returncode, 0)

    def test_paths_in_the_zip_cannot_write_elsewhere(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            archive = Path(tmp) / "h.zip"
            make_zip(archive, {**GOOD, "../evil": b"x", "linux64/../../evil2": b"x", "/abs": b"x", "other/linux64/hdiffz": b"x"})
            done = run(str(archive), f"{tmp}/out")
            self.assertEqual(done.returncode, 0, done.stderr)
            self.assertEqual(Path(tmp, "out", "hdiffz").read_bytes(), GOOD["linux64/hdiffz"])
            self.assertEqual(sorted(p.name for p in Path(tmp, "out").iterdir()), ["hdiffz", "hpatchz"])
            self.assertFalse(Path(tmp, "evil").exists() or Path(tmp, "evil2").exists())


class BuildFunctionTests(unittest.TestCase):
    def function_text(self) -> str:
        match = re.search(r"^build_hdiffz\(\) \{\n.*?^\}\n", BUILD, re.S | re.M)
        assert match
        return match.group(0)

    def test_the_default_version_matches_the_bouquet_ci(self) -> None:
        self.assertIn('HDIFFPATCH_VERSION="${HDIFFPATCH_VERSION:-v4.12.2}"', BUILD)
        self.assertNotIn("make -C", self.function_text())
        self.assertNotIn("git ", self.function_text())

    @unittest.skipUnless(platform.machine() == "x86_64", "the release binaries are x86_64 only")
    def test_build_hdiffz_downloads_checks_and_records_the_version(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            fixture = Path(tmp) / "fixture.zip"
            digest = make_zip(fixture, GOOD)
            script = f'''
set -euo pipefail
ROOT="{ROOT}"; SRC="{tmp}/src"; RELEASE="{tmp}/release"; mkdir -p "$RELEASE"
log() {{ echo "log: $*"; }}
die() {{ echo "die: $*" >&2; exit 1; }}
curl() {{ local out; while [[ $# -gt 0 ]]; do [[ "$1" == "-o" ]] && out="$2"; echo "url: $1" >> "{tmp}/curl.log"; shift; done; cp "{fixture}" "$out"; }}
HDIFFPATCH_VERSION="${{HDIFFPATCH_VERSION:-v4.12.2}}"; HDIFFPATCH_SHA256="${{HDIFFPATCH_SHA256:-}}"
{self.function_text()}
build_hdiffz
echo "$HDIFFZ|$HPATCHZ_HOST"
'''
            done = subprocess.run(["bash", "-c", script], capture_output=True, text=True)
            self.assertEqual(done.returncode, 0, done.stderr)
            self.assertIn("/hdiffz|", done.stdout)
            self.assertIn("https://github.com/sisong/HDiffPatch/releases/download/v4.12.2/hdiffpatch_v4.12.2_bin_linux64.zip", Path(tmp, "curl.log").read_text())
            info = Path(tmp, "release", "hdiffpatch-version.txt").read_text()
            self.assertIn("version=v4.12.2", info)
            self.assertIn(f"sha256={digest}", info)
            wrong = subprocess.run(["bash", "-c", script], capture_output=True, text=True, env={**os.environ, "HDIFFPATCH_SHA256": "0" * 64})
            self.assertNotEqual(wrong.returncode, 0)


if __name__ == "__main__":
    unittest.main()
