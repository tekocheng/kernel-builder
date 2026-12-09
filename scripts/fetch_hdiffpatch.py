#!/usr/bin/env python3
"""Take hdiffz and hpatchz out of a downloaded HDiffPatch release ZIP.

Usage: fetch_hdiffpatch.py ZIP DESTINATION [--sha256 HEX]

The release ZIP (hdiffpatch_<version>_bin_linux64.zip) holds linux64/hdiffz and
linux64/hpatchz. Only these two files are written, straight into DESTINATION, so a
path inside the ZIP cannot place anything elsewhere. The SHA-256 of the ZIP is
printed, and the run fails when --sha256 is given and does not match.
"""

from __future__ import annotations

import argparse
import hashlib
import sys
import zipfile
from pathlib import Path, PurePosixPath
from typing import NoReturn

TOOLS = ("hdiffz", "hpatchz")


def fail(message: str) -> NoReturn:
    print(f"::error::{message}", file=sys.stderr)
    raise SystemExit(1)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("archive")
    parser.add_argument("destination")
    parser.add_argument("--sha256", default="")
    args = parser.parse_args()

    archive = Path(args.archive)
    if not archive.is_file():
        fail(f"HDiffPatch archive not found: {archive}")
    digest = hashlib.sha256(archive.read_bytes()).hexdigest()
    expected = args.sha256.strip().lower()
    if expected and digest != expected:
        fail(f"HDiffPatch archive SHA-256 mismatch: expected {expected}, got {digest}")

    destination = Path(args.destination)
    destination.mkdir(parents=True, exist_ok=True)
    try:
        with zipfile.ZipFile(archive) as bundle:
            found: dict[str, zipfile.ZipInfo] = {}
            for info in bundle.infolist():
                parts = PurePosixPath(info.filename).parts
                if len(parts) == 2 and parts[0] == "linux64" and parts[1] in TOOLS and not info.is_dir():
                    found[parts[1]] = info
            missing = [tool for tool in TOOLS if tool not in found]
            if missing:
                fail(f"HDiffPatch archive has no linux64/{', linux64/'.join(missing)}")
            for tool, info in found.items():
                target = destination / tool
                target.write_bytes(bundle.read(info))
                target.chmod(0o755)
    except zipfile.BadZipFile:
        fail(f"HDiffPatch archive is not a valid ZIP: {archive}")

    print(f"sha256={digest}")


if __name__ == "__main__":
    main()
