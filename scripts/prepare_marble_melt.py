#!/usr/bin/env python3
"""Prepare a Pzqqt/AnyKernel3@Marble-Melt checkout using payloads from a Melt release ZIP.

Pzqqt/AnyKernel3@Marble-Melt tracks 11-byte dummy placeholders for Image*, _dtb/*,
_modules_hyperos/*, and bs_patches/*, and hardcodes Pzqqt's local vmlinux.symvers path
inside make_package.py. This helper safely extracts _modules_hyperos.7z and _dtb.7z
from an official Melt-marble-*.zip release, verifies real HyperOS modules and DTB files
(rejecting path traversal, symlinks, and leftover placeholders), copies the freshly
built kernel Image variants, and wires make_package.py to the compiled vmlinux.symvers.
"""

from __future__ import annotations

import argparse
import ipaddress
import json
import os
import posixpath
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import urllib.error
import urllib.parse
import zipfile
from pathlib import Path
from typing import Callable

ROOT = Path(__file__).resolve().parent.parent

try:
    from scripts.gh_http import (
        env_github_token,
        fetch_github_release_by_tag as _gh_fetch_release_by_tag,
        fetch_github_releases as _gh_fetch_releases,
    )
except ImportError:  # pragma: no cover - direct script invocation
    sys.path.insert(0, str(ROOT))
    from scripts.gh_http import (
        env_github_token,
        fetch_github_release_by_tag as _gh_fetch_release_by_tag,
        fetch_github_releases as _gh_fetch_releases,
    )

DEFAULT_MELT_RELEASES_REPO = "Pzqqt/android_kernel_xiaomi_marble"
DEFAULT_MELT_SEED_TAG = "melt-seed"
MELT_ASSET_RE = re.compile(r"^(?:Melt|Glow).*\.zip$", re.IGNORECASE)
MELT_DISABLE_VALUES = frozenset({"none", "off"})

REQUIRED_NESTED_ARCHIVES = ("_modules_hyperos.7z", "_dtb.7z")
REQUIRED_LOAD_FILES = (
    ("_vendor_boot_modules", "modules.load"),
    ("_vendor_boot_modules", "modules.load.recovery"),
    ("_vendor_dlkm_modules", "modules.load"),
)
SYMVERS_LINE_RE = re.compile(r"(?m)^VMLINUX_SYMVERS_FILE\s*=\s*.*$")
PACKAGE_NAME_MULTI_RE = re.compile(r'(?m)^(PACKAGE_NAME_MULTI\s*=\s*["\'])(?:Melt|Glow)-[^"\']*?(%s)(?:-multi)?(\.zip["\']\s*)$')
MIN_BINARY_BYTES = 64
MIN_ARCHIVE_BYTES = 32


class PrepareError(RuntimeError):
    """Raised when the Melt release ZIP or AnyKernel3 tree fails validation."""


def validate_release_zip_url(raw_url: str) -> str:
    """Validate an optional HTTPS URL pointing to a Melt release ZIP."""
    url = raw_url.strip()
    if not url:
        return ""
    if any(ch.isspace() or ord(ch) < 32 or ord(ch) == 127 for ch in url):
        raise PrepareError("melt_release_zip_url must not contain whitespace or control characters")
    parsed = urllib.parse.urlsplit(url)
    if parsed.scheme.lower() != "https":
        raise PrepareError("melt_release_zip_url must use https://")
    if not parsed.hostname:
        raise PrepareError("melt_release_zip_url must include a valid hostname")
    if parsed.username is not None or parsed.password is not None:
        raise PrepareError("melt_release_zip_url must not embed credentials")

    host = parsed.hostname.lower().rstrip(".")
    if host in {"localhost", "localhost.localdomain"} or host.endswith(".localhost"):
        raise PrepareError(f"melt_release_zip_url host '{host}' is not allowed")
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        ip = None
    if ip is not None and (
        ip.is_loopback or ip.is_private or ip.is_link_local or ip.is_unspecified or ip.is_multicast
    ):
        raise PrepareError(f"melt_release_zip_url IP '{host}' is not allowed")
    return url


def fetch_github_releases(repo: str, per_page: int = 50) -> list[dict]:
    """Fetch recent GitHub releases for owner/repo."""
    if not re.fullmatch(r"[A-Za-z0-9._-]+/[A-Za-z0-9._-]+", repo):
        raise PrepareError(f"Invalid GitHub repository for Melt releases: {repo!r}")
    try:
        return _gh_fetch_releases(
            repo,
            token=env_github_token(),
            per_page=per_page,
            user_agent="kernel-builder-marble-melt/1.0",
        )
    except (urllib.error.URLError, OSError, json.JSONDecodeError, ValueError) as exc:
        raise PrepareError(f"Failed to query GitHub releases for {repo}: {exc}") from exc


def fetch_github_release_by_tag(repo: str, tag: str) -> dict | None:
    """Fetch a single published GitHub release by exact tag name, returning None on 404."""
    if not re.fullmatch(r"[A-Za-z0-9._-]+/[A-Za-z0-9._-]+", repo):
        raise PrepareError(f"Invalid GitHub repository for Melt releases: {repo!r}")
    clean_tag = tag.strip()
    if not clean_tag:
        return None
    try:
        return _gh_fetch_release_by_tag(
            repo,
            clean_tag,
            token=env_github_token(),
            user_agent="kernel-builder-marble-melt/1.0",
        )
    except (urllib.error.URLError, OSError, json.JSONDecodeError, ValueError) as exc:
        raise PrepareError(f"Failed to query GitHub release tag {clean_tag!r} for {repo}: {exc}") from exc


def _pick_melt_asset_url(
    releases: list[dict],
    *,
    seed_tag: str = DEFAULT_MELT_SEED_TAG,
    seed_only: bool = False,
) -> str:
    """Pick a Melt/Glow flasher ZIP URL from non-draft GitHub releases.

    Pass 1 prefers a dedicated `seed_tag` release (e.g. `melt-seed`) and accepts any `.zip`
    asset uploaded there. Unless `seed_only=True`, Pass 2 scans all non-draft releases for
    `Melt*.zip` or `Glow*.zip`.
    """
    non_drafts = [rel for rel in releases if isinstance(rel, dict) and not rel.get("draft")]
    clean_tag = seed_tag.strip().lower()
    if clean_tag:
        for release in non_drafts:
            if str(release.get("tag_name") or "").strip().lower() != clean_tag:
                continue
            for asset in release.get("assets") or []:
                if not isinstance(asset, dict):
                    continue
                name = str(asset.get("name", ""))
                dl_url = str(asset.get("browser_download_url", ""))
                if name.lower().endswith(".zip") and dl_url:
                    return validate_release_zip_url(dl_url)

    if seed_only:
        return ""

    for release in non_drafts:
        body = str(release.get("body") or "")
        if "(boot-image menu)" in body or "osm0sis/AnyKernel3" in body:
            continue
        for asset in release.get("assets") or []:
            if not isinstance(asset, dict):
                continue
            name = str(asset.get("name", ""))
            dl_url = str(asset.get("browser_download_url", ""))
            if MELT_ASSET_RE.fullmatch(name) and dl_url:
                return validate_release_zip_url(dl_url)
    return ""


def resolve_latest_melt_release_zip_url(
    repo: str = DEFAULT_MELT_RELEASES_REPO,
    *,
    repos: list[str] | tuple[str, ...] | None = None,
    seed_tag: str = DEFAULT_MELT_SEED_TAG,
    seed_only: bool = False,
    allow_missing: bool = False,
    fetcher: Callable[[str], list[dict]] = fetch_github_releases,
    tag_fetcher: Callable[[str, str], dict | None] | None = None,
) -> str:
    """Resolve the Melt/Glow flasher ZIP asset URL from GitHub Releases."""
    raw_repos = list(repos) if repos else [repo]
    candidates: list[str] = []
    for item in raw_repos:
        cleaned = item.strip()
        if cleaned and cleaned not in candidates:
            candidates.append(cleaned)
    if not candidates:
        candidates = [DEFAULT_MELT_RELEASES_REPO]

    effective_tag_fetcher = (
        tag_fetcher
        if tag_fetcher is not None
        else (fetch_github_release_by_tag if fetcher is fetch_github_releases else None)
    )
    clean_seed_tag = seed_tag.strip()

    errors: list[str] = []
    for candidate in candidates:
        if effective_tag_fetcher is not None and clean_seed_tag:
            try:
                seed_release = effective_tag_fetcher(candidate, clean_seed_tag)
            except PrepareError as exc:
                errors.append(str(exc))
                print(f"::warning::{exc}", file=sys.stderr)
                seed_release = None
            if seed_release is not None:
                matched = _pick_melt_asset_url([seed_release], seed_tag=seed_tag, seed_only=True)
                if matched:
                    return matched
            if seed_only:
                continue

        try:
            releases = fetcher(candidate)
        except PrepareError as exc:
            errors.append(str(exc))
            if allow_missing or len(candidates) > 1:
                print(f"::warning::{exc}", file=sys.stderr)
                continue
            raise
        matched = _pick_melt_asset_url(releases, seed_tag=seed_tag, seed_only=seed_only)
        if matched:
            return matched

    searched = ", ".join(candidates)
    if seed_only and clean_seed_tag:
        detail = (
            f"No .zip asset found in published GitHub release tag '{clean_seed_tag}' of {searched}. "
            f"Upload a Melt/Glow flasher ZIP to a published release tagged '{clean_seed_tag}' first."
        )
    else:
        detail = f"No Melt/Glow flasher ZIP asset found in GitHub releases of {searched}"
    if allow_missing:
        print(f"::warning::{detail}", file=sys.stderr)
        return ""
    if errors:
        detail = f"{detail} ({'; '.join(errors)})"
    raise PrepareError(detail)


def resolve_release_zip_url(
    raw_value: str,
    *,
    repo: str = DEFAULT_MELT_RELEASES_REPO,
    repos: list[str] | tuple[str, ...] | None = None,
    seed_tag: str = DEFAULT_MELT_SEED_TAG,
    seed_only: bool = False,
    allow_missing: bool = False,
    fetcher: Callable[[str], list[dict]] = fetch_github_releases,
    tag_fetcher: Callable[[str, str], dict | None] | None = None,
) -> str:
    """Resolve 'auto' to the Melt/Glow seed release ZIP URL, or validate an explicit HTTPS URL."""
    val = raw_value.strip()
    if not val or val.lower() in MELT_DISABLE_VALUES:
        return ""
    if val.lower() == "auto":
        return resolve_latest_melt_release_zip_url(
            repo=repo,
            repos=repos,
            seed_tag=seed_tag,
            seed_only=seed_only,
            allow_missing=allow_missing,
            fetcher=fetcher,
            tag_fetcher=tag_fetcher,
        )
    return validate_release_zip_url(val)


def _is_safe_relpath(raw_path: str) -> bool:
    if not raw_path or "\x00" in raw_path:
        return False
    normalized = raw_path.replace("\\", "/")
    if normalized.startswith("/"):
        return False
    if re.match(r"^[A-Za-z]:", normalized):
        return False
    if normalized in {".", "./"}:
        return True
    parts = [part for part in normalized.split("/") if part not in {"", "."}]
    if not parts or any(part == ".." for part in parts):
        return False
    return True


def _extract_nested_7z_from_zip(release_zip: Path, staging_dir: Path) -> tuple[Path, Path]:
    if not release_zip.is_file():
        raise PrepareError(f"Melt release ZIP not found: {release_zip}")
    try:
        zf = zipfile.ZipFile(release_zip, "r")
    except zipfile.BadZipFile as exc:
        raise PrepareError(f"Invalid Melt release ZIP: {release_zip}") from exc

    found: dict[str, zipfile.ZipInfo] = {}
    with zf:
        for info in zf.infolist():
            if not _is_safe_relpath(info.filename):
                raise PrepareError(f"Unsafe path in Melt release ZIP: {info.filename!r}")
            mode = (info.external_attr >> 16) & 0o170000
            if stat.S_ISLNK(mode):
                raise PrepareError(f"Symlink entry not allowed in Melt release ZIP: {info.filename!r}")
            clean_name = posixpath.normpath(info.filename.replace("\\", "/"))
            if clean_name in REQUIRED_NESTED_ARCHIVES:
                if clean_name in found:
                    raise PrepareError(f"Duplicate {clean_name} entry in Melt release ZIP")
                found[clean_name] = info

        missing = [name for name in REQUIRED_NESTED_ARCHIVES if name not in found]
        if missing:
            raise PrepareError(
                f"Melt release ZIP is missing required payload(s): {', '.join(missing)}"
            )

        staging_dir.mkdir(parents=True, exist_ok=True)
        outputs: dict[str, Path] = {}
        for name in REQUIRED_NESTED_ARCHIVES:
            dest = staging_dir / name
            with zf.open(found[name], "r") as src, dest.open("wb") as dst:
                shutil.copyfileobj(src, dst)
            if dest.stat().st_size < MIN_ARCHIVE_BYTES:
                raise PrepareError(f"Extracted {name} is too small ({dest.stat().st_size} bytes)")
            outputs[name] = dest

    return outputs["_modules_hyperos.7z"], outputs["_dtb.7z"]


def _resolve_seven_zip_bin(explicit: str | None = None) -> str:
    if explicit:
        return explicit
    for candidate in ("7za", "7z"):
        resolved = shutil.which(candidate)
        if resolved:
            return resolved
    raise PrepareError("Neither '7za' nor '7z' was found in PATH (install p7zip-full)")


def _inspect_7z_archive(seven_zip: str, archive: Path) -> None:
    proc = subprocess.run(
        [seven_zip, "l", "-slt", str(archive)],
        capture_output=True,
        text=True,
        check=False,
    )
    if proc.returncode != 0:
        detail = (proc.stderr or proc.stdout).strip()
        raise PrepareError(f"Failed to list {archive.name} with {seven_zip}: {detail}")

    in_entries = False
    current: dict[str, str] = {}

    def validate_entry(entry: dict[str, str]) -> None:
        if not entry:
            return
        entry_path = entry.get("Path", "")
        if entry_path and not _is_safe_relpath(entry_path):
            raise PrepareError(f"Unsafe path inside {archive.name}: {entry_path!r}")
        if entry.get("Symbolic Link", "").strip():
            raise PrepareError(f"Symlink entry not allowed inside {archive.name}: {entry_path!r}")
        mode_val = entry.get("Mode", "").strip()
        attrs_val = entry.get("Attributes", "").strip()
        # Reject POSIX symlink mode ('l...') and Windows reparse-point attribute ('L').
        win_attrs = attrs_val.split()[0] if attrs_val else ""
        if (
            mode_val.startswith("l")
            or " l" in f" {attrs_val}"
            or (win_attrs.isupper() and "L" in win_attrs)
        ):
            raise PrepareError(f"Symlink mode not allowed inside {archive.name}: {entry_path!r}")

    for raw_line in proc.stdout.splitlines():
        line = raw_line.strip()
        if line == "----------":
            in_entries = True
            current = {}
            continue
        if not in_entries:
            continue
        if not line:
            validate_entry(current)
            current = {}
            continue
        if " = " in line:
            key, val = line.split(" = ", 1)
            current[key.strip()] = val.strip()
    validate_entry(current)


def _safe_extract_7z(seven_zip: str, archive: Path, dest_dir: Path, wrapper_name: str) -> Path:
    _inspect_7z_archive(seven_zip, archive)
    dest_dir.mkdir(parents=True, exist_ok=True)
    proc = subprocess.run(
        [seven_zip, "x", "-y", "-bd", f"-o{dest_dir}", str(archive)],
        capture_output=True,
        text=True,
        check=False,
    )
    if proc.returncode != 0:
        detail = (proc.stderr or proc.stdout).strip()
        raise PrepareError(f"Failed to extract {archive.name}: {detail}")

    for root, dirs, files in os.walk(dest_dir, followlinks=False):
        root_path = Path(root)
        for name in [*dirs, *files]:
            candidate = root_path / name
            if candidate.is_symlink():
                raise PrepareError(f"Extracted symlink not allowed: {candidate.relative_to(dest_dir)}")

    entries = [p for p in dest_dir.iterdir() if p.name != "__MACOSX"]
    if len(entries) == 1 and entries[0].is_dir() and entries[0].name == wrapper_name:
        return entries[0]
    return dest_dir


def _assert_not_placeholder(path: Path, min_bytes: int = MIN_BINARY_BYTES) -> None:
    if not path.is_file():
        raise PrepareError(f"Expected file missing: {path}")
    size = path.stat().st_size
    with path.open("rb") as fh:
        head = fh.read(32)
    if head.strip().lower().startswith(b"placeholder"):
        raise PrepareError(f"Placeholder content detected in {path.name} ({size} bytes)")
    if size <= min_bytes:
        raise PrepareError(
            f"File {path.name} is unexpectedly small ({size} bytes; expected > {min_bytes} bytes)"
        )


def _validate_modules_dir(modules_dir: Path) -> dict[str, int]:
    for subdir, filename in REQUIRED_LOAD_FILES:
        load_path = modules_dir / subdir / filename
        if not load_path.is_file():
            raise PrepareError(f"Missing required module load list: {subdir}/{filename}")
        raw = load_path.read_bytes()
        if not raw.strip() or raw.strip().lower().startswith(b"placeholder"):
            raise PrepareError(f"Invalid or placeholder module load list: {subdir}/{filename}")

    counts = {"vendor_boot_ko": 0, "vendor_dlkm_ko": 0, "alt_ko": 0}
    for ko_path in sorted(modules_dir.rglob("*.ko")):
        if ko_path.name == "dummy.ko":
            raise PrepareError(f"Placeholder module {ko_path.relative_to(modules_dir)} must not be present")
        _assert_not_placeholder(ko_path, min_bytes=MIN_BINARY_BYTES)
        rel = ko_path.relative_to(modules_dir).parts
        if rel[0] == "_vendor_boot_modules":
            counts["vendor_boot_ko"] += 1
        elif rel[0] == "_vendor_dlkm_modules":
            counts["vendor_dlkm_ko"] += 1
        elif rel[0] == "_alt":
            counts["alt_ko"] += 1

    if counts["vendor_boot_ko"] == 0:
        raise PrepareError("No real .ko modules found under _modules_hyperos/_vendor_boot_modules")
    if counts["vendor_dlkm_ko"] == 0:
        raise PrepareError("No real .ko modules found under _modules_hyperos/_vendor_dlkm_modules")
    return counts


def _validate_dtb_dir(dtb_dir: Path) -> list[str]:
    dtb_file = dtb_dir / "dtb"
    if not dtb_file.is_file():
        raise PrepareError("Extracted _dtb payload is missing 'dtb'")
    names: list[str] = []
    for path in sorted(dtb_dir.rglob("*")):
        if path.is_file():
            _assert_not_placeholder(path, min_bytes=MIN_BINARY_BYTES)
            names.append(path.relative_to(dtb_dir).as_posix())
    return names


def _patch_make_package_symvers(make_package_py: Path, symvers_path: Path) -> None:
    if not make_package_py.is_file():
        raise PrepareError(f"make_package.py not found: {make_package_py}")
    if not symvers_path.is_file() or symvers_path.stat().st_size == 0:
        raise PrepareError(f"Compiled vmlinux.symvers not found or empty: {symvers_path}")

    resolved_symvers = str(symvers_path.resolve())
    original = make_package_py.read_text(encoding="utf-8")
    replacement = f"VMLINUX_SYMVERS_FILE = {resolved_symvers!r}"
    updated, count = SYMVERS_LINE_RE.subn(lambda _m: replacement, original)
    if count != 1:
        raise PrepareError(
            f"Expected exactly 1 VMLINUX_SYMVERS_FILE assignment in {make_package_py}, found {count}"
        )
    # Rename output ZIP to Glow-Kernel-%s.zip (matching Bouquet-Kernel-%s.zip, without '-multi')
    updated, _ = PACKAGE_NAME_MULTI_RE.subn(r"\1Glow-Kernel-\2\3", updated)
    make_package_py.write_text(updated, encoding="utf-8")


def prepare_marble_melt(
    release_zip: Path,
    ak3_dir: Path,
    dist_dir: Path,
    symvers: Path,
    *,
    seven_zip_bin: str | None = None,
) -> dict[str, object]:
    """Populate a Marble-Melt AnyKernel3 tree with real modules, DTB, kernel Images, and symvers."""
    make_package_py = ak3_dir / "make_package.py"
    if not make_package_py.is_file() or not (ak3_dir / "anykernel.sh").is_file():
        raise PrepareError(
            f"{ak3_dir} does not look like a Pzqqt/AnyKernel3@Marble-Melt checkout "
            "(missing make_package.py or anykernel.sh)"
        )

    image_stock = dist_dir / "Image"
    image_ksu = dist_dir / "Image_ksu"
    image_susfs = dist_dir / "Image_susfs"
    _assert_not_placeholder(image_stock, min_bytes=MIN_BINARY_BYTES)
    _assert_not_placeholder(image_ksu, min_bytes=MIN_BINARY_BYTES)
    has_susfs = image_susfs.is_file()
    if has_susfs:
        _assert_not_placeholder(image_susfs, min_bytes=MIN_BINARY_BYTES)

    seven_zip = _resolve_seven_zip_bin(seven_zip_bin)

    with tempfile.TemporaryDirectory(prefix="marble-melt-") as tmp:
        tmp_path = Path(tmp)
        mods_7z, dtb_7z = _extract_nested_7z_from_zip(release_zip, tmp_path / "archives")
        staged_mods = _safe_extract_7z(seven_zip, mods_7z, tmp_path / "mods", "_modules_hyperos")
        staged_dtb = _safe_extract_7z(seven_zip, dtb_7z, tmp_path / "dtb", "_dtb")

        module_counts = _validate_modules_dir(staged_mods)
        dtb_files = _validate_dtb_dir(staged_dtb)

        target_mods = ak3_dir / "_modules_hyperos"
        target_dtb = ak3_dir / "_dtb"
        if target_mods.exists():
            shutil.rmtree(target_mods)
        if target_dtb.exists():
            shutil.rmtree(target_dtb)
        shutil.copytree(staged_mods, target_mods)
        shutil.copytree(staged_dtb, target_dtb)

    for stale in ("Image", "Image_ksu", "Image_susfs"):
        stale_path = ak3_dir / stale
        if stale_path.exists():
            stale_path.unlink()
    for stale_patch in ("ksu.p", "susfs.p"):
        patch_path = ak3_dir / "bs_patches" / stale_patch
        if patch_path.exists():
            patch_path.unlink()

    shutil.copyfile(image_stock, ak3_dir / "Image")
    shutil.copyfile(image_ksu, ak3_dir / "Image_ksu")
    if has_susfs:
        shutil.copyfile(image_susfs, ak3_dir / "Image_susfs")

    _patch_make_package_symvers(make_package_py, symvers)

    return {
        "modules": module_counts,
        "dtb_files": dtb_files,
        "has_susfs": has_susfs,
        "symvers": str(symvers.resolve()),
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check-url", help="Validate melt_release_zip_url and print the normalized URL")
    parser.add_argument(
        "--resolve-url",
        help="Validate melt_release_zip_url or resolve 'auto' to the latest Melt-marble-*.zip release",
    )
    parser.add_argument(
        "--releases-repo",
        default=DEFAULT_MELT_RELEASES_REPO,
        help="GitHub owner/repo queried when --resolve-url auto is used",
    )
    parser.add_argument(
        "--repo",
        action="append",
        dest="repos",
        help="Ordered GitHub owner/repo list queried when --resolve-url auto is used (repeatable)",
    )
    parser.add_argument(
        "--seed-tag",
        default=DEFAULT_MELT_SEED_TAG,
        help="Release tag (e.g. melt-seed) whose .zip asset is used as the Melt seed",
    )
    parser.add_argument(
        "--seed-only",
        action="store_true",
        help="Require a published release matching --seed-tag with a .zip asset (do not scan other releases)",
    )
    parser.add_argument(
        "--allow-missing",
        action="store_true",
        help="Return empty output with a warning instead of failing when --resolve-url auto finds no release",
    )
    parser.add_argument("--release-zip", type=Path, help="Path to downloaded Melt/Glow flasher ZIP release")
    parser.add_argument("--ak3-dir", type=Path, help="Path to Pzqqt/AnyKernel3@Marble-Melt checkout")
    parser.add_argument("--dist-dir", type=Path, help="Path to built kernel Image* directory")
    parser.add_argument("--symvers", type=Path, help="Path to compiled vmlinux.symvers file")
    parser.add_argument("--seven-zip", default=None, help="Optional explicit path to 7za/7z binary")
    args = parser.parse_args(argv)

    try:
        if args.check_url is not None:
            print(validate_release_zip_url(args.check_url))
            return 0
        if args.resolve_url is not None:
            print(
                resolve_release_zip_url(
                    args.resolve_url,
                    repo=args.releases_repo,
                    repos=args.repos,
                    seed_tag=args.seed_tag,
                    seed_only=args.seed_only,
                    allow_missing=args.allow_missing,
                )
            )
            return 0

        missing = [
            flag
            for flag, value in (
                ("--release-zip", args.release_zip),
                ("--ak3-dir", args.ak3_dir),
                ("--dist-dir", args.dist_dir),
                ("--symvers", args.symvers),
            )
            if value is None
        ]
        if missing:
            parser.error(f"Missing required arguments: {', '.join(missing)}")

        result = prepare_marble_melt(
            args.release_zip,
            args.ak3_dir,
            args.dist_dir,
            args.symvers,
            seven_zip_bin=args.seven_zip,
        )
    except PrepareError as exc:
        print(f"::error::{exc}", file=sys.stderr)
        return 1

    mods = result["modules"]
    print(
        f"Prepared Marble-Melt AnyKernel3: "
        f"{mods['vendor_boot_ko']} vendor_boot .ko, "
        f"{mods['vendor_dlkm_ko']} vendor_dlkm .ko, "
        f"{mods['alt_ko']} alt .ko, "
        f"{len(result['dtb_files'])} DTB file(s), "
        f"susfs={'yes' if result['has_susfs'] else 'no'}, "
        f"symvers={result['symvers']}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
