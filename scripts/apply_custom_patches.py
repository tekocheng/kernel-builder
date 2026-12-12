#!/usr/bin/env python3
"""Apply optional local .patch files from patches/common/ and patches/<source>/."""

from __future__ import annotations

import argparse
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path, PurePosixPath

SOURCE_KEY_RE = re.compile(r"^[a-z0-9][a-z0-9-]*$")
PATCH_PATH_RE = re.compile(r"^(?:---|\+\+\+)\s+(?:[ab]/)?([^\t\r\n]+)")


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


def _run(cmd: list[str], cwd: Path, *, env: dict[str, str] | None = None) -> subprocess.CompletedProcess[str]:
    return subprocess.run(cmd, cwd=cwd, env=env, capture_output=True, text=True, check=False)


def _git_env_for_dir(target_dir: Path) -> dict[str, str]:
    """Isolate git apply so non-git directories inside a parent git repo are never skipped."""
    env = dict(os.environ)
    env["GIT_CEILING_DIRECTORIES"] = str(target_dir.resolve().parent)
    return env


def _extract_patch_targets(patch_files: list[Path]) -> list[PurePosixPath]:
    targets: list[PurePosixPath] = []
    seen: set[str] = set()
    for pf in patch_files:
        for line in pf.read_text(encoding="utf-8", errors="replace").splitlines():
            m = PATCH_PATH_RE.match(line)
            if not m:
                continue
            raw = m.group(1).strip()
            if not raw or raw == "/dev/null":
                continue
            rel = PurePosixPath(raw)
            if rel.is_absolute() or ".." in rel.parts or "\\" in raw:
                continue
            key = str(rel)
            if key not in seen:
                seen.add(key)
                targets.append(rel)
    return targets


def _stack_already_applied(kernel_dir: Path, patch_files: list[Path]) -> bool:
    """Return True if reversing patch_files in reverse order succeeds on a scratch copy."""
    if not patch_files or shutil.which("git") is None:
        return False
    targets = _extract_patch_targets(patch_files)
    if not targets:
        return False
    with tempfile.TemporaryDirectory() as tmp_str:
        scratch = Path(tmp_str) / "tree"
        scratch.mkdir()
        for rel in targets:
            src = kernel_dir / Path(*rel.parts)
            if src.is_file():
                dst = scratch / Path(*rel.parts)
                dst.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(src, dst)
        env = _git_env_for_dir(scratch)
        for pf in reversed(patch_files):
            res = _run(["git", "apply", "--reverse", str(pf)], scratch, env=env)
            if res.returncode != 0:
                return False
    return True


def apply_single_patch(kernel_dir: Path, patch_file: Path, label: str) -> str:
    """Apply one unified diff to kernel_dir. Returns 'applied' or 'already_applied'."""
    has_git_bin = shutil.which("git") is not None
    has_git_repo = has_git_bin and (kernel_dir / ".git").exists()
    has_patch = shutil.which("patch") is not None

    if has_git_repo or (has_git_bin and not has_patch):
        git_env = _git_env_for_dir(kernel_dir)
        if _run(["git", "apply", "--reverse", "--check", str(patch_file)], kernel_dir, env=git_env).returncode == 0:
            return "already_applied"
        check = _run(["git", "apply", "--check", str(patch_file)], kernel_dir, env=git_env)
        if check.returncode == 0:
            applied = _run(["git", "apply", str(patch_file)], kernel_dir, env=git_env)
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
    idx = 0
    while idx < len(patches):
        label, patch_path = patches[idx]
        try:
            outcome = apply_single_patch(kernel_dir, patch_path, label)
            print(f"Custom patch {label}: {outcome}")
            applied_labels.append(label)
            idx += 1
        except CustomPatchError:
            # Handle overlapping stacked patches on idempotent re-runs: a later patch
            # may have modified context lines adjacent to this patch.
            matched_end = -1
            for end in range(len(patches), idx + 1, -1):
                slice_paths = [p for _, p in patches[idx:end]]
                if _stack_already_applied(kernel_dir, slice_paths):
                    matched_end = end
                    break
            if matched_end > idx:
                for sub_label, _ in patches[idx:matched_end]:
                    print(f"Custom patch {sub_label}: already_applied")
                    applied_labels.append(sub_label)
                idx = matched_end
            else:
                raise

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
