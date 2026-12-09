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

from tests.helpers import read_build_sources

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "fetch_hdiffpatch.py"
BUILD = read_build_sources()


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


PIN = "432886341e6099adeb5223427454e9bc0b565f81edfbe2e3387f804611c07e4a"


def pin_block() -> str:
    match = re.search(r'^HDIFFPATCH_VERSION=.*?^fi\n', BUILD, re.S | re.M)
    assert match, "HDIFFPATCH_VERSION block not found in build.sh"
    return match.group(0)


def resolve(**env: str) -> tuple[str, str]:
    script = pin_block() + '\nprintf "%s|%s" "${HDIFFPATCH_VERSION}" "${HDIFFPATCH_SHA256}"\n'
    done = subprocess.run(["bash", "-euc", script], capture_output=True, text=True, env={"PATH": "/usr/bin:/bin", **env})
    assert done.returncode == 0, done.stderr
    version, _, sha = done.stdout.partition("|")
    return version, sha


class PinTests(unittest.TestCase):
    def test_the_default_version_is_pinned_to_the_checked_zip(self) -> None:
        self.assertEqual(resolve(), ("v4.12.2", PIN))
        self.assertRegex(PIN, r"^[0-9a-f]{64}$")
        self.assertIn(PIN, (ROOT / "README.md").read_text(encoding="utf-8"))

    def test_another_version_is_not_held_to_the_v4_12_2_hash(self) -> None:
        self.assertEqual(resolve(HDIFFPATCH_VERSION="v4.12.1"), ("v4.12.1", ""))

    def test_the_hash_can_be_replaced_or_turned_off(self) -> None:
        self.assertEqual(resolve(HDIFFPATCH_SHA256="ab" * 32)[1], "ab" * 32)
        self.assertEqual(resolve(HDIFFPATCH_SHA256="")[1], "")
        self.assertEqual(resolve(HDIFFPATCH_VERSION="v5.1.3", HDIFFPATCH_SHA256=PIN)[1], PIN)

    @unittest.skipUnless(platform.machine() == "x86_64", "the release binaries are x86_64 only")
    def test_a_different_zip_stops_the_build_with_the_default_pin(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            fixture = Path(tmp) / "fixture.zip"
            make_zip(fixture, GOOD)
            body = re.search(r"^build_hdiffz\(\) \{\n.*?^\}\n", BUILD, re.S | re.M).group(0)
            script = f'''
set -euo pipefail
ROOT="{ROOT}"; SRC="{tmp}/src"; RELEASE="{tmp}/release"; mkdir -p "$RELEASE"
log() {{ echo "log: $*"; }}
die() {{ echo "die: $*" >&2; exit 1; }}
curl() {{ local out; while [[ $# -gt 0 ]]; do [[ "$1" == "-o" ]] && out="$2"; shift; done; cp "{fixture}" "$out"; }}
{pin_block()}
{body}
build_hdiffz
'''
            done = subprocess.run(["bash", "-c", script], capture_output=True, text=True, env={"PATH": "/usr/bin:/bin"})
            self.assertNotEqual(done.returncode, 0)
            self.assertIn(f"expected {PIN}", done.stderr)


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
