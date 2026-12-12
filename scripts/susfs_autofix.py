#!/usr/bin/env python3
"""Self-healing resolver for SUSFS kernel patches and official KernelSU sync.

Handles two recurring upstream breakages deterministically:
1. Official KernelSU (`tiann/KernelSU`) moving ahead of `10_enable_susfs_for_ksu.patch`
   when building with `susfs=latest` (and no explicit user `manager_ref`):
   automatically discovers the synced KernelSU commit from `susfs4ksu` git log
   (or `config/patch.json` `ksu_refs`) and checks it out if the current HEAD fails.
2. Broken/WIP tip commits on `susfs=latest` (when no explicit `SUSFS_REF` is pinned):
   walks back up to `--max-rollback` ancestor commits (plus the `config/patch.json`
   stable pin as final fallback) until both the manager hook and kernel patch pass
   dry-run verification (using `apply_susfs_compat.py` v2 when needed).

Never overrides explicit user pins (`--allow-ksu-sync` / `--allow-susfs-rollback`
must be passed by the caller only when the corresponding input was left at default).
"""

from __future__ import annotations

import argparse
import difflib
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

KSU_COMMIT_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"github\.com/tiann/KernelSU/commit/([0-9a-fA-F]{40})", re.IGNORECASE),
    re.compile(r"tiann/KernelSU@([0-9a-fA-F]{40})", re.IGNORECASE),
    re.compile(r"\bKernelSU\s+commit[:\s]+([0-9a-fA-F]{40})\b", re.IGNORECASE),
)
SHA40_RE = re.compile(r"^[0-9a-fA-F]{40}$")


def _run(cmd: list[str], *, cwd: Path | None = None) -> subprocess.CompletedProcess[str]:
    env = {**os.environ, "GIT_TERMINAL_PROMPT": "0"}
    return subprocess.run(cmd, cwd=str(cwd) if cwd else None, capture_output=True, text=True, env=env)


def _git_head(repo_dir: Path) -> str:
    proc = _run(["git", "rev-parse", "HEAD"], cwd=repo_dir)
    return proc.stdout.strip().lower() if proc.returncode == 0 else ""


def _is_git_repo(repo_dir: Path) -> bool:
    return repo_dir.is_dir() and _run(["git", "rev-parse", "--is-inside-work-tree"], cwd=repo_dir).returncode == 0


def _git_has_commit(repo_dir: Path, ref: str) -> bool:
    if not ref:
        return False
    return _run(["git", "cat-file", "-e", f"{ref}^{{commit}}"], cwd=repo_dir).returncode == 0


def _git_checkout_commit(repo_dir: Path, ref: str) -> bool:
    """Cleanly check out ``ref`` in ``repo_dir``, fetching depth=1 if not already present locally."""
    if not _is_git_repo(repo_dir) or not ref:
        return False
    _run(["git", "checkout", "-q", "--", "."], cwd=repo_dir)
    _run(["git", "clean", "-fdq"], cwd=repo_dir)

    if _git_has_commit(repo_dir, ref):
        return _run(["git", "checkout", "-q", "--detach", ref], cwd=repo_dir).returncode == 0

    for attempt in range(1, 3):
        fetch = _run(["git", "fetch", "--depth=1", "-q", "origin", ref], cwd=repo_dir)
        if fetch.returncode == 0:
            chk = _run(["git", "checkout", "-q", "--detach", "FETCH_HEAD"], cwd=repo_dir)
            if chk.returncode == 0:
                return True
        if attempt == 1:
            # Some remotes disallow fetching an arbitrary SHA by depth=1; try plain fetch once.
            fetch2 = _run(["git", "fetch", "-q", "origin", ref], cwd=repo_dir)
            if fetch2.returncode == 0:
                chk = _run(["git", "checkout", "-q", "--detach", "FETCH_HEAD"], cwd=repo_dir)
                if chk.returncode == 0:
                    return True
    return False


def extract_ksu_commits_from_text(text: str) -> list[str]:
    found: list[str] = []
    seen: set[str] = set()
    for pat in KSU_COMMIT_PATTERNS:
        for match in pat.finditer(text or ""):
            sha = match.group(1).lower()
            if sha not in seen:
                seen.add(sha)
                found.append(sha)
    return found


def discover_synced_ksu_commits(
    susfs_dir: Path,
    susfs_ref: str,
    *,
    stable_ksu_ref: str = "",
    log_limit: int = 15,
) -> list[str]:
    """Return prioritized unique official KernelSU commits referenced by ``susfs_dir`` history + config."""
    candidates: list[str] = []
    seen: set[str] = set()

    def _add(sha: str) -> None:
        clean = (sha or "").strip().lower()
        if clean and SHA40_RE.fullmatch(clean) and clean not in seen:
            seen.add(clean)
            candidates.append(clean)

    if _is_git_repo(susfs_dir):
        proc = _run(["git", "log", f"-n{max(1, log_limit)}", "--format=%B%n---END---", susfs_ref], cwd=susfs_dir)
        if proc.returncode == 0:
            for sha in extract_ksu_commits_from_text(proc.stdout):
                _add(sha)
    _add(stable_ksu_ref)
    return candidates


def load_stable_pins(patch_config_path: Path, susfs_branch: str) -> tuple[str, str]:
    """Return ``(stable_susfs_ref, stable_ksu_ref)`` for ``susfs_branch`` from ``config/patch.json``."""
    if not patch_config_path.is_file():
        return "", ""
    try:
        data = json.loads(patch_config_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return "", ""
    stable = ((data.get("susfs") or {}).get("channels") or {}).get("stable") or {}
    refs = stable.get("refs") or {}
    ksu_refs = stable.get("ksu_refs") or {}
    susfs_ref = str(refs.get(susfs_branch) or stable.get("ref") or "").strip().lower()
    ksu_ref = str(ksu_refs.get(susfs_branch) or stable.get("ksu_ref") or "").strip().lower()
    return susfs_ref, ksu_ref


def _patch_dry_run_ok(target_dir: Path, patch_text: str, *, strict_git_apply: bool) -> bool:
    if compat.git_apply_check_text(target_dir, patch_text).returncode == 0:
        return True
    if strict_git_apply or not shutil.which("patch"):
        return False
    for extra in ([], ["--fuzz=3"]):
        proc = subprocess.run(
            ["patch", "-p1", "--dry-run", "--forward", *extra],
            cwd=str(target_dir),
            input=patch_text,
            capture_output=True,
            text=True,
        )
        if proc.returncode == 0:
            return True
    return False


def evaluate_patch(
    target_dir: Path,
    patch_path: Path,
    *,
    strict_git_apply: bool,
) -> tuple[bool, str, list[str]]:
    """Test whether ``patch_path`` applies to ``target_dir`` (directly or via compat v2).

    Returns ``(ok, final_patch_text, adapted_files)``. Never mutates ``patch_path`` or ``target_dir``.
    """
    if not patch_path.is_file():
        return False, "", []
    orig_text = patch_path.read_text(encoding="utf-8", errors="replace")
    if compat.git_apply_check_text(target_dir, orig_text).returncode == 0:
        return True, orig_text, []

    adapted_text, adapted_files = compat.adapt_patch_text(target_dir, orig_text)
    if adapted_files and compat.git_apply_check_text(target_dir, adapted_text).returncode == 0:
        return True, adapted_text, adapted_files

    if not strict_git_apply and _patch_dry_run_ok(target_dir, orig_text, strict_git_apply=False):
        return True, orig_text, []
    return False, orig_text, []


def _atomic_write_text(path: Path, content: str) -> None:
    tmp_path: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            prefix="susfs-autofix-",
            suffix=".tmp",
            dir=str(path.parent),
            delete=False,
        ) as fh:
            fh.write(content)
            tmp_path = Path(fh.name)
        os.replace(tmp_path, path)
        tmp_path = None
    finally:
        if tmp_path is not None and tmp_path.exists():
            tmp_path.unlink(missing_ok=True)


def _append_diff(diff_out: Path | None, name: str, before: str, after: str) -> None:
    if diff_out is None or before == after:
        return
    diff_lines = list(
        difflib.unified_diff(
            before.splitlines(keepends=True),
            after.splitlines(keepends=True),
            fromfile=f"a/{name}",
            tofile=f"b/{name}",
        )
    )
    if not diff_lines:
        return
    diff_out.parent.mkdir(parents=True, exist_ok=True)
    with diff_out.open("a", encoding="utf-8") as fh:
        fh.writelines(diff_lines)


def _append_report(report_out: Path | None, lines: list[str]) -> None:
    if report_out is None or not lines:
        return
    report_out.parent.mkdir(parents=True, exist_ok=True)
    with report_out.open("a", encoding="utf-8") as fh:
        for line in lines:
            fh.write(line.rstrip() + "\n")


def _kernel_patch_path(susfs_dir: Path, susfs_branch: str) -> Path:
    suffix = susfs_branch[len("gki-") :] if susfs_branch.startswith("gki-") else susfs_branch
    return susfs_dir / "kernel_patches" / f"50_add_susfs_in_gki-{suffix}.patch"


def _hook_patch_path(susfs_dir: Path) -> Path:
    return susfs_dir / "kernel_patches" / "KernelSU" / "10_enable_susfs_for_ksu.patch"


def _list_susfs_candidates(
    susfs_dir: Path,
    *,
    allow_rollback: bool,
    max_rollback: int,
    stable_susfs_ref: str,
) -> list[str]:
    head = _git_head(susfs_dir)
    if not head:
        return []
    candidates = [head]
    if not allow_rollback:
        return candidates

    proc = _run(["git", "rev-list", f"--max-count={max(1, max_rollback) + 1}", "HEAD"], cwd=susfs_dir)
    if proc.returncode == 0:
        for line in proc.stdout.splitlines():
            sha = line.strip().lower()
            if sha and sha not in candidates:
                candidates.append(sha)
    if stable_susfs_ref and SHA40_RE.fullmatch(stable_susfs_ref) and stable_susfs_ref not in candidates:
        candidates.append(stable_susfs_ref)
    return candidates


def resolve_susfs_and_ksu(
    *,
    kernel_dir: Path,
    susfs_dir: Path,
    susfs_branch: str,
    manager_dir: Path | None = None,
    manager_repo: str = "",
    patch_config_path: Path = ROOT / "config" / "patch.json",
    allow_ksu_sync: bool = False,
    allow_susfs_rollback: bool = False,
    max_rollback: int = 5,
    skip_kernel_patch: bool = False,
    skip_manager_patch: bool = False,
    strict_git_apply: bool = False,
    diff_out: Path | None = None,
    report_out: Path | None = None,
) -> tuple[bool, dict[str, Any]]:
    """Resolve a clean (SUSFS commit, official KernelSU commit, adapted patches) combination."""
    stable_susfs_ref, stable_ksu_ref = load_stable_pins(patch_config_path, susfs_branch)
    orig_susfs_sha = _git_head(susfs_dir) if _is_git_repo(susfs_dir) else ""
    orig_ksu_sha = _git_head(manager_dir) if (manager_dir is not None and _is_git_repo(manager_dir)) else ""

    can_sync_ksu = bool(
        allow_ksu_sync
        and not skip_manager_patch
        and manager_dir is not None
        and _is_git_repo(manager_dir)
        and (not manager_repo or manager_repo.strip().lower() == "tiann/kernelsu")
    )
    susfs_candidates = _list_susfs_candidates(
        susfs_dir,
        allow_rollback=allow_susfs_rollback,
        max_rollback=max_rollback,
        stable_susfs_ref=stable_susfs_ref,
    )
    if not susfs_candidates:
        # Non-git susfs_dir fallback: evaluate in place once.
        susfs_candidates = [""]

    tried_errors: list[str] = []

    for idx, cand_susfs in enumerate(susfs_candidates):
        if cand_susfs and idx > 0:
            if not _git_checkout_commit(susfs_dir, cand_susfs):
                tried_errors.append(f"susfs {cand_susfs[:12]}: checkout failed")
                continue

        # Reset manager_dir to its original commit before evaluating a new SUSFS candidate.
        if orig_ksu_sha and manager_dir is not None and _git_head(manager_dir) != orig_ksu_sha:
            _git_checkout_commit(manager_dir, orig_ksu_sha)

        kpatch_path = _kernel_patch_path(susfs_dir, susfs_branch)
        hpatch_path = _hook_patch_path(susfs_dir)

        # Step 1: Check kernel patch first (fast, no remote KSU fetch wasted if kernel patch is broken).
        k_orig_text = ""
        k_final_text = ""
        k_adapted: list[str] = []
        if not skip_kernel_patch:
            if not kpatch_path.is_file():
                tried_errors.append(f"susfs {cand_susfs[:12] or 'current'}: missing {kpatch_path.name}")
                continue
            k_orig_text = kpatch_path.read_text(encoding="utf-8", errors="replace")
            k_ok, k_final_text, k_adapted = evaluate_patch(
                kernel_dir, kpatch_path, strict_git_apply=strict_git_apply
            )
            if not k_ok:
                tried_errors.append(f"susfs {cand_susfs[:12] or 'current'}: kernel patch conflict")
                continue

        # Step 2: Check manager hook patch (and auto-sync official KernelSU if allowed and needed).
        h_orig_text = ""
        h_final_text = ""
        h_adapted: list[str] = []
        ksu_synced = False
        final_ksu_sha = orig_ksu_sha

        if not skip_manager_patch and manager_dir is not None:
            if not hpatch_path.is_file():
                tried_errors.append(f"susfs {cand_susfs[:12] or 'current'}: missing {hpatch_path.name}")
                continue
            h_orig_text = hpatch_path.read_text(encoding="utf-8", errors="replace")
            h_ok, h_final_text, h_adapted = evaluate_patch(
                manager_dir, hpatch_path, strict_git_apply=strict_git_apply
            )
            if not h_ok and can_sync_ksu:
                ksu_cands = discover_synced_ksu_commits(
                    susfs_dir,
                    cand_susfs or "HEAD",
                    stable_ksu_ref=stable_ksu_ref,
                )
                for cand_ksu in ksu_cands:
                    if cand_ksu == orig_ksu_sha:
                        continue
                    if not _git_checkout_commit(manager_dir, cand_ksu):
                        continue
                    h_ok, h_final_text, h_adapted = evaluate_patch(
                        manager_dir, hpatch_path, strict_git_apply=strict_git_apply
                    )
                    if h_ok:
                        ksu_synced = True
                        final_ksu_sha = _git_head(manager_dir) or cand_ksu
                        break
            if not h_ok:
                tried_errors.append(f"susfs {cand_susfs[:12] or 'current'}: KernelSU hook patch conflict")
                continue

        # Success! Commit adapted patch files atomically and record report/diff.
        if not skip_kernel_patch and k_adapted and k_final_text != k_orig_text:
            _atomic_write_text(kpatch_path, k_final_text)
            _append_diff(diff_out, kpatch_path.name, k_orig_text, k_final_text)
        if not skip_manager_patch and manager_dir is not None and h_adapted and h_final_text != h_orig_text:
            _atomic_write_text(hpatch_path, h_final_text)
            _append_diff(diff_out, hpatch_path.name, h_orig_text, h_final_text)

        final_susfs_sha = _git_head(susfs_dir) if _is_git_repo(susfs_dir) else cand_susfs
        susfs_rolled_back = bool(orig_susfs_sha and final_susfs_sha and final_susfs_sha != orig_susfs_sha)

        report_lines: list[str] = []
        if susfs_rolled_back:
            label = "stable pin" if final_susfs_sha == stable_susfs_ref else f"ancestor -{idx}"
            report_lines.append(
                f"SUSFS auto-rollback ({susfs_branch}): tip {orig_susfs_sha[:12]} conflicted; "
                f"rolled back to {final_susfs_sha[:12]} ({label})"
            )
        if ksu_synced:
            report_lines.append(
                f"KernelSU auto-sync: switched official KernelSU {orig_ksu_sha[:12]} -> "
                f"{final_ksu_sha[:12]} to match 10_enable_susfs_for_ksu.patch"
            )
        if k_adapted:
            shown = ", ".join(k_adapted[:6]) + (f", +{len(k_adapted) - 6} more" if len(k_adapted) > 6 else "")
            report_lines.append(f"SUSFS compat auto-fix ({kpatch_path.name}): adapted {shown}")
        if h_adapted:
            shown = ", ".join(h_adapted[:6]) + (f", +{len(h_adapted) - 6} more" if len(h_adapted) > 6 else "")
            report_lines.append(f"SUSFS compat auto-fix ({hpatch_path.name}): adapted {shown}")

        _append_report(report_out, report_lines)
        for line in report_lines:
            print(line)

        state = {
            "ok": True,
            "susfs_branch": susfs_branch,
            "orig_susfs_commit": orig_susfs_sha,
            "susfs_commit": final_susfs_sha,
            "susfs_rolled_back": susfs_rolled_back,
            "orig_ksu_commit": orig_ksu_sha,
            "ksu_commit": final_ksu_sha,
            "ksu_synced": ksu_synced,
            "adapted_kernel_files": k_adapted,
            "adapted_manager_files": h_adapted,
            "report_lines": report_lines,
        }
        return True, state

    # All candidates failed: restore original checkouts cleanly so caller error logs match requested refs.
    if orig_susfs_sha and _is_git_repo(susfs_dir) and _git_head(susfs_dir) != orig_susfs_sha:
        _git_checkout_commit(susfs_dir, orig_susfs_sha)
    if orig_ksu_sha and manager_dir is not None and _is_git_repo(manager_dir) and _git_head(manager_dir) != orig_ksu_sha:
        _git_checkout_commit(manager_dir, orig_ksu_sha)

    return False, {
        "ok": False,
        "susfs_branch": susfs_branch,
        "orig_susfs_commit": orig_susfs_sha,
        "susfs_commit": orig_susfs_sha,
        "susfs_rolled_back": False,
        "orig_ksu_commit": orig_ksu_sha,
        "ksu_commit": orig_ksu_sha,
        "ksu_synced": False,
        "adapted_kernel_files": [],
        "adapted_manager_files": [],
        "errors": tried_errors,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--kernel-dir", type=Path, required=True, help="Checked-out kernel source directory")
    parser.add_argument("--susfs-dir", type=Path, required=True, help="Checked-out susfs4ksu repository directory")
    parser.add_argument("--susfs-branch", required=True, help="SUSFS branch name (e.g. gki-android12-5.10)")
    parser.add_argument("--manager-dir", type=Path, default=None, help="Checked-out root manager directory")
    parser.add_argument("--manager-repo", default="", help="Root manager owner/repo (e.g. tiann/KernelSU)")
    parser.add_argument("--patch-config", type=Path, default=ROOT / "config" / "patch.json", help="Path to config/patch.json")
    parser.add_argument("--allow-ksu-sync", action="store_true", help="Allow switching official KernelSU to synced commit")
    parser.add_argument("--allow-susfs-rollback", action="store_true", help="Allow rolling back broken susfs=latest tip")
    parser.add_argument("--max-rollback", type=int, default=5, help="Max ancestor commits to try on rollback (default: 5)")
    parser.add_argument("--skip-kernel-patch", action="store_true", help="Skip kernel patch checks (kernel already patched)")
    parser.add_argument("--skip-manager-patch", action="store_true", help="Skip manager hook checks (manager has builtin SUSFS)")
    parser.add_argument("--strict-git-apply", action="store_true", help="Require clean git apply --check (no patch --fuzz fallback)")
    parser.add_argument("--diff-out", type=Path, default=None, help="Optional path to append adaptation unified diff")
    parser.add_argument("--report-out", type=Path, default=None, help="Optional path to append auto-fix summary lines")
    parser.add_argument("--state-out", type=Path, default=None, help="Optional path to write JSON resolution state")
    args = parser.parse_args(argv)

    ok, state = resolve_susfs_and_ksu(
        kernel_dir=args.kernel_dir.resolve(),
        susfs_dir=args.susfs_dir.resolve(),
        susfs_branch=args.susfs_branch.strip(),
        manager_dir=args.manager_dir.resolve() if args.manager_dir is not None else None,
        manager_repo=args.manager_repo.strip(),
        patch_config_path=args.patch_config.resolve(),
        allow_ksu_sync=args.allow_ksu_sync,
        allow_susfs_rollback=args.allow_susfs_rollback,
        max_rollback=max(1, args.max_rollback),
        skip_kernel_patch=args.skip_kernel_patch,
        skip_manager_patch=args.skip_manager_patch,
        strict_git_apply=args.strict_git_apply,
        diff_out=args.diff_out,
        report_out=args.report_out,
    )

    if args.state_out is not None:
        args.state_out.parent.mkdir(parents=True, exist_ok=True)
        args.state_out.write_text(json.dumps(state, indent=2, sort_keys=True) + "\n", encoding="utf-8")

    if not ok:
        print("SUSFS auto-fix could not find a clean patch combination:", file=sys.stderr)
        for err in state.get("errors", []):
            print(f"  - {err}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
