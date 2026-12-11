#!/usr/bin/env python3
"""Check upstream toolchain releases, kernel source HEADs, and Pzqqt/Melt updates."""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import urllib.error
import urllib.parse
from pathlib import Path
from typing import Any, Callable

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_TOOLCHAINS_JSON = ROOT / "config" / "toolchains.json"
DEFAULT_SOURCES_JSON = ROOT / "config" / "sources.json"
DEFAULT_MANAGERS_JSON = ROOT / "config" / "managers.json"
PZQQT_REPO = "Pzqqt/android_kernel_xiaomi_marble"

try:
    from scripts.gh_http import github_headers, http_get_text, send_telegram_text
except ImportError:  # pragma: no cover - direct script invocation
    sys.path.insert(0, str(ROOT))
    from scripts.gh_http import github_headers, http_get_text, send_telegram_text

GITHUB_RELEASE_URL_RE = re.compile(
    r"^https://github\.com/([A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+)/releases/download/([^/]+)/"
)
KERNEL_ORG_LLVM_RE = re.compile(
    r"^https://mirrors\.edge\.kernel\.org/pub/tools/llvm/files/llvm-([0-9]+\.[0-9]+\.[0-9]+)-"
)
CLANG_REV_RE = re.compile(r"^clang-r(\d+)$")


def _http_get_text(url: str, *, headers: dict[str, str] | None = None, timeout: int = 20) -> str:
    return http_get_text(
        url,
        headers=headers,
        timeout=timeout,
        user_agent="kernel-builder-upstream-check",
    )


def _github_headers(token: str = "") -> dict[str, str]:
    return github_headers(token, user_agent="kernel-builder-upstream-check")


def fetch_github_latest_release(
    repo: str,
    *,
    token: str = "",
    getter: Callable[..., str] = _http_get_text,
) -> dict[str, str]:
    url = f"https://api.github.com/repos/{repo}/releases/latest"
    data = json.loads(getter(url, headers=_github_headers(token)))
    return {
        "tag": str(data.get("tag_name") or ""),
        "published_at": str(data.get("published_at") or "")[:10],
        "url": str(data.get("html_url") or ""),
    }


def fetch_github_branch_head(
    repo: str,
    ref: str,
    *,
    token: str = "",
    getter: Callable[..., str] = _http_get_text,
) -> dict[str, str]:
    encoded_ref = urllib.parse.quote(ref, safe="")
    url = f"https://api.github.com/repos/{repo}/commits/{encoded_ref}"
    data = json.loads(getter(url, headers=_github_headers(token)))
    commit = data.get("commit") or {}
    committer = commit.get("committer") or commit.get("author") or {}
    message = str(commit.get("message") or "").splitlines()[0].strip() if commit.get("message") else ""
    return {
        "sha": str(data.get("sha") or "")[:12],
        "date": str(committer.get("date") or "")[:10],
        "subject": message[:72],
    }


def _parse_semver(ver: str) -> tuple[int, ...] | None:
    m = re.match(r"^v?(\d+(?:\.\d+)*)$", (ver or "").strip())
    if not m:
        return None
    return tuple(int(p) for p in m.group(1).split("."))


def fetch_aosp_latest_clang_dir(
    git_url: str,
    branch: str,
    *,
    getter: Callable[..., str] = _http_get_text,
) -> str:
    base = git_url.rstrip("/")
    url = f"{base}/+/{urllib.parse.quote(branch, safe='/')}/?format=JSON"
    raw = getter(url)
    # Gitiles prepends ")]}'\n" as an XSSI guard.
    if raw.startswith(")]}'"):
        raw = raw.split("\n", 1)[1] if "\n" in raw else ""
    data = json.loads(raw)
    revs: list[tuple[int, str]] = []
    for entry in data.get("entries", []):
        name = str(entry.get("name") or "")
        match = CLANG_REV_RE.match(name)
        if match:
            revs.append((int(match.group(1)), name))
    if not revs:
        return ""
    revs.sort(key=lambda item: item[0])
    return revs[-1][1]


def check_toolchains(
    toolchains: dict[str, dict[str, Any]],
    *,
    token: str = "",
    getter: Callable[..., str] = _http_get_text,
) -> list[dict[str, Any]]:
    results: list[dict[str, Any]] = []
    aosp_cache: dict[tuple[str, str], str] = {}
    gh_release_cache: dict[str, dict[str, str]] = {}

    for key, entry in toolchains.items():
        is_pinned = bool(entry.get("pinned", False))
        row: dict[str, Any] = {
            "key": key,
            "current": "",
            "latest": "",
            "pinned": is_pinned,
            "has_update": False,
            "error": "",
        }
        try:
            if entry.get("git"):
                git_url = str(entry["git"])
                branch = str(entry.get("branch", "main-kernel"))
                current_dir = str(entry.get("dir", ""))
                row["current"] = current_dir
                if "googlesource.com" in git_url:
                    cache_key = (git_url, branch)
                    if cache_key not in aosp_cache:
                        aosp_cache[cache_key] = fetch_aosp_latest_clang_dir(git_url, branch, getter=getter)
                    latest_dir = aosp_cache[cache_key]
                    row["latest"] = latest_dir or "unknown"
                    cur_m = CLANG_REV_RE.match(current_dir)
                    lat_m = CLANG_REV_RE.match(latest_dir)
                    if cur_m and lat_m and int(lat_m.group(1)) > int(cur_m.group(1)):
                        row["has_update"] = True
                else:
                    row["latest"] = "manual"
            else:
                url = str(entry.get("url", ""))
                gh_match = GITHUB_RELEASE_URL_RE.match(url)
                ko_match = KERNEL_ORG_LLVM_RE.match(url)
                if gh_match:
                    repo, current_tag = gh_match.group(1), gh_match.group(2)
                    row["current"] = current_tag
                    if repo not in gh_release_cache:
                        gh_release_cache[repo] = fetch_github_latest_release(repo, token=token, getter=getter)
                    latest_tag = gh_release_cache[repo]["tag"]
                    row["latest"] = latest_tag or "unknown"
                    row["has_update"] = bool(latest_tag and latest_tag != current_tag)
                elif ko_match:
                    current_ver = ko_match.group(1)
                    row["current"] = f"llvm-{current_ver}"
                    repo = "llvm/llvm-project"
                    if repo not in gh_release_cache:
                        gh_release_cache[repo] = fetch_github_latest_release(repo, token=token, getter=getter)
                    latest_tag = gh_release_cache[repo]["tag"]
                    latest_ver = latest_tag[len("llvmorg-") :] if latest_tag.startswith("llvmorg-") else latest_tag
                    row["latest"] = f"llvm-{latest_ver}" if latest_ver else "unknown"
                    cur_sv = _parse_semver(current_ver)
                    lat_sv = _parse_semver(latest_ver)
                    if cur_sv and lat_sv:
                        row["has_update"] = lat_sv > cur_sv
                    else:
                        row["has_update"] = bool(latest_ver and latest_ver != current_ver)
                else:
                    row["current"] = Path(urllib.parse.urlsplit(url).path).name or url
                    row["latest"] = "manual"
        except Exception as exc:  # noqa: BLE001 - report upstream errors per row without failing the whole run
            row["error"] = str(exc)
        if is_pinned:
            row["has_update"] = False
        results.append(row)
    return results


def check_sources(
    sources: dict[str, dict[str, Any]],
    *,
    token: str = "",
    getter: Callable[..., str] = _http_get_text,
) -> list[dict[str, Any]]:
    results: list[dict[str, Any]] = []
    for key, entry in sources.items():
        if key == "custom":
            continue
        repo = str(entry.get("repo") or entry.get("manifest_repo") or "")
        ref = str(entry.get("ref") or entry.get("manifest_ref") or "")
        row: dict[str, Any] = {
            "key": key,
            "display": str(entry.get("display", key)),
            "repo": repo,
            "ref": ref,
            "sha": "",
            "date": "",
            "subject": "",
            "error": "",
        }
        if not repo or not ref or "/" not in repo or repo.startswith(("http://", "https://")):
            row["error"] = "non-GitHub source"
            results.append(row)
            continue
        try:
            head = fetch_github_branch_head(repo, ref, token=token, getter=getter)
            row.update(head)
        except Exception as exc:  # noqa: BLE001
            row["error"] = str(exc)
        results.append(row)
    return results


def check_managers(
    managers: dict[str, dict[str, Any]],
    *,
    token: str = "",
    getter: Callable[..., str] = _http_get_text,
) -> list[dict[str, Any]]:
    """Query latest commit HEAD and optional GitHub Release tag for each configured root manager."""
    results: list[dict[str, Any]] = []
    release_cache: dict[str, dict[str, str]] = {}
    for key, entry in managers.items():
        if key == "none":
            continue
        repo = str(entry.get("repo") or "").strip()
        ref = str(entry.get("ref") or "").strip()
        susfs_ref = str(entry.get("susfs_ref") or "").strip()
        if not repo or not ref or "/" not in repo or repo.startswith(("http://", "https://")):
            continue
        refs_to_check = [ref]
        if susfs_ref and susfs_ref != ref:
            refs_to_check.append(susfs_ref)

        if repo not in release_cache:
            try:
                release_cache[repo] = fetch_github_latest_release(repo, token=token, getter=getter)
            except Exception:  # noqa: BLE001 - many manager forks only ship CI builds, not GitHub releases
                release_cache[repo] = {}

        latest_tag = release_cache[repo].get("tag", "")
        for idx, branch_ref in enumerate(refs_to_check):
            row: dict[str, Any] = {
                "key": key if idx == 0 else f"{key} (susfs)",
                "display": str(entry.get("display", key)),
                "repo": repo,
                "ref": branch_ref,
                "sha": "",
                "date": "",
                "subject": "",
                "release_tag": latest_tag if idx == 0 else "",
                "error": "",
            }
            try:
                head = fetch_github_branch_head(repo, branch_ref, token=token, getter=getter)
                row.update(head)
            except Exception as exc:  # noqa: BLE001
                row["error"] = str(exc)
            results.append(row)
    return results


def check_pzqqt(
    *,
    token: str = "",
    getter: Callable[..., str] = _http_get_text,
) -> dict[str, Any]:
    out: dict[str, Any] = {"repo": PZQQT_REPO, "latest_release": {}, "branches": [], "error": ""}
    try:
        out["latest_release"] = fetch_github_latest_release(PZQQT_REPO, token=token, getter=getter)
    except Exception as exc:  # noqa: BLE001
        out["error"] = str(exc)
    for branch in ("melt-rebase-4LazyGoogle", "bouquet_ci"):
        b_row: dict[str, str] = {"branch": branch, "sha": "", "date": "", "subject": "", "error": ""}
        try:
            b_row.update(fetch_github_branch_head(PZQQT_REPO, branch, token=token, getter=getter))
        except Exception as exc:  # noqa: BLE001
            b_row["error"] = str(exc)
        out["branches"].append(b_row)
    return out


def _md_escape(value: str) -> str:
    return (value or "").replace("|", "\\|").replace("\n", " ").strip()


def render_markdown_summary(
    toolchain_rows: list[dict[str, Any]],
    source_rows: list[dict[str, Any]],
    pzqqt_info: dict[str, Any],
    *,
    manager_rows: list[dict[str, Any]] | None = None,
) -> str:
    lines = ["## Upstream Toolchain & Source Monitor", ""]

    lines.extend(["### Toolchains", "", "| Key | Configured | Upstream Latest | Status |", "| --- | --- | --- | --- |"])
    for row in toolchain_rows:
        if row["error"]:
            status = f"⚠️ error ({_md_escape(row['error'][:60])})"
        elif row.get("pinned"):
            status = "📌 Pinned"
        elif row["has_update"]:
            status = "⬆️ Update available"
        else:
            status = "✅ Up to date"
        lines.append(
            f"| `{row['key']}` | `{_md_escape(row['current'])}` | `{_md_escape(row['latest'])}` | {status} |"
        )
    lines.append("")

    lines.extend(["### Kernel Sources (HEAD Snapshot)", "", "| Source | Repo & Branch | HEAD | Date | Latest Commit |", "| --- | --- | --- | --- | --- |"])
    for row in source_rows:
        if row["error"]:
            lines.append(
                f"| `{row['key']}` | `{_md_escape(row['repo'])}@{_md_escape(row['ref'])}` | n/a | n/a | ⚠️ {_md_escape(row['error'][:60])} |"
            )
        else:
            lines.append(
                f"| `{row['key']}` | `{_md_escape(row['repo'])}@{_md_escape(row['ref'])}` | `{row['sha']}` | `{row['date']}` | {_md_escape(row['subject'])} |"
            )
    lines.append("")

    rel = pzqqt_info.get("latest_release") or {}
    lines.append("### Pzqqt Bouquet / Melt")
    lines.append("")
    if rel.get("tag"):
        lines.append(f"- Latest Pzqqt GitHub release: `{rel['tag']}` ({rel.get('published_at', 'n/a')})")
    elif pzqqt_info.get("error"):
        lines.append(f"- Latest Pzqqt GitHub release: ⚠️ {pzqqt_info['error']}")
    lines.extend(["", "| Branch | HEAD | Date | Latest Commit |", "| --- | --- | --- | --- |"])
    for b in pzqqt_info.get("branches", []):
        if b["error"]:
            lines.append(f"| `{b['branch']}` | n/a | n/a | ⚠️ {_md_escape(b['error'][:60])} |")
        else:
            lines.append(f"| `{b['branch']}` | `{b['sha']}` | `{b['date']}` | {_md_escape(b['subject'])} |")
    lines.append("")

    if manager_rows:
        lines.extend(
            [
                "### Root Managers (HEAD & Release Snapshot)",
                "",
                "| Manager | Repo & Branch | HEAD | Date | Release | Latest Commit |",
                "| --- | --- | --- | --- | --- | --- |",
            ]
        )
        for row in manager_rows:
            rel_cell = f"`{_md_escape(row['release_tag'])}`" if row.get("release_tag") else "—"
            if row["error"]:
                lines.append(
                    f"| `{row['key']}` | `{_md_escape(row['repo'])}@{_md_escape(row['ref'])}` | n/a | n/a | {rel_cell} | ⚠️ {_md_escape(row['error'][:60])} |"
                )
            else:
                lines.append(
                    f"| `{row['key']}` | `{_md_escape(row['repo'])}@{_md_escape(row['ref'])}` | `{row['sha']}` | `{row['date']}` | {rel_cell} | {_md_escape(row['subject'])} |"
                )
        lines.append("")
    return "\n".join(lines)


def render_telegram_message(
    toolchain_rows: list[dict[str, Any]],
    pzqqt_info: dict[str, Any],
    *,
    manager_rows: list[dict[str, Any]] | None = None,
    run_url: str = "",
) -> str:
    updates = [r for r in toolchain_rows if r.get("has_update")]
    if updates:
        lines = ["🔔 Upstream toolchain update(s) available:"]
        for row in updates:
            lines.append(f"• {row['key']}: {row['current']} -> {row['latest']}")
    else:
        lines = ["✅ All tracked toolchains are up to date."]
    rel_tag = (pzqqt_info.get("latest_release") or {}).get("tag")
    if rel_tag:
        lines.append(f"Latest Pzqqt release: {rel_tag}")
    if manager_rows:
        mgr_bits = []
        for row in manager_rows:
            if row.get("error") or not row.get("sha") or "(susfs)" in str(row.get("key", "")):
                continue
            tag = f"/{row['release_tag']}" if row.get("release_tag") else ""
            mgr_bits.append(f"{row['key']}={row['sha'][:8]}{tag}")
        if mgr_bits:
            lines.append("Managers: " + ", ".join(mgr_bits))
    if run_url:
        lines.append(run_url)
    return "\n".join(lines)


def send_telegram_message(text: str, *, token: str, chat_ids_raw: str, default_topic: str = "") -> None:
    send_telegram_text(
        token,
        chat_ids_raw,
        text,
        default_topic=default_topic,
        label="Telegram upstream monitor notification",
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--toolchains", type=Path, default=DEFAULT_TOOLCHAINS_JSON)
    parser.add_argument("--sources", type=Path, default=DEFAULT_SOURCES_JSON)
    parser.add_argument("--managers", type=Path, default=DEFAULT_MANAGERS_JSON)
    parser.add_argument("--step-summary", type=Path, default=None)
    parser.add_argument("--github-output", type=Path, default=None)
    parser.add_argument("--send-telegram", action="store_true")
    parser.add_argument("--notify-always", action="store_true")
    parser.add_argument("--run-url", default="")
    args = parser.parse_args(argv)

    gh_token = os.environ.get("GH_TOKEN") or os.environ.get("GITHUB_TOKEN") or ""
    toolchains = json.loads(args.toolchains.read_text(encoding="utf-8"))
    sources = json.loads(args.sources.read_text(encoding="utf-8"))
    managers = json.loads(args.managers.read_text(encoding="utf-8")) if args.managers and args.managers.is_file() else {}

    tc_rows = check_toolchains(toolchains, token=gh_token)
    src_rows = check_sources(sources, token=gh_token)
    pzqqt_info = check_pzqqt(token=gh_token)
    mgr_rows = check_managers(managers, token=gh_token) if managers else []

    has_tc_update = any(r.get("has_update") for r in tc_rows)
    md = render_markdown_summary(tc_rows, src_rows, pzqqt_info, manager_rows=mgr_rows)
    print(md)

    if args.step_summary is not None:
        args.step_summary.parent.mkdir(parents=True, exist_ok=True)
        with args.step_summary.open("a", encoding="utf-8") as fh:
            fh.write(md)

    if args.github_output is not None:
        args.github_output.parent.mkdir(parents=True, exist_ok=True)
        with args.github_output.open("a", encoding="utf-8") as fh:
            fh.write(f"has_toolchain_update={'true' if has_tc_update else 'false'}\n")

    if args.send_telegram and (has_tc_update or args.notify_always):
        msg = render_telegram_message(tc_rows, pzqqt_info, manager_rows=mgr_rows, run_url=args.run_url)
        send_telegram_message(
            msg,
            token=os.environ.get("TELEGRAM_BOT_TOKEN", ""),
            chat_ids_raw=os.environ.get("TELEGRAM_CHAT_ID", ""),
            default_topic=os.environ.get("TELEGRAM_TOPIC_ID", ""),
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
