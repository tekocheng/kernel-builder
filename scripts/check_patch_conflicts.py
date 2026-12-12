#!/usr/bin/env python3
"""Pre-flight checker that verifies patches/ apply cleanly against upstream kernel HEADs."""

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

ROOT = Path(__file__).resolve().parents[1]
_SCRIPTS_DIR = str(Path(__file__).resolve().parent)
if _SCRIPTS_DIR not in sys.path:
    sys.path.insert(0, _SCRIPTS_DIR)

import apply_optional_patches  # noqa: E402
import apply_susfs_compat as susfs_compat  # noqa: E402
import gh_http  # noqa: E402
import plan as plan_mod  # noqa: E402
PZQQT_TARGETS = {
    "bouquet": ("Pzqqt/android_kernel_xiaomi_marble", "bouquet_ci"),
    "melt": ("Pzqqt/android_kernel_xiaomi_marble", "melt-rebase-4LazyGoogle"),
}


def _candidate_sources(sources_cfg: dict) -> list[str]:
    candidate_sources: list[str] = []
    for key, entry in sources_cfg.items():
        if key == "custom":
            continue
        if entry.get("fetch") == "git" and entry.get("repo") and entry.get("ref"):
            candidate_sources.append(key)
        elif (
            entry.get("fetch") == "manifest"
            and entry.get("manifest_repo")
            and entry.get("manifest_ref")
            and entry.get("kernel_path")
        ):
            candidate_sources.append(key)
    for key in PZQQT_TARGETS:
        if key not in candidate_sources:
            candidate_sources.append(key)
    return candidate_sources


def discover_patch_targets(patches_dir: Path, sources_cfg: dict) -> dict[str, list[Path]]:
    """Map source keys that have applicable .patch files to their ordered patch lists."""
    if not patches_dir.is_dir():
        return {}

    common_dir = patches_dir / "common"
    common_patches = sorted(p for p in common_dir.glob("*.patch") if p.is_file()) if common_dir.is_dir() else []

    result: dict[str, list[Path]] = {}
    for key in _candidate_sources(sources_cfg):
        src_dir = patches_dir / key
        src_patches = sorted(p for p in src_dir.glob("*.patch") if p.is_file()) if src_dir.is_dir() else []
        combined = [*common_patches, *src_patches]
        if combined:
            result[key] = combined
    return result


def _to_git_url(repo: str) -> str:
    if not repo.startswith(("https://", "http://", "git@", "ssh://", "file://", "/")):
        return f"https://github.com/{repo}.git"
    return repo


def source_repo_and_ref(
    source_key: str,
    sources_cfg: dict,
    *,
    work_dir: Path | None = None,
) -> tuple[str, str]:
    if source_key in PZQQT_TARGETS:
        repo, ref = PZQQT_TARGETS[source_key]
        return _to_git_url(repo), ref

    entry = sources_cfg[source_key]
    if entry.get("fetch") == "manifest":
        manifest_url = _to_git_url(str(entry["manifest_repo"]))
        manifest_ref = str(entry["manifest_ref"])
        manifest_file = str(entry.get("manifest_file") or "default.xml")
        kernel_path = str(entry["kernel_path"])
        if work_dir is None:
            raise RuntimeError("work_dir is required to resolve manifest sources")
        mdir = work_dir / f"manifest-{source_key}"
        ok, clone_err = _shallow_clone(manifest_url, manifest_ref, mdir)
        if not ok:
            raise RuntimeError(clone_err or "manifest clone failed")
        rows = plan_mod.manifest_project_rows(
            mdir / manifest_file,
            list(entry.get("manifest_skip") or []),
            kernel_path,
            "",
            manifest_root=mdir,
        )
        for url, rev, path in rows:
            if path == kernel_path:
                return url, rev
        raise RuntimeError(f"Kernel path '{kernel_path}' not found in {manifest_file}")

    return _to_git_url(str(entry["repo"])), str(entry["ref"])


def check_patches_on_repo(
    repo_dir: Path,
    patches: list[Path],
    *,
    patches_root: Path | None = None,
    refresh_drifted: bool = False,
) -> list[dict[str, str]]:
    """Test applying each patch in order on a clean git tree (rolled back before returning)."""
    results: list[dict[str, str]] = []
    applied_any = False
    try:
        for patch in patches:
            label = str(patch.relative_to(patches_root)) if patches_root else patch.name
            chk = subprocess.run(
                ["git", "-C", str(repo_dir), "apply", "--check", "--whitespace=nowarn", str(patch)],
                capture_output=True,
                text=True,
                check=False,
            )
            if chk.returncode == 0:
                subprocess.run(
                    ["git", "-C", str(repo_dir), "apply", "--whitespace=nowarn", str(patch)],
                    capture_output=True,
                    text=True,
                    check=True,
                )
                applied_any = True
                results.append({"patch": label, "status": "clean", "detail": "applies cleanly"})
                continue

            rev = subprocess.run(
                ["git", "-C", str(repo_dir), "apply", "--reverse", "--check", "--whitespace=nowarn", str(patch)],
                capture_output=True,
                text=True,
                check=False,
            )
            if rev.returncode == 0:
                results.append({"patch": label, "status": "already-upstream", "detail": "already present upstream"})
            else:
                if refresh_drifted and not label.startswith(("common/", "optional/")):
                    orig_text = patch.read_text(encoding="utf-8", errors="replace")
                    adapted_text, adapted_files = susfs_compat.adapt_patch_text(repo_dir, orig_text)
                    if adapted_files and susfs_compat.git_apply_check_text(repo_dir, adapted_text).returncode == 0:
                        patch.write_text(adapted_text, encoding="utf-8")
                        subprocess.run(
                            ["git", "-C", str(repo_dir), "apply", "--whitespace=nowarn", str(patch)],
                            capture_output=True,
                            text=True,
                            check=True,
                        )
                        applied_any = True
                        results.append(
                            {
                                "patch": label,
                                "status": "refreshed",
                                "detail": f"refreshed drifted context ({', '.join(adapted_files[:4])})",
                            }
                        )
                        continue
                detail = (chk.stderr or chk.stdout or "git apply --check failed").strip().splitlines()
                results.append(
                    {
                        "patch": label,
                        "status": "conflict",
                        "detail": " | ".join(line.strip() for line in detail[:3]),
                    }
                )
    finally:
        if applied_any:
            subprocess.run(["git", "-C", str(repo_dir), "checkout", "--", "."], capture_output=True, check=False)
            subprocess.run(["git", "-C", str(repo_dir), "clean", "-fdq"], capture_output=True, check=False)
    return results


def check_optional_patches_on_repo(
    repo_dir: Path,
    optional_registry: dict[str, dict],
    *,
    root: Path = ROOT,
) -> list[dict[str, str]]:
    """Test applying each registered optional patch independently and roll back cleanly."""
    results: list[dict[str, str]] = []
    for key, entry in optional_registry.items():
        label = str(entry["patch"])
        if label.startswith("patches/"):
            label = label[len("patches/") :]
        detect_paths = [repo_dir / rel for rel in entry.get("detect_files", [])]
        if detect_paths and all(p.is_file() for p in detect_paths):
            results.append({"patch": label, "status": "already-upstream", "detail": f"optional ({key}) already present upstream"})
            continue

        try:
            outcome = apply_optional_patches.apply_optional_patch(repo_dir, key, entry, root=root)
            if outcome == "already_present":
                results.append({"patch": label, "status": "already-upstream", "detail": f"optional ({key}) already present upstream"})
            else:
                results.append({"patch": label, "status": "clean", "detail": f"optional ({key}) applies cleanly"})
        except Exception as exc:  # noqa: BLE001
            detail = " | ".join(line.strip() for line in str(exc).splitlines()[:3])
            results.append({"patch": label, "status": "conflict", "detail": f"optional ({key}): {detail}"})
        finally:
            subprocess.run(["git", "-C", str(repo_dir), "checkout", "--", "."], capture_output=True, check=False)
            subprocess.run(["git", "-C", str(repo_dir), "clean", "-fdq"], capture_output=True, check=False)
    return results


def _send_telegram(message: str) -> None:
    gh_http.send_telegram_text(
        os.environ.get("TELEGRAM_BOT_TOKEN", ""),
        os.environ.get("TELEGRAM_CHAT_ID", ""),
        message[:4000],
        default_topic=os.environ.get("TELEGRAM_TOPIC_ID", ""),
        timeout=15,
        label="Telegram patch conflict notification",
    )


_SHA_REF_RE = re.compile(r"^[0-9a-fA-F]{40}$")
_DIFF_HEADER_RE = re.compile(r"^(?:---|\+\+\+)\s+(?:[ab]/)?([^\t\r\n]+)")
_DIFF_GIT_RE = re.compile(r"^diff --git a/(.+?)\s+b/(.+?)\s*$")


def _extract_patch_paths(
    patches: list[Path],
    opt_entries: dict[str, dict] | None = None,
    *,
    root: Path = ROOT,
) -> list[str]:
    """Collect relative kernel paths touched by patches and optional patch handlers."""
    paths: set[str] = set()

    def _add(raw: str) -> None:
        clean = str(raw or "").strip().strip('"').lstrip("./")
        if not clean or clean == "/dev/null" or clean == "dev/null":
            return
        if clean.startswith(("/", "\\")) or "\\" in clean or ".." in Path(clean).parts:
            return
        paths.add(clean)

    def _scan_patch(p: Path) -> None:
        if not p.is_file():
            return
        try:
            text = p.read_text(encoding="utf-8", errors="replace")
        except OSError:
            return
        for line in text.splitlines():
            m_git = _DIFF_GIT_RE.match(line)
            if m_git:
                _add(m_git.group(1))
                _add(m_git.group(2))
                continue
            m_hdr = _DIFF_HEADER_RE.match(line)
            if m_hdr:
                _add(m_hdr.group(1))

    for pf in patches:
        _scan_patch(pf)

    for entry in (opt_entries or {}).values():
        patch_rel = str(entry.get("patch") or "").strip()
        if patch_rel:
            _scan_patch(root / patch_rel)
        for df in entry.get("detect_files") or []:
            _add(str(df))
        for wk in ("kconfig_wire", "makefile_wire"):
            wire = entry.get(wk)
            if isinstance(wire, dict) and wire.get("file"):
                _add(str(wire["file"]))
        if entry.get("handler") == "ntsync":
            for p in (
                "drivers/misc/Kconfig",
                "drivers/misc/Makefile",
                "drivers/misc/ntsync.c",
                "include/uapi/linux/ntsync.h",
            ):
                _add(p)

    return sorted(paths)


def _normalize_git_ref(ref: str) -> str:
    clean = ref.strip()
    for prefix in ("refs/heads/", "refs/tags/"):
        if clean.startswith(prefix):
            return clean[len(prefix) :]
    return clean


def _apply_sparse_checkout(dest: Path, sparse_paths: list[str], *, git_env: dict[str, str], checkout_ref: str = "") -> tuple[bool, str]:
    anchored = [f"/{p.lstrip('/')}" for p in sparse_paths if p.strip()]
    if not anchored:
        return False, "empty sparse paths"
    sp = subprocess.run(
        ["git", "-C", str(dest), "sparse-checkout", "set", "--no-cone", "--", *anchored],
        capture_output=True,
        text=True,
        check=False,
        timeout=60,
        env=git_env,
    )
    if sp.returncode != 0:
        return False, (sp.stderr or sp.stdout or "git sparse-checkout set failed").strip()
    chk_cmd = ["git", "-C", str(dest), "checkout", "-q"]
    if checkout_ref:
        chk_cmd.extend(["--detach", checkout_ref])
    chk = subprocess.run(
        chk_cmd,
        capture_output=True,
        text=True,
        check=False,
        timeout=90,
        env=git_env,
    )
    if chk.returncode != 0:
        return False, (chk.stderr or chk.stdout or "git checkout failed").strip()
    return True, ""


def _shallow_clone(
    repo_url: str,
    ref: str,
    dest: Path,
    *,
    sparse_paths: list[str] | None = None,
) -> tuple[bool, str]:
    """Shallow-clone a branch, tag, or commit SHA into ``dest`` (using blobless sparse checkout when possible)."""
    clean_ref = _normalize_git_ref(ref)
    git_env = {**os.environ, "GIT_TERMINAL_PROMPT": "0"}
    want_sparse = bool(sparse_paths)

    if not _SHA_REF_RE.fullmatch(clean_ref):
        if want_sparse:
            try:
                sp_clone = subprocess.run(
                    [
                        "git",
                        "clone",
                        "--depth=1",
                        "--filter=blob:none",
                        "--no-checkout",
                        "--single-branch",
                        "--branch",
                        clean_ref,
                        repo_url,
                        str(dest),
                    ],
                    capture_output=True,
                    text=True,
                    check=False,
                    timeout=90,
                    env=git_env,
                )
            except subprocess.TimeoutExpired:
                shutil.rmtree(dest, ignore_errors=True)
                sp_clone = None
            if sp_clone is not None and sp_clone.returncode == 0:
                ok_sp, _ = _apply_sparse_checkout(dest, sparse_paths or [], git_env=git_env)
                if ok_sp:
                    return True, ""
            shutil.rmtree(dest, ignore_errors=True)

        try:
            clone = subprocess.run(
                ["git", "clone", "--depth=1", "--single-branch", "--branch", clean_ref, repo_url, str(dest)],
                capture_output=True,
                text=True,
                check=False,
                timeout=120,
                env=git_env,
            )
        except subprocess.TimeoutExpired:
            shutil.rmtree(dest, ignore_errors=True)
            return False, "git clone timed out after 120s"
        if clone.returncode == 0:
            return True, ""
        shutil.rmtree(dest, ignore_errors=True)
        first_err = (clone.stderr or clone.stdout or "clone failed").strip()
    else:
        first_err = ""

    # Fallback for commit SHAs or non-branch refs (e.g. refs/pull/... or detached tags).
    dest.mkdir(parents=True, exist_ok=True)
    init = subprocess.run(["git", "init", "-q", str(dest)], capture_output=True, text=True, check=False, env=git_env)
    if init.returncode != 0:
        return False, (init.stderr or init.stdout or first_err or "git init failed").strip()
    subprocess.run(["git", "-C", str(dest), "remote", "add", "origin", repo_url], capture_output=True, text=True, check=False, env=git_env)

    fetched_blobless = False
    if want_sparse:
        try:
            sp_fetch = subprocess.run(
                ["git", "-C", str(dest), "fetch", "--depth=1", "--filter=blob:none", "origin", ref],
                capture_output=True,
                text=True,
                check=False,
                timeout=90,
                env=git_env,
            )
        except subprocess.TimeoutExpired:
            sp_fetch = None
        if sp_fetch is not None and sp_fetch.returncode == 0:
            ok_sp, _ = _apply_sparse_checkout(dest, sparse_paths or [], git_env=git_env, checkout_ref="FETCH_HEAD")
            if ok_sp:
                return True, ""
            fetched_blobless = True

    if fetched_blobless:
        shutil.rmtree(dest, ignore_errors=True)
        dest.mkdir(parents=True, exist_ok=True)
        subprocess.run(["git", "init", "-q", str(dest)], capture_output=True, text=True, check=False, env=git_env)
        subprocess.run(["git", "-C", str(dest), "remote", "add", "origin", repo_url], capture_output=True, text=True, check=False, env=git_env)

    try:
        fetch = subprocess.run(
            ["git", "-C", str(dest), "fetch", "--depth=1", "origin", ref],
            capture_output=True,
            text=True,
            check=False,
            timeout=120,
            env=git_env,
        )
    except subprocess.TimeoutExpired:
        return False, "git fetch timed out after 120s"
    if fetch.returncode != 0:
        detail = (fetch.stderr or fetch.stdout or first_err or "git fetch failed").strip()
        return False, detail
    chk = subprocess.run(
        ["git", "-C", str(dest), "checkout", "-q", "--detach", "FETCH_HEAD"],
        capture_output=True,
        text=True,
        check=False,
        env=git_env,
    )
    if chk.returncode != 0:
        return False, (chk.stderr or chk.stdout or "git checkout FETCH_HEAD failed").strip()
    return True, ""


def run_check(
    patches_dir: Path,
    sources_json: Path,
    *,
    only_sources: list[str] | None = None,
    optional_registry: Path | None = None,
    root: Path = ROOT,
    max_workers: int = 1,
    refresh_drifted: bool = False,
) -> tuple[bool, list[dict[str, object]]]:
    sources_cfg = json.loads(sources_json.read_text(encoding="utf-8"))
    targets = discover_patch_targets(patches_dir, sources_cfg)
    opt_entries: dict[str, dict] = {}
    if optional_registry is not None and optional_registry.is_file():
        opt_entries = apply_optional_patches.load_optional_patches(optional_registry, root=root, check_files=True)
        for src_key in _candidate_sources(sources_cfg):
            targets.setdefault(src_key, [])
    if only_sources:
        allowed = {s.strip() for s in only_sources if s.strip()}
        targets = {k: v for k, v in targets.items() if k in allowed}

    ordered_items = sorted(targets.items())

    def _check_one(tmp_path: Path, source_key: str, patch_list: list[Path]) -> tuple[bool, dict[str, object]]:
        clone_dir = tmp_path / source_key
        manifest_dir = tmp_path / f"manifest-{source_key}"
        sparse_paths = _extract_patch_paths(patch_list, opt_entries, root=root)
        try:
            try:
                repo_url, ref = source_repo_and_ref(source_key, sources_cfg, work_dir=tmp_path)
            except Exception as exc:  # noqa: BLE001
                exc_lines = str(exc).splitlines()
                err_detail = exc_lines[0] if exc_lines else exc.__class__.__name__
                return True, {
                    "source": source_key,
                    "ref": "manifest",
                    "head": "resolve-error",
                    "results": [{"patch": "*", "status": "error", "detail": err_detail}],
                }

            ok, clone_err = _shallow_clone(repo_url, ref, clone_dir, sparse_paths=sparse_paths)
            if not ok:
                err = clone_err.splitlines()[:2] if clone_err else ["clone failed"]
                return True, {
                    "source": source_key,
                    "ref": ref,
                    "head": "clone-error",
                    "results": [{"patch": "*", "status": "error", "detail": " | ".join(err)}],
                }

            head = subprocess.run(
                ["git", "-C", str(clone_dir), "rev-parse", "--short=12", "HEAD"],
                capture_output=True,
                text=True,
                check=False,
            ).stdout.strip()
            results = (
                check_patches_on_repo(
                    clone_dir,
                    patch_list,
                    patches_root=patches_dir,
                    refresh_drifted=refresh_drifted,
                )
                if patch_list
                else []
            )
            if opt_entries:
                results.extend(check_optional_patches_on_repo(clone_dir, opt_entries, root=root))
            conflict = any(item["status"] in {"conflict", "error"} for item in results)
            return conflict, {"source": source_key, "ref": ref, "head": head, "results": results}
        finally:
            shutil.rmtree(clone_dir, ignore_errors=True)
            shutil.rmtree(manifest_dir, ignore_errors=True)

    reports_by_key: dict[str, dict[str, object]] = {}
    has_conflicts = False

    with tempfile.TemporaryDirectory(prefix="patch-preflight-") as tmp:
        tmp_path = Path(tmp)
        workers = max(1, min(int(max_workers or 1), max(1, len(ordered_items))))
        if workers == 1:
            for source_key, patch_list in ordered_items:
                conflict, rep = _check_one(tmp_path, source_key, patch_list)
                has_conflicts = has_conflicts or conflict
                reports_by_key[source_key] = rep
        else:
            with ThreadPoolExecutor(max_workers=workers) as pool:
                futs = {
                    pool.submit(_check_one, tmp_path, source_key, patch_list): source_key
                    for source_key, patch_list in ordered_items
                }
                for fut in as_completed(futs):
                    src_key = futs[fut]
                    conflict, rep = fut.result()
                    has_conflicts = has_conflicts or conflict
                    reports_by_key[src_key] = rep

    reports = [reports_by_key[k] for k, _ in ordered_items if k in reports_by_key]
    return has_conflicts, reports


def retire_upstream_local_patches(
    patches_dir: Path,
    reports: list[dict[str, object]],
) -> list[str]:
    """Remove non-optional local patches that are already present upstream across all their targets."""
    statuses_by_patch: dict[str, set[str]] = {}
    for rep in reports:
        for item in rep["results"]:  # type: ignore[union-attr]
            label = str(item["patch"])
            if label == "*" or label.startswith("optional/"):
                continue
            statuses_by_patch.setdefault(label, set()).add(str(item["status"]))

    retired: list[str] = []
    for label, statuses in sorted(statuses_by_patch.items()):
        if statuses == {"already-upstream"}:
            target_file = patches_dir / label
            if target_file.is_file():
                target_file.unlink()
                retired.append(label)
    return retired


def render_summary(reports: list[dict[str, object]]) -> str:
    lines = ["### Pre-Flight `patches/` Compatibility Check", ""]
    if not reports:
        lines.append("No local `.patch` files found under `patches/` — nothing to pre-check.")
        lines.append("")
        return "\n".join(lines)

    lines.extend(["| Source | Branch / HEAD | Patch | Status | Detail |", "| --- | --- | --- | --- | --- |"])
    for rep in reports:
        src = str(rep["source"])
        ref_head = f"`{rep['ref']}` (`{rep['head']}`)"
        for item in rep["results"]:  # type: ignore[union-attr]
            status = str(item["status"])
            icon = {
                "clean": "OK",
                "refreshed": "REFRESHED",
                "already-upstream": "UPSTREAM",
                "conflict": "CONFLICT",
                "error": "ERROR",
            }.get(status, status)
            detail = str(item["detail"]).replace("|", "\\|")
            lines.append(f"| `{src}` | {ref_head} | `{item['patch']}` | **{icon}** | {detail} |")
    lines.append("")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--patches-dir", type=Path, default=ROOT / "patches")
    parser.add_argument("--sources", type=Path, default=ROOT / "config" / "sources.json")
    parser.add_argument("--optional-registry", type=Path, default=None, help="Optional config/optional-patches.json to pre-check")
    parser.add_argument("--source", action="append", default=[], help="Optional source key filter (repeatable)")
    parser.add_argument("--jobs", type=int, default=4, help="Max concurrent shallow sparse source checks (default: 4)")
    parser.add_argument("--autofix-patches", action="store_true", help="Retire already-upstream local patches and refresh drifted context")
    parser.add_argument("--pr-body-out", type=Path, default=None, help="Optional PR body output path when --autofix-patches mutates patches/")
    parser.add_argument("--step-summary", type=Path, default=None)
    parser.add_argument("--github-output", type=Path, default=None)
    parser.add_argument("--send-telegram", action="store_true")
    parser.add_argument("--run-url", default="")
    args = parser.parse_args(argv)

    has_conflicts, reports = run_check(
        args.patches_dir,
        args.sources,
        only_sources=args.source or None,
        optional_registry=args.optional_registry,
        max_workers=max(1, args.jobs),
        refresh_drifted=args.autofix_patches,
    )
    retired: list[str] = []
    refreshed: list[str] = []
    if args.autofix_patches:
        retired = retire_upstream_local_patches(args.patches_dir, reports)
        for rep in reports:
            for item in rep["results"]:  # type: ignore[union-attr]
                if item["status"] == "refreshed" and str(item["patch"]) not in refreshed:
                    refreshed.append(str(item["patch"]))

    patches_changed = bool(retired or refreshed)
    summary_md = render_summary(reports)
    print(summary_md)

    if args.pr_body_out is not None and patches_changed:
        body_lines = ["Automated maintenance of local kernel patches under `patches/`.", ""]
        if retired:
            body_lines.append("Retired (already present upstream):")
            body_lines.extend(f"- `patches/{p}`" for p in retired)
            body_lines.append("")
        if refreshed:
            body_lines.append("Refreshed drifted hunk context (zero-fuzz verified):")
            body_lines.extend(f"- `patches/{p}`" for p in refreshed)
            body_lines.append("")
        if args.run_url:
            body_lines.append(f"Triggered by workflow run: {args.run_url}")
            body_lines.append("")
        args.pr_body_out.parent.mkdir(parents=True, exist_ok=True)
        args.pr_body_out.write_text("\n".join(body_lines), encoding="utf-8")

    if args.step_summary:
        with args.step_summary.open("a", encoding="utf-8") as fh:
            fh.write(summary_md + "\n")

    if args.github_output:
        with args.github_output.open("a", encoding="utf-8") as fh:
            fh.write(f"has_conflicts={'true' if has_conflicts else 'false'}\n")
            fh.write(f"sources_checked={len(reports)}\n")
            fh.write(f"patches_changed={'true' if patches_changed else 'false'}\n")

    if has_conflicts and args.send_telegram:
        conflict_lines = ["Pre-flight patch conflict detected in patches/:"]
        for rep in reports:
            for item in rep["results"]:  # type: ignore[union-attr]
                if item["status"] in {"conflict", "error"}:
                    conflict_lines.append(f"- {rep['source']} ({rep['head']}): {item['patch']} — {item['detail']}")
        if args.run_url:
            conflict_lines.append(f"Run: {args.run_url}")
        _send_telegram("\n".join(conflict_lines))

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
