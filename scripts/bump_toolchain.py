#!/usr/bin/env python3
"""Bump a toolchain entry in config/toolchains.json with verified upstream URL/SHA-256."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any, Callable

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_TOOLCHAINS_JSON = ROOT / "config" / "toolchains.json"

try:
    from scripts.check_upstream_updates import (
        CLANG_REV_RE,
        GITHUB_RELEASE_URL_RE,
        KERNEL_ORG_LLVM_RE,
        _github_headers,
        _http_get_text,
        fetch_aosp_latest_clang_dir,
        fetch_github_latest_release,
    )
except ImportError:  # pragma: no cover - direct script invocation
    sys.path.insert(0, str(ROOT))
    from scripts.check_upstream_updates import (
        CLANG_REV_RE,
        GITHUB_RELEASE_URL_RE,
        KERNEL_ORG_LLVM_RE,
        _github_headers,
        _http_get_text,
        fetch_aosp_latest_clang_dir,
        fetch_github_latest_release,
    )


def _stream_sha256(url: str, *, timeout: int = 300, retries: int = 3) -> tuple[str, int]:
    """Download url in chunks with retry/backoff and return (hex_sha256, total_bytes)."""
    last_err: Exception | None = None
    for attempt in range(1, max(1, retries) + 1):
        req = urllib.request.Request(url, headers={"User-Agent": "kernel-builder-toolchain-bump"})
        hasher = hashlib.sha256()
        total = 0
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                while True:
                    chunk = resp.read(256 * 1024)
                    if not chunk:
                        break
                    hasher.update(chunk)
                    total += len(chunk)
            if total == 0:
                raise RuntimeError(f"Downloaded 0 bytes from {url}")
            return hasher.hexdigest(), total
        except (urllib.error.URLError, TimeoutError, OSError, RuntimeError) as exc:
            last_err = exc
            if attempt >= retries:
                break
            delay = attempt * 3
            print(f"::warning::Download attempt {attempt}/{retries} failed for {url}: {exc}; retrying in {delay}s", file=sys.stderr)
            time.sleep(delay)
    assert last_err is not None
    raise last_err


def _fetch_aosp_clang_dirs(
    git_url: str,
    branch: str,
    *,
    getter: Callable[..., str] = _http_get_text,
) -> list[str]:
    base = git_url.rstrip("/")
    url = f"{base}/+/{urllib.parse.quote(branch, safe='')}/?format=JSON"
    raw = getter(url)
    if raw.startswith(")]}'"):
        raw = raw.split("\n", 1)[1] if "\n" in raw else ""
    data = json.loads(raw)
    return [str(entry.get("name") or "") for entry in data.get("entries", []) if CLANG_REV_RE.match(str(entry.get("name") or ""))]


def _pick_github_asset(assets: list[dict[str, Any]], current_filename: str) -> dict[str, str]:
    """Choose the matching Linux x86_64 archive asset from a GitHub release."""
    cur_lower = current_filename.lower()
    want_ext = ".tar.xz" if cur_lower.endswith(".tar.xz") else ".tar.gz" if cur_lower.endswith(".tar.gz") else ".tar.zst" if cur_lower.endswith(".tar.zst") else ""
    skip_tokens = ("arm64", "aarch64", "darwin", "macos", "win", "windows", "freebsd", ".sig", ".asc", ".sha256", ".txt", "src")

    candidates: list[tuple[int, dict[str, str]]] = []
    for asset in assets:
        if not isinstance(asset, dict):
            continue
        name = str(asset.get("name") or "")
        dl_url = str(asset.get("browser_download_url") or "")
        if not name or not dl_url.startswith("https://"):
            continue
        lname = name.lower()
        if any(tok in lname for tok in skip_tokens):
            continue
        if not lname.endswith((".tar.xz", ".tar.gz", ".tar.zst", ".tgz", ".txz")):
            continue
        score = 0
        if want_ext and lname.endswith(want_ext):
            score += 5
        if "linux" in cur_lower and "linux" in lname:
            score += 4
        if "x64" in cur_lower and ("x64" in lname or "x86_64" in lname):
            score += 4
        if "x86_64" in cur_lower and ("x86_64" in lname or "x64" in lname):
            score += 4
        prefix = re.split(r"[-_][0-9]", current_filename, maxsplit=1)[0].lower()
        if prefix and lname.startswith(prefix):
            score += 6
        candidates.append((score, {"name": name, "url": dl_url}))

    if not candidates:
        raise RuntimeError(f"No matching Linux x86_64 archive asset found (expected pattern similar to {current_filename})")
    candidates.sort(key=lambda item: item[0], reverse=True)
    return candidates[0][1]


def compute_toolchain_bump(
    toolchains: dict[str, dict[str, Any]],
    key: str,
    *,
    target_version: str = "",
    token: str = "",
    getter: Callable[..., str] = _http_get_text,
    hasher: Callable[[str], tuple[str, int]] = _stream_sha256,
) -> dict[str, Any]:
    if key not in toolchains:
        raise SystemExit(f"Unknown toolchain key '{key}'. Available: {', '.join(sorted(toolchains))}")

    entry = dict(toolchains[key])
    target = target_version.strip()

    if entry.get("git"):
        git_url = str(entry["git"])
        branch = str(entry.get("branch", "main-kernel"))
        old_ver = str(entry.get("dir", ""))
        if not target:
            new_ver = fetch_aosp_latest_clang_dir(git_url, branch, getter=getter)
            if not new_ver:
                raise RuntimeError(f"Could not resolve latest clang-r* directory from {git_url} ({branch})")
        else:
            new_ver = target if target.startswith("clang-") else f"clang-{target}"
            if not CLANG_REV_RE.match(new_ver):
                raise SystemExit(f"Invalid AOSP clang dir '{target}' (expected clang-rXXXXXX)")
            available = _fetch_aosp_clang_dirs(git_url, branch, getter=getter)
            if available and new_ver not in available:
                raise SystemExit(f"'{new_ver}' not found on {git_url} branch '{branch}'")
        changed = new_ver != old_ver
        if changed:
            entry["dir"] = new_ver
            if isinstance(entry.get("notes"), str) and old_ver:
                entry["notes"] = entry["notes"].replace(old_ver, new_ver)
        return {
            "key": key,
            "kind": "aosp-git",
            "changed": changed,
            "old_version": old_ver,
            "new_version": new_ver,
            "new_url": "",
            "new_sha256": "",
            "size_bytes": 0,
            "updated_entry": entry,
        }

    url = str(entry.get("url", ""))
    gh_match = GITHUB_RELEASE_URL_RE.match(url)
    ko_match = KERNEL_ORG_LLVM_RE.match(url)

    if gh_match:
        repo, old_tag = gh_match.group(1), gh_match.group(2)
        current_filename = Path(urllib.parse.urlsplit(url).path).name
        if target:
            rel_url = f"https://api.github.com/repos/{repo}/releases/tags/{urllib.parse.quote(target, safe='')}"
        else:
            rel_url = f"https://api.github.com/repos/{repo}/releases/latest"
        rel_data = json.loads(getter(rel_url, headers=_github_headers(token)))
        new_tag = str(rel_data.get("tag_name") or target)
        if not new_tag:
            raise RuntimeError(f"GitHub release for {repo} has no tag_name")
        if new_tag == old_tag:
            return {
                "key": key,
                "kind": "github-release",
                "changed": False,
                "old_version": old_tag,
                "new_version": new_tag,
                "new_url": url,
                "new_sha256": str(entry.get("sha256") or ""),
                "size_bytes": 0,
                "updated_entry": entry,
            }
        asset = _pick_github_asset(rel_data.get("assets") or [], current_filename)
        digest, size_bytes = hasher(asset["url"])
        entry["url"] = asset["url"]
        entry["sha256"] = digest
        if isinstance(entry.get("notes"), str):
            notes = entry["notes"].replace(old_tag, new_tag)
            old_num = old_tag[len("llvmorg-") :] if old_tag.startswith("llvmorg-") else old_tag
            new_num = new_tag[len("llvmorg-") :] if new_tag.startswith("llvmorg-") else new_tag
            notes = notes.replace(old_num, new_num)
            entry["notes"] = notes
        return {
            "key": key,
            "kind": "github-release",
            "changed": True,
            "old_version": old_tag,
            "new_version": new_tag,
            "new_url": asset["url"],
            "new_sha256": digest,
            "size_bytes": size_bytes,
            "updated_entry": entry,
        }

    if ko_match:
        old_ver = ko_match.group(1)
        if target:
            new_ver = target[len("llvmorg-") :] if target.startswith("llvmorg-") else target.removeprefix("llvm-")
        else:
            latest = fetch_github_latest_release("llvm/llvm-project", token=token, getter=getter)
            tag = latest.get("tag", "")
            new_ver = tag[len("llvmorg-") :] if tag.startswith("llvmorg-") else tag
        if not re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+", new_ver):
            raise SystemExit(f"Invalid LLVM version '{new_ver}' for kernel.org slim toolchain")
        if new_ver == old_ver:
            return {
                "key": key,
                "kind": "kernel-org-llvm",
                "changed": False,
                "old_version": old_ver,
                "new_version": new_ver,
                "new_url": url,
                "new_sha256": str(entry.get("sha256") or ""),
                "size_bytes": 0,
                "updated_entry": entry,
            }
        new_url = url.replace(f"llvm-{old_ver}-", f"llvm-{new_ver}-")
        digest, size_bytes = hasher(new_url)
        entry["url"] = new_url
        entry["sha256"] = digest
        if isinstance(entry.get("notes"), str):
            entry["notes"] = entry["notes"].replace(old_ver, new_ver)
        return {
            "key": key,
            "kind": "kernel-org-llvm",
            "changed": True,
            "old_version": old_ver,
            "new_version": new_ver,
            "new_url": new_url,
            "new_sha256": digest,
            "size_bytes": size_bytes,
            "updated_entry": entry,
        }

    raise SystemExit(f"Toolchain '{key}' does not use a supported auto-bump source (AOSP Gitiles, GitHub Releases, or kernel.org LLVM)")


def render_pr_body(result: dict[str, Any]) -> str:
    lines = [
        f"## Toolchain Bump: `{result['key']}`",
        "",
        "| Field | Value |",
        "| --- | --- |",
        f"| **Toolchain Key** | `{result['key']}` |",
        f"| **Previous Version** | `{result['old_version']}` |",
        f"| **New Version** | `{result['new_version']}` |",
    ]
    if result.get("new_url"):
        lines.append(f"| **Archive URL** | `{result['new_url']}` |")
    if result.get("new_sha256"):
        lines.append(f"| **Verified SHA-256** | `{result['new_sha256']}` |")
    if result.get("size_bytes"):
        lines.append(f"| **Archive Size** | `{result['size_bytes'] / (1024 * 1024):.2f} MiB` |")
    lines.extend(
        [
            "",
            "Generated automatically by `.github/workflows/update-toolchain.yml` after verifying `scripts/validate.py` and the unit test suite.",
            "",
        ]
    )
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--toolchain", required=True, help="Toolchain key in config/toolchains.json")
    parser.add_argument("--version", default="", help="Optional target version/tag/dir (default: latest upstream)")
    parser.add_argument("--toolchains-json", type=Path, default=DEFAULT_TOOLCHAINS_JSON)
    parser.add_argument("--dry-run", action="store_true", help="Compute update without modifying toolchains.json")
    parser.add_argument("--github-output", type=Path, default=None)
    parser.add_argument("--pr-body", type=Path, default=None)
    parser.add_argument("--step-summary", type=Path, default=None)
    args = parser.parse_args(argv)

    token = os.environ.get("GH_TOKEN") or os.environ.get("GITHUB_TOKEN") or ""
    toolchains = json.loads(args.toolchains_json.read_text(encoding="utf-8"))
    result = compute_toolchain_bump(
        toolchains,
        args.toolchain,
        target_version=args.version,
        token=token,
    )

    if result["changed"] and not args.dry_run:
        toolchains[args.toolchain] = result["updated_entry"]
        args.toolchains_json.write_text(json.dumps(toolchains, indent=2) + "\n", encoding="utf-8")

    if args.github_output is not None:
        with args.github_output.open("a", encoding="utf-8") as fh:
            fh.write(f"changed={'true' if result['changed'] else 'false'}\n")
            fh.write(f"old_version={result['old_version']}\n")
            fh.write(f"new_version={result['new_version']}\n")
            fh.write(f"new_sha256={result['new_sha256']}\n")

    md = render_pr_body(result) if result["changed"] else (
        f"## Toolchain `{result['key']}` is already up to date (`{result['old_version']}`)\n"
    )
    if args.pr_body is not None:
        args.pr_body.write_text(md, encoding="utf-8")
    if args.step_summary is not None:
        with args.step_summary.open("a", encoding="utf-8") as fh:
            fh.write(md)

    if result["changed"]:
        action = "Would bump" if args.dry_run else "Bumped"
        print(f"{action} {result['key']}: {result['old_version']} -> {result['new_version']}")
    else:
        print(f"{result['key']} is already at {result['old_version']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
