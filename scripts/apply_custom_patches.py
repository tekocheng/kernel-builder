#!/usr/bin/env python3
"""Apply optional local .patch files from patches/common/ and patches/<source>/."""

from __future__ import annotations

import argparse
import re
import shutil
import subprocess
import sys
from pathlib import Path

SOURCE_KEY_RE = re.compile(r"^[a-z0-9][a-z0-9-]*$")


class CustomPatchError(RuntimeError):
    """Raised when a custom patch is unsafe or fails to apply."""


def discover_patches(patches_dir: Path, source_key: str) -> list[tuple[str, Path]]:
    """Return sorted (relative_label, path) pairs from common/ and <source_key>/."""
    if not patches_dir.is_dir():
        return []
    if source_key and not SOURCE_KEY_RE.fullmatch(source_key):
        raise CustomPatchError(f"Invalid source key for patches/: {source_key!r}")

    resolved_root = patches_dir.resolve()
    buckets = ["common"]
    if source_key and source_key != "common":
        buckets.append(source_key)

    discovered: list[tuple[str, Path]] = []
    for bucket in buckets:
        bucket_dir = patches_dir / bucket
        if not bucket_dir.is_dir():
            continue
        for candidate in sorted(bucket_dir.glob("*.patch")):
            if candidate.is_symlink():
                target = candidate.resolve()
                try:
                    target.relative_to(resolved_root)
                except ValueError as exc:
                    raise CustomPatchError(f"Patch symlink escapes patches/: {candidate}") from exc
            if not candidate.is_file():
                continue
            discovered.append((f"{bucket}/{candidate.name}", candidate))
    return discovered


def _run(cmd: list[str], cwd: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run(cmd, cwd=cwd, capture_output=True, text=True, check=False)


def apply_single_patch(kernel_dir: Path, patch_file: Path, label: str) -> str:
    """Apply one unified diff to kernel_dir. Returns 'applied' or 'already_applied'."""
    has_git = shutil.which("git") is not None and (kernel_dir / ".git").exists()
    has_patch = shutil.which("patch") is not None

    if has_git:
        if _run(["git", "apply", "--reverse", "--check", str(patch_file)], kernel_dir).returncode == 0:
            return "already_applied"
        check = _run(["git", "apply", "--check", str(patch_file)], kernel_dir)
        if check.returncode == 0:
            applied = _run(["git", "apply", str(patch_file)], kernel_dir)
            if applied.returncode == 0:
                return "applied"
            detail = (applied.stderr or applied.stdout).strip()
            raise CustomPatchError(f"git apply failed for {label}: {detail}")
        if not has_patch:
            detail = (check.stderr or check.stdout).strip()
            raise CustomPatchError(f"Custom patch {label} does not apply cleanly: {detail}")

    if has_patch:
        rev = _run(["patch", "-p1", "--dry-run", "-R", "-N", "-s", "-i", str(patch_file)], kernel_dir)
        if rev.returncode == 0:
            return "already_applied"
        dry = _run(["patch", "-p1", "--dry-run", "--batch", "--forward", "-i", str(patch_file)], kernel_dir)
        if dry.returncode != 0:
            detail = (dry.stderr or dry.stdout).strip()
            raise CustomPatchError(f"Custom patch {label} does not apply cleanly: {detail}")
        real = _run(["patch", "-p1", "--batch", "--forward", "-i", str(patch_file)], kernel_dir)
        if real.returncode != 0:
            detail = (real.stderr or real.stdout).strip()
            raise CustomPatchError(f"patch failed for {label}: {detail}")
        return "applied"

    raise CustomPatchError(f"Neither git nor patch is available to apply {label}")


def apply_custom_patches(
    kernel_dir: Path,
    patches_dir: Path,
    source_key: str,
    *,
    record_file: Path | None = None,
) -> list[str]:
    if not kernel_dir.is_dir():
        raise CustomPatchError(f"Kernel directory not found: {kernel_dir}")
    patches = discover_patches(patches_dir, source_key)
    if not patches:
        return []

    applied_labels: list[str] = []
    for label, patch_path in patches:
        outcome = apply_single_patch(kernel_dir, patch_path, label)
        print(f"Custom patch {label}: {outcome}")
        applied_labels.append(label)

    if record_file is not None and applied_labels:
        record_file.parent.mkdir(parents=True, exist_ok=True)
        record_file.write_text("\n".join(applied_labels) + "\n", encoding="utf-8")
    return applied_labels


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--kernel-dir", type=Path, required=True, help="Path to kernel source root")
    parser.add_argument("--patches-dir", type=Path, required=True, help="Path to repository patches/ directory")
    parser.add_argument("--source", required=True, help="Kernel source key (e.g. aospa-shadedark, evolutionx, bouquet, melt)")
    parser.add_argument("--record", type=Path, default=None, help="Optional file to record applied patch labels")
    args = parser.parse_args(argv)

    try:
        applied = apply_custom_patches(
            args.kernel_dir,
            args.patches_dir,
            args.source,
            record_file=args.record,
        )
    except CustomPatchError as exc:
        print(f"::error::{exc}", file=sys.stderr)
        return 1

    if applied:
        print(f"Applied {len(applied)} custom patch(es) for source '{args.source}'.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
