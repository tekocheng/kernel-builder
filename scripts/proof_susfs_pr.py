#!/usr/bin/env python3
"""Pre-flight compatibility proof for SUSFS + official KernelSU pins before opening Auto-PRs.

Uses blobless sparse checkouts (only the files touched by the SUSFS patches) to verify
whether the pinned SUSFS commits and synced official KernelSU commits in ``config/patch.json``
apply cleanly (or adapt cleanly via ``apply_susfs_compat.py`` v2) against representative
5.10 and 6.6 marble kernel trees.
"""

from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor, as_completed
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
_SCRIPTS_DIR = str(Path(__file__).resolve().parent)
if _SCRIPTS_DIR not in sys.path:
    sys.path.insert(0, _SCRIPTS_DIR)

import apply_susfs_compat as compat  # noqa: E402
import check_patch_conflicts as cpc  # noqa: E402
import susfs_autofix as sa  # noqa: E402

DEFAULT_PROOF_TARGETS: dict[str, tuple[str, ...]] = {
    "gki-android12-5.10": ("aospa-shadedark", "melt"),
    "gki-android15-6.6": ("evolutionx",),
}


def _extract_paths_from_patch_text(patch_text: str) -> list[str]:
    paths: set[str] = set()
    for line in patch_text.splitlines():
        m_git = cpc._DIFF_GIT_RE.match(line)
        if m_git:
            for g in (m_git.group(1), m_git.group(2)):
                clean = g.strip().strip('"').lstrip("./")
                if clean and clean != "dev/null" and not clean.startswith("/") and ".." not in Path(clean).parts:
                    paths.add(clean)
    return sorted(paths)


def _clone_susfs_commit(repo_url: str, branch: str, ref: str, dest: Path) -> tuple[bool, str, str]:
    ok, err = cpc._shallow_clone(repo_url, ref or branch, dest)
    if not ok and ref:
        # Fallback: clone branch tip then fetch explicit SHA.
        shutil.rmtree(dest, ignore_errors=True)
        ok, err = cpc._shallow_clone(repo_url, branch, dest)
        if ok:
            f = subprocess.run(
                ["git", "-C", str(dest), "fetch", "--depth=1", "-q", "origin", ref],
                capture_output=True,
                text=True,
                env={**os.environ, "GIT_TERMINAL_PROMPT": "0"},
            )
            if f.returncode == 0:
                c = subprocess.run(
                    ["git", "-C", str(dest), "checkout", "-q", "--detach", "FETCH_HEAD"],
                    capture_output=True,
                    text=True,
                    env={**os.environ, "GIT_TERMINAL_PROMPT": "0"},
                )
                ok = c.returncode == 0
                if not ok:
                    err = (c.stderr or c.stdout).strip()
            else:
                ok = False
                err = (f.stderr or f.stdout).strip()
    if not ok:
        return False, "", err
    sha = sa._git_head(dest)
    return True, sha, ""


def proof_target_tree(
    *,
    source_key: str,
    sources_cfg: dict[str, Any],
    kernel_patch: Path,
    work_dir: Path,
    strict_git_apply: bool = False,
) -> dict[str, str]:
    """Sparse-clone ``source_key`` and verify ``kernel_patch`` cleanly (or via compat v2)."""
    patch_text = kernel_patch.read_text(encoding="utf-8", errors="replace")
    sparse_paths = _extract_paths_from_patch_text(patch_text)
    if "fs/Makefile" not in sparse_paths:
        sparse_paths.append("fs/Makefile")

    clone_dir = work_dir / f"src-{source_key}"
    manifest_dir = work_dir / f"manifest-{source_key}"
    try:
        try:
            repo_url, ref = cpc.source_repo_and_ref(source_key, sources_cfg, work_dir=work_dir)
        except Exception as exc:  # noqa: BLE001
            return {
                "target": source_key,
                "kind": "kernel",
                "ref": "unresolved",
                "status": "ERROR",
                "detail": str(exc).splitlines()[0][:140],
            }

        ok_clone, clone_err = cpc._shallow_clone(repo_url, ref, clone_dir, sparse_paths=sparse_paths)
        if not ok_clone:
            return {
                "target": source_key,
                "kind": "kernel",
                "ref": ref,
                "status": "ERROR",
                "detail": (clone_err or "clone failed").splitlines()[0][:140],
            }

        head = sa._git_head(clone_dir)[:12]
        makefile = clone_dir / "fs" / "Makefile"
        if makefile.is_file() and "susfs.o" in makefile.read_text(encoding="utf-8", errors="replace"):
            return {
                "target": source_key,
                "kind": "kernel",
                "ref": f"{ref} ({head})",
                "status": "BUILTIN",
                "detail": "kernel tree already references susfs.o",
            }

        ok_patch, _, adapted = sa.evaluate_patch(clone_dir, kernel_patch, strict_git_apply=strict_git_apply)
        if ok_patch and not adapted:
            return {
                "target": source_key,
                "kind": "kernel",
                "ref": f"{ref} ({head})",
                "status": "CLEAN",
                "detail": "applies cleanly",
            }
        if ok_patch and adapted:
            return {
                "target": source_key,
                "kind": "kernel",
                "ref": f"{ref} ({head})",
                "status": "ADAPTED",
                "detail": f"compat v2 adapted {', '.join(adapted[:4])}",
            }
        chk = compat.git_apply_check(clone_dir, kernel_patch)
        first_err = " | ".join(ln.strip() for ln in (chk.stderr or chk.stdout or "conflict").splitlines()[:2])
        return {
            "target": source_key,
            "kind": "kernel",
            "ref": f"{ref} ({head})",
            "status": "CONFLICT",
            "detail": first_err[:140],
        }
    finally:
        shutil.rmtree(clone_dir, ignore_errors=True)
        shutil.rmtree(manifest_dir, ignore_errors=True)


def proof_official_ksu(
    *,
    ksu_repo: str,
    ksu_ref: str,
    hook_patch: Path,
    work_dir: Path,
    strict_git_apply: bool = True,
) -> dict[str, str]:
    patch_text = hook_patch.read_text(encoding="utf-8", errors="replace")
    sparse_paths = _extract_paths_from_patch_text(patch_text)
    if "kernel/Kconfig" not in sparse_paths:
        sparse_paths.append("kernel/Kconfig")

    work_dir.mkdir(parents=True, exist_ok=True)
    safe_repo = re.sub(r"[^A-Za-z0-9._-]+", "_", ksu_repo)[:24]
    safe_ref = re.sub(r"[^A-Za-z0-9._-]+", "_", ksu_ref or "main")[:16]
    ksu_parent = Path(tempfile.mkdtemp(prefix=f"ksu-{safe_repo}-{safe_ref}-", dir=work_dir))
    ksu_dir = ksu_parent / "repo"
    try:
        repo_url = cpc._to_git_url(ksu_repo)
        ok_clone, clone_err = cpc._shallow_clone(repo_url, ksu_ref or "main", ksu_dir, sparse_paths=sparse_paths)
        if not ok_clone:
            return {
                "target": f"{ksu_repo}",
                "kind": "manager",
                "ref": ksu_ref or "main",
                "status": "ERROR",
                "detail": (clone_err or "clone failed").splitlines()[0][:140],
            }
        head = sa._git_head(ksu_dir)[:12]
        kconfig = ksu_dir / "kernel" / "Kconfig"
        if kconfig.is_file() and re.search(r"^config KSU_SUSFS$", kconfig.read_text(encoding="utf-8", errors="replace"), re.M):
            return {
                "target": ksu_repo,
                "kind": "manager",
                "ref": f"{(ksu_ref or 'main')[:12]} ({head})",
                "status": "BUILTIN",
                "detail": "manager Kconfig already defines KSU_SUSFS",
            }
        ok_patch, _, adapted = sa.evaluate_patch(ksu_dir, hook_patch, strict_git_apply=strict_git_apply)
        if ok_patch and not adapted:
            return {
                "target": ksu_repo,
                "kind": "manager",
                "ref": f"{(ksu_ref or 'main')[:12]} ({head})",
                "status": "CLEAN",
                "detail": "10_enable_susfs_for_ksu.patch applies cleanly",
            }
        if ok_patch and adapted:
            return {
                "target": ksu_repo,
                "kind": "manager",
                "ref": f"{(ksu_ref or 'main')[:12]} ({head})",
                "status": "ADAPTED",
                "detail": f"compat v2 adapted {', '.join(adapted[:4])}",
            }
        chk = compat.git_apply_check(ksu_dir, hook_patch)
        first_err = " | ".join(ln.strip() for ln in (chk.stderr or chk.stdout or "conflict").splitlines()[:2])
        return {
            "target": ksu_repo,
            "kind": "manager",
            "ref": f"{(ksu_ref or 'main')[:12]} ({head})",
            "status": "CONFLICT",
            "detail": first_err[:140],
        }
    finally:
        shutil.rmtree(ksu_parent, ignore_errors=True)


def run_susfs_proof(
    patch_config_path: Path,
    sources_path: Path,
    *,
    branches: list[str] | None = None,
    max_workers: int = 3,
) -> tuple[bool, list[dict[str, Any]]]:
    patch_cfg = json.loads(patch_config_path.read_text(encoding="utf-8"))
    sources_cfg = json.loads(sources_path.read_text(encoding="utf-8"))
    susfs_cfg = patch_cfg["susfs"]
    repo_url = str(susfs_cfg["repo"])
    stable = susfs_cfg["channels"]["stable"]
    refs = stable.get("refs") or {}
    ksu_refs = stable.get("ksu_refs") or {}
    target_branches = branches or list(refs.keys()) or ["gki-android12-5.10"]

    branch_reports: list[dict[str, Any]] = []
    all_passed = True

    with tempfile.TemporaryDirectory(prefix="susfs-proof-") as td:
        tmp = Path(td)
        for branch in target_branches:
            susfs_ref = str(refs.get(branch) or stable.get("ref") or "").strip()
            ksu_ref = str(ksu_refs.get(branch) or stable.get("ksu_ref") or "main").strip()
            susfs_dir = tmp / f"susfs-{branch}"
            ok_s, actual_sha, s_err = _clone_susfs_commit(repo_url, branch, susfs_ref, susfs_dir)
            rows: list[dict[str, str]] = []
            if not ok_s:
                all_passed = False
                rows.append(
                    {
                        "target": f"susfs4ksu/{branch}",
                        "kind": "susfs",
                        "ref": susfs_ref[:12] or branch,
                        "status": "ERROR",
                        "detail": (s_err or "clone failed").splitlines()[0][:140],
                    }
                )
                branch_reports.append({"branch": branch, "susfs_sha": susfs_ref[:12], "ksu_ref": ksu_ref[:12], "rows": rows})
                continue

            suffix = branch[len("gki-") :] if branch.startswith("gki-") else branch
            kpatch = susfs_dir / "kernel_patches" / f"50_add_susfs_in_gki-{suffix}.patch"
            hpatch = susfs_dir / "kernel_patches" / "KernelSU" / "10_enable_susfs_for_ksu.patch"

            work_sub = tmp / f"work-{branch}"
            work_sub.mkdir(parents=True, exist_ok=True)
            tasks = []
            with ThreadPoolExecutor(max_workers=max(1, max_workers)) as pool:
                if hpatch.is_file():
                    tasks.append(
                        pool.submit(
                            proof_official_ksu,
                            ksu_repo="tiann/KernelSU",
                            ksu_ref=ksu_ref,
                            hook_patch=hpatch,
                            work_dir=work_sub,
                        )
                    )
                if kpatch.is_file():
                    for src_key in DEFAULT_PROOF_TARGETS.get(branch, ("aospa-shadedark",)):
                        if src_key in sources_cfg or src_key in cpc.PZQQT_TARGETS:
                            tasks.append(
                                pool.submit(
                                    proof_target_tree,
                                    source_key=src_key,
                                    sources_cfg=sources_cfg,
                                    kernel_patch=kpatch,
                                    work_dir=work_sub,
                                    strict_git_apply=(src_key in cpc.PZQQT_TARGETS),
                                )
                            )
                for fut in as_completed(tasks):
                    rows.append(fut.result())

            rows.sort(key=lambda r: (0 if r["kind"] == "manager" else 1, r["target"]))
            if any(r["status"] in {"CONFLICT", "ERROR"} for r in rows):
                all_passed = False
            branch_reports.append(
                {
                    "branch": branch,
                    "susfs_sha": actual_sha[:12],
                    "ksu_ref": ksu_ref[:12],
                    "rows": rows,
                }
            )
            shutil.rmtree(susfs_dir, ignore_errors=True)
            shutil.rmtree(work_sub, ignore_errors=True)

    return all_passed, branch_reports


def render_proof_markdown(all_passed: bool, reports: list[dict[str, Any]]) -> str:
    verdict = "PASS" if all_passed else "CONFLICT / ERROR DETECTED"
    lines = [
        f"### Pre-Flight SUSFS Compatibility Proof ({verdict})",
        "",
        "| Branch | Target | Kind | Ref | Status | Detail |",
        "| --- | --- | --- | --- | --- | --- |",
    ]
    for rep in reports:
        branch = str(rep["branch"])
        for row in rep["rows"]:
            detail = str(row["detail"]).replace("|", "\\|")
            lines.append(
                f"| `{branch}` | `{row['target']}` | {row['kind']} | `{row['ref']}` | **{row['status']}** | {detail} |"
            )
    lines.append("")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, default=ROOT / "config" / "patch.json")
    parser.add_argument("--sources", type=Path, default=ROOT / "config" / "sources.json")
    parser.add_argument("--branch", action="append", default=[], help="Optional branch filter (repeatable)")
    parser.add_argument("--jobs", type=int, default=3)
    parser.add_argument("--markdown-out", type=Path, default=None, help="Append proof table Markdown to this file")
    parser.add_argument("--step-summary", type=Path, default=None)
    parser.add_argument("--github-output", type=Path, default=None)
    args = parser.parse_args(argv)

    all_passed, reports = run_susfs_proof(
        args.config,
        args.sources,
        branches=args.branch or None,
        max_workers=max(1, args.jobs),
    )
    md = render_proof_markdown(all_passed, reports)
    print(md)

    if args.markdown_out is not None:
        args.markdown_out.parent.mkdir(parents=True, exist_ok=True)
        with args.markdown_out.open("a", encoding="utf-8") as fh:
            fh.write("\n" + md)
    if args.step_summary is not None:
        args.step_summary.parent.mkdir(parents=True, exist_ok=True)
        with args.step_summary.open("a", encoding="utf-8") as fh:
            fh.write(md)
    if args.github_output is not None:
        args.github_output.parent.mkdir(parents=True, exist_ok=True)
        with args.github_output.open("a", encoding="utf-8") as fh:
            fh.write(f"proof_passed={'true' if all_passed else 'false'}\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
