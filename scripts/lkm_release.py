#!/usr/bin/env python3
"""Assemble GitHub Release assets and Markdown notes for AOSPA Marble LKM builds."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import sys
import zipfile
from pathlib import Path


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def parse_build_info(path: Path) -> dict[str, str]:
    data: dict[str, str] = {}
    if not path.is_file():
        return data
    for raw in path.read_text(encoding="utf-8", errors="replace").splitlines():
        line = raw.strip()
        if ": " in line:
            key, val = line.split(": ", 1)
            if key not in data:
                data[key] = val.strip()
    return data


def _has_lkm_files(directory: Path) -> bool:
    return (
        (directory / "build-info.txt").is_file()
        or any(directory.glob("*.ko"))
        or any(directory.glob("NoMount-marble-*.zip"))
    )


def _discover_artifact_dirs(artifacts_dir: Path) -> list[Path]:
    if not artifacts_dir.is_dir():
        return []
    subdirs = sorted(
        p for p in artifacts_dir.iterdir() if p.is_dir() and not p.name.startswith("debug-")
    )
    lkm_subdirs = [p for p in subdirs if _has_lkm_files(p)]
    if lkm_subdirs:
        return lkm_subdirs
    if _has_lkm_files(artifacts_dir):
        return [artifacts_dir]
    return subdirs


def prepare_lkm_release(
    *,
    artifacts_dir: Path,
    release_dir: Path,
    notes_file: Path,
    source_branch: str,
    run_number: str,
    run_url: str = "",
    meta_out: Path | None = None,
) -> list[str]:
    if release_dir.exists():
        shutil.rmtree(release_dir)
    release_dir.mkdir(parents=True)

    artifact_dirs = _discover_artifact_dirs(artifacts_dir)
    if not artifact_dirs:
        if not artifacts_dir.is_dir():
            detail = "directory does not exist"
        else:
            entries = sorted(p.name for p in artifacts_dir.iterdir())
            detail = f"entries={entries}" if entries else "directory is empty"
        raise SystemExit(f"No artifact directories found in {artifacts_dir} ({detail})")

    variants_rows: list[tuple[str, str, str]] = []
    common_vermagic = ""
    common_kernel_rev = ""
    common_nomount_tag = ""
    common_nomount_ref = ""
    common_nomount_ko_path = ""
    nomount_zip_name = ""

    for adir in artifact_dirs:
        info = parse_build_info(adir / "build-info.txt")
        if not common_vermagic and info.get("Vermagic"):
            common_vermagic = info["Vermagic"]
        if not common_kernel_rev and info.get("Kernel"):
            common_kernel_rev = info["Kernel"]
        if not common_nomount_tag and info.get("NoMount tag"):
            common_nomount_tag = info["NoMount tag"]
        if not common_nomount_ref and info.get("NoMount ref"):
            common_nomount_ref = info["NoMount ref"]
        if not common_nomount_ko_path and info.get("Module LKM"):
            common_nomount_ko_path = info["Module LKM"]

        for nm_zip in sorted(adir.glob("NoMount-marble-*.zip")):
            dst = release_dir / nm_zip.name
            if not dst.exists():
                shutil.copy2(nm_zip, dst)
                nomount_zip_name = nm_zip.name

        if (adir / "kernelsu.ko").is_file():
            variant = info.get("KernelSU variant", "").strip()
            if not variant:
                if adir != artifacts_dir:
                    variant = adir.name.removeprefix("lkm-")
                else:
                    env_var = os.environ.get("KSU_VARIANT", "").strip()
                    variant = env_var if env_var and env_var not in {"All", "NoMount-only"} else "KernelSU"
            bundle_name = f"kernelsu-lkm-{variant}-{source_branch}-r{run_number}.zip"
            bundle_path = release_dir / bundle_name
            with zipfile.ZipFile(bundle_path, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=9) as zf:
                for entry in sorted(adir.iterdir()):
                    if entry.is_file() and not (entry.name.startswith("NoMount-marble-") and entry.name.endswith(".zip")):
                        zf.write(entry, arcname=entry.name)
            ver = info.get("KernelSU version", "unknown")
            variants_rows.append((variant, ver, bundle_name))
        elif not nomount_zip_name:
            for ko in sorted(adir.glob("*.ko")):
                shutil.copy2(ko, release_dir / ko.name)

    assets = sorted(p.name for p in release_dir.iterdir() if p.is_file())
    if not assets:
        raise SystemExit("No release assets were produced")

    checksums = [f"{sha256_file(release_dir / name)}  {name}" for name in assets]
    (release_dir / "SHA256SUMS.txt").write_text("\n".join(checksums) + "\n", encoding="utf-8")

    audit_payload: dict[str, object] = {
        "v": 1,
        "device": "marble",
        "source": "aospa-lkm",
        "branch": source_branch,
        "kernel_repo": "aospa-shadedark/android_kernel_xiaomi_sm8450",
        "entries": [{"source": "aospa-lkm"}],
    }
    if common_kernel_rev and common_kernel_rev != "unavailable":
        audit_payload["kernel_commit"] = common_kernel_rev
    audit_meta = json.dumps(audit_payload, separators=(",", ":"), sort_keys=True).replace("--", "\\u002d\\u002d")
    lines = [
        f"## AOSPA Marble LKM ({source_branch} | r{run_number})",
        "",
        f"- **AOSPA branch:** `{source_branch}`",
    ]
    if common_kernel_rev and common_kernel_rev != "unavailable":
        lines.append(f"- **Kernel commit:** `{common_kernel_rev[:12]}`")
    if common_vermagic:
        lines.append(f"- **Vermagic:** `{common_vermagic}`")
    if common_nomount_tag or common_nomount_ref:
        nm_label = f"`{common_nomount_tag}`" if common_nomount_tag else f"`{common_nomount_ref[:12]}`"
        lines.append(f"- **NoMount:** {nm_label}")
    if run_url:
        lines.append(f"- **Workflow run:** {run_url}")
    lines.append("")

    if variants_rows:
        lines.extend([
            "### KernelSU LKM Bundles",
            "",
            "> Extract `kernelsu.ko` from the bundle and patch `init_boot.img` with the matching KernelSU Manager / `ksud`. These bundles are not AnyKernel3 flashable ZIPs.",
            "",
            "| Variant | Version | Asset |",
            "| --- | --- | --- |",
        ])
        for variant, ver, bundle in variants_rows:
            lines.append(f"| `{variant}` | `{ver}` | `{bundle}` |")
        lines.append("")

    if nomount_zip_name:
        ko_label = common_nomount_ko_path or "lkm/nomount-android12-5.10.ko"
        lines.extend([
            "### Flashable NoMount Metamodule",
            "",
            f"- **`{nomount_zip_name}`** — repacked with `{ko_label}` for this AOSPA kernel. Flash directly in KernelSU Manager (Modules tab) and reboot.",
            "",
        ])

    lines.extend([
        "### SHA-256 Checksums",
        "",
        "```text",
        *checksums,
        "```",
        "",
        f"<!-- release-audit:{audit_meta} -->",
        "",
    ])

    notes_file.parent.mkdir(parents=True, exist_ok=True)
    notes_file.write_text("\n".join(lines), encoding="utf-8")

    if meta_out is not None:
        meta_payload = {
            "source_branch": source_branch,
            "run_number": str(run_number),
            "vermagic": common_vermagic,
            "kernel_rev": common_kernel_rev,
            "nomount_tag": common_nomount_tag,
            "nomount_ref": common_nomount_ref,
            "nomount_ko_path": common_nomount_ko_path,
            "nomount_zip": nomount_zip_name,
            "variants": [
                {"variant": variant, "version": ver, "bundle": bundle}
                for variant, ver, bundle in variants_rows
            ],
        }
        meta_out.parent.mkdir(parents=True, exist_ok=True)
        meta_out.write_text(json.dumps(meta_payload, indent=2) + "\n", encoding="utf-8")

    print(f"Prepared {len(assets)} LKM release asset(s) in {release_dir}")
    return assets


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Prepare GitHub Release assets for AOSPA LKM builds.")
    parser.add_argument("--artifacts-dir", type=Path, default=Path("artifacts"))
    parser.add_argument("--release-dir", type=Path, default=Path("release-assets"))
    parser.add_argument("--notes-file", type=Path, default=Path("release-notes.md"))
    parser.add_argument("--meta-out", type=Path, default=None)
    parser.add_argument("--source-branch", default=os.environ.get("SOURCE_BRANCH", "calcite"))
    parser.add_argument("--run-number", default=os.environ.get("RUN_NUMBER", "0"))
    parser.add_argument("--run-url", default=os.environ.get("RUN_URL", ""))
    args = parser.parse_args(argv)

    prepare_lkm_release(
        artifacts_dir=args.artifacts_dir,
        release_dir=args.release_dir,
        notes_file=args.notes_file,
        source_branch=args.source_branch,
        run_number=args.run_number,
        run_url=args.run_url,
        meta_out=args.meta_out,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
