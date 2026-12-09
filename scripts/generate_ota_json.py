#!/usr/bin/env python3
"""Generate Franco Kernel Manager / SmartPack / Horizon compatible OTA JSON manifests."""

from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
from pathlib import Path


def _hash_file(path: Path) -> tuple[str, str]:
    sha1 = hashlib.sha1()
    sha256 = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            sha1.update(chunk)
            sha256.update(chunk)
    return sha1.hexdigest(), sha256.hexdigest()


def _find_manifest_for_zip(zip_path: Path) -> tuple[str, dict]:
    parent = zip_path.parent
    for kind, fname in (("standard", "build-manifest.json"), ("pzqqt", "pzqqt-manifest.json")):
        candidate = parent / fname
        if candidate.is_file():
            try:
                data = json.loads(candidate.read_text(encoding="utf-8"))
                if isinstance(data, dict):
                    return kind, data
            except (OSError, json.JSONDecodeError):
                pass
    return "generic", {}


def _find_boot_img_for_zip(zip_path: Path) -> Path | None:
    stem = zip_path.stem
    exact = zip_path.parent / f"boot-{stem}.img"
    if exact.is_file():
        return exact
    prefixed = sorted(zip_path.parent.glob(f"boot-{stem}-*.img"))
    if prefixed:
        return prefixed[0]
    imgs = sorted(zip_path.parent.glob("*.img"))
    return imgs[0] if imgs else None


def build_ota_payload(
    zip_path: Path,
    *,
    repository: str,
    tag: str,
    server_url: str = "https://github.com",
    date_str: str = "",
) -> dict[str, object]:
    base = server_url.rstrip("/")
    repo = repository.strip("/")
    download_link = f"{base}/{repo}/releases/download/{tag}/{zip_path.name}" if repo and tag else zip_path.name
    changelog_url = f"{base}/{repo}/releases/tag/{tag}" if repo and tag else ""
    support_url = f"{base}/{repo}/issues" if repo else ""

    sha1, sha256 = _hash_file(zip_path)
    kind, manifest = _find_manifest_for_zip(zip_path)
    today = date_str or dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%d")

    name = zip_path.stem
    version = tag or today
    meta: dict[str, object] = {
        "zip_name": zip_path.name,
        "zip_size_bytes": zip_path.stat().st_size,
        "sha256": sha256,
        "tag": tag,
    }

    if kind == "standard":
        device = manifest.get("device", {}) if isinstance(manifest.get("device"), dict) else {}
        source = manifest.get("source", {}) if isinstance(manifest.get("source"), dict) else {}
        manager = manifest.get("manager", {}) if isinstance(manifest.get("manager"), dict) else {}
        features = manifest.get("features", {}) if isinstance(manifest.get("features"), dict) else {}
        build = manifest.get("build", {}) if isinstance(manifest.get("build"), dict) else {}
        rel = str(build.get("kernel_release", "")).strip()
        src_display = str(source.get("display", "") or source.get("key", "Kernel")).strip()
        mgr_display = str(manager.get("display", "") or manager.get("key", "")).strip()
        dev_key = str(device.get("key", "marble")).strip()
        name = f"{src_display} ({dev_key})" + (f" - {mgr_display}" if mgr_display and mgr_display != "No manager" else "")
        if rel:
            version = rel
        meta.update(
            {
                "device": dev_key,
                "source": str(source.get("key", "")),
                "rom": str(source.get("rom", "")),
                "manager": str(manager.get("key", "none")),
                "susfs": bool(features.get("susfs", False)),
                "nomount": bool(features.get("nomount", False)),
                "droidspaces": bool(features.get("droidspaces", False)),
                "kernel_release": rel,
            }
        )
        changelog = source.get("changelog")
        if isinstance(changelog, list) and changelog:
            meta["changelog"] = [str(item) for item in changelog[:8]]
    elif kind == "pzqqt":
        variant = str(manifest.get("variant_label", "Pzqqt")).strip()
        rel = str(manifest.get("kernel_release", "")).strip()
        name = f"{variant} Kernel (marble)"
        if rel:
            version = rel
        meta.update(
            {
                "device": "marble",
                "source": variant.lower(),
                "rom": str(manifest.get("rom", "")),
                "manager": "kernelsu",
                "susfs": bool(manifest.get("susfs_included", False)),
                "kernel_release": rel,
            }
        )
        changelog = manifest.get("kernel_changelog")
        if isinstance(changelog, list) and changelog:
            meta["changelog"] = [str(item) for item in changelog[:8]]

    boot_img = _find_boot_img_for_zip(zip_path)
    if boot_img is not None:
        meta["boot_img_name"] = boot_img.name
        if repo and tag:
            meta["boot_img_link"] = f"{base}/{repo}/releases/download/{tag}/{boot_img.name}"

    return {
        "kernel": {
            "name": name,
            "version": version,
            "link": download_link,
            "changelog_url": changelog_url,
            "date": today,
            "sha1": sha1,
            "sha256": sha256,
        },
        "support": {
            "link": support_url,
        },
        "meta": meta,
    }


def generate_ota_files(
    artifacts_dir: Path,
    output_dir: Path,
    *,
    repository: str,
    tag: str,
    server_url: str = "https://github.com",
    date_str: str = "",
) -> list[Path]:
    zips = sorted(artifacts_dir.rglob("*.zip"))
    if not zips:
        return []
    output_dir.mkdir(parents=True, exist_ok=True)
    written: list[Path] = []
    primary_payload: dict[str, object] | None = None

    for zp in zips:
        payload = build_ota_payload(
            zp,
            repository=repository,
            tag=tag,
            server_url=server_url,
            date_str=date_str,
        )
        if primary_payload is None:
            primary_payload = payload
        if len(zips) > 1:
            per_zip = output_dir / f"ota-{zp.stem}.json"
            per_zip.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
            written.append(per_zip)

    if primary_payload is not None:
        main_ota = output_dir / "ota.json"
        main_ota.write_text(json.dumps(primary_payload, indent=2) + "\n", encoding="utf-8")
        written.insert(0, main_ota)

    return written


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--artifacts-dir", type=Path, required=True, help="Directory holding downloaded artifacts")
    parser.add_argument("--output-dir", type=Path, required=True, help="Directory to write ota.json file(s)")
    parser.add_argument("--repository", required=True, help="GitHub repository (owner/repo)")
    parser.add_argument("--tag", required=True, help="GitHub release tag")
    parser.add_argument("--server-url", default="https://github.com", help="GitHub server base URL")
    parser.add_argument("--date", default="", help="Override release date (YYYY-MM-DD)")
    args = parser.parse_args(argv)

    written = generate_ota_files(
        args.artifacts_dir,
        args.output_dir,
        repository=args.repository,
        tag=args.tag,
        server_url=args.server_url,
        date_str=args.date,
    )
    for path in written:
        print(f"Wrote OTA manifest: {path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
